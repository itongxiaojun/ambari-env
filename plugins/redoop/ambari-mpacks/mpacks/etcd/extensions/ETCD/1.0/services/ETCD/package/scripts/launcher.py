"""
Licensed to the Apache Software Foundation (ASF) under one or more
contributor license agreements. See the NOTICE file distributed with
this work for additional information regarding copyright ownership.
The ASF licenses this file to You under the Apache License, Version 2.0
(the "License"); you may not use this file except in compliance with
the License. You may obtain a copy of the License at
http://www.apache.org/licenses/LICENSE-2.0
Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
"""

import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

RUNTIME = Path("/etc/etcd/ambari/runtime.json")
MARKER = Path("/etc/etcd/ambari/started.json")
MARKER_TIMEOUT_SECONDS = 300
ALLOWED = {
    "schema_version", "service", "software_version", "host", "name", "etcd_user",
    "data_dir", "client_port", "peer_port", "cluster_token", "config_file",
    "binary", "etcdctl", "config_sha256", "initial_cluster_state", "marker_prefix",
}


def write_marker(data, config):
    marker = {
        "schema_version": 1,
        "host": config["host"],
        "name": config["name"],
        "config_sha256": config["config_sha256"],
        "runtime_sha256": hashlib.sha256(data).hexdigest(),
    }
    descriptor, temporary = tempfile.mkstemp(prefix=".started-", dir=str(MARKER.parent))
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump(marker, output, sort_keys=True)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, str(MARKER))
        directory = os.open(str(MARKER.parent), os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def marker_value(config):
    return json.dumps({
        "schema_version": 1,
        "service": "ETCD",
        "host": config["host"],
        "name": config["name"],
        "config_sha256": config["config_sha256"],
        "software_version": config["software_version"],
    }, sort_keys=True)


def validate_runtime(config):
    if not isinstance(config, dict) or set(config) != ALLOWED:
        raise ValueError("Invalid protected ETCD runtime configuration")
    if (type(config.get("schema_version")) is not int or config.get("schema_version") != 1
            or config.get("service") != "ETCD"
            or not isinstance(config.get("software_version"), str)
            or not re.fullmatch(r"\d+\.\d+\.\d+", config.get("software_version", ""))):
        raise ValueError("Invalid protected ETCD runtime identity")
    for key in ("host", "name"):
        if not isinstance(config.get(key), str) or not re.fullmatch(
                r"[A-Za-z0-9][A-Za-z0-9.-]*", config[key]):
            raise ValueError("Invalid protected ETCD member identity")
    if (not isinstance(config.get("etcd_user"), str)
            or not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", config["etcd_user"])):
        raise ValueError("Invalid protected ETCD service account")
    for key in ("data_dir", "config_file", "binary", "etcdctl"):
        value = config.get(key)
        if not isinstance(value, str) or not value.startswith("/") or ".." in Path(value).parts:
            raise ValueError("Invalid protected ETCD path")
    for key in ("client_port", "peer_port"):
        if (type(config.get(key)) is not int or not 1 <= config[key] <= 65535
                or config["client_port"] == config["peer_port"]):
            raise ValueError("Invalid protected ETCD listener")
    if (not isinstance(config.get("cluster_token"), str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", config["cluster_token"])):
        raise ValueError("Invalid protected ETCD cluster token")
    if (not isinstance(config.get("config_sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", config["config_sha256"])):
        raise ValueError("Invalid protected ETCD configuration digest")
    if config.get("initial_cluster_state") not in ("new", "existing"):
        raise ValueError("Invalid protected ETCD initial cluster state")
    prefix = config.get("marker_prefix")
    if (not isinstance(prefix, str)
            or not prefix.startswith("/ambari-mpack/etcd/")
            or not prefix.endswith("/applied/")
            or any(character in prefix for character in "\x00\r\n")):
        raise ValueError("Invalid protected ETCD marker namespace")
    return config


def observer_environment():
    ignored = {"PYTHONPATH", "PYTHONHOME"}
    proxy = {"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
             "http_proxy", "https_proxy", "all_proxy", "no_proxy"}
    environment = {key: value for key, value in os.environ.items()
                   if key not in ignored and key not in proxy
                   and not key.startswith("ETCD_")}
    environment["ETCDCTL_API"] = "3"
    return environment


def write_applied_marker(config, timeout=MARKER_TIMEOUT_SECONDS):
    endpoint = "http://127.0.0.1:%d" % config["client_port"]
    key = config["marker_prefix"] + config["name"]
    value = marker_value(config)
    command = [
        config["etcdctl"],
        "--endpoints=" + endpoint,
        "--command-timeout=5s",
        "--dial-timeout=3s",
        "put", key, value,
    ]
    deadline = time.monotonic() + timeout
    while True:
        try:
            completed = subprocess.run(
                command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=10, check=False, env=observer_environment(),
            )
            if completed.returncode == 0:
                return True
        except (OSError, subprocess.SubprocessError):
            pass
        if time.monotonic() >= deadline:
            return False
        time.sleep(1)


def main():
    data = RUNTIME.read_bytes()
    config = validate_runtime(json.loads(data.decode("utf-8")))
    write_marker(data, config)
    arguments = [config["binary"], "--config-file", config["config_file"]]
    environment = {key: value for key, value in os.environ.items()
                   if key not in {"PYTHONPATH", "PYTHONHOME"}
                   and not key.startswith("ETCD_")}
    pid = os.fork()
    if pid == 0:
        try:
            descriptor = os.open(os.devnull, os.O_RDWR)
            try:
                os.dup2(descriptor, 0)
                os.dup2(descriptor, 1)
                os.dup2(descriptor, 2)
            finally:
                if descriptor > 2:
                    os.close(descriptor)
            write_applied_marker(config)
        except BaseException:
            pass
        finally:
            os._exit(0)
    os.execve(config["binary"], arguments, environment)


if __name__ == "__main__":
    main()

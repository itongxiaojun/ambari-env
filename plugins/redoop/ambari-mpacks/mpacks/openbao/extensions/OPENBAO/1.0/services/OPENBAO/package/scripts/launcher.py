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
import tempfile
from pathlib import Path

RUNTIME = Path("/etc/ambari-openbao/runtime.json")
MARKER = Path("/etc/ambari-openbao/started.json")
ALLOWED = {
    "schema_version", "service", "software_version", "host", "openbao_user",
    "data_dir", "api_port", "cluster_port", "config_file", "binary",
    "config_sha256",
}


def write_marker(data, config):
    marker = {
        "schema_version": 1,
        "host": config["host"],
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


def validate_runtime(config):
    if not isinstance(config, dict) or set(config) != ALLOWED:
        raise ValueError("Invalid protected OPENBAO runtime configuration")
    if (type(config.get("schema_version")) is not int or config.get("schema_version") != 1
            or config.get("service") != "OPENBAO"
            or config.get("software_version") != "2.7.4"):
        raise ValueError("Invalid protected OPENBAO runtime identity")
    if (not isinstance(config.get("host"), str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", config["host"])):
        raise ValueError("Invalid protected OPENBAO host identity")
    if (not isinstance(config.get("openbao_user"), str)
            or not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", config["openbao_user"])
            or config["openbao_user"] == "root"):
        raise ValueError("Invalid protected OPENBAO service account")
    for key in ("data_dir", "config_file", "binary"):
        value = config.get(key)
        if (not isinstance(value, str) or not value.startswith("/")
                or ".." in Path(value).parts or "\x00" in value):
            raise ValueError("Invalid protected OPENBAO path")
    for key in ("api_port", "cluster_port"):
        if (type(config.get(key)) is not int or not 1 <= config[key] <= 65535
                or config["api_port"] == config["cluster_port"]):
            raise ValueError("Invalid protected OPENBAO listener")
    if (not isinstance(config.get("config_sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", config["config_sha256"])):
        raise ValueError("Invalid protected OPENBAO configuration digest")
    return config


def service_environment():
    ignored = {"PYTHONPATH", "PYTHONHOME", "PYTHONDONTWRITEBYTECODE"}
    proxy = {"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
             "http_proxy", "https_proxy", "all_proxy", "no_proxy"}
    return {key: value for key, value in os.environ.items()
            if key not in ignored and key not in proxy
            and not key.startswith(("BAO_", "VAULT_"))}


def main():
    data = RUNTIME.read_bytes()
    config = validate_runtime(json.loads(data.decode("utf-8")))
    write_marker(data, config)
    arguments = [config["binary"], "server", "-config=" + config["config_file"]]
    environment = service_environment()
    pid = os.fork()
    if pid == 0:
        try:
            descriptor = os.open(os.devnull, os.O_RDWR)
            try:
                os.dup2(descriptor, 1)
                os.dup2(descriptor, 2)
            except OSError:
                pass
            finally:
                if descriptor > 2:
                    os.close(descriptor)
        except BaseException:
            pass
        os._exit(0)
    os.execve(config["binary"], arguments, environment)


if __name__ == "__main__":
    main()

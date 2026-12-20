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
import sys
import tempfile
from pathlib import Path

RUNTIME = Path("/etc/juicefs/ambari/runtime.json")
MARKER = Path("/etc/juicefs/ambari/started.json")
BINARY = "/opt/ambari-mpacks/juicefs/1.4.2/juicefs"
HOME = "/var/lib/juicefs"
PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

ALLOWED_FIELDS = {
    "schema_version", "binary", "metadata_url", "metadata_password", "volume_name",
    "storage", "bucket", "access_key", "secret_key", "mount_point", "cache_dir",
    "mount_options", "allow_other", "hadoop_conf_dir",
}
STORAGE_TYPES = {"file", "s3", "minio", "hdfs"}
EXACT_OPTIONS = {
    "allow_other", "default_permissions", "noatime", "nodiratime", "sync", "async",
    "kernel_cache", "auto_cache", "use_ino", "nonempty", "writeback_cache",
    "async_dio", "dirsync",
}


def base_environment():
    return {"PATH": PATH, "HOME": HOME, "LANG": "C.UTF-8"}


def storage_environment(config):
    environment = {}
    storage = config.get("storage")
    access_key = config.get("access_key") or ""
    secret_key = config.get("secret_key") or ""
    if storage == "s3" and access_key:
        environment["AWS_ACCESS_KEY_ID"] = access_key
        environment["AWS_SECRET_ACCESS_KEY"] = secret_key
    elif storage == "minio" and access_key:
        environment["MINIO_ACCESS_KEY"] = access_key
        environment["MINIO_SECRET_KEY"] = secret_key
    elif storage == "hdfs":
        if access_key:
            environment["HADOOP_USER_NAME"] = access_key
        if config.get("hadoop_conf_dir"):
            environment["HADOOP_CONF_DIR"] = config["hadoop_conf_dir"]
    return environment


def mount_environment(config):
    environment = base_environment()
    if config.get("metadata_password"):
        environment["META_PASSWORD"] = config["metadata_password"]
    environment.update(storage_environment(config))
    return environment


def validate_options(text):
    for line in str(text).splitlines():
        content = line.split("#", 1)[0]
        for token in re.split(r"[,\s]+", content):
            if not token:
                continue
            if token in EXACT_OPTIONS:
                continue
            match = re.fullmatch(r"max_(read|write|readahead)=([0-9]+)", token)
            if match:
                size = int(match.group(2))
                if 4096 <= size <= 1 << 30:
                    continue
            raise ValueError("Unsupported JuiceFS mount option")
    return True


def _managed_path(value, roots):
    if (not isinstance(value, str) or not re.fullmatch(r"/[A-Za-z0-9_./-]+", value)
            or ".." in Path(value).parts or not any(value.startswith(root) for root in roots)):
        raise ValueError("Invalid managed JuiceFS path")
    return value


def validate_runtime(config):
    if not isinstance(config, dict) or set(config) - ALLOWED_FIELDS:
        raise ValueError("Invalid protected JuiceFS runtime document")
    if type(config.get("schema_version")) is not int or config["schema_version"] != 1:
        raise ValueError("Invalid protected JuiceFS runtime schema")
    if config.get("binary") != BINARY or not os.path.isfile(BINARY) or not os.access(BINARY, os.X_OK):
        raise ValueError("Invalid JuiceFS binary identity")
    for key in ("metadata_url", "metadata_password", "volume_name", "storage", "bucket",
                "access_key", "secret_key", "mount_point", "cache_dir", "mount_options",
                "hadoop_conf_dir"):
        if not isinstance(config.get(key), str) or "\x00" in config[key]:
            raise ValueError("Invalid protected JuiceFS runtime value")
    if type(config.get("allow_other")) is not bool:
        raise ValueError("Invalid protected JuiceFS runtime value")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", config["volume_name"]):
        raise ValueError("Invalid JuiceFS volume name")
    if config["storage"] not in STORAGE_TYPES:
        raise ValueError("Invalid JuiceFS storage type")
    if "://" not in config["metadata_url"]:
        raise ValueError("Invalid JuiceFS metadata URL")
    _managed_path(config["mount_point"], ("/mnt/", "/srv/", "/var/lib/juicefs/"))
    _managed_path(config["cache_dir"], ("/var/lib/juicefs/", "/var/cache/juicefs/"))
    if config["hadoop_conf_dir"]:
        _managed_path(config["hadoop_conf_dir"], ("/etc/", "/opt/"))
    validate_options(config["mount_options"])
    if "\n" in config["metadata_url"] or "\n" in config["bucket"]:
        raise ValueError("Invalid JuiceFS runtime value")
    return True


def mount_arguments(config):
    arguments = [BINARY, "mount", config["metadata_url"], config["mount_point"],
                 "--cache-dir", config["cache_dir"], "--check-storage",
                 "--no-usage-report"]
    if config["storage"]:
        arguments.extend(["--storage", config["storage"]])
    if config["bucket"]:
        arguments.extend(["--bucket", config["bucket"]])
    if config["mount_options"]:
        arguments.extend(["-o", config["mount_options"]])
    return arguments


def write_marker(data, config):
    marker = {"schema_version": 1,
              "runtime_sha256": hashlib.sha256(data).hexdigest(),
              "mount_point": config["mount_point"],
              "volume_name": config["volume_name"]}
    descriptor, temporary = tempfile.mkstemp(prefix=".started-", dir=str(MARKER.parent))
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump(marker, output, sort_keys=True)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, str(MARKER))
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main():
    data = RUNTIME.read_bytes()
    config = json.loads(data.decode("utf-8"))
    validate_runtime(config)
    environment = mount_environment(config)
    arguments = mount_arguments(config)
    write_marker(data, config)
    os.execve(BINARY, arguments, environment)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        sys.stderr.write("JuiceFS launcher failed: " + type(error).__name__ + "\n")
        raise SystemExit(1)

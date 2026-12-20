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
import tempfile
from pathlib import Path

RUNTIME = Path("/etc/minio/ambari/runtime.json")
MARKER = Path("/etc/minio/ambari/started.json")


def write_marker(data):
    marker = {"schema_version": 1, "runtime_sha256": hashlib.sha256(data).hexdigest()}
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


def arguments(config):
    if config.get("schema_version") != 2:
        raise ValueError("Invalid protected MinIO runtime schema")
    allowed = {"schema_version", "binary", "hosts", "host", "api_port", "data_directories",
               "volumes", "layout", "root_user", "root_password", "environment"}
    if set(config) - allowed:
        raise ValueError("Invalid protected MinIO runtime configuration")
    for key in ("binary", "hosts", "host", "api_port", "data_directories", "volumes",
                "layout", "root_user", "root_password"):
        if key not in config:
            raise ValueError("Incomplete protected MinIO runtime configuration")
    if (not isinstance(config["hosts"], list) or not config["hosts"]
            or not isinstance(config["volumes"], list) or not config["volumes"]
            or not isinstance(config["data_directories"], list) or not config["data_directories"]):
        raise ValueError("Invalid protected MinIO topology")
    if any(not isinstance(value, str) or not value for value in config["volumes"]):
        raise ValueError("Invalid protected MinIO endpoint")
    binary = config["binary"]
    return [binary, "server", "--address", ":" + str(config["api_port"])] + config["volumes"]


def main():
    data = RUNTIME.read_bytes()
    config = json.loads(data.decode("utf-8"))
    if not isinstance(config, dict):
        raise ValueError("Invalid protected MinIO runtime configuration")
    binary = config["binary"]
    arguments_list = arguments(config)
    environment = dict(os.environ, **config.get("environment", {}))
    environment.update(MINIO_ROOT_USER=config["root_user"],
                       MINIO_ROOT_PASSWORD=config["root_password"])
    write_marker(data)
    os.execve(binary, arguments_list, environment)


if __name__ == "__main__":
    main()

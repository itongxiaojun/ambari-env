"""
Licensed to the Apache Software Foundation (ASF) under one
or more contributor license agreements.  See the NOTICE file
distributed with this work for additional information
regarding copyright ownership.  The ASF licenses this file
to you under the Apache License, Version 2.0 (the
"License"); you may not use this file except in compliance
with the License.  You may obtain a copy of the License at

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

RUNTIME = Path("/etc/rustfs/ambari/runtime.json")
MARKER = Path("/etc/rustfs/ambari/started.json")
ALLOWED = {"binary", "hosts", "local_endpoint_host", "volumes", "data_directories",
           "api_port", "console_port", "console_enabled", "region", "access_key",
           "secret_key", "rpc_secret", "environment"}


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


def main():
    data = RUNTIME.read_bytes()
    config = json.loads(data.decode("utf-8"))
    if not isinstance(config, dict) or set(config) != ALLOWED:
        raise ValueError("Invalid protected RustFS runtime configuration")
    for key in ("binary", "volumes", "access_key", "secret_key"):
        if not isinstance(config[key], str) or not config[key]:
            raise ValueError("Incomplete protected RustFS runtime configuration")
    if any(any(char in config[key] for char in "\x00\r\n")
           for key in ("volumes", "access_key", "secret_key")):
        raise ValueError("Invalid protected RustFS runtime credentials or volumes")
    for key in ("hosts", "data_directories"):
        if (not isinstance(config[key], list) or not config[key]
                or any(not isinstance(item, str) or not item or any(c in item for c in "\x00\r\n")
                       for item in config[key])):
            raise ValueError("Invalid protected RustFS topology")
    local_endpoint = config["local_endpoint_host"]
    if local_endpoint is not None:
        if (not isinstance(local_endpoint, str)
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", local_endpoint)
                or local_endpoint not in config["hosts"]):
            raise ValueError("Invalid protected RustFS local endpoint host")
    if len(config["hosts"]) > 1 and local_endpoint is None:
        raise ValueError("A local endpoint host is required for multi-node RustFS")
    if len(config["hosts"]) == 1 and local_endpoint is not None:
        raise ValueError("A local endpoint host is only supported for multi-node RustFS")
    if config["rpc_secret"] is not None and (not isinstance(config["rpc_secret"], str)
                                             or any(c in config["rpc_secret"] for c in "\x00\r\n")):
        raise ValueError("Invalid protected RustFS RPC secret")
    for key in ("api_port", "console_port"):
        if type(config[key]) is not int or config[key] < 1 or config[key] > 65535:
            raise ValueError("Invalid protected RustFS listener")
    if config["console_enabled"] not in {"true", "false"}:
        raise ValueError("Invalid protected RustFS console setting")
    if not isinstance(config["region"], str) or not config["region"]:
        raise ValueError("Invalid protected RustFS region")
    extra = config.get("environment", {})
    if not isinstance(extra, dict):
        raise ValueError("Invalid protected RustFS environment")
    for key, value in extra.items():
        if (not isinstance(key, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]*", key)
                or not isinstance(value, str) or "\x00" in value or "\r" in value or "\n" in value):
            raise ValueError("Invalid protected RustFS environment entry")
    environment = dict(os.environ)
    environment.update(extra)
    environment.update(
        RUSTFS_VOLUMES=config["volumes"],
        RUSTFS_ADDRESS=":" + str(config["api_port"]),
        RUSTFS_CONSOLE_ENABLE=config["console_enabled"],
        RUSTFS_CONSOLE_ADDRESS=":" + str(config["console_port"]),
        RUSTFS_ACCESS_KEY=config["access_key"],
        RUSTFS_SECRET_KEY=config["secret_key"],
        RUSTFS_REGION=config["region"],
        RUSTFS_HEALTH_ENDPOINT_ENABLE="true",
    )
    if config["rpc_secret"]:
        environment["RUSTFS_RPC_SECRET"] = config["rpc_secret"]
    if local_endpoint is not None:
        environment["RUSTFS_LOCAL_ENDPOINT_HOST"] = local_endpoint
        environment["RUSTFS_STARTUP_TOPOLOGY_WAIT_MODE"] = "orchestrated"
    # Managed lab/offline default: no version.rustfs.com outbound call unless
    # the saved native environment explicitly enables it.
    environment.setdefault("RUSTFS_CHECK_UPDATE", "false")
    write_marker(data)
    binary = config["binary"]
    os.execve(binary, [binary, "server"], environment)


if __name__ == "__main__":
    main()

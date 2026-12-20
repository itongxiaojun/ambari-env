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

SERVICE = "TIDB"
RUNTIME = {
    "pd": "/etc/tidb/ambari/pd-runtime.json",
    "tikv": "/etc/tidb/ambari/tikv-runtime.json",
    "tidb": "/etc/tidb/ambari/tidb-runtime.json",
}
MARKER = {
    "pd": "/etc/tidb/ambari/pd-started.json",
    "tikv": "/etc/tidb/ambari/tikv-started.json",
    "tidb": "/etc/tidb/ambari/tidb-started.json",
}
ALLOWED = {
    "schema_version", "service", "software_version", "role", "host",
    "service_user", "config_file", "binary", "config_sha256",
    "config_file_sha256", "initial_cluster_state", "data_dir", "log_dir",
    "pd_hosts", "tikv_hosts", "tidb_hosts", "pd_endpoints",
}


def write_marker(role, marker_path, runtime_data, runtime):
    payload = {
        "schema_version": 1,
        "service": SERVICE,
        "role": role,
        "host": runtime["host"],
        "config_sha256": runtime["config_sha256"],
        "config_file_sha256": runtime["config_file_sha256"],
        "runtime_sha256": hashlib.sha256(runtime_data).hexdigest(),
    }
    marker_path = Path(marker_path)
    descriptor, temporary = tempfile.mkstemp(prefix=".started-", dir=str(marker_path.parent))
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump(payload, output, sort_keys=True)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, str(marker_path))
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main():
    import sys
    if len(sys.argv) != 2 or sys.argv[1] not in RUNTIME:
        raise SystemExit("Usage: launcher.py {pd|tikv|tidb}")
    role = sys.argv[1]
    runtime_data = Path(RUNTIME[role]).read_bytes()
    runtime = json.loads(runtime_data.decode("utf-8"))
    if not isinstance(runtime, dict) or set(runtime) - ALLOWED:
        raise ValueError("Invalid protected TIDB runtime configuration")
    for key in ("schema_version", "service", "role", "host", "binary",
                "config_file", "config_sha256", "config_file_sha256"):
        if key not in runtime:
            raise ValueError("Incomplete protected TIDB runtime configuration")
    if (runtime["schema_version"] != 1 or runtime["service"] != SERVICE
            or runtime["role"] != role):
        raise ValueError("Protected TIDB runtime configuration belongs to another role")
    config = Path(runtime["config_file"]).read_bytes()
    if hashlib.sha256(config).hexdigest() != runtime["config_file_sha256"]:
        raise ValueError("TIDB configuration changed after it was configured")
    write_marker(role, MARKER[role], runtime_data, runtime)
    binary = runtime["binary"]
    environment = {
        key: value for key, value in os.environ.items()
        if key not in {"PYTHONPATH", "PYTHONHOME"}
    }
    arguments = [binary, "--config", runtime["config_file"]]
    if role == "tidb":
        endpoints = runtime.get("pd_endpoints")
        if (not isinstance(endpoints, list) or not endpoints
                or any(not isinstance(item, str) or not item for item in endpoints)):
            raise ValueError("Incomplete TiDB PD endpoints in protected runtime configuration")
        arguments.extend(["--store=tikv", "--path=" + ",".join(endpoints)])
    os.execve(binary, arguments, environment)


if __name__ == "__main__":
    main()

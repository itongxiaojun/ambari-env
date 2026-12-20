#!/usr/bin/env python3
"""Start the Ambari-managed CloudEon JVM as the service account."""

import hashlib
import json
import os
import tempfile
from pathlib import Path

RUNTIME = Path("/etc/ambari-cloudeon/runtime.json")
MARKER = Path("/etc/ambari-cloudeon/started.json")


def write_marker(runtime_bytes):
    digest = hashlib.sha256(runtime_bytes).hexdigest()
    value = json.dumps({"schema_version": 1, "runtime_sha256": digest}, sort_keys=True) + "\n"
    descriptor, temporary = tempfile.mkstemp(prefix=".started-", dir=str(MARKER.parent))
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            output.write(value)
            output.flush()
            os.fsync(output.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, str(MARKER))
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def validate(runtime):
    if not isinstance(runtime, dict):
        raise ValueError("Invalid Cloudeon runtime document")
    java = runtime.get("java")
    command = runtime.get("command")
    home = runtime.get("home")
    environment = runtime.get("environment", {})
    if (not isinstance(java, str) or not os.path.isabs(java)
            or not isinstance(command, list) or not command
            or any(not isinstance(item, str) for item in command)
            or command[0] != java
            or not isinstance(home, str) or not os.path.isabs(home)
            or not isinstance(environment, dict)
            or any(not isinstance(key, str) or not isinstance(value, str)
                   for key, value in environment.items())):
        raise ValueError("Cloudeon runtime document is incomplete or invalid")
    return runtime, environment


def main():
    runtime_bytes = RUNTIME.read_bytes()
    runtime, runtime_environment = validate(json.loads(runtime_bytes.decode("utf-8")))
    write_marker(runtime_bytes)
    environment = dict(os.environ)
    environment.update(runtime_environment)
    os.chdir(runtime["home"])
    os.execve(runtime["java"], runtime["command"], environment)


if __name__ == "__main__":
    main()

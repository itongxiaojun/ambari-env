#!/usr/bin/env python3
"""Start the Ambari-managed StreamPark JVM as the service account."""

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

RUNTIME = Path("/etc/ambari-streampark/runtime.json")
MARKER = Path("/etc/ambari-streampark/started.json")
HOME_ROOT = "/opt/ambari-mpacks/streampark/"
JAVA_ROOT = "/usr/lib/jvm/"
REQUIRED = {
    "schema_version", "service", "version", "home", "config", "port",
    "java_home", "java_binary", "command", "environment", "config_sha256",
    "configuration_sha256",
}


def _under(value, root):
    if not isinstance(value, str) or not value:
        raise ValueError("Invalid protected StreamPark path")
    path = Path(value)
    base = Path(root.rstrip("/"))
    if (not path.is_absolute() or ".." in path.parts
            or not (path == base or str(path).startswith(str(base) + "/"))):
        raise ValueError("Invalid protected StreamPark path")
    return path


def validate(runtime):
    if not isinstance(runtime, dict) or not REQUIRED.issubset(runtime):
        raise ValueError("Invalid protected StreamPark runtime configuration")
    if (type(runtime.get("schema_version")) is not int or runtime["schema_version"] != 1
            or runtime.get("service") != "streampark" or runtime.get("version") != "2.1.7"):
        raise ValueError("Protected StreamPark runtime configuration has a foreign identity")
    home = _under(runtime["home"], HOME_ROOT)
    config = _under(runtime["config"], HOME_ROOT)
    if config != home / "conf" / "config.yaml":
        raise ValueError("Protected StreamPark runtime configuration has a foreign config path")
    java_home = _under(runtime["java_home"], JAVA_ROOT)
    java_binary = _under(runtime["java_binary"], JAVA_ROOT)
    if java_binary != java_home / "bin" / "java":
        raise ValueError("Protected StreamPark runtime configuration has a foreign Java binary")
    if not java_home.is_dir() or not java_binary.is_file() or not os.access(str(java_binary), os.X_OK):
        raise ValueError("The protected StreamPark JDK is not executable")
    if not home.is_dir() or not config.is_file():
        raise ValueError("The protected StreamPark installation or config.yaml is missing")
    expected = runtime.get("config_sha256")
    if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("Protected StreamPark runtime configuration has no config digest")
    if hashlib.sha256(config.read_bytes()).hexdigest() != expected:
        raise ValueError("StreamPark config.yaml differs from the protected runtime configuration")
    if type(runtime.get("port")) is not int or not 1 <= runtime["port"] <= 65535:
        raise ValueError("Protected StreamPark runtime configuration has an invalid port")

    command = runtime.get("command")
    if (not isinstance(command, list) or not command
            or any(not isinstance(item, str) or not item or "\x00" in item for item in command)
            or command[0] != runtime["java_binary"]):
        raise ValueError("Protected StreamPark runtime configuration has an invalid command")
    environment = runtime.get("environment", {})
    if (not isinstance(environment, dict)
            or any(not isinstance(key, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]*", key)
                   or not isinstance(value, str) or any(c in value for c in "\r\n\x00")
                   for key, value in environment.items())
            or any("PASSWORD" in key for key in environment)):
        raise ValueError("Protected StreamPark runtime configuration has an invalid environment")
    return runtime, environment


def write_marker(runtime_bytes, marker=MARKER):
    marker = Path(marker)
    value = json.dumps({
        "schema_version": 1,
        "runtime_sha256": hashlib.sha256(runtime_bytes).hexdigest(),
    }, sort_keys=True) + "\n"
    descriptor, temporary = tempfile.mkstemp(prefix=".started-", dir=str(marker.parent))
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            output.write(value)
            output.flush()
            os.fsync(output.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, str(marker))
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main():
    runtime_bytes = RUNTIME.read_bytes()
    runtime, runtime_environment = validate(json.loads(runtime_bytes.decode("utf-8")))
    write_marker(runtime_bytes)
    environment = dict(os.environ)
    environment.update(runtime_environment)
    os.chdir(runtime["home"])
    os.execve(runtime["java_binary"], runtime["command"], environment)


if __name__ == "__main__":
    main()

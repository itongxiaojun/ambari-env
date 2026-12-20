#!/usr/bin/env python3
"""Start the Ambari-managed ClickHouse server as the service account."""

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

RUNTIME = Path("/etc/ambari-clickhouse/runtime.json")
MARKER = Path("/etc/ambari-clickhouse/started.json")
CONF_ROOT = "/etc/ambari-clickhouse/"
HOME_ROOT = "/opt/ambari-mpacks/clickhouse/"
DATA_ROOT = "/var/lib/"
VERSION = "26.8.66.20"
REQUIRED = {
    "schema_version", "service", "version", "home", "binary", "config", "users",
    "data_directory", "command", "config_sha256", "users_sha256",
    "configuration_sha256",
}


def _under(value, root):
    if not isinstance(value, str) or not value:
        raise ValueError("Invalid protected ClickHouse path")
    path = Path(value)
    base = Path(root.rstrip("/"))
    if (not path.is_absolute() or ".." in path.parts
            or not (path == base or str(path).startswith(str(base) + "/"))):
        raise ValueError("Invalid protected ClickHouse path")
    return path


def validate(runtime):
    if not isinstance(runtime, dict) or not REQUIRED.issubset(runtime):
        raise ValueError("Invalid protected ClickHouse runtime configuration")
    if (type(runtime.get("schema_version")) is not int or runtime["schema_version"] != 1
            or runtime.get("service") != "clickhouse"
            or runtime.get("version") != VERSION):
        raise ValueError("Protected ClickHouse runtime configuration has a foreign identity")
    home = _under(runtime["home"], HOME_ROOT)
    binary = _under(runtime["binary"], HOME_ROOT)
    config = _under(runtime["config"], CONF_ROOT)
    users = _under(runtime["users"], CONF_ROOT)
    data_directory = _under(runtime["data_directory"], DATA_ROOT)
    expected_home = Path(HOME_ROOT.rstrip("/")) / VERSION
    if home != expected_home:
        raise ValueError("Protected ClickHouse runtime configuration has a foreign home")
    if binary != home / "usr" / "bin" / "clickhouse":
        raise ValueError("Protected ClickHouse runtime configuration has a foreign binary")
    if config != Path(CONF_ROOT.rstrip("/")) / "config.xml":
        raise ValueError("Protected ClickHouse runtime configuration has a foreign config path")
    if users != Path(CONF_ROOT.rstrip("/")) / "users.xml":
        raise ValueError("Protected ClickHouse runtime configuration has a foreign users path")
    if not home.is_dir() or not binary.is_file() or not os.access(str(binary), os.X_OK):
        raise ValueError("The protected ClickHouse binary is missing or not executable")
    if not data_directory.is_dir() or not config.is_file() or not users.is_file():
        raise ValueError("The protected ClickHouse data or configuration is missing")
    for key, path in (("config_sha256", config), ("users_sha256", users)):
        expected = runtime.get(key)
        if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise ValueError("Protected ClickHouse runtime configuration has no file digest")
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError("ClickHouse configuration differs from the protected runtime")

    command = runtime.get("command")
    if (not isinstance(command, list) or len(command) != 3
            or any(not isinstance(item, str) or not item or "\x00" in item for item in command)
            or command[0] != runtime["binary"] or command[1] != "server"
            or command[2] != "--config-file=" + runtime["config"]):
        raise ValueError("Protected ClickHouse runtime configuration has an invalid command")
    return runtime


def write_marker(runtime_bytes, marker=MARKER):
    marker = Path(marker)
    value = json.dumps({
        "schema_version": 1,
        "runtime_sha256": hashlib.sha256(runtime_bytes).hexdigest(),
    }, sort_keys=True) + "\n"
    descriptor, temporary = tempfile.mkstemp(prefix=".clickhouse-started-", dir=str(marker.parent))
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
    runtime = validate(json.loads(runtime_bytes.decode("utf-8")))
    write_marker(runtime_bytes)
    environment = dict(os.environ)
    environment["HOME"] = runtime["data_directory"]
    os.chdir(runtime["data_directory"])
    os.execve(runtime["binary"], runtime["command"], environment)


if __name__ == "__main__":
    main()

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

RUNTIME = Path("/etc/gravitino/ambari/runtime.json")
CONF = Path("/etc/gravitino/ambari/gravitino.conf")
ENVIRONMENT = Path("/etc/gravitino/ambari/gravitino-env.sh")
LOG_CONFIG = Path("/etc/gravitino/ambari/log4j2.properties")
MARKER = Path("/etc/gravitino/ambari/started.json")
ALLOWED = {
    "schema_version", "version", "java_home", "java_binary", "server_home",
    "port", "heap_size", "metaspace_size", "data_directory", "storage_path",
    "log_directory", "conf_file", "env_file", "log_config",
}
JAVA_ROOT = "/usr/lib/jvm/"
GRAVITINO_ROOT = "/opt/ambari-mpacks/gravitino/"
CONFIG_ROOT = "/etc/gravitino/ambari/"
DATA_ROOT = "/var/lib/gravitino/"
LOG_ROOT = "/var/log/gravitino/"


def _under(value, root):
    if not isinstance(value, str) or not value:
        raise ValueError("Invalid protected Gravitino runtime path")
    path = Path(value)
    base = Path(root.rstrip("/"))
    if (not path.is_absolute() or ".." in path.parts
            or not (path == base or str(path).startswith(str(base) + "/"))):
        raise ValueError("Invalid protected Gravitino runtime path")
    return path


def validate_runtime(config):
    if not isinstance(config, dict) or set(config) != ALLOWED:
        raise ValueError("Invalid protected Gravitino runtime configuration")
    if type(config.get("schema_version")) is not int or config["schema_version"] != 1:
        raise ValueError("Invalid protected Gravitino runtime configuration")
    if config.get("version") != "1.3.0":
        raise ValueError("Protected Gravitino runtime configuration is for another version")
    java_home = _under(config["java_home"], JAVA_ROOT)
    java_binary = _under(config["java_binary"], JAVA_ROOT)
    if java_binary != java_home / "bin" / "java":
        raise ValueError("Protected Gravitino runtime configuration has a foreign Java binary")
    if not java_home.is_dir() or not java_binary.is_file() or not os.access(str(java_binary), os.X_OK):
        raise ValueError("The protected Gravitino JDK is not executable")
    server_home = _under(config["server_home"], GRAVITINO_ROOT)
    if not (server_home / "bin" / "gravitino.sh").is_file():
        raise ValueError("The protected Gravitino launch script is missing")
    if _under(config["conf_file"], CONFIG_ROOT) != CONF:
        raise ValueError("Protected Gravitino runtime configuration has a foreign gravitino.conf")
    if _under(config["env_file"], CONFIG_ROOT) != ENVIRONMENT:
        raise ValueError("Protected Gravitino runtime configuration has a foreign gravitino-env.sh")
    if _under(config["log_config"], CONFIG_ROOT) != LOG_CONFIG:
        raise ValueError("Protected Gravitino runtime configuration has a foreign log4j2.properties")
    if not CONF.is_file() or not ENVIRONMENT.is_file() or not LOG_CONFIG.is_file():
        raise ValueError("The protected Gravitino configuration is missing")
    for key, root in (("data_directory", DATA_ROOT), ("storage_path", DATA_ROOT),
                      ("log_directory", LOG_ROOT)):
        _under(config[key], root)
    if type(config.get("port")) is not int or not 1 <= config["port"] <= 65535:
        raise ValueError("Protected Gravitino runtime configuration has an invalid port")
    return server_home


def write_marker(runtime_data, conf_data, env_data, log_data):
    marker = {
        "schema_version": 1,
        "runtime_sha256": hashlib.sha256(runtime_data).hexdigest(),
        "conf_sha256": hashlib.sha256(conf_data).hexdigest(),
        "env_sha256": hashlib.sha256(env_data).hexdigest(),
        "log_sha256": hashlib.sha256(log_data).hexdigest(),
    }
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
    runtime_data = RUNTIME.read_bytes()
    conf_data = CONF.read_bytes()
    env_data = ENVIRONMENT.read_bytes()
    log_data = LOG_CONFIG.read_bytes()
    config = json.loads(runtime_data.decode("utf-8"))
    server_home = validate_runtime(config)
    write_marker(runtime_data, conf_data, env_data, log_data)
    command = [str(server_home / "bin" / "gravitino.sh"), "run"]
    environment = dict(os.environ)
    environment.update(JAVA_HOME=config["java_home"], GRAVITINO_HOME=str(server_home),
                       HOME=str(Path(config["data_directory"])))
    os.execve(command[0], command, environment)


if __name__ == "__main__":
    main()

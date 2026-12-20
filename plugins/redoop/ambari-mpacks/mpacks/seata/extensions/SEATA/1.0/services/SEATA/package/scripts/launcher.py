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

RUNTIME = Path("/etc/seata/ambari/runtime.json")
APPLICATION = Path("/etc/seata/ambari/application.yml")
MARKER = Path("/etc/seata/ambari/started.json")
ALLOWED = {
    "schema_version", "version", "java_home", "java_binary", "server_home",
    "application", "port", "node", "heap_size", "data_directory",
    "store_directory", "log_directory",
}
JAVA_ROOT = "/usr/lib/jvm/"
SEATA_ROOT = "/opt/ambari-mpacks/seata/"
CONFIG_ROOT = "/etc/seata/ambari/"
DATA_ROOT = "/var/lib/seata/"
LOG_ROOT = "/var/log/seata/"


def _under(value, root):
    if not isinstance(value, str) or not value:
        raise ValueError("Invalid protected Seata runtime path")
    path = Path(value)
    base = Path(root.rstrip("/"))
    if (not path.is_absolute() or ".." in path.parts
            or not (path == base or str(path).startswith(str(base) + "/"))):
        raise ValueError("Invalid protected Seata runtime path")
    return path


def validate_runtime(config):
    if not isinstance(config, dict) or set(config) != ALLOWED:
        raise ValueError("Invalid protected Seata runtime configuration")
    if type(config.get("schema_version")) is not int or config["schema_version"] != 1:
        raise ValueError("Invalid protected Seata runtime configuration")
    if config.get("version") != "2.5.0":
        raise ValueError("Protected Seata runtime configuration is for another version")
    java_home = _under(config["java_home"], JAVA_ROOT)
    java_binary = _under(config["java_binary"], JAVA_ROOT)
    if java_binary != java_home / "bin" / "java":
        raise ValueError("Protected Seata runtime configuration has a foreign Java binary")
    if not java_home.is_dir() or not java_binary.is_file() or not os.access(str(java_binary), os.X_OK):
        raise ValueError("The protected Seata JDK is not executable")
    server_home = _under(config["server_home"], SEATA_ROOT)
    if not (server_home / "target" / "seata-server.jar").is_file():
        raise ValueError("The protected Seata server jar is missing")
    if not (server_home / "lib").is_dir():
        raise ValueError("The protected Seata server library directory is missing")
    application = _under(config["application"], CONFIG_ROOT)
    if application != APPLICATION:
        raise ValueError("Protected Seata runtime configuration has a foreign application.yml")
    if not application.is_file():
        raise ValueError("The protected Seata application.yml is missing")
    for key, root in (("data_directory", DATA_ROOT), ("store_directory", DATA_ROOT),
                      ("log_directory", LOG_ROOT)):
        _under(config[key], root)
    if type(config.get("port")) is not int or not 1 <= config["port"] <= 65535:
        raise ValueError("Protected Seata runtime configuration has an invalid port")
    if type(config.get("node")) is not int or config["node"] <= 0:
        raise ValueError("Protected Seata runtime configuration has an invalid node id")
    if (not isinstance(config.get("heap_size"), str)
            or not re.fullmatch(r"[1-9][0-9]*[mMgG]", config["heap_size"])):
        raise ValueError("Protected Seata runtime configuration has an invalid heap size")
    return server_home


def write_marker(runtime_data, application_data):
    marker = {
        "schema_version": 1,
        "runtime_sha256": hashlib.sha256(runtime_data).hexdigest(),
        "application_sha256": hashlib.sha256(application_data).hexdigest(),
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


def java_command(config):
    server_home = validate_runtime(config)
    return [config["java_binary"],
            "-Dspring.config.location=" + str(APPLICATION),
            "-Dlogging.config=" + str(server_home / "conf" / "logback-spring.xml"),
            "-Dproduction.deploy.output=true",
            "-Dlog.home=" + config["log_directory"],
            "-Dloader.path=" + str(server_home / "lib"),
            "-Xms" + config["heap_size"],
            "-Xmx" + config["heap_size"],
            "-Dapp.name=seata-server",
            "-Dapp.home=" + str(server_home),
            "-Dbasedir=" + str(server_home),
            "-jar", str(server_home / "target" / "seata-server.jar"),
            "-n", str(config["node"])]


def main():
    runtime_data = RUNTIME.read_bytes()
    application_data = APPLICATION.read_bytes()
    config = json.loads(runtime_data.decode("utf-8"))
    command = java_command(config)
    write_marker(runtime_data, application_data)
    environment = dict(os.environ)
    environment.update(JAVA_HOME=config["java_home"], HOME="/var/lib/seata")
    os.execve(command[0], command, environment)


if __name__ == "__main__":
    main()

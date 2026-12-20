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
import pwd
import re
import shlex
import socket
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

from content_files import transaction as configuration_transaction
from content_formats import parse_properties
from gravitino_archive import install_archive, require_x86_64
from managed_runtime import (directory, download, host_value, no_links, owned_file,
                             port_value, reload_units, result, unit)
from native_config import ConfigurationError, render_properties, section
from observations import atomic_json, unit_observation, validate_request
from verified_archive import digest_file, verify_install

VERSION = "1.3.0"
SOURCE_URL = "https://github.com/apache/gravitino/releases/download/v1.3.0/gravitino-1.3.0-bin.tar.gz"
SOURCE_SHA512 = "96f53b7dbbc95a80e29d6878be145f8de6d76c84f037f00668d24074a932f1e7bafcf9d147733743de38359b1da2af32e5ed259b1819b5c0f6bde8164cd9fe6e"
ARCHIVE_PREFIX = "gravitino-1.3.0-bin"
REQUIRED = [
    "bin/common.sh",
    "bin/gravitino.sh",
    "conf/gravitino.conf",
    "conf/gravitino-env.sh",
    "conf/log4j2.properties",
]
ARCHIVE_LIMIT = 2 * 1024 ** 3
EXPANDED_LIMIT = 8 * 1024 ** 3

HOME = Path("/opt/ambari-mpacks/gravitino") / VERSION
SERVER = HOME
CONF = Path("/etc/gravitino/ambari")
DATA_ROOT = Path("/var/lib/gravitino")
DATA = DATA_ROOT / "data"
STORAGE = DATA / "jdbc"
LOGS = Path("/var/log/gravitino")
RUNTIME = CONF / "runtime.json"
GRAVITINO_CONF = CONF / "gravitino.conf"
ENVIRONMENT = CONF / "gravitino-env.sh"
LOG_CONFIG = CONF / "log4j2.properties"
MARKER = CONF / "started.json"
LAUNCHER = CONF / "launcher.py"
UNIT = "ambari-gravitino.service"
JVM_ROOT = Path("/usr/lib/jvm")
DRIVER_CACHE = Path("/var/cache/ambari-mpacks/gravitino")

DEFAULT_CONF = """# Native Apache Gravitino 1.3.0 server configuration.
gravitino.server.shutdown.timeout = 3000
gravitino.catalog.cache.evictionIntervalMs = 3600000
gravitino.cache.enabled = true
gravitino.fetchFile.blockUnsafeRemoteUri = true
"""

RESERVED_PREFIXES = (
    "gravitino.authenticators",
    "gravitino.authenticator.",
)


class CheckFailure(Exception):
    def __init__(self, observation):
        self.observation = observation


def managed_path(value, base):
    if (not isinstance(value, str) or not re.fullmatch(r"/[A-Za-z0-9_./-]+", value)
            or ".." in Path(value).parts or not (value == base or value.startswith(base + "/"))):
        raise ValueError("Invalid managed Gravitino path")
    return Path(value)


def heap_value(value, label):
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,5}[mMgG]", value):
        raise ValueError("Invalid Gravitino " + label)
    return value


def java_home_value(value):
    if value in (None, ""):
        return None
    if not isinstance(value, str) or ".." in Path(value).parts:
        raise ValueError("Invalid Gravitino JDK path")
    path = Path(value)
    if not str(path).startswith(str(JVM_ROOT) + "/") or not re.fullmatch(r"/[A-Za-z0-9_./-]+", str(path)):
        raise ValueError("Gravitino JDK path must be a directory under /usr/lib/jvm")
    return path


def external_store(parameters):
    url = parameters.get("jdbc_url") or ""
    driver = parameters.get("jdbc_driver") or ""
    user = parameters.get("jdbc_user") or ""
    password = parameters.get("jdbc_password") or ""
    driver_url = parameters.get("jdbc_driver_url") or ""
    driver_sha512 = parameters.get("jdbc_driver_sha512") or ""
    for value, label in ((url, "JDBC URL"), (driver, "JDBC driver class"),
                         (user, "JDBC user"), (driver_url, "JDBC driver URL")):
        if not isinstance(value, str) or "\r" in value or "\n" in value or "\x00" in value:
            raise ValueError("Invalid Gravitino " + label)
    if not isinstance(password, str) or "\r" in password or "\n" in password or "\x00" in password:
        raise ValueError("Invalid Gravitino JDBC password")
    if not url:
        if driver or user or password or driver_url or driver_sha512:
            raise ValueError("External JDBC settings require a JDBC URL")
        return {"external": False}
    if not re.match(r"^jdbc:(mysql|postgresql)://", url):
        raise ValueError("Gravitino external JDBC URL must be MySQL-compatible or PostgreSQL")
    if not driver or not user or not password:
        raise ValueError("External JDBC requires driver, user and password")
    if not driver_url or not driver_sha512:
        raise ValueError("External JDBC requires a pinned driver jar URL and SHA-512")
    if not driver_url.startswith("https://"):
        raise ValueError("Gravitino JDBC driver URL must use HTTPS")
    if not re.fullmatch(r"[0-9a-f]{128}", driver_sha512):
        raise ValueError("Invalid Gravitino JDBC driver SHA-512")
    parsed = urllib.parse.urlsplit(driver_url)
    filename = Path(parsed.path).name
    if not re.fullmatch(r"[A-Za-z0-9._-]+\.jar", filename):
        raise ValueError("Gravitino JDBC driver URL must name a jar")
    return {"external": True, "url": url, "driver": driver, "user": user,
            "password": password, "driver_url": driver_url,
            "driver_sha512": driver_sha512, "driver_filename": filename}


AGENT_TOKEN = r"[A-Za-z0-9_.:@-]+"
AGENT_PATH = r"/[A-Za-z0-9_./-]+"


def _agent_switch(parameters, name, default):
    value = parameters.get(name, default)
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("true", "false"):
            return lowered == "true"
    raise ValueError("Invalid Gravitino agent switch: " + name)


def _agent_string(parameters, name, default, label, allow_empty=False, pattern=AGENT_TOKEN):
    value = parameters.get(name, default)
    if value is None:
        value = default
    if not isinstance(value, str):
        raise ValueError("Invalid Gravitino " + label)
    if value == "":
        if allow_empty:
            return ""
        raise ValueError("Gravitino " + label + " is required")
    if len(value) > 255 or not re.fullmatch(pattern, value):
        raise ValueError("Invalid Gravitino " + label)
    return value


def _agent_path(parameters, name, default, label, allow_empty=False):
    value = _agent_string(parameters, name, default, label, allow_empty, AGENT_PATH)
    if value and (not Path(value).is_absolute() or ".." in Path(value).parts):
        raise ValueError("Invalid Gravitino " + label)
    return value


def _agent_port(parameters, name, default, label):
    value = parameters.get(name, default)
    if value is None:
        value = default
    if isinstance(value, int) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str):
        raise ValueError("Invalid Gravitino " + label)
    try:
        return port_value(value)
    except ValueError:
        raise ValueError("Invalid Gravitino " + label)


def _agent_host(parameters, name, default, label):
    value = _agent_string(parameters, name, default, label)
    try:
        return host_value(value)
    except ValueError:
        raise ValueError("Invalid Gravitino " + label)


def _agent_backends(parameters, name, default, label):
    value = parameters.get(name, default)
    if value is None:
        value = default
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Gravitino " + label + " is required")
    result = []
    for item in value.split(","):
        endpoint = item.strip()
        host, separator, port = endpoint.rpartition(":")
        if not endpoint or not separator or not host or not port:
            raise ValueError("Invalid Gravitino " + label)
        try:
            result.append(host_value(host) + ":" + str(port_value(port)))
        except ValueError:
            raise ValueError("Invalid Gravitino " + label)
    return ",".join(result)


def monitoring_settings(parameters, host):
    short_host = host.split(".", 1)[0]
    default_instance = short_host + "-gravitino"
    pinpoint_enabled = _agent_switch(parameters, "pinpoint_enabled", True)
    skywalking_enabled = _agent_switch(parameters, "skywalking_enabled", True)
    pinpoint = {
        "enabled": pinpoint_enabled,
        "agent_jar": _agent_path(
            parameters, "pinpoint_agent_jar",
            "/opt/pinpoint-agent/4.0.1/pinpoint-bootstrap-4.0.1.jar",
            "Pinpoint agent jar", allow_empty=not pinpoint_enabled),
        "service_name": _agent_string(
            parameters, "pinpoint_service_name", "GRAVITINO", "Pinpoint service name"),
        "application_name": _agent_string(
            parameters, "pinpoint_application_name", "GRAVITINO", "Pinpoint application name"),
        "agent_id": _agent_string(
            parameters, "pinpoint_agent_id", "", "Pinpoint agent id",
            allow_empty=True) or default_instance,
        "collector_host": _agent_host(
            parameters, "pinpoint_collector_host", "node1.ambari-cluster.local",
            "Pinpoint collector host"),
        "agent_port": _agent_port(
            parameters, "pinpoint_agent_port", "9991", "Pinpoint agent port"),
        "metadata_port": _agent_port(
            parameters, "pinpoint_metadata_port", "9991", "Pinpoint metadata port"),
        "stat_port": _agent_port(
            parameters, "pinpoint_stat_port", "9992", "Pinpoint stat port"),
        "span_port": _agent_port(
            parameters, "pinpoint_span_port", "9993", "Pinpoint span port"),
        "profile": _agent_string(
            parameters, "pinpoint_profile", "release", "Pinpoint profile"),
    }
    skywalking = {
        "enabled": skywalking_enabled,
        "agent_jar": _agent_path(
            parameters, "skywalking_agent_jar",
            "/opt/skywalking-agent/9.8.0/skywalking-agent.jar",
            "SkyWalking agent jar", allow_empty=not skywalking_enabled),
        "service_name": _agent_string(
            parameters, "skywalking_service_name", "GRAVITINO", "SkyWalking service name"),
        "collector_backend_services": _agent_backends(
            parameters, "skywalking_collector_backend_services",
            "node1.ambari-cluster.local:11800", "SkyWalking collector backend services"),
        "instance_name": _agent_string(
            parameters, "skywalking_instance_name", "", "SkyWalking instance name",
            allow_empty=True) or default_instance,
        "namespace": _agent_string(
            parameters, "skywalking_namespace", "", "SkyWalking namespace", allow_empty=True),
    }
    return {"pinpoint": pinpoint, "skywalking": skywalking}


def verify_agent_files(monitoring):
    for label, agent in (("Pinpoint", monitoring["pinpoint"]),
                         ("SkyWalking", monitoring["skywalking"])):
        if agent["enabled"] and not Path(agent["agent_jar"]).is_file():
            raise ValueError("Gravitino %s agent jar is missing: %s"
                             % (label, agent["agent_jar"]))


def settings(parameters):
    role = parameters.get("component")
    if role not in {"server", "check"}:
        raise ValueError("Unknown Gravitino component")
    host = host_value(parameters.get("server_host"))
    assigned = host_value(parameters.get("hostname"))
    if assigned != host:
        raise ValueError("Gravitino operations must execute on the assigned GRAVITINO_SERVER host")
    return {
        "role": role,
        "host": host,
        "port": port_value(parameters.get("server_port")),
        "data": managed_path(parameters.get("data_directory"), "/var/lib/gravitino"),
        "logs": managed_path(parameters.get("log_directory"), "/var/log/gravitino"),
        "heap": heap_value(parameters.get("heap_size"), "heap size"),
        "metaspace": heap_value(parameters.get("metaspace_size"), "metaspace size"),
        "java_home": java_home_value(parameters.get("java_home")),
        "store": external_store(parameters),
        "monitoring": monitoring_settings(parameters, host),
    }


def java_environment():
    ignored = {
        "CLASSPATH", "PYTHONPATH", "PYTHONHOME", "JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS",
        "JDK_JAVA_OPTIONS", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
        "http_proxy", "https_proxy", "all_proxy", "no_proxy",
    }
    return {key: value for key, value in os.environ.items() if key not in ignored}


def java_version_parts(text):
    first = next((line for line in text.splitlines() if line.strip()), "")
    match = re.search(r'version "([^"]+)"', first)
    if not match:
        raise ValueError("Unrecognized Java version output")
    version = match.group(1)
    if version.startswith("1."):
        fields = version.split(".")
        if len(fields) < 2 or not fields[1].isdigit():
            raise ValueError("Unrecognized Java version output")
        major = int(fields[1])
    else:
        lead = re.match(r"(\d+)", version)
        if not lead:
            raise ValueError("Unrecognized Java version output")
        major = int(lead.group(1))
    return version, major


def java_version(binary):
    completed = subprocess.run([str(binary), "-version"], stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, timeout=30, check=False,
                               universal_newlines=True, env=java_environment())
    if completed.returncode != 0:
        raise ValueError("Gravitino JDK version command failed")
    return java_version_parts(completed.stdout or "")


def jdk_info(java_home=None):
    if java_home is not None:
        candidates = [Path(java_home)]
    else:
        try:
            candidates = sorted((path for path in JVM_ROOT.iterdir() if (path / "bin" / "java").is_file()),
                                key=lambda path: (0 if "17" in path.name else 1, path.name))
        except OSError:
            candidates = []
    for path in candidates:
        binary = path / "bin" / "java"
        if not binary.is_file():
            continue
        try:
            version, major = java_version(binary)
        except (OSError, subprocess.SubprocessError, ValueError):
            continue
        if major == 17:
            return {"java_home": str(Path(path)), "java_binary": str(binary),
                    "version": version, "major": major}
    raise ValueError("Gravitino 1.3.0 requires JDK 17")


def render_conf(parameters, host, port, storage, store):
    values = section(parameters, "gravitino-conf")
    if set(values) - {"content"}:
        raise ConfigurationError("This configuration type accepts only content: gravitino-conf")
    source = values.get("content", DEFAULT_CONF)
    if not isinstance(source, str) or not source.strip():
        raise ConfigurationError("Gravitino gravitino.conf content is required")
    if "{{" in source or "}}" in source:
        raise ConfigurationError("Unresolved Ambari placeholder in gravitino-conf")
    try:
        document = parse_properties(source)
    except Exception:
        raise ConfigurationError("Invalid native properties content: gravitino-conf")
    for key in list(document):
        if not isinstance(key, str):
            raise ConfigurationError("Invalid property name in gravitino-conf")
        if key.startswith(RESERVED_PREFIXES):
            raise ConfigurationError("Unsupported Gravitino security setting: gravitino-conf/" + key)
        if key == "gravitino.authorization.enable" and str(document[key]).lower() != "false":
            raise ConfigurationError("Gravitino authorization is not implemented: gravitino-conf/" + key)
    managed = {
        "gravitino.server.webserver.host": host,
        "gravitino.server.webserver.httpPort": str(port),
        "gravitino.entity.store": "relational",
        "gravitino.entity.store.relational": "JDBCBackend",
        "gravitino.entity.store.relational.storagePath": str(storage),
        "gravitino.auxService.names": "",
        "gravitino.authorization.enable": "false",
    }
    if store["external"]:
        managed.update({
            "gravitino.entity.store.relational.jdbcUrl": store["url"],
            "gravitino.entity.store.relational.jdbcDriver": store["driver"],
            "gravitino.entity.store.relational.jdbcUser": store["user"],
            "gravitino.entity.store.relational.jdbcPassword": store["password"],
        })
    else:
        managed.update({
            "gravitino.entity.store.relational.jdbcUrl": "jdbc:h2",
            "gravitino.entity.store.relational.jdbcDriver": "org.h2.Driver",
            "gravitino.entity.store.relational.jdbcUser": "gravitino",
            "gravitino.entity.store.relational.jdbcPassword": "gravitino",
        })
    existing = set(document)
    for key in managed:
        parts = key.split(".")
        for index in range(1, len(parts)):
            parent = ".".join(parts[:index])
            if parent in existing:
                raise ConfigurationError("Ambiguous property in gravitino-conf: " + parent)
        if any(other.startswith(key + ".") for other in existing):
            raise ConfigurationError("Ambiguous property in gravitino-conf: " + key)
    for key, value in managed.items():
        if key in document and str(document[key]) != value:
            raise ConfigurationError("Property is managed by Basic Settings: gravitino-conf/" + key)
        document[key] = value
    rendered = render_properties(document)
    try:
        verified = parse_properties(rendered)
    except Exception:
        raise ConfigurationError("Invalid rendered properties content: gravitino-conf")
    for key, value in managed.items():
        if str(verified.get(key)) != value:
            raise ConfigurationError("Managed setting did not survive rendering: gravitino-conf/" + key)
    return rendered


def render_environment(jdk, heap, metaspace, monitoring, log_directory):
    lines = [
        "# Managed by the Ambari Gravitino service definition.",
        "export JAVA_HOME=" + shlex.quote(jdk["java_home"]),
        "export GRAVITINO_MEM=" + shlex.quote("-Xms" + heap + " -Xmx" + heap
                                              + " -XX:MaxMetaspaceSize=" + metaspace),
        "export GRAVITINO_VERSION=" + shlex.quote(VERSION),
    ]
    options = []
    pinpoint = monitoring["pinpoint"]
    if pinpoint["enabled"]:
        options.extend([
            "-javaagent:" + pinpoint["agent_jar"],
            "-Dpinpoint.serviceName=" + pinpoint["service_name"],
            "-Dpinpoint.applicationName=" + pinpoint["application_name"],
            "-Dpinpoint.agentId=" + pinpoint["agent_id"],
            "-Dpinpoint.profiler.profiles.active=" + pinpoint["profile"],
            "-Dprofiler.transport.grpc.collector.ip=" + pinpoint["collector_host"],
            "-Dprofiler.transport.grpc.agent.collector.port=" + str(pinpoint["agent_port"]),
            "-Dprofiler.transport.grpc.metadata.collector.port=" + str(pinpoint["metadata_port"]),
            "-Dprofiler.transport.grpc.stat.collector.port=" + str(pinpoint["stat_port"]),
            "-Dprofiler.transport.grpc.span.collector.port=" + str(pinpoint["span_port"]),
        ])
    skywalking = monitoring["skywalking"]
    if skywalking["enabled"]:
        options.append("-javaagent:" + skywalking["agent_jar"])
        lines.extend([
            "export SW_AGENT_NAME=" + shlex.quote(skywalking["service_name"]),
            "export SW_AGENT_INSTANCE_NAME=" + shlex.quote(skywalking["instance_name"]),
            "export SW_AGENT_COLLECTOR_BACKEND_SERVICES="
            + shlex.quote(skywalking["collector_backend_services"]),
            "export SW_AGENT_NAMESPACE=" + shlex.quote(skywalking["namespace"]),
            "export SW_LOGGING_DIR="
            + shlex.quote(str(Path(log_directory) / "skywalking-agent")),
        ])
    lines.append("export GRAVITINO_DEBUG_OPTS=" + shlex.quote(" ".join(options)))
    return "\n".join(lines) + "\n"


def runtime_configuration(parameters):
    current = settings(parameters)
    jdk = jdk_info(current["java_home"])
    storage = current["data"] / "data" / "jdbc"
    conf = render_conf(parameters, current["host"], current["port"], storage, current["store"])
    environment = render_environment(jdk, current["heap"], current["metaspace"],
                                     current["monitoring"], current["logs"])
    runtime = {
        "schema_version": 1,
        "version": VERSION,
        "java_home": jdk["java_home"],
        "java_binary": jdk["java_binary"],
        "server_home": str(SERVER),
        "port": current["port"],
        "heap_size": current["heap"],
        "metaspace_size": current["metaspace"],
        "data_directory": str(current["data"]),
        "storage_path": str(storage),
        "log_directory": str(current["logs"]),
        "conf_file": str(GRAVITINO_CONF),
        "env_file": str(ENVIRONMENT),
        "log_config": str(LOG_CONFIG),
    }
    try:
        log_config = (SERVER / "conf" / "log4j2.properties").read_text(encoding="utf-8")
    except OSError:
        raise ValueError("Installed Gravitino log4j2.properties is missing")
    if not log_config.strip() or "{{" in log_config or "}}" in log_config:
        raise ValueError("Installed Gravitino log4j2.properties is empty or unresolved")
    return current, jdk, runtime, conf, environment, log_config


def configuration_current():
    return (hashlib.sha256(RUNTIME.read_bytes()).hexdigest(),
            hashlib.sha256(GRAVITINO_CONF.read_bytes()).hexdigest(),
            hashlib.sha256(ENVIRONMENT.read_bytes()).hexdigest(),
            hashlib.sha256(LOG_CONFIG.read_bytes()).hexdigest())


def configuration_applied():
    try:
        marker = json.loads(MARKER.read_text(encoding="utf-8"))
        runtime_digest, conf_digest, env_digest, log_digest = configuration_current()
    except (OSError, ValueError):
        return False
    return (isinstance(marker, dict)
            and set(marker) == {"schema_version", "runtime_sha256", "conf_sha256", "env_sha256", "log_sha256"}
            and type(marker.get("schema_version")) is int and marker["schema_version"] == 1
            and marker.get("runtime_sha256") == runtime_digest
            and marker.get("conf_sha256") == conf_digest
            and marker.get("env_sha256") == env_digest
            and marker.get("log_sha256") == log_digest)


def installed():
    software = verify_install(HOME, "gravitino", VERSION, SOURCE_SHA512, REQUIRED)
    launch = SERVER / "bin" / "gravitino.sh"
    no_links(launch)
    if not os.access(str(launch), os.X_OK):
        raise ValueError("Installed Gravitino launch script is not executable")
    return software


def install_driver(store):
    if not store["external"]:
        return None
    filename = store["driver_filename"]
    digest = store["driver_sha512"]
    cache = DRIVER_CACHE / filename
    no_links(cache)
    if cache.exists():
        if digest_file(cache, "sha512") != digest:
            raise ValueError("Cached Gravitino JDBC driver differs from its pinned digest")
    else:
        directory(DRIVER_CACHE, "root", 0o755)
        with tempfile.TemporaryDirectory(prefix=".gravitino-driver-", dir=str(DRIVER_CACHE)) as work:
            temporary = Path(work) / filename
            download(store["driver_url"], temporary, digest)
            os.replace(str(temporary), str(cache))
    target = SERVER / "libs" / filename
    directory(target.parent, "root", 0o755)
    with tempfile.TemporaryDirectory(prefix=".gravitino-driver-", dir=str(target.parent)) as work:
        temporary = Path(work) / filename
        with cache.open("rb") as source, temporary.open("xb") as destination:
            while True:
                block = source.read(1024 * 1024)
                if not block:
                    break
                destination.write(block)
            destination.flush()
            os.fsync(destination.fileno())
        os.chmod(str(temporary), 0o644)
        if digest_file(temporary, "sha512") != digest:
            raise ValueError("Copied Gravitino JDBC driver differs from its pinned digest")
        os.replace(str(temporary), str(target))
    return {"filename": filename, "sha512": digest}


def install(parameters):
    current = settings(parameters)
    if current["role"] != "server":
        raise ValueError("Only the GRAVITINO_SERVER can install the software")
    source = parameters.get("source_url")
    if source not in (None, "") and (not isinstance(source, str) or not source.startswith("https://")):
        raise ValueError("Gravitino optional mirror URL must use HTTPS")
    require_x86_64()
    jdk = jdk_info(current["java_home"])
    distribution = install_archive(
        "gravitino", VERSION, source or SOURCE_URL, SOURCE_SHA512, ARCHIVE_PREFIX, REQUIRED,
        maximum_archive=ARCHIVE_LIMIT, maximum_expanded=EXPANDED_LIMIT)
    return {"software": installed(), "jdk": jdk, "distribution": distribution}


def configure(parameters):
    current, jdk, runtime, conf, environment, log_config = runtime_configuration(parameters)
    if current["role"] != "server":
        raise ValueError("Only the GRAVITINO_SERVER can configure the service")
    verify_agent_files(current["monitoring"])
    software = installed()
    driver = install_driver(current["store"])
    for path in (DATA_ROOT, DATA, STORAGE, LOGS, CONF, Path(runtime["data_directory"]),
                 Path(runtime["storage_path"]), Path(runtime["log_directory"])):
        directory(path, "gravitino")
    if current["monitoring"]["skywalking"]["enabled"]:
        directory(current["logs"] / "skywalking-agent", "gravitino")

    def validate_staged(staged):
        try:
            parsed = parse_properties(staged["gravitino.conf"].read_text(encoding="utf-8"))
        except Exception:
            raise ConfigurationError("Invalid native properties content: gravitino-conf")
        if parsed.get("gravitino.server.webserver.httpPort") != str(runtime["port"]):
            raise ConfigurationError("Staged gravitino.conf lost the managed server port")

    runtime_text = json.dumps(runtime, sort_keys=True)
    with configuration_transaction(CONF, {"gravitino.conf": conf,
                                          "gravitino-env.sh": environment,
                                          "log4j2.properties": log_config,
                                          "runtime.json": runtime_text},
                                   validate_staged, "gravitino") as receipt:
        pass
    owned_file(LAUNCHER, Path(__file__).with_name("launcher.py").read_text(encoding="utf-8"),
               "gravitino", 0o500)
    unit(UNIT, "gravitino", "/usr/libexec/platform-python",
         {"PYTHONDONTWRITEBYTECODE": "1", "JAVA_HOME": runtime["java_home"],
          "GRAVITINO_HOME": runtime["server_home"],
          "GRAVITINO_CONF_DIR": str(CONF),
          "GRAVITINO_LOG_DIR": runtime["log_directory"]},
         DATA_ROOT, str(LAUNCHER))
    reload_units()
    return {
        "server": current["host"],
        "port": runtime["port"],
        "version": software["version"],
        "jdk_version": jdk["version"],
        "data_directory": runtime["data_directory"],
        "storage_path": runtime["storage_path"],
        "log_directory": runtime["log_directory"],
        "store": "external-jdbc" if current["store"]["external"] else "embedded-h2",
        "driver": driver,
        "gravitino_conf_sha256": receipt["gravitino.conf"],
        "environment_sha256": receipt["gravitino-env.sh"],
        "log_config_sha256": receipt["log4j2.properties"],
        "configuration_applied": configuration_applied(),
    }


def port_open(host, port, timeout=2):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def http_json(host, port, path, timeout=10):
    url = "http://%s:%d%s" % (host, port, path)
    request = urllib.request.Request(
        url, headers={"Accept": "application/vnd.gravitino.v1+json",
                      "Content-Type": "application/json"})
    with urllib.request.build_opener(NoRedirect()).open(request, timeout=timeout) as response:
        payload = response.read(1024 * 1024 + 1)
        if response.status != 200 or len(payload) > 1024 * 1024:
            raise ValueError("Invalid bounded Gravitino API response")
    value = json.loads(payload)
    if not isinstance(value, dict):
        raise ValueError("Expected a Gravitino API object")
    return value


def api_version(host, port):
    value = http_json(host, port, "/api/version")

    def find(item):
        if isinstance(item, dict):
            for key, nested in item.items():
                if key == "version" and isinstance(nested, str):
                    return nested
                found = find(nested)
                if found:
                    return found
        return None

    version = find(value)
    if version is None:
        raise ValueError("Gravitino API version response has no version")
    return version


def wait_ready(host, port, seconds=90):
    deadline = time.monotonic() + seconds
    last_unit = None
    last_error = None
    while time.monotonic() <= deadline:
        if configuration_applied():
            try:
                state = unit_observation(UNIT, None)
                last_unit = state
                if state.get("active_state") == "active" and port_open(host, port, 2):
                    if api_version(host, port) == VERSION:
                        return True
            except Exception as error:
                last_error = error
        time.sleep(0.5)
    details = {"stage": "start", "host": host, "port": port,
               "configuration_error": "Gravitino did not become ready after start on %s:%d" % (host, port)}
    if last_unit is not None:
        details["systemd"] = last_unit
    if last_error is not None:
        details["error_type"] = type(last_error).__name__
    raise CheckFailure(details)


def safe_message(prefix, error):
    text = str(error).strip()
    return (prefix + ": " + text)[:512] if text else prefix


def check(request):
    parameters = request["parameters"]
    current = settings(parameters)
    if current["role"] != "check":
        raise ValueError("Only the Gravitino service check can verify the service")
    host, port = current["host"], current["port"]
    try:
        software = installed()
    except Exception as error:
        raise CheckFailure({"stage": "software", "host": host, "error_type": type(error).__name__,
                            "configuration_error": safe_message("Gravitino software verification failed on " + host, error)})
    try:
        verify_agent_files(current["monitoring"])
        expected, jdk, expected_runtime, expected_conf, expected_env, expected_log = runtime_configuration(parameters)
    except Exception as error:
        raise CheckFailure({"stage": "configuration", "host": host, "error_type": type(error).__name__,
                            "configuration_error": safe_message("Gravitino configuration verification failed on " + host, error)})
    try:
        current_runtime = RUNTIME.read_bytes()
        current_conf = GRAVITINO_CONF.read_bytes()
        current_env = ENVIRONMENT.read_bytes()
        current_log = LOG_CONFIG.read_bytes()
    except OSError:
        raise CheckFailure({"stage": "configuration", "host": host,
                            "configuration_error": "Gravitino runtime configuration is not installed on " + host})
    if current_runtime != json.dumps(expected_runtime, sort_keys=True).encode("utf-8"):
        raise CheckFailure({"stage": "configuration", "host": host,
                            "configuration_error": "Gravitino saved runtime configuration has not been applied on " + host})
    if current_conf != expected_conf.encode("utf-8"):
        raise CheckFailure({"stage": "configuration", "host": host,
                            "configuration_error": "Gravitino saved gravitino.conf has not been applied on " + host})
    if current_env != expected_env.encode("utf-8"):
        raise CheckFailure({"stage": "configuration", "host": host,
                            "configuration_error": "Gravitino saved gravitino-env.sh has not been applied on " + host})
    if current_log != expected_log.encode("utf-8"):
        raise CheckFailure({"stage": "configuration", "host": host,
                            "configuration_error": "Gravitino saved log4j2.properties has not been applied on " + host})
    if not configuration_applied():
        raise CheckFailure({"stage": "configuration", "host": host,
                            "configuration_error": "Gravitino has not loaded the saved configuration on " + host + "; restart the service"})
    try:
        state = unit_observation(UNIT, None)
    except Exception as error:
        raise CheckFailure({"stage": "systemd", "host": host, "error_type": type(error).__name__,
                            "configuration_error": "Systemd could not report the Gravitino unit on " + host})
    if state.get("active_state") != "active":
        raise CheckFailure({"stage": "systemd", "host": host, "systemd": state,
                            "configuration_error": "Gravitino unit is not active on " + host})
    if not port_open(host, port, 10):
        raise CheckFailure({"stage": "port", "host": host, "port": port,
                            "configuration_error": "Gravitino port is not reachable on %s:%d" % (host, port)})
    try:
        version = api_version(host, port)
        metalakes = http_json(host, port, "/api/metalakes")
    except Exception as error:
        raise CheckFailure({"stage": "api", "host": host, "port": port, "error_type": type(error).__name__,
                            "configuration_error": safe_message("Gravitino API verification failed on %s:%d" % (host, port), error)})
    if version != VERSION:
        raise CheckFailure({"stage": "api", "host": host, "port": port,
                            "configuration_error": "Gravitino API version %s differs from %s on %s" % (version, VERSION, host)})
    return {
        "host": host,
        "port": port,
        "version": software["version"],
        "jdk": {"version": jdk["version"], "major": jdk["major"]},
        "systemd": state,
        "configuration_applied": True,
        "store": "external-jdbc" if expected["store"]["external"] else "embedded-h2",
        "api": {"version": version, "metalakes": len(metalakes.get("identifiers", []))},
    }


def version_check(parameters):
    current = settings(parameters)
    if current["role"] != "server":
        raise ValueError("Only the GRAVITINO_SERVER can report its version")
    software = installed()
    jdk = jdk_info(current["java_home"])
    verify_agent_files(current["monitoring"])
    expected, _, expected_runtime, expected_conf, expected_env, expected_log = runtime_configuration(parameters)
    try:
        current_runtime = RUNTIME.read_bytes()
        current_conf = GRAVITINO_CONF.read_bytes()
        current_env = ENVIRONMENT.read_bytes()
        current_log = LOG_CONFIG.read_bytes()
    except OSError:
        raise CheckFailure({"stage": "configuration", "host": current["host"],
                            "configuration_error": "Gravitino runtime configuration is not installed on " + current["host"]})
    if (current_runtime != json.dumps(expected_runtime, sort_keys=True).encode("utf-8")
            or current_conf != expected_conf.encode("utf-8")
            or current_env != expected_env.encode("utf-8")
            or current_log != expected_log.encode("utf-8")):
        raise CheckFailure({"stage": "configuration", "host": current["host"],
                            "configuration_error": "Gravitino saved configuration differs from the current request on " + current["host"]})
    if not configuration_applied():
        raise CheckFailure({"stage": "configuration", "host": current["host"],
                            "configuration_error": "Gravitino has not loaded the saved configuration on " + current["host"] + "; restart the service"})
    state = unit_observation(UNIT, None)
    if state.get("active_state") != "active":
        raise CheckFailure({"stage": "systemd", "host": current["host"], "systemd": state,
                            "configuration_error": "Gravitino unit is not active on " + current["host"]})
    version = api_version(current["host"], current["port"])
    if version != VERSION:
        raise CheckFailure({"stage": "api", "host": current["host"], "port": current["port"],
                            "configuration_error": "Gravitino API version %s differs from %s" % (version, VERSION)})
    return {"software": software, "jdk": jdk, "systemd": state,
            "configuration_applied": True, "api_version": version}


def execute(request):
    parameters, action = request["parameters"], request["action"]
    current = settings(parameters)
    if action == "install":
        if current["role"] != "server":
            raise ValueError("Only the GRAVITINO_SERVER can install the software")
        return install(parameters)
    if action == "version":
        return version_check(parameters)
    if action == "configure":
        if current["role"] != "server":
            raise ValueError("Only the GRAVITINO_SERVER can configure the service")
        return {"configuration": configure(parameters)}
    if action == "check":
        if current["role"] != "check":
            raise ValueError("Only the Gravitino service check can verify the service")
        return {"service": check(request)}
    if current["role"] != "server" or action not in {"start", "stop", "status"}:
        raise ValueError("Unsupported Gravitino action")
    host, port = current["host"], current["port"]
    if action == "status":
        state = unit_observation(UNIT, None)
        if state["active_state"] != "active":
            raise RuntimeError("Gravitino is not active")
        return {"systemd": state, "configuration_applied": configuration_applied()}
    if action == "start":
        verify_agent_files(current["monitoring"])
        observed = unit_observation(UNIT, None)
        if observed["active_state"] == "active":
            if configuration_applied() and port_open(host, port, 2):
                return {"systemd": observed, "configuration_applied": True, "port": True}
            unit_observation(UNIT, "stop")
        else:
            if observed["active_state"] not in {"inactive", "failed"}:
                unit_observation(UNIT, "stop")
            if port_open(host, port, 2):
                raise CheckFailure({"stage": "port", "host": host, "port": port,
                                    "configuration_error": "Gravitino port %d is already in use on %s by a process not managed by Ambari"
                                                           % (port, host)})
        started = unit_observation(UNIT, "start")
        wait_ready(host, port)
        return {"systemd": started, "configuration_applied": True, "port": True}
    if action == "stop":
        observed = unit_observation(UNIT, None)
        if observed["active_state"] in {"inactive", "failed"}:
            return {"systemd": observed, "already_stopped": True}
        return {"systemd": unit_observation(UNIT, "stop")}
    raise ValueError("Unsupported Gravitino action")


def describe(error):
    if isinstance(error, CheckFailure):
        observation = dict(error.observation)
    else:
        observation = {"error_type": type(error).__name__}
        message = str(error).strip()
        if message:
            observation["configuration_error"] = message[:512]
    if "configuration_error" not in observation:
        text = str(error).strip()
        if text:
            observation["configuration_error"] = text[:512]
        elif observation.get("stage"):
            observation["configuration_error"] = "Gravitino operation failed at stage " + str(observation["stage"])
        else:
            observation["configuration_error"] = "Gravitino operation failed"
    return observation


def main():
    import sys
    request = validate_request(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    try:
        value = result(request, "APPLIED", execute(request))
    except CheckFailure as error:
        value = result(request, "UNRESOLVED", describe(error))
        atomic_json(sys.argv[2], value)
        raise SystemExit(1)
    except Exception as error:
        value = result(request, "UNRESOLVED", describe(error))
        atomic_json(sys.argv[2], value)
        raise SystemExit(1)
    atomic_json(sys.argv[2], value)


if __name__ == "__main__":
    main()

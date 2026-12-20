"""Configuration and identity helpers for the Ambari Apache SeaTunnel service."""

import hashlib
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from managed_runtime import host_value, path_value, port_value
from native_config import ConfigurationError

SERVICE = "seatunnel"
SERVICE_NAME = "SEATUNNEL"
VERSION = "3.1.0"
SERVICE_VERSION = "3.1.0"
EXTENSION = "SEATUNNEL/1.0"

SOURCE_URL = (
    "https://archive.apache.org/dist/seatunnel/3.1.0/"
    "apache-seatunnel-3.1.0-bin.tar.gz"
)
SOURCE_SHA512 = (
    "ca855b7934c375146cdaec9ff0f86e030350210b1391c4fbebea10d472008046"
    "b4ca7d05bc4decd5fd2e5f8e57bcde22de79f26ad21bf2d00efbc018c5b613d8"
)
SOURCE_SHA256 = "d063b63add81c32cf15221acfbee77e2eeb0bd60dcdf7ff4b034ee1c624ebd36"
ARCHIVE_SIZE = 500404776
ARCHIVE_PREFIX = "apache-seatunnel-3.1.0"

INSTALL_ROOT = Path("/opt/ambari-mpacks/seatunnel")
INSTALL_HOME = INSTALL_ROOT / VERSION
CONFIG_DIR = INSTALL_HOME / "config"
REQUIRED_FILES = (
    "LICENSE",
    "NOTICE",
    "bin/seatunnel-cluster.sh",
    "bin/seatunnel.sh",
    "starter/seatunnel-starter.jar",
    "connectors/connector-fake-3.1.0.jar",
    "connectors/connector-console-3.1.0.jar",
)

STATE_DIR = Path("/var/lib/ambari-seatunnel")
RUNTIME = STATE_DIR / "runtime.json"
MARKER = STATE_DIR / "started.json"
UNIT = "ambari-seatunnel.service"

DEFAULT_HTTP_PORT = 18081
DEFAULT_HAZELCAST_PORT = 5801
DEFAULT_JVM_MIN_MB = 1024
DEFAULT_JVM_MAX_MB = 2048
DEFAULT_JOB_HISTORY_MINUTES = 1440
DEFAULT_CLUSTER_NAME = "seatunnel"
JVM_ROOT = Path("/usr/lib/jvm")

API_USER_MIN = 1
API_PASSWORD_MIN = 8
API_PASSWORD_MAX = 256
API_USERNAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
CLUSTER_NAME_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,63}")


def _integer(value, label, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ConfigurationError(label + " must be an integer")
    if isinstance(value, str):
        value = value.strip()
        if not re.fullmatch(r"[0-9]+", value):
            raise ConfigurationError(label + " must be an integer")
        value = int(value)
    if not minimum <= value <= maximum:
        raise ConfigurationError(
            label + " must be an integer between %d and %d" % (minimum, maximum)
        )
    return value


def _boolean(value, label):
    if isinstance(value, bool):
        return value
    if not isinstance(value, str) or value.strip().lower() not in ("true", "false"):
        raise ConfigurationError(label + " must be true or false")
    return value.strip().lower() == "true"


def _host(value, label):
    try:
        return host_value(value)
    except ValueError:
        raise ConfigurationError(label + " must be an explicitly assigned service hostname")


def _hosts(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ConfigurationError(label + " must be derived from assigned hosts")
    hosts = [part.strip() for part in value.split(",")]
    try:
        hosts = [host_value(host) for host in hosts]
    except ValueError:
        raise ConfigurationError(label + " contains an invalid hostname")
    if len(hosts) != len(set(hosts)):
        raise ConfigurationError(label + " contains duplicate hosts")
    return sorted(hosts)


def _port(value, label):
    try:
        return port_value(value)
    except ValueError:
        raise ConfigurationError(label + " must be an integer between 1 and 65535")


def _managed_path(value, label, roots):
    try:
        path = path_value(value, roots=roots)
    except ValueError:
        raise ConfigurationError(
            "seatunnel-env/%s must be an absolute path under %s" % (label, ", ".join(roots))
        )
    if str(path) in roots:
        raise ConfigurationError("seatunnel-env/%s must not be a filesystem root" % label)
    return str(path)


def _java_home(value):
    if value in (None, ""):
        return ""
    if (not isinstance(value, str) or not re.fullmatch(r"/[A-Za-z0-9_./-]+", value)
            or ".." in Path(value).parts
            or not value.startswith("/usr/lib/jvm/")):
        raise ConfigurationError("seatunnel-env/java_home must be a JDK directory under /usr/lib/jvm")
    if Path(value) == JVM_ROOT:
        raise ConfigurationError("seatunnel-env/java_home must name a JDK, not /usr/lib/jvm")
    return value


def source_url(value):
    if value is None:
        return SOURCE_URL
    if not isinstance(value, str):
        raise ConfigurationError("seatunnel-env/source_url must be an HTTP(S) URL")
    value = value.strip()
    if not value:
        return SOURCE_URL
    parts = urlsplit(value)
    if (parts.scheme not in ("http", "https") or not parts.netloc
            or parts.username or parts.password or parts.query or parts.fragment
            or not parts.path.endswith(".tar.gz")):
        raise ConfigurationError(
            "seatunnel-env/source_url must be a plain HTTP(S) .tar.gz URL without "
            "credentials, query string or fragment"
        )
    return value


def password(value, label, required):
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ConfigurationError(label + " must be a string")
    if any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise ConfigurationError(label + " must not contain control characters")
    if required:
        if not API_PASSWORD_MIN <= len(value) <= API_PASSWORD_MAX:
            raise ConfigurationError(
                label + " must contain %d to %d characters" % (API_PASSWORD_MIN, API_PASSWORD_MAX)
            )
        if value == "admin":
            raise ConfigurationError(label + " must not use the upstream default password")
    return value


def settings(parameters):
    if not isinstance(parameters, dict):
        raise ConfigurationError("SeaTunnel parameters must be an object")
    role = parameters.get("component")
    if role not in (None, "server", "check"):
        raise ConfigurationError("Unknown SeaTunnel component role")

    server_hosts = _hosts(parameters.get("server_hosts"), "seatunnel-env/server_hosts")
    local_host = _host(parameters.get("hostname"), "agent hostname")
    if role == "server" and local_host not in server_hosts:
        raise ConfigurationError("The SeaTunnel server placement differs from the assigned hosts")

    http_port = _port(
        parameters.get("http_port", str(DEFAULT_HTTP_PORT)),
        "seatunnel-env/http_port",
    )
    hazelcast_port = _port(
        parameters.get("hazelcast_port", str(DEFAULT_HAZELCAST_PORT)),
        "seatunnel-env/hazelcast_port",
    )
    if http_port == hazelcast_port:
        raise ConfigurationError(
            "seatunnel-env/http_port and hazelcast_port must be distinct"
        )

    jvm_min = _integer(
        parameters.get("jvm_min_mb", str(DEFAULT_JVM_MIN_MB)),
        "seatunnel-env/jvm_min_mb", 256, 65536,
    )
    jvm_max = _integer(
        parameters.get("jvm_max_mb", str(DEFAULT_JVM_MAX_MB)),
        "seatunnel-env/jvm_max_mb", 256, 65536,
    )
    if jvm_max < jvm_min:
        raise ConfigurationError(
            "seatunnel-env/jvm_max_mb must be greater than or equal to jvm_min_mb"
        )

    data_directory = _managed_path(
        parameters.get("data_directory", str(STATE_DIR)),
        "data_directory", ("/var/lib/",),
    )
    checkpoint = parameters.get("checkpoint_directory", "")
    if checkpoint in (None, ""):
        checkpoint = data_directory.rstrip("/") + "/checkpoint"
    checkpoint_directory = _managed_path(
        checkpoint, "checkpoint_directory", ("/var/lib/",)
    )

    auth_enabled = _boolean(
        parameters.get("api_enable_basic_auth", "true"),
        "seatunnel-env/api_enable_basic_auth",
    )
    api_username = parameters.get("api_username", "admin")
    if (not isinstance(api_username, str)
            or not API_USERNAME_PATTERN.fullmatch(api_username)):
        raise ConfigurationError(
            "seatunnel-env/api_username must be 1 to 64 letters, digits, dots, "
            "underscores or hyphens"
        )
    api_password = password(
        parameters.get("api_password", ""),
        "seatunnel-env/api_password", auth_enabled,
    )

    cluster_name = parameters.get("cluster_name", DEFAULT_CLUSTER_NAME)
    if (not isinstance(cluster_name, str)
            or not CLUSTER_NAME_PATTERN.fullmatch(cluster_name)):
        raise ConfigurationError(
            "seatunnel-env/cluster_name must start with a letter and contain only "
            "letters, digits, underscores or hyphens"
        )

    backup = parameters.get("backup_count", "")
    maximum_backup = max(0, len(server_hosts) - 1)
    if backup in (None, ""):
        backup_count = 0 if len(server_hosts) == 1 else 1
    else:
        backup_count = _integer(
            backup, "seatunnel-env/backup_count", 0, maximum_backup
        )

    history = _integer(
        parameters.get("job_history_expire_minutes", str(DEFAULT_JOB_HISTORY_MINUTES)),
        "seatunnel-env/job_history_expire_minutes", 1, 43200,
    )

    return {
        "server_hosts": server_hosts,
        "hostname": local_host,
        "http_port": http_port,
        "hazelcast_port": hazelcast_port,
        "data_directory": data_directory,
        "checkpoint_directory": checkpoint_directory,
        "jvm_min_mb": jvm_min,
        "jvm_max_mb": jvm_max,
        "java_home": _java_home(parameters.get("java_home", "")),
        "source_url": source_url(parameters.get("source_url", "")),
        "api_enable_basic_auth": auth_enabled,
        "api_username": api_username,
        "api_password": api_password,
        "cluster_name": cluster_name,
        "backup_count": backup_count,
        "job_history_expire_minutes": history,
    }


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


def java_environment():
    import os
    ignored = {
        "CLASSPATH", "PYTHONPATH", "PYTHONHOME", "JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS",
        "JDK_JAVA_OPTIONS", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
        "http_proxy", "https_proxy", "all_proxy", "no_proxy",
    }
    return {key: value for key, value in os.environ.items() if key not in ignored}


def java_version(binary):
    completed = subprocess.run(
        [str(binary), "-version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        timeout=30, check=False, universal_newlines=True, env=java_environment(),
    )
    if completed.returncode != 0:
        raise ValueError("SeaTunnel JDK version command failed")
    return java_version_parts(completed.stdout or "")


def jdk_info(java_home=None):
    if java_home:
        candidates = [Path(java_home)]
    else:
        try:
            candidates = sorted(
                (path for path in JVM_ROOT.iterdir() if (path / "bin" / "java").is_file()),
                key=lambda path: (0 if "17" in path.name else 1, path.name),
            )
        except OSError:
            candidates = []
    for path in candidates:
        binary = path / "bin" / "java"
        if not binary.is_file():
            continue
        try:
            version, major = java_version(binary)
            if major != 17:
                continue
        except (OSError, subprocess.SubprocessError, ValueError):
            continue
        resolved = Path(path).resolve()
        return {
            "java_home": str(resolved),
            "java_binary": str(resolved / "bin" / "java"),
            "version": version,
            "major": major,
        }
    raise ValueError("Apache SeaTunnel 3.1.0 package requires a JDK 17 runtime")


def configuration_digest(values, jdk):
    payload = {
        key: values[key] for key in (
            "server_hosts", "http_port", "hazelcast_port", "data_directory",
            "checkpoint_directory", "jvm_min_mb", "jvm_max_mb", "api_enable_basic_auth",
            "api_username", "cluster_name", "backup_count", "job_history_expire_minutes",
        )
    }
    payload["service"] = SERVICE
    payload["service_version"] = VERSION
    payload["configuration_schema"] = 1
    payload["java_home"] = jdk["java_home"]
    payload["java_version"] = jdk["version"]
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _quoted(value):
    return json.dumps(str(value), ensure_ascii=True)


def _member_list(values):
    return "\n".join(
        "          - %s" % _quoted("%s:%d" % (host, values["hazelcast_port"]))
        for host in values["server_hosts"]
    )


def _auth_lines(values):
    if not values["api_enable_basic_auth"]:
        return ""
    return (
        "      enable-basic-auth: true\n"
        "      basic-auth-username: %s\n"
        "      basic-auth-password: %s\n"
        % (_quoted(values["api_username"]), _quoted(values["api_password"]))
    )


def _seatunnel_yaml(values):
    return (
        "# Generated by the Ambari Apache SeaTunnel service definition.\n"
        "# Edit seatunnel-env in Ambari; local edits are not durable.\n"
        "seatunnel:\n"
        "  engine:\n"
        "    backup-count: %d\n"
        "    history-job-expire-minutes: %d\n"
        "    queue-type: blockingqueue\n"
        "    classloader-cache-mode: true\n"
        "    slot-service:\n"
        "      dynamic-slot: true\n"
        "    checkpoint:\n"
        "      interval: 10000\n"
        "      timeout: 60000\n"
        "      storage:\n"
        "        type: hdfs\n"
        "        max-retained: 3\n"
        "        plugin-config:\n"
        "          namespace: %s\n"
        "          storage.type: hdfs\n"
        '          fs.defaultFS: "file:///"\n'
        "    http:\n"
        "      enable-http: true\n"
        "      port: %d\n"
        "      enable-dynamic-port: false\n"
        "      enable-https: false\n"
        "%s"
        "    telemetry:\n"
        "      metric:\n"
        "        enabled: false\n"
        % (
            values["backup_count"], values["job_history_expire_minutes"],
            _quoted(values["checkpoint_directory"].rstrip("/") + "/"),
            values["http_port"], _auth_lines(values),
        )
    )


def _hazelcast_yaml(values, digest):
    return (
        "# Generated by the Ambari Apache SeaTunnel service definition.\n"
        "# Worker tags expose the saved Ambari configuration digest to service checks.\n"
        "hazelcast:\n"
        "  cluster-name: %s\n"
        "  network:\n"
        "    rest-api:\n"
        "      enabled: false\n"
        "    join:\n"
        "      multicast:\n"
        "        enabled: false\n"
        "      tcp-ip:\n"
        "        enabled: true\n"
        "        member-list:\n"
        "%s\n"
        "    port:\n"
        "      auto-increment: false\n"
        "      port: %d\n"
        "  member-attributes:\n"
        "    ambari_host:\n"
        "      type: string\n"
        "      value: %s\n"
        "    ambari_config_sha256:\n"
        "      type: string\n"
        "      value: %s\n"
        "  properties:\n"
        "    hazelcast.invocation.max.retry.count: 20\n"
        "    hazelcast.tcp.join.port.try.count: 30\n"
        "    hazelcast.operation.generic.thread.count: 50\n"
        "    hazelcast.logging.type: log4j2\n"
        "    hazelcast.heartbeat.failuredetector.type: phi-accrual\n"
        "    hazelcast.heartbeat.interval.seconds: 2\n"
        "    hazelcast.max.no.heartbeat.seconds: 180\n"
        "    hazelcast.heartbeat.phiaccrual.failuredetector.threshold: 10\n"
        "    hazelcast.heartbeat.phiaccrual.failuredetector.sample.size: 200\n"
        "    hazelcast.heartbeat.phiaccrual.failuredetector.min.std.dev.millis: 100\n"
        % (
            _quoted(values["cluster_name"]), _member_list(values),
            values["hazelcast_port"], _quoted(values["hostname"]), _quoted(digest),
        )
    )


def _jvm_options(values):
    return (
        "-Xms%dm\n"
        "-Xmx%dm\n"
        "-XX:MaxMetaspaceSize=512m\n"
        "-XX:+UseG1GC\n"
        "-XX:+HeapDumpOnOutOfMemoryError\n"
        "-XX:HeapDumpPath=%s\n"
        "-Dfile.encoding=UTF-8\n"
        % (
            values["jvm_min_mb"], values["jvm_max_mb"],
            values["data_directory"].rstrip("/") + "/dump",
        )
    )


def _environment(values, jdk):
    return (
        "# Sourced by the upstream SeaTunnel launcher scripts.\n"
        "export SEATUNNEL_HOME=%s\n"
        "export JAVA_HOME=%s\n"
        'export PATH="$JAVA_HOME/bin:$PATH"\n'
        % (_quoted(str(INSTALL_HOME)), _quoted(jdk["java_home"]))
    )


def render_configuration(values, jdk):
    digest = configuration_digest(values, jdk)
    return {
        "seatunnel.yaml": _seatunnel_yaml(values),
        "hazelcast.yaml": _hazelcast_yaml(values, digest),
        "jvm_options": _jvm_options(values),
        "seatunnel-env.sh": _environment(values, jdk),
    }, digest


def validate_configuration(files, values, digest):
    try:
        import yaml
    except ImportError:
        yaml = None
    if yaml is None:
        return
    try:
        seatunnel = yaml.safe_load(files["seatunnel.yaml"])
        hazelcast = yaml.safe_load(files["hazelcast.yaml"])
    except Exception as error:
        raise ConfigurationError(
            "Generated SeaTunnel native YAML was rejected: " + type(error).__name__
        )
    engine = seatunnel.get("seatunnel", {}).get("engine", {}) if isinstance(seatunnel, dict) else {}
    http = engine.get("http", {}) if isinstance(engine, dict) else {}
    network = hazelcast.get("hazelcast", {}).get("network", {}) if isinstance(hazelcast, dict) else {}
    if http.get("port") != values["http_port"]:
        raise ConfigurationError("Generated seatunnel.yaml has an unexpected HTTP port")
    if http.get("enable-basic-auth") is not values["api_enable_basic_auth"]:
        raise ConfigurationError("Generated seatunnel.yaml has an unexpected authentication mode")
    if network.get("port", {}).get("port") != values["hazelcast_port"]:
        raise ConfigurationError("Generated hazelcast.yaml has an unexpected cluster port")
    member_list = network.get("join", {}).get("tcp-ip", {}).get("member-list", [])
    expected_members = [
        "%s:%d" % (host, values["hazelcast_port"]) for host in values["server_hosts"]
    ]
    if sorted(member_list) != sorted(expected_members):
        raise ConfigurationError("Generated hazelcast.yaml has an unexpected member list")
    tags = hazelcast.get("hazelcast", {}).get("member-attributes", {})
    if tags.get("ambari_host", {}).get("value") != values["hostname"]:
        raise ConfigurationError("Generated hazelcast.yaml has an unexpected worker host tag")
    if tags.get("ambari_config_sha256", {}).get("value") != digest:
        raise ConfigurationError("Generated hazelcast.yaml has an unexpected configuration tag")

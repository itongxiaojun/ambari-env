"""Configuration and identity helpers for the Ambari Apache StreamPark service."""

import hashlib
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from managed_runtime import host_value, path_value, port_value
from native_config import ConfigurationError

SERVICE = "streampark"
SERVICE_NAME = "STREAMPARK"
VERSION = "2.1.7"
SERVICE_VERSION = "2.1.7"
EXTENSION = "STREAMPARK/1.0"

SOURCE_URL = (
    "https://archive.apache.org/dist/streampark/2.1.7/"
    "apache-streampark_2.12-2.1.7-bin.tar.gz"
)
SOURCE_SHA512 = (
    "29757587579b40a29b5f96c4f59be39e18075fc096f494071ec4e7a9b61b486"
    "4c346bdae4a59951374b0238a1a7c77139cc4e0fc1e3ab709de45c823e03088be"
)
ARCHIVE_PREFIX = "apache-streampark_2.12-2.1.7-bin"

MYSQL_DRIVER_NAME = "mysql-connector-j-8.0.33.jar"
MYSQL_DRIVER_URL = (
    "https://repo1.maven.org/maven2/com/mysql/mysql-connector-j/8.0.33/"
    "mysql-connector-j-8.0.33.jar"
)
MYSQL_DRIVER_SHA256 = "e2a3b2fc726a1ac64e998585db86b30fa8bf3f706195b78bb77c5f99bf877bd9"
MYSQL_DRIVER_LICENSE_SHA256 = "4a8d6cf7d48e20082b744f6127c1ec5c7248ea58906c197073ea4dc8c4b9f1a5"

INSTALL_ROOT = Path("/opt/ambari-mpacks/streampark")
INSTALL_HOME = INSTALL_ROOT / VERSION
CONFIG = INSTALL_HOME / "conf" / "config.yaml"
LOGBACK = INSTALL_HOME / "conf" / "logback-spring.xml"
MYSQL_DRIVER = INSTALL_HOME / "lib" / MYSQL_DRIVER_NAME
REQUIRED_FILES = (
    "bin/streampark.sh",
    "conf/logback-spring.xml",
    "lib/streampark-console-service-2.1.7.jar",
    "LICENSE",
    "NOTICE",
)
CONSOLE_JAR = "streampark-console-service-2.1.7.jar"

CONF_DIR = Path("/etc/ambari-streampark")
RUNTIME = CONF_DIR / "runtime.json"
MARKER = CONF_DIR / "started.json"
LAUNCHER = CONF_DIR / "launcher.py"
UNIT = "ambari-streampark.service"

DEFAULT_DATA_DIRECTORY = "/var/lib/ambari-streampark"
DEFAULT_WORKSPACE_DIRECTORY = "/var/lib/ambari-streampark/workspace"
DEFAULT_PORT = 10010
DEFAULT_JVM_MIN_MB = 512
DEFAULT_JVM_MAX_MB = 1024
JVM_ROOT = Path("/usr/lib/jvm")

ADMIN_USERNAME = "admin"
UPSTREAM_DEFAULT_PASSWORD = "streampark"
ADMIN_PASSWORD_MIN = 8
ADMIN_PASSWORD_MAX = 256

DB_MODES = ("h2", "mysql")
DEFAULT_DB_NAME = "streampark"
DEFAULT_DB_PORT = 3306
DB_PASSWORD_MIN = 8
DB_PASSWORD_MAX = 256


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


def _host(value, label):
    try:
        return host_value(value)
    except ValueError:
        raise ConfigurationError(label + " must be an explicitly assigned service hostname")


def _hosts(value):
    if not isinstance(value, str) or not value.strip():
        raise ConfigurationError("streampark-env/server_hosts must be derived from assigned hosts")
    hosts = [part.strip() for part in value.split(",")]
    try:
        hosts = [host_value(host) for host in hosts]
    except ValueError:
        raise ConfigurationError("streampark-env/server_hosts contains an invalid hostname")
    if len(hosts) != len(set(hosts)):
        raise ConfigurationError("streampark-env/server_hosts contains duplicate hosts")
    return sorted(hosts)


def _port(value):
    try:
        return port_value(value)
    except ValueError:
        raise ConfigurationError("streampark-env/server_port must be an integer between 1 and 65535")


def _managed_path(value, label, roots):
    try:
        path = path_value(value, roots=roots)
    except ValueError:
        raise ConfigurationError(
            "streampark-env/%s must be an absolute path under %s" % (label, ", ".join(roots))
        )
    if str(path) in roots:
        raise ConfigurationError("streampark-env/%s must not be a filesystem root" % label)
    return str(path)


def _data_directory(value):
    return _managed_path(value, "data_directory", ("/var/lib/",))


def _workspace_directory(value):
    return _managed_path(value, "workspace_directory", ("/var/lib/", "/mnt/", "/srv/", "/opt/"))


def _java_home(value):
    if value in (None, ""):
        return ""
    if (not isinstance(value, str) or not re.fullmatch(r"/[A-Za-z0-9_./-]+", value)
            or ".." in Path(value).parts
            or not value.startswith("/usr/lib/jvm/")):
        raise ConfigurationError("streampark-env/java_home must be a JDK directory under /usr/lib/jvm")
    return value


def source_url(value):
    if value is None:
        return SOURCE_URL
    if not isinstance(value, str):
        raise ConfigurationError("streampark-env/source_url must be an HTTPS URL")
    value = value.strip()
    if not value:
        return SOURCE_URL
    parts = urlsplit(value)
    if (parts.scheme != "https" or not parts.netloc
            or parts.username or parts.password or parts.fragment
            or not parts.path.endswith(".tar.gz")):
        raise ConfigurationError(
            "streampark-env/source_url must be a plain HTTPS .tar.gz URL without credentials or fragments"
        )
    return value


def mysql_driver_url(value):
    if value is None:
        return MYSQL_DRIVER_URL
    if not isinstance(value, str):
        raise ConfigurationError("streampark-env/mysql_driver_url must be an HTTPS URL")
    value = value.strip()
    if not value:
        return MYSQL_DRIVER_URL
    parts = urlsplit(value)
    if (parts.scheme != "https" or not parts.netloc
            or parts.username or parts.password or parts.fragment
            or not parts.path.endswith(".jar")):
        raise ConfigurationError(
            "streampark-env/mysql_driver_url must be a plain HTTPS .jar URL without credentials or fragments"
        )
    return value


def admin_password(value):
    if (not isinstance(value, str) or len(value) < ADMIN_PASSWORD_MIN
            or len(value) > ADMIN_PASSWORD_MAX or any(c in value for c in "\r\n\x00")
            or value == UPSTREAM_DEFAULT_PASSWORD):
        raise ConfigurationError(
            "streampark-env/admin_password must contain %d to %d characters without line breaks "
            "and must not be the upstream default" % (ADMIN_PASSWORD_MIN, ADMIN_PASSWORD_MAX)
        )
    return value


def _db_password(value):
    if (not isinstance(value, str) or len(value) < DB_PASSWORD_MIN
            or len(value) > DB_PASSWORD_MAX or any(c in value for c in "\r\n\x00")):
        raise ConfigurationError(
            "streampark-env/db_password must contain %d to %d characters without line breaks"
            % (DB_PASSWORD_MIN, DB_PASSWORD_MAX)
        )
    return value


def _identifier(value, label):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.$-]{0,63}", value):
        raise ConfigurationError("streampark-env/%s must be a simple database identifier" % label)
    return value


def settings(parameters):
    if not isinstance(parameters, dict):
        raise ConfigurationError("StreamPark parameters must be an object")
    role = parameters.get("component")
    if role not in (None, "server", "check"):
        raise ConfigurationError("Unknown StreamPark component role")

    hosts = _hosts(parameters.get("server_hosts", ""))
    local_host = _host(parameters.get("hostname"), "streampark-env/hostname")
    if role == "server" and local_host not in hosts:
        raise ConfigurationError("The StreamPark server placement differs from the assigned hosts")

    minimum = _integer(
        parameters.get("jvm_min_mb", DEFAULT_JVM_MIN_MB),
        "streampark-env/jvm_min_mb", 128, 65536,
    )
    maximum = _integer(
        parameters.get("jvm_max_mb", DEFAULT_JVM_MAX_MB),
        "streampark-env/jvm_max_mb", 128, 65536,
    )
    if minimum > maximum:
        raise ConfigurationError("streampark-env/jvm_min_mb must not exceed jvm_max_mb")

    mode = parameters.get("db_mode", "h2")
    if not isinstance(mode, str) or mode.strip().lower() not in DB_MODES:
        raise ConfigurationError("streampark-env/db_mode must be h2 or mysql")
    mode = mode.strip().lower()

    data = _data_directory(parameters.get("data_directory", DEFAULT_DATA_DIRECTORY))
    workspace = _workspace_directory(
        parameters.get("workspace_directory", DEFAULT_WORKSPACE_DIRECTORY)
    )
    if len(hosts) > 1 and mode == "h2":
        raise ConfigurationError("Multiple StreamPark servers require db_mode=mysql with a shared metadata database")
    if data == workspace:
        raise ConfigurationError("streampark-env/workspace_directory must differ from data_directory")

    result = {
        "server_hosts": hosts,
        "hostname": local_host,
        "server_port": _port(parameters.get("server_port", str(DEFAULT_PORT))),
        "data_directory": data,
        "h2_data_directory": data + "/h2-data",
        "workspace_directory": workspace,
        "jvm_min_mb": minimum,
        "jvm_max_mb": maximum,
        "java_home": _java_home(parameters.get("java_home", "")),
        "source_url": source_url(parameters.get("source_url", "")),
        "mysql_driver_url": mysql_driver_url(parameters.get("mysql_driver_url", "")),
        "db_mode": mode,
        "admin_password": admin_password(parameters.get("admin_password", "")),
    }
    if mode == "mysql":
        name = _identifier(parameters.get("db_name", DEFAULT_DB_NAME), "db_name")
        if name != DEFAULT_DB_NAME:
            raise ConfigurationError(
                "streampark-env/db_name must be streampark because the pinned StreamPark SQL scripts use that database name"
            )
        result.update({
            "db_host": _host(parameters.get("db_host"), "streampark-env/db_host"),
            "db_port": _integer(
                parameters.get("db_port", DEFAULT_DB_PORT), "streampark-env/db_port", 1, 65535
            ),
            "db_name": name,
            "db_user": _identifier(parameters.get("db_user", ""), "db_user"),
            "db_password": _db_password(parameters.get("db_password", "")),
        })
    else:
        result.update({
            "db_host": "", "db_port": DEFAULT_DB_PORT, "db_name": "",
            "db_user": "", "db_password": "",
        })
    return result


def render_config(values):
    """Render the native StreamPark config.yaml for standalone H2 or shared MySQL metadata."""
    def quoted(value):
        return json.dumps(str(value), ensure_ascii=True)

    if values["db_mode"] == "h2":
        datasource = (
            "datasource:\n"
            "  dialect: h2\n"
            "  h2-data-dir: %s\n" % quoted(values["h2_data_directory"])
        )
    else:
        url = (
            "jdbc:mysql://%s:%d/%s?useUnicode=true&characterEncoding=UTF-8"
            "&useJDBCCompliantTimezoneShift=true&useLegacyDatetimeCode=false"
            "&serverTimezone=GMT%%2B8"
            % (values["db_host"], values["db_port"], values["db_name"])
        )
        datasource = (
            "datasource:\n"
            "  dialect: mysql\n"
            "  username: %s\n"
            "  password: %s\n"
            "  url: %s\n"
            % (quoted(values["db_user"]), quoted(values["db_password"]), quoted(url))
        )
    return (
        "# Generated by the Ambari Apache StreamPark service definition.\n"
        "# Edit the streampark-env configuration type in Ambari; local edits are not durable.\n"
        "logging:\n"
        "  level:\n"
        "    root: info\n"
        "\n"
        "server:\n"
        "  port: %d\n"
        "  session:\n"
        "    ttl: 2h\n"
        "\n"
        "%s"
        "\n"
        "streampark:\n"
        "  workspace:\n"
        "    local: %s\n"
        "    remote: hdfs:///streampark/\n"
        % (values["server_port"], datasource, quoted(values["workspace_directory"]))
    )


def configuration_digest(values):
    """Digest runtime-affecting settings; include a DB password fingerprint, never the plaintext."""
    keys = (
        "server_hosts", "server_port", "data_directory", "workspace_directory",
        "jvm_min_mb", "jvm_max_mb", "java_home", "db_mode", "db_host",
        "db_port", "db_name", "db_user",
    )
    payload = {key: values[key] for key in keys}
    payload["db_password_fingerprint"] = hashlib.sha256(
        ("streampark-db:" + values["db_password"]).encode("utf-8")
    ).hexdigest() if values["db_mode"] == "mysql" else ""
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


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
        raise ValueError("StreamPark JDK version command failed")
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
        return {
            "java_home": str(Path(path)),
            "java_binary": str(binary),
            "version": version,
            "major": major,
        }
    raise ValueError("Apache StreamPark 2.1.7 package requires a JDK 17 runtime")

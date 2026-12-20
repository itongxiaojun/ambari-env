"""Shared configuration and identity helpers for the Ambari Cloudeon service."""

import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from managed_runtime import host_value, path_value, port_value
from native_config import ConfigurationError

SERVICE = "cloudeon"
VERSION = "2.0.0-beta.2"
SERVICE_VERSION = VERSION
EXTENSION_VERSION = "1.0"
JAR_NAME = "cloudeon-server-v2.0.0-beta.2.jar"

SOURCE_URL = (
    "http://192.168.100.103:8081/repository/raw/ambari-env/cloudeon/"
    "cloudeon-assembly-v2.0.0-beta.2-release.tar.gz"
)
SOURCE_SHA256 = "7cc622ea959f99e5f1bfb1ca7ecb71ca55aac269b2d0481ad87962a56f0bfba6"
SOURCE_SHA512 = (
    "1f6b4a5087e3ecbf13ecf7f6e04d0a94d4d7042a8e2b2b6d4f83aae682141bc"
    "c4a148a1c0112af25fcea7f112caaf405e10ea2e776cacecf631855400b3cd5ca"
)

INSTALL_ROOT = Path("/opt/ambari-mpacks/cloudeon")
INSTALL_HOME = INSTALL_ROOT / VERSION
JAR = INSTALL_HOME / "lib" / JAR_NAME
APPLICATION_CONF = INSTALL_HOME / "conf" / "application.yaml"
RECEIPT = INSTALL_HOME / ".ambari-cloudeon-receipt.json"
OWNED = INSTALL_HOME / ".ambari-cloudeon-owned"

CONF_DIR = Path("/etc/ambari-cloudeon")
RUNTIME = CONF_DIR / "runtime.json"
MARKER = CONF_DIR / "started.json"
LAUNCHER = CONF_DIR / "launcher.py"
UNIT = "ambari-cloudeon.service"

DEFAULT_DATA_DIRECTORY = "/var/lib/ambari-cloudeon"


def source_url(value):
    if value is None:
        return SOURCE_URL
    if not isinstance(value, str):
        raise ConfigurationError("cloudeon-env/source_url must be an HTTP(S) URL")
    value = value.strip()
    if not value:
        return SOURCE_URL
    parts = urlsplit(value)
    if (parts.scheme not in ("http", "https") or not parts.netloc
            or parts.username or parts.password or parts.fragment
            or not parts.path.endswith(".tar.gz")):
        raise ConfigurationError(
            "cloudeon-env/source_url must be a plain HTTP(S) .tar.gz URL without credentials or fragments"
        )
    return value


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
        raise ConfigurationError(label + " must be an explicit service hostname")


def _path(value, label):
    try:
        return str(path_value(value))
    except ValueError:
        raise ConfigurationError(
            label + " must be an absolute managed path under /var/lib/, /opt/ or /usr/lib/jvm/"
        )


def port(value):
    try:
        return port_value(value)
    except ValueError:
        raise ConfigurationError("cloudeon-env/server_port must be an integer between 1 and 65535")


def db_mode(value):
    if not isinstance(value, str):
        raise ConfigurationError("cloudeon-env/db_mode must be h2 or mysql")
    value = value.strip().lower()
    if value not in ("h2", "mysql"):
        raise ConfigurationError("cloudeon-env/db_mode must be h2 or mysql")
    return value


def _mysql_password(value):
    if (not isinstance(value, str) or len(value) < 8 or len(value) > 1024
            or any(character in value for character in "\r\n\x00")):
        raise ConfigurationError(
            "cloudeon-env/mysql_password must contain 8 to 1024 characters without line breaks"
        )
    return value


def _mysql_identifier(value, label):
    if (not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_$.-]{0,63}", value)):
        raise ConfigurationError(label + " must be a simple MySQL identifier")
    return value


def settings(parameters):
    if not isinstance(parameters, dict):
        raise ConfigurationError("Cloudeon parameters must be an object")
    role = parameters.get("component")
    if role not in (None, "server", "check"):
        raise ConfigurationError("Unknown Cloudeon component role")

    server_host = _host(parameters.get("server_host"), "cloudeon-env/server_host")
    if role == "server":
        local_host = _host(parameters.get("hostname"), "hostname")
        if local_host != server_host:
            raise ConfigurationError("The Cloudeon server placement differs from the assigned host")

    mode = db_mode(parameters.get("db_mode", "h2"))
    mysql = {"mysql_host": "", "mysql_port": 3306, "mysql_database": "",
             "mysql_user": "", "mysql_password": ""}
    if mode == "mysql":
        mysql = {
            "mysql_host": _host(parameters.get("mysql_host"), "cloudeon-env/mysql_host"),
            "mysql_port": _integer(
                parameters.get("mysql_port", "3306"), "cloudeon-env/mysql_port", 1, 65535
            ),
            "mysql_database": _mysql_identifier(
                parameters.get("mysql_database", ""), "cloudeon-env/mysql_database"
            ),
            "mysql_user": _mysql_identifier(
                parameters.get("mysql_user", ""), "cloudeon-env/mysql_user"
            ),
            "mysql_password": _mysql_password(parameters.get("mysql_password")),
        }

    minimum = _integer(
        parameters.get("jvm_min_mb", "1024"), "cloudeon-env/jvm_min_mb", 64, 65536
    )
    maximum = _integer(
        parameters.get("jvm_max_mb", "2024"), "cloudeon-env/jvm_max_mb", 64, 65536
    )
    if minimum > maximum:
        raise ConfigurationError("cloudeon-env/jvm_min_mb must not exceed jvm_max_mb")

    result = {
        "server_host": server_host,
        "server_port": port(parameters.get("server_port", "7700")),
        "data_directory": _path(
            parameters.get("data_directory", DEFAULT_DATA_DIRECTORY), "cloudeon-env/data_directory"
        ),
        "db_mode": mode,
        "jvm_min_mb": minimum,
        "jvm_max_mb": maximum,
        "source_url": source_url(parameters.get("source_url")),
    }
    result.update(mysql)
    return result


def configuration_digest(values):
    """Digest the settings that affect the running service, never the download mirror."""
    keys = (
        "server_host", "server_port", "data_directory", "db_mode",
        "mysql_host", "mysql_port", "mysql_database", "mysql_user", "mysql_password",
        "jvm_min_mb", "jvm_max_mb",
    )
    payload = {key: values[key] for key in keys}
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def parameters_from_configurations(configurations, host, local_host, role="check"):
    """Rebuild the observer parameter subset needed by the service check."""
    parameters = dict(configurations.get("cloudeon-env", {}))
    parameters.update({
        "server_host": host,
        "hostname": local_host,
        "component": role,
        "native_configs": {"schema_version": 1, "types": {}},
    })
    return parameters

"""Configuration and identity helpers for the Ambari MaxKey service."""

import base64
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from content_formats import parse_properties
from managed_runtime import host_value, path_value, port_value
from native_config import ConfigurationError, content

SERVICE = "maxkey"
SERVICE_NAME = "MAXKEY"
VERSION = "4.2.0"
SERVICE_VERSION = "1.0"
MPACK_VERSION = "1.1.0.2"
EXTENSION = "MAXKEY/1.0"
COMPONENT = "MAXKEY_SERVER"
SOFTWARE_LICENSE = "Apache-2.0"

# Provenance of the upstream official release archive.  The installer does not
# consume this ZIP directly; it installs the deterministic Linux program
# archive below, which contains only the selected cross-platform members.
UPSTREAM_RELEASE_URL = (
    "http://192.168.100.103:8081/repository/raw/maxkey/MaxKey-v4.2.0.zip"
)
UPSTREAM_RELEASE_FILE = "MaxKey-v4.2.0.zip"
UPSTREAM_RELEASE_SHA512 = (
    "557ab96519a2b53c92d8cec906711bcae0cb000f72a827d276fbc3baf3745aa94"
    "fbbdfeb3224013242a10a0884ddb0ed85ca02f5b7718b32f8d7cc824c847657"
)
UPSTREAM_RELEASE_SHA256 = "b9de1373424182ac15a5b3bed727ad3b13f29ffdd13e45db386cca480c086114"
UPSTREAM_RELEASE_SIZE = 544237457
UPSTREAM_RELEASE_PREFIX = "MaxKey-v4.2.0"

# Deterministic Linux program archive built from the selected members above.
PROGRAM_ARCHIVE_URL = (
    "http://192.168.100.103:8081/repository/raw/ambari-env/maxkey/4.2.0/"
    "maxkey-4.2.0-linux-x64.tar.gz"
)
PROGRAM_ARCHIVE_FILE = "maxkey-4.2.0-linux-x64.tar.gz"
PROGRAM_ARCHIVE_SHA512 = (
    "37455fb25bfd30534685c37f139095f2f0ee499f6f3c2b752b2c078947a6de47"
    "613d80a61d5f021defd7bf608da27d2f52871225f9f5f840b86490de481ae733"
)
PROGRAM_ARCHIVE_SHA256 = "c8d4d7cb798e2936eb0066da8007fd9c44bb0d0dee5fc25ba27acbf333683a40"
PROGRAM_ARCHIVE_SIZE = 375588349
PROGRAM_ARCHIVE_PREFIX = "maxkey-4.2.0"
APP_SOURCE_URL = PROGRAM_ARCHIVE_URL
APP_REQUIRED_FILES = (
    "LICENSE",
    "NOTICE",
    "3rdpartylicenses.txt",
    "maxkey-boot.jar",
    "maxkey-mgt-boot.jar",
    "sql/maxkey.sql",
    "frontend/maxkey/index.html",
    "frontend/maxkey-mgt/index.html",
)
APP_FILE_SHA256 = {
    "maxkey-boot.jar": "442a00bfc0ab449b858ad7949bb24733eb9ac3e6685a4378039cf9451c1924a0",
    "maxkey-mgt-boot.jar": "61fbfbcf23cc501463b6735593a2defb6608e1c6cd2803f33d67f6be8eef4e50",
    "frontend/maxkey/index.html": "9e0a8e5c92672d2ee54b959d8472d4cb1b7122af862111bf5ef16af24f580484",
    "frontend/maxkey-mgt/index.html": "1efed2ec08d85713517457eb8e37e117c8f5b42a44f11f5ef720fd2e0cb04422",
}
SQL_SOURCE_URL = (
    "http://192.168.100.103:8081/repository/raw/ambari-env/maxkey/4.2.0/"
    "maxkey-4.2.0.sql"
)
SQL_FILE = "maxkey-4.2.0.sql"
SQL_SHA512 = (
    "73d298a267207c00f8eab3fa3b92208a2c519fa9cece0a897d4b0d139f0bfecb"
    "0f237fdee3f4cc019ccf3853039e23aa8767e2d8a2582a98b1af45a88216aa74"
)
SQL_SHA256 = "a19b7af226e8f3b08704a31acee364bc4042446a88d96eaef922014c466b9dd3"
SQL_SIZE = 11540632
APP_SCHEMA_SHA256 = SQL_SHA256

INSTALL_ROOT = Path("/opt/ambari-mpacks/maxkey")
APP_HOME = INSTALL_ROOT / VERSION
FRONTEND_ROOT = APP_HOME / "frontend"
CONFIG_DIR = Path("/etc/ambari-maxkey")
CACHE_ROOT = Path("/var/cache/ambari-maxkey")
DEFAULT_DATA_DIRECTORY = "/var/lib/ambari-maxkey"
DEFAULT_LOG_DIRECTORY = "/var/log/ambari-maxkey"
JVM_ROOT = Path("/usr/lib/jvm")
NGINX_BIN = "/usr/sbin/nginx"

BACKEND_PROPERTIES = "application-maxkey.properties"
MGT_PROPERTIES = "application-maxkey-mgt.properties"
NGINX_CONF = "nginx.conf"
CONFIG_FILES = (BACKEND_PROPERTIES, MGT_PROPERTIES, NGINX_CONF)

BACKEND_UNIT = "ambari-maxkey.service"
MGT_UNIT = "ambari-maxkey-mgt.service"
GATEWAY_UNIT = "ambari-maxkey-gateway.service"
UNIT_ORDER = (BACKEND_UNIT, MGT_UNIT, GATEWAY_UNIT)

DEFAULT_GATEWAY_PORT = 9527
DEFAULT_SIGN_PORT = 19527
DEFAULT_MGT_PORT = 19526
DEFAULT_DATABASE_PORT = 2881
DEFAULT_JVM_MIN_MB = 512
DEFAULT_JVM_MAX_MB = 2048
MIN_JVM_MB = 128
MAX_JVM_MB = 65536

DATABASE_NAME_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
DATABASE_USER_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.@#:-]{0,127}")
HOSTNAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}")
PASSWORD_PATTERN = re.compile(r"[A-Za-z0-9._@#!^&*+=:-]{12,128}")
JWT_SECRET_PATTERN = re.compile(r"[A-Za-z0-9_-]{86,512}")
JWT_SECRET_MIN_DECODED_BYTES = 64
PLACEHOLDER_PATTERN = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")
RESERVED_DATABASES = {"mysql", "information_schema", "performance_schema", "sys"}
SCHEMA_FILE = APP_HOME / "sql" / "maxkey.sql"

BACKEND_MANAGED_TEMPLATE = {
    "server.port": "{{sign_port}}",
    "server.address": "127.0.0.1",
    "server.servlet.context-path": "/sign",
    "spring.datasource.username": "{{database_user}}",
    "spring.datasource.password": "{{database_password}}",
    "spring.datasource.url": "{{datasource_url}}",
    "maxkey.server.basedomain": "{{server_host}}",
    "maxkey.server.domain": "{{server_host}}",
    "maxkey.server.name": "{{gateway_url}}",
    "maxkey.server.uri": "{{gateway_url}}/sign",
    "maxkey.server.default.uri": "{{gateway_url}}/sign/appList",
    "maxkey.server.mgt.uri": "{{gateway_url}}/maxkey-mgt/",
    "maxkey.server.authz.uri": "{{gateway_url}}/sign",
    "maxkey.server.frontend.uri": "/maxkey",
    "maxkey.auth.jwt.secret": "{{jwt_secret}}",
    "maxkey.auth.jwt.refresh.secret": "{{jwt_refresh_secret}}",
    "maxkey.login.passkey.relying-party.id": "{{server_host}}",
    "maxkey.login.passkey.relying-party.allowed-origins": "{{gateway_url}}",
}
MGT_MANAGED_TEMPLATE = {
    "server.port": "{{mgt_port}}",
    "server.address": "127.0.0.1",
    "server.servlet.context-path": "/maxkey-mgt-api",
    "spring.datasource.username": "{{database_user}}",
    "spring.datasource.password": "{{database_password}}",
    "spring.datasource.url": "{{datasource_url}}",
    "maxkey.server.basedomain": "{{server_host}}",
    "maxkey.server.domain": "{{server_host}}",
    "maxkey.server.name": "{{gateway_url}}",
    "maxkey.server.uri": "{{gateway_url}}/maxkey-mgt-api",
    "maxkey.server.default.uri": "{{gateway_url}}/maxkey-mgt-api/main",
    "maxkey.server.mgt.uri": "{{gateway_url}}/maxkey-mgt-api",
    "maxkey.server.authz.uri": "{{gateway_url}}/sign",
    "maxkey.auth.jwt.secret": "{{jwt_secret}}",
    "maxkey.auth.jwt.refresh.secret": "{{jwt_refresh_secret}}",
    "maxkey.login.cas.serverUrlPrefix": "{{gateway_url}}/sign/authz/cas",
    "maxkey.login.cas.service": "{{gateway_url}}/maxkey-mgt/passport/trust/auth",
}
GATEWAY_REQUIRED_PLACEHOLDERS = (
    "gateway_port",
    "sign_port",
    "mgt_port",
    "data_directory",
    "log_directory",
    "frontend_root",
)
GATEWAY_ALLOWED_PLACEHOLDERS = set(GATEWAY_REQUIRED_PLACEHOLDERS) | {
    "database_name",
    "database_user",
    "server_host",
    "gateway_url",
}
APP_ALLOWED_PLACEHOLDERS = set(GATEWAY_ALLOWED_PLACEHOLDERS) | {
    "database_host",
    "database_port",
    "database_password",
    "datasource_url",
    "jwt_secret",
    "jwt_refresh_secret",
}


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
            "%s must be an integer between %d and %d" % (label, minimum, maximum)
        )
    return value


def _port(value, label):
    if isinstance(value, int) and not isinstance(value, bool):
        value = str(value)
    try:
        return port_value(value)
    except ValueError:
        raise ConfigurationError(label + " must be an integer between 1 and 65535")


def _host(value, label):
    try:
        return host_value(value)
    except ValueError:
        raise ConfigurationError(label + " must be an explicitly assigned service hostname")


def _managed_path(value, label, roots):
    try:
        path = path_value(value, roots=roots)
    except ValueError:
        raise ConfigurationError(
            "%s must be an absolute path under %s" % (label, ", ".join(roots))
        )
    for root in roots:
        if path == Path(root.rstrip("/")):
            raise ConfigurationError("%s must not be a filesystem root" % label)
    return str(path)


def _optional_java_home(value):
    if value in (None, ""):
        return ""
    if (not isinstance(value, str) or not re.fullmatch(r"/[A-Za-z0-9_./-]+", value)
            or ".." in Path(value).parts or not value.startswith("/usr/lib/jvm/")):
        raise ConfigurationError(
            "maxkey-env/java_home must be a JDK 21 directory under /usr/lib/jvm"
        )
    if Path(value) == JVM_ROOT:
        raise ConfigurationError("maxkey-env/java_home must name a JDK, not /usr/lib/jvm")
    return value


def _password(value, label):
    if not isinstance(value, str):
        raise ConfigurationError(label + " must be a string")
    if not PASSWORD_PATTERN.fullmatch(value):
        raise ConfigurationError(
            label + " must contain 12 to 128 characters from A-Z, a-z, 0-9 and "
            "._@#!^&*+=:- only"
        )
    classes = sum((
        any(character.islower() for character in value),
        any(character.isupper() for character in value),
        any(character.isdigit() for character in value),
        any(character in "._@#!^&*+=:-" for character in value),
    ))
    if classes < 3:
        raise ConfigurationError(
            label + " must use at least three of lowercase, uppercase, digit and symbol"
        )
    if value == "maxkey":
        raise ConfigurationError(label + " must not use the upstream default password")
    return value


def _source_url(value, default, suffix, label):
    if value in (None, ""):
        return default
    if not isinstance(value, str):
        raise ConfigurationError(label + " must be an HTTP(S) URL")
    value = value.strip()
    parts = urlsplit(value)
    if (parts.scheme not in ("http", "https") or not parts.netloc
            or parts.username or parts.password or parts.query or parts.fragment
            or not parts.path.endswith(suffix)):
        raise ConfigurationError(
            label + " must be a plain HTTP(S) %s URL without credentials, query or fragment"
            % suffix
        )
    return value


def _external_url(value, assigned_host, gateway_port):
    if value in (None, ""):
        return "", assigned_host, "http://%s:%d" % (assigned_host, gateway_port)
    if not isinstance(value, str):
        raise ConfigurationError("maxkey-env/external_url must be an HTTP(S) URL")
    value = value.strip()
    if value.endswith("/"):
        value = value[:-1]
    parts = urlsplit(value)
    host = parts.hostname
    if (parts.scheme not in ("http", "https") or not parts.netloc or not host
            or parts.username is not None or parts.password is not None
            or parts.query or parts.fragment or parts.path not in ("", "/")
            or not HOSTNAME_PATTERN.fullmatch(host)):
        raise ConfigurationError(
            "maxkey-env/external_url must be http(s)://host[:port] without path, "
            "query, fragment or credentials"
        )
    try:
        port = parts.port
    except ValueError:
        raise ConfigurationError("maxkey-env/external_url has an invalid port")
    host = host.lower()
    netloc = host if port is None else "%s:%d" % (host, port)
    return value, host, parts.scheme + "://" + netloc


def _host_list(value, label):
    if value in (None, ""):
        return []
    if not isinstance(value, str):
        raise ConfigurationError(label + " must be a comma-separated host list")
    hosts = []
    for part in value.split(","):
        part = part.strip()
        if not part:
            raise ConfigurationError(label + " contains an empty hostname")
        try:
            hosts.append(host_value(part))
        except ValueError:
            raise ConfigurationError(label + " contains an invalid hostname")
    if len(hosts) != len(set(hosts)):
        raise ConfigurationError(label + " contains duplicate hostnames")
    return sorted(hosts)


def _jwt_secret(value, label):
    if not isinstance(value, str):
        raise ConfigurationError(label + " must be a Base64URL string")
    value = value.strip()
    if not JWT_SECRET_PATTERN.fullmatch(value):
        raise ConfigurationError(
            label + " must be 86-512 unpadded Base64URL characters "
            "(A-Z, a-z, 0-9, _ and -). MaxKey 4.2.0 decodes this value and "
            "needs at least 64 decoded bytes for HS512 JWT signing."
        )
    try:
        decoded = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except Exception:
        raise ConfigurationError(label + " is not valid Base64URL")
    if len(decoded) < JWT_SECRET_MIN_DECODED_BYTES:
        raise ConfigurationError(
            label + " decodes to %d bytes; MaxKey 4.2.0 HS512 JWT signing "
            "requires at least 64 decoded bytes (512 bits). Generate it with "
            "a CSPRNG, for example Python secrets.token_urlsafe(96)."
            % len(decoded)
        )
    return value


def assigned_hosts(values):
    return values["maxkey_hosts"].split(",")


def settings(parameters):
    if not isinstance(parameters, dict):
        raise ConfigurationError("MaxKey parameters must be an object")
    component = parameters.get("component")
    if component not in (None, "server", "check"):
        raise ConfigurationError("Unknown MaxKey component role")

    assigned_hosts = _host_list(
        parameters.get("maxkey_hosts"), "maxkey-env/maxkey_hosts"
    )
    if not assigned_hosts:
        raise ConfigurationError(
            "maxkey-env/maxkey_hosts is empty; Ambari topology must assign at least "
            "one MAXKEY_SERVER host"
        )
    assigned = ",".join(assigned_hosts)
    bootstrap_host = assigned_hosts[0]
    hostname = _host(parameters.get("hostname"), "agent hostname")
    oceanbase_hosts = _host_list(parameters.get("oceanbase_hosts", ""), "OCEANBASE topology")

    gateway_port = _port(
        parameters.get("gateway_port", str(DEFAULT_GATEWAY_PORT)),
        "maxkey-env/gateway_port",
    )
    sign_port = _port(
        parameters.get("sign_port", str(DEFAULT_SIGN_PORT)),
        "maxkey-env/sign_port",
    )
    mgt_port = _port(
        parameters.get("mgt_port", str(DEFAULT_MGT_PORT)),
        "maxkey-env/mgt_port",
    )
    if len({gateway_port, sign_port, mgt_port}) != 3:
        raise ConfigurationError(
            "maxkey-env gateway_port, sign_port and mgt_port must be distinct"
        )

    data_directory = _managed_path(
        parameters.get("data_directory", DEFAULT_DATA_DIRECTORY),
        "maxkey-env/data_directory", ("/var/lib/",),
    )
    log_directory = _managed_path(
        parameters.get("log_directory", DEFAULT_LOG_DIRECTORY),
        "maxkey-env/log_directory", ("/var/log/",),
    )
    if data_directory == log_directory or data_directory.startswith(log_directory + "/") \
            or log_directory.startswith(data_directory + "/"):
        raise ConfigurationError("maxkey-env data_directory and log_directory must not overlap")

    database_host_value = parameters.get("database_host", "")
    if database_host_value in (None, ""):
        if not oceanbase_hosts:
            raise ConfigurationError(
                "maxkey-env/database_host is empty and Ambari topology has no "
                "oceanbase_server_hosts; set database_host explicitly or install OCEANBASE"
            )
        database_host = oceanbase_hosts[0]
    else:
        database_host = _host(database_host_value, "maxkey-env/database_host")
    database_port = _port(
        parameters.get("database_port", str(DEFAULT_DATABASE_PORT)),
        "maxkey-env/database_port",
    )
    database_name = parameters.get("database_name", "maxkey")
    if (not isinstance(database_name, str)
            or not DATABASE_NAME_PATTERN.fullmatch(database_name)
            or database_name.lower() in RESERVED_DATABASES):
        raise ConfigurationError(
            "maxkey-env/database_name must start with a letter and contain only "
            "letters, digits or underscores; MySQL/OceanBase system schemas are refused"
        )
    database_user = parameters.get("database_user", "maxkey")
    if (not isinstance(database_user, str)
            or not DATABASE_USER_PATTERN.fullmatch(database_user)):
        raise ConfigurationError(
            "maxkey-env/database_user must be a nonempty existing OceanBase/MySQL-protocol "
            "account name without quotes, commas or whitespace"
        )
    database_password = _password(
        parameters.get("database_password", ""), "maxkey-env/database_password"
    )
    admin_password = _password(
        parameters.get("admin_password", ""), "maxkey-env/admin_password"
    )
    if admin_password == database_password:
        raise ConfigurationError(
            "maxkey-env/admin_password must differ from maxkey-env/database_password"
        )
    jwt_secret = _jwt_secret(
        parameters.get("jwt_secret", ""), "maxkey-env/jwt_secret"
    )
    jwt_refresh_secret = _jwt_secret(
        parameters.get("jwt_refresh_secret", ""), "maxkey-env/jwt_refresh_secret"
    )
    if jwt_secret == jwt_refresh_secret:
        raise ConfigurationError(
            "maxkey-env/jwt_secret and maxkey-env/jwt_refresh_secret must differ"
        )
    if jwt_secret in (database_password, admin_password) \
            or jwt_refresh_secret in (database_password, admin_password):
        raise ConfigurationError(
            "MaxKey JWT secrets must differ from the database and admin passwords"
        )

    jvm_min_mb = _integer(
        parameters.get("jvm_min_mb", str(DEFAULT_JVM_MIN_MB)),
        "maxkey-env/jvm_min_mb", MIN_JVM_MB, MAX_JVM_MB,
    )
    jvm_max_mb = _integer(
        parameters.get("jvm_max_mb", str(DEFAULT_JVM_MAX_MB)),
        "maxkey-env/jvm_max_mb", MIN_JVM_MB, MAX_JVM_MB,
    )
    if jvm_max_mb < jvm_min_mb:
        raise ConfigurationError(
            "maxkey-env/jvm_max_mb must be greater than or equal to jvm_min_mb"
        )

    source_url = _source_url(
        parameters.get("maxkey_source_url", ""), APP_SOURCE_URL,
        ".tar.gz", "maxkey-env/maxkey_source_url",
    )
    sql_source_url = _source_url(
        parameters.get("sql_source_url", ""), SQL_SOURCE_URL,
        ".sql", "maxkey-env/sql_source_url",
    )
    external_url_raw, server_host, gateway_url = _external_url(
        parameters.get("external_url", ""), hostname, gateway_port
    )
    java_home = _optional_java_home(parameters.get("java_home", ""))
    datasource_url = (
        "jdbc:mysql://%s:%d/%s?allowPublicKeyRetrieval=true&useSSL=false"
        "&autoReconnect=true&characterEncoding=UTF-8&serverTimezone=GMT%%2B8"
        % (database_host, database_port, database_name)
    )
    return {
        "component": component or "",
        "maxkey_hosts": assigned,
        "bootstrap_host": bootstrap_host,
        "hostname": hostname,
        "oceanbase_hosts": ",".join(oceanbase_hosts),
        "gateway_port": gateway_port,
        "sign_port": sign_port,
        "mgt_port": mgt_port,
        "data_directory": data_directory,
        "log_directory": log_directory,
        "database_host": database_host,
        "database_port": database_port,
        "database_name": database_name,
        "database_user": database_user,
        "database_password": database_password,
        "admin_password": admin_password,
        "jwt_secret": jwt_secret,
        "jwt_refresh_secret": jwt_refresh_secret,
        "external_url": external_url_raw,
        "server_host": server_host,
        "gateway_url": gateway_url,
        "datasource_url": datasource_url,
        "java_home": java_home,
        "jvm_min_mb": jvm_min_mb,
        "jvm_max_mb": jvm_max_mb,
        "source_url": source_url,
        "sql_source_url": sql_source_url,
    }


def database_password_fingerprint(values):
    return hashlib.sha256(
        ("maxkey-db-password:" + values["database_password"]).encode("utf-8")
    ).hexdigest()


def admin_password_fingerprint(values):
    return hashlib.sha256(
        ("maxkey-admin-password:" + values["admin_password"]).encode("utf-8")
    ).hexdigest()


def layout(values):
    data = Path(values["data_directory"])
    logs = Path(values["log_directory"])
    nginx = data / "nginx"
    return {
        "data": data,
        "logs": logs,
        "secrets": data / "secrets",
        "run": data / "run",
        "nginx": nginx,
        "nginx_client_body": nginx / "client_body",
        "nginx_proxy": nginx / "proxy",
        "nginx_fastcgi": nginx / "fastcgi",
        "nginx_uwsgi": nginx / "uwsgi",
        "nginx_scgi": nginx / "scgi",
        "work_backend": data / "work" / "maxkey",
        "work_mgt": data / "work" / "maxkey-mgt",
        "dump": data / "dump",
        "runtime": data / "runtime.json",
        "marker": data / "started.json",
        "admin_fingerprint": data / "secrets" / "admin-password.sha256",
        "schema": SCHEMA_FILE,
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
        raise ValueError("MaxKey JDK version command failed")
    return java_version_parts(completed.stdout or "")


def jdk_info(java_home=None):
    if java_home:
        candidates = [Path(java_home)]
    else:
        try:
            candidates = sorted(
                (path for path in JVM_ROOT.iterdir() if (path / "bin" / "java").is_file()),
                key=lambda path: (0 if "java-21" in path.name else 1, path.name),
            )
        except OSError:
            candidates = []
    last_error = None
    for path in candidates:
        binary = path / "bin" / "java"
        if not binary.is_file():
            continue
        try:
            version, major = java_version(binary)
            if major != 21:
                continue
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            last_error = error
            continue
        resolved = Path(path).resolve()
        return {
            "java_home": str(resolved),
            "java_binary": str(resolved / "bin" / "java"),
            "version": version,
            "major": major,
        }
    if last_error is not None and java_home:
        raise ValueError("MaxKey requires JDK 21 at maxkey-env/java_home")
    raise ValueError("MaxKey 4.2.0 package requires a JDK 21 runtime")


def _content_value(parameters, kind):
    raw = content(parameters, kind, "")
    if not isinstance(raw, str) or not raw.strip():
        raise ConfigurationError("A nonempty native configuration is required: " + kind)
    return raw


def _placeholders(raw, allowed, label, required=()):
    found = set()
    for match in PLACEHOLDER_PATTERN.finditer(raw):
        token = match.group(1).strip()
        if token not in allowed:
            raise ConfigurationError("Unknown configuration placeholder in %s: %s" % (label, token))
        found.add(token)
    missing = sorted(set(required) - found)
    if missing:
        raise ConfigurationError(
            "Required placeholder is missing in %s: %s" % (label, ", ".join(missing))
        )
    return found


def _render(raw, replacements, label):
    def substitute(match):
        token = match.group(1).strip()
        if token not in replacements:
            raise ConfigurationError("Unknown configuration placeholder in %s: %s" % (label, token))
        return str(replacements[token])
    rendered = PLACEHOLDER_PATTERN.sub(substitute, raw)
    if "{{" in rendered:
        raise ConfigurationError("Unresolved or malformed configuration placeholder in " + label)
    return rendered


def _expected_backend(values, secrets):
    base = _base_replacements(values)
    secrets = _secret_replacements(secrets)
    return {
        "server.port": str(values["sign_port"]),
        "server.address": "127.0.0.1",
        "server.servlet.context-path": "/sign",
        "spring.datasource.username": values["database_user"],
        "spring.datasource.password": values["database_password"],
        "spring.datasource.url": values["datasource_url"],
        "maxkey.server.basedomain": values["server_host"],
        "maxkey.server.domain": values["server_host"],
        "maxkey.server.name": values["gateway_url"],
        "maxkey.server.uri": values["gateway_url"] + "/sign",
        "maxkey.server.default.uri": values["gateway_url"] + "/sign/appList",
        "maxkey.server.mgt.uri": values["gateway_url"] + "/maxkey-mgt/",
        "maxkey.server.authz.uri": values["gateway_url"] + "/sign",
        "maxkey.server.frontend.uri": "/maxkey",
        "maxkey.auth.jwt.secret": secrets["jwt_secret"],
        "maxkey.auth.jwt.refresh.secret": secrets["jwt_refresh_secret"],
        "maxkey.login.passkey.relying-party.id": values["server_host"],
        "maxkey.login.passkey.relying-party.allowed-origins": values["gateway_url"],
    }


def _expected_mgt(values, secrets):
    base = _base_replacements(values)
    secrets = _secret_replacements(secrets)
    return {
        "server.port": str(values["mgt_port"]),
        "server.address": "127.0.0.1",
        "server.servlet.context-path": "/maxkey-mgt-api",
        "spring.datasource.username": values["database_user"],
        "spring.datasource.password": values["database_password"],
        "spring.datasource.url": values["datasource_url"],
        "maxkey.server.basedomain": values["server_host"],
        "maxkey.server.domain": values["server_host"],
        "maxkey.server.name": values["gateway_url"],
        "maxkey.server.uri": values["gateway_url"] + "/maxkey-mgt-api",
        "maxkey.server.default.uri": values["gateway_url"] + "/maxkey-mgt-api/main",
        "maxkey.server.mgt.uri": values["gateway_url"] + "/maxkey-mgt-api",
        "maxkey.server.authz.uri": values["gateway_url"] + "/sign",
        "maxkey.auth.jwt.secret": secrets["jwt_secret"],
        "maxkey.auth.jwt.refresh.secret": secrets["jwt_refresh_secret"],
        "maxkey.login.cas.serverUrlPrefix": values["gateway_url"] + "/sign/authz/cas",
        "maxkey.login.cas.service": values["gateway_url"] + "/maxkey-mgt/passport/trust/auth",
    }


def _base_replacements(values):
    return {
        "gateway_port": str(values["gateway_port"]),
        "sign_port": str(values["sign_port"]),
        "mgt_port": str(values["mgt_port"]),
        "database_host": values["database_host"],
        "database_port": str(values["database_port"]),
        "database_name": values["database_name"],
        "database_user": values["database_user"],
        "database_password": values["database_password"],
        "datasource_url": values["datasource_url"],
        "server_host": values["server_host"],
        "gateway_url": values["gateway_url"],
        "data_directory": values["data_directory"],
        "log_directory": values["log_directory"],
        "frontend_root": str(FRONTEND_ROOT),
    }


def _secret_replacements(secrets):
    if not isinstance(secrets, dict):
        raise ConfigurationError("Local MaxKey secret material is missing")
    jwt = secrets.get("jwt_secret")
    refresh = secrets.get("jwt_refresh_secret")
    for label, value in (("jwt.secret", jwt), ("jwt-refresh.secret", refresh)):
        if (not isinstance(value, str) or len(value) < 32 or len(value) > 256
                or not re.fullmatch(r"[A-Za-z0-9._-]+", value)):
            raise ConfigurationError("Invalid configured MaxKey JWT secret: " + label)
    if jwt == refresh:
        raise ConfigurationError("MaxKey JWT and JWT refresh secrets must differ")
    return {"jwt_secret": jwt, "jwt_refresh_secret": refresh}


def _configured_secrets(values):
    return _secret_replacements({
        "jwt_secret": values.get("jwt_secret"),
        "jwt_refresh_secret": values.get("jwt_refresh_secret"),
    })


def _render_properties(parameters, kind, template_map, expected, replacements, label):
    raw = _content_value(parameters, kind)
    try:
        parsed_template = parse_properties(raw)
    except Exception:
        raise ConfigurationError("Invalid native properties content: " + kind)
    for key, placeholder in template_map.items():
        if key not in parsed_template:
            raise ConfigurationError("Required managed property is missing in %s: %s" % (kind, key))
        if parsed_template[key] != placeholder:
            raise ConfigurationError(
                "Managed property in %s must use its supplied placeholder: %s" % (kind, key)
            )
    _placeholders(raw, APP_ALLOWED_PLACEHOLDERS, kind)
    rendered = _render(raw, replacements, kind)
    try:
        parsed = parse_properties(rendered)
    except Exception:
        raise ConfigurationError("Invalid rendered native properties: " + kind)
    for key, value in expected.items():
        if key not in parsed or parsed[key] != value:
            raise ConfigurationError(
                "Rendered managed property has an unexpected value in %s: %s" % (kind, key)
            )
    return rendered if rendered.endswith("\n") else rendered + "\n"


def _render_gateway(parameters, replacements):
    raw = _content_value(parameters, "maxkey-gateway-config")
    _placeholders(raw, GATEWAY_ALLOWED_PLACEHOLDERS, "maxkey-gateway-config",
                  GATEWAY_REQUIRED_PLACEHOLDERS)
    rendered = _render(raw, replacements, "maxkey-gateway-config")
    return rendered if rendered.endswith("\n") else rendered + "\n"


def _file_sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def render_configuration(values, parameters, jdk):
    if not isinstance(jdk, dict) or not jdk.get("java_home") or not jdk.get("version"):
        raise ConfigurationError("A verified JDK 21 runtime is required")
    secrets = _configured_secrets(values)
    replacements = _base_replacements(values)
    replacements.update(secrets)
    files = {
        BACKEND_PROPERTIES: _render_properties(
            parameters, "maxkey-config", BACKEND_MANAGED_TEMPLATE,
            _expected_backend(values, secrets), replacements, "maxkey-config",
        ),
        MGT_PROPERTIES: _render_properties(
            parameters, "maxkey-mgt-config", MGT_MANAGED_TEMPLATE,
            _expected_mgt(values, secrets), replacements, "maxkey-mgt-config",
        ),
        NGINX_CONF: _render_gateway(parameters, replacements),
    }
    document = {
        "service": SERVICE,
        "service_version": VERSION,
        "configuration_schema": 1,
        "maxkey_hosts": values["maxkey_hosts"],
        "gateway_port": values["gateway_port"],
        "sign_port": values["sign_port"],
        "mgt_port": values["mgt_port"],
        "database_host": values["database_host"],
        "database_port": values["database_port"],
        "data_directory": values["data_directory"],
        "log_directory": values["log_directory"],
        "database_name": values["database_name"],
        "database_user": values["database_user"],
        "database_password_fingerprint": database_password_fingerprint(values),
        "external_url": values["external_url"],
        "server_host": values["server_host"],
        "gateway_url": values["gateway_url"],
        "datasource_url": values["datasource_url"],
        "jvm_min_mb": values["jvm_min_mb"],
        "jvm_max_mb": values["jvm_max_mb"],
        "java_home": jdk["java_home"],
        "java_version": jdk["version"],
        "file_sha256": {name: _file_sha256(files[name]) for name in CONFIG_FILES},
    }
    encoded = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return files, hashlib.sha256(encoded.encode("utf-8")).hexdigest()

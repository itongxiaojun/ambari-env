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
import ipaddress
import json
import re
from urllib.parse import urlsplit

from native_config import ConfigurationError, content

SERVICE = "JUMPSERVER"
PACKAGE_NAME = "jumpserver"
PACKAGE_VERSION = "1.1.0.3"
SERVICE_DEFINITION_VERSION = "1.0"
EXTENSION = "JUMPSERVER/1.0"
COMPONENT = "JUMPSERVER_SERVER"
DATA_COMPONENT = "JUMPSERVER_DATA"
SOFTWARE_VERSION = "5.2.1"
IMAGE_VERSION = "v5.2.1-ce"
ANSIBLE_EXECUTOR_VERSION = "v5.2.1"

INSTALLER_VERSION = "5.2.1"
INSTALLER_FILE = "jumpserver-installer-v5.2.1.tar.gz"
INSTALLER_URL = (
    "http://192.168.100.103:8081/repository/raw/ambari-env/"
    "jumpserver/1.1.0.0/" + INSTALLER_FILE
)
INSTALLER_SHA256 = "4ae7b278569039fb6cb8829aa001919de3cbae13b65184f632a5eae5a81dd548"
INSTALLER_SIZE = 132403

DOCKER_VERSION = "29.7.2"
DOCKER_FILE = "docker-29.7.2.tgz"
DOCKER_URL = (
    "http://192.168.100.103:8081/repository/raw/ambari-env/"
    "jumpserver/1.1.0.0/docker-29.7.2.tgz"
)
DOCKER_SHA256 = "803d433f226db4776e1768fd319fc6c6e4935a456acf84fcc0080818b854bc8f"
DOCKER_SIZE = 85700518

COMPOSE_VERSION = "v2.40.3"
COMPOSE_FILE = "docker-compose-linux-x86_64"
COMPOSE_URL = (
    "http://192.168.100.103:8081/repository/raw/ambari-env/"
    "jumpserver/1.1.0.0/" + COMPOSE_FILE
)
COMPOSE_SHA256 = "dba9d98e1ba5bfe11d88c99b9bd32fc4a0624a30fafe68eea34d61a3e42fd372"
COMPOSE_SIZE = 76593282

APP_IMAGE_REFS = (
    "jumpserver/core:" + IMAGE_VERSION,
    "jumpserver/koko:" + IMAGE_VERSION,
    "jumpserver/chen:" + IMAGE_VERSION,
    "jumpserver/kael:" + IMAGE_VERSION,
    "jumpserver/web:" + IMAGE_VERSION,
    "jumpserver/ansible-executor:" + ANSIBLE_EXECUTOR_VERSION,
)
DATA_IMAGE_REFS = (
    "postgres:18.7-trixie",
    "redis:8.10.3-trixie",
)
IMAGE_REFS = APP_IMAGE_REFS + DATA_IMAGE_REFS

APP_CONTAINER_NAMES = (
    "jms_core",
    "jms_celery",
    "jms_koko",
    "jms_chen",
    "jms_kael",
    "jms_web",
    "jms_ansible_executor",
)
DATA_CONTAINER_NAMES = (
    "jms_postgresql",
    "jms_redis",
)
CONTAINER_NAMES = APP_CONTAINER_NAMES
HEALTHCONTAINER_NAMES = APP_CONTAINER_NAMES

# Paths owned by this package.  A deployment must not adopt unrelated files.
ROOT = "/opt/ambari-jumpserver"
INSTALLER_DIR = ROOT + "/installer-" + INSTALLER_VERSION
DOCKER_INSTALL = ROOT + "/docker"
DOCKER_BIN_DIR = DOCKER_INSTALL + "/bin"
STATE_DIR = "/var/lib/ambari-jumpserver"
CACHE_DIR = "/var/cache/ambari-jumpserver"
LOG_DIR = "/var/log/ambari-jumpserver"
CONFIG_ROOT = "/etc/ambari-jumpserver"
CONFIG_DIR = CONFIG_ROOT + "/config"
CONFIG_FILE = CONFIG_DIR + "/config.txt"
DATA_CONFIG_DIR = CONFIG_ROOT + "/data"
DATA_REDIS_CONF = DATA_CONFIG_DIR + "/redis/redis.conf"
DOCKER_CONFIG_DIR = CONFIG_ROOT + "/docker"
SYSTEM_COMPOSE_PLUGIN = "/usr/local/libexec/docker/cli-plugins/docker-compose"
DOCKER_SOCKET = "/var/run/ambari-jumpserver-docker.sock"
DOCKER_HOST = "unix://" + DOCKER_SOCKET
DOCKER_DAEMON_CONFIG = "/etc/docker/daemon.json"
DOCKER_OWNERSHIP_MARKER = STATE_DIR + "/docker-config-owner.json"
DOCKER_APPLIED_HASH = STATE_DIR + "/docker-config-applied.sha256"
DOCKER_UNIT = "/etc/systemd/system/ambari-jumpserver-docker.service"
DOCKER_UNIT_NAME = "ambari-jumpserver-docker.service"
INSTALL_RECEIPT = STATE_DIR + "/install.json"
STARTED_MARKER = STATE_DIR + "/started.json"
DATA_INSTALL_RECEIPT = STATE_DIR + "/install-data.json"
DATA_STARTED_MARKER = STATE_DIR + "/started-data.json"
CONFIG_KEYS_FILE = STATE_DIR + "/config-keys.json"
DOCKER_MARKER = DOCKER_BIN_DIR + "/.ambari-jumpserver-docker.json"
INSTALLER_MARKER = INSTALLER_DIR + "/.ambari-jumpserver-installer.json"

MAX_CONFIG_BYTES = 256 * 1024

DEFAULT_CONFIG = """# JumpServer Community Edition v5.2.1 native configuration.
# Managed by the Ambari JUMPSERVER management pack.
# Values in double-brace placeholders come from jumpserver-env and must be kept.
# Save and restart the JUMPSERVER service to apply changes. Saving alone does not
# recreate the running containers and the service check will report the drift.
# Secrets are never stored in this content editor.

############################## Installation Configuration ##############################
VOLUME_DIR={{volume_dir}}
DOCKER_DIR={{docker_dir}}

# Keep this value secret. It must be identical across nodes and when restoring.
SECRET_KEY={{secret_key}}
BOOTSTRAP_TOKEN={{bootstrap_token}}

LOG_LEVEL=ERROR
DOCKER_SUBNET=192.168.250.0/24
DOCKER_EXECUTOR_SUBNET=192.168.252.0/24
USE_IPV6=0

############################## Database and Cache ######################################
# The database and cache are provided by the separate JUMPSERVER_DATA node.
DB_ENGINE=postgresql
DB_HOST={{db_host}}
DB_PORT={{db_port}}
DB_USER=postgres
DB_PASSWORD={{db_password}}
DB_NAME=jumpserver

REDIS_HOST={{redis_host}}
REDIS_PORT={{redis_port}}
REDIS_PASSWORD={{redis_password}}

############################## Access Ports ############################################
HTTP_PORT={{http_port}}
HTTPS_PORT={{https_port}}
KOKO_SSH_PORT={{ssh_port}}
KOKO_WEB_PROXY_PORT={{web_proxy_port}}

############################## Edition and Components ##################################
# Community Edition only. The xpack/JDMC components are not managed here.
USE_XPACK=0
CORE_HOST=http://core:8080
CORE_ENABLED=1
CELERY_ENABLED=1
KOKO_ENABLED=1
CHEN_ENABLED=1
KAEL_ENABLED=1
WEB_ENABLED=1
ANSIBLE_EXECUTOR_ENABLED=1

# OpenBao/Vault and SSH CA are not managed by this package.
OPENBAO_EXTERNAL=false
VAULT_ENABLED=false
SSH_CA_ENABLED=false

############################## Images and Runtime ######################################
IMAGE_PULL_PREFIX={{image_pull_prefix}}
IMAGE_PULL_POLICY=IfNotPresent
LANGUAGE_CODE=zh
TZ=Asia/Shanghai
INSTALLATION_TELEMETRY_ENABLED=false
"""

# The managed key -> placeholder mapping.  A managed key must use exactly its
# placeholder in jumpserver-conf; otherwise secrets or deployment identity
# would silently diverge from jumpserver-env.
MANAGED_KEYS = {
    "VOLUME_DIR": "volume_dir",
    "DOCKER_DIR": "docker_dir",
    "SECRET_KEY": "secret_key",
    "BOOTSTRAP_TOKEN": "bootstrap_token",
    "DB_HOST": "db_host",
    "DB_PORT": "db_port",
    "DB_PASSWORD": "db_password",
    "REDIS_HOST": "redis_host",
    "REDIS_PORT": "redis_port",
    "REDIS_PASSWORD": "redis_password",
    "HTTP_PORT": "http_port",
    "HTTPS_PORT": "https_port",
    "KOKO_SSH_PORT": "ssh_port",
    "KOKO_WEB_PROXY_PORT": "web_proxy_port",
    "IMAGE_PULL_PREFIX": "image_pull_prefix",
}

REQUIRED_CONFIG_KEYS = (
    "VOLUME_DIR", "DOCKER_DIR", "SECRET_KEY", "BOOTSTRAP_TOKEN",
    "LOG_LEVEL", "DOCKER_SUBNET", "DOCKER_EXECUTOR_SUBNET", "USE_IPV6",
    "DB_ENGINE", "DB_HOST", "DB_PORT", "DB_USER", "DB_PASSWORD", "DB_NAME",
    "REDIS_HOST", "REDIS_PORT", "REDIS_PASSWORD",
    "HTTP_PORT", "HTTPS_PORT", "KOKO_SSH_PORT", "KOKO_WEB_PROXY_PORT",
    "USE_XPACK", "CORE_HOST", "CORE_ENABLED", "CELERY_ENABLED",
    "KOKO_ENABLED", "CHEN_ENABLED", "KAEL_ENABLED", "WEB_ENABLED",
    "ANSIBLE_EXECUTOR_ENABLED", "OPENBAO_EXTERNAL", "VAULT_ENABLED",
    "SSH_CA_ENABLED", "IMAGE_PULL_PREFIX", "IMAGE_PULL_POLICY",
    "LANGUAGE_CODE", "TZ", "INSTALLATION_TELEMETRY_ENABLED",
)

FIXED_CONFIG_VALUES = {
    "USE_IPV6": "0",
    "DB_ENGINE": "postgresql",
    "DB_USER": "postgres",
    "DB_NAME": "jumpserver",
    "USE_XPACK": "0",
    "CORE_HOST": "http://core:8080",
    "CORE_ENABLED": "1",
    "CELERY_ENABLED": "1",
    "KOKO_ENABLED": "1",
    "CHEN_ENABLED": "1",
    "KAEL_ENABLED": "1",
    "WEB_ENABLED": "1",
    "ANSIBLE_EXECUTOR_ENABLED": "1",
    "OPENBAO_EXTERNAL": "false",
    "VAULT_ENABLED": "false",
    "SSH_CA_ENABLED": "false",
}

# Password/secret name -> (config placeholder, minimum length, maximum length)
SECRETS = {
    "secret_key": ("SECRET_KEY", 32, 128),
    "bootstrap_token": ("BOOTSTRAP_TOKEN", 16, 128),
    "db_password": ("DB_PASSWORD", 12, 128),
    "redis_password": ("REDIS_PASSWORD", 12, 128),
}
SAFE_SECRET = re.compile(r"^[A-Za-z0-9_.-]+$")
SAFE_HOST = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]*$")
SAFE_PATH = re.compile(r"^/var/lib/ambari-jumpserver(?:/[A-Za-z0-9_.-]+)*$")
SAFE_SHARED_PATH = re.compile(r"^/(?:mnt|data)(?:/[A-Za-z0-9_.-]+)+$")
SAFE_IMAGE_PREFIX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$")
KEY_LINE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
PLACEHOLDER = re.compile(r"\{\{([^{}]+)\}\}")
SUBNET = re.compile(r"^[0-9.]+/[0-9]{1,2}$")
SUPPORTED_LANGUAGES = {"zh", "en", "ja", "es", "ko", "ru", "vi"}
SUPPORTED_LOG_LEVELS = {"DEBUG", "INFO", "WARN", "ERROR"}
SUPPORTED_IMAGE_PULL_POLICIES = {"Always", "IfNotPresent"}
SUPPORTED_TELEMETRY = {"true", "false"}


def _string(value, name):
    if not isinstance(value, str):
        raise ConfigurationError("Invalid configuration value: " + name)
    return value


def _boolean(value, name):
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in {"true", "false"}:
        return value.strip().lower() == "true"
    raise ConfigurationError("Invalid boolean configuration: " + name)


def _integer(value, name, low, high):
    if isinstance(value, bool):
        raise ConfigurationError("Invalid integer configuration: " + name)
    if isinstance(value, int):
        number = value
    elif isinstance(value, str) and re.fullmatch(r"-?[0-9]{1,6}", value.strip()):
        number = int(value.strip())
    else:
        raise ConfigurationError("Invalid integer configuration: " + name)
    if number < low or number > high:
        raise ConfigurationError("Out-of-range configuration: " + name)
    return number


def _host(value, name):
    value = _string(value, name)
    if not SAFE_HOST.fullmatch(value):
        raise ConfigurationError("Invalid host configuration: " + name)
    return value


def _path(value, name, shared=False):
    value = _string(value, name)
    pattern = SAFE_PATH
    if shared:
        pattern = re.compile(SAFE_PATH.pattern + "|" + SAFE_SHARED_PATH.pattern)
    if (len(value) > 200 or not pattern.fullmatch(value)
            or ".." in value.split("/") or "//" in value):
        allowed = "/var/lib/ambari-jumpserver"
        if shared:
            allowed += " or /mnt (or /data)"
        raise ConfigurationError(
            name + " must be an absolute path below " + allowed)
    return value


def _bind_ip(value, name):
    value = _string(value, name).strip()
    if not value:
        return "0.0.0.0"
    try:
        address = ipaddress.IPv4Address(value)
    except ValueError:
        raise ConfigurationError("Invalid IPv4 bind address: " + name)
    if address.is_loopback or address.is_link_local or address.is_multicast:
        raise ConfigurationError("Unsupported bind address: " + name)
    return str(address)


def _host_list(value, name):
    value = _string(value, name).strip()
    hosts = [item.strip() for item in value.split(",") if item.strip()]
    if not hosts:
        raise ConfigurationError("Missing host list: " + name)
    if len(hosts) != len(set(hosts)):
        raise ConfigurationError("Duplicate host in list: " + name)
    for host in hosts:
        _host(host, name)
    return sorted(hosts)


def _same_host(left, right):
    left = (left or "").strip().lower()
    right = (right or "").strip().lower()
    if not left or not right:
        return False
    return (left == right or left.split(".")[0] == right.split(".")[0])


def _url(value):
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ConfigurationError("Invalid HTTP(S) source URL")
    if not value:
        return ""
    if any(ord(char) < 33 for char in value) or len(value) > 2048:
        raise ConfigurationError("Invalid HTTP(S) source URL")
    try:
        parsed = urlsplit(value)
    except ValueError:
        raise ConfigurationError("Invalid HTTP(S) source URL")
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname
            or parsed.username or parsed.password or parsed.query
            or parsed.fragment):
        raise ConfigurationError(
            "Source URL must be HTTP(S) without credentials, query or fragment")
    return value


def _secret(value, name, minimum, maximum):
    value = _string(value, name)
    if (len(value) < minimum or len(value) > maximum
            or not SAFE_SECRET.fullmatch(value)):
        raise ConfigurationError(
            name + " must be %d-%d characters using A-Z, a-z, 0-9, underscore, dot or hyphen"
            % (minimum, maximum))
    return value


def _image_prefix(value):
    if value is None:
        value = ""
    value = _string(value, "image_pull_prefix").strip()
    if not value:
        return ""
    value = value.rstrip("/")
    if (len(value) > 255 or not SAFE_IMAGE_PREFIX.fullmatch(value)
            or "//" in value or ".." in value.split("/") or "@" in value):
        raise ConfigurationError("Invalid image_pull_prefix")
    return value


def _registry_mirrors(value):
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ConfigurationError("registry_mirrors must be a comma-separated string")
    if not value.strip():
        return []
    mirrors = []
    for raw in value.split(","):
        mirror = raw.strip()
        if not mirror:
            raise ConfigurationError("Empty registry mirror entry")
        parsed = urlsplit(mirror)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username
                or parsed.password or parsed.query or parsed.fragment
                or parsed.path not in {"", "/"}):
            raise ConfigurationError(
                "registry_mirrors entries must be HTTPS origins without credentials or paths")
        normalized = "https://" + parsed.netloc
        if normalized in mirrors:
            raise ConfigurationError("Duplicate registry mirror")
        mirrors.append(normalized)
    if len(mirrors) > 5:
        raise ConfigurationError("At most five registry mirrors are supported")
    return mirrors


def parse_config_text(source):
    if not isinstance(source, str):
        raise ConfigurationError("Configuration content must be text")
    if len(source.encode("utf-8")) > MAX_CONFIG_BYTES:
        raise ConfigurationError("Configuration content is too large")
    if "\x00" in source or "\r" in source:
        raise ConfigurationError("Configuration content must use LF and contain no NUL")
    values = {}
    for raw in source.split("\n"):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = KEY_LINE.fullmatch(line)
        if not match:
            raise ConfigurationError("Invalid configuration line: expected KEY=VALUE")
        key, value = match.group(1), match.group(2)
        if key in values:
            raise ConfigurationError("Duplicate configuration key: " + key)
        if len(value) > 8192 or "\x00" in value:
            raise ConfigurationError("Invalid configuration value for " + key)
        values[key] = value
    return values


def _validate_subnets(values):
    networks = []
    for key in ("DOCKER_SUBNET", "DOCKER_EXECUTOR_SUBNET"):
        value = values.get(key)
        if not isinstance(value, str) or not SUBNET.fullmatch(value):
            raise ConfigurationError("Invalid Docker subnet: " + key)
        try:
            network = ipaddress.IPv4Network(value)
        except ValueError:
            raise ConfigurationError("Invalid Docker subnet: " + key)
        if (network.prefixlen < 8 or network.is_loopback or network.is_link_local
                or network.is_multicast or network.is_unspecified):
            raise ConfigurationError("Unsupported Docker subnet: " + key)
        networks.append(network)
    if networks[0].overlaps(networks[1]):
        raise ConfigurationError("Docker subnets must not overlap")


def _validate_config(values):
    missing = [key for key in REQUIRED_CONFIG_KEYS if key not in values]
    if missing:
        raise ConfigurationError(
            "Missing required JumpServer configuration key(s): " + ", ".join(missing))
    for key, expected in FIXED_CONFIG_VALUES.items():
        if values.get(key) != expected:
            raise ConfigurationError(
                "Unsupported value for managed JumpServer setting: " + key)
    if values.get("LOG_LEVEL") not in SUPPORTED_LOG_LEVELS:
        raise ConfigurationError("Unsupported LOG_LEVEL")
    if values.get("LANGUAGE_CODE") not in SUPPORTED_LANGUAGES:
        raise ConfigurationError("Unsupported LANGUAGE_CODE")
    if not re.fullmatch(r"[A-Za-z0-9_+./-]{1,64}", values.get("TZ", "")):
        raise ConfigurationError("Invalid TZ")
    if values.get("IMAGE_PULL_POLICY") not in SUPPORTED_IMAGE_PULL_POLICIES:
        raise ConfigurationError("Unsupported IMAGE_PULL_POLICY")
    if values.get("INSTALLATION_TELEMETRY_ENABLED") not in SUPPORTED_TELEMETRY:
        raise ConfigurationError("Unsupported INSTALLATION_TELEMETRY_ENABLED")
    for key, allowed in {
            "NAMESPACE": {"", "jumpserver"},
            "HA_MODE": {"", "0", "false"},
            "USE_MINIO": {"", "0", "false"},
            "USE_ES": {"", "0", "false"},
            "USE_LOKI": {"", "0", "false"}}.items():
        if key in values and values.get(key) not in allowed:
            raise ConfigurationError("Unsupported JumpServer extension setting: " + key)
    _validate_subnets(values)


def _validate_template(template):
    if not isinstance(template, str) or not template.strip():
        raise ConfigurationError("jumpserver-conf content must not be empty")
    if len(template.encode("utf-8")) > MAX_CONFIG_BYTES:
        raise ConfigurationError("jumpserver-conf content is too large")
    if "\x00" in template or "\r" in template:
        raise ConfigurationError("jumpserver-conf must use LF and contain no NUL")
    allowed = set(MANAGED_KEYS.values())
    for token in PLACEHOLDER.findall(template):
        if token not in allowed:
            raise ConfigurationError("Unknown configuration placeholder: " + token)
    raw_values = parse_config_text(template)
    for key, placeholder in MANAGED_KEYS.items():
        if key not in raw_values:
            raise ConfigurationError("Required managed placeholder is missing: " + key)
        if raw_values[key] != "{{" + placeholder + "}}":
            raise ConfigurationError(
                "Managed setting must use its placeholder: " + key)
    missing = [key for key in REQUIRED_CONFIG_KEYS if key not in raw_values]
    if missing:
        raise ConfigurationError(
            "Missing required JumpServer configuration key(s): " + ", ".join(missing))
    _validate_config(raw_values)


def render_config(template, replacements):
    _validate_template(template)
    def substitute(match):
        token = match.group(1)
        if token not in replacements:
            raise ConfigurationError("Unknown configuration placeholder: " + token)
        return str(replacements[token])

    rendered = PLACEHOLDER.sub(substitute, template)
    if "{{" in rendered or "}}" in rendered:
        raise ConfigurationError("Unresolved configuration placeholder remains")
    values = parse_config_text(rendered)
    _validate_config(values)
    for key, placeholder in MANAGED_KEYS.items():
        if values.get(key) != str(replacements[placeholder]):
            raise ConfigurationError(
                "Rendered setting differs from jumpserver-env: " + key)
    return rendered if rendered.endswith("\n") else rendered + "\n", values


def config_digest(values):
    payload = json.dumps(values, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def data_profile(settings):
    values = settings.get("config_values") or {}
    return {
        "db_name": values.get("DB_NAME", "jumpserver"),
        "db_user": values.get("DB_USER", "postgres"),
        "db_password": settings["db_password"],
        "redis_password": settings["redis_password"],
        "db_expose_host": settings["db_expose_host"],
        "db_expose_port": settings["db_expose_port"],
        "redis_expose_port": settings["redis_expose_port"],
        "data_volume_dir": settings["data_volume_dir"],
        "docker_dir": settings["docker_dir"],
        "docker_subnet": values.get("DOCKER_SUBNET", "192.168.250.0/24"),
        "docker_executor_subnet": values.get(
            "DOCKER_EXECUTOR_SUBNET", "192.168.252.0/24"),
        "timezone": values.get("TZ", "Asia/Shanghai"),
        "images": list(DATA_IMAGE_REFS),
    }


def data_digest(settings):
    payload = json.dumps(
        data_profile(settings), sort_keys=True, separators=(",", ":"),
        ensure_ascii=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def parse_parameters(parameters):
    if not isinstance(parameters, dict):
        raise ConfigurationError("Missing JumpServer service parameters")
    role = (parameters.get("component") or "").strip()
    if role not in {"server", "data", "check"}:
        raise ConfigurationError("Unsupported JUMPSERVER component role")
    server_hosts = _host_list(parameters.get("server_hosts"), "server_hosts")
    data_host = _host(parameters.get("data_host"), "data_host")
    if any(_same_host(data_host, host) for host in server_hosts):
        raise ConfigurationError(
            "JUMPSERVER_DATA must run on a host separate from JUMPSERVER_SERVER")
    hostname = (parameters.get("hostname") or "").strip()
    if hostname:
        _host(hostname, "hostname")
    if role == "server":
        if not hostname or not any(_same_host(hostname, host) for host in server_hosts):
            raise ConfigurationError(
                "JUMPSERVER_SERVER action must run on an assigned server host")
    elif role == "data":
        if not hostname or not _same_host(hostname, data_host):
            raise ConfigurationError("JUMPSERVER_DATA action must run on data_host")
    http_port = _integer(parameters.get("http_port"), "http_port", 1, 65535)
    https_port = _integer(parameters.get("https_port", "0"), "https_port", 0, 65535)
    ssh_port = _integer(parameters.get("ssh_port"), "ssh_port", 1, 65535)
    web_proxy_port = _integer(
        parameters.get("web_proxy_port"), "web_proxy_port", 1, 65535)
    db_expose_host = _bind_ip(parameters.get("db_expose_host", "0.0.0.0"), "db_expose_host")
    db_expose_port = _integer(
        parameters.get("db_expose_port", "25432"), "db_expose_port", 1, 65535)
    redis_expose_port = _integer(
        parameters.get("redis_expose_port", "26379"), "redis_expose_port", 1, 65535)
    used = [http_port, ssh_port, web_proxy_port, db_expose_port, redis_expose_port]
    if https_port:
        used.append(https_port)
    if len(set(used)) != len(used):
        raise ConfigurationError("Exposed JumpServer ports must be distinct")
    volume_dir = _path(parameters.get("volume_dir"), "volume_dir", shared=True)
    data_volume_dir = _path(parameters.get("data_volume_dir"), "data_volume_dir")
    docker_dir = _path(parameters.get("docker_dir"), "docker_dir")
    if volume_dir == docker_dir:
        raise ConfigurationError("volume_dir and docker_dir must differ")
    if data_volume_dir == docker_dir:
        raise ConfigurationError("data_volume_dir and docker_dir must differ")
    if (len(server_hosts) > 1
            and volume_dir.startswith("/var/lib/ambari-jumpserver")):
        raise ConfigurationError(
            "Multiple JUMPSERVER_SERVER hosts require volume_dir on a shared mount below /mnt")
    image_pull_prefix = _image_prefix(parameters.get("image_pull_prefix", ""))
    mirrors = _registry_mirrors(parameters.get("registry_mirrors", ""))
    installer_url = _url(parameters.get("installer_url", "")) or INSTALLER_URL
    docker_url = _url(parameters.get("docker_url", "")) or DOCKER_URL
    compose_url = _url(parameters.get("compose_url", "")) or COMPOSE_URL
    secrets = {}
    for name, (_, minimum, maximum) in SECRETS.items():
        secrets[name] = _secret(parameters.get(name), name, minimum, maximum)
    if len(set(secrets.values())) != len(secrets):
        raise ConfigurationError("Secret properties must have distinct values")
    local_role = "remote"
    if hostname and _same_host(hostname, data_host):
        local_role = "data"
    elif hostname and any(_same_host(hostname, host) for host in server_hosts):
        local_role = "server"
    if role == "data" or (role == "check" and local_role == "data"):
        db_host, db_port, redis_host, redis_port = "postgresql", 5432, "redis", 6379
    else:
        db_host = data_host
        db_port = db_expose_port
        redis_host = data_host
        redis_port = redis_expose_port
    template = content(parameters, "jumpserver-conf", fallback=DEFAULT_CONFIG)
    rendered, values = render_config(template, {
        "volume_dir": volume_dir,
        "docker_dir": docker_dir,
        "db_host": db_host,
        "db_port": db_port,
        "redis_host": redis_host,
        "redis_port": redis_port,
        "http_port": http_port,
        "https_port": https_port,
        "ssh_port": ssh_port,
        "web_proxy_port": web_proxy_port,
        "image_pull_prefix": image_pull_prefix,
        "secret_key": secrets["secret_key"],
        "bootstrap_token": secrets["bootstrap_token"],
        "db_password": secrets["db_password"],
        "redis_password": secrets["redis_password"],
    })
    settings = {
        "server_host": hostname if hostname else (
            data_host if role == "data" else server_hosts[0]),
        "server_hosts": server_hosts,
        "data_host": data_host,
        "local_host": hostname,
        "local_role": local_role,
        "hostname": hostname,
        "component": role,
        "http_port": http_port,
        "https_port": https_port,
        "ssh_port": ssh_port,
        "web_proxy_port": web_proxy_port,
        "db_host": db_host,
        "db_port": db_port,
        "redis_host": redis_host,
        "redis_port": redis_port,
        "db_expose_host": db_expose_host,
        "db_expose_port": db_expose_port,
        "redis_expose_port": redis_expose_port,
        "volume_dir": volume_dir,
        "data_volume_dir": data_volume_dir,
        "docker_dir": docker_dir,
        "image_pull_prefix": image_pull_prefix,
        "registry_mirrors": mirrors,
        "installer_url": installer_url,
        "docker_url": docker_url,
        "compose_url": compose_url,
        "secret_key": secrets["secret_key"],
        "bootstrap_token": secrets["bootstrap_token"],
        "db_password": secrets["db_password"],
        "redis_password": secrets["redis_password"],
        "config_template": template,
        "config_rendered": rendered,
        "config_values": values,
        "authored_keys": sorted(values.keys()),
        "config_sha256": config_digest(values),
        "ports": [http_port, ssh_port, web_proxy_port] + ([https_port] if https_port else []),
        "data_ports": [db_expose_port, redis_expose_port],
    }
    settings["data_sha256"] = data_digest(settings)
    return settings


def merge_config(rendered, existing, previous_authored):
    """Overlay rendered managed keys and preserve installer/runtime extras."""
    rendered_values = parse_config_text(rendered)
    existing_values = parse_config_text(existing) if existing else {}
    previous = set(previous_authored or [])
    if any(not isinstance(key, str) for key in previous):
        raise ConfigurationError("Invalid previous managed key state")
    extras = {
        key: value for key, value in existing_values.items()
        if key not in rendered_values and key not in previous
    }
    text = rendered if rendered.endswith("\n") else rendered + "\n"
    if extras:
        text += "\n# Preserved runtime settings (managed by the installer/upgrader)\n"
        text += "".join(key + "=" + value + "\n" for key, value in sorted(extras.items()))
    merged = parse_config_text(text)
    if any(merged.get(key) != value for key, value in rendered_values.items()):
        raise ConfigurationError("Rendered configuration could not be merged safely")
    return text, sorted(rendered_values.keys())


def docker_configuration(values):
    """Build the private Docker daemon configuration; contains no credentials."""
    config = {
        "data-root": values["docker_dir"],
        "storage-driver": "vfs",
        "features": {"containerd-snapshotter": False},
        "log-driver": "json-file",
        "log-opts": {"max-size": "10m", "max-file": "3"},
        "live-restore": True,
        "iptables": True,
        "ip-forward": True,
    }
    if values.get("registry_mirrors"):
        config["registry-mirrors"] = list(values["registry_mirrors"])
    return config


def docker_profile(settings):
    """Return the Docker profile used by the ownership and apply checks."""
    config = docker_configuration(settings)
    payload = json.dumps(config, sort_keys=True, separators=(",", ":"))
    return config, hashlib.sha256(payload.encode("utf-8")).hexdigest()


def preflight_receipt_consistency(settings, receipt):
    if not isinstance(receipt, dict):
        raise ConfigurationError("Invalid JumpServer installation receipt")
    if receipt.get("volume_dir") != settings["volume_dir"]:
        raise ConfigurationError(
            "Changing volume_dir after installation is refused because it would hide existing data")
    if receipt.get("docker_dir") != settings["docker_dir"]:
        raise ConfigurationError(
            "Changing docker_dir after installation is refused because it would abandon existing Docker data")
    return True


def preflight_data_receipt_consistency(settings, receipt):
    if not isinstance(receipt, dict):
        raise ConfigurationError("Invalid JumpServer data installation receipt")
    if receipt.get("data_volume_dir") != settings["data_volume_dir"]:
        raise ConfigurationError(
            "Changing data_volume_dir after installation is refused because it would hide existing database files")
    if receipt.get("docker_dir") != settings["docker_dir"]:
        raise ConfigurationError(
            "Changing docker_dir after installation is refused because it would abandon existing Docker data")
    return True


def default_parameters(host="node1.ambari-cluster.local",
                       data_host="node4.ambari-cluster.local"):
    return {
        "server_hosts": host,
        "data_host": data_host,
        "hostname": host,
        "component": "server",
        "http_port": "80",
        "https_port": "0",
        "ssh_port": "2222",
        "web_proxy_port": "5001",
        "db_expose_host": "0.0.0.0",
        "db_expose_port": "25432",
        "redis_expose_port": "26379",
        "volume_dir": "/var/lib/ambari-jumpserver/data",
        "data_volume_dir": "/var/lib/ambari-jumpserver/data",
        "docker_dir": "/var/lib/ambari-jumpserver/docker",
        "image_pull_prefix": "",
        "registry_mirrors": "",
        "installer_url": "",
        "docker_url": "",
        "compose_url": "",
        "secret_key": "A" * 40,
        "bootstrap_token": "B" * 24,
        "db_password": "C" * 20,
        "redis_password": "D" * 20,
        "native_configs": {
            "schema_version": 1,
            "types": {"jumpserver-conf": {"content": DEFAULT_CONFIG}},
        },
    }

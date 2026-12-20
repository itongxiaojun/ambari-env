"""Configuration and identity helpers for the Ambari ClickHouse service."""

import hashlib
import ipaddress
import re
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree
from xml.sax.saxutils import escape as xml_escape

from managed_runtime import host_value, path_value, port_value
from native_config import ConfigurationError, section

SERVICE = "clickhouse"
SERVICE_NAME = "CLICKHOUSE"
VERSION = "26.8.66.20"
TAG = "v26.8.66.20-lts"
EXTENSION = "CLICKHOUSE/1.0"

UPSTREAM_SOURCE_URL = (
    "https://github.com/ClickHouse/ClickHouse/releases/download/v26.8.66.20-lts/"
    "clickhouse-common-static-26.8.66.20-amd64.tgz"
)
MIRROR_SOURCE_URL = (
    "http://192.168.100.103:8081/repository/raw/ambari-env/clickhouse/1.1.0.0/"
    "clickhouse-common-static-26.8.66.20-amd64.tgz"
)
SOURCE_URL = MIRROR_SOURCE_URL
SOURCE_SHA256 = "6da3a7fe3ce9cc023ee0a2566a6194b0e31d67996deaad7e323092ba8093b467"
SOURCE_SHA512 = (
    "28d76fd2ae59ac5f6fa86c6e513c0a32a969342169d7dc82bca1dcc3b5b9fbe4"
    "2e9b1241af6f112c743111b38ac26180a11d3416876be6f2e8d897fd98f64fb6"
)
ARCHIVE_SIZE = 238215630
ARCHIVE_PREFIX = "clickhouse-common-static-26.8.66.20"
REQUIRED_FILES = ("usr/bin/clickhouse",)

INSTALL_ROOT = Path("/opt/ambari-mpacks/clickhouse")
INSTALL_HOME = INSTALL_ROOT / VERSION
BINARY = INSTALL_HOME / "usr/bin/clickhouse"
CONF_DIR = Path("/etc/ambari-clickhouse")
CONFIG = CONF_DIR / "config.xml"
USERS = CONF_DIR / "users.xml"
RUNTIME = CONF_DIR / "runtime.json"
MARKER = CONF_DIR / "started.json"
LAUNCHER = CONF_DIR / "launcher.py"
UNIT = "ambari-clickhouse.service"
OWNERSHIP_MARKER = ".ambari-clickhouse-owned"

DEFAULT_DATA_DIRECTORY = "/var/lib/ambari-clickhouse"
DEFAULT_LOG_DIRECTORY = "/var/log/ambari-clickhouse"
DEFAULT_LISTEN_HOST = "0.0.0.0"
DEFAULT_TCP_PORT = 9100
DEFAULT_HTTP_PORT = 8123
DEFAULT_INTERSERVER_PORT = 9009
DEFAULT_ZK_PORT = 2181
DEFAULT_MAX_SERVER_MEMORY_MB = 4096
DEFAULT_MAX_MEMORY_USAGE_MB = 2048

ADMIN_USER = "admin"
READONLY_USER = "ck"
CLUSTER_USER = "cluster"
CLUSTER_NAME = "ck_cluster"

CONFIG_REQUIRED_PLACEHOLDERS = frozenset({
    "listen_host", "http_port", "tcp_port", "interserver_http_port", "data_dir",
    "log_dir", "users_config", "max_server_memory_usage", "local_host",
    "zookeeper_servers", "remote_cluster", "configuration_digest",
})
USERS_REQUIRED_PLACEHOLDERS = frozenset({
    "clickhouse_admin_password_sha256", "clickhouse_readonly_password_sha256",
    "clickhouse_cluster_password_sha256", "max_memory_usage",
})
PLACEHOLDER = re.compile(r"\{\{([A-Za-z_][A-Za-z0-9_]*)\}\}")
SHA256_HEX = re.compile(r"[0-9a-f]{64}")
WEAK_PASSWORDS = {
    "admin", "clickhouse", "password", "password123", "changeme", "123456",
    "123456789012", "qwertyuiop", "letmein",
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
            label + " must be an integer between %d and %d" % (minimum, maximum)
        )
    return value


def _port(value, label):
    if isinstance(value, bool):
        raise ConfigurationError(label + " must be an integer between 1 and 65535")
    if isinstance(value, int):
        if not 1 <= value <= 65535:
            raise ConfigurationError(label + " must be an integer between 1 and 65535")
        return value
    try:
        return port_value(value)
    except ValueError:
        raise ConfigurationError(label + " must be an integer between 1 and 65535")


def _host(value, label):
    try:
        return host_value(value)
    except ValueError:
        raise ConfigurationError(label + " must be an explicitly assigned hostname")


def _listen_host(value):
    if value in (None, ""):
        return DEFAULT_LISTEN_HOST
    if not isinstance(value, str) or value != value.strip():
        raise ConfigurationError("clickhouse-env/listen_host must be an address without spaces")
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        try:
            return host_value(value)
        except ValueError:
            raise ConfigurationError(
                "clickhouse-env/listen_host must be an IPv4/IPv6 address or a hostname"
            )


def _directory(value, root, label):
    try:
        directory = path_value(value, roots=(root,))
    except ValueError:
        raise ConfigurationError(
            "clickhouse-env/" + label + " must be an absolute path under " + root
        )
    if str(directory) == root.rstrip("/"):
        raise ConfigurationError("clickhouse-env/" + label + " must not be the root directory")
    return str(directory)


def _hosts(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ConfigurationError(label + " must be the Ambari-assigned host list")
    hosts = [item.strip() for item in value.split(",")]
    if any(not item for item in hosts):
        raise ConfigurationError(label + " contains an empty host")
    try:
        hosts = [host_value(host) for host in hosts]
    except ValueError:
        raise ConfigurationError(label + " contains an invalid host name")
    if len(set(hosts)) != len(hosts):
        raise ConfigurationError(label + " contains duplicate hosts")
    return tuple(sorted(hosts))


def source_url(value):
    if value in (None, ""):
        return SOURCE_URL
    if not isinstance(value, str):
        raise ConfigurationError("clickhouse-env/source_url must be an HTTP(S) URL")
    value = value.strip()
    parts = urlsplit(value)
    if (parts.scheme not in {"http", "https"} or not parts.netloc
            or parts.username or parts.password or parts.query or parts.fragment
            or not parts.path.endswith(".tgz")):
        raise ConfigurationError(
            "clickhouse-env/source_url must be a plain HTTP(S) .tgz URL without credentials, "
            "query or fragment"
        )
    return value


def password(value, label):
    if (not isinstance(value, str) or len(value) < 12 or len(value) > 256
            or any(char in value for char in "\r\n\x00")
            or value != value.strip()):
        raise ConfigurationError(
            label + " must contain 12 to 256 characters without surrounding whitespace or line breaks"
        )
    if value.lower() in WEAK_PASSWORDS:
        raise ConfigurationError(label + " must not be a default or dictionary password")
    return value


def sha256_password(secret):
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def settings(parameters):
    if not isinstance(parameters, dict):
        raise ConfigurationError("ClickHouse parameters must be an object")
    role = parameters.get("component")
    if role not in (None, "server", "check"):
        raise ConfigurationError("Unknown ClickHouse component role")

    server_hosts = _hosts(parameters.get("server_hosts"), "clickhouse-env/server_hosts")
    zookeeper_hosts = _hosts(
        parameters.get("zookeeper_hosts"), "clickhouse-env/zookeeper_hosts"
    )
    local_host = _host(parameters.get("hostname"), "clickhouse-env/hostname")
    if role == "server" and local_host not in server_hosts:
        raise ConfigurationError("The ClickHouse server placement differs from the assigned hosts")
    zookeeper_port = _port(parameters.get("zookeeper_port", str(DEFAULT_ZK_PORT)),
                           "clickhouse-env/zookeeper_port")

    tcp_port = _port(parameters.get("tcp_port", str(DEFAULT_TCP_PORT)),
                     "clickhouse-env/tcp_port")
    http_port = _port(parameters.get("http_port", str(DEFAULT_HTTP_PORT)),
                      "clickhouse-env/http_port")
    interserver_port = _port(parameters.get("interserver_http_port", str(DEFAULT_INTERSERVER_PORT)),
                             "clickhouse-env/interserver_http_port")
    if len({tcp_port, http_port, interserver_port}) != 3:
        raise ConfigurationError(
            "ClickHouse tcp_port, http_port and interserver_http_port must be distinct"
        )

    maximum = _integer(
        parameters.get("max_server_memory_mb", DEFAULT_MAX_SERVER_MEMORY_MB),
        "clickhouse-env/max_server_memory_mb", 256, 1048576,
    )
    query = _integer(
        parameters.get("max_memory_usage_mb", DEFAULT_MAX_MEMORY_USAGE_MB),
        "clickhouse-env/max_memory_usage_mb", 64, 1048576,
    )
    if query > maximum:
        raise ConfigurationError(
            "clickhouse-env/max_memory_usage_mb must not exceed max_server_memory_mb"
        )

    data_directory = _directory(
        parameters.get("data_directory", DEFAULT_DATA_DIRECTORY), "/var/lib/", "data_directory"
    )
    log_directory = _directory(
        parameters.get("log_directory", DEFAULT_LOG_DIRECTORY), "/var/log/", "log_directory"
    )
    admin_password = password(
        parameters.get("clickhouse_admin_password", ""),
        "clickhouse-env/clickhouse_admin_password",
    )
    readonly_password = password(
        parameters.get("clickhouse_readonly_password", ""),
        "clickhouse-env/clickhouse_readonly_password",
    )
    cluster_password = password(
        parameters.get("clickhouse_cluster_password", ""),
        "clickhouse-env/clickhouse_cluster_password",
    )
    if len({admin_password, readonly_password, cluster_password}) != 3:
        raise ConfigurationError(
            "clickhouse-env admin, read-only and cluster passwords must all differ"
        )

    return {
        "server_hosts": server_hosts,
        "zookeeper_hosts": zookeeper_hosts,
        "zookeeper_port": zookeeper_port,
        "hostname": local_host,
        "listen_host": _listen_host(parameters.get("listen_host", DEFAULT_LISTEN_HOST)),
        "tcp_port": tcp_port,
        "http_port": http_port,
        "interserver_http_port": interserver_port,
        "data_directory": data_directory,
        "log_directory": log_directory,
        "max_server_memory_mb": maximum,
        "max_server_memory_bytes": maximum * 1024 * 1024,
        "max_memory_usage_mb": query,
        "max_memory_usage_bytes": query * 1024 * 1024,
        "source_url": source_url(parameters.get("source_url", "")),
        "clickhouse_admin_password": admin_password,
        "clickhouse_readonly_password": readonly_password,
        "clickhouse_cluster_password": cluster_password,
    }


def _zookeeper_xml(values):
    nodes = []
    for index, host in enumerate(values["zookeeper_hosts"], 1):
        nodes.append(
            '<node index="%d"><host>%s</host><port>%d</port></node>'
            % (index, xml_escape(host), values["zookeeper_port"])
        )
    return "\n".join(nodes)


def _remote_cluster_xml(values):
    password = xml_escape(values["clickhouse_cluster_password"])
    shards = []
    for host in values["server_hosts"]:
        shards.append(
            "<shard><internal_replication>false</internal_replication><replica>"
            "<host>%s</host><port>%d</port><user>%s</user><password>%s</password>"
            "<secure>0</secure></replica></shard>"
            % (xml_escape(host), values["tcp_port"], CLUSTER_USER, password)
        )
    return "\n".join(shards)


def render_variables(values):
    return {
        "listen_host": values["listen_host"],
        "local_host": values["hostname"],
        "http_port": values["http_port"],
        "tcp_port": values["tcp_port"],
        "interserver_http_port": values["interserver_http_port"],
        "data_dir": values["data_directory"],
        "log_dir": values["log_directory"],
        "users_config": "users.xml",
        "zookeeper_servers": _zookeeper_xml(values),
        "remote_cluster": _remote_cluster_xml(values),
        "max_server_memory_usage": values["max_server_memory_bytes"],
        "max_memory_usage": values["max_memory_usage_bytes"],
        "clickhouse_admin_password_sha256": sha256_password(
            values["clickhouse_admin_password"]
        ),
        "clickhouse_readonly_password_sha256": sha256_password(
            values["clickhouse_readonly_password"]
        ),
        "clickhouse_cluster_password_sha256": sha256_password(
            values["clickhouse_cluster_password"]
        ),
    }


def _render(parameters, kind, variables, required, deferred=()):
    properties = section(parameters, kind)
    if set(properties) != {"content"} or not properties["content"].strip():
        raise ConfigurationError("A nonempty content property is required: " + kind)
    content = properties["content"]
    if not content.endswith("\n"):
        content += "\n"
    found = set(PLACEHOLDER.findall(content))
    unknown = found - set(variables) - set(deferred)
    if unknown:
        raise ConfigurationError(
            "Unknown placeholder(s) in " + kind + ": " + ", ".join(sorted(unknown))
        )
    missing = set(required) - found
    if missing:
        raise ConfigurationError(
            "Required placeholder(s) missing from " + kind + ": " + ", ".join(sorted(missing))
        )
    for key, replacement in variables.items():
        content = content.replace("{{" + key + "}}", str(replacement))
    remaining = content
    for key in deferred:
        remaining = remaining.replace("{{" + key + "}}", "")
    if "{{" in remaining or "}}" in remaining:
        raise ConfigurationError("Unresolved placeholder syntax remains in " + kind)
    return content


def _one(element, tag, label):
    matches = element.findall(tag)
    if len(matches) != 1:
        raise ConfigurationError(label + " must contain exactly one " + tag)
    return (matches[0].text or "").strip()


def _managed_path(value, root, label):
    if not isinstance(value, str) or not value:
        raise ConfigurationError(label + " must be a managed absolute path")
    path = Path(value)
    parent = Path(root)
    if (not path.is_absolute() or ".." in path.parts or path == parent
            or not (str(path) == str(parent) or str(path).startswith(str(parent) + "/"))):
        raise ConfigurationError(
            label + " must stay below the configured " + str(parent) + " directory"
        )
    return path


def validate_config(content, values, expected_digest):
    try:
        root = ElementTree.fromstring(content)
    except ElementTree.ParseError as error:
        raise ConfigurationError("clickhouse-conf/content is not well-formed XML: " + str(error))
    if root.tag != "clickhouse":
        raise ConfigurationError("clickhouse-conf/content root element must be <clickhouse>")
    for tag, expected in (
        ("http_port", values["http_port"]),
        ("tcp_port", values["tcp_port"]),
        ("interserver_http_port", values["interserver_http_port"]),
    ):
        if _one(root, tag, "config.xml") != str(expected):
            raise ConfigurationError(
                "clickhouse-conf/" + tag + " must match clickhouse-env/" + tag
            )
    hosts = [(item.text or "").strip() for item in root.findall("listen_host")]
    if values["listen_host"] not in hosts:
        raise ConfigurationError(
            "clickhouse-conf/listen_host must include clickhouse-env/listen_host"
        )
    data_directory = Path(values["data_directory"])
    _managed_path(_one(root, "path", "config.xml"), str(data_directory), "config.xml/path")
    _managed_path(_one(root, "tmp_path", "config.xml"), str(data_directory), "config.xml/tmp_path")
    _managed_path(_one(root, "user_files_path", "config.xml"), str(data_directory),
                  "config.xml/user_files_path")
    _managed_path(_one(root, "format_schema_path", "config.xml"), str(data_directory),
                  "config.xml/format_schema_path")

    logger = root.find("logger")
    if logger is None:
        raise ConfigurationError("config.xml must contain a logger section")
    _managed_path((logger.findtext("log") or "").strip(), values["log_directory"],
                  "config.xml/logger/log")
    _managed_path((logger.findtext("errorlog") or "").strip(), values["log_directory"],
                  "config.xml/logger/errorlog")

    users_path = (root.findtext("user_directories/users_xml/path") or "").strip()
    if users_path != "users.xml":
        raise ConfigurationError("config.xml user_directories/users_xml/path must be users.xml")
    _managed_path(
        (root.findtext("user_directories/local_directory/path") or "").strip(),
        str(data_directory), "config.xml/user_directories/local_directory/path",
    )
    memory = _one(root, "max_server_memory_usage", "config.xml")
    try:
        memory_bytes = int(memory)
    except ValueError:
        raise ConfigurationError("config.xml max_server_memory_usage must be an integer")
    if memory_bytes != values["max_server_memory_bytes"]:
        raise ConfigurationError(
            "clickhouse-conf/max_server_memory_usage must match clickhouse-env/max_server_memory_mb"
        )
    if _one(root, "interserver_http_host", "config.xml") != values["hostname"]:
        raise ConfigurationError("config.xml interserver_http_host must match this host")

    zookeeper = root.find("zookeeper")
    if zookeeper is None:
        raise ConfigurationError("config.xml must contain a zookeeper section")
    zoohosts = []
    for node in zookeeper.findall("node"):
        host = (node.findtext("host") or "").strip()
        port = (node.findtext("port") or "").strip()
        if not host or port != str(values["zookeeper_port"]):
            raise ConfigurationError("config.xml zookeeper nodes must match the assigned ZooKeeper")
        zoohosts.append(host)
    if len(zoohosts) != len(values["zookeeper_hosts"]) or set(zoohosts) != set(values["zookeeper_hosts"]):
        raise ConfigurationError("config.xml zookeeper hosts must match the assigned ZooKeeper hosts")

    remote = root.find("remote_servers/" + CLUSTER_NAME)
    if remote is None:
        raise ConfigurationError("config.xml must define remote_servers/" + CLUSTER_NAME)
    shards = remote.findall("shard")
    expected_hosts = set(values["server_hosts"])
    observed_hosts = []
    for shard in shards:
        if (shard.findtext("internal_replication") or "").strip().lower() != "false":
            raise ConfigurationError("config.xml remote_servers shards must use internal_replication=false")
        replicas = shard.findall("replica")
        if len(replicas) != 1:
            raise ConfigurationError("config.xml remote_servers shards must have one replica")
        replica = replicas[0]
        host = (replica.findtext("host") or "").strip()
        port = (replica.findtext("port") or "").strip()
        user = (replica.findtext("user") or "").strip()
        password = replica.findtext("password") or ""
        if host not in expected_hosts:
            raise ConfigurationError("config.xml remote_servers host is not an assigned ClickHouse host")
        if port != str(values["tcp_port"]) or user != CLUSTER_USER:
            raise ConfigurationError("config.xml remote_servers replica port or user is invalid")
        if password != values["clickhouse_cluster_password"]:
            raise ConfigurationError(
                "config.xml remote_servers password must match clickhouse-env/clickhouse_cluster_password"
            )
        observed_hosts.append(host)
    if len(observed_hosts) != len(expected_hosts) or set(observed_hosts) != expected_hosts:
        raise ConfigurationError("config.xml remote_servers shards must cover every assigned ClickHouse host")

    if (root.findtext("distributed_ddl/path") or "").strip() != "/clickhouse/task_queue/ddl":
        raise ConfigurationError(
            "config.xml distributed_ddl/path must be /clickhouse/task_queue/ddl"
        )
    if (root.findtext("macros/ambari_config_digest") or "").strip() != expected_digest:
        raise ConfigurationError(
            "config.xml macros/ambari_config_digest does not match the rendered configuration"
        )
    return root


def _readonly_profile(profile):
    value = (profile.findtext("readonly") or "").strip().lower()
    return value in ("1", "true")


def validate_users(content, values):
    try:
        root = ElementTree.fromstring(content)
    except ElementTree.ParseError as error:
        raise ConfigurationError("clickhouse-users/content is not well-formed XML: " + str(error))
    if root.tag != "clickhouse":
        raise ConfigurationError("clickhouse-users/content root element must be <clickhouse>")
    profiles_element = root.find("profiles")
    users_element = root.find("users")
    if profiles_element is None or users_element is None:
        raise ConfigurationError("users.xml must contain profiles and users sections")
    profiles = {}
    for profile in profiles_element:
        if profile.tag in profiles:
            raise ConfigurationError("users.xml contains duplicate profile " + profile.tag)
        profiles[profile.tag] = profile
    if "default" not in profiles:
        raise ConfigurationError("users.xml must define the default profile")

    users = {}
    for user in users_element:
        name = user.tag
        if name in users:
            raise ConfigurationError("users.xml contains duplicate user " + name)
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", name):
            raise ConfigurationError("users.xml contains an invalid user name")
        if user.find("password") is not None or user.find("no_password") is not None:
            raise ConfigurationError(
                "users.xml must not contain plaintext password or no_password users: " + name
            )
        for unsupported in ("password_double_sha1_hex", "ldap", "kerberos", "ssl_certificate"):
            if user.find(unsupported) is not None:
                raise ConfigurationError(
                    "users.xml supports only SHA-256 password authentication: " + name
                )
        hashes = user.findall("password_sha256_hex")
        if len(hashes) != 1:
            raise ConfigurationError("users.xml user must have one password_sha256_hex: " + name)
        digest = (hashes[0].text or "").strip()
        if not SHA256_HEX.fullmatch(digest):
            raise ConfigurationError("users.xml user has an invalid SHA-256 password: " + name)
        networks = user.find("networks")
        if networks is None or not any(
            child.tag in ("ip", "host") and (child.text or "").strip()
            for child in networks
        ):
            raise ConfigurationError("users.xml user must define a nonempty networks section: " + name)
        profile_name = (user.findtext("profile") or "default").strip()
        if not profile_name or profile_name not in profiles:
            raise ConfigurationError("users.xml user references an unknown profile: " + name)
        users[name] = (digest, profile_name)

    if "admin" not in users or "ck" not in users or CLUSTER_USER not in users:
        raise ConfigurationError("users.xml must define the admin, ck and cluster users")
    admin_digest, admin_profile = users["admin"]
    readonly_digest, readonly_profile = users["ck"]
    cluster_digest, cluster_profile = users[CLUSTER_USER]
    if admin_digest != sha256_password(values["clickhouse_admin_password"]):
        raise ConfigurationError(
            "users.xml admin password_sha256_hex must match clickhouse-env/clickhouse_admin_password"
        )
    if readonly_digest != sha256_password(values["clickhouse_readonly_password"]):
        raise ConfigurationError(
            "users.xml ck password_sha256_hex must match clickhouse-env/clickhouse_readonly_password"
        )
    if cluster_digest != sha256_password(values["clickhouse_cluster_password"]):
        raise ConfigurationError(
            "users.xml cluster password_sha256_hex must match clickhouse-env/clickhouse_cluster_password"
        )
    if _readonly_profile(profiles[admin_profile]):
        raise ConfigurationError("users.xml admin must not use a read-only profile")
    if not _readonly_profile(profiles[readonly_profile]):
        raise ConfigurationError("users.xml ck must use a read-only profile")
    if _readonly_profile(profiles[cluster_profile]):
        raise ConfigurationError("users.xml cluster must not use a read-only profile")
    return root


def render_configuration(values, parameters):
    variables = render_variables(values)
    content = _render(
        parameters, "clickhouse-conf", variables, CONFIG_REQUIRED_PLACEHOLDERS,
        deferred=("configuration_digest",),
    )
    users = _render(parameters, "clickhouse-users", variables, USERS_REQUIRED_PLACEHOLDERS)
    digest = configuration_sha256(content, users)
    content = content.replace("{{configuration_digest}}", digest)
    if "{{" in content or "}}" in content:
        raise ConfigurationError("Unresolved placeholder syntax remains in clickhouse-conf")
    validate_config(content, values, digest)
    validate_users(users, values)
    return content, users, digest


def configuration_sha256(config_content, users_content):
    digest = hashlib.sha256()
    digest.update(b"clickhouse-config\0")
    digest.update(config_content.encode("utf-8"))
    digest.update(b"\0clickhouse-users\0")
    digest.update(users_content.encode("utf-8"))
    return digest.hexdigest()

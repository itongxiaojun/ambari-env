"""Configuration and identity helpers for the Ambari OceanBase service."""

import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from managed_runtime import host_value, path_value, port_value
from native_config import ConfigurationError, section

SERVICE = "oceanbase"
SERVICE_NAME = "OCEANBASE"
VERSION = "4.4.2.3"
EXTENSION = "OCEANBASE/1.0"

UPSTREAM_SOURCE_URL = (
    "https://mirrors.oceanbase.com/community/stable/el/8/x86_64/"
    "oceanbase-ce-4.4.2.3-103000052026090811.el8.x86_64.rpm"
)
MIRROR_SOURCE_URL = (
    "http://192.168.100.103:8081/repository/raw/ambari-env/oceanbase/1.0.0.2/"
    "oceanbase-ce-4.4.2.3-103000052026090811.el8.x86_64.rpm"
)
SOURCE_URL = MIRROR_SOURCE_URL
SOURCE_FILE = "oceanbase-ce-4.4.2.3-103000052026090811.el8.x86_64.rpm"
SOURCE_SHA256 = "bbdb9d3887fee13a8d93da8b6c588babebfa5c9a44a814e3a6d51c27be59161e"
SOURCE_SIZE = 178018816
BINARY_RELATIVE_PATH = "bin/observer"
BINARY_SHA256 = "626ee6592a8afb1e477c28430f341131c984b6b652ee9ba0ebacab913a3691fb"
BINARY_SIZE = 871526336
RPM_PAYLOAD_PREFIX = "home/admin/oceanbase"

ROOT = Path("/var/lib/ambari-oceanbase")
HOME = ROOT / "oceanbase"
BINARY = HOME / BINARY_RELATIVE_PATH
RECEIPT = ROOT / "install.json"
OWNERSHIP_MARKER = ROOT / ".ambari-oceanbase-owned"
DATA_MARKER = ".ambari-oceanbase-data-owned"
ETC = Path("/etc/ambari-oceanbase")
RUNTIME = ETC / "runtime.json"
OPTIONS_FILE = ETC / "observer-options.conf"
MARKER = ETC / "started.json"
UNIT = "ambari-oceanbase.service"
UNIT_PATH = Path("/etc/systemd/system") / UNIT

DEFAULT_CLUSTER_NAME = "ambari_oceanbase"
DEFAULT_CLUSTER_ID = 1
DEFAULT_MYSQL_PORT = 2881
DEFAULT_RPC_PORT = 2882
DEFAULT_MEMORY_LIMIT = "4G"
DEFAULT_SYSTEM_MEMORY = "1G"
DEFAULT_DATAFILE_SIZE = "2G"
DEFAULT_LOG_DISK_SIZE = "4G"
DEFAULT_CPU_COUNT = 2
DEFAULT_MIN_POOL_MEMORY = "1G"
DEFAULT_DATA_DIRECTORY = "/var/lib/ambari-oceanbase/data"
DATA_DIRECTORY_ROOT = "/var/lib/ambari-oceanbase/"

PLACEHOLDER = re.compile(r"\{\{([A-Za-z_][A-Za-z0-9_]*)\}\}")
OPTION_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
OPTION_VALUE = re.compile(r"[A-Za-z0-9_.:@+/-]+")
CAPACITY = re.compile(r"[1-9][0-9]*[KMGT]")
CLUSTER_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
HOST_PLACEHOLDER_MAP = {
    "memory_limit": "memory_limit",
    "system_memory": "system_memory",
    "datafile_size": "datafile_size",
    "log_disk_size": "log_disk_size",
    "cpu_count": "cpu_count",
    "min_full_resource_pool_memory": "min_full_resource_pool_memory",
}
PLACEHOLDER_OPTION_MAP = {
    "memory_limit": "memory_limit",
    "system_memory": "system_memory",
    "datafile_size": "datafile_size",
    "log_disk_size": "log_disk_size",
    "cpu_count": "cpu_count",
    "min_full_resource_pool_memory": "__min_full_resource_pool_memory",
}
REQUIRED_PLACEHOLDERS = frozenset(HOST_PLACEHOLDER_MAP)
REQUIRED_OPTIONS = frozenset(PLACEHOLDER_OPTION_MAP.values())
MANAGED_OPTIONS = frozenset({
    "cluster", "cluster_id", "appname", "zone", "mysql_port", "rpc_port",
    "data_dir", "local_ip", "devname", "log_dir", "cluster_name",
})
WEAK_PASSWORDS = {
    "admin", "oceanbase", "password", "password123", "changeme", "123456",
    "123456789012", "qwertyuiop", "letmein", "rootpassword",
}

DEFAULT_OBSERVER_OPTIONS = """# OceanBase observer options passed through the native -o option string.
# The managed placeholders below are resolved from oceanbase-env.
memory_limit={{memory_limit}}
system_memory={{system_memory}}
datafile_size={{datafile_size}}
log_disk_size={{log_disk_size}}
cpu_count={{cpu_count}}
__min_full_resource_pool_memory={{min_full_resource_pool_memory}}
enable_syslog_recycle=true
max_syslog_file_count=4
enable_syslog_wf=false
"""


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


def parse_capacity(value, label):
    if not isinstance(value, str) or not CAPACITY.fullmatch(value):
        raise ConfigurationError(
            label + " must be a capacity such as 1G, 4G or 512M"
        )
    units = {"K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4}
    return int(value[:-1]) * units[value[-1]]


def _capacity(value, label, minimum_bytes, minimum_text):
    if not isinstance(value, str) or not value.strip():
        raise ConfigurationError(label + " must be a capacity")
    value = value.strip()
    if parse_capacity(value, label) < minimum_bytes:
        raise ConfigurationError(label + " must be at least " + minimum_text)
    return value


def cluster_name(value):
    if value in (None, ""):
        return DEFAULT_CLUSTER_NAME
    if not isinstance(value, str) or not CLUSTER_NAME.fullmatch(value):
        raise ConfigurationError(
            "oceanbase-env/cluster_name must match [A-Za-z][A-Za-z0-9_]{0,63}"
        )
    return value


def source_url(value):
    if value in (None, ""):
        return SOURCE_URL
    if not isinstance(value, str):
        raise ConfigurationError("oceanbase-env/source_url must be an HTTP(S) URL")
    value = value.strip()
    parts = urlsplit(value)
    if (parts.scheme not in {"http", "https"} or not parts.netloc
            or parts.username or parts.password or parts.query or parts.fragment
            or not parts.path.endswith(".rpm")):
        raise ConfigurationError(
            "oceanbase-env/source_url must be a plain HTTP(S) .rpm URL without credentials, "
            "query or fragment"
        )
    return value


def data_directory(value):
    if value in (None, ""):
        value = DEFAULT_DATA_DIRECTORY
    try:
        directory = path_value(value, roots=("/var/lib/",))
    except ValueError:
        raise ConfigurationError(
            "oceanbase-env/data_directory must be an absolute path under /var/lib/"
        )
    text = str(directory)
    if not text.startswith(DATA_DIRECTORY_ROOT) or text == DATA_DIRECTORY_ROOT.rstrip("/"):
        raise ConfigurationError(
            "oceanbase-env/data_directory must stay below " + DATA_DIRECTORY_ROOT
        )
    return text


def password(value, label="oceanbase-env/root_password"):
    if (not isinstance(value, str) or not 12 <= len(value) <= 128
            or any(char in value for char in "\r\n\x00")
            or value != value.strip()):
        raise ConfigurationError(
            label + " must be 12 to 128 printable characters without line breaks"
        )
    if value.lower() in WEAK_PASSWORDS:
        raise ConfigurationError(label + " must not be a default or weak password")
    checks = (any(c.islower() for c in value), any(c.isupper() for c in value),
              any(c.isdigit() for c in value))
    if not all(checks):
        raise ConfigurationError(
            label + " must contain lowercase, uppercase and digit characters"
        )
    return value


def zones_for(hosts):
    return {host: "zone%d" % (index + 1) for index, host in enumerate(sorted(hosts))}


def settings(parameters):
    if not isinstance(parameters, dict):
        raise ConfigurationError("OceanBase parameters must be an object")
    role = parameters.get("component")
    if role not in (None, "server", "check"):
        raise ConfigurationError("Unknown OceanBase component role")

    hosts = _hosts(parameters.get("observer_hosts"), "oceanbase-env/observer_hosts")
    local_host = _host(parameters.get("hostname"), "oceanbase-env/hostname")
    if role == "server" and local_host not in hosts:
        raise ConfigurationError(
            "The OceanBase server placement differs from the assigned hosts"
        )

    mysql_port = _port(parameters.get("mysql_port", str(DEFAULT_MYSQL_PORT)),
                       "oceanbase-env/mysql_port")
    rpc_port = _port(parameters.get("rpc_port", str(DEFAULT_RPC_PORT)),
                     "oceanbase-env/rpc_port")
    if mysql_port == rpc_port:
        raise ConfigurationError("OceanBase mysql_port and rpc_port must be distinct")

    memory = _capacity(parameters.get("memory_limit", DEFAULT_MEMORY_LIMIT),
                       "oceanbase-env/memory_limit", 2 * 1024 ** 3, "2G")
    system = _capacity(parameters.get("system_memory", DEFAULT_SYSTEM_MEMORY),
                       "oceanbase-env/system_memory", 512 * 1024 ** 2, "512M")
    datafile = _capacity(parameters.get("datafile_size", DEFAULT_DATAFILE_SIZE),
                         "oceanbase-env/datafile_size", 1024 ** 3, "1G")
    log_disk = _capacity(parameters.get("log_disk_size", DEFAULT_LOG_DISK_SIZE),
                         "oceanbase-env/log_disk_size", 1024 ** 3, "1G")
    pool = _capacity(parameters.get("min_full_resource_pool_memory",
                                    DEFAULT_MIN_POOL_MEMORY),
                     "oceanbase-env/min_full_resource_pool_memory", 1024 ** 3, "1G")
    if parse_capacity(memory, "memory_limit") <= parse_capacity(system, "system_memory"):
        raise ConfigurationError(
            "oceanbase-env/memory_limit must be greater than system_memory"
        )
    cpu = _integer(parameters.get("cpu_count", DEFAULT_CPU_COUNT),
                   "oceanbase-env/cpu_count", 1, 4096)
    cluster_id = _integer(parameters.get("cluster_id", DEFAULT_CLUSTER_ID),
                          "oceanbase-env/cluster_id", 1, 4294967295)
    name = cluster_name(parameters.get("cluster_name"))

    return {
        "hostname": local_host,
        "observer_hosts": hosts,
        "zones": zones_for(hosts),
        "cluster_name": name,
        "cluster_id": cluster_id,
        "mysql_port": mysql_port,
        "rpc_port": rpc_port,
        "memory_limit": memory,
        "system_memory": system,
        "datafile_size": datafile,
        "log_disk_size": log_disk,
        "cpu_count": cpu,
        "min_full_resource_pool_memory": pool,
        "data_directory": data_directory(parameters.get("data_directory")),
        "source_url": source_url(parameters.get("source_url")),
        "root_password": password(parameters.get("root_password", "")),
    }


def _observer_conf_content(parameters):
    envelope = section(parameters, "oceanbase-observer-conf")
    if set(envelope) != {"content"}:
        raise ConfigurationError(
            "oceanbase-observer-conf accepts only the content property"
        )
    content = envelope.get("content")
    if not isinstance(content, str) or not content.strip():
        raise ConfigurationError("oceanbase-observer-conf/content must not be empty")
    if "\x00" in content:
        raise ConfigurationError("oceanbase-observer-conf/content contains NUL")
    if not content.endswith("\n"):
        content += "\n"
    return content


def render_options(parameters, values):
    content = _observer_conf_content(parameters)
    found = set(PLACEHOLDER.findall(content))
    unknown = found - REQUIRED_PLACEHOLDERS
    if unknown:
        raise ConfigurationError(
            "Unknown placeholder(s) in oceanbase-observer-conf: "
            + ", ".join(sorted(unknown))
        )
    missing = REQUIRED_PLACEHOLDERS - found
    if missing:
        raise ConfigurationError(
            "Required placeholder(s) missing from oceanbase-observer-conf: "
            + ", ".join(sorted(missing))
        )
    for placeholder, value_key in HOST_PLACEHOLDER_MAP.items():
        value = str(values[value_key])
        if placeholder == "min_full_resource_pool_memory":
            value = str(parse_capacity(value, placeholder))
        content = content.replace("{{" + placeholder + "}}", value)
    if "{{" in content or "}}" in content:
        raise ConfigurationError(
            "Unresolved placeholder syntax remains in oceanbase-observer-conf"
        )

    pairs = []
    seen = set()
    for line_number, raw in enumerate(content.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.count("=") != 1:
            raise ConfigurationError(
                "oceanbase-observer-conf line %d must be a single key=value entry"
                % line_number
            )
        key, value = [item.strip() for item in line.split("=", 1)]
        if not OPTION_NAME.fullmatch(key):
            raise ConfigurationError(
                "oceanbase-observer-conf line %d has an invalid option name"
                % line_number
            )
        if key in seen:
            raise ConfigurationError(
                "oceanbase-observer-conf contains duplicate option: " + key
            )
        if not OPTION_VALUE.fullmatch(value):
            raise ConfigurationError(
                "oceanbase-observer-conf option value is invalid for: " + key
            )
        seen.add(key)
        pairs.append((key, value))
    options = dict(pairs)
    if seen & MANAGED_OPTIONS:
        raise ConfigurationError(
            "OceanBase topology options are managed by oceanbase-env: "
            + ", ".join(sorted(seen & MANAGED_OPTIONS))
        )
    for placeholder, option_key in PLACEHOLDER_OPTION_MAP.items():
        expected = str(values[placeholder])
        if placeholder == "min_full_resource_pool_memory":
            expected = str(parse_capacity(expected, placeholder))
        if options.get(option_key) != expected:
            raise ConfigurationError(
                "oceanbase-observer-conf must set %s from {{%s}}"
                % (option_key, placeholder)
            )
    options_string = ",".join("%s=%s" % (key, value) for key, value in pairs)
    if len(options_string) > 65536:
        raise ConfigurationError("oceanbase-observer-conf renders an oversized option string")
    return content, options, options_string


def configuration_digest(values, options):
    document = {
        "service": SERVICE,
        "version": VERSION,
        "observer_hosts": list(values["observer_hosts"]),
        "zones": values["zones"],
        "cluster_name": values["cluster_name"],
        "cluster_id": values["cluster_id"],
        "mysql_port": values["mysql_port"],
        "rpc_port": values["rpc_port"],
        "data_directory": values["data_directory"],
        "options": options,
    }
    payload = json.dumps(document, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(b"oceanbase-config\0" + payload).hexdigest()


def render_configuration(parameters, values):
    content, options, options_string = render_options(parameters, values)
    digest = configuration_digest(values, options)
    return content, options, options_string, digest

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
import re
from pathlib import Path
from urllib.parse import urlsplit

from native_config import ConfigurationError, section

SERVICE = "NEBULA"
SERVICE_DEFINITION_VERSION = "1.0"
EXTENSION = "NEBULA/1.0"
SOFTWARE = "NebulaGraph"
VERSION = "3.8.0"
BINARY_GIT = "7458486"
LICENSE = "Apache-2.0"

COMPONENTS = {
    "metad": "NEBULA_METAD",
    "storaged": "NEBULA_STORAGED",
    "graphd": "NEBULA_GRAPHD",
}
ROLES = ("metad", "storaged", "graphd")
ROLE_FILES = {
    "metad": "nebula-metad.conf",
    "storaged": "nebula-storaged.conf",
    "graphd": "nebula-graphd.conf",
}
CONFIG_TYPES = {
    "metad": "nebula-metad-conf",
    "storaged": "nebula-storaged-conf",
    "graphd": "nebula-graphd-conf",
}
UNITS = {
    "metad": "ambari-nebula-metad.service",
    "storaged": "ambari-nebula-storaged.service",
    "graphd": "ambari-nebula-graphd.service",
}
BINARIES = {
    "metad": "nebula-metad",
    "storaged": "nebula-storaged",
    "graphd": "nebula-graphd",
}

HOME = Path("/opt/ambari-mpacks/nebula") / VERSION
CONSOLE = HOME / "bin" / "nebula-console"
CONF_DIR = Path("/etc/nebula/ambari")
CONF_ROOT = Path("/etc/nebula")
DATA_ROOT = Path("/var/lib/nebula")
DATA_DIRS = {
    "metad": DATA_ROOT / "meta",
    "storaged": DATA_ROOT / "storage",
}
STATE_DIR = DATA_ROOT / "ambari"
RUN_DIR = DATA_ROOT / "run"
UDF_DIR = DATA_ROOT / "udf"
LOG_DIR = Path("/var/log/nebula")
OWNED_MARKER = DATA_ROOT / ".ambari-nebula-owned.json"
APPLIED_MARKER = STATE_DIR / "applied.json"
PASSWORD_FILE = STATE_DIR / "root-password"
RECEIPT = HOME / ".ambari-receipt.json"

TAR_URL = (
    "https://github.com/vesoft-inc/nebula/releases/download/v3.8.0/"
    "nebula-graph-3.8.0.el8.x86_64.tar.gz"
)
TAR_SHA256 = "f994f7e4cddf03cc3c3f40d34a9c43644705fd60337015d12144a0f11f442957"
TAR_SHA512 = (
    "ebf70eb396156c974238fcb55abf51205ba27ae9c8bcaf5883ae2a995c19ddfe"
    "1e5c1e299a7dd314bcf7b1346b5c15741eca64e3489bbff68810b71af3263645"
)
TAR_PREFIX = "nebula-graph-3.8.0.el8.x86_64"
TAR_REQUIRED = [
    "bin/nebula-metad",
    "bin/nebula-storaged",
    "bin/nebula-graphd",
    "etc/nebula-metad.conf.default",
    "etc/nebula-storaged.conf.default",
    "etc/nebula-graphd.conf.default",
    "scripts/nebula.service",
    "scripts/utils.sh",
    "share/resources/gflags.json",
]

RPM_URL = (
    "https://github.com/vesoft-inc/nebula/releases/download/v3.8.0/"
    "nebula-graph-3.8.0.el8.x86_64.rpm"
)
RPM_SHA256 = "2a3db5b777d792b9f6d54e8e2a4d11a31a16e9fbf8ea2e4d7dd631c9ae699ef4"
RPM_SHA512 = (
    "fe29ead7961412e6040aeb3e3b217334fc4eef5a00abfc4d3f32531904433b7d"
    "0c441530aae97896db71e3fc25cf97019dd1f982833fd562c464001f12e1648e"
)

CONSOLE_URL = (
    "https://github.com/vesoft-inc/nebula-console/releases/download/v3.8.0/"
    "nebula-console-linux-amd64-v3.8.0"
)
CONSOLE_SHA256 = "8beb952e0b9a0e6bd47479d57680550dc36a4046c58fc5e28f74da3df4c4dfd1"
CONSOLE_SHA512 = (
    "73e30afbc5d488e0bd9bbab8a714a30e6039030f7204744c9861fef468deab5c"
    "7183d9a96d5a1c1734467985ccb3ef3efe110f76e0397895525435491fa0fdec"
)

DEFAULT_PORTS = {
    "metad_port": 9559,
    "metad_http_port": 19559,
    "storaged_port": 9779,
    "storaged_http_port": 19779,
    "graphd_port": 9669,
    "graphd_http_port": 19669,
}
PORT_PROPERTIES = (
    "metad_port", "metad_http_port", "storaged_port", "storaged_http_port",
    "graphd_port", "graphd_http_port",
)
PLACEHOLDERS = {
    "metad": {
        "meta_server_addrs", "local_ip", "metad_port", "metad_http_port",
        "data_path", "log_dir", "pid_file",
    },
    "storaged": {
        "meta_server_addrs", "local_ip", "storaged_port", "storaged_http_port",
        "data_path", "log_dir", "pid_file", "cluster_id_path",
    },
    "graphd": {
        "meta_server_addrs", "local_ip", "graphd_port", "graphd_http_port",
        "log_dir", "pid_file", "enable_authorize",
    },
}

HOST = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]*$")
PASSWORD = re.compile(r"^[A-Za-z0-9._~!@#$%^&*()+-=]{12,24}$")
WEAK_PASSWORDS = {
    "nebula", "password", "123456789012", "qwerty123456", "changeme1234",
    "administrator",
}
PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}")
FLAG = re.compile(r"^--([A-Za-z0-9_]+)=(.*)$")


def hostname(value, field):
    if not isinstance(value, str) or not HOST.fullmatch(value):
        raise ConfigurationError("Invalid hostname or host list: " + field)
    return value


def hosts(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ConfigurationError("Missing assigned hosts: " + field)
    items = [item.strip() for item in value.split(",") if item.strip()]
    if not items or len(items) != len(set(items)):
        raise ConfigurationError("Duplicate or empty host assignment: " + field)
    result = sorted(hostname(item, field) for item in items)
    return result


def port(value, field):
    if isinstance(value, bool):
        raise ConfigurationError(field + " must be a TCP port number")
    if isinstance(value, int):
        number = value
    elif isinstance(value, str) and value.isdigit():
        number = int(value)
    else:
        raise ConfigurationError(field + " must be a TCP port number")
    if not 1 <= number <= 65535:
        raise ConfigurationError(field + " must be between 1 and 65535")
    return number


def source_url(value, field, default, suffix=None):
    if value is None or (isinstance(value, str) and not value.strip()):
        return default
    if not isinstance(value, str):
        raise ConfigurationError(field + " must be an HTTPS URL")
    value = value.strip()
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or not parsed.netloc or parsed.username
            or parsed.password or parsed.query or parsed.fragment
            or (suffix and not parsed.path.endswith(suffix))):
        raise ConfigurationError(
            field + " must be a plain HTTPS URL without credentials, query or fragment"
            + (" ending in " + suffix if suffix else "")
        )
    return value


def password(value):
    if not isinstance(value, str) or not PASSWORD.fullmatch(value):
        raise ConfigurationError(
            "nebula-env/root_password must contain 12 to 24 ASCII characters "
            "from letters, digits and ._~!@#$%^&*()+-="
        )
    if value.lower() in WEAK_PASSWORDS:
        raise ConfigurationError("nebula-env/root_password must not be a weak or default password")
    return value


def topology(parameters):
    metast = hosts(parameters.get("metad_hosts"), "metad_hosts")
    if len(metast) not in (1, 3):
        raise ConfigurationError(
            "metad_hosts must contain exactly one Meta host or three Meta hosts for Raft quorum"
        )
    value = {
        "metad": metast,
        "storaged": hosts(parameters.get("storaged_hosts"), "storaged_hosts"),
        "graphd": hosts(parameters.get("graphd_hosts"), "graphd_hosts"),
    }
    return value


def role_and_host(parameters, value):
    role = parameters.get("component")
    if role not in set(ROLES) | {"check"}:
        raise ConfigurationError("Unknown NEBULA component")
    host = hostname(parameters.get("hostname"), "hostname")
    assigned = set()
    for name in ROLES:
        assigned.update(value["topology"][name])
    if role == "check":
        if host not in assigned:
            raise ConfigurationError("Service check host is not assigned to NEBULA")
    elif host not in value["topology"][role]:
        raise ConfigurationError("Component placement differs from the assigned hosts: " + role)
    return role, host


def ports(parameters):
    value = {}
    for key in PORT_PROPERTIES:
        default = str(DEFAULT_PORTS[key])
        value[key] = port(parameters.get(key, default), "nebula-env/" + key)
    for key in ("metad_port", "storaged_port"):
        if value[key] > 65534:
            raise ConfigurationError("nebula-env/" + key + " leaves no room for its Raft port")
    if value["storaged_port"] < 2:
        raise ConfigurationError("nebula-env/storaged_port leaves no room for its admin port")
    return value


def port_groups(value, topology_value):
    groups = {
        "metad": {
            value["metad_port"], value["metad_port"] + 1, value["metad_http_port"],
        },
        "storaged": {
            value["storaged_port"] - 1, value["storaged_port"],
            value["storaged_port"] + 1, value["storaged_http_port"],
        },
        "graphd": {value["graphd_port"], value["graphd_http_port"]},
    }
    for role, group in groups.items():
        if len(group) != {"metad": 3, "storaged": 4, "graphd": 2}[role]:
            raise ConfigurationError("Duplicate port within the " + role + " listener set")
    for host in sorted({host for role in ROLES for host in topology_value[role]}):
        used = {}
        for role in ROLES:
            if host not in topology_value[role]:
                continue
            for number in groups[role]:
                if number in used:
                    raise ConfigurationError(
                        "Port conflict on host %s: %s and %s share TCP port %d"
                        % (host, used[number], role, number)
                    )
                used[number] = role
    return groups


def managed_flags(role, host, value, topology_value):
    meta = ",".join("%s:%d" % (item, value["metad_port"])
                    for item in topology_value["metad"])
    common = {
        "daemonize": "false",
        "pid_file": str(RUN_DIR / ("nebula-" + role + ".pid")),
        "log_dir": str(LOG_DIR),
        "meta_server_addrs": meta,
        "local_ip": host,
        "ws_ip": host,
    }
    if role == "metad":
        common.update({
            "port": str(value["metad_port"]),
            "ws_http_port": str(value["metad_http_port"]),
            "data_path": str(DATA_DIRS["metad"]),
        })
    elif role == "storaged":
        common.update({
            "local_config": "true",
            "port": str(value["storaged_port"]),
            "ws_http_port": str(value["storaged_http_port"]),
            "data_path": str(DATA_DIRS["storaged"]),
            "cluster_id_path": str(DATA_DIRS["storaged"] / "cluster.id"),
        })
    elif role == "graphd":
        common.update({
            "local_config": "true",
            "port": str(value["graphd_port"]),
            "ws_http_port": str(value["graphd_http_port"]),
            "enable_authorize": "true",
            "auth_type": "password",
        })
    else:
        raise ConfigurationError("Unknown NEBULA component")
    return common


def normalized(value):
    value = value.strip()
    if (len(value) >= 2 and value[0] == '"' and value[-1] == '"'
            and not value.endswith('\\"')):
        value = value[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    return value


def flags_equal(expected, actual):
    left, right = normalized(str(expected)), normalized(str(actual))
    if left.lower() in {"true", "false", "1", "0"} or right.lower() in {
            "true", "false", "1", "0"}:
        def boolean(item):
            lowered = item.lower()
            if lowered in {"true", "1"}:
                return "true"
            if lowered in {"false", "0"}:
                return "false"
            return lowered
        return boolean(left) == boolean(right)
    return left == right


def replacements(role, host, value, topology_value):
    meta = ",".join("%s:%d" % (item, value["metad_port"])
                    for item in topology_value["metad"])
    base = {
        "meta_server_addrs": meta,
        "local_ip": host,
        "log_dir": str(LOG_DIR),
        "pid_file": str(RUN_DIR / ("nebula-" + role + ".pid")),
    }
    if role == "metad":
        base.update({
            "metad_port": str(value["metad_port"]),
            "metad_http_port": str(value["metad_http_port"]),
            "data_path": str(DATA_DIRS["metad"]),
        })
    elif role == "storaged":
        base.update({
            "storaged_port": str(value["storaged_port"]),
            "storaged_http_port": str(value["storaged_http_port"]),
            "data_path": str(DATA_DIRS["storaged"]),
            "cluster_id_path": str(DATA_DIRS["storaged"] / "cluster.id"),
        })
    elif role == "graphd":
        base.update({
            "graphd_port": str(value["graphd_port"]),
            "graphd_http_port": str(value["graphd_http_port"]),
            "enable_authorize": "true",
        })
    return base


def native_content(parameters, role):
    name = CONFIG_TYPES[role]
    values = section(parameters, name)
    if set(values) != {"content"}:
        raise ConfigurationError("This configuration type accepts only content: " + name)
    content = values.get("content")
    if not isinstance(content, str) or not content.strip():
        raise ConfigurationError(name + "/content must not be empty")
    return content


def render(role, content, values, host, topology_value):
    if not isinstance(content, str) or not content.strip():
        raise ConfigurationError(CONFIG_TYPES[role] + "/content must not be empty")
    managed = managed_flags(role, host, values, topology_value)
    allowed = PLACEHOLDERS[role]
    names = PLACEHOLDER.findall(content)
    for name in names:
        if name not in allowed:
            raise ConfigurationError(
                "Unknown placeholder in %s/content: %s" % (CONFIG_TYPES[role], name)
            )
    remainder = PLACEHOLDER.sub("", content)
    if "{{" in remainder or "}}" in remainder:
        raise ConfigurationError(
            "Malformed placeholder in %s/content" % CONFIG_TYPES[role]
        )
    replaced = PLACEHOLDER.sub(lambda match: replacements(role, host, values, topology_value)[match.group(1)], content)
    parsed = {}
    lines = []
    for line in replaced.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            lines.append(line)
            continue
        match = FLAG.fullmatch(stripped)
        if not match:
            raise ConfigurationError(
                "Invalid native flag line in %s/content" % CONFIG_TYPES[role]
            )
        name, value = match.group(1), match.group(2).strip()
        if name in parsed:
            raise ConfigurationError(
                "Duplicate native flag in %s/content: %s" % (CONFIG_TYPES[role], name)
            )
        if name in managed and not flags_equal(value, managed[name]):
            raise ConfigurationError(
                "Property is managed by the basic settings: %s/%s" % (CONFIG_TYPES[role], name)
            )
        parsed[name] = value
        lines.append(line)
    missing = sorted(set(managed) - set(parsed))
    if missing:
        lines.append("")
        lines.append("# Ambari managed settings")
        for name in missing:
            parsed[name] = managed[name]
            lines.append("--" + name + "=" + managed[name])
    rendered = "\n".join(lines) + "\n"
    return rendered, parsed


def digest_payload(value, topology_value, rendered, with_password):
    payload = {
        "schema_version": 1,
        "software_version": VERSION,
        "service_definition_version": SERVICE_DEFINITION_VERSION,
        "extension": EXTENSION,
        "topology": topology_value,
        "ports": value["ports"],
        "configs": rendered,
    }
    if with_password:
        payload["root_password_sha256"] = hashlib.sha256(
            value["password"].encode("utf-8")).hexdigest()
    return payload


def role_settings(parameters):
    topology_value = topology(parameters)
    value = {"topology": topology_value}
    role, host = role_and_host(parameters, value)
    return {"role": role, "hostname": host, "topology": topology_value}


def install_settings(parameters):
    value = role_settings(parameters)
    value["source_url"] = source_url(
        parameters.get("source_url"), "nebula-env/source_url", TAR_URL, ".tar.gz")
    value["console_url"] = source_url(
        parameters.get("console_url"), "nebula-env/console_url", CONSOLE_URL)
    return value


def settings(parameters):
    topology_value = topology(parameters)
    value = {"topology": topology_value, "ports": ports(parameters)}
    role, host = role_and_host(parameters, value)
    port_groups(value["ports"], topology_value)
    value["password"] = password(parameters.get("root_password"))
    value["source_url"] = source_url(
        parameters.get("source_url"), "nebula-env/source_url", TAR_URL, ".tar.gz")
    value["console_url"] = source_url(
        parameters.get("console_url"), "nebula-env/console_url", CONSOLE_URL)
    rendered, flags = {}, {}
    for name in ROLES:
        content = native_content(parameters, name)
        rendered[name], flags[name] = {}, {}
        for assigned in topology_value[name]:
            rendered[name][assigned], flags[name][assigned] = render(
                name, content, value["ports"], assigned, topology_value)
    public = json.dumps(
        digest_payload(value, topology_value, rendered, False),
        sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    private = json.dumps(
        digest_payload(value, topology_value, rendered, True),
        sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return {
        "role": role,
        "hostname": host,
        "topology": topology_value,
        "ports": value["ports"],
        "password": value["password"],
        "source_url": value["source_url"],
        "console_url": value["console_url"],
        "configs": rendered,
        "flags": flags,
        "configuration_sha256": hashlib.sha256(public.encode("utf-8")).hexdigest(),
        "applied_sha256": hashlib.sha256(private.encode("utf-8")).hexdigest(),
    }


def local_roles(host, topology_value):
    return [name for name in ROLES if host in topology_value[name]]

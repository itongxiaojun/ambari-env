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

from managed_runtime import host_value, no_links, path_value
from native_config import ConfigurationError, section

SERVICE = "TIDB"
VERSION = "8.5.0"
PACKAGES = {
    "tidb": {
        "url": "https://tiup-mirrors.pingcap.com/tidb-v8.5.0-linux-amd64.tar.gz",
        "file": "tidb-v8.5.0-linux-amd64.tar.gz",
        "sha256": "79d11eafc1ca2934aef199070b9d4517a0bf26c1270207f475c56e1290bb0b9b",
        "sha512": "da4ed3f81ae227a59329bc9e85e0a4415d98affe2d5d4f8fbb36d16435c462b9312c4d6cd82829d3d0436c7f838c36e9a33adccfbc67fb86d2139c03ee5727be",
        "size": 96903035,
        "member": "tidb-server",
        "binary_sha256": "8d5d676ffce0a003673184f23d55bcd7115cfe0ddd6fb2b8e22464a531363812",
        "git_commit": "d13e52ed6e22cc5789bed7c64c861578cd2ed55b",
    },
    "pd": {
        "url": "https://tiup-mirrors.pingcap.com/pd-v8.5.0-linux-amd64.tar.gz",
        "file": "pd-v8.5.0-linux-amd64.tar.gz",
        "sha256": "40069970172f0aa14e655a2d5af09aae79c0688fedc47abdae84d7fd9ec34903",
        "sha512": "bab89e9f0e4525960bdb0e35be45f891d26789269d2fac909e4f95a2c7692cd929f36f5411baa402708221d6cb789bac519e27cd03c61c28f7b26dd87c820c85",
        "size": 57788164,
        "member": "pd-server",
        "binary_sha256": "6cfbad02195273ff9953c170c2a476e49cde958f37712a6c38b012d9749a9aac",
        "git_commit": "d190c0e9082de46128b756f93b1291768dda645a",
    },
    "tikv": {
        "url": "https://tiup-mirrors.pingcap.com/tikv-v8.5.0-linux-amd64.tar.gz",
        "file": "tikv-v8.5.0-linux-amd64.tar.gz",
        "sha256": "bc1266b5a5a82dea39c75f93f84b2d5118b73ad5a82a3f43a370e9f4264257eb",
        "sha512": "b1f8a0a773445fca153cd7bc4be99b442e72a8054f8bebb785562f97423c9106883d8bf2fca61a3b7edd68f27adc19928eedcc054ad68e50211176887a31b7e1",
        "size": 407738942,
        "member": "tikv-server",
        "binary_sha256": "8db87da89a54baf8034e7dbbaca6dc0fca9ed1f2a3041e03eaabff402bebd38b",
        "git_commit": "a2c58c94f89cbb410e66d8f85c236308d6fc64f0",
    },
}

ROOT = Path("/opt/ambari-mpacks")
CACHE = Path("/var/cache/ambari-mpacks")
HOME = ROOT / "tidb" / VERSION
CONF_DIR = Path("/etc/tidb/ambari")
INSTALL_RECEIPT = CONF_DIR / "install-receipt.json"
OWNERSHIP_MARKER = ".ambari-tidb-owned"
ROLES = ("pd", "tikv", "tidb")
CONFIG_FILES = {"pd": "pd.toml", "tikv": "tikv.toml", "tidb": "tidb.toml"}
RUNTIME_FILES = {"pd": "pd-runtime.json", "tikv": "tikv-runtime.json",
                 "tidb": "tidb-runtime.json"}
MARKER_FILES = {"pd": "pd-started.json", "tikv": "tikv-started.json",
                "tidb": "tidb-started.json"}
UNITS = {"pd": "ambari-tidb-pd.service", "tikv": "ambari-tidb-tikv.service",
         "tidb": "ambari-tidb-server.service"}
BINARIES = {"pd": "pd-server", "tikv": "tikv-server", "tidb": "tidb-server"}
CONTENT_TYPES = {"pd": "tidb-pd-conf", "tikv": "tidb-tikv-conf",
                 "tidb": "tidb-tidb-conf"}
DEFAULT_PD_DATA_DIR = "/var/lib/tidb/pd"
DEFAULT_TIKV_DATA_DIR = "/var/lib/tidb/tikv"
DEFAULT_LOG_DIR = "/var/lib/tidb/log"

UNMANAGED_BINARIES = (
    "/usr/bin/tidb-server", "/usr/local/bin/tidb-server",
    "/usr/bin/pd-server", "/usr/local/bin/pd-server",
    "/usr/bin/tikv-server", "/usr/local/bin/tikv-server",
)
UNMANAGED_UNITS = (
    "/etc/systemd/system/tidb.service", "/usr/lib/systemd/system/tidb.service",
    "/etc/systemd/system/pd.service", "/usr/lib/systemd/system/pd.service",
    "/etc/systemd/system/tikv.service", "/usr/lib/systemd/system/tikv.service",
)

HOST = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]*$")
USER = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
MAX_CONTENT = 256 * 1024
ROLE_ALIASES = {
    "TIDB": "tidb", "TIKV": "tikv", "TIDB_PD": "pd", "CHECK": "check",
    "tidb": "tidb", "tikv": "tikv", "pd": "pd", "check": "check",
}
PD_MEMBER_COUNTS = (1, 3, 5)


def role_value(parameters):
    component = parameters.get("component") if isinstance(parameters, dict) else None
    role = ROLE_ALIASES.get(component)
    if role is None:
        raise ConfigurationError("Unknown TIDB component role")
    return role


def host_list(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ConfigurationError("tidb-env/" + field + " must contain Ambari-assigned hosts")
    hosts = value.split(",")
    if any(not HOST.fullmatch(host) for host in hosts):
        raise ConfigurationError("tidb-env/" + field + " contains an invalid host name")
    if len(set(hosts)) != len(hosts):
        raise ConfigurationError("tidb-env/" + field + " contains duplicate hosts")
    if field == "pd_hosts" and len(hosts) not in PD_MEMBER_COUNTS:
        raise ConfigurationError(
            "This TIDB package version supports only 1, 3 or 5 PD members"
        )
    return sorted(hosts)


def port(value, name):
    if isinstance(value, bool):
        raise ConfigurationError("tidb-env/" + name + " must be an integer port")
    if isinstance(value, int):
        number = value
    elif isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,4}", value):
        number = int(value)
    else:
        raise ConfigurationError("tidb-env/" + name + " must be an integer port")
    if not 1 <= number <= 65535:
        raise ConfigurationError("tidb-env/" + name + " must be between 1 and 65535")
    return number


def user_value(value):
    if value in (None, ""):
        return "tidb"
    if not isinstance(value, str) or not USER.fullmatch(value) or value == "root":
        raise ConfigurationError("tidb-env/service_user must be a non-root system user name")
    return value


def directory_value(value, name, default):
    if value in (None, ""):
        value = default
    if not isinstance(value, str):
        raise ConfigurationError("tidb-env/" + name + " must be a path")
    try:
        return str(path_value(value, ("/var/lib/", "/data/")))
    except ValueError:
        raise ConfigurationError(
            "tidb-env/" + name + " must be a managed path below /var/lib/ or /data/"
        )


def root_password(value):
    if (not isinstance(value, str) or not 8 <= len(value) <= 256
            or any(character in value for character in "\x00\r\n")):
        raise ConfigurationError(
            "An explicit TiDB root password of 8 to 256 characters is required"
        )
    return value


def raw_content(parameters, role):
    name = CONTENT_TYPES[role]
    values = section(parameters, name)
    if set(values) - {"content"}:
        raise ConfigurationError("This configuration type accepts only content: " + name)
    content = values.get("content")
    if not isinstance(content, str) or not content.strip():
        raise ConfigurationError("A nonempty " + name + "/content is required")
    if len(content.encode("utf-8")) > MAX_CONTENT:
        raise ConfigurationError(name + "/content is too large")
    return content


def settings(parameters, include_content=True):
    if not isinstance(parameters, dict):
        raise ConfigurationError("Invalid TIDB configuration parameters")
    pd_hosts = host_list(parameters.get("pd_hosts"), "pd_hosts")
    tikv_hosts = host_list(parameters.get("tikv_hosts"), "tikv_hosts")
    tidb_hosts = host_list(parameters.get("tidb_hosts"), "tidb_hosts")
    service_user = user_value(parameters.get("service_user"))
    pd_data_dir = directory_value(
        parameters.get("pd_data_dir"), "pd_data_dir", DEFAULT_PD_DATA_DIR
    )
    tikv_data_dir = directory_value(
        parameters.get("tikv_data_dir"), "tikv_data_dir", DEFAULT_TIKV_DATA_DIR
    )
    log_dir = directory_value(parameters.get("log_dir"), "log_dir", DEFAULT_LOG_DIR)
    if len({pd_data_dir, tikv_data_dir, log_dir}) != 3:
        raise ConfigurationError(
            "tidb-env PD data, TiKV data and log directories must differ"
        )
    ports = {
        "pd_client_port": port(parameters.get("pd_client_port", "2379"), "pd_client_port"),
        "pd_peer_port": port(parameters.get("pd_peer_port", "2380"), "pd_peer_port"),
        "tikv_client_port": port(parameters.get("tikv_client_port", "20160"), "tikv_client_port"),
        "tikv_status_port": port(parameters.get("tikv_status_port", "20180"), "tikv_status_port"),
        "tidb_mysql_port": port(parameters.get("tidb_mysql_port", "4000"), "tidb_mysql_port"),
        "tidb_status_port": port(parameters.get("tidb_status_port", "10080"), "tidb_status_port"),
    }
    if len(set(ports.values())) != len(ports):
        raise ConfigurationError("All managed TIDB, TiKV and PD TCP ports must differ")
    password = root_password(parameters.get("root_password"))
    contents = {}
    if include_content:
        contents = {role: raw_content(parameters, role) for role in ROLES}
    value = {
        "pd_hosts": pd_hosts,
        "tikv_hosts": tikv_hosts,
        "tidb_hosts": tidb_hosts,
        "service_user": service_user,
        "pd_data_dir": pd_data_dir,
        "tikv_data_dir": tikv_data_dir,
        "log_dir": log_dir,
        "root_password": password,
        "contents": contents,
    }
    value.update(ports)
    return value


def member_name(host):
    if not isinstance(host, str) or not HOST.fullmatch(host):
        raise ConfigurationError("Invalid PD member host")
    return "pd-" + host


def pd_client_url(host, port_number):
    return "http://%s:%d" % (host, port_number)


def pd_peer_url(host, port_number):
    return "http://%s:%d" % (host, port_number)


def pd_endpoints(hosts, port_number):
    return ["%s:%d" % (host, port_number) for host in sorted(hosts)]


def initial_cluster(hosts, peer_port):
    return ",".join(
        "%s=%s" % (member_name(host), pd_peer_url(host, peer_port))
        for host in sorted(hosts)
    )


def cluster_token(hosts, client_port, peer_port):
    seed = "|".join(sorted(hosts)) + "|%d|%d" % (client_port, peer_port)
    return "ambari-tidb-" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]


def role_hosts(values, role):
    if role == "pd":
        return values["pd_hosts"]
    if role == "tikv":
        return values["tikv_hosts"]
    if role == "tidb":
        return values["tidb_hosts"]
    raise ConfigurationError("Unknown TIDB component role")


def role_ports(values, role):
    if role == "pd":
        return [values["pd_client_port"], values["pd_peer_port"]]
    if role == "tikv":
        return [values["tikv_client_port"], values["tikv_status_port"]]
    if role == "tidb":
        return [values["tidb_mysql_port"], values["tidb_status_port"]]
    raise ConfigurationError("Unknown TIDB component role")


def role_data_dir(values, role):
    if role == "pd":
        return values["pd_data_dir"]
    if role == "tikv":
        return values["tikv_data_dir"]
    if role == "tidb":
        return str(Path(values["log_dir"]).parent)
    raise ConfigurationError("Unknown TIDB component role")


def log_file(values, role):
    return str(Path(values["log_dir"]) / (role + ".log"))


def variables(values, role, host, state):
    if role not in ROLES:
        raise ConfigurationError("Unknown TIDB component role")
    if host not in role_hosts(values, role):
        raise ConfigurationError("The TIDB component host is not in its assigned host list")
    endpoints = pd_endpoints(values["pd_hosts"], values["pd_client_port"])
    quoted_endpoints = ", ".join(json.dumps(url) for url in endpoints)
    result = {
        "host": host,
        "hostname": host,
        "service_user": values["service_user"],
        "pd_hosts": ",".join(values["pd_hosts"]),
        "tikv_hosts": ",".join(values["tikv_hosts"]),
        "tidb_hosts": ",".join(values["tidb_hosts"]),
        "pd_endpoints": quoted_endpoints,
        "pd_endpoints_array": "[" + quoted_endpoints + "]",
        "pd_client_port": values["pd_client_port"],
        "pd_peer_port": values["pd_peer_port"],
        "tikv_client_port": values["tikv_client_port"],
        "tikv_status_port": values["tikv_status_port"],
        "tidb_mysql_port": values["tidb_mysql_port"],
        "tidb_status_port": values["tidb_status_port"],
        "pd_data_dir": values["pd_data_dir"],
        "tikv_data_dir": values["tikv_data_dir"],
        "log_dir": values["log_dir"],
        "pd_log_file": log_file(values, "pd"),
        "tikv_log_file": log_file(values, "tikv"),
        "tidb_log_file": log_file(values, "tidb"),
        "data_dir": role_data_dir(values, role),
        "log_file": log_file(values, role),
        "listen_host": "0.0.0.0",
        "pd_member_name": member_name(host),
        "member_name": member_name(host),
        "initial_cluster": initial_cluster(values["pd_hosts"], values["pd_peer_port"]),
        "initial_cluster_token": cluster_token(
            values["pd_hosts"], values["pd_client_port"], values["pd_peer_port"]
        ),
        "initial_cluster_state": state or "new",
        "pd_client_urls": "http://0.0.0.0:%d" % values["pd_client_port"],
        "pd_peer_urls": "http://0.0.0.0:%d" % values["pd_peer_port"],
        "advertise_client_urls": pd_client_url(host, values["pd_client_port"]),
        "advertise_peer_urls": pd_peer_url(host, values["pd_peer_port"]),
        "tikv_addr": "0.0.0.0:%d" % values["tikv_client_port"],
        "tikv_advertise_addr": "%s:%d" % (host, values["tikv_client_port"]),
        "tikv_status_addr": "0.0.0.0:%d" % values["tikv_status_port"],
    }
    return result


def render_placeholders(content, values):
    rendered = content
    for key, value in values.items():
        rendered = rendered.replace("{{" + key + "}}", str(value))
    leftovers = sorted(set(re.findall(r"\{\{[^{}]*\}\}", rendered)))
    if leftovers:
        raise ConfigurationError(
            "Config content contains unknown placeholders: " + ", ".join(leftovers[:8])
        )
    if "{{" in rendered or "}}" in rendered:
        raise ConfigurationError("Config content contains an unresolved placeholder")
    return rendered


class _TomlError(ValueError):
    pass


def _strip_comment(line):
    quote = None
    escaped = False
    for index, character in enumerate(line):
        if quote == '"':
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                quote = None
        elif quote == "'":
            if character == "'":
                quote = None
        elif character in ("'", '"'):
            quote = character
        elif character == "#":
            return line[:index]
    return line


def _split_dotted(text):
    parts, current, quote, escaped = [], [], None, False
    for character in text:
        if quote == '"':
            current.append(character)
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                quote = None
        elif quote == "'":
            current.append(character)
            if character == "'":
                quote = None
        elif character in ("'", '"'):
            quote = character
            current.append(character)
        elif character == ".":
            part = "".join(current).strip()
            if not part:
                raise _TomlError("empty dotted key")
            parts.append(_unquote(part))
            current = []
        else:
            current.append(character)
    part = "".join(current).strip()
    if not part:
        raise _TomlError("empty dotted key")
    parts.append(_unquote(part))
    if any(not item for item in parts):
        raise _TomlError("empty dotted key")
    return parts


def _unquote(text):
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] == '"':
        return _unescape(text[1:-1])
    if len(text) >= 2 and text[0] == text[-1] == "'":
        return text[1:-1]
    if not re.fullmatch(r"[A-Za-z0-9_-]+", text):
        raise _TomlError("invalid TOML key")
    return text


def _unescape(text):
    output, index = [], 0
    simple = {"b": "\b", "t": "\t", "n": "\n", "f": "\f", "r": "\r",
              '"': '"', "\\": "\\"}
    while index < len(text):
        character = text[index]
        if character != "\\":
            output.append(character)
            index += 1
            continue
        index += 1
        if index >= len(text):
            raise _TomlError("unterminated escape")
        code = text[index]
        if code in simple:
            output.append(simple[code])
            index += 1
        elif code in ("u", "U"):
            length = 4 if code == "u" else 8
            digits = text[index + 1:index + 1 + length]
            if len(digits) != length or not re.fullmatch(r"[0-9A-Fa-f]+", digits):
                raise _TomlError("invalid unicode escape")
            try:
                output.append(chr(int(digits, 16)))
            except ValueError:
                raise _TomlError("invalid unicode escape")
            index += 1 + length
        else:
            raise _TomlError("unsupported escape")
    return "".join(output)


def _scalar(text):
    text = text.strip()
    if not text:
        raise _TomlError("empty value")
    if text.startswith('"""') or text.startswith("'''"):
        marker = text[:3]
        if len(text) >= 6 and text.endswith(marker):
            inner = text[3:-3]
            if inner.startswith("\n"):
                inner = inner[1:]
            return _unescape(inner) if marker == '"""' else inner
        raise _TomlError("unterminated multiline string")
    if text.startswith('"'):
        if len(text) < 2 or not text.endswith('"'):
            raise _TomlError("unterminated basic string")
        return _unescape(text[1:-1])
    if text.startswith("'"):
        if len(text) < 2 or not text.endswith("'"):
            raise _TomlError("unterminated literal string")
        return text[1:-1]
    if text.startswith("["):
        if not text.endswith("]"):
            raise _TomlError("unterminated array")
        inner = text[1:-1].strip()
        if not inner:
            return []
        return [_scalar(item) for item in _split_top(inner, ",")]
    if text.startswith("{"):
        if not text.endswith("}"):
            raise _TomlError("unterminated inline table")
        inner = text[1:-1].strip()
        result = {}
        if not inner:
            return result
        for item in _split_top(inner, ","):
            if "=" not in item:
                raise _TomlError("invalid inline table")
            key, value = item.split("=", 1)
            for part in reversed(_split_dotted(key)):
                value = {part: value}
            result.update(value)
        return result
    if text in ("true", "false"):
        return text == "true"
    if text in ("inf", "+inf", "-inf", "nan", "+nan", "-nan"):
        raise _TomlError("non-finite numbers are not allowed in managed configuration")
    number = text.replace("_", "")
    try:
        if re.fullmatch(r"[+-]?[0-9]+", number):
            return int(number)
        if re.fullmatch(r"0x[0-9A-Fa-f]+", number):
            return int(number, 16)
        if re.fullmatch(r"[+-]?[0-9]+\.[0-9]+([eE][+-]?[0-9]+)?", number):
            return float(number)
    except ValueError:
        pass
    return text


def _split_top(text, separator):
    items, current, quote, escaped, depth = [], [], None, False, 0
    for character in text:
        if quote == '"':
            current.append(character)
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                quote = None
        elif quote == "'":
            current.append(character)
            if character == "'":
                quote = None
        elif character in ("'", '"'):
            quote = character
            current.append(character)
        elif character in "[{":
            depth += 1
            current.append(character)
        elif character in "]}":
            depth -= 1
            current.append(character)
        elif character == separator and depth == 0:
            item = "".join(current).strip()
            if item:
                items.append(item)
            current = []
        else:
            current.append(character)
    item = "".join(current).strip()
    if item:
        items.append(item)
    return items


def _complete(text):
    stripped = text.strip()
    if stripped.startswith('"""'):
        return stripped.count('"""') >= 2 and len(stripped) > 3
    if stripped.startswith("'''"):
        return stripped.count("'''") >= 2 and len(stripped) > 3
    quote, escaped, depth = None, False, 0
    for character in text:
        if quote == '"':
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                quote = None
        elif quote == "'":
            if character == "'":
                quote = None
        elif character in ("'", '"'):
            quote = character
        elif character in "[{":
            depth += 1
        elif character in "]}":
            depth -= 1
            if depth < 0:
                raise _TomlError("unbalanced value")
        elif character == "#" and depth == 0:
            break
    return quote is None and depth == 0


def parse_toml(text):
    if not isinstance(text, str) or not text.strip():
        raise ConfigurationError("Native TOML configuration must not be empty")
    if len(text.encode("utf-8")) > MAX_CONTENT:
        raise ConfigurationError("Native TOML configuration is too large")
    try:
        root = {}
        current = root
        lines = text.splitlines()
        index = 0
        while index < len(lines):
            raw = _strip_comment(lines[index]).strip()
            index += 1
            if not raw:
                continue
            if raw.startswith("[["):
                if not raw.endswith("]]"):
                    raise _TomlError("invalid array table header")
                path = _split_dotted(raw[2:-2])
                current = root
                for part in path:
                    current = current.setdefault(part, {})
                    if not isinstance(current, dict):
                        raise _TomlError("table conflict")
                continue
            if raw.startswith("["):
                if not raw.endswith("]"):
                    raise _TomlError("invalid table header")
                path = _split_dotted(raw[1:-1])
                current = root
                for part in path:
                    if part not in current:
                        current[part] = {}
                    if not isinstance(current[part], dict):
                        raise _TomlError("table conflict")
                    current = current[part]
                continue
            if "=" not in raw:
                raise _TomlError("expected key = value")
            key, value_text = raw.split("=", 1)
            while not _complete(value_text):
                if index >= len(lines):
                    raise _TomlError("unterminated value")
                value_text += "\n" + _strip_comment(lines[index])
                index += 1
            key_path = _split_dotted(key)
            target = current
            for part in key_path[:-1]:
                if part not in target:
                    target[part] = {}
                if not isinstance(target[part], dict):
                    raise _TomlError("key path conflict")
                target = target[part]
            if key_path[-1] in target:
                raise _TomlError("duplicate key")
            target[key_path[-1]] = _scalar(value_text)
    except _TomlError as error:
        raise ConfigurationError("Native TOML configuration is invalid: " + str(error))
    return root


def _lookup(document, path):
    value = document
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            return False, None
        value = value[part]
    return True, value


def _require(document, path, expected):
    found, actual = _lookup(document, path)
    if not found:
        raise ConfigurationError(
            "Native TOML configuration is missing a managed setting: " + path
        )
    if type(actual) is not type(expected) or actual != expected:
        raise ConfigurationError(
            "Native TOML configuration value is managed by Ambari TIDB topology: " + path
        )


def validate_document(role, document, values, host, state):
    if not isinstance(document, dict):
        raise ConfigurationError("Native TOML configuration must be a table")
    if role == "pd":
        _require(document, "name", member_name(host))
        _require(document, "data-dir", values["pd_data_dir"])
        _require(document, "client-urls", "http://0.0.0.0:%d" % values["pd_client_port"])
        _require(document, "peer-urls", "http://0.0.0.0:%d" % values["pd_peer_port"])
        _require(document, "advertise-client-urls",
                 pd_client_url(host, values["pd_client_port"]))
        _require(document, "advertise-peer-urls",
                 pd_peer_url(host, values["pd_peer_port"]))
        _require(document, "initial-cluster",
                 initial_cluster(values["pd_hosts"], values["pd_peer_port"]))
        _require(document, "initial-cluster-state", state)
        _require(document, "initial-cluster-token",
                 cluster_token(values["pd_hosts"], values["pd_client_port"],
                               values["pd_peer_port"]))
        _require(document, "log.file.filename", log_file(values, "pd"))
    elif role == "tikv":
        _require(document, "server.addr", "0.0.0.0:%d" % values["tikv_client_port"])
        _require(document, "server.advertise-addr",
                 "%s:%d" % (host, values["tikv_client_port"]))
        _require(document, "server.status-addr",
                 "0.0.0.0:%d" % values["tikv_status_port"])
        _require(document, "storage.data-dir", values["tikv_data_dir"])
        _require(document, "log.file.filename", log_file(values, "tikv"))
        _require(document, "pd.endpoints",
                 pd_endpoints(values["pd_hosts"], values["pd_client_port"]))
    elif role == "tidb":
        _require(document, "host", "0.0.0.0")
        _require(document, "port", values["tidb_mysql_port"])
        _require(document, "status.status-port", values["tidb_status_port"])
        _require(document, "log.file.filename", log_file(values, "tidb"))
        for unsupported in ("pd", "store", "path"):
            if unsupported in document:
                raise ConfigurationError(
                    "TiDB 8.5.0 PD endpoints are managed on the launcher command line; "
                    "remove " + unsupported + " from tidb-tidb-conf/content"
                )
    else:
        raise ConfigurationError("Unknown TIDB component role")


def render_configuration(parameters, role, host, state=None):
    values = settings(parameters)
    if host not in role_hosts(values, role):
        raise ConfigurationError("The TIDB component host is not in its assigned host list")
    if role == "pd":
        if state not in ("new", "existing"):
            raise ConfigurationError("Invalid PD initial cluster state")
    else:
        state = state or "new"
    rendered = render_placeholders(
        values["contents"][role], variables(values, role, host, state)
    )
    document = parse_toml(rendered)
    validate_document(role, document, values, host, state)
    return rendered


def configuration_sha256(parameters, host, role):
    values = settings(parameters)
    if host not in role_hosts(values, role):
        raise ConfigurationError("The TIDB component host is not in its assigned host list")
    payload = {
        "schema_version": 1,
        "service": SERVICE,
        "role": role,
        "host": host,
        "software_version": VERSION,
        "service_user": values["service_user"],
        "pd_hosts": values["pd_hosts"],
        "tikv_hosts": values["tikv_hosts"],
        "tidb_hosts": values["tidb_hosts"],
        "pd_data_dir": values["pd_data_dir"],
        "tikv_data_dir": values["tikv_data_dir"],
        "log_dir": values["log_dir"],
        "ports": {key: values[key] for key in (
            "pd_client_port", "pd_peer_port", "tikv_client_port",
            "tikv_status_port", "tidb_mysql_port", "tidb_status_port")},
        "contents": values["contents"],
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False,
                         separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def file_sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def state_for_data_dir(path):
    path = Path(path)
    no_links(path)
    if not path.exists():
        return "new"
    if not path.is_dir():
        raise ConfigurationError("TIDB data directory exists but is not a directory")
    entries = [entry.name for entry in path.iterdir()
               if entry.name != OWNERSHIP_MARKER]
    return "existing" if entries else "new"


def unmanaged_tidb_paths():
    found = []
    for name in UNMANAGED_BINARIES + UNMANAGED_UNITS:
        path = Path(name)
        if path.exists() or path.is_symlink():
            found.append(name)
    return sorted(set(found))


def listening_ports():
    ports = set()
    found_table = False
    for name in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            lines = Path(name).read_text().splitlines()[1:]
        except OSError:
            continue
        found_table = True
        for line in lines:
            fields = line.split()
            if len(fields) < 4 or fields[3] != "0A":
                continue
            try:
                ports.add(int(fields[1].rsplit(":", 1)[1], 16))
            except (IndexError, ValueError):
                continue
    if not found_table:
        raise ConfigurationError("Cannot inspect local listening TCP ports")
    return ports


def port_conflicts(ports):
    active = listening_ports()
    return sorted(set(int(port) for port in ports) & active)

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
import os
import re
import shutil
import socket
from pathlib import Path
from urllib.parse import urlsplit

from managed_runtime import no_links, path_value
from native_config import ConfigurationError, section

SERVICE = "OPENBAO"
COMPONENT = "OPENBAO_SERVER"
VERSION = "2.7.4"
TAG = "v2.7.4"
COMMIT = "d4c90227aed1b223f313500d5aaccef7c39fdc3f"

SOURCE_URL = (
    "https://github.com/openbao/openbao/releases/download/v2.7.4/"
    "openbao_2.7.4_linux_amd64.tar.gz"
)
ARCHIVE_SHA256 = "07da74902ea02b35acf06dd5e446e02fd8dd982f82ca06a0ae6c4e27a38d0cd4"
ARCHIVE_SIZE = 75120019
REQUIRED = ["bao", "LICENSE", "README.md"]
BINARY_SHA256 = "5c89a3f9548bcde54f33f2c55b7eb378814d100c63a7ce8f332ba9330f9ec04a"

ROOT = Path("/opt/ambari-mpacks")
CACHE = Path("/var/cache/ambari-mpacks")
HOME = ROOT / "openbao" / VERSION
CONF_DIR = Path("/etc/ambari-openbao")
CONFIG_FILE = CONF_DIR / "config.hcl"
RUNTIME = CONF_DIR / "runtime.json"
MARKER = CONF_DIR / "started.json"
SECRETS_DIR = CONF_DIR / "secrets"
INIT_FILE = SECRETS_DIR / "init.json"
CHECK_TOKEN_FILE = SECRETS_DIR / "check-token.json"
UNIT = "ambari-openbao.service"
UNIT_FILE = Path("/etc/systemd/system") / UNIT
INSTALL_RECEIPT = CONF_DIR / "install-receipt.json"
DEFAULT_DATA_DIR = "/var/lib/ambari-openbao/raft"
OWNERSHIP_MARKER = ".ambari-openbao-owned"
KV_MOUNT = "ambari-openbao"
CHECK_POLICY = "ambari-openbao-check"

UNMANAGED_BINARIES = (
    "/usr/bin/bao", "/usr/local/bin/bao", "/usr/bin/openbao",
    "/usr/local/bin/openbao", "/bin/bao",
)
UNMANAGED_UNITS = (
    "/etc/systemd/system/openbao.service",
    "/usr/lib/systemd/system/openbao.service",
    "/lib/systemd/system/openbao.service",
)
UNMANAGED_CONFIGS = (
    "/etc/openbao/config.hcl", "/etc/openbao/config.json",
)

HOST = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]*$")
USER = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
MAX_CONTENT = 256 * 1024
PLACEHOLDERS = (
    "host", "ip", "api_port", "cluster_port", "data_dir", "node_id",
    "openbao_user", "version",
)
REQUIRED_PLACEHOLDERS = ("ip", "api_port", "cluster_port", "data_dir", "node_id")
PLACEHOLDER = re.compile(r"\{\{([^{}]*)\}\}")


def _text(value):
    return value if isinstance(value, str) else None


def host_value(value):
    if not isinstance(value, str) or not HOST.fullmatch(value):
        raise ConfigurationError("openbao-env/server_host must be one valid assigned host name")
    return value


def port(value, name):
    if isinstance(value, bool):
        raise ConfigurationError("openbao-env/" + name + " must be an integer port")
    if isinstance(value, int):
        number = value
    elif isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,4}", value):
        number = int(value)
    else:
        raise ConfigurationError("openbao-env/" + name + " must be an integer port")
    if not 1 <= number <= 65535:
        raise ConfigurationError("openbao-env/" + name + " must be between 1 and 65535")
    return number


def user_value(value):
    if value in (None, ""):
        return "openbao"
    if not isinstance(value, str) or not USER.fullmatch(value) or value == "root":
        raise ConfigurationError("openbao-env/openbao_user must be a non-root system user name")
    return value


def source_url(value):
    if value in (None, ""):
        return SOURCE_URL
    if not isinstance(value, str):
        raise ConfigurationError("openbao-env/source_url must be an HTTP(S) URL")
    parsed = urlsplit(value)
    if (parsed.scheme not in ("http", "https") or not parsed.netloc
            or parsed.username or parsed.password or parsed.query or parsed.fragment
            or not parsed.path.endswith(".tar.gz")):
        raise ConfigurationError(
            "openbao-env/source_url must be a plain HTTP(S) .tar.gz URL without "
            "credentials, query or fragment"
        )
    return value


def raw_content(parameters):
    values = section(parameters, "openbao-conf")
    if set(values) - {"content"}:
        raise ConfigurationError("openbao-conf accepts only the content property")
    content = values.get("content", "")
    if not isinstance(content, str) or not content.strip():
        raise ConfigurationError("A nonempty openbao-conf/content HCL document is required")
    if len(content.encode("utf-8")) > MAX_CONTENT or "\x00" in content:
        raise ConfigurationError("openbao-conf/content is too large or contains NUL")
    validate_content(content)
    return content


def validate_content(content):
    if not isinstance(content, str) or not content.strip():
        raise ConfigurationError("openbao-conf/content must not be empty")
    if len(content.encode("utf-8")) > MAX_CONTENT or "\x00" in content:
        raise ConfigurationError("openbao-conf/content is too large or contains NUL")
    names = PLACEHOLDER.findall(content)
    unknown = sorted({name for name in names if name not in PLACEHOLDERS})
    if unknown:
        raise ConfigurationError(
            "openbao-conf/content contains unknown placeholders: " + ", ".join(unknown[:8])
        )
    missing = [name for name in REQUIRED_PLACEHOLDERS if name not in names]
    if missing:
        raise ConfigurationError(
            "openbao-conf/content is missing required placeholders: " + ", ".join(missing)
        )
    stripped = PLACEHOLDER.sub("", content)
    if "{{" in stripped or "}}" in stripped:
        raise ConfigurationError("openbao-conf/content contains a malformed placeholder")
    if not re.search(r'storage\s+"raft"\s*\{', content):
        raise ConfigurationError("openbao-conf/content must declare storage \"raft\"")
    if not re.search(r'listener\s+"tcp"\s*\{', content):
        raise ConfigurationError("openbao-conf/content must declare listener \"tcp\"")
    for required in ("api_addr", "cluster_addr"):
        if not re.search(r"(?m)^\s*" + required + r"\s*=", content):
            raise ConfigurationError("openbao-conf/content must set " + required)
    if not re.search(r"tls_disable\s*=\s*true\b", content):
        raise ConfigurationError(
            "openbao-conf/content requires tls_disable = true in this HTTP-only package version"
        )
    if re.search(r"tls_disable\s*=\s*false\b", content):
        raise ConfigurationError("TLS is not supported by this OpenBao package version")
    if content.count("{") != content.count("}"):
        raise ConfigurationError("openbao-conf/content HCL braces are unbalanced")


def settings(parameters, include_content=True):
    if not isinstance(parameters, dict):
        raise ConfigurationError("Invalid OPENBAO configuration parameters")
    host = host_value(parameters.get("server_host"))
    api_port = port(parameters.get("api_port", 8200), "api_port")
    cluster_port = port(parameters.get("cluster_port", 8201), "cluster_port")
    if api_port == cluster_port:
        raise ConfigurationError("openbao-env/api_port and cluster_port must differ")
    user = user_value(parameters.get("openbao_user"))
    data_dir = parameters.get("data_dir") or DEFAULT_DATA_DIR
    if not isinstance(data_dir, str):
        raise ConfigurationError("openbao-env/data_dir must be a path")
    try:
        data_dir = str(path_value(data_dir, ("/var/lib/", "/data/")))
    except ValueError:
        raise ConfigurationError(
            "openbao-env/data_dir must be a managed path below /var/lib/ or /data/"
        )
    return {
        "host": host,
        "api_port": api_port,
        "cluster_port": cluster_port,
        "openbao_user": user,
        "data_dir": data_dir,
        "source_url": source_url(parameters.get("source_url")),
        "content": raw_content(parameters) if include_content else None,
    }


def address(host):
    if not isinstance(host, str) or not host.strip():
        raise ConfigurationError("Invalid OPENBAO server host")
    candidate = host.strip()
    try:
        return str(ipaddress.IPv4Address(candidate))
    except ValueError:
        pass
    try:
        resolved = socket.getaddrinfo(candidate, None, socket.AF_INET, socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise ConfigurationError("Cannot resolve OpenBao server host: " + candidate)
    addresses = set()
    for entry in resolved:
        try:
            addresses.add(str(ipaddress.IPv4Address(entry[4][0])))
        except (IndexError, TypeError, ValueError):
            continue
    if len(addresses) != 1:
        raise ConfigurationError(
            "OpenBao server host must resolve to exactly one IPv4 address: " + candidate)
    return addresses.pop()


def render_placeholders(content, variables):
    rendered = content
    for key, value in variables.items():
        rendered = rendered.replace("{{" + key + "}}", str(value))
    leftovers = sorted(set(PLACEHOLDER.findall(rendered)))
    if leftovers:
        raise ConfigurationError(
            "openbao-conf/content contains unresolved placeholders: " + ", ".join(leftovers[:8])
        )
    if "{{" in rendered or "}}" in rendered:
        raise ConfigurationError("openbao-conf/content contains an unresolved placeholder")
    return rendered


def render_configuration(parameters, host):
    values = settings(parameters)
    if host != values["host"]:
        raise ConfigurationError("The OpenBao action host is not the assigned server host")
    variables = {
        "host": host,
        "ip": address(host),
        "api_port": values["api_port"],
        "cluster_port": values["cluster_port"],
        "data_dir": values["data_dir"],
        "node_id": host,
        "openbao_user": values["openbao_user"],
        "version": VERSION,
    }
    rendered = render_placeholders(values["content"], variables)
    if not rendered.endswith("\n"):
        rendered += "\n"
    # The rendered config has no placeholders; re-check its static structure.
    if re.search(r"\{\{[^{}]*\}\}", rendered):
        raise ConfigurationError("openbao-conf/content has an unresolved placeholder")
    if rendered.count("{") != rendered.count("}"):
        raise ConfigurationError("openbao-conf/content HCL braces are unbalanced")
    if not re.search(r'storage\s+"raft"\s*\{', rendered):
        raise ConfigurationError("openbao-conf/content must declare storage \"raft\"")
    if not re.search(r'listener\s+"tcp"\s*\{', rendered):
        raise ConfigurationError("openbao-conf/content must declare listener \"tcp\"")
    for required in ("api_addr", "cluster_addr"):
        if not re.search(r"(?m)^\s*" + required + r"\s*=", rendered):
            raise ConfigurationError("openbao-conf/content must set " + required)
    if not re.search(r"tls_disable\s*=\s*true\b", rendered):
        raise ConfigurationError(
            "openbao-conf/content requires tls_disable = true in this HTTP-only package version"
        )
    return rendered


def configuration_sha256(parameters, host):
    values = settings(parameters)
    if host != values["host"]:
        raise ConfigurationError("The OpenBao action host is not the assigned server host")
    rendered = render_configuration(parameters, host)
    payload = {
        "schema_version": 1,
        "service": SERVICE,
        "software_version": VERSION,
        "host": host,
        "api_port": values["api_port"],
        "cluster_port": values["cluster_port"],
        "openbao_user": values["openbao_user"],
        "data_dir": values["data_dir"],
        "config": rendered,
    }
    encoded = json.dumps(
        payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def marker_key(host):
    return "ambari-mpack/applied/" + host


def check_key(execution_id, random_hex):
    return "ambari-mpack/checks/" + execution_id + "-" + random_hex


def _write_marker(path, payload):
    path = Path(path)
    no_links(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.parent / (".ambari-owned-" + os.urandom(8).hex())
    descriptor = os.open(str(temporary), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(str(temporary), str(path))
        descriptor = os.open(str(path.parent), os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    finally:
        if temporary.exists():
            temporary.unlink()


def _chown_tree(path, uid, gid, marker):
    for current, directories, files in os.walk(str(path), topdown=True, followlinks=False):
        for name in list(directories) + list(files):
            entry = Path(current) / name
            if entry.is_symlink():
                raise ConfigurationError(
                    "OPENBAO data directory must not contain symbolic links"
                )
            if entry == marker:
                continue
            os.chown(str(entry), uid, gid)


def ensure_owned_data_directory(path, user, uid, gid):
    path = Path(path)
    try:
        no_links(path)
    except ValueError:
        raise ConfigurationError("OPENBAO data directory must not traverse symbolic links")
    parent = path.parent
    if not parent.exists():
        parent.mkdir(parents=True, mode=0o750)
    os.chown(str(parent), uid, gid)
    os.chmod(str(parent), 0o750)
    marker = path / OWNERSHIP_MARKER
    expected = {"schema_version": 1, "service": SERVICE, "openbao_user": user}
    if path.exists():
        if not path.is_dir():
            raise ConfigurationError("openbao-env/data_dir exists but is not a directory")
        if marker.is_symlink():
            raise ConfigurationError("OPENBAO data directory ownership marker is a symlink")
        if marker.is_file():
            try:
                payload = json.loads(marker.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raise ConfigurationError("OPENBAO data directory ownership marker is invalid")
            if (not isinstance(payload, dict) or payload.get("schema_version") != 1
                    or payload.get("service") != SERVICE
                    or not isinstance(payload.get("openbao_user"), str)):
                raise ConfigurationError("OPENBAO data directory ownership marker is invalid")
            if payload.get("openbao_user") != user:
                _chown_tree(path, uid, gid, marker)
        else:
            if any(path.iterdir()):
                raise ConfigurationError(
                    "openbao-env/data_dir is not empty and was not created by this OPENBAO service"
                )
    else:
        path.mkdir(parents=True, mode=0o700)
    os.chown(str(path), uid, gid)
    os.chmod(str(path), 0o700)
    if marker.is_symlink():
        raise ConfigurationError("OPENBAO data directory ownership marker is a symlink")
    payload = None
    if marker.is_file():
        try:
            payload = json.loads(marker.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            payload = None
    if payload != expected:
        _write_marker(marker, expected)
    return path


def unmanaged_openbao_paths():
    found = []
    for name in UNMANAGED_BINARIES + UNMANAGED_UNITS + UNMANAGED_CONFIGS:
        path = Path(name)
        if path.exists() or path.is_symlink():
            found.append(name)
    located = shutil.which("bao")
    if located and located not in found:
        found.append(located)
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

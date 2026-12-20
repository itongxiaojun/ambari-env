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

SERVICE = "ETCD"
COMPONENT = "ETCD"
VERSION = "3.5.18"
TAG = "v3.5.18"
COMMIT = "5bca08ec10d2ffcc658a5002381a3e5600d7132f"

SOURCE_URL = (
    "https://github.com/etcd-io/etcd/releases/download/v3.5.18/"
    "etcd-v3.5.18-linux-amd64.tar.gz"
)
ARCHIVE_SHA256 = "6ddde039a7a506badf34e7edfb38e1ea90e36f05c8cfceba602045df623d86fa"
ARCHIVE_SHA512 = (
    "1e421e5818c68047fe7242fc8ca6a3335cb5a9d7b33dfa1a7cdae6f40814b285"
    "84c423716987f669de0097b4aa693d5de29f9879724d7fa43bf856624b6b58f8"
)
ARCHIVE_SIZE = 20498865
ARCHIVE_PREFIX = "etcd-v3.5.18-linux-amd64"
BINARIES = {
    "etcd": "741c620c3116c402b0d4ac5731ee0eaad8c3283872442bbce2ee8046287b70c2",
    "etcdctl": "d55d2aa8fd57d64bb4515262ff993ab346561badc41981d3fb59679be0198511",
    "etcdutl": "7e480995147d9674abb4dd446c12d3d6bde3332e175d3f131be9f2d535acd0fa",
}
REQUIRED = ["etcd", "etcdctl", "etcdutl", "README.md"]

ROOT = Path("/opt/ambari-mpacks")
CACHE = Path("/var/cache/ambari-mpacks")
HOME = ROOT / "etcd" / VERSION
CONF_DIR = Path("/etc/etcd/ambari")
CONFIG_FILE = CONF_DIR / "etcd.yaml"
RUNTIME = CONF_DIR / "runtime.json"
MARKER = CONF_DIR / "started.json"
UNIT = "ambari-etcd.service"
UNIT_FILE = Path("/etc/systemd/system") / UNIT
INSTALL_RECEIPT = CONF_DIR / "install-receipt.json"
DEFAULT_DATA_DIR = "/var/lib/etcd"
OWNERSHIP_MARKER = ".ambari-etcd-owned"
MARKER_PREFIX = "/ambari-mpack/etcd"

UNMANAGED_BINARIES = (
    "/usr/bin/etcd",
    "/usr/local/bin/etcd",
    "/bin/etcd",
    "/usr/sbin/etcd",
)
UNMANAGED_UNITS = (
    "/etc/systemd/system/etcd.service",
    "/usr/lib/systemd/system/etcd.service",
    "/lib/systemd/system/etcd.service",
)
UNMANAGED_CONFIGS = (
    "/etc/etcd/etcd.conf",
    "/etc/etcd/etcd.env",
)

HOST = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]*$")
USER = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
MAX_CONTENT = 256 * 1024
NUMERIC_SETTINGS = (
    ("snapshot-count", 1),
    ("heartbeat-interval", 1),
    ("election-timeout", 1),
    ("quota-backend-bytes", 0),
    ("max-snapshots", 0),
    ("max-wals", 0),
)


def _text(value):
    return value if isinstance(value, str) else None


def host_list(value):
    if not isinstance(value, str) or not value.strip():
        raise ConfigurationError(
            "etcd-env/etcd_hosts must be the Ambari-assigned ETCD host list"
        )
    hosts = value.split(",")
    if any(not HOST.fullmatch(host) for host in hosts):
        raise ConfigurationError("etcd-env/etcd_hosts contains an invalid host name")
    if len(set(hosts)) != len(hosts):
        raise ConfigurationError("etcd-env/etcd_hosts contains duplicate hosts")
    if len(hosts) not in (1, 3):
        raise ConfigurationError(
            "This ETCD package version supports only 1 or 3 ETCD members"
        )
    return sorted(hosts)


def port(value, name):
    if isinstance(value, bool):
        raise ConfigurationError("etcd-env/" + name + " must be an integer port")
    if isinstance(value, int):
        number = value
    elif isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,4}", value):
        number = int(value)
    else:
        raise ConfigurationError("etcd-env/" + name + " must be an integer port")
    if not 1 <= number <= 65535:
        raise ConfigurationError("etcd-env/" + name + " must be between 1 and 65535")
    return number


def user_value(value):
    if value in (None, ""):
        return "etcd"
    if not isinstance(value, str) or not USER.fullmatch(value) or value == "root":
        raise ConfigurationError("etcd-env/etcd_user must be a non-root system user name")
    return value


def source_url(value):
    if value in (None, ""):
        return SOURCE_URL
    if not isinstance(value, str):
        raise ConfigurationError("etcd-env/source_url must be an HTTP(S) URL")
    parsed = urlsplit(value)
    if (parsed.scheme not in ("http", "https") or not parsed.netloc
            or parsed.username or parsed.password or parsed.query or parsed.fragment
            or not parsed.path.endswith(".tar.gz")):
        raise ConfigurationError(
            "etcd-env/source_url must be a plain HTTP(S) .tar.gz URL without "
            "credentials, query or fragment"
        )
    return value


def token_value(value, hosts, client_port, peer_port):
    if value in (None, ""):
        seed = "|".join(sorted(hosts)) + "|%d|%d" % (client_port, peer_port)
        return "ambari-etcd-" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]
    if not isinstance(value, str) or not TOKEN.fullmatch(value):
        raise ConfigurationError(
            "etcd-env/cluster_token must use letters, digits, dot, dash or underscore"
        )
    return value


def raw_content(parameters):
    values = section(parameters, "etcd-conf")
    if set(values) - {"content"}:
        raise ConfigurationError("etcd-conf accepts only the content property")
    modern = values.get("content", "")
    if not isinstance(modern, str) or len(modern.encode("utf-8")) > MAX_CONTENT:
        raise ConfigurationError("etcd-conf/content is too large or not text")
    legacy = parameters.get("conf_content", "")
    if legacy is None:
        legacy = ""
    if not isinstance(legacy, str) or len(legacy.encode("utf-8")) > MAX_CONTENT:
        raise ConfigurationError("etcd-env/conf_content is too large or not text")
    if modern.strip() and legacy.strip() and modern != legacy:
        raise ConfigurationError(
            "etcd-conf/content and legacy etcd-env/conf_content differ; edit "
            "etcd-conf/content only"
        )
    content = modern if modern.strip() else legacy
    if not isinstance(content, str) or not content.strip():
        raise ConfigurationError(
            "A nonempty etcd-conf/content (or legacy etcd-env/conf_content) is required"
        )
    return content


def settings(parameters, include_content=True):
    if not isinstance(parameters, dict):
        raise ConfigurationError("Invalid ETCD configuration parameters")
    hosts = host_list(parameters.get("etcd_hosts"))
    user = user_value(parameters.get("etcd_user"))
    data_dir = parameters.get("data_dir")
    if data_dir in (None, ""):
        data_dir = DEFAULT_DATA_DIR
    if not isinstance(data_dir, str):
        raise ConfigurationError("etcd-env/data_dir must be a path")
    try:
        data_dir = str(path_value(data_dir, ("/var/lib/", "/data/")))
    except ValueError:
        raise ConfigurationError(
            "etcd-env/data_dir must be a managed path below /var/lib/ or /data/"
        )
    client_port = port(parameters.get("client_port", 2379), "client_port")
    peer_port = port(parameters.get("peer_port", 2380), "peer_port")
    if client_port == peer_port:
        raise ConfigurationError("etcd-env/client_port and peer_port must differ")
    return {
        "hosts": hosts,
        "etcd_user": user,
        "data_dir": data_dir,
        "client_port": client_port,
        "peer_port": peer_port,
        "cluster_token": token_value(
            parameters.get("cluster_token"), hosts, client_port, peer_port
        ),
        "source_url": source_url(parameters.get("source_url")),
        "content": raw_content(parameters) if include_content else None,
    }


def address(host):
    """Resolve a member host to the single IPv4 address etcd requires.

    etcd rejects a hostname in listen/advertise URLs with
    "expected IP in URL for binding". Member names keep the configured host
    form; only the URLs use the resolved address. Resolution is deterministic:
    an IP literal is used as-is, and a name must resolve to exactly one IPv4
    address; zero or several addresses are rejected rather than guessed.
    """
    if not isinstance(host, str) or not host.strip():
        raise ConfigurationError("Invalid etcd member host")
    candidate = host.strip()
    try:
        return str(ipaddress.IPv4Address(candidate))
    except ValueError:
        pass
    try:
        resolved = socket.getaddrinfo(
            candidate, None, socket.AF_INET, socket.SOCK_STREAM
        )
    except (OSError, UnicodeError):
        raise ConfigurationError("Cannot resolve etcd member host: " + candidate)
    addresses = set()
    for entry in resolved:
        try:
            addresses.add(str(ipaddress.IPv4Address(entry[4][0])))
        except (IndexError, TypeError, ValueError):
            continue
    if len(addresses) != 1:
        raise ConfigurationError(
            "etcd member host must resolve to exactly one IPv4 address: " + candidate)
    return addresses.pop()


def client_url(host, port_number):
    return "http://%s:%d" % (address(host), port_number)


def peer_url(host, port_number):
    return "http://%s:%d" % (address(host), port_number)


def listen_client_urls(host, port_number):
    primary = client_url(host, port_number)
    lowered = host.lower()
    if lowered == "localhost" or host.startswith("127.") or host == "::1":
        return primary
    return "%s,%s" % (primary, client_url("127.0.0.1", port_number))


def listen_peer_urls(host, port_number):
    return peer_url(host, port_number)


def advertise_client_urls(host, port_number):
    return client_url(host, port_number)


def advertise_peer_urls(host, port_number):
    return peer_url(host, port_number)


def initial_cluster(hosts, peer_port):
    return ",".join(
        "%s=%s" % (host, peer_url(host, peer_port)) for host in sorted(hosts)
    )


def state_for_data_dir(data_dir):
    path = Path(data_dir)
    no_links(path)
    member = path / "member"
    if member.is_symlink():
        raise ConfigurationError("ETCD data directory member path must not be a symlink")
    if member.is_dir():
        try:
            if any(member.iterdir()):
                return "existing"
        except OSError:
            return "existing"
    return "new"


def marker_prefix(token):
    return MARKER_PREFIX + "/" + token + "/applied/"


def _yaml_module():
    try:
        import yaml
    except ImportError:
        raise ConfigurationError(
            "etcd-conf/content validation requires PyYAML "
            "(python3-pyyaml or python39-pyyaml)"
        )
    return yaml


def parse_content(text):
    if not isinstance(text, str) or not text.strip():
        raise ConfigurationError("etcd-conf/content must not be empty")
    if len(text.encode("utf-8")) > MAX_CONTENT:
        raise ConfigurationError("etcd-conf/content is too large")
    yaml = _yaml_module()

    class UniqueLoader(yaml.SafeLoader):
        pass

    def construct_mapping(loader, node, deep=False):
        mapping = {}
        for key_node, value_node in node.value:
            key = loader.construct_object(key_node, deep=deep)
            if key in mapping:
                raise ConfigurationError("etcd-conf/content contains a duplicate YAML key")
            mapping[key] = loader.construct_object(value_node, deep=deep)
        return mapping

    UniqueLoader.add_constructor(
        yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, construct_mapping
    )
    try:
        document = yaml.load(text, Loader=UniqueLoader)
    except ConfigurationError:
        raise
    except Exception:
        raise ConfigurationError("etcd-conf/content is not valid YAML")
    if not isinstance(document, dict) or not document:
        raise ConfigurationError("etcd-conf/content must be a non-empty YAML mapping")
    for key in document:
        if not isinstance(key, str):
            raise ConfigurationError("etcd-conf/content keys must be strings")
    return document


def validate_semantics(document):
    wal_dir = document.get("wal-dir")
    if wal_dir not in (None, ""):
        raise ConfigurationError(
            "etcd-conf/content wal-dir is not managed by this ETCD package; leave it empty"
        )
    for key in ("discovery", "discovery-srv", "discovery-proxy"):
        if document.get(key) not in (None, ""):
            raise ConfigurationError(
                "etcd-conf/content does not support discovery; use the Ambari ETCD topology"
            )
    if document.get("force-new-cluster") not in (None, False):
        raise ConfigurationError(
            "etcd-conf/content force-new-cluster is not supported by this ETCD package"
        )
    if document.get("proxy") not in (None, "", "off"):
        raise ConfigurationError(
            "etcd-conf/content proxy mode is not supported by this ETCD package"
        )
    for section_name in ("client-transport-security", "peer-transport-security"):
        nested = document.get(section_name)
        if nested is None:
            continue
        if not isinstance(nested, dict):
            raise ConfigurationError(
                "etcd-conf/content " + section_name + " must be a mapping"
            )
        for key in ("cert-file", "key-file", "trusted-ca-file",
                    "allowed-cn", "allowed-hostname"):
            if nested.get(key) not in (None, ""):
                raise ConfigurationError(
                    "TLS and mTLS are not supported by this ETCD package version"
                )
        for key in ("client-cert-auth", "auto-tls"):
            if nested.get(key) not in (None, False):
                raise ConfigurationError(
                    "TLS and mTLS are not supported by this ETCD package version"
                )
    for key, minimum in NUMERIC_SETTINGS:
        if key in document:
            value = document[key]
            if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
                raise ConfigurationError(
                    "etcd-conf/content requires an integer >= %d for %s" % (minimum, key)
                )


def render_placeholders(content, variables):
    rendered = content
    for key, value in variables.items():
        rendered = rendered.replace("{{" + key + "}}", str(value))
    leftovers = sorted(set(re.findall(r"\{\{[^{}]*\}\}", rendered)))
    if leftovers:
        raise ConfigurationError(
            "etcd-conf/content contains unknown placeholders: " + ", ".join(leftovers[:8])
        )
    if "{{" in rendered or "}}" in rendered:
        raise ConfigurationError("etcd-conf/content contains an unresolved placeholder")
    return rendered


def managed_values(values, host, state):
    return {
        "name": host,
        "data-dir": values["data_dir"],
        "listen-peer-urls": listen_peer_urls(host, values["peer_port"]),
        "listen-client-urls": listen_client_urls(host, values["client_port"]),
        "advertise-client-urls": advertise_client_urls(host, values["client_port"]),
        "initial-advertise-peer-urls": advertise_peer_urls(host, values["peer_port"]),
        "initial-cluster": initial_cluster(values["hosts"], values["peer_port"]),
        "initial-cluster-token": values["cluster_token"],
        "initial-cluster-state": state,
    }


def enforce_managed(text, document, managed):
    for key, expected in managed.items():
        if key in document:
            actual = document[key]
            if not isinstance(actual, str) or actual != expected:
                raise ConfigurationError(
                    "etcd-conf/content value is managed by Ambari ETCD topology: " + key
                )
    missing = {key: value for key, value in managed.items() if key not in document}
    if not missing:
        return text, document
    suffix = "\n# Managed by Ambari ETCD; the document omitted these settings.\n"
    for key in sorted(missing):
        suffix += json.dumps(key) + ": " + json.dumps(missing[key]) + "\n"
    combined = text.rstrip("\n") + "\n" + suffix
    try:
        reparsed = parse_content(combined)
    except ConfigurationError:
        raise ConfigurationError(
            "etcd-conf/content must include the managed keys when using flow-style YAML"
        )
    for key, expected in managed.items():
        if not isinstance(reparsed.get(key), str) or reparsed[key] != expected:
            raise ConfigurationError(
                "etcd-conf/content value is managed by Ambari ETCD topology: " + key
            )
    return combined, reparsed


def render_configuration(parameters, host, state):
    values = settings(parameters)
    if not isinstance(host, str) or host not in values["hosts"]:
        raise ConfigurationError("The ETCD member host is not in the assigned host list")
    if state not in ("new", "existing"):
        raise ConfigurationError("Invalid ETCD initial cluster state")
    variables = {
        "name": host,
        "hostname": host,
        "member_name": host,
        "data_dir": values["data_dir"],
        "client_port": values["client_port"],
        "peer_port": values["peer_port"],
        "etcd_user": values["etcd_user"],
        "listen_client_urls": listen_client_urls(host, values["client_port"]),
        "listen_peer_urls": listen_peer_urls(host, values["peer_port"]),
        "advertise_client_urls": advertise_client_urls(host, values["client_port"]),
        "advertise_peer_urls": advertise_peer_urls(host, values["peer_port"]),
        "initial_cluster": initial_cluster(values["hosts"], values["peer_port"]),
        "cluster_token": values["cluster_token"],
        "initial_cluster_state": state,
    }
    rendered = render_placeholders(values["content"], variables)
    document = parse_content(rendered)
    text, document = enforce_managed(
        rendered, document, managed_values(values, host, state)
    )
    validate_semantics(document)
    return text


def validate_yaml_text(text):
    document = parse_content(text)
    validate_semantics(document)


def configuration_sha256(parameters, host):
    values = settings(parameters)
    if not isinstance(host, str) or host not in values["hosts"]:
        raise ConfigurationError("The ETCD member host is not in the assigned host list")
    payload = {
        "schema_version": 1,
        "service": SERVICE,
        "host": host,
        "etcd_user": values["etcd_user"],
        "data_dir": values["data_dir"],
        "client_port": values["client_port"],
        "peer_port": values["peer_port"],
        "initial_cluster": initial_cluster(values["hosts"], values["peer_port"]),
        "cluster_token": values["cluster_token"],
        "content": values["content"],
        "software_version": VERSION,
    }
    encoded = json.dumps(
        payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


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
                    "ETCD data directory must not contain symbolic links"
                )
            if entry == marker:
                continue
            os.chown(str(entry), uid, gid)


def ensure_owned_data_directory(path, user, uid, gid):
    path = Path(path)
    try:
        no_links(path)
    except ValueError:
        raise ConfigurationError("ETCD data directory must not traverse symbolic links")
    marker = path / OWNERSHIP_MARKER
    expected = {"schema_version": 1, "service": SERVICE, "etcd_user": user}
    if path.exists():
        if not path.is_dir():
            raise ConfigurationError("etcd-env/data_dir exists but is not a directory")
        if marker.is_symlink():
            raise ConfigurationError("ETCD data directory ownership marker is a symlink")
        if marker.is_file():
            try:
                payload = json.loads(marker.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raise ConfigurationError("ETCD data directory ownership marker is invalid")
            if (not isinstance(payload, dict) or payload.get("schema_version") != 1
                    or payload.get("service") != SERVICE
                    or not isinstance(payload.get("etcd_user"), str)):
                raise ConfigurationError("ETCD data directory ownership marker is invalid")
            if payload.get("etcd_user") != user:
                _chown_tree(path, uid, gid, marker)
        else:
            if any(path.iterdir()):
                raise ConfigurationError(
                    "etcd-env/data_dir is not empty and was not created by this ETCD service"
                )
    else:
        path.mkdir(parents=True, mode=0o700)
        os.chmod(str(path), 0o700)
    os.chown(str(path), uid, gid)
    os.chmod(str(path), 0o700)
    if marker.is_symlink():
        raise ConfigurationError("ETCD data directory ownership marker is a symlink")
    payload = None
    if marker.is_file():
        try:
            payload = json.loads(marker.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            payload = None
    if payload != expected:
        _write_marker(marker, expected)
    return path


def unmanaged_etcd_paths():
    found = []
    for name in UNMANAGED_BINARIES + UNMANAGED_UNITS + UNMANAGED_CONFIGS:
        path = Path(name)
        if path.exists() or path.is_symlink():
            found.append(name)
    located = shutil.which("etcd")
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

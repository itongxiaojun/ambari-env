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

import datetime
import grp
import hashlib
import ipaddress
import json
import os
import platform
import pwd
import re
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.request
import uuid
from pathlib import Path

from managed_runtime import directory, download, host_value, no_links, port_value, reload_units, result, unit
from observations import atomic_json, observer_python, platform_identity, unit_observation, validate_request
from native_config import ConfigurationError, content
from content_formats import parse_yaml

VERSION = "2.6.3"
RELEASE = "1"
ARCHITECTURE = "x86_64"
RPM_URL = ("https://github.com/milvus-io/milvus/releases/download/v2.6.3/"
           "milvus_2.6.3-1_amd64.rpm")
RPM_SHA256 = "4975dddb7815bbe2b94b7574fffac0e84a49bb8a4af7da947488c3c12ce5bb1a"
RPM_SIZE = 232142344
RPM_FILENAME = "milvus_2.6.3-1_amd64.rpm"
RPM_MAXIMUM = 300 * 1024 * 1024
RPM_NAME = "milvus"
BINARY_PATH = Path("/usr/bin/milvus")
BINARY_SHA256 = "f99837706be19782e91fa2f2baac481b1e1bd2b720151d2909186215fca6ac37"

PIP_VERSION = "24.3.1"
SDK_PACKAGES = {
    "pymilvus": "2.6.3",
    "grpcio": "1.80.1",
    "protobuf": "5.29.6",
    "orjson": "3.11.5",
    "pandas": "2.3.2",
    "numpy": "2.0.2",
    "python-dotenv": "1.2.1",
    "python-dateutil": "3.0.0",
    "pytz": "2026.6",
    "tzdata": "2026.6",
    "setuptools": "82.0.1",
    "six": "1.17.0",
    "typing-extensions": "4.16.0",
}

CONFIG_ROOT = Path("/etc/milvus/configs")
BASE_CONFIG = CONFIG_ROOT / "milvus.yaml"
EMBED_ETCD_CONFIG = CONFIG_ROOT / "embedEtcd.yaml"
GLOG_CONFIG = CONFIG_ROOT / "glog.conf"
STATE = Path("/etc/milvus/ambari")
RUNTIME = STATE / "runtime.json"
MARKER = STATE / "started.json"
PRESTART = STATE / "prestart.py"
CHECK_SCRIPT = STATE / "milvus_check.py"
DROPIN = Path("/etc/systemd/system/milvus.service.d/ambari.conf")
UNIT = "milvus.service"

DATA_ROOT = Path("/var/lib/milvus")
STATE_DIR = Path("/var/lib/ambari-mpacks/milvus")
INSTALL_STATE = STATE_DIR / "install-state.json"
RECEIPT = STATE_DIR / "install.json"
CACHE_DIR = Path("/var/cache/ambari-mpacks/milvus")
CACHE = CACHE_DIR / RPM_FILENAME
OPT_ROOT = Path("/opt/ambari-mpacks/milvus")
VENV_PARENT = OPT_ROOT / VERSION
VENV = VENV_PARENT / "venv"

DEFAULT_EMBEDDED_ETCD_PORT = 12379
MIN_CPU_CORES = 4
MIN_MEMORY_KIB = 8 * 1024 * 1024
MIN_FREE_DISK_BYTES = 20 * 1024 ** 3

SUPPORTED_PLACEHOLDERS = {
    "MILVUS_DATA_DIR", "MILVUS_GRPC_PORT",
    "MILVUS_ETCD_ENDPOINTS", "MILVUS_LISTEN_ADDRESS", "MILVUS_ROOT_PASSWORD",
}
PLACEHOLDER_PATTERN = re.compile(r"__([A-Z][A-Z0-9_]*)__")

GLOG_TEMPLATE = """# Managed by Ambari for Milvus 2.6.3. Changes are overwritten by configure.
--logtostdout=true
--logtostderr=false
--alsologtostderr=false
--minloglevel=0
--log_dir=%s/
--v=4
--max_log_size=200
--stop_logging_if_full_disk=true
"""

EMBED_ETCD_TEMPLATE = """# Managed by Ambari for the Milvus embedded etcd.
# The embedded metadata store is bound to loopback on the configured
# embedded etcd port so that it does not conflict with a separate ETCD service.
listen-client-urls: http://127.0.0.1:%s
advertise-client-urls: http://127.0.0.1:%s
data-dir: %s
quota-backend-bytes: 4294967296
auto-compaction-mode: revision
auto-compaction-retention: '1000'
"""

DROPIN_TEMPLATE = """# Managed by Ambari for the Milvus 2.6.3 RPM systemd unit.
[Service]
User=milvus
Group=milvus
LimitNOFILE=65536
TimeoutStopSec=300
Environment="MILVUSCONF=/etc/milvus/configs/"
Environment="DEPLOY_MODE=STANDALONE"
Environment="ETCD_DATA_DIR=%s"
Environment="METRICS_PORT=%s"
Environment="PYTHONDONTWRITEBYTECODE=1"
ExecStartPre=+%s %s
"""

SDK_INVENTORY_CODE = """import json
import importlib.metadata as metadata
import pymilvus
names = %r
values = {"pymilvus": pymilvus.__version__}
for name in names:
    try:
        values[name] = metadata.version(name)
    except Exception:
        values[name] = None
print(json.dumps(values, sort_keys=True))
"""


class CheckFailure(Exception):
    def __init__(self, observation):
        self.observation = observation


def sha256_bytes(value):
    return hashlib.sha256(value).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def atomic_file(path, value, user="root", group="root", mode=0o644):
    path = Path(path)
    no_links(path)
    if isinstance(value, str):
        value = value.encode("utf-8")
    account = pwd.getpwnam(user)
    group_id = grp.getgrnam(group).gr_gid
    descriptor, temporary = tempfile.mkstemp(prefix=".ambari-", dir=str(path.parent))
    try:
        with os.fdopen(descriptor, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            os.fchown(stream.fileno(), account.pw_uid, group_id)
            stream.write(value)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, str(path))
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def data_path(value):
    if not isinstance(value, str) or not re.fullmatch(r"/[A-Za-z0-9_./-]+", value):
        raise ValueError("Invalid Milvus data directory")
    if ".." in Path(value).parts:
        raise ValueError("Invalid Milvus data directory")
    if value != "/var/lib/milvus" and not value.startswith("/var/lib/milvus/"):
        raise ValueError("Milvus data directory must be /var/lib/milvus or a subdirectory")
    if value == "/var/lib/milvus/ambari" or value.startswith("/var/lib/milvus/ambari/"):
        raise ValueError("The Milvus data directory must not overlap Ambari management state")
    path = Path(value)
    no_links(path)
    return path


def embedded_etcd_port_value(value):
    port = port_value(value)
    if port < 1024 or port > 65535:
        raise ValueError("Milvus embedded etcd port must be between 1024 and 65535")
    return port


def ipv4_address(value):
    if not isinstance(value, str):
        raise ValueError("An explicit Milvus listen address is required")
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        raise ValueError("Invalid Milvus listen address")
    if address.version != 4:
        raise ValueError("Only an IPv4 Milvus listen address is supported")
    if address.is_unspecified:
        raise ValueError(
            "Milvus 2.6.3 does not accept listen address 0.0.0.0; leave "
            "listen_address empty to resolve the assigned host's IPv4 "
            "address, or set another explicit IPv4 address")
    return value


def resolve_listen_address(host, lookup=None):
    if lookup is None:
        lookup = socket.getaddrinfo
    try:
        records = lookup(host, None, socket.AF_INET, socket.SOCK_STREAM)
    except OSError as error:
        raise ValueError(
            "The assigned Milvus host %s could not be resolved to an IPv4 "
            "address; set listen_address explicitly" % host) from error
    addresses = set()
    for record in records:
        try:
            if record[0] != socket.AF_INET:
                continue
            addresses.add(str(ipaddress.IPv4Address(record[4][0])))
        except (IndexError, TypeError, ValueError):
            continue
    if not addresses:
        raise ValueError(
            "The assigned Milvus host %s did not resolve to an IPv4 address; "
            "set listen_address explicitly" % host)
    if len(addresses) > 1:
        raise ValueError(
            "The assigned Milvus host %s resolves to multiple IPv4 addresses "
            "(%s); set listen_address explicitly"
            % (host, ", ".join(sorted(addresses))))
    return addresses.pop()


def root_password(value):
    if (not isinstance(value, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+=,!-]{11,71}", value)
            or not any(char.isalpha() for char in value)
            or not any(char.isdigit() for char in value)):
        raise ValueError(
            "An explicit Milvus root password of 12 to 72 safe ASCII characters, "
            "including letters and digits, is required")
    if value.lower() in {"milvus", "milvusmilvus", "password1234"}:
        raise ValueError("The Milvus root password must not use a default value")
    return value


def settings(parameters):
    role = parameters.get("component")
    if role not in {"server", "check"}:
        raise ValueError("Unknown Milvus component")
    host = host_value(parameters.get("server_host"))
    assigned = host_value(parameters.get("hostname"))
    if role == "server" and assigned != host:
        raise ValueError("Milvus standalone placement differs from the assigned host")
    grpc_port = port_value(parameters.get("grpc_port"))
    metrics_port = port_value(parameters.get("metrics_port"))
    etcd_port = embedded_etcd_port_value(
        parameters.get("embedded_etcd_port", str(DEFAULT_EMBEDDED_ETCD_PORT)))
    if len({grpc_port, metrics_port, etcd_port}) != 3:
        raise ValueError("Milvus gRPC, metrics and embedded etcd ports must be distinct")
    data = data_path(parameters.get("data_directory"))
    listen_parameter = parameters.get("listen_address")
    if (listen_parameter is None
            or (isinstance(listen_parameter, str) and not listen_parameter.strip())):
        listen = resolve_listen_address(host)
    else:
        listen = ipv4_address(listen_parameter)
    password = root_password(parameters.get("root_password"))
    source = parameters.get("source_url") or RPM_URL
    if not isinstance(source, str) or not source.startswith("https://"):
        raise ValueError("The Milvus RPM source must use HTTPS")
    return {"component": role, "host": host, "grpc_port": grpc_port,
            "metrics_port": metrics_port, "embedded_etcd_port": etcd_port,
            "data_directory": data, "listen_address": listen,
            "root_password": password, "source_url": source}


def configuration_files():
    return {"config_sha256": BASE_CONFIG, "dropin_sha256": DROPIN,
            "glog_sha256": GLOG_CONFIG, "embed_etcd_sha256": EMBED_ETCD_CONFIG}


def current_configuration_digests():
    return {key: sha256_file(path) for key, path in configuration_files().items()}


def configuration_applied():
    try:
        marker = json.loads(MARKER.read_text(encoding="utf-8"))
        current = current_configuration_digests()
    except (OSError, ValueError):
        return False
    if (not isinstance(marker, dict) or marker.get("schema_version") != 1
            or marker.get("service") != "milvus"):
        return False
    for key in current:
        if marker.get(key) != current[key]:
            return False
    return True


def render_configuration(parameters, s):
    try:
        source = content(parameters, "milvus-config", fallback="", xml=False)
    except ConfigurationError:
        raise
    if not isinstance(source, str) or not source.strip():
        raise ConfigurationError("Milvus milvus.yaml content is empty")
    tokens = set(PLACEHOLDER_PATTERN.findall(source))
    unknown = sorted(tokens - SUPPORTED_PLACEHOLDERS)
    if unknown:
        raise ConfigurationError("Unknown Milvus milvus.yaml placeholder: " + unknown[0])
    try:
        template = parse_yaml(source)
    except ImportError:
        raise ConfigurationError("PyYAML is required to validate milvus.yaml; install python3-pyyaml")
    except Exception:
        raise ConfigurationError("Invalid Milvus milvus.yaml content syntax")

    endpoint = "127.0.0.1:%d" % s["embedded_etcd_port"]
    etcd_endpoints = template.get("etcd.endpoints")
    if etcd_endpoints == "127.0.0.1:2379":
        # Accept the 1.0.0.1 content that hard-coded the upstream etcd port.
        source = source.replace("  endpoints: 127.0.0.1:2379",
                                "  endpoints: __MILVUS_ETCD_ENDPOINTS__", 1)
        try:
            template = parse_yaml(source)
        except Exception:
            raise ConfigurationError("Invalid Milvus milvus.yaml content syntax")
    expected = {
        "etcd.use.embed": ("true", None),
        "etcd.data.data.dir": ("__MILVUS_DATA_DIR__/etcd", "data"),
        "etcd.config.path": ("/etc/milvus/configs/embedEtcd.yaml", None),
        "localStorage.path": ("__MILVUS_DATA_DIR__/data/", "data"),
        "mq.type": ("rocksmq", None),
        "rocksmq.path": ("__MILVUS_DATA_DIR__/rdb_data", "data"),
        "proxy.ip": ("__MILVUS_LISTEN_ADDRESS__", "listen"),
        "proxy.port": ("__MILVUS_GRPC_PORT__", "grpc"),
        "log.file.rootPath": ("__MILVUS_DATA_DIR__/logs", "data"),
        "common.storageType": ("local", None),
        "common.security.authorizationEnabled": ("true", None),
        "common.security.defaultRootPassword": ("__MILVUS_ROOT_PASSWORD__", "password"),
        "etcd.endpoints": ("__MILVUS_ETCD_ENDPOINTS__", None),
        "etcd.auth.enabled": ("false", None),
    }
    for name, (value, _) in expected.items():
        if template.get(name) != value:
            raise ConfigurationError(
                "Milvus milvus.yaml must keep the managed value for " + name)

    data = str(s["data_directory"])
    replacements = {
        "__MILVUS_DATA_DIR__": data,
        "__MILVUS_ETCD_ENDPOINTS__": endpoint,
        "__MILVUS_GRPC_PORT__": str(s["grpc_port"]),
        "__MILVUS_LISTEN_ADDRESS__": s["listen_address"],
        "__MILVUS_ROOT_PASSWORD__": s["root_password"],
    }
    rendered = source
    for token, value in sorted(replacements.items(), key=lambda item: -len(item[0])):
        rendered = rendered.replace(token, value)
    try:
        document = parse_yaml(rendered)
    except Exception:
        raise ConfigurationError("Rendered Milvus milvus.yaml is not valid YAML")

    rendered_expected = {
        "etcd.use.embed": "true",
        "etcd.data.data.dir": data + "/etcd",
        "etcd.config.path": "/etc/milvus/configs/embedEtcd.yaml",
        "localStorage.path": data + "/data/",
        "mq.type": "rocksmq",
        "rocksmq.path": data + "/rdb_data",
        "proxy.ip": s["listen_address"],
        "proxy.port": str(s["grpc_port"]),
        "log.file.rootPath": data + "/logs",
        "common.storageType": "local",
        "common.security.authorizationEnabled": "true",
        "common.security.defaultRootPassword": s["root_password"],
        "etcd.endpoints": endpoint,
        "etcd.auth.enabled": "false",
    }
    for name, value in rendered_expected.items():
        if document.get(name) != value:
            raise ConfigurationError("Rendered Milvus milvus.yaml does not match managed value " + name)
    return rendered


def runtime_configuration(parameters, s):
    configuration = render_configuration(parameters, s)
    data = str(s["data_directory"])
    glog = GLOG_TEMPLATE % data
    embed = EMBED_ETCD_TEMPLATE % (s["embedded_etcd_port"], s["embedded_etcd_port"],
                                   data + "/etcd")
    dropin = DROPIN_TEMPLATE % (data + "/etcd", s["metrics_port"],
                                observer_python(), PRESTART)
    values = {
        "schema_version": 1,
        "service": "milvus",
        "software_version": VERSION,
        "config_sha256": sha256_bytes(configuration.encode("utf-8")),
        "dropin_sha256": sha256_bytes(dropin.encode("utf-8")),
        "glog_sha256": sha256_bytes(glog.encode("utf-8")),
        "embed_etcd_sha256": sha256_bytes(embed.encode("utf-8")),
        "grpc_port": s["grpc_port"],
        "metrics_port": s["metrics_port"],
        "embedded_etcd_port": s["embedded_etcd_port"],
        "data_directory": data,
        "listen_address": s["listen_address"],
    }
    return {"configuration": configuration, "glog": glog, "embed": embed,
            "dropin": dropin, "runtime": values,
            "config_sha256": values["config_sha256"]}


def _run(command, timeout=60, env=None):
    return subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=timeout, env=env, check=False, universal_newlines=True)


def _tail(value, maximum=300):
    if not isinstance(value, str):
        return ""
    value = value.strip()
    return value[-maximum:] if len(value) > maximum else value


def _family_environment(remove=()):
    ignored = {"PYTHONPATH", "PYTHONHOME"}
    ignored.update(remove)
    environment = {key: value for key, value in os.environ.items() if key not in ignored}
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    return environment


def sdk_environment():
    environment = _family_environment()
    environment["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    return environment


def check_environment():
    return _family_environment({"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
                                "http_proxy", "https_proxy", "all_proxy", "no_proxy"})


def sdk_python():
    candidates = ["/usr/bin/python3.9", "/usr/bin/python3.10", "/usr/bin/python3.11",
                  "/usr/bin/python3.12", "/usr/bin/python3", "/usr/local/bin/python3.9"]
    for candidate in candidates:
        if not os.path.isfile(candidate):
            continue
        completed = _run([candidate, "-c",
                          "import sys; print('%d.%d' % sys.version_info[:2])"], 15)
        if completed.returncode != 0:
            continue
        version = completed.stdout.strip()
        parts = version.split(".")
        if (len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit()
                and (int(parts[0]), int(parts[1])) >= (3, 9)):
            return candidate, version
    raise ValueError("Python 3.9 or newer is required for the Milvus pymilvus SDK")


def _libstdcxx_version():
    completed = _run(["/usr/bin/rpm", "-q", "--qf", "%{VERSION}-%{RELEASE}",
                      "libstdc++.x86_64"], 30)
    if completed.returncode != 0 or not completed.stdout.strip():
        raise ValueError("libstdc++ is not installed")
    version = completed.stdout.strip().splitlines()[0].strip()
    match = re.match(r"^(\d+)\.(\d+)\.(\d+)", version)
    if not match:
        raise ValueError("Unable to determine the installed libstdc++ version")
    found = tuple(int(part) for part in match.groups())
    if found < (8, 5, 0):
        raise ValueError("Milvus requires libstdc++ 8.5.0 or newer; found " + version)
    return version


def _meminfo_total_kib():
    with Path("/proc/meminfo").open(encoding="utf-8") as stream:
        for line in stream:
            if line.startswith("MemTotal:"):
                fields = line.split()
                if len(fields) >= 2 and fields[1].isdigit():
                    return int(fields[1])
                break
    raise ValueError("Unable to read MemTotal from /proc/meminfo")


def _cpu_flags():
    with Path("/proc/cpuinfo").open(encoding="utf-8") as stream:
        for line in stream:
            if line.startswith("flags") and ":" in line:
                return set(line.split(":", 1)[1].split())
    return set()


def _free_bytes(path):
    candidate = Path(path)
    while not candidate.exists() and candidate != candidate.parent:
        candidate = candidate.parent
    stats = os.statvfs(str(candidate))
    return stats.f_bavail * stats.f_frsize


def prerequisites(parameters, s):
    identity = platform_identity()
    if identity != ("rocky", "8"):
        raise ValueError("Milvus RPM standalone is supported only on Rocky Linux 8")
    if platform.system() != "Linux" or platform.machine() not in {"x86_64", "amd64"}:
        raise ValueError("Milvus RPM standalone requires Linux x86_64")
    if not os.path.isdir("/run/systemd/system") or not os.path.isfile("/bin/systemctl"):
        raise ValueError("Milvus RPM standalone requires a running systemd")
    if not os.path.isfile("/usr/bin/rpm"):
        raise ValueError("The rpm package manager is required")
    try:
        import yaml
    except ImportError:
        raise ValueError("PyYAML is required for milvus.yaml validation; install python3-pyyaml")
    try:
        import dbus
        from gi.repository import GLib
    except ImportError:
        raise ValueError("python3-dbus and python3-gobject-base are required for systemd observations")
    libstdcxx = _libstdcxx_version()
    memory_kib = _meminfo_total_kib()
    if memory_kib < MIN_MEMORY_KIB:
        raise ValueError("Milvus requires at least 8 GiB of memory")
    cores = os.cpu_count() or 0
    if cores < MIN_CPU_CORES:
        raise ValueError("Milvus requires at least four CPU cores")
    flags = _cpu_flags()
    simd = sorted(flags & {"sse4_2", "avx", "avx2", "avx512f"})
    if not simd:
        raise ValueError("Milvus requires an x86_64 CPU with SSE4.2 or AVX support")
    free_disk = _free_bytes(s["data_directory"])
    if free_disk < MIN_FREE_DISK_BYTES:
        raise ValueError("Milvus requires at least 20 GiB of free disk space")
    python, python_version = sdk_python()
    return {
        "os": "rocky-8", "architecture": "x86_64", "systemd": True,
        "libstdcxx": libstdcxx, "cpu_cores": cores,
        "memory_gib": round(memory_kib / (1024.0 * 1024.0), 1),
        "free_disk_gib": round(free_disk / (1024.0 ** 3), 1), "simd": simd,
        "python": {"path": python, "version": python_version},
        "yaml": getattr(yaml, "__version__", "unknown"),
        "dbus": True, "rpm": True,
    }


def rpm_installed():
    completed = _run(["/usr/bin/rpm", "-q", "--qf", "%{NAME}|%{VERSION}|%{RELEASE}|%{ARCH}",
                      "milvus"], 30)
    if completed.returncode != 0:
        if "is not installed" in completed.stdout + completed.stderr:
            return None
        raise RuntimeError("Unable to query the installed Milvus RPM")
    lines = [line for line in completed.stdout.splitlines() if line.strip()]
    if len(lines) != 1:
        raise RuntimeError("Installed Milvus RPM has no unique identity")
    parts = lines[0].split("|")
    if len(parts) != 4 or parts[0] != RPM_NAME:
        raise RuntimeError("Installed Milvus RPM has an unexpected identity")
    return {"name": parts[0], "version": parts[1], "release": parts[2],
            "architecture": parts[3]}


def rpm_file_identity(path):
    completed = _run(["/usr/bin/rpm", "-qp", "--qf",
                      "%{NAME}|%{VERSION}|%{RELEASE}|%{ARCH}", str(path)], 60)
    if completed.returncode != 0:
        raise RuntimeError("Unable to read the downloaded Milvus RPM identity")
    parts = completed.stdout.strip().split("|")
    if len(parts) != 4:
        raise RuntimeError("Downloaded Milvus RPM has an unexpected identity")
    return {"name": parts[0], "version": parts[1], "release": parts[2],
            "architecture": parts[3]}


def verify_binary():
    no_links(BINARY_PATH)
    if not BINARY_PATH.is_file():
        raise ValueError("The Milvus server binary is not installed")
    digest = sha256_file(BINARY_PATH)
    if digest != BINARY_SHA256:
        raise ValueError("The installed Milvus server binary differs from the pinned 2.6.3 digest")
    return digest


def _read_state(path, description):
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise ValueError("Invalid Milvus " + description + " state")
    if not isinstance(value, dict):
        raise ValueError("Invalid Milvus " + description + " state")
    return value


def read_receipt():
    value = _read_state(RECEIPT, "install receipt")
    if value is None:
        return None
    if (value.get("schema_version") != 1 or value.get("name") != RPM_NAME
            or value.get("version") != VERSION or value.get("release") != RELEASE
            or value.get("architecture") != ARCHITECTURE
            or value.get("rpm_sha256") != RPM_SHA256
            or value.get("binary_sha256") != BINARY_SHA256):
        raise ValueError("Milvus install receipt does not match the pinned 2.6.3 package")
    sdk = value.get("sdk")
    if not isinstance(sdk, dict) or sdk.get("pymilvus") != SDK_PACKAGES["pymilvus"]:
        raise ValueError("Milvus install receipt has no matching pymilvus identity")
    if sdk.get("pip") != PIP_VERSION:
        raise ValueError("Milvus install receipt has no matching pip identity")
    for name, version in SDK_PACKAGES.items():
        if sdk.get(name) != version:
            raise ValueError("Milvus install receipt has no matching SDK dependency: " + name)
    return value


def read_install_state():
    value = _read_state(INSTALL_STATE, "install")
    if value is None:
        return None
    if (value.get("schema_version") != 1 or value.get("name") != RPM_NAME
            or value.get("version") != VERSION or value.get("rpm_sha256") != RPM_SHA256):
        raise ValueError("Milvus install state does not match the pinned 2.6.3 package")
    return value


def sdk_venv_python():
    python = VENV / "bin" / "python"
    if not python.is_file():
        raise ValueError("The managed pymilvus SDK virtual environment is not installed")
    return python


def sdk_version():
    python = sdk_venv_python()
    completed = _run([str(python), "-c", "import pymilvus; print(pymilvus.__version__)"],
                     120, check_environment())
    if completed.returncode != 0:
        raise ValueError("The managed pymilvus SDK is not importable")
    version = completed.stdout.strip()
    if version != SDK_PACKAGES["pymilvus"]:
        raise ValueError("The managed pymilvus SDK version differs from 2.6.3")
    return version


def sdk_inventory():
    python = sdk_venv_python()
    names = sorted([name for name in SDK_PACKAGES if name != "pymilvus"] + ["pip"])
    code = SDK_INVENTORY_CODE % (names,)
    completed = _run([str(python), "-c", code], 300, sdk_environment())
    if completed.returncode != 0:
        return None
    try:
        values = json.loads(completed.stdout.strip())
    except ValueError:
        return None
    if not isinstance(values, dict):
        return None
    return values


def inventory_matches(values):
    if not isinstance(values, dict):
        return False
    if values.get("pymilvus") != SDK_PACKAGES["pymilvus"] or values.get("pip") != PIP_VERSION:
        return False
    for name, version in SDK_PACKAGES.items():
        if name == "pymilvus":
            continue
        if values.get(name) != version:
            return False
    return True


def installed():
    rpm = rpm_installed()
    if rpm is None:
        raise ValueError("The Milvus 2.6.3-1 RPM is not installed")
    if (rpm["version"], rpm["release"], rpm["architecture"]) != (VERSION, RELEASE, ARCHITECTURE):
        raise ValueError("The installed Milvus RPM differs from 2.6.3-1 x86_64")
    receipt = read_receipt()
    if receipt is None:
        raise ValueError("Milvus is installed without an Ambari management receipt; refusing to manage it")
    digest = verify_binary()
    version = sdk_version()
    return {"rpm": rpm, "rpm_sha256": receipt["rpm_sha256"], "rpm_url": receipt.get("rpm_url", RPM_URL),
            "binary_sha256": digest, "sdk": receipt["sdk"], "sdk_version": version,
            "installed_at": receipt.get("installed_at"), "systemd_unit": UNIT}


def listening_ports():
    ports = set()
    for name in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(name, encoding="utf-8") as stream:
                next(stream, None)
                for line in stream:
                    fields = line.split()
                    if len(fields) < 4 or fields[3] != "0A":
                        continue
                    try:
                        ports.add(int(fields[1].rsplit(":", 1)[-1], 16))
                    except ValueError:
                        continue
        except OSError:
            continue
    return ports


def require_ports_free(ports):
    busy = sorted(set(ports) & listening_ports())
    if busy:
        raise ValueError("Required Milvus port is already in use: " +
                         ", ".join(str(port) for port in busy))


def _foreign_paths():
    paths = ["/etc/milvus", "/usr/bin/milvus", "/usr/lib/milvus",
             "/etc/ld.so.conf.d/milvus.conf", "/usr/lib/systemd/system/milvus.service"]
    return [path for path in paths if os.path.lexists(path)]


HOME_SKELETON = {".bash_logout", ".bash_profile", ".bashrc", ".bash_history", ".profile"}


def _data_entries():
    try:
        entries = os.listdir(str(DATA_ROOT))
    except FileNotFoundError:
        return []
    return sorted(entry for entry in entries if entry not in HOME_SKELETON)


def _ensure_directory(path, user, group, mode):
    directory(path, user, mode)
    account = pwd.getpwnam(user)
    group_id = grp.getgrnam(group).gr_gid
    os.chown(str(path), account.pw_uid, group_id)


def ensure_management_directories():
    _ensure_directory(Path("/var/lib/ambari-mpacks"), "root", "root", 0o755)
    _ensure_directory(STATE_DIR, "root", "root", 0o700)
    _ensure_directory(Path("/var/cache/ambari-mpacks"), "root", "root", 0o755)
    _ensure_directory(CACHE_DIR, "root", "root", 0o755)
    _ensure_directory(Path("/opt/ambari-mpacks"), "root", "root", 0o755)
    _ensure_directory(OPT_ROOT, "root", "root", 0o755)
    _ensure_directory(VENV_PARENT, "root", "root", 0o755)


def ensure_directories(s):
    ensure_management_directories()
    _ensure_directory(STATE, "root", "root", 0o755)
    _ensure_directory(CONFIG_ROOT, "root", "root", 0o755)
    _ensure_directory(DROPIN.parent, "root", "root", 0o755)
    _ensure_directory(s["data_directory"], "milvus", "milvus", 0o750)
    for name in ("etcd", "data", "rdb_data", "logs"):
        _ensure_directory(s["data_directory"] / name, "milvus", "milvus", 0o750)


def ensure_sdk():
    python, version = sdk_python()
    ensure_management_directories()
    if VENV.exists() or VENV.is_symlink():
        no_links(VENV)
        if not VENV.is_dir():
            raise ValueError("The Milvus SDK virtual environment path is not a directory")
        values = sdk_inventory()
        if inventory_matches(values):
            return values
        shutil.rmtree(str(VENV))
    completed = _run([python, "-m", "venv", str(VENV)], 300, sdk_environment())
    if completed.returncode != 0:
        raise RuntimeError("Unable to create the Milvus SDK virtual environment")
    venv_python = str(VENV / "bin" / "python")
    completed = _run([venv_python, "-m", "pip", "install", "--disable-pip-version-check",
                      "--no-input", "--only-binary=:all:", "--no-deps",
                      "pip==" + PIP_VERSION], 600, sdk_environment())
    if completed.returncode != 0:
        raise RuntimeError("Unable to install the pinned pip " + PIP_VERSION)
    requirements = [name + "==" + version for name, version in sorted(SDK_PACKAGES.items())]
    completed = _run([venv_python, "-m", "pip", "install", "--disable-pip-version-check",
                      "--no-input", "--only-binary=:all:", "--no-cache-dir"] + requirements,
                     1800, sdk_environment())
    if completed.returncode != 0:
        raise RuntimeError("Unable to install the pinned pymilvus 2.6.3 SDK")
    values = sdk_inventory()
    if not inventory_matches(values):
        raise RuntimeError("The installed pymilvus SDK does not match the pinned dependency set")
    return values


def _receipt_from(rpm, sdk, installed_at):
    return {
        "schema_version": 1, "name": RPM_NAME, "version": VERSION, "release": RELEASE,
        "architecture": ARCHITECTURE, "rpm_url": RPM_URL, "rpm_sha256": RPM_SHA256,
        "rpm_size": RPM_SIZE, "binary_path": str(BINARY_PATH),
        "binary_sha256": BINARY_SHA256, "systemd_unit": UNIT, "sdk": sdk,
        "installed_at": installed_at,
    }


def install(parameters, s):
    if s["component"] != "server":
        raise ValueError("Only the Milvus server can install the software")
    prereqs = prerequisites(parameters, s)
    rpm = rpm_installed()
    receipt = read_receipt()
    state = read_install_state()
    if rpm is not None:
        if (rpm["version"], rpm["release"], rpm["architecture"]) != (VERSION, RELEASE, ARCHITECTURE):
            raise ValueError("Another milvus RPM is installed; refusing to replace it")
        if receipt is None and state is None:
            raise ValueError("An unmanaged Milvus RPM is installed; refusing to take it over")
        if receipt is None and _data_entries():
            raise ValueError("An unmanaged Milvus data directory exists; refusing to take it over")
        verify_binary()
    else:
        if state is None:
            existing = _foreign_paths()
            if existing:
                raise ValueError("Unmanaged Milvus files exist and were not created by this pack: " +
                                 ", ".join(existing))
            if receipt is None and _data_entries():
                raise ValueError("An unmanaged Milvus data directory exists; refusing to take it over")
        elif _data_entries():
            raise ValueError("An unmanaged Milvus data directory exists; refusing to take it over")
        require_ports_free([s["grpc_port"], s["metrics_port"], s["embedded_etcd_port"]])
        ensure_management_directories()
        if state is None:
            atomic_file(INSTALL_STATE, json.dumps({
                "schema_version": 1, "name": RPM_NAME, "version": VERSION,
                "rpm_sha256": RPM_SHA256, "stage": "installing"}, sort_keys=True),
                "root", "root", 0o600)
    if rpm is None:
        ensure_management_directories()
        if CACHE.exists() or CACHE.is_symlink():
            no_links(CACHE)
            if not CACHE.is_file() or sha256_file(CACHE) != RPM_SHA256:
                raise ValueError("Cached Milvus RPM differs from the pinned SHA-256")
        else:
            with tempfile.TemporaryDirectory(prefix=".rpm-", dir=str(CACHE_DIR)) as work:
                downloaded = Path(work) / RPM_FILENAME
                download(s["source_url"], downloaded, RPM_SHA256,
                         algorithm="sha256", maximum=RPM_MAXIMUM)
                os.chmod(str(downloaded), 0o644)
                os.replace(str(downloaded), str(CACHE))
        identity = rpm_file_identity(CACHE)
        if identity != {"name": RPM_NAME, "version": VERSION, "release": RELEASE,
                        "architecture": ARCHITECTURE}:
            raise ValueError("Downloaded Milvus RPM is not milvus 2.6.3-1 x86_64")
        completed = _run(["/usr/bin/rpm", "-ivh", str(CACHE)], 900)
        if completed.returncode != 0:
            raise RuntimeError("Milvus RPM installation failed: " + _tail(completed.stderr, 300))
        rpm = rpm_installed()
        if rpm is None or (rpm["version"], rpm["release"], rpm["architecture"]) != (
                VERSION, RELEASE, ARCHITECTURE):
            raise RuntimeError("Milvus RPM installation did not produce the pinned identity")
        verify_binary()
    sdk = ensure_sdk()
    now = datetime.datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
    installed_at = receipt.get("installed_at") if receipt else now
    new_receipt = _receipt_from(rpm, sdk, installed_at)
    if receipt is None or receipt != new_receipt:
        atomic_file(RECEIPT, json.dumps(new_receipt, sort_keys=True), "root", "root", 0o600)
    if INSTALL_STATE.exists() or INSTALL_STATE.is_symlink():
        no_links(INSTALL_STATE)
        if INSTALL_STATE.is_file():
            INSTALL_STATE.unlink()
        else:
            raise ValueError("Milvus install state path is not a file")
    return {"rpm": rpm, "rpm_url": RPM_URL, "rpm_sha256": RPM_SHA256, "rpm_size": RPM_SIZE,
            "binary_path": str(BINARY_PATH), "binary_sha256": BINARY_SHA256,
            "sdk": sdk, "installed_at": installed_at, "prerequisites": prereqs}


def _source_file(name):
    return Path(__file__).with_name(name).read_text(encoding="utf-8")


def configure(parameters, s):
    if s["component"] != "server":
        raise ValueError("Only the Milvus server can configure the service")
    installed()
    prepared = runtime_configuration(parameters, s)
    try:
        pwd.getpwnam("milvus")
    except KeyError:
        raise ValueError("The milvus service account is required")
    ensure_directories(s)
    atomic_file(PRESTART, _source_file("prestart.py"), "root", "root", 0o644)
    atomic_file(CHECK_SCRIPT, _source_file("milvus_check.py"), "root", "root", 0o644)
    atomic_file(DROPIN, prepared["dropin"], "root", "root", 0o644)
    atomic_file(GLOG_CONFIG, prepared["glog"], "root", "milvus", 0o644)
    atomic_file(EMBED_ETCD_CONFIG, prepared["embed"], "root", "milvus", 0o644)
    atomic_file(RUNTIME, json.dumps(prepared["runtime"], sort_keys=True), "root", "root", 0o600)
    atomic_file(BASE_CONFIG, prepared["configuration"], "root", "milvus", 0o640)
    reload_units()
    return {"host": s["host"], "grpc_port": s["grpc_port"],
            "metrics_port": s["metrics_port"],
            "embedded_etcd_port": s["embedded_etcd_port"],
            "data_directory": str(s["data_directory"]), "listen_address": s["listen_address"],
            "configuration_sha256": prepared["config_sha256"],
            "configuration_applied": configuration_applied(),
            "systemd_unit": UNIT}


def health(host, port):
    url = "http://%s:%d/healthz" % (host, port)
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(url, timeout=10) as response:
            if response.getcode() != 200:
                raise RuntimeError("HTTP status " + str(response.getcode()))
    except Exception as error:
        raise CheckFailure({"stage": "health", "host": host, "port": port,
                            "path": "/healthz", "error_type": type(error).__name__,
                            "configuration_error": "Milvus health check failed on %s:%d/healthz" %
                                                   (host, port)})
    return True


def _healthy(host, port):
    try:
        health(host, port)
        return True
    except CheckFailure:
        return False


def check_embedded_etcd(port):
    try:
        connection = socket.create_connection(("127.0.0.1", port), 5)
        connection.close()
    except OSError as error:
        raise CheckFailure({"stage": "dependency", "dependency": "embedded-etcd",
                            "host": "127.0.0.1", "port": port,
                            "error_type": type(error).__name__,
                            "configuration_error": "Milvus embedded etcd is not reachable on 127.0.0.1:%d" %
                                                   port})
    return True


def stop_unit():
    completed = _run(["/bin/systemctl", "stop", UNIT], 300)
    if completed.returncode != 0:
        raise RuntimeError("Milvus systemd stop failed: " + _tail(completed.stderr, 300))
    state = unit_observation(UNIT, None)
    if state.get("active_state") != "inactive":
        raise RuntimeError("Milvus systemd unit is not inactive after stop")
    return state


def require_configured(parameters, s):
    values = _read_state(RUNTIME, "runtime configuration")
    if values is None:
        raise ValueError("Milvus has not been configured")
    expected = runtime_configuration(parameters, s)["runtime"]
    for key in ("config_sha256", "dropin_sha256", "glog_sha256", "embed_etcd_sha256"):
        if values.get(key) != expected.get(key):
            raise ValueError("Milvus configuration has not been applied; run configure")
    actual = current_configuration_digests()
    for key in ("config_sha256", "dropin_sha256", "glog_sha256", "embed_etcd_sha256"):
        if values.get(key) != actual[key]:
            raise ValueError("Milvus on-disk configuration differs from the applied configuration")


def wait_ready(host, port, seconds=300):
    deadline = time.monotonic() + seconds
    last_error = None
    while time.monotonic() <= deadline:
        if configuration_applied():
            try:
                health(host, port)
                return True
            except CheckFailure as error:
                last_error = error
        time.sleep(1)
    details = {"stage": "start", "host": host, "port": port,
               "configuration_error": "Milvus did not become ready after start on %s:%d" % (host, port)}
    if last_error is not None:
        details["health_error"] = last_error.observation.get("configuration_error")
    try:
        state = unit_observation(UNIT, None)
        details["systemd"] = state
        if state.get("active_state") != "active":
            details["configuration_error"] = "Milvus unit is not active after start; inspect the service journal"
    except Exception:
        pass
    raise CheckFailure(details)


def start(parameters, s):
    if s["component"] != "server":
        raise ValueError("Only the Milvus server can start the service")
    installed()
    require_configured(parameters, s)
    current = unit_observation(UNIT, None)
    if current.get("active_state") == "active":
        if configuration_applied() and _healthy(s["host"], s["metrics_port"]):
            return {"systemd": current, "configuration_applied": True, "health": True}
        stop_unit()
    require_ports_free([s["grpc_port"], s["metrics_port"], s["embedded_etcd_port"]])
    try:
        observed = unit_observation(UNIT, "start")
    except Exception as error:
        state = None
        try:
            state = unit_observation(UNIT, None)
        except Exception:
            pass
        raise CheckFailure({"stage": "start", "host": s["host"], "port": s["metrics_port"],
                            "configuration_error": "Milvus systemd start did not complete",
                            "error_type": type(error).__name__, "systemd": state})
    wait_ready(s["host"], s["metrics_port"])
    return {"systemd": observed, "configuration_applied": True, "health": True}


def stop(parameters, s):
    if s["component"] != "server":
        raise ValueError("Only the Milvus server can stop the service")
    return {"systemd": stop_unit(), "data_directory": str(s["data_directory"])}


def status(s):
    if s["component"] != "server":
        raise ValueError("Only the Milvus server has a running status")
    observed = unit_observation(UNIT, None)
    if observed.get("active_state") != "active":
        raise RuntimeError("Milvus is not active")
    return {"systemd": observed}


def _check_configuration(request, s):
    expected = runtime_configuration(request["parameters"], s)["runtime"]
    values = _read_state(RUNTIME, "runtime configuration")
    if values is None:
        raise CheckFailure({"stage": "configuration", "host": s["host"],
                            "configuration_error": "Milvus runtime configuration is not installed"})
    for key in ("config_sha256", "dropin_sha256", "glog_sha256", "embed_etcd_sha256"):
        if values.get(key) != expected.get(key):
            raise CheckFailure({"stage": "configuration", "host": s["host"],
                                "configuration_error": "Milvus has saved configuration that has not been applied; run configure"})
    try:
        actual = current_configuration_digests()
    except OSError:
        raise CheckFailure({"stage": "configuration", "host": s["host"],
                            "configuration_error": "Milvus configuration files are missing"})
    for key in ("config_sha256", "dropin_sha256", "glog_sha256", "embed_etcd_sha256"):
        if values.get(key) != actual[key]:
            raise CheckFailure({"stage": "configuration", "host": s["host"],
                                "configuration_error": "Milvus on-disk configuration differs from the applied configuration"})
    if not configuration_applied():
        raise CheckFailure({"stage": "configuration", "host": s["host"],
                            "configuration_error": "Milvus has not loaded the saved configuration; restart the service"})
    return values


def _validate_sdk_result(request, observed):
    if not isinstance(observed, dict):
        raise ValueError("Milvus SDK observation must be an object")
    collection = "ambari_mpack_milvus_" + uuid.UUID(request["execution_id"]).hex
    if (observed.get("schema_version") != 1
            or observed.get("execution_id") != request["execution_id"]
            or observed.get("collection") != collection):
        raise ValueError("Milvus SDK observation has no matching execution identity")
    if observed.get("outcome") == "APPLIED":
        version = observed.get("server_version")
        normalized = version[1:] if isinstance(version, str) and version.startswith("v") else version
        if not isinstance(normalized, str) or not re.match(r"^2\.6\.3([-+].*)?$", normalized):
            raise CheckFailure({"stage": "version", "host": request["parameters"].get("server_host"),
                                "server_version": version,
                                "configuration_error": "Milvus server version differs from 2.6.3"})
        if observed.get("sdk_version") != SDK_PACKAGES["pymilvus"]:
            raise ValueError("Milvus SDK version differs from pymilvus 2.6.3")
        if (observed.get("inserted") != 2 or observed.get("search_id") != 1
                or observed.get("query_count") != 2 or observed.get("cleanup") is not True
                or observed.get("stage") != "verified"):
            raise ValueError("Milvus SDK observation is incomplete")
    return observed


def run_sdk_check(request, s):
    if not CHECK_SCRIPT.is_file():
        raise ValueError("The Milvus SDK check script is not installed")
    python = sdk_venv_python()
    with tempfile.TemporaryDirectory(prefix=".check-", dir=str(STATE_DIR)) as work:
        source = Path(work) / "request.json"
        destination = Path(work) / "result.json"
        payload = {"schema_version": 1, "execution_id": request["execution_id"],
                   "root_user": "root", "root_password": s["root_password"],
                   "host": s["host"], "port": s["grpc_port"]}
        atomic_file(source, json.dumps(payload), "root", "root", 0o600)
        completed = subprocess.run([str(python), str(CHECK_SCRIPT), str(source), str(destination)],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   timeout=180, check=False, env=check_environment())
        if not destination.is_file() or destination.stat().st_size > 65536:
            raise RuntimeError("Milvus SDK check has no bounded result")
        try:
            observed = json.loads(destination.read_text(encoding="utf-8"))
        except ValueError:
            raise RuntimeError("Milvus SDK check result is not valid JSON")
        observed = _validate_sdk_result(request, observed)
    if completed.returncode != 0 or observed.get("outcome") != "APPLIED":
        failure = {"stage": observed.get("stage", "client"), "host": s["host"],
                   "cleanup": observed.get("cleanup"),
                   "configuration_error": "Milvus SDK service check failed at stage " +
                                          str(observed.get("stage", "client"))}
        if observed.get("error_type"):
            failure["error_type"] = observed.get("error_type")
        if observed.get("error"):
            detail = str(observed.get("error"))
            if s.get("root_password"):
                detail = detail.replace(s["root_password"], "***")
            failure["detail"] = detail[:300]
        raise CheckFailure(failure)
    return observed


def check(request, s):
    installed()
    configuration = _check_configuration(request, s)
    observed = unit_observation(UNIT, None)
    if observed.get("active_state") != "active":
        raise CheckFailure({"stage": "systemd", "host": s["host"],
                            "systemd": observed,
                            "configuration_error": "Milvus systemd unit is not active"})
    check_embedded_etcd(s["embedded_etcd_port"])
    health(s["host"], s["metrics_port"])
    sdk = run_sdk_check(request, s)
    return {"host": s["host"], "grpc_port": s["grpc_port"],
            "metrics_port": s["metrics_port"],
            "embedded_etcd_port": s["embedded_etcd_port"],
            "server_version": sdk.get("server_version"),
            "sdk_version": sdk.get("sdk_version"), "collection": sdk.get("collection"),
            "inserted": sdk.get("inserted"), "search_id": sdk.get("search_id"),
            "query_count": sdk.get("query_count"), "cleanup": sdk.get("cleanup"),
            "configuration_sha256": configuration["config_sha256"],
            "configuration_applied": True}


def execute(request):
    parameters = request["parameters"]
    action = request["action"]
    s = settings(parameters)
    role = s["component"]
    if action == "install":
        if role != "server":
            raise ValueError("Only the Milvus server can install the software")
        return {"software": install(parameters, s)}
    if action == "configure":
        if role != "server":
            raise ValueError("Only the Milvus server can configure the service")
        return {"configuration": configure(parameters, s)}
    if action == "version":
        if role not in {"server", "check"}:
            raise ValueError("Unknown Milvus component")
        configured = RUNTIME.is_file() and BASE_CONFIG.is_file()
        return {"software": installed(),
                "configuration": {"configured": configured, "applied": configuration_applied()}}
    if action == "start":
        if role != "server":
            raise ValueError("Only the Milvus server can start the service")
        return {"systemd": start(parameters, s)}
    if action == "stop":
        if role != "server":
            raise ValueError("Only the Milvus server can stop the service")
        return {"systemd": stop(parameters, s)}
    if action == "status":
        if role != "server":
            raise ValueError("Only the Milvus server has a running status")
        return {"systemd": status(s)}
    if action == "check":
        return {"milvus": check(request, s)}
    raise ValueError("Unsupported Milvus action")


def describe(error, secret=None):
    if isinstance(error, CheckFailure):
        observation = dict(error.observation)
    else:
        observation = {"error_type": type(error).__name__}
        message = str(error).strip()
        if message:
            observation["configuration_error"] = message[:512]
    if "configuration_error" not in observation:
        text = str(error).strip()
        if text:
            observation["configuration_error"] = text[:512]
        elif observation.get("stage"):
            observation["configuration_error"] = "Milvus operation failed at stage " + str(observation["stage"])
        else:
            observation["configuration_error"] = "Milvus operation failed"
    if secret:
        for key, value in list(observation.items()):
            if isinstance(value, str):
                observation[key] = value.replace(secret, "***")
    return observation


def main():
    import sys
    request = validate_request(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    secret = request.get("parameters", {}).get("root_password")
    try:
        observed = execute(request)
        value = result(request, "APPLIED", observed)
    except Exception as error:
        value = result(request, "UNRESOLVED", describe(error, secret))
        atomic_json(sys.argv[2], value)
        raise SystemExit(1)
    atomic_json(sys.argv[2], value)


if __name__ == "__main__":
    main()

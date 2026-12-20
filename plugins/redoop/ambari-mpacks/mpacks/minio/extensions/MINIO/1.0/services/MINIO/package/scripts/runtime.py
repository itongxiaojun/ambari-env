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
import os
import pwd
import re
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from managed_runtime import (directory, host_value, no_links, owned_file, path_value,
                             port_value, reload_units, result, unit)
from observations import atomic_json, unit_observation, validate_request
from verified_archive import digest_file, verify_install
from minio_archive import install_archive

VERSION = "RELEASE.2021-04-22T15-44-28Z"
COMMIT = "a7acfa6158ea53c7a38f2034d85fbb8c8111e08a"
SOURCE_URL = "https://codeload.github.com/minio/minio/tar.gz/" + VERSION
PREFIX = "minio-" + VERSION
SOURCE_SHA512 = "3aed9c831e22891af85ea1bb4d902a4e2267f95fa2517e386d027a0c5b9bb380aa2aaed468f17d5940229d3e341cac19281de84212c2471ac0ff28cf01df16d3"
MINIO_SHA256 = "64e5fff2ca4109ae0a8006f79c0d77fcec34cf1c5d8950d2b0ae7b500f126da9"
CHECK_SHA256 = "16e4b95299ef34091c606160a39887ccbaea8d80251dccb2e7026d030cd450b2"

GO_VERSION = "1.16.15"
GO_URL = "https://dl.google.com/go/go1.16.15.linux-amd64.tar.gz"
GO_SHA512 = "4b034e9ded3b2f67e271d07185e697854f4c22018f26312b9118443331b585f0576c2655de899e7c66082218bc00810ba52f7f45832103e7da9320056b4d6e47"
GO_BIN_SHA256 = "6b9e41b11bf79b9d8f46df7671dd97e30e87276c48625b09e290b52b80bf02d4"
GO_PREFIX = "go"
SOURCE_REQUIRED = ["go.mod", "go.sum", "main.go", "cmd/build-constants.go", "cmd/server-main.go"]
GO_REQUIRED = ["bin/go", "VERSION", "src/runtime/runtime.go", "src/cmd/go/main.go"]

HOME = Path("/opt/ambari-mpacks/minio") / VERSION
GO_HOME = Path("/opt/ambari-mpacks/go") / GO_VERSION
CONF = Path("/etc/minio/ambari")
DATA = Path("/var/lib/minio")
GO_CACHE = Path("/var/cache/ambari-mpacks/minio-go")
RUNTIME = CONF / "runtime.json"
MARKER = CONF / "started.json"
MANIFEST = CONF / "layout.json"
UNIT = "ambari-minio.service"

MIN_MULTI_NODE_HOSTS = 4
MAX_HOSTS = 64
MAX_DIRECTORIES = 64
MIN_ERASURE_SET_DRIVES = 4
MAX_ERASURE_SET_DRIVES = 16
CHECK_SCHEMA_VERSION = 2

RESERVED_ENVIRONMENT = {
    "MINIO_ROOT_USER", "MINIO_ROOT_PASSWORD",
    "MINIO_ROOT_USER_FILE", "MINIO_ROOT_PASSWORD_FILE",
    "MINIO_ACCESS_KEY", "MINIO_SECRET_KEY",
    "MINIO_ACCESS_KEY_FILE", "MINIO_SECRET_KEY_FILE",
    "MINIO_ADDRESS", "MINIO_CONSOLE_ADDRESS", "MINIO_VOLUMES",
    "MINIO_CONFIG_ENV_FILE", "MINIO_OPTS",
}

_DRIVE_STATES = {"ok", "online"}


class CheckFailure(Exception):
    def __init__(self, observation):
        self.observation = observation


class BuildFailure(CheckFailure):
    pass


def _server_hosts(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("An explicit service hostname list is required")
    parts = [part.strip() for part in value.split(",")]
    if not parts or any(not part for part in parts) or len(parts) > MAX_HOSTS:
        raise ValueError("Invalid MinIO server hostname list")
    hosts = []
    for part in parts:
        host = host_value(part)
        if host in hosts:
            raise ValueError("Duplicate MinIO server host")
        hosts.append(host)
    hosts.sort()
    if len(hosts) > 1 and len(hosts) < MIN_MULTI_NODE_HOSTS:
        raise ValueError("MinIO multi-node deployment requires at least four MINIO_SERVER hosts")
    return tuple(hosts)


def _data_directories(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("At least one MinIO data directory is required")
    entries = [entry for entry in re.split(r"[,\s]+", value.strip()) if entry]
    if not entries or len(entries) > MAX_DIRECTORIES:
        raise ValueError("Invalid MinIO data directory list")
    directories = []
    for entry in entries:
        directory_path = path_value(entry, ("/var/lib/minio/",))
        if directory_path == Path("/var/lib/minio"):
            raise ValueError("MinIO data directory must be below /var/lib/minio/")
        if any(directory_path == other or directory_path in other.parents or other in directory_path.parents
               for other in directories):
            raise ValueError("MinIO data directories must not be equal or nested")
        directories.append(directory_path)
    return tuple(directories)


def _erasure_layout(host_count, directory_count):
    if host_count == 1 and directory_count == 1:
        return {"mode": "fs", "set_size": 0, "sets": 0}
    total = host_count * directory_count
    best = None
    for per_node in range(1, directory_count + 1):
        if directory_count % per_node:
            continue
        set_size = host_count * per_node
        if set_size < MIN_ERASURE_SET_DRIVES or set_size > MAX_ERASURE_SET_DRIVES:
            continue
        if total % set_size:
            continue
        if best is None or set_size > best:
            best = set_size
    if best is None:
        raise ValueError("MinIO topology cannot form 4 to 16 drive erasure sets with uniform host distribution")
    return {"mode": "xl", "set_size": best, "sets": total // best}


def _volumes(hosts, directories, api_port):
    if len(hosts) == 1:
        return tuple(str(directory_path) for directory_path in directories)
    return tuple("http://%s:%d%s" % (host, api_port, directory_path)
                 for host in hosts for directory_path in directories)


def settings(parameters):
    role = parameters["component"]
    if role not in {"server", "check"}:
        raise ValueError("Unknown MinIO component")
    hosts = _server_hosts(parameters["server_host"])
    local = host_value(parameters["hostname"])
    if role == "server" and local not in hosts:
        raise ValueError("MinIO server placement differs from the assigned hosts")
    api = port_value(parameters["api_port"])
    directories = _data_directories(parameters["data_directory"])
    layout = _erasure_layout(len(hosts), len(directories))
    user, password = parameters["root_user"], parameters["root_password"]
    if not isinstance(user, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{2,31}", user):
        raise ValueError("An explicit MinIO root user is required")
    if not isinstance(password, str) or len(password) < 12 or len(password) > 1024 or "\x00" in password:
        raise ValueError("An explicit MinIO root password of at least twelve characters is required")
    return {"role": role, "hosts": hosts, "host": local, "node_count": len(hosts),
            "api_port": api, "directories": directories, "layout": layout,
            "volumes": _volumes(hosts, directories, api),
            "root_user": user, "root_password": password}


def _topology_digest(hosts, directories, api_port):
    identity = json.dumps({"hosts": list(hosts),
                           "data_directories": [str(path) for path in directories],
                           "api_port": api_port}, sort_keys=True).encode("utf-8")
    return hashlib.sha256(identity).hexdigest()


def _volume_digest(volumes):
    return hashlib.sha256("\n".join(volumes).encode("utf-8")).hexdigest()


def runtime_configuration(parameters):
    from native_config import environment
    selected = settings(parameters)
    extra = environment(parameters, "minio-environment")
    for key in extra:
        if not key.startswith("MINIO_") or key in RESERVED_ENVIRONMENT or key.endswith("_FILE"):
            raise ValueError("MinIO environment variable is managed by Basic Settings: " + key)
    runtime = {"schema_version": 2, "binary": str(HOME / "bin/minio"),
               "hosts": list(selected["hosts"]), "host": selected["host"],
               "api_port": selected["api_port"],
               "data_directories": [str(path) for path in selected["directories"]],
               "volumes": list(selected["volumes"]), "layout": selected["layout"],
               "root_user": selected["root_user"], "root_password": selected["root_password"],
               "environment": extra}
    return selected, runtime, extra


def configuration_sha256():
    return hashlib.sha256(RUNTIME.read_bytes()).hexdigest()


def configuration_applied():
    try:
        marker = json.loads(MARKER.read_text(encoding="utf-8"))
        current = configuration_sha256()
    except (OSError, ValueError):
        return False
    digest = marker.get("runtime_sha256") if isinstance(marker, dict) else None
    return (isinstance(marker, dict) and type(marker.get("schema_version")) is int
            and marker.get("schema_version") == 1 and isinstance(digest, str)
            and re.fullmatch(r"[0-9a-f]{64}", digest) is not None and digest == current)


def go_environment():
    ignored = {"PYTHONPATH", "PYTHONHOME", "GOFLAGS", "GOTOOLCHAIN", "GOPROXY", "GOSUMDB",
               "GOOS", "GOARCH", "CGO_ENABLED", "GO111MODULE", "GOROOT", "GOBIN", "GOENV",
               "GOCACHE", "GOMODCACHE", "GOPATH"}
    environment = {key: value for key, value in os.environ.items() if key not in ignored}
    environment.update(GO111MODULE="on", CGO_ENABLED="0", GOOS="linux", GOARCH="amd64",
                       GOPROXY="https://proxy.golang.org,direct", GOSUMDB="sum.golang.org",
                       GOENV="off", GOCACHE=str(GO_CACHE / "build"),
                       GOMODCACHE=str(GO_CACHE / "modules"), GOPATH=str(GO_CACHE / "path"))
    return environment


def no_proxy_environment():
    ignored = {"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
               "http_proxy", "https_proxy", "all_proxy", "no_proxy",
               "PYTHONPATH", "PYTHONHOME"}
    return {key: value for key, value in os.environ.items() if key not in ignored}


def prepare_caches():
    for path in (GO_CACHE, GO_CACHE / "build", GO_CACHE / "modules", GO_CACHE / "path"):
        directory(path, "root", 0o700)


def go_toolchain():
    installed = install_archive("go", GO_VERSION, GO_URL, GO_SHA512, GO_PREFIX, GO_REQUIRED,
                                maximum_archive=256 * 1024 ** 2,
                                maximum_expanded=2 * 1024 ** 3)
    executable = GO_HOME / "bin" / "go"
    no_links(executable)
    if not executable.is_file() or digest_file(executable, "sha256") != GO_BIN_SHA256:
        raise ValueError("Go 1.16.15 toolchain differs from its pinned binary")
    completed = subprocess.run([str(executable), "version"], stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, timeout=30, check=False,
                               universal_newlines=True, env=go_environment())
    if completed.returncode != 0 or (completed.stdout or "").strip() != "go version go1.16.15 linux/amd64":
        raise ValueError("Go toolchain version does not match go1.16.15 linux/amd64")
    return {"version": GO_VERSION, "archive_sha512": GO_SHA512,
            "binary_sha256": GO_BIN_SHA256, "install": installed}


def installed_version():
    binary = HOME / "bin" / "minio"
    no_links(binary)
    completed = subprocess.run([str(binary), "--version"], stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, timeout=30, check=False,
                               universal_newlines=True)
    if completed.returncode != 0 or (completed.stdout or "").strip() != "minio version " + VERSION:
        raise ValueError("MinIO binary does not report the pinned release " + VERSION)
    return VERSION


def built():
    source = verify_install(HOME, "minio", VERSION, SOURCE_SHA512, SOURCE_REQUIRED)
    for name, expected in (("minio", MINIO_SHA256), ("check-s3", CHECK_SHA256)):
        path = HOME / "bin" / name
        no_links(path)
        if not path.is_file() or digest_file(path, "sha256") != expected:
            raise ValueError("MinIO compiled binary differs from its pinned source build")
    version = installed_version()
    return {"source_commit": COMMIT, "source_sha512": source["archive_sha512"],
            "binary_sha256": MINIO_SHA256, "check_sha256": CHECK_SHA256, "version": version}


def check_source():
    destination = HOME / "ambari-check" / "check_s3.go"
    source = Path(__file__).with_name("check_s3.go")
    content = source.read_text(encoding="utf-8")
    directory(destination.parent, "root", 0o755)
    no_links(destination)
    if not destination.is_file() or destination.read_text(encoding="utf-8") != content:
        owned_file(destination, content, "root", 0o644)
    return destination


def build(parameters):
    selected = settings(parameters)
    if selected["role"] != "server":
        raise ValueError("Only the MinIO server can build the software")
    prepare_caches()
    toolchain = go_toolchain()
    source = install_archive("minio", VERSION, parameters.get("source_url") or SOURCE_URL,
                             SOURCE_SHA512, PREFIX, SOURCE_REQUIRED,
                             maximum_archive=128 * 1024 ** 2, maximum_expanded=2 * 1024 ** 3)
    executable = GO_HOME / "bin" / "go"
    no_links(executable)
    binaries = HOME / "bin"
    no_links(binaries)
    binaries.mkdir(exist_ok=True, mode=0o755)
    check_file = check_source()
    environment = go_environment()
    ldflags = ("-s -w "
               "-X github.com/minio/minio/cmd.Version=2021-04-22T15:44:28Z "
               "-X github.com/minio/minio/cmd.ReleaseTag=" + VERSION + " "
               "-X github.com/minio/minio/cmd.CommitID=" + COMMIT + " "
               "-X github.com/minio/minio/cmd.ShortCommitID=" + COMMIT[:12])
    commands = (
        ("minio", MINIO_SHA256,
         [str(executable), "build", "-tags", "kqueue", "-trimpath", "-ldflags", ldflags], "."),
        ("check-s3", CHECK_SHA256,
         [str(executable), "build", "-trimpath", "-ldflags", "-s -w"], str(check_file)),
    )
    for name, expected, command, source_file in commands:
        destination = binaries / name
        no_links(destination)
        if destination.exists():
            if digest_file(destination, "sha256") != expected:
                raise ValueError("An existing MinIO build differs from its pinned digest")
            continue
        with tempfile.TemporaryDirectory(prefix=".build-", dir=str(binaries)) as work:
            target = Path(work) / name
            process = subprocess.run(command + ["-o", str(target), source_file], cwd=str(HOME),
                                     env=environment, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, timeout=3600, check=False)
            observed_digest = digest_file(target, "sha256") if target.is_file() else None
            if process.returncode != 0 or observed_digest != expected:
                raise BuildFailure({
                    "build_component": name, "exit_code": process.returncode,
                    "expected_sha256": expected, "observed_sha256": observed_digest,
                    "configuration_error": "MinIO source build failed for " + name,
                })
            os.replace(str(target), str(destination))
            destination.chmod(0o755)
    observation = built()
    observation["go_toolchain"] = {"version": toolchain["version"],
                                   "archive_sha512": toolchain["archive_sha512"],
                                   "binary_sha256": toolchain["binary_sha256"]}
    return observation


def _format_state(directory_path):
    format_path = Path(directory_path) / ".minio.sys" / "format.json"
    if not format_path.exists():
        if Path(directory_path).exists():
            extra = {entry.name for entry in Path(directory_path).iterdir()} - {"lost+found"}
            if extra:
                raise ValueError("MinIO data directory is not empty and has no format.json: " + str(directory_path))
        return None
    no_links(format_path)
    try:
        value = json.loads(format_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("Invalid MinIO format.json: " + str(format_path))
    if not isinstance(value, dict):
        raise ValueError("Invalid MinIO format.json: " + str(format_path))
    return value


def _format_shape(state):
    if state.get("format") == "fs":
        return {"mode": "fs"}
    if state.get("format") != "xl":
        raise ValueError("Unsupported MinIO on-disk format: " + str(state.get("format")))
    erasure = state.get("xl")
    if not isinstance(erasure, dict):
        raise ValueError("Invalid MinIO xl format.json")
    sets = erasure.get("sets")
    if (not isinstance(sets, list) or not sets
            or any(not isinstance(item, list) or not item for item in sets)
            or any(len(item) != len(sets[0]) for item in sets)):
        raise ValueError("Invalid MinIO erasure set layout in format.json")
    return {"mode": "xl", "sets": len(sets), "set_size": len(sets[0])}


def _format_identity(state):
    return (state.get("id"), _format_shape(state))


def _read_manifest():
    no_links(MANIFEST)
    if not MANIFEST.exists():
        return None
    try:
        value = json.loads(MANIFEST.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("Invalid MinIO layout manifest")
    if not isinstance(value, dict) or value.get("schema_version") != 1:
        raise ValueError("Invalid MinIO layout manifest")
    return value


def _manifest(selected):
    return {"schema_version": 1,
            "topology_digest": _topology_digest(selected["hosts"], selected["directories"],
                                                selected["api_port"]),
            "hosts": list(selected["hosts"]),
            "data_directories": [str(path) for path in selected["directories"]],
            "api_port": selected["api_port"], "layout": selected["layout"]}


def _write_manifest_if_initialized(selected):
    formats = [_format_state(path) for path in selected["directories"]]
    if not any(formats):
        return False
    initialized = [item for item in formats if item]
    expected = _manifest(selected)
    existing = _read_manifest()
    if existing is not None and existing != expected:
        raise ValueError("MinIO layout manifest differs from the requested topology; restore the original "
                         "assignment or migrate through a new deployment")
    if existing is None:
        owned_file(MANIFEST, json.dumps(expected, sort_keys=True), "minio", 0o600)
    return True


def _validate_layout(selected):
    formats = [_format_state(path) for path in selected["directories"]]
    if any(formats) and not all(formats):
        raise ValueError("MinIO data directories on this host mix initialized and empty directories")
    existing = _read_manifest()
    expected = _manifest(selected)
    if existing is not None and existing != expected:
        raise ValueError("MinIO layout manifest differs from the requested topology; restore the original "
                         "assignment or migrate through a new deployment")
    if not any(formats):
        return
    shapes = []
    identities = []
    for state in formats:
        shape = _format_shape(state)
        if shape["mode"] == "fs":
            if selected["layout"]["mode"] != "fs":
                raise ValueError("MinIO data is in legacy FS format and cannot be reused for a multi-drive "
                                 "or multi-node deployment; use fresh directories")
        else:
            if selected["layout"]["mode"] != "xl":
                raise ValueError("MinIO data is in xl format and cannot be used for a single-drive FS deployment")
            if shape["sets"] != selected["layout"]["sets"] or shape["set_size"] != selected["layout"]["set_size"]:
                raise ValueError("MinIO erasure layout differs from the requested topology")
        shapes.append(shape)
        identities.append(state.get("id"))
    if len({json.dumps(shape, sort_keys=True) for shape in shapes}) != 1:
        raise ValueError("MinIO data directories on this host have inconsistent formats")
    if selected["layout"]["mode"] == "xl" and len(set(identities)) != 1:
        raise ValueError("MinIO data directories on this host belong to different deployments")
    if existing is None:
        owned_file(MANIFEST, json.dumps(expected, sort_keys=True), "minio", 0o600)


def configure(parameters):
    selected, runtime, extra = runtime_configuration(parameters)
    if selected["role"] != "server":
        raise ValueError("Only the MinIO server can configure the service")
    built()
    _validate_layout(selected)
    for path in (CONF, DATA):
        directory(path, "minio")
    for directory_path in selected["directories"]:
        directory(directory_path, "minio")
    if hasattr(extra, "source"):
        owned_file(CONF / "minio.env", extra.source, "minio", 0o600)
    owned_file(CONF / "runtime.json", json.dumps(runtime, sort_keys=True), "minio", 0o600)
    owned_file(CONF / "launcher.py", Path(__file__).with_name("launcher.py").read_text(encoding="utf-8"),
               "minio", 0o500)
    unit(UNIT, "minio", "/usr/libexec/platform-python", {"PYTHONDONTWRITEBYTECODE": "1"},
         DATA, str(CONF / "launcher.py"))
    reload_units()
    return {"server": selected["host"], "server_hosts": list(selected["hosts"]),
            "node_count": selected["node_count"], "api_port": selected["api_port"],
            "data_directories": [str(path) for path in selected["directories"]],
            "topology_digest": _topology_digest(selected["hosts"], selected["directories"],
                                                selected["api_port"]),
            "volume_count": len(selected["volumes"]), "volume_digest": _volume_digest(selected["volumes"]),
            "layout": selected["layout"], "configuration_applied": configuration_applied()}


def _http_health(host, port, path):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    url = "http://%s:%d%s" % (host, port, path)
    try:
        with opener.open(url, timeout=10) as response:
            if response.getcode() != 200:
                raise RuntimeError("HTTP status " + str(response.getcode()))
    except Exception as error:
        raise CheckFailure({"stage": "health", "host": host, "port": port, "path": path,
                            "error_type": type(error).__name__,
                            "configuration_error": "MinIO health check failed on %s:%d%s" % (host, port, path)})


def health(host, port, cluster=False):
    paths = ["/minio/health/live", "/minio/health/ready"]
    if cluster:
        paths.extend(["/minio/health/cluster", "/minio/health/cluster/read"])
    for path in paths:
        _http_health(host, port, path)
    return True


def _normalize_version(value):
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"(?:RELEASE\.)?(\d{4}-\d{2}-\d{2})T(\d{2})[-:](\d{2})[-:](\d{2})Z", value)
    if match:
        return "%sT%s:%s:%sZ" % match.groups()
    return value


def _run_check_binary(request, operation, selected, runtime):
    directory(DATA, "minio")
    account = pwd.getpwnam("minio")
    with tempfile.TemporaryDirectory(prefix=".check-", dir=str(DATA)) as work:
        os.chown(work, account.pw_uid, account.pw_gid)
        source, destination = Path(work) / "request.json", Path(work) / "result.json"
        payload = {"schema_version": CHECK_SCHEMA_VERSION, "execution_id": request["execution_id"],
                   "operation": operation, "endpoints": [host + ":" + str(selected["api_port"])
                                                         for host in selected["hosts"]],
                   "access_key": selected["root_user"], "secret_key": selected["root_password"],
                   "tls": False}
        owned_file(source, json.dumps(payload), "minio", 0o600)
        process = subprocess.run(["/usr/sbin/runuser", "-u", "minio", "--", str(HOME / "bin" / "check-s3"),
                                  str(source), str(destination)], stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, timeout=180, check=False,
                                 env=no_proxy_environment())
        if not destination.is_file() or destination.stat().st_size > 262144:
            raise RuntimeError("Missing bounded MinIO SDK observation")
        observed = json.loads(destination.read_text(encoding="utf-8"))
    if (not isinstance(observed, dict) or type(observed.get("schema_version")) is not int
            or observed["schema_version"] != CHECK_SCHEMA_VERSION
            or observed.get("execution_id") != request["execution_id"]
            or observed.get("operation") != operation
            or observed.get("outcome") not in {"APPLIED", "UNRESOLVED"}):
        raise ValueError("Invalid MinIO SDK observation")
    if process.returncode != 0 and observed["outcome"] == "APPLIED":
        raise ValueError("MinIO SDK observation disagrees with its process result")
    return observed, process.returncode


def _node_summary(observed):
    nodes = observed.get("nodes")
    if not isinstance(nodes, list):
        return None
    summary = []
    for node in nodes:
        if not isinstance(node, dict):
            return None
        item = {"endpoint": node.get("endpoint"), "state": node.get("state"),
                "version": node.get("version"), "commit": node.get("commit"),
                "pool": node.get("pool"), "drives": node.get("drives")}
        if all(value is not None for value in (item["endpoint"], item["state"], item["version"],
                                                item["commit"], item["drives"])):
            summary.append(item)
    return summary


def _validate_nodes(observed, selected):
    nodes = _node_summary(observed)
    expected_endpoints = [host + ":" + str(selected["api_port"]) for host in selected["hosts"]]
    if nodes is None or len(nodes) != len(expected_endpoints):
        raise CheckFailure({"stage": "nodes", "configuration_error":
                            "MinIO admin information does not cover every assigned host"})
    by_endpoint = {node["endpoint"]: node for node in nodes}
    if set(by_endpoint) != set(expected_endpoints) or len(by_endpoint) != len(nodes):
        raise CheckFailure({"stage": "nodes", "configuration_error":
                            "MinIO admin information has unexpected or duplicate node endpoints"})
    expected_version = _normalize_version(VERSION)
    for node in nodes:
        state = str(node["state"]).lower()
        if state not in {"online", "ok"}:
            raise CheckFailure({"stage": "nodes", "host": node["endpoint"],
                                "configuration_error": "MinIO node is not online"})
        if _normalize_version(node["version"]) != expected_version or node["commit"] != COMMIT:
            raise CheckFailure({"stage": "version", "host": node["endpoint"],
                                "configuration_error": "MinIO node version or commit differs from the pinned release"})
        if selected["layout"]["mode"] == "xl":
            drives = node.get("drives")
            if drives != len(selected["directories"]):
                raise CheckFailure({"stage": "layout", "host": node["endpoint"],
                                    "configuration_error": "MinIO node drive count differs from the topology"})
    backend = observed.get("backend")
    if not isinstance(backend, dict):
        raise CheckFailure({"stage": "backend", "configuration_error": "MinIO admin information has no backend"})
    if selected["layout"]["mode"] == "fs":
        if backend.get("backendType") != "FS":
            raise CheckFailure({"stage": "backend", "configuration_error": "MinIO is not running in FS mode"})
    else:
        total = len(selected["hosts"]) * len(selected["directories"])
        if backend.get("backendType") != "Erasure":
            raise CheckFailure({"stage": "backend", "configuration_error": "MinIO is not running in erasure mode"})
        if backend.get("onlineDisks") != total or backend.get("offlineDisks") != 0:
            raise CheckFailure({"stage": "backend", "configuration_error":
                                "MinIO online or offline disk count differs from the topology"})
        parity = backend.get("standardSCParity")
        if (not isinstance(parity, int) or parity < 0
                or parity > selected["layout"]["set_size"] // 2):
            raise CheckFailure({"stage": "backend", "configuration_error":
                                "MinIO erasure parity differs from the valid range"})
    return nodes, backend


def _validate_readers(observed, selected):
    expected_endpoints = [host + ":" + str(selected["api_port"]) for host in selected["hosts"]]
    writer = expected_endpoints[0]
    expected_readers = expected_endpoints[1:] if len(expected_endpoints) > 1 else expected_endpoints
    readers = observed.get("readers")
    if not isinstance(readers, list) or not readers:
        raise ValueError("Invalid MinIO reader observation")
    by_endpoint = {}
    for reader in readers:
        if not isinstance(reader, dict) or reader.get("endpoint") in by_endpoint:
            raise ValueError("Invalid MinIO reader observation")
        by_endpoint[reader.get("endpoint")] = reader
    if observed.get("writer") != writer or set(by_endpoint) != set(expected_readers):
        raise ValueError("MinIO S3 check did not cover every expected node")
    for endpoint, reader in by_endpoint.items():
        if reader.get("status") != "ok" or reader.get("sha256") != observed.get("sha256"):
            raise CheckFailure({"stage": "read", "host": endpoint,
                                "configuration_error": "MinIO cross-node read failed or returned a different digest"})
    return expected_endpoints, expected_readers


def check(request):
    selected, runtime, extra = runtime_configuration(request["parameters"])
    built()
    try:
        current = RUNTIME.read_bytes()
    except OSError:
        raise CheckFailure({"stage": "configuration", "host": selected["host"],
                            "configuration_error": "MinIO runtime configuration is not installed"})
    if json.dumps(runtime, sort_keys=True).encode("utf-8") != current:
        raise CheckFailure({"stage": "configuration", "host": selected["host"],
                            "configuration_error": "MinIO has saved configuration that has not been applied"})
    if not configuration_applied():
        raise CheckFailure({"stage": "configuration", "host": selected["host"],
                            "configuration_error": "MinIO has not loaded the saved configuration; restart the service"})
    for host in selected["hosts"]:
        health(host, selected["api_port"], cluster=True)
    observed, process = _run_check_binary(request, "s3", selected, runtime)
    if (observed.get("stage") not in {"client", "info", "create", "write", "read", "verified", "cleanup"}
            or not isinstance(observed.get("bucket"), str) or not isinstance(observed.get("object"), str)
            or not isinstance(observed.get("sha256"), str) or type(observed.get("cleanup")) is not bool):
        raise ValueError("Invalid MinIO SDK observation")
    if process != 0 or observed["outcome"] != "APPLIED" or observed["stage"] != "verified" or not observed["cleanup"]:
        raise CheckFailure({"stage": observed["stage"], "bucket": observed["bucket"],
                            "cleanup": observed["cleanup"],
                            "configuration_error": "MinIO S3 service check failed at stage " + observed["stage"]})
    nodes, backend = _validate_nodes(observed, selected)
    endpoints, readers = _validate_readers(observed, selected)
    if not re.fullmatch(r"ambari-mpack-[0-9a-f]{32}", observed["bucket"]) or observed["object"] != "probe":
        raise ValueError("Foreign MinIO object identity")
    unique = observed["bucket"].split("ambari-mpack-", 1)[1]
    expected = hashlib.sha256(("ambari-mpack:" + request["execution_id"] + ":" + unique).encode()).hexdigest()
    if observed["sha256"] != expected:
        raise ValueError("MinIO object digest differs from the owned request")
    return {"host": selected["host"], "hosts": list(selected["hosts"]),
            "node_count": selected["node_count"], "writer": endpoints[0], "readers": readers,
            "nodes": nodes, "backend": backend, "layout": selected["layout"],
            "bucket": observed["bucket"], "object": observed["object"], "sha256": expected,
            "cleanup": True, "configuration_applied": True}


def version_check(request):
    selected, runtime, extra = runtime_configuration(request["parameters"])
    software = built()
    observed, process = _run_check_binary(request, "info", selected, runtime)
    if observed.get("outcome") != "APPLIED":
        raise CheckFailure({"stage": observed.get("stage", "info"),
                            "configuration_error": "MinIO admin information request failed"})
    nodes, backend = _validate_nodes(observed, selected)
    if process != 0:
        raise CheckFailure({"stage": "info", "configuration_error": "MinIO admin information process failed"})
    return {"software": software, "hosts": list(selected["hosts"]), "node_count": selected["node_count"],
            "nodes": nodes, "backend": backend, "layout": selected["layout"],
            "version_consistent": True}


def wait_ready(host, api, seconds=180):
    deadline = time.monotonic() + seconds
    last_error = None
    while time.monotonic() <= deadline:
        if configuration_applied():
            try:
                health(host, api, cluster=False)
                return True
            except CheckFailure as error:
                last_error = error
        try:
            state = unit_observation(UNIT, None)
            if state.get("active_state") not in {"active", "activating"}:
                raise CheckFailure({"stage": "start", "host": host, "port": api, "systemd": state,
                                    "configuration_error": "MinIO unit is not active after start; inspect the service journal"})
        except CheckFailure:
            raise
        except Exception:
            pass
        time.sleep(0.5)
    details = {"stage": "start", "host": host, "port": api,
               "configuration_error": "MinIO did not become ready after start on %s:%d" % (host, api)}
    if last_error is not None:
        details["health_error"] = last_error.observation.get("configuration_error")
    try:
        details["systemd"] = unit_observation(UNIT, None)
    except Exception:
        pass
    raise CheckFailure(details)


def execute(request):
    parameters, action = request["parameters"], request["action"]
    selected = settings(parameters)
    if action == "install":
        if selected["role"] != "server":
            raise ValueError("Only the MinIO server can install the software")
        return {"software": build(parameters)}
    if action == "version":
        return version_check(request)
    if action == "configure":
        return {"configuration": configure(parameters)}
    if action == "check":
        return {"s3": check(request)}
    if selected["role"] != "server" or action not in {"start", "stop", "status"}:
        raise ValueError("Unsupported MinIO action")
    host, api = selected["host"], selected["api_port"]
    if action == "status":
        observed = unit_observation(UNIT, None)
        if observed["active_state"] != "active":
            raise RuntimeError("MinIO is not active")
        return {"systemd": observed}
    if action == "start":
        current = unit_observation(UNIT, None)
        if current["active_state"] == "active":
            if configuration_applied():
                try:
                    health(host, api, cluster=False)
                    _write_manifest_if_initialized(selected)
                    return {"systemd": current, "configuration_applied": True, "health": True}
                except CheckFailure:
                    pass
            unit_observation(UNIT, "stop")
        observed = unit_observation(UNIT, "start")
        wait_ready(host, api)
        try:
            _write_manifest_if_initialized(selected)
        except Exception:
            pass
        return {"systemd": observed, "configuration_applied": True, "health": True}
    if action == "stop":
        return {"systemd": unit_observation(UNIT, "stop")}
    raise ValueError("Unsupported MinIO action")


def describe(error):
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
            observation["configuration_error"] = "MinIO operation failed at stage " + str(observation["stage"])
        else:
            observation["configuration_error"] = "MinIO operation failed"
    return observation


def main():
    import sys
    request = validate_request(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    try:
        value = result(request, "APPLIED", execute(request))
    except CheckFailure as error:
        value = result(request, "UNRESOLVED", describe(error))
        atomic_json(sys.argv[2], value)
        raise SystemExit(1)
    except Exception as error:
        value = result(request, "UNRESOLVED", describe(error))
        atomic_json(sys.argv[2], value)
        raise SystemExit(1)
    atomic_json(sys.argv[2], value)


if __name__ == "__main__":
    main()

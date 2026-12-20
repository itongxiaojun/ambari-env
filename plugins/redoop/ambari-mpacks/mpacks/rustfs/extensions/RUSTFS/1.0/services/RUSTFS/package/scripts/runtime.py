"""
Licensed to the Apache Software Foundation (ASF) under one or more
contributor license agreements.  See the NOTICE file distributed with
this work for additional information regarding copyright ownership.
The ASF licenses this file to You under the Apache License, Version 2.0
(the "License"); you may not use this file except in compliance with
the License.  You may obtain a copy of the License at
http://www.apache.org/licenses/LICENSE-2.0
Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
"""

import hashlib
import hmac
import ipaddress
import json
import os
import pwd
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from managed_runtime import directory, host_value, no_links, owned_file, path_value, port_value, reload_units, result, unit
from observations import atomic_json, unit_observation, validate_request
from native_config import ConfigurationError, section
from content_formats import parse_environment
from rustfs_archive import install_rustfs, verify_rustfs

VERSION = "1.0.7"
COMMIT = "03c8a1733d57a6ffc3095f63f765d396f5d04a3a"
ASSET_NAME = "rustfs-linux-x86_64-musl-v1.0.7.zip"
SOURCE_URL = "https://github.com/rustfs/rustfs/releases/download/1.0.7/" + ASSET_NAME
ARCHIVE_SHA256 = "c90a40ba8cdc1468c71029a4d65fdd13449720183d3a8e00bc61ab09fcd448a5"
BINARY_SHA256 = "8943cca5bea1735dc924b52b3cdb5f4f62499dba092f0b74f43e80f5c395fba3"
BINARY_SIZE = 302866080

HOME = Path("/opt/ambari-mpacks/rustfs") / VERSION
CONF = Path("/etc/rustfs/ambari")
DATA = Path("/var/lib/rustfs")
RUNTIME = CONF / "runtime.json"
MARKER = CONF / "started.json"
LAYOUT = CONF / "layout.json"
HOSTS = Path("/etc/hosts")
UNIT = "ambari-rustfs.service"
MIN_MULTI_NODE_HOSTS = 4
DATA_ROOTS = ("/var/lib/rustfs/", "/data/")
LAYOUT_ENVIRONMENT = ("RUSTFS_ERASURE_SET_DRIVE_COUNT", "RUSTFS_STORAGE_CLASS_STANDARD",
                      "RUSTFS_STORAGE_CLASS_RRS")

RESERVED_ENVIRONMENT = {
    "RUSTFS_VOLUMES", "RUSTFS_ADDRESS", "RUSTFS_CONSOLE_ADDRESS", "RUSTFS_CONSOLE_ENABLE",
    "RUSTFS_ACCESS_KEY", "RUSTFS_SECRET_KEY", "RUSTFS_ACCESS_KEY_FILE", "RUSTFS_SECRET_KEY_FILE",
    "RUSTFS_RPC_SECRET", "RUSTFS_LOCAL_ENDPOINT_HOST", "RUSTFS_STARTUP_TOPOLOGY_WAIT_MODE",
    "RUSTFS_HEALTH_ENDPOINT_ENABLE",
    "RUSTFS_TLS_PATH", "RUSTFS_TLS_RELOAD_ENABLE", "RUSTFS_TLS_KEYLOG",
    "RUSTFS_SERVER_MTLS_ENABLE", "RUSTFS_MTLS_CLIENT_CERT", "RUSTFS_MTLS_CLIENT_KEY",
    "MINIO_ROOT_USER", "MINIO_ROOT_PASSWORD", "MINIO_ACCESS_KEY", "MINIO_SECRET_KEY",
}


class CheckFailure(Exception):
    def __init__(self, observation):
        self.observation = observation


def _server_hosts(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("An explicit service hostname is required")
    parts = [part.strip() for part in value.split(",")]
    if any(not part for part in parts):
        raise ValueError("Invalid RustFS server host list")
    hosts = []
    for part in parts:
        host = host_value(part)
        if host in hosts:
            raise ValueError("Duplicate RustFS server host")
        hosts.append(host)
    hosts.sort()
    if len(hosts) > 1 and len(hosts) < MIN_MULTI_NODE_HOSTS:
        raise ValueError("RustFS multi-node deployment requires at least four RUSTFS_SERVER hosts")
    return hosts


def _data_directories(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("At least one RustFS data directory is required")
    entries = [entry for entry in re.split(r"[,\s]+", value.strip()) if entry]
    if not entries or len(entries) > 64:
        raise ValueError("Invalid RustFS data directory list")
    directories = []
    for entry in entries:
        path = path_value(entry, DATA_ROOTS)
        if any(path == Path(root.rstrip("/")) for root in DATA_ROOTS):
            raise ValueError("RustFS data directory must be below an allowed root")
        for other in directories:
            if path == other or other in path.parents or path in other.parents:
                raise ValueError("RustFS data directories must not be equal or nested")
        directories.append(path)
    return tuple(directories)


def _volumes(hosts, directories, api_port):
    if len(hosts) == 1:
        return " ".join(str(path) for path in directories)
    return " ".join("http://%s:%d%s" % (host, api_port, path)
                    for host in hosts for path in directories)


def _rpc_secret(value, node_count):
    if value is None:
        value = ""
    if not isinstance(value, str) or len(value.encode("utf-8")) > 1024:
        raise ValueError("Invalid RustFS RPC secret")
    if value:
        if (len(value) < 16 or any(char in value for char in "\x00\r\n")
                or value.lower() == "rustfsadmin"):
            raise ValueError("An explicit non-default RustFS RPC secret of at least sixteen characters is required")
    elif node_count > 1:
        raise ValueError("A non-empty RustFS RPC secret is required for multi-node deployments")
    return value


def settings(parameters):
    role = parameters["component"]
    if role not in {"server", "check"}:
        raise ValueError("Unknown RustFS component")
    hosts = _server_hosts(parameters["server_host"])
    local = host_value(parameters["hostname"])
    if role == "server" and local not in hosts:
        raise ValueError("RustFS server placement differs from the assigned hosts")
    api = port_value(parameters["api_port"])
    console = port_value(parameters["console_port"])
    if api == console:
        raise ValueError("RustFS API and Console ports must differ")
    enabled = parameters.get("console_enabled", "true")
    if enabled is True:
        enabled = "true"
    elif enabled is False:
        enabled = "false"
    if enabled not in {"true", "false"}:
        raise ValueError("RustFS console_enabled must be true or false")
    directories = _data_directories(parameters["data_directory"])
    volumes = _volumes(hosts, directories, api)
    access, secret = parameters["access_key"], parameters["secret_key"]
    if (not isinstance(access, str) or not re.fullmatch(r"[A-Z0-9]{3,32}", access)
            or access.lower() == "rustfsadmin"):
        raise ValueError("An explicit non-default RustFS root access key is required")
    if (not isinstance(secret, str) or len(secret) < 12 or len(secret) > 1024
            or any(char in secret for char in "\x00\r\n") or secret == "rustfsadmin"):
        raise ValueError("An explicit non-default RustFS root secret key of at least twelve characters is required")
    rpc_secret = _rpc_secret(parameters.get("rpc_secret", ""), len(hosts))
    return {"role": role, "hosts": hosts, "hostname": local, "node_count": len(hosts),
            "local_endpoint_host": local if len(hosts) > 1 else None,
            "api_port": api, "console_port": console, "console_enabled": enabled,
            "data_directories": directories, "volumes": volumes,
            "access_key": access, "secret_key": secret, "rpc_secret": rpc_secret}


def runtime_configuration(parameters):
    configuration = settings(parameters)
    values = section(parameters, "rustfs-environment")
    if set(values) - {"content"}:
        raise ConfigurationError("rustfs-environment accepts only content")
    source = values.get("content", "")
    if not isinstance(source, str):
        raise ConfigurationError("Invalid native environment content: rustfs-environment")
    try:
        extra = parse_environment(source)
    except Exception:
        raise ConfigurationError("Invalid native environment content: rustfs-environment")
    for key in extra:
        if key in RESERVED_ENVIRONMENT or key.endswith("_FILE"):
            raise ConfigurationError("Environment variable is managed by Basic Settings or outside this package's scope: " + key)
    region = extra.get("RUSTFS_REGION", "us-east-1")
    if not isinstance(region, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", region):
        raise ConfigurationError("Invalid RustFS region in rustfs-environment")
    runtime = {"binary": str(HOME / "rustfs"),
               "hosts": configuration["hosts"],
               "local_endpoint_host": configuration["local_endpoint_host"],
               "volumes": configuration["volumes"],
               "data_directories": [str(path) for path in configuration["data_directories"]],
               "api_port": configuration["api_port"],
               "console_port": configuration["console_port"],
               "console_enabled": configuration["console_enabled"],
               "region": region, "access_key": configuration["access_key"],
               "secret_key": configuration["secret_key"],
               "rpc_secret": configuration["rpc_secret"],
               "environment": dict(extra)}
    return configuration, runtime, extra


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


def installed_version():
    binary = HOME / "rustfs"
    no_links(binary)
    completed = subprocess.run([str(binary), "--version"], stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, timeout=30, check=False,
                               universal_newlines=True)
    lines = [line.strip() for line in (completed.stdout or "").splitlines()]
    if completed.returncode != 0 or not lines or lines[0] != "rustfs " + VERSION:
        raise ValueError("RustFS binary does not report the pinned release " + VERSION)
    targets = [line for line in lines if line.startswith("build target")]
    if targets and "x86_64-unknown-linux-musl" not in targets[0]:
        raise ValueError("RustFS binary is not the pinned x86_64 musl build")
    if not any(line == "build target : x86_64-unknown-linux-musl" for line in lines):
        raise ValueError("RustFS binary does not report the pinned x86_64 musl build")
    return VERSION


def built():
    receipt = verify_rustfs(VERSION, ARCHIVE_SHA256, BINARY_SHA256, BINARY_SIZE)
    version = installed_version()
    return {"version": version, "source_url": SOURCE_URL,
            "archive_sha256": ARCHIVE_SHA256, "binary_sha256": BINARY_SHA256,
            "binary_size": BINARY_SIZE, "install": receipt["install"]}


def _layout_document(configuration, extra):
    return {"schema_version": 1,
            "hosts": configuration["hosts"],
            "volumes": configuration["volumes"],
            "api_port": configuration["api_port"],
            "data_directories": [str(path) for path in configuration["data_directories"]],
            "erasure": {key: extra[key] for key in LAYOUT_ENVIRONMENT if key in extra}}


def _read_layout():
    try:
        value = json.loads(LAYOUT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if (not isinstance(value, dict) or type(value.get("schema_version")) is not int
            or value.get("schema_version") != 1):
        return None
    return value


def _has_initialized_data(directories):
    for path in directories:
        if (Path(path) / ".rustfs.sys" / "format.json").is_file():
            return True
    return False


def _validate_layout(configuration, extra):
    initialized = _has_initialized_data(configuration["data_directories"])
    current = _read_layout()
    desired = _layout_document(configuration, extra)
    if initialized:
        if current is None:
            raise ValueError("RustFS data is already initialized but has no managed layout record; "
                             "restore the original topology or migrate explicitly")
        if current != desired:
            raise ValueError("RustFS is initialized with a different volume layout; restore the original "
                             "hosts, ports, data directories and erasure settings, or perform a supported migration")
    return initialized, desired


def _directory_state(directories):
    devices, mounts = [], []
    for path in directories:
        stat = os.stat(str(path))
        devices.append(stat.st_dev)
        mounts.append(os.path.ismount(str(path)))
    return {"distinct_devices": len(set(devices)) == len(devices), "paths_are_mounts": mounts}


def _write_layout(layout):
    owned_file(LAYOUT, json.dumps(layout, sort_keys=True), "rustfs", 0o600)


def _ambari_host_addresses(cluster_host_info, hosts):
    if not isinstance(cluster_host_info, dict):
        raise ValueError("Ambari cluster host topology is required to synchronize RustFS host names")
    names = cluster_host_info.get("all_hosts")
    values = cluster_host_info.get("all_ipv4_ips")
    if not isinstance(names, list) or not isinstance(values, list) or len(names) != len(values):
        raise ValueError("Ambari cluster host topology lacks aligned all_hosts and all_ipv4_ips")
    mapping = {}
    for name, value in zip(names, values):
        host = host_value(name)
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Ambari host topology has no IPv4 address for " + host)
        raw = value.strip()
        if raw.count(":") == 1:
            candidate, port = raw.rsplit(":", 1)
            if port.isdigit():
                raw = candidate
        try:
            address = ipaddress.ip_address(raw)
        except ValueError:
            raise ValueError("Invalid Ambari IPv4 address for " + host)
        if address.version != 4:
            raise ValueError("Ambari host address is not IPv4 for " + host)
        previous = mapping.get(host)
        if previous is not None and previous != str(address):
            raise ValueError("Conflicting Ambari addresses for " + host)
        mapping[host] = str(address)
    result = {}
    for host in hosts:
        if host not in mapping:
            raise ValueError("Ambari host topology lacks an IPv4 address for RustFS host " + host)
        result[host] = mapping[host]
    return result


def _hostname_mappings(text):
    mapping = {}
    for line in text.splitlines():
        fields = line.split("#", 1)[0].split()
        if len(fields) < 2:
            continue
        try:
            address = ipaddress.ip_address(fields[0])
        except ValueError:
            continue
        if address.version != 4:
            continue
        for name in fields[1:]:
            mapping.setdefault(name, set()).add(str(address))
    return mapping


def _write_hosts(text):
    no_links(HOSTS)
    mode = HOSTS.stat().st_mode & 0o777 if HOSTS.exists() else 0o644
    descriptor, temporary = tempfile.mkstemp(prefix=".hosts-", dir=str(HOSTS.parent))
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.replace(temporary, str(HOSTS))
            temporary = None
            return
        except OSError:
            # Docker bind-mounts /etc/hosts, so an inode replacement can fail.
            pass
        with HOSTS.open("w", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


def _sync_hosts(cluster_host_info, hosts):
    addresses = _ambari_host_addresses(cluster_host_info, hosts)
    try:
        original = HOSTS.read_text(encoding="utf-8")
    except FileNotFoundError:
        original = ""
    mapping = _hostname_mappings(original)
    additions = []
    for host in hosts:
        expected = addresses[host]
        existing = mapping.get(host)
        if existing:
            if expected not in existing:
                raise ValueError("Existing /etc/hosts conflicts for " + host + ": " +
                                 ", ".join(sorted(existing)) + " != " + expected)
        else:
            additions.append(expected + " " + host)
    if additions:
        content = original
        if content and not content.endswith("\n"):
            content += "\n"
        content += "\n".join(additions) + "\n"
        _write_hosts(content)
    return {"added": len(additions), "hosts": list(hosts)}


def install(parameters):
    configuration = settings(parameters)
    if configuration["role"] != "server":
        raise ValueError("Only the RustFS server can install the software")
    receipt = install_rustfs(VERSION, parameters.get("source_url") or SOURCE_URL,
                             ARCHIVE_SHA256, BINARY_SHA256, BINARY_SIZE)
    return {"receipt": receipt, "software": built(),
            "hosts": configuration["hosts"], "node_count": configuration["node_count"]}


def configure(parameters):
    configuration, runtime, extra = runtime_configuration(parameters)
    if configuration["role"] != "server":
        raise ValueError("Only the RustFS server can configure the service")
    built()
    directory(CONF, "rustfs")
    initialized, layout = _validate_layout(configuration, extra)
    host_resolution = None
    if configuration["node_count"] > 1:
        cluster_host_info = parameters.get("cluster_host_info")
        if not isinstance(cluster_host_info, dict):
            raise ValueError("Ambari cluster host topology is required for multi-node RustFS host resolution")
        host_resolution = _sync_hosts(cluster_host_info, configuration["hosts"])
    directory(DATA, "rustfs")
    for path in configuration["data_directories"]:
        directory(path, "rustfs")
    _write_layout(layout)
    if hasattr(extra, "source"):
        owned_file(CONF / "rustfs.env", extra.source, "rustfs", 0o600)
    owned_file(CONF / "runtime.json", json.dumps(runtime, sort_keys=True), "rustfs", 0o600)
    owned_file(CONF / "launcher.py", Path(__file__).with_name("launcher.py").read_text(encoding="utf-8"),
               "rustfs", 0o500)
    unit(UNIT, "rustfs", "/usr/libexec/platform-python", {"PYTHONDONTWRITEBYTECODE": "1"},
         DATA, str(CONF / "launcher.py"))
    reload_units()
    data_state = _directory_state(configuration["data_directories"])
    return {"server": configuration["hostname"], "server_hosts": configuration["hosts"],
            "local_host": configuration["hostname"], "node_count": configuration["node_count"],
            "api_port": runtime["api_port"], "console_port": runtime["console_port"],
            "console_enabled": runtime["console_enabled"],
            "data_directories": runtime["data_directories"], "volumes": runtime["volumes"],
            "layout_initialized": initialized, "distinct_devices": data_state["distinct_devices"],
            "paths_are_mounts": data_state["paths_are_mounts"],
            "host_resolution": host_resolution,
            "configuration_applied": configuration_applied()}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _http(url, method="GET", body=None, headers=None, timeout=15):
    request = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            payload = response.read(1024 * 1024 + 1)
            if len(payload) > 1024 * 1024:
                raise ValueError("Service response exceeds its limit")
            return response.getcode(), payload
    except urllib.error.HTTPError as error:
        payload = error.read(1024 * 1024 + 1)
        if len(payload) > 1024 * 1024:
            payload = b""
        return error.code, payload


def health(host, port):
    version = None
    for path in ("/health", "/health/ready"):
        url = "http://%s:%d%s" % (host, port, path)
        try:
            status, payload = _http(url, timeout=10)
            if status != 200:
                raise RuntimeError("HTTP status " + str(status))
            if path == "/health/ready":
                value = json.loads(payload.decode("utf-8"))
                if not isinstance(value, dict) or value.get("ready") is not True:
                    raise RuntimeError("Readiness payload is not ready")
                observed = value.get("version")
                if observed != VERSION:
                    raise RuntimeError("Running RustFS version differs from the pinned release")
                version = observed
        except Exception as error:
            raise CheckFailure({"stage": "health", "host": host, "port": port, "path": path,
                                "error_type": type(error).__name__,
                                "configuration_error": "RustFS health check failed on %s:%d%s" % (host, port, path)})
    return version


def live(host, port):
    path = "/health"
    url = "http://%s:%d%s" % (host, port, path)
    try:
        status, payload = _http(url, timeout=10)
        if status != 200:
            raise RuntimeError("HTTP status " + str(status))
        value = json.loads(payload.decode("utf-8"))
        if not isinstance(value, dict) or value.get("version") != VERSION:
            raise RuntimeError("Running RustFS version differs from the pinned release")
        return value["version"]
    except Exception as error:
        raise CheckFailure({"stage": "health", "host": host, "port": port, "path": path,
                            "error_type": type(error).__name__,
                            "configuration_error": "RustFS liveness check failed on %s:%d%s" % (host, port, path)})


def cluster_health(host, port):
    for path in ("/minio/health/cluster", "/minio/health/cluster/read"):
        url = "http://%s:%d%s" % (host, port, path)
        try:
            status, payload = _http(url, timeout=10)
            if status != 200:
                raise RuntimeError("HTTP status " + str(status))
            value = json.loads(payload.decode("utf-8"))
            if not isinstance(value, dict) or value.get("ready") is not True:
                raise RuntimeError("Cluster health payload is not ready")
            observed = value.get("version")
            if observed is not None and observed != VERSION:
                raise RuntimeError("Running RustFS version differs from the pinned release")
        except Exception as error:
            raise CheckFailure({"stage": "cluster_health", "host": host, "port": port, "path": path,
                                "error_type": type(error).__name__,
                                "configuration_error":
                                    "RustFS cluster health check failed on %s:%d%s" % (host, port, path)})
    return True


def cluster_versions(hosts, port):
    return {host: live(host, port) for host in hosts}


def _hmac(key, message):
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).digest()


def _s3_headers(method, url, payload, access, secret, region):
    parsed = urllib.parse.urlsplit(url)
    host = parsed.netloc
    now = datetime.now(timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date = amz_date[:8]
    payload_hash = hashlib.sha256(payload or b"").hexdigest()
    canonical_uri = urllib.parse.quote(parsed.path or "/", safe="/~")
    headers = {"host": host, "x-amz-content-sha256": payload_hash, "x-amz-date": amz_date}
    canonical_headers = "".join(key + ":" + headers[key] + "\n" for key in sorted(headers))
    signed_headers = ";".join(sorted(headers))
    canonical_request = "\n".join([method, canonical_uri, "", canonical_headers,
                                   signed_headers, payload_hash])
    scope = "/".join([date, region, "s3", "aws4_request"])
    string_to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope,
                                hashlib.sha256(canonical_request.encode("utf-8")).hexdigest()])
    key = _hmac(("AWS4" + secret).encode("utf-8"), date)
    key = _hmac(key, region)
    key = _hmac(key, "s3")
    key = _hmac(key, "aws4_request")
    signature = hmac.new(key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    authorization = ("AWS4-HMAC-SHA256 Credential=%s/%s, SignedHeaders=%s, Signature=%s"
                     % (access, scope, signed_headers, signature))
    return {"host": host, "x-amz-content-sha256": payload_hash,
            "x-amz-date": amz_date, "Authorization": authorization}


def _s3_call(method, host, port, path, payload, access, secret, region):
    url = "http://%s:%d%s" % (host, port, path)
    headers = _s3_headers(method, url, payload or b"", access, secret, region)
    return _http(url, method=method, body=payload, headers=headers, timeout=20)


def _s3_cleanup(host, api, bucket, object_name, access, secret, region):
    cleanup = True
    for path in ("/" + bucket + "/" + object_name, "/" + bucket):
        try:
            status, unused = _s3_call("DELETE", host, api, path, b"", access, secret, region)
            if status not in {200, 204, 404}:
                cleanup = False
        except Exception:
            cleanup = False
    return cleanup


def s3_probe(hosts, api, region, access, secret, execution_id):
    hosts = list(hosts)
    if not hosts:
        raise ValueError("RustFS S3 probe requires at least one server")
    writer, readers = hosts[0], hosts
    current = writer
    suffix = hashlib.sha256(execution_id.encode("utf-8")).hexdigest()[:32]
    bucket = "ambari-mpack-" + suffix
    object_name = "probe"
    content = ("ambari-mpack:" + execution_id + ":" + suffix).encode("utf-8")
    expected = hashlib.sha256(content).hexdigest()
    bucket_path = "/" + bucket
    object_path = bucket_path + "/" + object_name
    created = False
    stage = "create"
    try:
        status, unused = _s3_call("PUT", writer, api, bucket_path, b"", access, secret, region)
        if status not in {200, 201, 409}:
            raise RuntimeError("Bucket creation failed")
        created = True
        stage = "write"
        status, unused = _s3_call("PUT", writer, api, object_path, content, access, secret, region)
        if status not in {200, 201, 204}:
            raise RuntimeError("Object write failed")
        stage = "read"
        for reader in readers:
            current = reader
            status, payload = _s3_call("GET", reader, api, object_path, b"", access, secret, region)
            if status != 200 or payload != content:
                raise RuntimeError("Object read failed on " + reader)
            if hashlib.sha256(payload).hexdigest() != expected:
                raise RuntimeError("Object digest differs on " + reader)
        current = writer
        stage = "cleanup"
        status, unused = _s3_call("DELETE", writer, api, object_path, b"", access, secret, region)
        if status not in {200, 204}:
            raise RuntimeError("Object cleanup failed")
        status, unused = _s3_call("DELETE", writer, api, bucket_path, b"", access, secret, region)
        if status not in {200, 204}:
            raise RuntimeError("Bucket cleanup failed")
        return {"schema_version": 1, "execution_id": execution_id, "outcome": "APPLIED",
                "stage": "verified", "bucket": bucket, "object": object_name,
                "sha256": expected, "cleanup": True, "writer": writer, "readers": readers}
    except Exception as error:
        cleanup = _s3_cleanup(writer, api, bucket, object_name, access, secret, region) if created else False
        raise CheckFailure({"stage": stage, "host": current, "port": api, "bucket": bucket,
                            "object": object_name, "cleanup": cleanup,
                            "writer": writer, "readers": readers,
                            "configuration_error": "RustFS S3 service check failed at stage " + stage})


def check(request):
    parameters = request["parameters"]
    configuration, expected_runtime, expected_extra = runtime_configuration(parameters)
    hosts = configuration["hosts"]
    api = configuration["api_port"]
    local = configuration["hostname"]
    local_is_server = local in hosts
    if local_is_server:
        built()
        try:
            current = RUNTIME.read_bytes()
        except OSError:
            raise CheckFailure({"stage": "configuration", "host": local,
                                "configuration_error": "RustFS runtime configuration is not installed"})
        if json.dumps(expected_runtime, sort_keys=True).encode("utf-8") != current:
            raise CheckFailure({"stage": "configuration", "host": local,
                                "configuration_error": "RustFS has saved configuration that has not been applied"})
        if not configuration_applied():
            raise CheckFailure({"stage": "configuration", "host": local,
                                "configuration_error": "RustFS has not loaded the saved configuration; restart the service"})
        try:
            _validate_layout(configuration, expected_extra)
        except ValueError as error:
            raise CheckFailure({"stage": "layout", "host": local,
                                "configuration_error": str(error)[:512]})
    versions = {}
    for host in hosts:
        versions[host] = health(host, api)
        cluster_health(host, api)
    observed = s3_probe(hosts, api, expected_runtime["region"], configuration["access_key"],
                        configuration["secret_key"], request["execution_id"])
    if (not isinstance(observed, dict) or type(observed.get("schema_version")) is not int
            or observed["schema_version"] != 1 or observed.get("execution_id") != request["execution_id"]
            or observed.get("outcome") != "APPLIED" or observed.get("stage") != "verified"
            or not isinstance(observed.get("bucket"), str) or not isinstance(observed.get("object"), str)
            or not isinstance(observed.get("sha256"), str) or type(observed.get("cleanup")) is not bool):
        raise ValueError("Invalid RustFS S3 observation")
    suffix = hashlib.sha256(request["execution_id"].encode("utf-8")).hexdigest()[:32]
    if observed["bucket"] != "ambari-mpack-" + suffix or observed["object"] != "probe":
        raise ValueError("Foreign RustFS object identity")
    if observed.get("writer") != hosts[0] or observed.get("readers") != hosts:
        raise ValueError("Foreign RustFS probe hosts")
    expected = hashlib.sha256(("ambari-mpack:" + request["execution_id"] + ":" + suffix).encode()).hexdigest()
    if observed["sha256"] != expected or observed["cleanup"] is not True:
        raise CheckFailure({"stage": observed.get("stage"), "bucket": observed["bucket"],
                            "cleanup": observed["cleanup"],
                            "configuration_error": "RustFS S3 service check did not verify its owned probe"})
    return {"host": local, "hosts": hosts, "versions": versions,
            "local_host_verified": local_is_server,
            "configuration_applied": True if local_is_server else None,
            "cluster_health": True, "bucket": observed["bucket"], "object": observed["object"],
            "sha256": expected, "cleanup": True,
            "writer": observed["writer"], "readers": observed["readers"]}


def wait_ready(host, api, seconds=60):
    deadline = time.monotonic() + seconds
    last_error = None
    while time.monotonic() <= deadline:
        if configuration_applied():
            try:
                health(host, api)
                return True
            except CheckFailure as error:
                last_error = error
        time.sleep(0.5)
    details = {"stage": "start", "host": host, "port": api,
               "configuration_error": "RustFS did not become ready after start on %s:%d" % (host, api)}
    if last_error is not None:
        details["health_error"] = last_error.observation.get("configuration_error")
    try:
        state = unit_observation(UNIT, None)
        details["systemd"] = state
        if state.get("active_state") != "active":
            details["configuration_error"] = "RustFS unit is not active after start; inspect the service journal"
    except Exception:
        pass
    raise CheckFailure(details)


def wait_live(host, api, seconds=60):
    deadline = time.monotonic() + seconds
    last_error = None
    while time.monotonic() <= deadline:
        if configuration_applied():
            try:
                live(host, api)
                return True
            except CheckFailure as error:
                last_error = error
        time.sleep(0.5)
    details = {"stage": "start", "host": host, "port": api,
               "configuration_error": "RustFS did not become live after start on %s:%d" % (host, api)}
    if last_error is not None:
        details["health_error"] = last_error.observation.get("configuration_error")
    try:
        state = unit_observation(UNIT, None)
        details["systemd"] = state
        if state.get("active_state") != "active":
            details["configuration_error"] = "RustFS unit is not active after start; inspect the service journal"
    except Exception:
        pass
    raise CheckFailure(details)


def execute(request):
    parameters, action = request["parameters"], request["action"]
    configuration = settings(parameters)
    role = configuration["role"]
    host = configuration["hostname"]
    api = configuration["api_port"]
    if action == "install":
        return {"software": install(parameters)}
    if action == "version":
        software = built()
        if configuration["node_count"] > 1:
            versions = cluster_versions(configuration["hosts"], api)
            return {"software": software, "hosts": configuration["hosts"], "versions": versions}
        return {"software": software}
    if action == "configure":
        return {"configuration": configure(parameters)}
    if action == "check":
        return {"s3": check(request)}
    if role != "server" or action not in {"start", "stop", "status"}:
        raise ValueError("Unsupported RustFS action")
    if action == "status":
        observed = unit_observation(UNIT, None)
        if observed["active_state"] != "active":
            raise RuntimeError("RustFS is not active")
        return {"systemd": observed, "configuration_applied": configuration_applied(),
                "hosts": configuration["hosts"], "node_count": configuration["node_count"]}
    if action == "start":
        multi = configuration["node_count"] > 1
        checker = live if multi else health
        current = unit_observation(UNIT, None)
        if current["active_state"] == "active":
            if configuration_applied():
                try:
                    version = checker(host, api)
                    return {"systemd": current, "configuration_applied": True,
                            ("liveness" if multi else "health"): True, "version": version,
                            "hosts": configuration["hosts"],
                            "node_count": configuration["node_count"],
                            "readiness_pending": multi}
                except CheckFailure:
                    pass
            unit_observation(UNIT, "stop")
        observed = unit_observation(UNIT, "start")
        if multi:
            wait_live(host, api)
            return {"systemd": observed, "configuration_applied": True, "liveness": True,
                    "version": VERSION, "hosts": configuration["hosts"],
                    "node_count": configuration["node_count"], "readiness_pending": True}
        wait_ready(host, api)
        return {"systemd": observed, "configuration_applied": True, "health": True,
                "version": VERSION, "hosts": configuration["hosts"], "node_count": 1}
    if action == "stop":
        return {"systemd": unit_observation(UNIT, "stop")}
    raise ValueError("Unsupported RustFS action")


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
            observation["configuration_error"] = "RustFS operation failed at stage " + str(observation["stage"])
        else:
            observation["configuration_error"] = "RustFS operation failed"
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

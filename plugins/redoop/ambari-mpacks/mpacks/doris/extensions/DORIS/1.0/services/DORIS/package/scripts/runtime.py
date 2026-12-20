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
import platform
import re
import shutil
import socket
import time
from decimal import Decimal
from pathlib import Path

from doris_archive import install_archive
from managed_runtime import directory, host_value, no_links, owned_file, path_value, port_value, reload_units, result
from observations import atomic_json, unit_observation, validate_request
from verified_archive import verify_install

VERSION = "4.1.5"
SHA512 = "ec7660a4cef05ec9134914941bb6c2f3df0d5c19319b31469fdc1b0edb7da697f225669a3f31f749178b15df5ef2bfca0cd985726c1c029bbab133eb5cb371b6"
URL = "https://apache-doris-downloads.oss-accelerate.aliyuncs.com/apache-doris-4.1.5-bin-x64.tar.gz"
ARCHIVES = {
    "x86_64": {"url": URL, "sha512": SHA512, "prefix": "apache-doris-4.1.5-bin-x64",
               "compressed_bytes": 4323043285},
    "aarch64": {
        "url": "https://apache-doris-downloads.oss-accelerate.aliyuncs.com/apache-doris-4.1.5-bin-arm64.tar.gz",
        "sha512": "00ac18195fe23268276757cfd16e3a490e6dc7470348c553a5baf8f933aa0e7cd84c7a01fbe8fb3d5821686cff07242aef40436c553ebd3b4599ca3b49b35d3f",
        "prefix": "apache-doris-4.1.5-bin-arm64",
        "compressed_bytes": 4414472687,
    },
}
MACHINES = {"x86_64": "x86_64", "amd64": "x86_64", "aarch64": "aarch64", "arm64": "aarch64"}
REQUIRED = ["fe/bin/start_fe.sh", "fe/lib/doris-fe.jar", "fe/conf/fe.conf",
            "be/bin/start_be.sh", "be/lib/doris_be", "be/conf/be.conf"]
HOME = Path("/opt/ambari-mpacks/doris") / VERSION
CACHE = Path("/var/cache/ambari-mpacks")
DATA = Path("/var/lib/doris")
MAX_MAP_COUNT = Path("/proc/sys/vm/max_map_count")
SWAPS = Path("/proc/swaps")
EXPANDED_BYTES = 8 * 1024 ** 3
DATA_BYTES = 2 * 1024 ** 3


class CheckFailure(Exception):
    def __init__(self, stage, database="", cleanup=True, details=None):
        self.observation = {"stage": stage, "database": database, "cleanup": cleanup}
        if details:
            self.observation.update(details)


def architecture():
    if platform.system() != "Linux":
        raise ValueError("Doris requires Linux")
    machine = platform.machine()
    if machine not in MACHINES:
        raise ValueError("Unsupported Doris host architecture")
    return MACHINES[machine]


def distribution():
    return ARCHIVES[architecture()]


def settings(parameters):
    role = parameters["component"]
    if role not in {"fe", "be", "check"}:
        raise ValueError("Unknown Doris component")
    fe, be = host_value(parameters["fe_host"]), host_value(parameters["be_host"])
    host = host_value(parameters["hostname"])
    if role == "fe" and host != fe or role == "be" and host != be:
        raise ValueError("Doris component placement differs from the assigned host")
    ports = {key: port_value(parameters[key]) for key in (
        "fe_http_port", "fe_rpc_port", "fe_query_port", "fe_edit_log_port",
        "be_port", "be_http_port", "be_heartbeat_port", "be_brpc_port")}
    if fe == be and len(set(ports.values())) != len(ports):
        raise ValueError("Co-located Doris component ports must be distinct")
    java = path_value(parameters["java_home"], ("/usr/lib/jvm/",))
    java = path_value(str(java.resolve()), ("/usr/lib/jvm/",))
    no_links(java)
    release = java / "release"
    if not release.is_file() or not (java / "bin/java").is_file() or not re.search(
            r'^JAVA_VERSION="17\.[0-9.]+"$', release.read_text(), re.MULTILINE):
        raise ValueError("Doris " + VERSION + " requires Java 17")
    heap = parameters["fe_heap_size"]
    if not isinstance(heap, str) or not re.fullmatch(r"[2-9][0-9]*[gG]", heap):
        raise ValueError("Doris FE heap must be at least 2G")
    be_memory = parameters["be_memory_limit"]
    if not isinstance(be_memory, str) or not re.fullmatch(r"[2-9][0-9]*[gG]", be_memory):
        raise ValueError("Doris BE memory limit must be at least 2G")
    password = parameters["root_password"]
    if not isinstance(password, str) or not 12 <= len(password) <= 128 or "\x00" in password:
        raise ValueError("An explicit Doris root password is required")
    return role, fe, be, host, ports, java, heap.upper(), be_memory.upper(), password


def installed():
    selected = distribution()
    return verify_install(HOME, "doris", VERSION, selected["sha512"], REQUIRED)


def free_bytes(path):
    path = Path(path)
    while not path.exists():
        if path == path.parent:
            raise ValueError("Cannot determine free space for Doris")
        path = path.parent
    return shutil.disk_usage(str(path)).free


def require_space(selected):
    if HOME.exists():
        return
    cache = CACHE / ("doris-" + VERSION + ".tar.gz")
    needed = EXPANDED_BYTES + (0 if cache.is_file() else selected["compressed_bytes"])
    if free_bytes(HOME.parent) < needed:
        raise ValueError("Doris requires more free space for its software distribution")
    if free_bytes(DATA) < DATA_BYTES:
        raise ValueError("Doris requires at least 2 GiB free under /var/lib for metadata and storage")


def install(parameters):
    settings(parameters)
    selected = distribution()
    require_space(selected)
    return install_archive("doris", VERSION, parameters.get("binary_url") or selected["url"],
            selected["sha512"], selected["prefix"], REQUIRED,
            maximum_archive=5 * 1024 ** 3, maximum_expanded=16 * 1024 ** 3)


def _linked(destination, source):
    if destination.is_symlink():
        if destination.resolve() != source.resolve():
            raise ValueError("Doris runtime resource differs from its pinned archive")
    elif destination.exists():
        raise ValueError("Unowned Doris runtime resource exists")
    else:
        destination.symlink_to(source)


def host_address(host):
    addresses = sorted({row[4][0] for row in socket.getaddrinfo(host, None, family=socket.AF_INET)})
    if len(addresses) != 1:
        raise ValueError("Doris host must resolve to exactly one IPv4 address")
    return addresses[0]


def _update_java_options(line, heap):
    key, separator, value = line.partition("=")
    stripped = value.strip()
    if len(stripped) >= 2 and stripped.startswith('"') and stripped.endswith('"'):
        inner = stripped[1:-1]
        inner = re.sub(r"-Xmx[0-9]+[kKmMgG]", "-Xmx" + heap, inner)
        inner = re.sub(r"-Xms[0-9]+[kKmMgG]", "-Xms" + heap, inner)
        if "-Xmx" not in inner:
            inner += " -Xmx" + heap
        if "-Xms" not in inner:
            inner += " -Xms" + heap
        return key + separator + '"' + inner + '"'
    value = re.sub(r"-Xmx[0-9]+[kKmMgG]", "-Xmx" + heap, value)
    value = re.sub(r"-Xms[0-9]+[kKmMgG]", "-Xms" + heap, value)
    if "-Xmx" not in value:
        value = value.rstrip() + " -Xmx" + heap
    if "-Xms" not in value:
        value = value.rstrip() + " -Xms" + heap
    return key + separator + value


def apply_fe_heap(content, heap):
    lines, found = [], False
    for line in content.splitlines():
        if re.match(r"^[ \t]*JAVA_OPTS_FOR_JDK_17[ \t]*=", line):
            line = _update_java_options(line, heap)
            found = True
        lines.append(line)
    if not found:
        lines.append('JAVA_OPTS_FOR_JDK_17="-Xmx' + heap + ' -Xms' + heap + '"')
    return "\n".join(lines) + "\n"


def unit(name, user, executable, environment, working_directory, arguments=""):
    for value in (name, user):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", value):
            raise ValueError("Invalid systemd identity")
    lines = ["[Unit]", "Description=Ambari managed " + name, "After=network-online.target",
             "[Service]", "Type=simple", "User=" + user, "Group=" + user,
             "WorkingDirectory=" + str(working_directory)]
    for key, value in sorted(environment.items()):
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*", key) or any(c in str(value) for c in '\r\n\x00"\\%'):
            raise ValueError("Invalid systemd environment")
        lines.append('Environment="' + key + '=' + str(value) + '"')
    if not re.fullmatch(r"/[A-Za-z0-9_./-]+", str(executable)) or any(c in arguments for c in '\r\n\x00"%'):
        raise ValueError("Invalid service command")
    lines.extend(["ExecStart=" + str(executable) + (" " + arguments if arguments else ""),
                  "Restart=no", "TimeoutStopSec=90", "KillMode=control-group",
                  "SuccessExitStatus=143", "LimitNOFILE=655350", "LimitNPROC=65536",
                  "UMask=0027", ""])
    owned_file(Path("/etc/systemd/system") / name, "\n".join(lines))


def configure(parameters):
    from native_config import properties
    role, fe, be, host, ports, java, heap, be_memory, password = settings(parameters)
    if role == "check":
        raise ValueError("A service check cannot configure Doris")
    installed()
    for path in (DATA, DATA / role, DATA / role / "bin", DATA / role / "conf",
                 DATA / role / "log", DATA / "fe/meta", DATA / "be/storage"):
        directory(path, "doris")
    if role == "be":
        require_be_host()
    stage = DATA / role
    source = HOME / role
    script_name = "start_" + role + ".sh"
    script = stage / "bin" / script_name
    owned_file(script, (source / "bin" / script_name).read_text(), "doris", 0o750)
    for item in source.iterdir():
        if item.name in {"bin", "conf", "log", "storage", "meta", "doris-meta"}:
            continue
        _linked(stage / item.name, item)
    for item in (source / "conf").rglob("*"):
        relative = item.relative_to(source / "conf")
        if str(relative) in {"fe.conf", "be.conf"}:
            continue
        if item.is_symlink():
            raise ValueError("Unexpected Doris configuration resource")
        target = stage / "conf" / relative
        if item.is_dir():
            directory(target, "doris")
        elif item.is_file():
            owned_file(target, item.read_text(), "doris")
        else:
            raise ValueError("Unexpected Doris configuration resource")
    if role == "fe":
        values = {"JAVA_HOME": str(java), "JAVA_OPTS": "-Xmx" + heap,
                  "LOG_DIR": str(stage / "log"), "meta_dir": str(DATA / "fe/meta"),
                  "priority_networks": host_address(fe) + "/32",
                  "http_port": ports["fe_http_port"], "rpc_port": ports["fe_rpc_port"],
                  "query_port": ports["fe_query_port"], "edit_log_port": ports["fe_edit_log_port"]}
        marker = DATA / "fe/identity.json"
        no_links(marker)
        identity = {"schema_version": 1, "version": VERSION, "fe_host": fe,
                    "root_password_sha256": hashlib.sha256(password.encode()).hexdigest()}
        if marker.exists():
            if any(json.loads(marker.read_text()).get(key) != value for key, value in identity.items()):
                raise ValueError("Doris FE identity differs from its retained metadata")
        elif any((DATA / "fe/meta").iterdir()):
            raise ValueError("Unowned Doris FE metadata exists")
        else:
            atomic_json(marker, dict(identity, phase="PENDING"))
    else:
        values = {"JAVA_HOME": str(java), "LOG_DIR": str(stage / "log"),
                  "storage_root_path": str(DATA / "be/storage"), "mem_limit": be_memory,
                  "priority_networks": host_address(be) + "/32",
                  "be_port": ports["be_port"], "webserver_port": ports["be_http_port"],
                  "heartbeat_service_port": ports["be_heartbeat_port"], "brpc_port": ports["be_brpc_port"]}
    config = source / "conf" / (role + ".conf")
    values = properties(parameters, "doris-" + role, values)
    if hasattr(values, "source"):
        if not values.source.strip():
            raise ValueError("Doris " + role.upper() + " configuration content must not be empty")
    # Remove replaced keys, preserving upstream comments and version-specific JVM defaults.
    lines = "\n".join(line for line in config.read_text().splitlines()
                      if line.split("=", 1)[0].strip() not in values)
    if hasattr(values, "source"):
        lines += "\n" + values.source.rstrip() + "\n"
        lines += "".join(key + " = " + str(value) + "\n" for key, value in values.items() if key not in values.explicit)
    else:
        lines += "\n" + "".join(key + " = " + str(value) + "\n" for key, value in values.items())
    if re.search(r"\{\{[^}\r\n]+\}\}", lines):
        raise ValueError("Unresolved Doris configuration placeholder")
    if role == "fe":
        lines = apply_fe_heap(lines, heap)
    owned_file(stage / "conf" / (role + ".conf"), lines, "doris")
    unit("ambari-doris-" + role + ".service", "doris", Path("/bin/bash"),
         {"JAVA_HOME": str(java)}, stage, str(script))
    reload_units()
    target_host = fe if role == "fe" else be
    return {"role": role, "host": host, "metadata": str(DATA / "fe/meta"),
            "storage": str(DATA / "be/storage"),
            "configuration_applied": configuration_applied(role, target_host)}


def connection(host, port, password):
    import pymysql
    return pymysql.connect(host=host, port=port, user="root", password=password,
                           connect_timeout=10, read_timeout=20, write_timeout=20, autocommit=True)


def query(connection, sql, parameters=None):
    with connection.cursor() as cursor:
        cursor.execute(sql, parameters)
        columns = [item[0] for item in cursor.description] if cursor.description else []
        rows = [dict(zip(columns, row)) for row in cursor.fetchall()] if columns else []
    return rows


def _addresses(host):
    values = {host}
    values.update(row[4][0] for row in socket.getaddrinfo(host, None, family=socket.AF_INET))
    return values


def version_matches(value):
    return isinstance(value, str) and re.search(
        r"(?<![0-9.])" + re.escape(VERSION) + r"(?![0-9.])", value) is not None


def validate_nodes(frontends, backends, fe, be, ports):
    if len(frontends) != 1 or len(backends) != 1:
        raise ValueError("Doris FE/BE inventory is missing or ambiguous")
    frontend, backend = frontends[0], backends[0]
    if (frontend.get("Host") not in _addresses(fe) or frontend.get("Alive") not in (True, "true")
            or frontend.get("IsMaster") not in (True, "true")
            or str(frontend.get("EditLogPort")) != str(ports["fe_edit_log_port"])
            or str(frontend.get("HttpPort")) != str(ports["fe_http_port"])
            or str(frontend.get("QueryPort")) != str(ports["fe_query_port"])
            or str(frontend.get("RpcPort")) != str(ports["fe_rpc_port"])
            or not version_matches(frontend.get("Version"))):
        raise ValueError("Doris FE identity, version or readiness differs")
    if (backend.get("Host") not in _addresses(be) or backend.get("Alive") not in (True, "true")
            or str(backend.get("HeartbeatPort")) != str(ports["be_heartbeat_port"])
            or str(backend.get("HttpPort")) != str(ports["be_http_port"])
            or str(backend.get("BePort")) != str(ports["be_port"])
            or str(backend.get("BrpcPort")) != str(ports["be_brpc_port"])
            or not version_matches(backend.get("Version"))):
        raise ValueError("Doris BE identity, version or readiness differs")
    return {"fe": frontend["Host"], "be": backend["Host"],
            "be_heartbeat_port": ports["be_heartbeat_port"],
            "fe_version": frontend["Version"], "be_version": backend["Version"]}


def _normalized(value):
    return str(value).strip().rstrip("/")


def validate_configuration(client, be, ports):
    frontend = {}
    for row in query(client, "SHOW FRONTEND CONFIG"):
        if isinstance(row, dict):
            frontend[row.get("Key")] = row.get("Value")
    expected_fe = {"http_port": str(ports["fe_http_port"]),
                   "rpc_port": str(ports["fe_rpc_port"]),
                   "query_port": str(ports["fe_query_port"]),
                   "edit_log_port": str(ports["fe_edit_log_port"]),
                   "meta_dir": str(DATA / "fe/meta")}
    for key, value in expected_fe.items():
        if key not in frontend or _normalized(frontend[key]) != _normalized(value):
            raise ValueError("Doris FE configuration has not been applied")
    backend = {}
    addresses = _addresses(be)
    for row in query(client, "SHOW BACKEND CONFIG"):
        if isinstance(row, dict) and row.get("Host") in addresses:
            backend[row.get("Key")] = row.get("Value")
    expected_be = {"be_port": str(ports["be_port"]),
                   "webserver_port": str(ports["be_http_port"]),
                   "heartbeat_service_port": str(ports["be_heartbeat_port"]),
                   "brpc_port": str(ports["be_brpc_port"]),
                   "storage_root_path": str(DATA / "be/storage")}
    for key, value in expected_be.items():
        if key not in backend or _normalized(backend[key]) != _normalized(value):
            raise ValueError("Doris BE configuration has not been applied")
    return {"fe": sorted(expected_fe), "be": sorted(expected_be)}


def bootstrap_fe(parameters):
    import pymysql
    role, fe, be, host, ports, java, heap, be_memory, password = settings(parameters)
    marker = DATA / "fe/identity.json"
    if not marker.is_file():
        raise ValueError("Doris FE has no owned initialization marker")
    identity = json.loads(marker.read_text())
    expected = {"schema_version": 1, "version": VERSION, "fe_host": fe,
                "root_password_sha256": hashlib.sha256(password.encode()).hexdigest()}
    if any(identity.get(key) != value for key, value in expected.items()) or identity.get("phase") not in {"PENDING", "COMPLETE"}:
        raise ValueError("Invalid Doris FE initialization phase")
    deadline = time.monotonic() + 180
    while True:
        try:
            authenticated = connection(fe, ports["fe_query_port"], password)
            authenticated.close()
            atomic_json(marker, dict(identity, phase="COMPLETE"))
            return {"administrator": "root", "phase": "COMPLETE"}
        except pymysql.err.OperationalError as error:
            code = error.args[0] if error.args and type(error.args[0]) is int else None
            if code == 1045 and identity["phase"] == "PENDING":
                break
            if code not in {2003, 2006}:
                raise
            if time.monotonic() >= deadline:
                break
            time.sleep(3)
    if identity["phase"] == "COMPLETE":
        raise RuntimeError("Retained Doris root credential no longer authenticates")
    unauthenticated = connection(fe, ports["fe_query_port"], "")
    try:
        with unauthenticated.cursor() as cursor:
            cursor.execute("SET PASSWORD = PASSWORD(%s)", (password,))
    finally:
        unauthenticated.close()
    authenticated = connection(fe, ports["fe_query_port"], password)
    authenticated.close()
    atomic_json(marker, dict(identity, phase="COMPLETE"))
    return {"administrator": "root", "phase": "COMPLETE"}


def register_be(parameters):
    role, fe, be, host, ports, java, heap, be_memory, password = settings(parameters)
    client = connection(fe, ports["fe_query_port"], password)
    try:
        backends = query(client, "SHOW BACKENDS")
        if not backends:
            endpoint = be + ":" + str(ports["be_heartbeat_port"])
            query(client, 'ALTER SYSTEM ADD BACKEND "' + endpoint + '"')
        elif len(backends) != 1 or backends[0].get("Host") not in _addresses(be) or str(
                backends[0].get("HeartbeatPort")) != str(ports["be_heartbeat_port"]):
            raise ValueError("Existing Doris BE assignment differs from the selected host")
        deadline = time.monotonic() + 180
        while True:
            observed = query(client, "SHOW BACKENDS")
            if len(observed) == 1 and observed[0].get("Host") in _addresses(be) and observed[0].get("Alive") in (True, "true"):
                return {"host": observed[0]["Host"], "heartbeat_port": ports["be_heartbeat_port"],
                        "alive": True}
            if time.monotonic() >= deadline:
                raise RuntimeError("Doris BE registration remains unresolved")
            time.sleep(3)
    finally:
        client.close()


def configuration_path(role):
    return DATA / role / "conf" / (role + ".conf")


def configuration_digest(role):
    path = configuration_path(role)
    no_links(path)
    if not path.is_file():
        raise ValueError("Doris configuration is not installed")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def applied_marker(role):
    return DATA / role / "applied.json"


def mark_applied(role, host):
    atomic_json(applied_marker(role), {"schema_version": 1, "role": role, "host": host,
                 "version": VERSION, "configuration_sha256": configuration_digest(role)})


def configuration_applied(role, host):
    try:
        marker = json.loads(applied_marker(role).read_text())
        digest = configuration_digest(role)
    except (OSError, ValueError):
        return False
    return (isinstance(marker, dict) and type(marker.get("schema_version")) is int
            and marker["schema_version"] == 1 and marker.get("role") == role
            and marker.get("host") == host and marker.get("version") == VERSION
            and isinstance(marker.get("configuration_sha256"), str)
            and re.fullmatch(r"[0-9a-f]{64}", marker["configuration_sha256"]) is not None
            and marker["configuration_sha256"] == digest)


def require_be_host():
    try:
        maximum = int(MAX_MAP_COUNT.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        raise ValueError("Cannot determine vm.max_map_count for Doris BE")
    if maximum < 2000000:
        raise ValueError("Doris BE requires vm.max_map_count >= 2000000")
    try:
        swaps = [line for line in SWAPS.read_text(encoding="utf-8").splitlines()[1:] if line.strip()]
    except OSError:
        raise ValueError("Cannot determine swap configuration for Doris BE")
    if swaps:
        raise ValueError("Doris BE requires swap to be disabled")
    return {"max_map_count": maximum, "swap_enabled": False}


def assert_ports_free(ports):
    for port in sorted(set(ports)):
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.settimeout(1)
            probe.bind(("0.0.0.0", port))
        except OSError:
            raise ValueError("Doris TCP port is already in use: " + str(port))
        finally:
            probe.close()


def check(request):
    role, fe, be, host, ports, java, heap, be_memory, password = settings(request["parameters"])
    try:
        client = connection(fe, ports["fe_query_port"], password)
    except Exception as error:
        raise CheckFailure("authentication", details={
            "host": fe, "port": ports["fe_query_port"], "component": "check",
            "error_type": type(error).__name__,
            "configuration_error": "Doris root authentication failed on the assigned FE"})
    name = "ambari_mpack_" + request["execution_id"].replace("-", "")
    stage, created, cleanup, failure, failure_type = "configuration", False, True, False, None
    try:
        for target_role, target_host in (("fe", fe), ("be", be)):
            if host == target_host and not configuration_applied(target_role, target_host):
                raise ValueError("Doris " + target_role.upper() + " saved configuration has not been applied")
        stage = "inventory"
        frontends = query(client, "SHOW FRONTENDS")
        backends = query(client, "SHOW BACKENDS")
        nodes = validate_nodes(frontends, backends, fe, be, ports)
        validate_configuration(client, be, ports)
        stage = "create"
        query(client, "CREATE DATABASE " + name)
        created = True
        query(client, "CREATE TABLE " + name + ".probe (id INT, value INT) ENGINE=OLAP DUPLICATE KEY(id) "
              'DISTRIBUTED BY HASH(id) BUCKETS 1 PROPERTIES ("replication_num"="1")')
        stage = "write"
        query(client, "INSERT INTO " + name + ".probe VALUES (1, 42)")
        stage = "read"
        rows = query(client, "SELECT COUNT(*) AS row_count, SUM(value) AS value_sum FROM " + name + ".probe")
        if (len(rows) != 1 or type(rows[0].get("row_count")) is not int or rows[0]["row_count"] != 1
                or type(rows[0].get("value_sum")) not in (int, Decimal)
                or rows[0]["value_sum"] != 42):
            raise ValueError("Doris operation-owned table result differs")
    except Exception as error:
        failure = True
        failure_type = type(error).__name__
    finally:
        if created:
            try:
                query(client, "DROP DATABASE " + name)
                listed = query(client, "SHOW DATABASES")
                cleanup = not any(name in row.values() for row in listed)
            except Exception:
                cleanup = False
        client.close()
    if failure or not cleanup:
        details = {"host": fe, "port": ports["fe_query_port"], "component": "check",
                   "configuration_error": "Doris service check failed at stage " + stage}
        if failure_type:
            details["error_type"] = failure_type
        raise CheckFailure(stage if cleanup else "cleanup", name, cleanup, details)
    return {"database": name, "row_count": 1, "value_sum": 42, "nodes": nodes, "cleanup": True}


def execute(request):
    parameters, action = request["parameters"], request["action"]
    role, fe, be, host, ports, java, heap, be_memory, password = settings(parameters)
    if action == "install":
        return {"software": install(parameters)}
    if action == "version":
        return {"software": installed()}
    if action == "configure":
        return {"configuration": configure(parameters)}
    if action == "check":
        return {"query": check(request)}
    if role not in {"fe", "be"} or action not in {"start", "stop", "status"}:
        raise ValueError("Unsupported Doris action")
    unit_name = "ambari-doris-" + role + ".service"
    target_host = fe if role == "fe" else be
    if action == "status":
        observed = unit_observation(unit_name, None)
        if observed["active_state"] != "active":
            raise RuntimeError("Doris component is not active")
        if role == "fe":
            marker = DATA / "fe/identity.json"
            no_links(marker)
            identity = json.loads(marker.read_text()) if marker.is_file() else {}
            if (identity.get("phase") != "COMPLETE" or identity.get("fe_host") != fe
                    or identity.get("root_password_sha256") != hashlib.sha256(password.encode()).hexdigest()):
                raise RuntimeError("Doris FE initialization is unresolved")
        return {"systemd": observed,
                "configuration_applied": configuration_applied(role, target_host)}
    if action == "stop":
        return {"systemd": unit_observation(unit_name, "stop"), "data_removed": False}
    current = unit_observation(unit_name, None)
    if current["active_state"] == "active" and configuration_applied(role, target_host):
        registration = bootstrap_fe(parameters) if role == "fe" else register_be(parameters)
        return {"systemd": current, "registration": registration, "configuration_applied": True}
    if current["active_state"] == "active":
        unit_observation(unit_name, "stop")
    if role == "be":
        require_be_host()
    if role == "fe":
        selected_ports = [ports[key] for key in ("fe_http_port", "fe_rpc_port", "fe_query_port", "fe_edit_log_port")]
    else:
        selected_ports = [ports[key] for key in ("be_port", "be_http_port", "be_heartbeat_port", "be_brpc_port")]
    assert_ports_free(selected_ports)
    observed = unit_observation(unit_name, "start")
    registration = bootstrap_fe(parameters) if role == "fe" else register_be(parameters)
    mark_applied(role, target_host)
    return {"systemd": observed, "registration": registration, "configuration_applied": True}


def main():
    import sys
    request = validate_request(json.loads(Path(sys.argv[1]).read_text()))
    try:
        value = result(request, "APPLIED", execute(request))
    except CheckFailure as error:
        value = result(request, "UNRESOLVED", error.observation)
        atomic_json(sys.argv[2], value)
        raise SystemExit(1)
    except Exception as error:
        value = result(request, "UNRESOLVED", {"error_type": type(error).__name__})
        atomic_json(sys.argv[2], value)
        raise SystemExit(1)
    atomic_json(sys.argv[2], value)


if __name__ == "__main__":
    main()

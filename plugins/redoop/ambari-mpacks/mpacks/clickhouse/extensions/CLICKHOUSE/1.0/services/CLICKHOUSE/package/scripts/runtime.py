"""Ambari ClickHouse lifecycle runtime.

Installs the pinned upstream archive, renders native config.xml/users.xml,
and supervises one ClickHouse server with a systemd unit. Credentials come
from the Ambari configuration on each request and are never written to
observations.
"""

import hashlib
import json
import os
import platform
import pwd
import re
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from content_files import transaction
from managed_runtime import directory, no_links, owned_file, reload_units, result, unit
from observations import atomic_json, platform_identity, unit_observation, validate_request
import clickhouse_archive
import clickhouse_config as cfg

VERSION = cfg.VERSION
HOME = cfg.INSTALL_HOME
BINARY = cfg.BINARY
CONFIG = cfg.CONFIG
USERS = cfg.USERS
CONF_DIR = cfg.CONF_DIR
RUNTIME = cfg.RUNTIME
MARKER = cfg.MARKER
LAUNCHER = cfg.LAUNCHER
UNIT = cfg.UNIT
MAX_RESPONSE = 1024 * 1024
HEALTH_TIMEOUT = 120
UNMANAGED_BINARIES = (
    "/usr/bin/clickhouse",
    "/usr/bin/clickhouse-server",
    "/usr/bin/clickhouse-client",
    "/usr/bin/clickhouse-extract-from-config",
    "/usr/local/bin/clickhouse",
)
UNMANAGED_UNITS = (
    "/etc/systemd/system/clickhouse-server.service",
    "/usr/lib/systemd/system/clickhouse-server.service",
    "/lib/systemd/system/clickhouse-server.service",
)
UNMANAGED_CONFIGS = (
    "/etc/clickhouse-server/config.xml",
    "/etc/clickhouse-server/users.xml",
)


class AuthenticationError(RuntimeError):
    pass


def require_platform():
    if platform.system() != "Linux" or platform.machine() not in ("x86_64", "amd64"):
        raise RuntimeError("This ClickHouse definition supports only Linux x86_64")
    if platform_identity() != ("rocky", "8"):
        raise RuntimeError("This ClickHouse definition supports only Rocky Linux 8")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def installed_identity():
    return clickhouse_archive.verify_install()


def _command_output(arguments, timeout=30):
    try:
        completed = subprocess.run(
            [str(BINARY)] + list(arguments), stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, timeout=timeout, check=False,
        )
    except OSError as error:
        raise RuntimeError("ClickHouse binary is not executable: " + type(error).__name__)
    text = (completed.stdout or b"").decode("utf-8", "replace")
    if completed.returncode != 0:
        text += "\n" + (completed.stderr or b"").decode("utf-8", "replace")
    return completed.returncode, text


def binary_version():
    for arguments in (("--version",), ("server", "--version")):
        code, text = _command_output(arguments)
        if code == 0 and VERSION in text:
            line = next((item.strip() for item in text.splitlines() if item.strip()), "")
            return line[:200]
    raise RuntimeError(
        "Installed ClickHouse binary does not report version " + VERSION
    )


def check_unmanaged():
    for path in UNMANAGED_BINARIES + UNMANAGED_UNITS + UNMANAGED_CONFIGS:
        candidate = Path(path)
        if candidate.exists() or candidate.is_symlink():
            raise RuntimeError(
                "An unmanaged ClickHouse installation was found at " + path
                + "; this package will not take it over"
            )


def ensure_owned_directory(path, mode):
    path = Path(path)
    no_links(path)
    marker = path / cfg.OWNERSHIP_MARKER
    if path.exists():
        if not path.is_dir():
            raise RuntimeError("Managed ClickHouse path is not a directory: " + str(path))
        if marker.is_symlink():
            raise RuntimeError("ClickHouse ownership marker is a symlink")
        if marker.exists():
            try:
                payload = json.loads(marker.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raise RuntimeError("ClickHouse ownership marker is invalid: " + str(path))
            if (not isinstance(payload, dict) or type(payload.get("schema_version")) is not int
                    or payload.get("schema_version") != 1
                    or payload.get("service") != "clickhouse"
                    or payload.get("path") != str(path)):
                raise RuntimeError("ClickHouse ownership marker is invalid: " + str(path))
        elif any(path.iterdir()):
            raise RuntimeError(
                "ClickHouse directory is not empty and was not created by this service: "
                + str(path)
            )
    else:
        path.mkdir(parents=True, mode=mode)
    account = pwd.getpwnam("clickhouse")
    os.chown(str(path), account.pw_uid, account.pw_gid)
    os.chmod(str(path), mode)
    if not marker.exists():
        payload = {
            "schema_version": 1,
            "service": "clickhouse",
            "path": str(path),
        }
        owned_file(marker, json.dumps(payload, sort_keys=True) + "\n", "clickhouse", 0o640)
    return path


def ensure_runtime_directories(values):
    data_directory = Path(values["data_directory"])
    ensure_owned_directory(data_directory, 0o750)
    ensure_owned_directory(Path(values["log_directory"]), 0o750)
    ensure_owned_directory(CONF_DIR, 0o750)
    for name in ("data", "tmp", "user_files", "format_schemas", "access"):
        directory(data_directory / name, "clickhouse", 0o700)
    return {
        "data_directory": str(data_directory),
        "log_directory": values["log_directory"],
        "config_directory": str(CONF_DIR),
    }


def _unit_python():
    from observations import observer_python
    return observer_python()


def write_unit(values):
    unit(UNIT, "clickhouse", _unit_python(), {"PYTHONDONTWRITEBYTECODE": "1"},
         values["data_directory"], str(LAUNCHER))
    dropin = Path("/etc/systemd/system") / (UNIT + ".d")
    directory(dropin, "root", 0o755)
    owned_file(dropin / "limits.conf", "[Service]\nLimitNOFILE=1048576\n", "root", 0o644)
    reload_units()


def runtime_document(values, config_content, users_content, configuration_digest):
    return {
        "schema_version": 1,
        "service": "clickhouse",
        "version": VERSION,
        "home": str(HOME),
        "binary": str(BINARY),
        "config": str(CONFIG),
        "users": str(USERS),
        "data_directory": values["data_directory"],
        "command": [str(BINARY), "server", "--config-file=" + str(CONFIG)],
        "config_sha256": sha256(config_content.encode("utf-8")),
        "users_sha256": sha256(users_content.encode("utf-8")),
        "configuration_sha256": configuration_digest,
    }


def write_runtime(values, config_content, users_content, configuration_digest):
    runtime = runtime_document(values, config_content, users_content, configuration_digest)
    owned_file(RUNTIME, json.dumps(runtime, sort_keys=True) + "\n", "clickhouse", 0o600)
    owned_file(
        LAUNCHER, Path(__file__).with_name("launcher.py").read_text(encoding="utf-8"),
        "root", 0o755,
    )
    write_unit(values)
    return runtime


def validate_native(config_path, users_path):
    for path, key, label in (
        (config_path, "path", "ClickHouse config.xml"),
        (users_path, "users", "ClickHouse users.xml"),
    ):
        try:
            completed = subprocess.run(
                [str(BINARY), "extract-from-config", "--config-file", str(path),
                 "--key", key],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60, check=False,
            )
        except OSError as error:
            raise RuntimeError(label + " validation command could not start: "
                               + type(error).__name__)
        if completed.returncode != 0:
            detail = (completed.stderr or b"").decode("utf-8", "replace").strip()
            if len(detail) > 300:
                detail = detail[-300:]
            raise RuntimeError(label + " was rejected by ClickHouse: " + detail)


def configure(values, parameters):
    installed_identity()
    directories = ensure_runtime_directories(values)
    config_content, users_content, configuration_digest = cfg.render_configuration(
        values, parameters
    )

    def validate_staged(staged):
        cfg.validate_config(
            staged["config.xml"].read_text(encoding="utf-8"), values, configuration_digest
        )
        cfg.validate_users(staged["users.xml"].read_text(encoding="utf-8"), values)
        validate_native(staged["config.xml"], staged["users.xml"])

    with transaction(
        CONF_DIR, {"config.xml": config_content, "users.xml": users_content},
        validate_staged, "clickhouse",
    ):
        runtime = write_runtime(
            values, config_content, users_content, configuration_digest
        )
    return {
        "host": values["hostname"],
        "assigned_hosts": list(values["server_hosts"]),
        "zookeeper_hosts": list(values["zookeeper_hosts"]),
        "tcp_port": values["tcp_port"],
        "http_port": values["http_port"],
        "interserver_http_port": values["interserver_http_port"],
        "directories": directories,
        "configuration_sha256": runtime["configuration_sha256"],
        "configuration_applied": configuration_applied(),
    }


def configuration_applied():
    try:
        runtime_bytes = RUNTIME.read_bytes()
        runtime = json.loads(runtime_bytes.decode("utf-8"))
        marker = json.loads(MARKER.read_text(encoding="utf-8"))
        config_bytes = CONFIG.read_bytes()
        users_bytes = USERS.read_bytes()
    except (OSError, ValueError):
        return False
    return (
        isinstance(marker, dict)
        and type(marker.get("schema_version")) is int
        and marker.get("schema_version") == 1
        and marker.get("runtime_sha256") == sha256(runtime_bytes)
        and isinstance(runtime, dict)
        and runtime.get("service") == "clickhouse"
        and runtime.get("version") == VERSION
        and runtime.get("config_sha256") == sha256(config_bytes)
        and runtime.get("users_sha256") == sha256(users_bytes)
    )


def check_local(values, parameters):
    software = installed_identity()
    config_content, users_content, expected = cfg.render_configuration(values, parameters)
    try:
        runtime_bytes = RUNTIME.read_bytes()
        runtime = json.loads(runtime_bytes.decode("utf-8"))
        marker = json.loads(MARKER.read_text(encoding="utf-8"))
        config_bytes = CONFIG.read_bytes()
        users_bytes = USERS.read_bytes()
    except (OSError, ValueError) as error:
        raise RuntimeError(
            "ClickHouse local installation is incomplete on %s: %s"
            % (values["hostname"], type(error).__name__)
        )
    if runtime.get("configuration_sha256") != expected:
        raise RuntimeError(
            "ClickHouse has saved configuration that has not been applied on %s; "
            "restart the service" % values["hostname"]
        )
    if (runtime.get("config_sha256") != sha256(config_bytes)
            or runtime.get("users_sha256") != sha256(users_bytes)):
        raise RuntimeError(
            "ClickHouse configuration files differ from the saved runtime on %s; "
            "restart the service" % values["hostname"]
        )
    if (not isinstance(marker, dict)
            or marker.get("runtime_sha256") != sha256(runtime_bytes)):
        raise RuntimeError(
            "ClickHouse has not loaded the saved runtime configuration on %s; "
            "restart the service" % values["hostname"]
        )
    observed = unit_observation(UNIT, None)
    if observed.get("active_state") != "active":
        raise RuntimeError("ClickHouse systemd unit is not active on %s" % values["hostname"])
    return software


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _describe(body, limit=300):
    text = body.decode("utf-8", "replace").strip()
    return text[-limit:] if len(text) > limit else text


def query(host, port, statement, values, timeout=15):
    url = "http://%s:%d/?%s" % (
        host, port, urllib.parse.urlencode({"query": statement})
    )
    request = urllib.request.Request(url, headers={
        "Accept": "text/plain",
        "X-ClickHouse-User": cfg.READONLY_USER,
        "X-ClickHouse-Key": values["clickhouse_readonly_password"],
    })
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            payload = response.read(MAX_RESPONSE + 1)
            if len(payload) > MAX_RESPONSE:
                raise RuntimeError("ClickHouse response exceeded its size limit")
            return response.getcode(), payload
    except urllib.error.HTTPError as error:
        try:
            payload = error.read(MAX_RESPONSE + 1)
        finally:
            error.close()
        if len(payload) > MAX_RESPONSE:
            raise RuntimeError("ClickHouse response exceeded its size limit")
        if error.code in (401, 403):
            raise AuthenticationError(
                "ClickHouse rejected the configured read-only credential for %s on %s:%d"
                % (cfg.READONLY_USER, host, port)
            )
        raise RuntimeError(
            "ClickHouse returned HTTP %d on %s:%d: %s"
            % (error.code, host, port, _describe(payload))
        )
    except (urllib.error.URLError, OSError) as error:
        raise RuntimeError(
            "ClickHouse endpoint %s:%d is unreachable (%s)" % (host, port, type(error).__name__)
        )


def health(host, port, values):
    status, payload = query(
        host, port, "SELECT version(), currentUser() FORMAT TabSeparatedRaw", values
    )
    if status != 200:
        raise RuntimeError("ClickHouse identity query returned HTTP %d on %s:%d"
                           % (status, host, port))
    text = payload.decode("utf-8", "replace").strip()
    lines = text.splitlines()
    if not lines:
        raise RuntimeError("ClickHouse identity query returned no rows on %s:%d" % (host, port))
    fields = lines[0].split("\t")
    if len(fields) < 2:
        raise RuntimeError("ClickHouse identity query returned an unexpected row on %s:%d"
                           % (host, port))
    version, user = fields[0].strip(), fields[1].strip()
    if version != VERSION:
        raise RuntimeError(
            "ClickHouse on %s:%d reports version %s, expected %s"
            % (host, port, version, VERSION)
        )
    if user != cfg.READONLY_USER:
        raise RuntimeError(
            "ClickHouse on %s:%d authenticated the checks as %s, expected %s"
            % (host, port, user, cfg.READONLY_USER)
        )
    return version, user


def server_max_memory(host, port, values):
    status, payload = query(
        host, port,
        "SELECT value FROM system.server_settings WHERE name = 'max_server_memory_usage' "
        "FORMAT TabSeparatedRaw",
        values,
    )
    if status != 200:
        raise RuntimeError("ClickHouse server settings query returned HTTP %d on %s:%d"
                           % (status, host, port))
    text = payload.decode("utf-8", "replace").strip()
    if not text:
        raise RuntimeError(
            "ClickHouse on %s:%d did not expose max_server_memory_usage" % (host, port)
        )
    try:
        observed = int(text)
    except ValueError:
        raise RuntimeError(
            "ClickHouse on %s:%d returned a noninteger max_server_memory_usage" % (host, port)
        )
    if observed != values["max_server_memory_bytes"]:
        raise RuntimeError(
            "ClickHouse on %s:%d has max_server_memory_usage=%d, expected %d; "
            "the saved configuration is not applied, restart the service"
            % (host, port, observed, values["max_server_memory_bytes"])
        )
    return observed


def assert_running(host, port, values):
    version, user = health(host, port, values)
    memory = server_max_memory(host, port, values)
    return version, user, memory


def wait_ready(host, port, values, seconds=HEALTH_TIMEOUT):
    deadline = time.monotonic() + seconds
    last = None
    while time.monotonic() <= deadline:
        try:
            return assert_running(host, port, values)
        except AuthenticationError:
            raise
        except RuntimeError as error:
            last = error
        time.sleep(1)
    if last is not None:
        raise RuntimeError(
            "ClickHouse did not become ready on %s:%d: %s" % (host, port, last)
        )
    raise RuntimeError("ClickHouse did not become ready on %s:%d" % (host, port))


def port_available(port):
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind(("0.0.0.0", port))
        return True
    except OSError:
        return False
    finally:
        probe.close()


def local_connect_host(values):
    listen = values["listen_host"]
    if listen in ("0.0.0.0", "::"):
        return "127.0.0.1"
    if listen in ("127.0.0.1", "::1", "localhost"):
        return listen
    return values["hostname"]


def start_service(values):
    current = unit_observation(UNIT, None)
    if current.get("active_state") == "active":
        if configuration_applied():
            try:
                version, user, memory = assert_running(
                    local_connect_host(values), values["http_port"], values
                )
            except AuthenticationError:
                raise
            except RuntimeError:
                pass
            else:
                return {
                    "systemd": current, "health": True, "version": version,
                    "current_user": user, "max_server_memory_usage": memory,
                    "configuration_applied": True,
                }
        unit_observation(UNIT, "stop")
    for port in (values["tcp_port"], values["http_port"], values["interserver_http_port"]):
        if not port_available(port):
            raise RuntimeError(
                "ClickHouse port %d is already in use on this host" % port
            )
    observed = unit_observation(UNIT, "start")
    version, user, memory = wait_ready(
        local_connect_host(values), values["http_port"], values
    )
    if not configuration_applied():
        raise RuntimeError("ClickHouse started without the saved runtime configuration")
    return {
        "systemd": observed, "health": True, "version": version,
        "current_user": user, "max_server_memory_usage": memory,
        "configuration_applied": True,
    }


def stop_service():
    try:
        current = unit_observation(UNIT, None)
    except RuntimeError:
        return {"unit": UNIT, "active_state": "inactive", "job": {}}
    if current.get("active_state") == "inactive":
        return current
    return unit_observation(UNIT, "stop")


def macro_digest(host, port, values):
    status, payload = query(
        host, port,
        "SELECT substitution FROM system.macros WHERE macro = 'ambari_config_digest' "
        "FORMAT TabSeparatedRaw",
        values,
    )
    if status != 200:
        raise RuntimeError("ClickHouse macro query returned HTTP %d on %s:%d"
                           % (status, host, port))
    lines = payload.decode("utf-8", "replace").strip().splitlines()
    if not lines or not lines[0].strip():
        raise RuntimeError(
            "ClickHouse on %s:%d did not expose ambari_config_digest" % (host, port)
        )
    digest = lines[0].strip()
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise RuntimeError(
            "ClickHouse on %s:%d returned an invalid ambari_config_digest" % (host, port)
        )
    return digest


def cluster_members(host, port, values):
    status, payload = query(
        host, port,
        "SELECT host_name, port, shard_num, replica_num FROM system.clusters "
        "WHERE cluster = '%s' ORDER BY shard_num, replica_num FORMAT TabSeparatedRaw"
        % cfg.CLUSTER_NAME,
        values,
    )
    if status != 200:
        raise RuntimeError("ClickHouse cluster query returned HTTP %d on %s:%d"
                           % (status, host, port))
    rows = []
    for line in payload.decode("utf-8", "replace").splitlines():
        if not line.strip():
            continue
        fields = line.split("\t")
        if len(fields) < 4:
            raise RuntimeError("ClickHouse returned an invalid system.clusters row on %s:%d"
                               % (host, port))
        rows.append((fields[0].strip(), fields[1].strip(), fields[2].strip(),
                     fields[3].strip()))
    expected_hosts = set(values["server_hosts"])
    observed_hosts = {row[0] for row in rows}
    if observed_hosts != expected_hosts:
        raise RuntimeError(
            "ClickHouse cluster membership on %s:%d differs from the assigned hosts"
            % (host, port)
        )
    if any(row[1] != str(values["tcp_port"]) for row in rows):
        raise RuntimeError("ClickHouse cluster membership port differs on %s:%d"
                           % (host, port))
    if any(row[3] != "1" for row in rows):
        raise RuntimeError("ClickHouse cluster membership is not one replica per shard on %s:%d"
                           % (host, port))
    shards = {row[2] for row in rows}
    if shards != {str(index) for index in range(1, len(values["server_hosts"]) + 1)}:
        raise RuntimeError("ClickHouse cluster shard layout differs on %s:%d" % (host, port))
    return len(rows)


def distributed_count(host, port, values):
    status, payload = query(
        host, port,
        "SELECT count() FROM cluster('%s', 'system', 'one') FORMAT TabSeparatedRaw"
        % cfg.CLUSTER_NAME,
        values,
    )
    if status != 200:
        raise RuntimeError("ClickHouse distributed query returned HTTP %d on %s:%d"
                           % (status, host, port))
    text = payload.decode("utf-8", "replace").strip()
    if not text:
        raise RuntimeError("ClickHouse distributed query returned no result on %s:%d"
                           % (host, port))
    try:
        count = int(text)
    except ValueError:
        raise RuntimeError("ClickHouse distributed query returned a noninteger result on %s:%d"
                           % (host, port))
    if count != len(values["server_hosts"]):
        raise RuntimeError(
            "ClickHouse distributed query on %s:%d reached %d of %d shards"
            % (host, port, count, len(values["server_hosts"]))
        )
    return count


def service_check(values, parameters):
    hosts = list(values["server_hosts"])
    port = values["http_port"]
    local = values["hostname"] in hosts
    if local:
        check_local(values, parameters)
    checked = []
    for host in hosts:
        host_values = dict(values)
        host_values["hostname"] = host
        _, _, expected_digest = cfg.render_configuration(host_values, parameters)
        version, user, memory = assert_running(host, port, values)
        observed_digest = macro_digest(host, port, values)
        if observed_digest != expected_digest:
            raise RuntimeError(
                "ClickHouse on %s has not applied the saved Ambari configuration; "
                "restart the service" % host
            )
        members = cluster_members(host, port, values)
        count = distributed_count(host, port, values)
        checked.append({
            "host": host,
            "server_version": version,
            "current_user": user,
            "max_server_memory_usage": memory,
            "cluster_members": members,
            "distributed_count": count,
        })
    return {
        "assigned_hosts": hosts,
        "zookeeper_hosts": list(values["zookeeper_hosts"]),
        "http_port": port,
        "tcp_port": values["tcp_port"],
        "interserver_http_port": values["interserver_http_port"],
        "software_version": VERSION,
        "local_verification": local,
        "configuration_applied": True,
        "nodes": checked,
    }


def execute(request_value):
    action = request_value["action"]
    values = cfg.settings(request_value["parameters"])
    require_platform()
    if action == "install":
        check_unmanaged()
        software = clickhouse_archive.install_archive(values["source_url"])
        version = binary_version()
        directories = ensure_runtime_directories(values)
        return {"software": software, "binary_version": version,
                "directories": directories}
    if action == "version":
        return {"software": installed_identity(), "binary_version": binary_version()}
    if action == "check":
        return service_check(values, request_value["parameters"])
    installed_identity()
    if action == "configure":
        return {"configuration": configure(values, request_value["parameters"])}
    if action == "start":
        return {"service": start_service(values),
                "configuration_applied": configuration_applied()}
    if action == "stop":
        return {"systemd": stop_service()}
    if action == "status":
        observed = unit_observation(UNIT, None)
        if observed.get("active_state") != "active":
            raise RuntimeError("ClickHouse systemd unit is not active")
        return {"systemd": observed, "configuration_applied": configuration_applied()}
    raise ValueError("Unsupported ClickHouse operation: " + str(action))


def main():
    import sys
    request_value = validate_request(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    try:
        observed = execute(request_value)
        value = result(request_value, "APPLIED", observed)
    except Exception as error:
        observation = {"error_type": type(error).__name__}
        message = str(error).strip()
        if message:
            observation["configuration_error"] = message[:800]
        value = result(request_value, "UNRESOLVED", observation)
        atomic_json(sys.argv[2], value)
        raise SystemExit(1)
    atomic_json(sys.argv[2], value)


if __name__ == "__main__":
    main()

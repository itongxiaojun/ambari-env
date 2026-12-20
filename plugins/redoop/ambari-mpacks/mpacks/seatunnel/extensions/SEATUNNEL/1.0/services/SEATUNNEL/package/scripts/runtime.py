"""Ambari Apache SeaTunnel lifecycle runtime.

Installs the pinned Apache SeaTunnel 3.1.0 distribution, renders the native
seatunnel.yaml/hazelcast.yaml configuration for a Zeta hybrid cluster, and
supervises the JVM with a systemd unit. Credentials come from Ambari
configuration on each request and are never written to observations.
"""

import base64
import grp
import hashlib
import json
import os
import platform
import pwd
import re
import socket
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from managed_runtime import no_links, owned_file, reload_units, result, unit
from observations import atomic_json, platform_identity, unit_observation, validate_request
import seatunnel_archive
import seatunnel_config as cfg

VERSION = cfg.VERSION
HOME = cfg.INSTALL_HOME
CONFIG_DIR = cfg.CONFIG_DIR
STATE_DIR = cfg.STATE_DIR
RUNTIME = cfg.RUNTIME
MARKER = cfg.MARKER
UNIT = cfg.UNIT
CONFIG_FILES = ("seatunnel.yaml", "hazelcast.yaml", "jvm_options", "seatunnel-env.sh")
HEALTH_TIMEOUT = 240
START_TIMEOUT = 300
MAX_RESPONSE = 1024 * 1024
API_TIMEOUT = 20
SMOKE_ROWS = 4
SMOKE_TIMEOUT = 240


class AuthenticationError(RuntimeError):
    pass


class ApiError(RuntimeError):
    def __init__(self, message, status=None):
        RuntimeError.__init__(self, message)
        self.status = status


def require_platform():
    if platform.system() != "Linux" or platform.machine() not in ("x86_64", "amd64"):
        raise RuntimeError("This SeaTunnel definition supports only Linux x86_64")
    if platform_identity() != ("rocky", "8"):
        raise RuntimeError("This SeaTunnel definition supports only Rocky Linux 8")


def sha256(data):
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def installed_identity():
    return seatunnel_archive.verify_install()


def _ensure_directory(path, owner, group, mode):
    path = Path(path)
    no_links(path)
    if path.exists() and not path.is_dir():
        raise RuntimeError("Managed SeaTunnel path is not a directory: " + str(path))
    path.mkdir(parents=True, exist_ok=True, mode=mode)
    os.chown(str(path), pwd.getpwnam(owner).pw_uid, grp.getgrnam(group).gr_gid)
    os.chmod(str(path), mode)
    return path


def _owned_config_file(path, content, group="seatunnel", mode=0o640):
    path = Path(path)
    no_links(path)
    group_id = grp.getgrnam(group).gr_gid
    descriptor, temporary = tempfile.mkstemp(prefix=".ambari-", dir=str(path.parent))
    try:
        with os.fdopen(descriptor, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            os.fchown(stream.fileno(), 0, group_id)
            stream.write(content.encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, str(path))
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def ensure_runtime_directories(values):
    if not HOME.is_dir() or not CONFIG_DIR.is_dir():
        raise RuntimeError("SeaTunnel is not installed at " + str(HOME))
    _ensure_directory(CONFIG_DIR, "root", "seatunnel", 0o750)
    _ensure_directory(STATE_DIR, "root", "seatunnel", 0o750)
    _ensure_directory(Path(values["data_directory"]), "root", "seatunnel", 0o750)
    _ensure_directory(Path(values["checkpoint_directory"]), "seatunnel", "seatunnel", 0o750)
    _ensure_directory(Path(values["data_directory"]) / "dump", "seatunnel", "seatunnel", 0o750)
    _ensure_directory(HOME / "logs", "seatunnel", "seatunnel", 0o750)
    _ensure_directory(HOME / "temp", "seatunnel", "seatunnel", 0o750)
    return {
        "install": str(HOME),
        "config": str(CONFIG_DIR),
        "state": str(STATE_DIR),
        "data": values["data_directory"],
        "checkpoint": values["checkpoint_directory"],
    }


def _runtime_environment(jdk):
    return {
        "JAVA_HOME": jdk["java_home"],
        "PATH": jdk["java_home"] + "/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "SEATUNNEL_HOME": str(HOME),
        "SEATUNNEL_CONFIG": str(CONFIG_DIR / "seatunnel.yaml"),
        "HAZELCAST_CONFIG": str(CONFIG_DIR / "hazelcast.yaml"),
    }


def write_unit(jdk):
    unit(cfg.UNIT, "seatunnel", str(HOME / "bin" / "seatunnel-cluster.sh"),
         _runtime_environment(jdk), str(HOME), "-r master_and_worker")
    dropin = Path("/etc/systemd/system") / (UNIT + ".d")
    _ensure_directory(dropin, "root", "root", 0o755)
    owned_file(dropin / "limits.conf", "[Service]\nLimitNOFILE=65536\n", "root", 0o644)
    reload_units()


def runtime_document(values, jdk, files, digest):
    return {
        "schema_version": 1,
        "service": "seatunnel",
        "version": VERSION,
        "home": str(HOME),
        "config_directory": str(CONFIG_DIR),
        "state_directory": str(STATE_DIR),
        "data_directory": values["data_directory"],
        "checkpoint_directory": values["checkpoint_directory"],
        "hostname": values["hostname"],
        "http_port": values["http_port"],
        "hazelcast_port": values["hazelcast_port"],
        "cluster_name": values["cluster_name"],
        "java_home": jdk["java_home"],
        "java_version": jdk["version"],
        "configuration_sha256": digest,
        "file_sha256": {name: sha256(files[name]) for name in CONFIG_FILES},
    }


def write_configuration(values, jdk):
    directories = ensure_runtime_directories(values)
    files, digest = cfg.render_configuration(values, jdk)
    cfg.validate_configuration(files, values, digest)
    for name in CONFIG_FILES:
        _owned_config_file(CONFIG_DIR / name, files[name])
    runtime = runtime_document(values, jdk, files, digest)
    owned_file(RUNTIME, json.dumps(runtime, sort_keys=True) + "\n", "root", 0o600)
    return files, digest, runtime, directories


def _read_current_files():
    return {
        name: (CONFIG_DIR / name).read_text(encoding="utf-8")
        for name in CONFIG_FILES
    }


def _configuration_error(expected_files, digest):
    try:
        runtime_bytes = RUNTIME.read_bytes()
        runtime = json.loads(runtime_bytes.decode("utf-8"))
        marker = json.loads(MARKER.read_text(encoding="utf-8"))
        current = _read_current_files()
    except (OSError, ValueError) as error:
        return (
            "SeaTunnel local runtime state is incomplete on this host (%s); "
            "run Configure and start the service" % type(error).__name__
        )
    if (not isinstance(runtime, dict) or runtime.get("service") != "seatunnel"
            or runtime.get("version") != VERSION
            or runtime.get("configuration_sha256") != digest):
        return "SeaTunnel has saved configuration that has not been applied; restart the service"
    expected_hashes = {name: sha256(expected_files[name]) for name in CONFIG_FILES}
    if current != expected_files or runtime.get("file_sha256") != expected_hashes:
        return "SeaTunnel configuration files differ from the saved Ambari configuration; restart the service"
    if (not isinstance(marker, dict) or marker.get("service") != "seatunnel"
            or marker.get("version") != VERSION
            or marker.get("runtime_sha256") != sha256(runtime_bytes)):
        return "SeaTunnel has not loaded the saved runtime configuration; start or restart the service"
    return None


def configuration_applied(values, jdk):
    files, digest = cfg.render_configuration(values, jdk)
    return _configuration_error(files, digest) is None


def write_marker():
    runtime_bytes = RUNTIME.read_bytes()
    runtime = json.loads(runtime_bytes.decode("utf-8"))
    marker = {
        "schema_version": 1,
        "service": "seatunnel",
        "version": VERSION,
        "configuration_sha256": runtime.get("configuration_sha256"),
        "runtime_sha256": sha256(runtime_bytes),
    }
    owned_file(MARKER, json.dumps(marker, sort_keys=True) + "\n", "root", 0o600)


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


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _auth_headers(values):
    if not values["api_enable_basic_auth"]:
        return {}
    token = base64.b64encode(
        (values["api_username"] + ":" + values["api_password"]).encode("utf-8")
    ).decode("ascii")
    return {"Authorization": "Basic " + token}


def api_request(host, path, values, data=None, method=None, accept="application/json",
                timeout=API_TIMEOUT, limit=MAX_RESPONSE):
    url = "http://%s:%d%s" % (host, values["http_port"], path)
    headers = {"Accept": accept}
    headers.update(_auth_headers(values))
    body = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            payload = response.read(limit + 1)
            if len(payload) > limit:
                raise ApiError("SeaTunnel API response exceeded its size limit on %s:%d"
                               % (host, values["http_port"]))
            return response.getcode(), payload
    except urllib.error.HTTPError as error:
        try:
            payload = error.read(8192)
        finally:
            error.close()
        if error.code in (401, 403):
            raise AuthenticationError(
                "SeaTunnel HTTP API rejected the configured API credential on %s:%d (HTTP %d)"
                % (host, values["http_port"], error.code)
            )
        detail = payload.decode("utf-8", "replace").strip().replace("\n", " ")[:300]
        raise ApiError(
            "SeaTunnel HTTP API returned HTTP %d on %s:%d%s"
            % (error.code, host, values["http_port"], ": " + detail if detail else ""),
            error.code,
        )
    except (urllib.error.URLError, OSError) as error:
        raise ApiError(
            "SeaTunnel HTTP API %s:%d is unreachable (%s)"
            % (host, values["http_port"], type(error).__name__)
        )


def api_json(host, path, values, data=None, method=None, limit=MAX_RESPONSE):
    _, payload = api_request(host, path, values, data=data, method=method, limit=limit)
    try:
        return json.loads(payload.decode("utf-8"))
    except ValueError:
        raise ApiError("SeaTunnel HTTP API returned invalid JSON on %s:%d"
                       % (host, values["http_port"]))


def _version_matches(value):
    return isinstance(value, str) and re.match(r"^3\.1\.0(?:$|-)", value) is not None


def _overview(host, values):
    value = api_json(host, "/overview", values)
    if not isinstance(value, dict):
        raise ApiError("SeaTunnel /overview returned a non-object on %s:%d" % (host, values["http_port"]))
    version = value.get("projectVersion")
    if not _version_matches(version):
        raise ApiError(
            "SeaTunnel on %s:%d reports version %r, expected %s; the running binary differs "
            "from the installed release" % (host, values["http_port"], version, VERSION)
        )
    return value


def _workers(host, values):
    value = api_json(host, "/resource/workers", values)
    if not isinstance(value, dict) or value.get("available") is not True:
        raise ApiError(
            "SeaTunnel worker resource snapshot is unavailable on %s:%d; "
            "the cluster may be electing a master" % (host, values["http_port"])
        )
    workers = value.get("workers")
    if not isinstance(workers, list):
        raise ApiError("SeaTunnel /resource/workers returned no worker list on %s:%d"
                       % (host, values["http_port"]))
    for worker in workers:
        if not isinstance(worker, dict) or not isinstance(worker.get("tags"), dict):
            raise ApiError(
                "SeaTunnel worker on %s:%d is missing its configuration tags"
                % (host, values["http_port"])
            )
    return workers


def check_host(host, values, expected_digest, expected_count):
    overview = _overview(host, values)
    workers = _workers(host, values)
    if len(workers) != expected_count:
        raise ApiError(
            "SeaTunnel cluster on %s:%d has %d worker(s), expected %d assigned host(s)"
            % (host, values["http_port"], len(workers), expected_count)
        )
    seen = {}
    expected_hosts = set(values["server_hosts"])
    for worker in workers:
        tags = worker["tags"]
        worker_host = tags.get("ambari_host")
        worker_digest = tags.get("ambari_config_sha256")
        if worker_host not in expected_hosts:
            raise ApiError(
                "SeaTunnel cluster on %s:%d contains an unassigned worker tag %r"
                % (host, values["http_port"], worker_host)
            )
        if worker_host in seen:
            raise ApiError(
                "SeaTunnel cluster on %s:%d contains duplicate workers for %s"
                % (host, values["http_port"], worker_host)
            )
        if worker_digest != expected_digest:
            raise ApiError(
                "SeaTunnel worker %s on %s:%d has not applied the saved Ambari configuration; "
                "restart the service" % (worker_host, host, values["http_port"])
            )
        seen[worker_host] = worker.get("address")
    missing = sorted(expected_hosts - set(seen))
    if missing:
        raise ApiError(
            "SeaTunnel cluster on %s:%d is missing assigned worker(s): %s"
            % (host, values["http_port"], ", ".join(missing))
        )
    return {
        "host": host,
        "version": overview.get("projectVersion"),
        "workers": len(workers),
        "worker_addresses": sorted(value for value in seen.values() if isinstance(value, str)),
    }


def check_local_worker(host, values, expected_digest):
    workers = _workers(host, values)
    matches = [
        worker for worker in workers
        if worker["tags"].get("ambari_host") == host
    ]
    if len(matches) != 1:
        raise ApiError(
            "SeaTunnel worker %s is not registered exactly once on this host's cluster view"
            % host
        )
    if matches[0]["tags"].get("ambari_config_sha256") != expected_digest:
        raise ApiError(
            "SeaTunnel worker %s has not applied the saved Ambari configuration; "
            "restart the service" % host
        )
    return matches[0]


def wait_ready(values, jdk, timeout=HEALTH_TIMEOUT):
    files, digest = cfg.render_configuration(values, jdk)
    host = values["hostname"]
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() <= deadline:
        try:
            overview = _overview(host, values)
            check_local_worker(host, values, digest)
            return overview
        except AuthenticationError:
            raise
        except (ApiError, RuntimeError) as error:
            last = error
        time.sleep(2)
    if last is not None:
        raise RuntimeError(
            "SeaTunnel did not become ready on %s:%d within %d seconds: %s"
            % (host, values["http_port"], timeout, last)
        )
    raise RuntimeError("SeaTunnel did not become ready on %s:%d" % (host, values["http_port"]))


def _unit_active_or_raise(values):
    observed = unit_observation(UNIT, None)
    if observed.get("active_state") != "active":
        raise RuntimeError(
            "SeaTunnel systemd unit is not active on %s" % values["hostname"]
        )
    return observed


def check_local(values, jdk):
    software = installed_identity()
    files, digest = cfg.render_configuration(values, jdk)
    problem = _configuration_error(files, digest)
    if problem:
        raise RuntimeError(problem + " on %s" % values["hostname"])
    observed = _unit_active_or_raise(values)
    return {
        "software": software,
        "hostname": values["hostname"],
        "configuration_sha256": digest,
        "systemd": observed,
    }


def service_check(values, jdk):
    files, digest = cfg.render_configuration(values, jdk)
    local = values["hostname"] in values["server_hosts"]
    local_observation = check_local(values, jdk) if local else None
    nodes = [
        check_host(host, values, digest, len(values["server_hosts"]))
        for host in values["server_hosts"]
    ]
    return {
        "assigned_hosts": list(values["server_hosts"]),
        "http_port": values["http_port"],
        "hazelcast_port": values["hazelcast_port"],
        "software_version": VERSION,
        "configuration_sha256": digest,
        "configuration_applied": True,
        "local_verification": local,
        "nodes": nodes,
        "local": local_observation,
    }


def stop_service():
    try:
        current = unit_observation(UNIT, None)
    except RuntimeError:
        return {"unit": UNIT, "active_state": "inactive", "job": {}}
    if current.get("active_state") == "inactive":
        return current
    return unit_observation(UNIT, "stop")


def start_service(values, jdk):
    files, digest, runtime, directories = write_configuration(values, jdk)
    write_unit(jdk)
    current = unit_observation(UNIT, None)
    if current.get("active_state") == "active":
        try:
            check_local_worker(values["hostname"], values, digest)
        except AuthenticationError:
            raise
        except (ApiError, RuntimeError):
            pass
        else:
            if not configuration_applied(values, jdk):
                write_marker()
            return {
                "systemd": current,
                "health": True,
                "version": VERSION,
                "configuration_applied": True,
                "configuration_sha256": digest,
                "directories": directories,
                "restarted": False,
            }
        unit_observation(UNIT, "stop")
    for port in (values["http_port"], values["hazelcast_port"]):
        if not port_available(port):
            raise RuntimeError(
                "SeaTunnel port %d is already in use on %s" % (port, values["hostname"])
            )
    try:
        observed = unit_observation(UNIT, "start")
        overview = wait_ready(values, jdk)
    except Exception:
        try:
            if unit_observation(UNIT, None).get("active_state") == "active":
                unit_observation(UNIT, "stop")
        except Exception:
            pass
        raise
    write_marker()
    if not configuration_applied(values, jdk):
        raise RuntimeError(
            "SeaTunnel started without the saved runtime configuration on %s"
            % values["hostname"]
        )
    return {
        "systemd": observed,
        "health": True,
        "version": overview.get("projectVersion"),
        "configuration_applied": True,
        "configuration_sha256": digest,
        "directories": directories,
        "restarted": True,
    }


def _find_job_in_page(host, values, state, job_id):
    path = "/finished-jobs/%s?page=1&rows=200" % state
    payload = api_json(host, path, values)
    rows = payload.get("data", []) if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        return None
    for row in rows:
        if isinstance(row, dict) and str(row.get("jobId")) == job_id:
            return row
    return None


def _job_state(host, values, job_id):
    payload = api_json(host, "/job-info/%s" % job_id, values)
    if isinstance(payload, dict):
        status = payload.get("jobStatus")
        if isinstance(status, str) and status:
            return status, payload
    for state in ("FINISHED", "FAILED", "CANCELED", "SAVEPOINT_DONE"):
        row = _find_job_in_page(host, values, state, job_id)
        if row is not None:
            return row.get("jobStatus") or state, row
    return None, payload


def _metric_number(metrics, name):
    if not isinstance(metrics, dict):
        return None
    value = metrics.get(name)
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value.strip()):
        return int(value.strip())
    return None


def smoke_test(values, jdk):
    host = values["hostname"] if values["hostname"] in values["server_hosts"] else values["server_hosts"][0]
    token = "ambari-seatunnel-smoke-" + uuid.uuid4().hex[:20]
    job_name = "ambari-seatunnel-smoke"
    job = {
        "env": {"job.name": job_name, "job.mode": "BATCH", "parallelism": 1},
        "source": [{
            "plugin_name": "FakeSource",
            "plugin_output": "ambari_smoke",
            "row.num": SMOKE_ROWS,
            "schema": {"fields": {"id": "int", "marker": "string"}},
            "string.fake.mode": "TEMPLATE",
            "string.template": [token],
        }],
        "sink": [{
            "plugin_name": "Console",
            "plugin_input": ["ambari_smoke"],
        }],
    }
    submitted = api_json(host, "/submit-job", values, data=job, method="POST")
    if not isinstance(submitted, dict) or not submitted.get("jobId"):
        raise RuntimeError("SeaTunnel did not return a jobId for the smoke job")
    job_id = str(submitted["jobId"])
    deadline = time.monotonic() + SMOKE_TIMEOUT
    status = None
    record = None
    while time.monotonic() <= deadline:
        try:
            status, record = _job_state(host, values, job_id)
        except AuthenticationError:
            raise
        except ApiError as error:
            if error.status != 404:
                raise
            status, record = None, None
        if status in ("FINISHED", "FAILED", "CANCELED", "SAVEPOINT_DONE"):
            break
        time.sleep(2)
    if status not in ("FINISHED", "FAILED", "CANCELED", "SAVEPOINT_DONE"):
        raise RuntimeError(
            "SeaTunnel smoke job %s did not reach a terminal state on %s:%d"
            % (job_id, host, values["http_port"])
        )
    if status != "FINISHED":
        raise RuntimeError(
            "SeaTunnel smoke job %s finished with state %s on %s:%d"
            % (job_id, status, host, values["http_port"])
        )
    metrics = record.get("metrics") if isinstance(record, dict) else None
    source_rows = _metric_number(metrics, "SourceReceivedCount")
    sink_rows = _metric_number(metrics, "SinkWriteCount")
    if source_rows is None or sink_rows is None:
        raise RuntimeError(
            "SeaTunnel smoke job %s finished but did not expose source/sink row metrics"
            % job_id
        )
    if source_rows != SMOKE_ROWS or sink_rows != SMOKE_ROWS:
        raise RuntimeError(
            "SeaTunnel smoke job %s reported source/sink rows %s/%s, expected %d/%d"
            % (job_id, source_rows, sink_rows, SMOKE_ROWS, SMOKE_ROWS)
        )
    return {
        "host": host,
        "job_id": job_id,
        "job_name": job_name,
        "status": status,
        "source_rows": source_rows,
        "sink_rows": sink_rows,
        "rows": SMOKE_ROWS,
        "metrics_verified": True,
    }


def execute(request_value):
    action = request_value["action"]
    values = cfg.settings(request_value["parameters"])
    require_platform()
    if action == "install":
        software = seatunnel_archive.install_archive(values["source_url"])
        jdk = cfg.jdk_info(values["java_home"])
        directories = ensure_runtime_directories(values)
        return {"software": software, "jdk": jdk, "directories": directories}
    jdk = cfg.jdk_info(values["java_home"])
    if action == "version":
        return {"software": installed_identity(), "jdk": jdk, "version": VERSION}
    if action == "check":
        return service_check(values, jdk)
    installed_identity()
    if action == "configure":
        files, digest, runtime, directories = write_configuration(values, jdk)
        return {
            "host": values["hostname"],
            "assigned_hosts": list(values["server_hosts"]),
            "http_port": values["http_port"],
            "hazelcast_port": values["hazelcast_port"],
            "configuration_sha256": digest,
            "directories": directories,
            "configuration_applied": _configuration_error(files, digest) is None,
        }
    if action == "start":
        return {"service": start_service(values, jdk)}
    if action == "stop":
        return {"systemd": stop_service()}
    if action == "status":
        observed = unit_observation(UNIT, None)
        if observed.get("active_state") != "active":
            raise RuntimeError(
                "SeaTunnel systemd unit is not active on %s" % values["hostname"]
            )
        return {"systemd": observed,
                "configuration_applied": configuration_applied(values, jdk)}
    if action == "smoke":
        if values["hostname"] not in values["server_hosts"]:
            raise RuntimeError("SeaTunnel smoke test must run on an assigned server host")
        return {"smoke": smoke_test(values, jdk)}
    raise ValueError("Unsupported SeaTunnel operation: " + str(action))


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

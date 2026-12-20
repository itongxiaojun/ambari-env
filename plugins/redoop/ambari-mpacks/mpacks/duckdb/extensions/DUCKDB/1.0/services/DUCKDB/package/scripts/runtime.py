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

import json
import os
import pwd
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import duckdb_archive as archive
import duckdb_config as cfg
from managed_runtime import directory, host_value, main, no_links, owned_file, reload_units, unit
from native_config import ConfigurationError
from observations import unit_observation

BINARY = cfg.BINARY
EXTENSION = cfg.EXTENSION
CONF = cfg.CONFIG_DIR
UNIT = cfg.UNIT
UNIT_DIR = Path("/etc/systemd/system")
LAUNCHER = CONF / "launcher.py"
STARTUP_SQL = CONF / "startup.sql"
TOKEN_FILE = CONF / "quack.token"
RUNTIME_DOCUMENT = CONF / "runtime.json"
OWNERSHIP_MARKER = ".ambari-ownership.json"
MAX_CLIENT_OUTPUT = 2 * 1024 * 1024
PROXY_VARIABLES = ("http_proxy", "https_proxy", "all_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _settings(parameters, require_token, execution_host=True):
    try:
        role = parameters["component"]
        if role not in {"server", "check"}:
            raise ConfigurationError("Unknown DuckDB component")
        raw_hosts = parameters["server_hosts"]
        if not isinstance(raw_hosts, str) or not raw_hosts:
            raise ConfigurationError("DuckDB server_hosts must list the assigned hosts")
        parts = raw_hosts.split(",")
        if any(not part for part in parts):
            raise ConfigurationError("DuckDB server_hosts contains an empty host")
        servers = [host_value(part) for part in parts]
        if len(servers) != len(set(servers)):
            raise ConfigurationError("DuckDB server_hosts contains a duplicate host")
        servers = sorted(servers)
        hostname = host_value(parameters["hostname"]) if execution_host else ""
        if hostname not in servers:
            if role == "server":
                raise ConfigurationError("DuckDB server component placement differs from the assigned host")
            raise ConfigurationError("DuckDB service check must run on an assigned DUCKDB_SERVER host")
        listen = cfg.listen_host(parameters.get("listen_host") or "0.0.0.0")
        port = cfg.integer_value(parameters.get("quack_port", cfg.DEFAULT_PORT), "quack_port", 1, 65535)
        data = cfg.data_directory(parameters.get("data_directory") or str(cfg.DEFAULT_DATA))
        database = cfg.database_file(parameters.get("database_file") or cfg.DEFAULT_DATABASE)
        threads = cfg.integer_value(parameters.get("threads", 4), "threads", 1, 1024)
        memory = cfg.memory_limit(parameters.get("memory_limit") or "2GB")
    except ConfigurationError:
        raise
    except (KeyError, TypeError, ValueError) as error:
        raise ConfigurationError("Invalid DuckDB basic settings: " + str(error))
    token = parameters.get("quack_token") or ""
    if require_token:
        token = cfg.token_value(token)
    elif not isinstance(token, str):
        token = ""
    return {
        "role": role,
        "host": hostname,
        "servers": servers,
        "execution_host": hostname,
        "listen_host": listen,
        "port": port,
        "data": data,
        "database_file": database,
        "database": data / database,
        "threads": threads,
        "memory_limit": memory,
        "token": token,
    }


def _configuration_inputs(settings):
    return {
        "server_host": settings["host"],
        "listen_host": settings["listen_host"],
        "quack_port": settings["port"],
        "data_directory": str(settings["data"]),
        "database_file": settings["database_file"],
        "threads": settings["threads"],
        "memory_limit": settings["memory_limit"],
        "quack_token": settings["token"],
    }


def _owned_directory(path, mode):
    path = Path(path)
    marker = path / OWNERSHIP_MARKER
    if path.is_symlink():
        raise ConfigurationError("Managed DuckDB directory is a symbolic link: " + str(path))
    if path.exists():
        if not path.is_dir():
            raise ConfigurationError("Managed DuckDB path is not a directory: " + str(path))
        if marker.is_symlink():
            raise ConfigurationError("DuckDB ownership marker is a symbolic link")
        if marker.exists():
            try:
                value = json.loads(marker.read_text())
            except (OSError, ValueError):
                raise ConfigurationError("DuckDB ownership marker is invalid: " + str(path))
            if (not isinstance(value, dict) or value.get("schema_version") != 1
                    or value.get("service") != "duckdb" or value.get("path") != str(path)):
                raise ConfigurationError("DuckDB ownership marker differs: " + str(path))
        elif any(path.iterdir()):
            raise ConfigurationError(
                "DuckDB directory is not empty and was not created by this service: " + str(path))
    directory(path, cfg.SERVICE_USER, mode)
    if not marker.exists():
        owned_file(marker, json.dumps({
            "schema_version": 1, "service": "duckdb", "path": str(path)
        }, sort_keys=True) + "\n", cfg.SERVICE_USER, 0o640)
    return path


def _database_identity(settings):
    path = settings["database"]
    if path.exists() or path.is_symlink():
        no_links(path)
        if not path.is_file():
            raise ConfigurationError("DuckDB database path is not a regular file: " + str(path))
        account = pwd.getpwnam(cfg.SERVICE_USER)
        if path.stat().st_uid != account.pw_uid:
            raise ConfigurationError("DuckDB database file is not owned by the duckdb user: " + str(path))
    no_links(Path(str(path) + ".wal"))
    return path


def _configuration(settings):
    return cfg.configuration(_configuration_inputs(settings))


def _urls(parameters):
    values = {
        "binary": parameters.get("binary_url") or "",
        "quack": parameters.get("quack_extension_url") or "",
        "httpfs": parameters.get("httpfs_extension_url") or "",
    }
    for key, value in list(values.items()):
        if value:
            values[key] = cfg.https_url(value)
    return values


def configure(parameters):
    settings = _settings(parameters, True)
    config = _configuration(settings)
    installed = archive.verify_install()
    _owned_directory(settings["data"], 0o750)
    _owned_directory(CONF, 0o750)
    directory(settings["data"] / "tmp", cfg.SERVICE_USER, 0o700)
    _database_identity(settings)
    owned_file(STARTUP_SQL, config["config_sql"], cfg.SERVICE_USER, 0o600)
    owned_file(TOKEN_FILE, settings["token"] + "\n", cfg.SERVICE_USER, 0o600)
    owned_file(LAUNCHER, Path(__file__).with_name("launcher.py").read_text(), cfg.SERVICE_USER, 0o755)
    runtime = {
        "schema_version": 1,
        "service": "duckdb",
        "software_version": cfg.VERSION,
        "host": settings["host"],
        "listen_host": settings["listen_host"],
        "port": settings["port"],
        "database": str(settings["database"]),
        "data_directory": str(settings["data"]),
        "config_directory": str(CONF),
        "startup_sql": str(STARTUP_SQL),
        "configuration_sha256": config["digest"],
        "token_sha256": config["token_sha256"],
        "threads": settings["threads"],
        "memory_limit": settings["memory_limit"],
    }
    owned_file(RUNTIME_DOCUMENT, json.dumps(runtime, sort_keys=True) + "\n", cfg.SERVICE_USER, 0o600)
    unit(UNIT, cfg.SERVICE_USER, "/usr/bin/python3",
         {"HOME": str(settings["data"]), "PYTHONDONTWRITEBYTECODE": "1"},
         str(settings["data"]),
         str(LAUNCHER) + " " + str(BINARY) + " " + str(settings["database"])
         + " " + str(STARTUP_SQL) + " " + str(TOKEN_FILE))
    dropin = UNIT_DIR / (UNIT + ".d")
    directory(dropin, "root", 0o755)
    owned_file(dropin / "10-duckdb.conf", "[Service]\nKillMode=mixed\n", "root", 0o644)
    reload_units()
    return {
        "host": settings["host"],
        "listen_host": settings["listen_host"],
        "port": settings["port"],
        "database": str(settings["database"]),
        "data_directory": str(settings["data"]),
        "configuration_sha256": config["digest"],
        "token_sha256": config["token_sha256"],
        "threads": settings["threads"],
        "memory_limit": settings["memory_limit"],
        "installed_version": installed["version"],
    }


def _http_root(settings):
    url = "http://" + settings["host"] + ":" + str(settings["port"]) + "/"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(url, timeout=5) as response:
            payload = response.read(4097)
            status = response.status
    except urllib.error.HTTPError as error:
        raise ConfigurationError(
            "DuckDB Quack endpoint %s rejected the health request (HTTP %s)" % (url, error.code))
    except (urllib.error.URLError, OSError) as error:
        raise ConfigurationError("DuckDB Quack endpoint %s is unreachable: %s" % (url, type(error).__name__))
    if status != 200 or len(payload) > 4096:
        raise ConfigurationError("DuckDB Quack endpoint %s returned an unexpected HTTP response" % url)
    if not payload.decode("utf-8", "replace").startswith("This is a DuckDB Quack RPC endpoint."):
        raise ConfigurationError("DuckDB Quack endpoint %s did not return the expected Quack root banner" % url)


def _run_client(settings, query, verify=True):
    if verify:
        archive.verify_install()
    with tempfile.TemporaryDirectory(prefix="ambari-duckdb-client-") as temporary:
        os.chmod(temporary, 0o700)
        client_sql = Path(temporary) / "client.sql"
        descriptor = os.open(str(client_sql), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(cfg.client_sql(_configuration_inputs(settings)))
        environment = {key: value for key, value in os.environ.items() if key not in PROXY_VARIABLES}
        environment["HOME"] = temporary
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        try:
            completed = subprocess.run(
                [str(BINARY), "-batch", "-json", "-init", str(client_sql), "-c", query],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60,
                check=False, env=environment)
        except subprocess.TimeoutExpired:
            raise ConfigurationError("DuckDB client query timed out against %s:%s"
                                     % (settings["host"], settings["port"]))
        except OSError as error:
            raise ConfigurationError("DuckDB client could not start on this host: " + type(error).__name__)
    if len(completed.stdout or b"") > MAX_CLIENT_OUTPUT:
        raise ConfigurationError("DuckDB client returned an oversized response")
    if completed.returncode != 0:
        detail = (completed.stderr or b"").decode("utf-8", "replace")
        if settings["token"]:
            detail = detail.replace(settings["token"], "[REDACTED]")
        detail = " ".join(detail.split())[-400:]
        raise ConfigurationError("DuckDB client query failed against %s:%s (exit %s): %s"
                                 % (settings["host"], settings["port"], completed.returncode, detail))
    try:
        value = json.loads((completed.stdout or b"").decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ConfigurationError("DuckDB client returned invalid JSON")
    if not isinstance(value, list):
        raise ConfigurationError("DuckDB client did not return a result row list")
    return value


def _validate_identity(settings, rows, config):
    if len(rows) != 1 or not isinstance(rows[0], dict):
        raise ConfigurationError("DuckDB runtime identity query did not return exactly one row")
    row = rows[0]
    if row.get("version") != cfg.REPORTED_VERSION:
        raise ConfigurationError("DuckDB runtime version does not match the pinned release: %s"
                                 % row.get("version"))
    if row.get("marker_rows") != 1:
        raise ConfigurationError("DuckDB runtime identity marker is missing or duplicated")
    if (row.get("configuration_sha256") != config["digest"]
            or row.get("token_sha256") != config["token_sha256"]):
        raise ConfigurationError(
            "DuckDB on %s:%s has saved configuration that has not been applied; restart the service"
            % (settings["host"], settings["port"]))
    if row.get("software_version") != cfg.VERSION:
        raise ConfigurationError("DuckDB runtime marker software version differs")
    if (row.get("hostname") != settings["host"] or row.get("port") != settings["port"]
            or row.get("listen_host") != settings["listen_host"]):
        raise ConfigurationError("DuckDB runtime marker topology differs from the assigned host and port")
    if str(row.get("threads")) != str(settings["threads"]):
        raise ConfigurationError("DuckDB runtime thread setting differs from the saved configuration")
    return {
        "version": row["version"],
        "threads": row["threads"],
        "configuration_sha256": row["configuration_sha256"],
        "token_sha256": row["token_sha256"],
        "software_version": row["software_version"],
        "hostname": row["hostname"],
        "port": row["port"],
        "listen_host": row["listen_host"],
    }


def _ready(settings, config, verify=False):
    _http_root(settings)
    rows = _run_client(settings, cfg.identity_query(_configuration_inputs(settings)), verify=verify)
    return _validate_identity(settings, rows, config)


def _wait_ready(settings, config, timeout):
    deadline = time.monotonic() + timeout
    last = None
    while True:
        try:
            return _ready(settings, config)
        except ConfigurationError as error:
            last = error
        if time.monotonic() >= deadline:
            raise ConfigurationError("DuckDB server on %s:%s did not become ready: %s"
                                     % (settings["host"], settings["port"], str(last)))
        time.sleep(1)


def _port_available(settings, wait_seconds=30):
    deadline = time.monotonic() + wait_seconds
    last = None
    while True:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        except OSError as error:
            raise ConfigurationError("DuckDB port check could not create a socket: " + type(error).__name__)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((settings["listen_host"], settings["port"]))
            return
        except OSError as error:
            last = error
        finally:
            sock.close()
        if time.monotonic() >= deadline:
            raise ConfigurationError("DuckDB port %s is not available on %s after waiting %s seconds (%s)"
                                     % (settings["port"], settings["listen_host"], wait_seconds,
                                        type(last).__name__))
        time.sleep(1)


def check(parameters):
    settings = _settings(parameters, True)
    archive.verify_install()
    nodes = []
    for host in settings["servers"]:
        node = dict(settings)
        node["host"] = host
        config = _configuration(node)
        identity = _ready(node, config)
        nodes.append({
            "host": host,
            "port": node["port"],
            "listen_host": node["listen_host"],
            "configuration_sha256": identity["configuration_sha256"],
            "token_sha256": identity["token_sha256"],
            "version": identity["version"],
            "software_version": identity["software_version"],
            "threads": identity["threads"],
        })
    return {
        "check_host": settings["execution_host"],
        "servers": settings["servers"],
        "node_count": len(nodes),
        "nodes": nodes,
        "configuration_applied": True,
    }


def start(parameters):
    settings = _settings(parameters, True)
    config = _configuration(settings)
    archive.verify_install()
    before = unit_observation(UNIT, None)
    was_active = before["active_state"] == "active"
    if not was_active:
        _port_available(settings)
    observed = unit_observation(UNIT, "start")
    try:
        identity = _wait_ready(settings, config, 90)
    except Exception:
        if not was_active:
            try:
                unit_observation(UNIT, "stop")
            except Exception:
                pass
        raise
    return {
        "systemd": observed,
        "identity": identity,
        "server_host": settings["host"],
        "port": settings["port"],
        "configuration_applied": True,
    }


def stop(parameters):
    settings = _settings(parameters, False)
    observed = unit_observation(UNIT, "stop")
    return {"systemd": observed, "host": settings["host"],
            "database_preserved": str(settings["database"])}


def status(parameters):
    settings = _settings(parameters, False)
    observed = unit_observation(UNIT, None)
    if observed["active_state"] != "active":
        raise ConfigurationError("DuckDB server unit is not active on " + settings["host"])
    return {"systemd": observed, "host": settings["host"]}


def version(parameters):
    settings = _settings(parameters, False)
    installed = archive.verify_install()
    return {
        "software": installed,
        "binary_version": archive.binary_version(),
        "extensions": archive.verify_extensions(),
        "host": settings["host"],
    }


def install(parameters):
    settings = _settings(parameters, False)
    urls = _urls(parameters)
    installed = archive.install(urls["binary"] or None, urls["quack"] or None,
                                urls["httpfs"] or None)
    return {
        "software": installed,
        "binary_version": archive.binary_version(),
        "extensions": archive.verify_extensions(),
        "host": settings["host"],
    }


def _dispatch(parameters, action):
    if action == "check":
        return {"query": check(parameters)}
    if action == "install":
        return {"installation": install(parameters)}
    if action == "version":
        return {"version": version(parameters)}
    if action == "configure":
        return {"configuration": configure(parameters)}
    if action == "start":
        return {"start": start(parameters)}
    if action == "stop":
        return {"stop": stop(parameters)}
    if action == "status":
        return {"status": status(parameters)}
    raise ConfigurationError("Unsupported DuckDB action")


def execute(request):
    try:
        return _dispatch(request["parameters"], request["action"])
    except ConfigurationError:
        raise
    except (ValueError, OSError, RuntimeError) as error:
        raise ConfigurationError(str(error))


if __name__ == "__main__":
    main(execute)

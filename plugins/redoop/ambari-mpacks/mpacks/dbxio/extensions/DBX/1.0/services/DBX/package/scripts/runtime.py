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

import grp
import http.cookiejar
import json
import os
import platform
import pwd
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from managed_runtime import no_links, owned_file, reload_units, result
from native_config import ConfigurationError
from observations import atomic_json, observer_python, platform_identity, unit_observation, validate_request

import dbx_archive
import dbxio_config


VERSION = dbxio_config.VERSION
BUILD_VERSION = dbxio_config.BUILD_VERSION
SOURCE_URL = dbxio_config.SOURCE_URL
ARCHIVE_SHA256 = dbxio_config.ARCHIVE_SHA256
ARCHIVE_SIZE = dbxio_config.ARCHIVE_SIZE
ARCHIVE_PREFIX = dbxio_config.ARCHIVE_PREFIX
REQUIRED = dbxio_config.REQUIRED
FILE_SHA256 = dbxio_config.FILE_SHA256
SYMLINKS = dbxio_config.SYMLINKS
HOME = dbxio_config.HOME
ROOT = dbxio_config.ROOT
CURRENT = dbxio_config.CURRENT
CACHE = dbxio_config.CACHE
CONF_DIR = dbxio_config.CONF_DIR
ENV_FILE = dbxio_config.ENV_FILE
RUNTIME = dbxio_config.RUNTIME
STARTED = dbxio_config.STARTED
INSTALL_RECEIPT = dbxio_config.INSTALL_RECEIPT
DATA_ROOT = dbxio_config.DATA_ROOT
DATA_DIR = dbxio_config.DATA_DIR
UNIT = dbxio_config.UNIT
UNIT_FILE = dbxio_config.UNIT_FILE
SERVICE_USER = dbxio_config.SERVICE_USER
DEFAULT_PORT = dbxio_config.DEFAULT_PORT
READY_TIMEOUT = 90
MARKER_WAIT_SECONDS = 30


class CheckFailure(Exception):
    def __init__(self, observation, retryable=False):
        self.observation = observation
        self.retryable = retryable


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, file, code, message, headers, new_url):
        return None


class DbxClient(object):
    def __init__(self, host, port, base_path="/", timeout=10):
        self.host = host
        self.port = port
        self.base_path = base_path
        suffix = "" if base_path == "/" else base_path.rstrip("/")
        self.base = "http://{}:{}{}".format(host, port, suffix)
        self.timeout = timeout
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            _NoRedirect(),
            urllib.request.HTTPCookieProcessor(self.jar),
        )

    def _observation(self, stage, message, **extra):
        observation = {
            "stage": stage,
            "host": self.host,
            "port": self.port,
            "base_path": self.base_path,
            "configuration_error": message,
        }
        observation.update(extra)
        return observation

    def _json(self, body):
        try:
            return json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None

    def _error_code(self, body):
        value = self._json(body)
        if isinstance(value, dict) and isinstance(value.get("error"), str):
            code = value["error"]
            if len(code) <= 80:
                return code
        return None

    def _request(self, path, payload=None, method=None, limit=1024 * 1024):
        data = None
        headers = {"Accept": "application/json", "User-Agent": "ambari-mpack-dbxio/1.0"}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
            method = method or "POST"
        request = urllib.request.Request(
            self.base + path, data=data, headers=headers, method=method or "GET"
        )
        try:
            response = self.opener.open(request, timeout=self.timeout)
            code = response.getcode()
            body = response.read(limit + 1)
            response.close()
        except urllib.error.HTTPError as error:
            code = error.code
            try:
                body = error.read(limit + 1)
            finally:
                error.close()
        except (urllib.error.URLError, socket.timeout, OSError) as error:
            reason = getattr(error, "reason", error)
            raise CheckFailure(self._observation(
                "connectivity",
                "DBX endpoint is unreachable: " + str(reason)[:200],
            ), retryable=True)
        if len(body) > limit:
            raise CheckFailure(self._observation(
                "response", "DBX response exceeds a safe size limit"
            ))
        return code, body

    def _raise_status(self, stage, code, body, message):
        raise CheckFailure(self._observation(
            stage, message, http_status=code, dbx_error=self._error_code(body)
        ), retryable=code in (502, 503, 504))

    def auth_check(self):
        code, body = self._request("/api/auth/check")
        if code != 200:
            self._raise_status("auth_check", code, body,
                               "DBX authentication status endpoint did not return HTTP 200")
        value = self._json(body)
        if not isinstance(value, dict):
            raise CheckFailure(self._observation(
                "auth_check", "DBX authentication status response is not JSON"
            ))
        for key in ("required", "setup_required", "authenticated"):
            if type(value.get(key)) is not bool:
                raise CheckFailure(self._observation(
                    "auth_check", "DBX authentication status response is incomplete"
                ))
        if value["required"] is not True:
            raise CheckFailure(self._observation(
                "auth_check", "DBX password protection is disabled; refusing to run without authentication"
            ))
        if value["setup_required"] is True:
            raise CheckFailure(self._observation(
                "auth_check", "DBX is still in first-run setup; DBX_PASSWORD was not applied"
            ))
        return {
            "required": True,
            "setup_required": False,
            "authenticated": value["authenticated"],
        }

    def login(self, password):
        code, body = self._request(
            "/api/auth/login", payload={"password": password}, method="POST"
        )
        error = self._error_code(body)
        if code == 400 and error == "captcha_invalid":
            raise CheckFailure(self._observation(
                "login",
                "DBX requires a CAPTCHA for login (DBX_WEB_CAPTCHA is auto/always); "
                "automated authentication is blocked. Use dbx_web_captcha=off or complete the CAPTCHA in the UI",
                http_status=code, dbx_error=error,
            ))
        if code == 401:
            raise CheckFailure(self._observation(
                "login",
                "DBX rejected the configured login password (HTTP 401); "
                "check dbx_password and restart the service after changing it",
                http_status=code,
            ))
        if code != 200:
            self._raise_status("login", code, body,
                               "DBX login did not return HTTP 200")
        value = self._json(body)
        if not isinstance(value, dict) or value.get("ok") is not True:
            raise CheckFailure(self._observation(
                "login", "DBX login response did not confirm success"
            ))
        if not list(self.jar):
            raise CheckFailure(self._observation(
                "login", "DBX login returned no session cookie"
            ))
        return {"ok": True}

    def version(self):
        code, body = self._request("/api/version")
        if code != 200:
            self._raise_status("version", code, body,
                               "DBX version endpoint did not return HTTP 200")
        value = self._json(body)
        if not isinstance(value, dict) or not isinstance(value.get("version"), str):
            raise CheckFailure(self._observation(
                "version", "DBX version response is incomplete"
            ))
        version = value["version"]
        if version != BUILD_VERSION:
            raise CheckFailure(self._observation(
                "version",
                "DBX reports version {} but this package expects {}".format(
                    version, BUILD_VERSION
                ),
                reported_version=version,
                expected_version=BUILD_VERSION,
            ))
        return {"version": version, "expected_version": BUILD_VERSION}

    def page(self):
        code, body = self._request("/", limit=128 * 1024)
        if code != 200:
            self._raise_status("page", code, body,
                               "DBX Web root page did not return HTTP 200")
        if b"<title>DBX</title>" not in body:
            raise CheckFailure(self._observation(
                "page", "DBX Web root page does not identify the embedded DBX UI"
            ))
        return {"http_status": 200, "title": "DBX", "bytes": len(body)}

    def full_check(self, password):
        self.auth_check()
        self.login(password)
        version = self.version()
        page = self.page()
        return {"version": version, "page": page}


def require_platform():
    if platform.system() != "Linux" or platform.machine() not in {"x86_64", "amd64"}:
        raise ValueError("The DBX package requires Linux x86_64")
    if platform_identity() != ("rocky", "8"):
        raise ValueError("This DBX package supports only Rocky Linux 8")


def ensure_account(user=SERVICE_USER):
    if not dbxio_config.USER.fullmatch(user) or user == "root":
        raise ValueError("Invalid DBX service account")
    try:
        account = pwd.getpwnam(user)
    except KeyError:
        account = None
    try:
        group = grp.getgrnam(user)
    except KeyError:
        group = None
    if group is None:
        groupadd = shutil.which("groupadd") or "/usr/sbin/groupadd"
        completed = subprocess.run(
            [groupadd, "-r", user], stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, timeout=60, check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError("Could not create the DBX service group")
        try:
            group = grp.getgrnam(user)
        except KeyError:
            raise RuntimeError("The DBX service group is missing after creation")
    if account is None:
        useradd = shutil.which("useradd") or "/usr/sbin/useradd"
        completed = subprocess.run(
            [useradd, "-r", "-g", group.gr_name, "-M", "-d", str(DATA_ROOT),
             "-s", "/sbin/nologin", user],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=60, check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError("Could not create the DBX service account")
        try:
            account = pwd.getpwnam(user)
        except KeyError:
            raise RuntimeError("The DBX service account is missing after creation")
    if account.pw_uid == 0:
        raise RuntimeError("The DBX service account must not be root")
    return account.pw_uid, group.gr_gid


def ensure_directories():
    uid, gid = ensure_account()
    no_links(DATA_ROOT)
    DATA_ROOT.mkdir(parents=True, exist_ok=True, mode=0o755)
    os.chown(str(DATA_ROOT), 0, 0)
    os.chmod(str(DATA_ROOT), 0o755)
    no_links(DATA_DIR)
    DATA_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chown(str(DATA_DIR), uid, gid)
    os.chmod(str(DATA_DIR), 0o700)
    no_links(CONF_DIR)
    CONF_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chown(str(CONF_DIR), 0, 0)
    os.chmod(str(CONF_DIR), 0o700)
    no_links(ROOT)
    ROOT.mkdir(parents=True, exist_ok=True, mode=0o755)
    os.chown(str(ROOT), 0, 0)
    os.chmod(str(ROOT), 0o755)
    return uid, gid


def unit_text():
    return """[Unit]
Description=Ambari managed DBX Web 0.6.81
Documentation=https://dbxio.com/cn/docs/getting-started
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User={user}
Group={user}
WorkingDirectory={data_root}
EnvironmentFile={env_file}
ExecStart={executable}
LimitNOFILE=65536
Restart=no
TimeoutStopSec=90
KillMode=control-group
SuccessExitStatus=143
UMask=0077

[Install]
WantedBy=multi-user.target
""".format(
        user=SERVICE_USER,
        data_root=DATA_ROOT,
        env_file=ENV_FILE,
        executable=CURRENT / "dbx",
    )


def enable_unit():
    systemctl = shutil.which("systemctl") or "/usr/bin/systemctl"
    completed = subprocess.run(
        [systemctl, "enable", UNIT], stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, timeout=60, check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError("Could not enable " + UNIT)


def write_unit():
    text = unit_text()
    path = Path(UNIT_FILE)
    changed = not path.is_file() or path.read_text(encoding="utf-8") != text
    if changed:
        owned_file(path, text, "root", 0o644)
    reload_units()
    enable_unit()
    return {"path": str(path), "changed": changed, "enabled": True}


def unit_active():
    try:
        return unit_observation(UNIT, None).get("active_state") == "active"
    except Exception:
        return False


def ensure_current_link():
    if CURRENT.exists() and not CURRENT.is_symlink():
        raise ConfigurationError("The managed DBX current path is not a symbolic link")
    if CURRENT.is_symlink() and os.readlink(str(CURRENT)) == VERSION:
        return
    temporary = ROOT / (".current-" + os.urandom(8).hex())
    try:
        os.symlink(VERSION, str(temporary))
        os.replace(str(temporary), str(CURRENT))
    finally:
        if temporary.is_symlink() or temporary.exists():
            temporary.unlink()


def installed():
    archive = dbx_archive.verify_installed(
        HOME, "dbx", VERSION, ARCHIVE_SHA256, ARCHIVE_SIZE,
        REQUIRED, FILE_SHA256, SYMLINKS,
    )
    receipt = load_install_receipt()
    return {
        "version": VERSION,
        "build_version": BUILD_VERSION,
        "tag": dbxio_config.TAG,
        "source_url": receipt["source_url"],
        "default_source_url": SOURCE_URL,
        "archive_sha256": ARCHIVE_SHA256,
        "archive_size": ARCHIVE_SIZE,
        "binary_sha256": FILE_SHA256["bin/dbx-web-bin"],
        "home": str(HOME),
        "install_receipt": str(INSTALL_RECEIPT),
        "archive": archive,
    }


def load_install_receipt():
    try:
        receipt = json.loads(Path(INSTALL_RECEIPT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise RuntimeError("The DBX installation receipt is missing or unreadable")
    expected = {
        "schema_version": 1,
        "service": "DBX",
        "version": VERSION,
        "build_version": BUILD_VERSION,
        "archive_sha256": ARCHIVE_SHA256,
        "archive_size": ARCHIVE_SIZE,
        "required_sha256": FILE_SHA256,
        "symlinks": SYMLINKS,
    }
    for key, value in expected.items():
        if type(receipt.get(key)) is not type(value) or receipt.get(key) != value:
            raise RuntimeError("The DBX installation receipt belongs to another definition")
    if not isinstance(receipt.get("source_url"), str) or not receipt["source_url"]:
        raise RuntimeError("The DBX installation receipt has no software source")
    return receipt


def write_install_receipt(source_url):
    payload = {
        "schema_version": 1,
        "service": "DBX",
        "version": VERSION,
        "build_version": BUILD_VERSION,
        "source_url": source_url,
        "default_source_url": SOURCE_URL,
        "archive_sha256": ARCHIVE_SHA256,
        "archive_size": ARCHIVE_SIZE,
        "required_sha256": FILE_SHA256,
        "symlinks": SYMLINKS,
        "installed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    owned_file(INSTALL_RECEIPT, json.dumps(payload, sort_keys=True) + "\n", "root", 0o600)


def copy_licenses():
    directory = Path(__file__).with_name("third_party") / "dbx"
    for name in ("LICENSE", "NOTICE"):
        source = directory / name
        if not source.is_file():
            raise RuntimeError("The DBX package is missing its upstream " + name)
        owned_file(HOME / name, source.read_text(encoding="utf-8"), "root", 0o644)


def validate_runtime_settings(values):
    return dbxio_config.validate_runtime_settings(values)


def validated_settings(parameters):
    return validate_runtime_settings(dbxio_config.settings(parameters))


def assert_ports_free(ports, host=None):
    conflicts = dbxio_config.port_conflicts(ports)
    if conflicts:
        details = {
            "stage": "port_conflict",
            "ports": conflicts,
            "configuration_error": "DBX TCP port is already in use: "
            + ", ".join(str(port) for port in conflicts),
        }
        if host:
            details["host"] = host
        raise CheckFailure(details)


def wait_ports_free(ports, host=None, timeout=10):
    deadline = time.monotonic() + timeout
    while True:
        conflicts = dbxio_config.port_conflicts(ports)
        if not conflicts:
            return
        if time.monotonic() >= deadline:
            assert_ports_free(ports, host)
        time.sleep(0.5)


def read_runtime():
    try:
        value = json.loads(Path(RUNTIME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def read_started():
    try:
        value = json.loads(Path(STARTED).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def write_runtime(values, host):
    payload = {
        "schema_version": 1,
        "service": "DBX",
        "software_version": VERSION,
        "build_version": BUILD_VERSION,
        "host": host,
        "port": values["port"],
        "public_base_path": values["public_base_path"],
        "web_captcha": values["web_captcha"],
        "web_cookie_secure": bool(values["web_cookie_secure"]),
        "disable_password_viewer": bool(values["disable_password_viewer"]),
        "log_level": values["log_level"],
        "config_sha256": dbxio_config.configuration_digest(values),
    }
    owned_file(RUNTIME, json.dumps(payload, sort_keys=True) + "\n", "root", 0o600)


def write_started(values, host):
    payload = {
        "schema_version": 1,
        "service": "DBX",
        "host": host,
        "software_version": VERSION,
        "build_version": BUILD_VERSION,
        "config_sha256": dbxio_config.configuration_digest(values),
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    owned_file(STARTED, json.dumps(payload, sort_keys=True) + "\n", "root", 0o600)


def configuration_applied(active=None):
    if active is None:
        active = unit_active()
    if not active:
        return False
    runtime = read_runtime()
    started = read_started()
    if not isinstance(runtime, dict) or not isinstance(started, dict):
        return False
    digest = runtime.get("config_sha256")
    return (
        isinstance(digest, str)
        and len(digest) == 64
        and started.get("config_sha256") == digest
        and runtime.get("service") == "DBX"
        and started.get("service") == "DBX"
        and runtime.get("host") == started.get("host")
    )


def local_host_matches(parameters, host):
    local = parameters.get("hostname")
    if not isinstance(local, str) or not local:
        return False
    return local.lower() == host.lower()


def require_local_host(parameters, host):
    local = parameters.get("hostname")
    if not isinstance(local, str) or not local:
        raise ConfigurationError("The agent hostname is missing from the service execution")
    if local.lower() != host.lower():
        raise ConfigurationError(
            "This DBX action must run on the assigned DBX_SERVER host"
        )


def install(parameters):
    require_platform()
    values = validated_settings(parameters)
    require_local_host(parameters, values["host"])
    ensure_directories()
    if not unit_active():
        assert_ports_free([values["port"]], values["host"])
    archive = dbx_archive.install_archive(
        "dbx", VERSION, values["source_url"], ARCHIVE_SHA256, ARCHIVE_SIZE,
        ARCHIVE_PREFIX, REQUIRED, FILE_SHA256, SYMLINKS, HOME, CACHE,
        maximum_archive=64 * 1024 * 1024, maximum_expanded=2 * 1024 ** 3,
    )
    copy_licenses()
    ensure_current_link()
    write_install_receipt(values["source_url"])
    software = installed()
    return {
        "software": software,
        "service_user": SERVICE_USER,
        "data_dir": str(DATA_DIR),
        "archive": archive,
    }


def configure(parameters):
    require_platform()
    values = validated_settings(parameters)
    require_local_host(parameters, values["host"])
    installed()
    ensure_directories()
    if not unit_active():
        assert_ports_free([values["port"]], values["host"])
    text = dbxio_config.environment_text(values)
    previous = None
    try:
        previous = ENV_FILE.read_text(encoding="utf-8")
    except OSError:
        pass
    owned_file(ENV_FILE, text, "root", 0o600)
    write_runtime(values, values["host"])
    unit = write_unit()
    ensure_current_link()
    return {
        "configuration": dbxio_config.configuration_summary(values),
        "env_file": str(ENV_FILE),
        "env_file_changed": previous != text,
        "unit": unit,
    }


def wait_for_auth_ready(client, timeout=READY_TIMEOUT):
    deadline = time.monotonic() + timeout
    while True:
        try:
            return client.auth_check()
        except CheckFailure as error:
            if error.retryable and time.monotonic() < deadline:
                time.sleep(0.5)
                continue
            if error.retryable:
                details = dict(error.observation)
                details["stage"] = "start"
                details["configuration_error"] = (
                    "DBX Web did not expose a ready authentication endpoint within {} seconds".format(
                        timeout
                    )
                )
                raise CheckFailure(details)
            raise


def start(parameters):
    require_platform()
    values = validated_settings(parameters)
    require_local_host(parameters, values["host"])
    host = values["host"]
    installed()
    ensure_directories()
    values_digest = dbxio_config.configuration_digest(values)
    runtime = read_runtime()
    if not isinstance(runtime, dict) or runtime.get("config_sha256") != values_digest:
        raise CheckFailure({
            "stage": "configuration",
            "host": host,
            "configuration_error": "Saved DBX configuration has not been applied; run configure before start",
        })
    client = DbxClient(host, values["port"], values["public_base_path"])
    was_active = unit_active()
    restart = False
    if was_active:
        if not configuration_applied(active=True):
            restart = True
        else:
            try:
                service = client.full_check(values["password"])
            except CheckFailure:
                restart = True
            else:
                return {
                    "systemd": unit_observation(UNIT, None),
                    "configuration_applied": True,
                    "restarted": False,
                    "service": service,
                }
    if was_active:
        unit_observation(UNIT, "stop")
    wait_ports_free([values["port"]], host)
    try:
        observed = unit_observation(UNIT, "start")
    except Exception:
        details = {
            "stage": "start",
            "host": host,
            "configuration_error": "ambari-dbx.service failed to start; inspect the service journal",
        }
        try:
            details["systemd"] = unit_observation(UNIT, None)
        except Exception:
            pass
        raise CheckFailure(details)
    client = DbxClient(host, values["port"], values["public_base_path"])
    wait_for_auth_ready(client)
    client.login(values["password"])
    version = client.version()
    page = client.page()
    write_started(values, host)
    return {
        "systemd": observed,
        "configuration_applied": True,
        "restarted": bool(was_active),
        "service": {"version": version, "page": page},
    }


def stop(parameters):
    values = validated_settings(parameters)
    require_local_host(parameters, values["host"])
    state = unit_observation(UNIT, None)
    if state.get("active_state") == "active":
        state = unit_observation(UNIT, "stop")
    return {"systemd": state, "data_removed": False}


def status(parameters):
    values = validated_settings(parameters)
    require_local_host(parameters, values["host"])
    state = unit_observation(UNIT, None)
    if state.get("active_state") != "active":
        raise RuntimeError("DBX is not active")
    client = DbxClient(values["host"], values["port"], values["public_base_path"])
    auth = client.auth_check()
    return {
        "systemd": state,
        "authentication": auth,
        "configuration_applied": configuration_applied(active=True),
    }


def check(parameters):
    values = validated_settings(parameters)
    host = values["host"]
    client = DbxClient(host, values["port"], values["public_base_path"])
    auth = client.auth_check()
    marker = {"checked": False, "verified": False}
    if local_host_matches(parameters, host):
        expected = dbxio_config.configuration_digest(values)
        runtime = read_runtime()
        started = read_started()
        if not isinstance(runtime, dict) or runtime.get("config_sha256") != expected:
            raise CheckFailure({
                "stage": "configuration",
                "host": host,
                "port": values["port"],
                "configuration_error": "Saved DBX configuration has not been applied to the service runtime; run configure before the service check",
            })
        if not isinstance(started, dict) or started.get("config_sha256") != expected:
            raise CheckFailure({
                "stage": "configuration",
                "host": host,
                "port": values["port"],
                "configuration_error": "DBX saved configuration has not taken effect; restart the service before the service check",
            })
        marker = {"checked": True, "verified": True}
    client.login(values["password"])
    version = client.version()
    page = client.page()
    return {
        "check": {
            "service": "DBX",
            "host": host,
            "port": values["port"],
            "public_base_path": values["public_base_path"],
            "auth_check": auth,
            "version": version,
            "page": page,
            "configuration": marker,
        }
    }


def version_check(parameters):
    require_platform()
    values = validated_settings(parameters)
    require_local_host(parameters, values["host"])
    software = installed()
    client = DbxClient(values["host"], values["port"], values["public_base_path"])
    client.auth_check()
    client.login(values["password"])
    version = client.version()
    return {
        "software": software,
        "service": {
            "host": values["host"],
            "port": values["port"],
            "version": version["version"],
            "expected_version": version["expected_version"],
        },
    }


def execute(request):
    action = request["action"]
    parameters = request["parameters"]
    role = parameters.get("component")
    if role not in {"server", "check"}:
        raise ValueError("Unknown DBX component role")
    if action == "check":
        return check(parameters)
    if role != "server":
        raise ValueError("Only the DBX_SERVER component can perform this action")
    if action in {"install", "configure", "start", "stop", "status", "version"}:
        require_platform()
        values = validated_settings(parameters)
        require_local_host(parameters, values["host"])
    if action == "install":
        return install(parameters)
    if action == "configure":
        return configure(parameters)
    if action == "start":
        return start(parameters)
    if action == "stop":
        return stop(parameters)
    if action == "status":
        return status(parameters)
    if action == "version":
        return version_check(parameters)
    raise ValueError("Unsupported DBX action")


def describe(error):
    if isinstance(error, CheckFailure):
        observation = dict(error.observation)
    else:
        observation = {"error_type": type(error).__name__}
        message = str(error).strip()
        if message:
            observation["configuration_error"] = message[:512]
    if "error_type" not in observation:
        observation["error_type"] = type(error).__name__
    if "configuration_error" not in observation:
        text = str(error).strip()
        if text:
            observation["configuration_error"] = text[:512]
        elif observation.get("stage"):
            observation["configuration_error"] = "DBX operation failed at stage " + str(observation["stage"])
        else:
            observation["configuration_error"] = "DBX operation failed"
    return observation


def main():
    request = validate_request(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    try:
        observed = execute(request)
        value = result(request, "APPLIED", observed)
    except Exception as error:
        value = result(request, "UNRESOLVED", describe(error))
        atomic_json(sys.argv[2], value)
        raise SystemExit(1)
    atomic_json(sys.argv[2], value)


if __name__ == "__main__":
    main()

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
import hashlib
import json
import os
import platform
import pwd
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from content_files import transaction
from managed_runtime import no_links, owned_file, reload_units, result
from native_config import ConfigurationError
from observations import atomic_json, observer_python, platform_identity, unit_observation, validate_request

import openbao_archive
import openbao_config

VERSION = openbao_config.VERSION
SOURCE_URL = openbao_config.SOURCE_URL
ARCHIVE_SHA256 = openbao_config.ARCHIVE_SHA256
ARCHIVE_SIZE = openbao_config.ARCHIVE_SIZE
REQUIRED = openbao_config.REQUIRED
BINARY_SHA256 = openbao_config.BINARY_SHA256
HOME = openbao_config.HOME
CONF_DIR = openbao_config.CONF_DIR
CONFIG_FILE = openbao_config.CONFIG_FILE
RUNTIME = openbao_config.RUNTIME
MARKER = openbao_config.MARKER
SECRETS_DIR = openbao_config.SECRETS_DIR
INIT_FILE = openbao_config.INIT_FILE
CHECK_TOKEN_FILE = openbao_config.CHECK_TOKEN_FILE
UNIT = openbao_config.UNIT
UNIT_FILE = openbao_config.UNIT_FILE
INSTALL_RECEIPT = openbao_config.INSTALL_RECEIPT
KV_MOUNT = openbao_config.KV_MOUNT
CHECK_POLICY = openbao_config.CHECK_POLICY
API_TIMEOUT = 30
LISTENER_TIMEOUT = 60
UNSEAL_SHARES = 5
UNSEAL_THRESHOLD = 3
CHECK_POLICY_HCL = """path "ambari-openbao/data/ambari-mpack/*" {
  capabilities = ["create", "read", "update", "delete"]
}
path "ambari-openbao/metadata/ambari-mpack/*" {
  capabilities = ["read", "delete"]
}
"""


class CheckFailure(Exception):
    def __init__(self, observation):
        self.observation = observation
        super(CheckFailure, self).__init__(observation.get("configuration_error", "OPENBAO failure"))


class ApiFailure(Exception):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def require_platform():
    if platform.system() != "Linux" or platform.machine() not in {"x86_64", "amd64"}:
        raise ValueError("This OPENBAO package requires Linux x86_64")
    if platform_identity() != ("rocky", "8"):
        raise ValueError("This OPENBAO package supports only Rocky Linux 8")


def unmanaged_openbao():
    found = openbao_config.unmanaged_openbao_paths()
    if found:
        raise ConfigurationError(
            "An unmanaged OpenBao installation was found and will not be taken over: "
            + ", ".join(found)
        )


def ensure_account(user):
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
            raise RuntimeError("Could not create the OPENBAO service group")
        try:
            group = grp.getgrnam(user)
        except KeyError:
            raise RuntimeError("The OPENBAO service group is missing after creation")
    if account is None:
        useradd = shutil.which("useradd") or "/usr/sbin/useradd"
        completed = subprocess.run(
            [useradd, "-r", "-g", group.gr_name, "-M", "-d", "/var/lib/ambari-openbao",
             "-s", "/sbin/nologin", user],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=60, check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError("Could not create the OPENBAO service account")
        try:
            account = pwd.getpwnam(user)
        except KeyError:
            raise RuntimeError("The OPENBAO service account is missing after creation")
    if account.pw_uid == 0:
        raise RuntimeError("The OPENBAO service account must not be root")
    return account.pw_uid, group.gr_gid


def ensure_conf_directory(user, uid, gid):
    no_links(CONF_DIR)
    if not CONF_DIR.parent.exists():
        CONF_DIR.parent.mkdir(parents=True, mode=0o755)
        os.chmod(str(CONF_DIR.parent), 0o755)
    CONF_DIR.mkdir(parents=True, exist_ok=True, mode=0o750)
    no_links(CONF_DIR)
    os.chown(str(CONF_DIR), uid, gid)
    os.chmod(str(CONF_DIR), 0o750)
    return CONF_DIR


def ensure_secrets_directory():
    no_links(SECRETS_DIR)
    if not SECRETS_DIR.parent.exists():
        raise RuntimeError("The OpenBao configuration directory is missing")
    SECRETS_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    no_links(SECRETS_DIR)
    os.chown(str(SECRETS_DIR), 0, 0)
    os.chmod(str(SECRETS_DIR), 0o700)
    return SECRETS_DIR


def assert_ports_free(ports, host=None):
    conflicts = openbao_config.port_conflicts(ports)
    if conflicts:
        details = {
            "stage": "port_conflict",
            "ports": conflicts,
            "configuration_error": "OPENBAO TCP port is already in use: "
            + ", ".join(str(port) for port in conflicts),
        }
        if isinstance(host, str) and host:
            details["host"] = host
        raise CheckFailure(details)


def wait_ports_free(ports, host=None, timeout=10):
    deadline = time.monotonic() + timeout
    while True:
        conflicts = openbao_config.port_conflicts(ports)
        if not conflicts:
            return
        if time.monotonic() >= deadline:
            details = {
                "stage": "port_conflict",
                "ports": conflicts,
                "configuration_error": "OPENBAO TCP port is already in use: "
                + ", ".join(str(port) for port in conflicts),
            }
            if isinstance(host, str) and host:
                details["host"] = host
            raise CheckFailure(details)
        time.sleep(0.5)


def unit_active():
    try:
        return unit_observation(UNIT, None).get("active_state") == "active"
    except Exception:
        return False


def enable_unit():
    systemctl = shutil.which("systemctl") or "/usr/bin/systemctl"
    completed = subprocess.run(
        [systemctl, "enable", UNIT], stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, timeout=60, check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError("Could not enable " + UNIT)


def unit_text(user, data_dir):
    if not isinstance(user, str) or not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", user):
        raise ConfigurationError("Invalid OPENBAO service account for systemd")
    if (not isinstance(data_dir, str) or not data_dir.startswith("/")
            or any(character in data_dir for character in "\r\n\"\\%")):
        raise ConfigurationError("Invalid OPENBAO data directory for systemd")
    launcher = str(Path(CONF_DIR) / "launcher.py")
    python = observer_python()
    return """[Unit]
Description=Ambari managed OpenBao 2.7.4
Documentation=https://openbao.org/docs/
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User={user}
Group={user}
WorkingDirectory={data_dir}
Environment="PYTHONDONTWRITEBYTECODE=1"
Environment="HOME=/var/lib/ambari-openbao"
ExecStart={python} {launcher}
LimitNOFILE=65536
AmbientCapabilities=CAP_NET_BIND_SERVICE
Restart=no
TimeoutStopSec=90
KillMode=control-group
SuccessExitStatus=143
UMask=0027

[Install]
WantedBy=multi-user.target
""".format(user=user, data_dir=data_dir, python=python, launcher=launcher)


def write_unit(user, data_dir):
    text = unit_text(user, data_dir)
    path = Path(UNIT_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    changed = not path.is_file() or path.read_text(encoding="utf-8") != text
    if changed:
        owned_file(path, text, "root", 0o644)
    reload_units()
    enable_unit()
    return {"path": str(path), "changed": changed, "enabled": True}


def runtime_document(values, host, digest):
    return {
        "schema_version": 1,
        "service": "OPENBAO",
        "software_version": VERSION,
        "host": host,
        "openbao_user": values["openbao_user"],
        "data_dir": values["data_dir"],
        "api_port": values["api_port"],
        "cluster_port": values["cluster_port"],
        "config_file": str(CONFIG_FILE),
        "binary": str(Path(HOME) / "bao"),
        "config_sha256": digest,
    }


RUNTIME_KEYS = set(runtime_document({
    "openbao_user": "openbao", "data_dir": "/var/lib/ambari-openbao/raft",
    "api_port": 8200, "cluster_port": 8201,
}, "node1", "0" * 64))


def validate_runtime_document(runtime, host=None):
    if not isinstance(runtime, dict) or set(runtime) != RUNTIME_KEYS:
        raise ValueError("Invalid OPENBAO runtime configuration")
    if (type(runtime.get("schema_version")) is not int or runtime["schema_version"] != 1
            or runtime.get("service") != "OPENBAO"
            or runtime.get("software_version") != VERSION):
        raise ValueError("Invalid OPENBAO runtime identity")
    if (not isinstance(runtime.get("host"), str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", runtime["host"])):
        raise ValueError("Invalid OPENBAO runtime host")
    if host is not None and runtime["host"] != host:
        raise ValueError("OPENBAO runtime belongs to another host")
    if (not isinstance(runtime.get("openbao_user"), str)
            or not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", runtime["openbao_user"])):
        raise ValueError("Invalid OPENBAO runtime user")
    for key in ("data_dir", "config_file", "binary"):
        value = runtime.get(key)
        if (not isinstance(value, str) or not value.startswith("/")
                or ".." in Path(value).parts):
            raise ValueError("Invalid OPENBAO runtime path")
    for key in ("api_port", "cluster_port"):
        if (type(runtime.get(key)) is not int or not 1 <= runtime[key] <= 65535
                or runtime["api_port"] == runtime["cluster_port"]):
            raise ValueError("Invalid OPENBAO runtime listener")
    if (not isinstance(runtime.get("config_sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", runtime["config_sha256"])):
        raise ValueError("Invalid OPENBAO runtime digest")
    return runtime


def read_runtime():
    try:
        value = json.loads(Path(RUNTIME).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    try:
        return validate_runtime_document(value)
    except ValueError:
        return None


def write_runtime_file(user, config):
    payload = json.dumps(config, sort_keys=True) + "\n"
    owned_file(RUNTIME, payload, user, 0o600)


def configuration_applied():
    try:
        runtime_data = Path(RUNTIME).read_bytes()
        runtime = validate_runtime_document(json.loads(runtime_data.decode("utf-8")))
        marker = json.loads(Path(MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return False
    if not isinstance(marker, dict):
        return False
    return (
        type(marker.get("schema_version")) is int and marker.get("schema_version") == 1
        and marker.get("config_sha256") == runtime.get("config_sha256")
        and marker.get("host") == runtime.get("host")
        and marker.get("runtime_sha256") == hashlib.sha256(runtime_data).hexdigest()
    )


def runtime_matches(parameters, host):
    runtime = read_runtime()
    if runtime is None:
        return False
    try:
        digest = openbao_config.configuration_sha256(parameters, host)
        values = openbao_config.settings(parameters, include_content=False)
    except ConfigurationError:
        return False
    return (
        runtime.get("host") == host
        and runtime.get("config_sha256") == digest
        and runtime.get("data_dir") == values["data_dir"]
        and runtime.get("api_port") == values["api_port"]
        and runtime.get("cluster_port") == values["cluster_port"]
        and runtime.get("openbao_user") == values["openbao_user"]
    )


def _version_matches():
    path = Path(HOME) / "bao"
    no_links(path)
    if not path.is_file():
        raise ValueError("The installed OpenBao binary is missing")
    try:
        completed = subprocess.run(
            [str(path), "version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            universal_newlines=True, timeout=30, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        raise ValueError("Could not run the installed OpenBao binary")
    match = re.search(r"^OpenBao v(\S+)", completed.stdout or "", re.MULTILINE)
    if completed.returncode != 0 or not match or match.group(1) != VERSION:
        raise ValueError("The installed OpenBao binary reports a different version")
    return match.group(1)


def installed_versions():
    return {"bao": _version_matches()}


def verify_software_files():
    archive = openbao_archive.verify_installed(
        "openbao", VERSION, ARCHIVE_SHA256, REQUIRED
    )
    if archive.get("required_sha256", {}).get("bao") != BINARY_SHA256:
        raise ValueError("The installed OpenBao binary receipt differs from its pinned digest")
    binary = Path(HOME) / "bao"
    no_links(binary)
    if openbao_archive.digest_file(binary, "sha256") != BINARY_SHA256:
        raise ValueError("The installed OpenBao binary differs from its pinned digest")
    return installed_versions()


def load_install_receipt():
    try:
        receipt = json.loads(Path(INSTALL_RECEIPT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise RuntimeError("The OPENBAO installation receipt is missing or unreadable")
    expected = {
        "schema_version": 1,
        "service": "OPENBAO",
        "version": VERSION,
        "archive_sha256": ARCHIVE_SHA256,
        "binary_sha256": BINARY_SHA256,
    }
    for key, value in expected.items():
        if type(receipt.get(key)) is not type(value) or receipt.get(key) != value:
            raise RuntimeError("The OPENBAO installation receipt belongs to another definition")
    if not isinstance(receipt.get("source_url"), str) or not receipt["source_url"]:
        raise RuntimeError("The OPENBAO installation receipt has no software source")
    return receipt


def installed():
    versions = verify_software_files()
    receipt = load_install_receipt()
    return {
        "version": VERSION,
        "tag": openbao_config.TAG,
        "source_url": receipt["source_url"],
        "default_source_url": SOURCE_URL,
        "archive_sha256": ARCHIVE_SHA256,
        "binary_sha256": BINARY_SHA256,
        "versions": versions,
        "install_receipt": str(INSTALL_RECEIPT),
        "home": str(HOME),
    }


def write_install_receipt(source_url):
    payload = {
        "schema_version": 1,
        "service": "OPENBAO",
        "version": VERSION,
        "source_url": source_url,
        "default_source_url": SOURCE_URL,
        "archive_sha256": ARCHIVE_SHA256,
        "archive_size": ARCHIVE_SIZE,
        "binary_sha256": BINARY_SHA256,
        "installed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    owned_file(INSTALL_RECEIPT, json.dumps(payload, sort_keys=True) + "\n", "root", 0o600)


def install(parameters):
    require_platform()
    values = openbao_config.settings(parameters, include_content=False)
    host = openbao_config.host_value(parameters.get("hostname"))
    if host != values["host"]:
        raise ConfigurationError("OPENBAO install must run on the assigned server host")
    unmanaged_openbao()
    uid, gid = ensure_account(values["openbao_user"])
    ensure_conf_directory(values["openbao_user"], uid, gid)
    ensure_secrets_directory()
    openbao_config.ensure_owned_data_directory(
        values["data_dir"], values["openbao_user"], uid, gid
    )
    if not unit_active():
        assert_ports_free([values["api_port"], values["cluster_port"]], host)
    archive = openbao_archive.install_archive(
        "openbao", VERSION, values["source_url"], ARCHIVE_SHA256, REQUIRED,
        maximum_archive=128 * 1024 * 1024, maximum_expanded=512 * 1024 * 1024,
    )
    write_install_receipt(values["source_url"])
    return {
        "software": installed(),
        "openbao_user": values["openbao_user"],
        "data_dir": values["data_dir"],
        "archive": archive,
    }


def _validate_staged(staged):
    binary = Path(HOME) / "bao"
    no_links(binary)
    if not binary.is_file():
        raise ConfigurationError("The installed OpenBao binary is missing for configuration validation")
    environment = {key: value for key, value in os.environ.items()
                   if key not in {"PYTHONPATH", "PYTHONHOME", "BAO_TOKEN", "VAULT_TOKEN"}}
    try:
        completed = subprocess.run(
            [str(binary), "operator", "validate-config", "-config=" + str(staged["config.hcl"])],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=60, check=False, env=environment,
        )
    except (OSError, subprocess.SubprocessError):
        raise ConfigurationError("OpenBao native configuration validation could not run")
    if completed.returncode != 0:
        raise ConfigurationError("OpenBao native configuration validation failed")


def configure(parameters):
    require_platform()
    values = openbao_config.settings(parameters)
    host = openbao_config.host_value(parameters.get("hostname"))
    if host != values["host"]:
        raise ConfigurationError("OPENBAO configure must run on the assigned server host")
    unmanaged_openbao()
    installed()
    uid, gid = ensure_account(values["openbao_user"])
    ensure_conf_directory(values["openbao_user"], uid, gid)
    ensure_secrets_directory()
    openbao_config.ensure_owned_data_directory(
        values["data_dir"], values["openbao_user"], uid, gid
    )
    if not unit_active():
        assert_ports_free([values["api_port"], values["cluster_port"]], host)
    text = openbao_config.render_configuration(parameters, host)
    digest = openbao_config.configuration_sha256(parameters, host)
    owned_file(
        Path(CONF_DIR) / "launcher.py",
        Path(__file__).with_name("launcher.py").read_text(encoding="utf-8"),
        values["openbao_user"], 0o500,
    )
    unit = write_unit(values["openbao_user"], values["data_dir"])
    with transaction(
        CONF_DIR, {"config.hcl": text}, _validate_staged, values["openbao_user"]
    ) as files:
        pass
    runtime = runtime_document(values, host, digest)
    validate_runtime_document(runtime, host)
    write_runtime_file(values["openbao_user"], runtime)
    return {
        "configuration": {
            "host": host,
            "api_port": values["api_port"],
            "cluster_port": values["cluster_port"],
            "openbao_user": values["openbao_user"],
            "data_dir": values["data_dir"],
            "config_sha256": digest,
            "files": files,
            "unit": unit,
            "configuration_applied": configuration_applied(),
        }
    }


# ---- OpenBao HTTP API helpers ----

def api_request(method, path, port, body=None, token=None, expect=(200,),
                base_host="127.0.0.1", timeout=API_TIMEOUT):
    if not isinstance(path, str) or not path.startswith("/") or "\r" in path or "\n" in path:
        raise ApiFailure("Invalid OpenBao API path")
    if not isinstance(base_host, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.:-]*", base_host):
        raise ApiFailure("Invalid OpenBao API host")
    url = "http://%s:%d%s" % (base_host, port, path)
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if token is not None:
        if not isinstance(token, str) or any(c in token for c in "\r\n\x00"):
            raise ApiFailure("Invalid OpenBao API token")
        headers["X-Vault-Token"] = token
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    opener = urllib.request.build_opener(_NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            code = response.status
            raw = response.read(1024 * 1024 + 1)
    except urllib.error.HTTPError as error:
        code = error.code
        try:
            raw = error.read(1024 * 1024 + 1)
        except Exception:
            raw = b""
    except Exception as error:
        raise ApiFailure("OpenBao API request failed: " + type(error).__name__)
    if len(raw) > 1024 * 1024:
        raise ApiFailure("OpenBao API response exceeds its limit")
    try:
        parsed = json.loads(raw.decode("utf-8")) if raw else {}
    except (ValueError, UnicodeDecodeError):
        raise ApiFailure("OpenBao API returned non-JSON content")
    if code not in expect:
        raise ApiFailure("OpenBao API returned HTTP %d for %s" % (code, path))
    if not isinstance(parsed, dict):
        raise ApiFailure("OpenBao API returned an invalid JSON shape")
    return code, parsed


def _bool(value):
    return type(value) is bool


def _summary(health):
    return {
        "initialized": health.get("initialized"),
        "sealed": health.get("sealed"),
        "standby": health.get("standby"),
        "version": health.get("version"),
    }


def seal_status(port, base_host="127.0.0.1"):
    code, value = api_request("GET", "/v1/sys/seal-status", port, base_host=base_host)
    if (not _bool(value.get("initialized")) or not _bool(value.get("sealed"))
            or value.get("version") != VERSION):
        raise ApiFailure("OpenBao seal-status returned an unexpected identity")
    return value


def health_status(port, base_host="127.0.0.1"):
    code, value = api_request(
        "GET", "/v1/sys/health", port, base_host=base_host,
        expect=(200, 429, 472, 473, 501, 503),
    )
    if (not _bool(value.get("initialized")) or not _bool(value.get("sealed"))
            or value.get("version") != VERSION):
        raise ApiFailure("OpenBao health returned an unexpected identity")
    return code, value


def wait_for_listener(port, host=None, timeout=LISTENER_TIMEOUT):
    deadline = time.monotonic() + timeout
    while True:
        try:
            connection = socket.create_connection(("127.0.0.1", port), timeout=1)
            connection.close()
            break
        except (OSError, socket.error):
            if time.monotonic() >= deadline:
                details = {
                    "stage": "start",
                    "host": host,
                    "configuration_error": "OpenBao did not open its API listener after start",
                }
                raise CheckFailure(details)
            time.sleep(0.5)
    while True:
        try:
            seal_status(port)
            return
        except ApiFailure:
            if time.monotonic() >= deadline:
                details = {
                    "stage": "start",
                    "host": host,
                    "configuration_error": "OpenBao API did not become ready after start",
                }
                raise CheckFailure(details)
            time.sleep(0.5)


def wait_for_active(port, host=None, timeout=LISTENER_TIMEOUT):
    deadline = time.monotonic() + timeout
    while True:
        try:
            code, value = health_status(port)
            if (code == 200 and value.get("initialized") is True
                    and value.get("sealed") is False and value.get("standby") is False):
                return value
        except ApiFailure:
            pass
        if time.monotonic() >= deadline:
            raise CheckFailure({
                "stage": "health",
                "host": host,
                "configuration_error": "OpenBao did not become an active unsealed server on " + str(host),
            })
        time.sleep(0.5)


def _secret_file(path, payload):
    path = Path(path)
    no_links(path)
    owned_file(path, json.dumps(payload, sort_keys=True) + "\n", "root", 0o600)


def _read_init_file():
    path = Path(INIT_FILE)
    no_links(path)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(value, dict):
        return None
    keys = value.get("keys")
    root = value.get("root_token")
    if (type(value.get("schema_version")) is not int or value.get("schema_version") != 1
            or value.get("service") != "OPENBAO"
            or not isinstance(keys, list) or len(keys) < UNSEAL_THRESHOLD
            or any(not isinstance(key, str) or not key for key in keys)
            or not isinstance(root, str) or not root):
        return None
    return value


def _read_check_token():
    path = Path(CHECK_TOKEN_FILE)
    no_links(path)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if (not isinstance(value, dict) or type(value.get("schema_version")) is not int
            or value.get("schema_version") != 1 or value.get("service") != "OPENBAO"
            or not isinstance(value.get("token"), str) or not value["token"]):
        return None
    return value


def _unseal(port, keys, host=None):
    sealed = True
    for key in keys:
        try:
            unused, value = api_request("POST", "/v1/sys/unseal", port, body={"key": key}, timeout=60)
        except ApiFailure:
            raise CheckFailure({
                "stage": "unseal", "host": host,
                "configuration_error": "OpenBao unseal request failed on " + str(host),
            })
        if not _bool(value.get("sealed")):
            raise CheckFailure({
                "stage": "unseal", "host": host,
                "configuration_error": "OpenBao unseal returned an invalid state on " + str(host),
            })
        sealed = value["sealed"]
        if not sealed:
            return
    if sealed:
        raise CheckFailure({
            "stage": "unseal", "host": host,
            "configuration_error": "OpenBao remained sealed after applying the configured shares on " + str(host),
        })


def _initialize(port, host):
    try:
        unused, value = api_request(
            "PUT", "/v1/sys/init", port,
            body={"secret_shares": UNSEAL_SHARES, "secret_threshold": UNSEAL_THRESHOLD},
            timeout=120,
        )
    except ApiFailure:
        raise CheckFailure({
            "stage": "initialize", "host": host,
            "configuration_error": "OpenBao initialization failed on " + str(host),
        })
    keys = value.get("keys_base64") or value.get("keys")
    root = value.get("root_token")
    if (not isinstance(keys, list) or len(keys) != UNSEAL_SHARES
            or any(not isinstance(key, str) or not key for key in keys)
            or not isinstance(root, str) or not root):
        raise CheckFailure({
            "stage": "initialize", "host": host,
            "configuration_error": "OpenBao initialization returned an unexpected response on " + str(host),
        })
    ensure_secrets_directory()
    _secret_file(INIT_FILE, {
        "schema_version": 1, "service": "OPENBAO",
        "keys": keys, "root_token": root,
        "created_at": int(time.time()),
    })
    return {"keys": keys, "root_token": root}


def _check_token_valid(port, token):
    try:
        unused, value = api_request("GET", "/v1/auth/token/lookup-self", port, token=token)
    except ApiFailure:
        return False
    data = value.get("data")
    if not isinstance(data, dict):
        return False
    policies = data.get("policies")
    if not isinstance(policies, list) or CHECK_POLICY not in policies:
        return False
    try:
        api_request("POST", "/v1/auth/token/renew-self", port, body={}, token=token)
    except ApiFailure:
        pass
    return True


def _ensure_mount_and_policy(port, root_token):
    try:
        unused, mounts = api_request("GET", "/v1/sys/mounts", port, token=root_token, timeout=60)
    except ApiFailure:
        raise CheckFailure({"stage": "provision", "configuration_error": "OpenBao mounts could not be read with the protected root token"})
    data = mounts.get("data")
    if not isinstance(data, dict):
        raise CheckFailure({"stage": "provision", "configuration_error": "OpenBao mounts returned an unexpected response"})
    mount = data.get(KV_MOUNT + "/")
    if mount is None:
        try:
            api_request("POST", "/v1/sys/mounts/" + KV_MOUNT, port,
                        body={"type": "kv", "options": {"version": "2"}},
                        token=root_token, expect=(200, 204), timeout=60)
        except ApiFailure:
            raise CheckFailure({"stage": "provision", "configuration_error": "OpenBao KV mount could not be created"})
    else:
        options = mount.get("options") if isinstance(mount, dict) else None
        if (not isinstance(mount, dict) or mount.get("type") != "kv"
                or not isinstance(options, dict) or str(options.get("version")) != "2"):
            raise CheckFailure({"stage": "provision", "configuration_error": "OpenBao mount " + KV_MOUNT + " exists with an incompatible type or version"})
    try:
        api_request("PUT", "/v1/sys/policies/acl/" + CHECK_POLICY, port,
                    body={"policy": CHECK_POLICY_HCL}, token=root_token, expect=(200, 204), timeout=60)
    except ApiFailure:
        raise CheckFailure({"stage": "provision", "configuration_error": "OpenBao check policy could not be written"})


def _ensure_check_token(port):
    current = _read_check_token()
    if current is not None and _check_token_valid(port, current["token"]):
        return current["token"]
    init = _read_init_file()
    if init is None:
        raise CheckFailure({
            "stage": "auth",
            "configuration_error": "OpenBao protected initialization secrets are missing and the check token is not valid",
        })
    root = init["root_token"]
    _ensure_mount_and_policy(port, root)
    try:
        unused, value = api_request(
            "POST", "/v1/auth/token/create", port,
            body={"policies": [CHECK_POLICY], "period": "768h",
                  "display_name": CHECK_POLICY},
            token=root, timeout=60,
        )
    except ApiFailure:
        raise CheckFailure({"stage": "auth", "configuration_error": "OpenBao check token could not be created"})
    auth = value.get("auth")
    token = auth.get("client_token") if isinstance(auth, dict) else None
    if not isinstance(token, str) or not token:
        raise CheckFailure({"stage": "auth", "configuration_error": "OpenBao check token response is missing"})
    _secret_file(CHECK_TOKEN_FILE, {
        "schema_version": 1, "service": "OPENBAO",
        "token": token, "accessor": auth.get("accessor"),
        "policies": auth.get("policies") or [CHECK_POLICY],
        "created_at": int(time.time()),
    })
    return token


def _marker_payload(host, digest):
    return {
        "schema_version": 1,
        "service": "OPENBAO",
        "host": host,
        "software_version": VERSION,
        "config_sha256": digest,
        "written_by": "ambari-openbao",
    }


def _write_applied_marker(port, token, host, digest, base_host="127.0.0.1"):
    key = openbao_config.marker_key(host)
    payload = _marker_payload(host, digest)
    try:
        api_request("POST", "/v1/ambari-openbao/data/" + key, port,
                    body={"data": payload}, token=token, base_host=base_host)
        unused, read = api_request("GET", "/v1/ambari-openbao/data/" + key, port,
                                   token=token, base_host=base_host)
    except ApiFailure:
        raise CheckFailure({
            "stage": "configuration", "host": host,
            "configuration_error": "OpenBao applied-configuration marker could not be written on " + host,
        })
    data = read.get("data")
    if not isinstance(data, dict) or data.get("data") != payload:
        raise CheckFailure({
            "stage": "configuration", "host": host,
            "configuration_error": "OpenBao applied-configuration marker read-back differs on " + host,
        })


def _ensure_runtime_state(values, host, digest):
    port = values["api_port"]
    wait_for_listener(port, host)
    try:
        status = seal_status(port)
    except ApiFailure:
        raise CheckFailure({"stage": "seal", "host": host, "configuration_error": "OpenBao seal-status is unavailable on " + host})
    if status["initialized"] is False:
        if status["sealed"] is not True:
            raise CheckFailure({"stage": "seal", "host": host, "configuration_error": "OpenBao reported an uninitialized but unsealed state on " + host})
        init = _initialize(port, host)
        _unseal(port, init["keys"], host)
    elif status["sealed"] is True:
        init = _read_init_file()
        if init is None:
            raise CheckFailure({
                "stage": "secrets", "host": host,
                "configuration_error": "OpenBao is sealed and its protected initialization secrets are missing on " + host,
            })
        _unseal(port, init["keys"], host)
    active = wait_for_active(port, host)
    token = _ensure_check_token(port)
    _write_applied_marker(port, token, host, digest)
    return {
        "initialized": True,
        "sealed": False,
        "version": VERSION,
        "standby": active.get("standby"),
        "check_token_ready": True,
        "configuration_marker": digest,
        "marker_written": True,
    }


def start(parameters):
    values = openbao_config.settings(parameters, include_content=False)
    host = openbao_config.host_value(parameters.get("hostname"))
    if host != values["host"]:
        raise ConfigurationError("OPENBAO start must run on the assigned server host")
    installed()
    if not runtime_matches(parameters, host):
        raise CheckFailure({
            "stage": "configuration", "host": host,
            "configuration_error": "OpenBao saved configuration has not been applied; run configure before start",
        })
    uid, gid = ensure_account(values["openbao_user"])
    ensure_conf_directory(values["openbao_user"], uid, gid)
    ensure_secrets_directory()
    openbao_config.ensure_owned_data_directory(values["data_dir"], values["openbao_user"], uid, gid)
    digest = openbao_config.configuration_sha256(parameters, host)
    state = unit_observation(UNIT, None)
    if state.get("active_state") == "active":
        if configuration_applied():
            try:
                api = _ensure_runtime_state(values, host, digest)
            except CheckFailure:
                api = None
            if api is not None:
                return {
                    "systemd": state,
                    "configuration_applied": True,
                    "restarted": False,
                    "listeners": True,
                    "api": api,
                }
        try:
            unit_observation(UNIT, "stop")
        except Exception:
            pass
    wait_ports_free([values["api_port"], values["cluster_port"]], host)
    try:
        observed = unit_observation(UNIT, "start")
    except Exception:
        details = {
            "stage": "start", "host": host,
            "configuration_error": "ambari-openbao.service failed to start; inspect the service journal",
        }
        try:
            details["systemd"] = unit_observation(UNIT, None)
        except Exception:
            pass
        raise CheckFailure(details)
    try:
        api = _ensure_runtime_state(values, host, digest)
        if not configuration_applied():
            raise CheckFailure({
                "stage": "configuration", "host": host,
                "configuration_error": "OpenBao local configuration marker was not written after start",
            })
    except Exception:
        try:
            unit_observation(UNIT, "stop")
        except Exception:
            pass
        raise
    return {
        "systemd": observed,
        "configuration_applied": True,
        "restarted": True,
        "listeners": True,
        "api": api,
    }


def stop(parameters):
    return {"systemd": unit_observation(UNIT, "stop"), "data_removed": False}


def status(parameters):
    state = unit_observation(UNIT, None)
    if state.get("active_state") != "active":
        raise RuntimeError("OPENBAO is not active")
    return {"systemd": state, "configuration_applied": configuration_applied()}


def _marker_read(port, host, token, base_host):
    try:
        unused, read = api_request(
            "GET", "/v1/ambari-openbao/data/" + openbao_config.marker_key(host),
            port, token=token, base_host=base_host,
        )
    except ApiFailure:
        return None
    data = read.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("data"), dict):
        return None
    return data["data"]


def _read_write_probe(port, token, execution_id, base_host):
    key = openbao_config.check_key(execution_id, os.urandom(8).hex())
    value = os.urandom(16).hex()
    data_path = "/v1/ambari-openbao/data/" + key
    metadata_path = "/v1/ambari-openbao/metadata/" + key
    cleanup = False
    try:
        try:
            api_request("POST", data_path, port, body={"data": {"value": value}},
                        token=token, base_host=base_host)
            unused, read = api_request("GET", data_path, port, token=token, base_host=base_host)
        except ApiFailure:
            raise CheckFailure({"stage": "read_write", "key": key, "cleanup": False,
                                "configuration_error": "OpenBao KV read/write probe failed"})
        data = read.get("data")
        if not isinstance(data, dict) or data.get("data") != {"value": value}:
            raise CheckFailure({"stage": "read_write", "key": key, "cleanup": False,
                                "configuration_error": "OpenBao KV read probe did not return the written value"})
        try:
            api_request("DELETE", metadata_path, port, token=token,
                        base_host=base_host, expect=(200, 204))
        except ApiFailure:
            raise CheckFailure({"stage": "cleanup", "key": key, "cleanup": False,
                                "configuration_error": "OpenBao KV probe cleanup delete failed"})
        try:
            api_request("GET", data_path, port, token=token, base_host=base_host, expect=(404,))
        except ApiFailure:
            raise CheckFailure({"stage": "cleanup", "key": key, "cleanup": False,
                                "configuration_error": "OpenBao KV probe remains after cleanup"})
        cleanup = True
        return {"key": key, "verified": True, "cleanup": True}
    finally:
        if not cleanup:
            try:
                api_request("DELETE", metadata_path, port, token=token,
                            base_host=base_host, expect=(200, 204, 404))
            except Exception:
                pass


def check(request):
    parameters = request["parameters"]
    values = openbao_config.settings(parameters)
    host = values["host"]
    current = openbao_config.host_value(parameters.get("hostname"))
    port = values["api_port"]
    remote_host = openbao_config.address(host)
    if current != host:
        try:
            code, health = health_status(port, base_host=remote_host)
            status = seal_status(port, base_host=remote_host)
        except ApiFailure as error:
            raise CheckFailure({
                "stage": "health", "host": host, "check_host": current, "remote": True,
                "configuration_error": "OpenBao health verification failed on " + host + ": " + str(error),
            })
        if code != 200 or health.get("initialized") is not True or health.get("sealed") is not False:
            raise CheckFailure({
                "stage": "health", "host": host, "check_host": current, "remote": True,
                "configuration_error": "OpenBao is not initialized and unsealed on " + host,
            })
        if status.get("initialized") is not True or status.get("sealed") is not False:
            raise CheckFailure({
                "stage": "seal", "host": host, "check_host": current, "remote": True,
                "configuration_error": "OpenBao seal status is not active on " + host,
            })
        return {
            "check": {
                "service": "OPENBAO", "host": host, "check_host": current,
                "remote": True, "version": VERSION,
                "health": _summary(health), "seal_status": _summary(status),
                "configuration": "local verification skipped on a remote check host",
            }
        }
    try:
        software = installed()
    except Exception as error:
        raise CheckFailure({
            "stage": "software", "host": host, "error_type": type(error).__name__,
            "configuration_error": "OpenBao software verification failed on " + host,
        })
    try:
        expected_digest = openbao_config.configuration_sha256(parameters, host)
        runtime = json.loads(Path(RUNTIME).read_text(encoding="utf-8"))
        validate_runtime_document(runtime, host)
    except (OSError, ValueError, ConfigurationError) as error:
        raise CheckFailure({
            "stage": "configuration", "host": host, "error_type": type(error).__name__,
            "configuration_error": "OpenBao runtime configuration is missing or invalid on " + host,
        })
    if (runtime["config_sha256"] != expected_digest
            or runtime["api_port"] != values["api_port"]
            or runtime["cluster_port"] != values["cluster_port"]
            or runtime["data_dir"] != values["data_dir"]
            or runtime["openbao_user"] != values["openbao_user"]):
        raise CheckFailure({
            "stage": "configuration", "host": host,
            "configuration_error": "OpenBao saved configuration differs from the applied runtime on " + host + "; run configure and restart",
        })
    if not configuration_applied():
        raise CheckFailure({
            "stage": "configuration", "host": host,
            "configuration_error": "OpenBao saved configuration has not been applied on " + host + "; restart the service",
        })
    try:
        state = unit_observation(UNIT, None)
    except Exception as error:
        raise CheckFailure({
            "stage": "systemd", "host": host, "error_type": type(error).__name__,
            "configuration_error": "Systemd could not report the OpenBao unit on " + host,
        })
    if state.get("active_state") != "active":
        raise CheckFailure({
            "stage": "systemd", "host": host, "systemd": state,
            "configuration_error": "OpenBao unit is not active on " + host,
        })
    try:
        code, health = health_status(port)
        status = seal_status(port)
    except ApiFailure as error:
        raise CheckFailure({
            "stage": "health", "host": host,
            "configuration_error": "OpenBao API health verification failed on " + host + ": " + str(error),
        })
    if code != 200 or health.get("initialized") is not True or health.get("sealed") is not False or health.get("standby") is not False:
        raise CheckFailure({
            "stage": "health", "host": host, "health": _summary(health),
            "configuration_error": "OpenBao is not an active unsealed server on " + host,
        })
    if status.get("initialized") is not True or status.get("sealed") is not False:
        raise CheckFailure({
            "stage": "seal", "host": host, "seal_status": _summary(status),
            "configuration_error": "OpenBao seal status is not active on " + host,
        })
    token_doc = _read_check_token()
    if token_doc is None:
        raise CheckFailure({
            "stage": "auth", "host": host,
            "configuration_error": "OpenBao protected check token file is missing or invalid on " + host,
        })
    token = token_doc["token"]
    if not _check_token_valid(port, token):
        raise CheckFailure({
            "stage": "auth", "host": host,
            "configuration_error": "OpenBao check token is not valid on " + host,
        })
    marker = _marker_read(port, host, token, "127.0.0.1")
    expected_marker = _marker_payload(host, expected_digest)
    if marker is None:
        raise CheckFailure({
            "stage": "configuration", "host": host,
            "configuration_error": "OpenBao applied-configuration marker is missing on " + host,
        })
    if marker != expected_marker:
        raise CheckFailure({
            "stage": "configuration", "host": host,
            "configuration_error": "OpenBao saved configuration has not been applied on " + host + "; restart the service",
        })
    probe = _read_write_probe(port, token, request["execution_id"], "127.0.0.1")
    return {
        "check": {
            "service": "OPENBAO", "host": host, "check_host": current, "remote": False,
            "version": VERSION,
            "health": _summary(health), "seal_status": _summary(status),
            "configuration": {
                "digest": expected_digest,
                "marker_verified": True,
                "marker_host": host,
                "marker_version": VERSION,
            },
            "read_write": probe,
            "systemd": state,
            "software": {"version": software["version"], "binary_sha256": BINARY_SHA256},
        }
    }


def version_check(parameters):
    values = openbao_config.settings(parameters, include_content=False)
    host = openbao_config.host_value(parameters.get("hostname"))
    if host != values["host"]:
        raise ConfigurationError("OPENBAO version check must run on the assigned server host")
    require_platform()
    return {"software": installed(), "host": host}


def execute(request):
    action = request["action"]
    parameters = request["parameters"]
    role = parameters.get("component")
    if role not in {"server", "check"}:
        raise ValueError("Unknown OPENBAO component role")
    if action == "check":
        if role != "check":
            raise ValueError("Only the OPENBAO service check can verify the service")
        return check(request)
    if action == "version":
        if role != "server":
            raise ValueError("Only the OPENBAO_SERVER component can report its version")
        return version_check(parameters)
    if role != "server":
        raise ValueError("Only the OPENBAO_SERVER component can manage the service")
    if action == "install":
        return install(parameters)
    if action == "configure":
        return configure(parameters)
    if action == "start":
        return start(parameters)
    if action == "stop":
        values = openbao_config.settings(parameters, include_content=False)
        host = openbao_config.host_value(parameters.get("hostname"))
        if host != values["host"]:
            raise ConfigurationError("OPENBAO stop must run on the assigned server host")
        return stop(parameters)
    if action == "status":
        values = openbao_config.settings(parameters, include_content=False)
        host = openbao_config.host_value(parameters.get("hostname"))
        if host != values["host"]:
            raise ConfigurationError("OPENBAO status must run on the assigned server host")
        return status(parameters)
    raise ValueError("Unsupported OPENBAO action")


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
            observation["configuration_error"] = "OPENBAO operation failed at stage " + str(observation["stage"])
        else:
            observation["configuration_error"] = "OPENBAO operation failed"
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

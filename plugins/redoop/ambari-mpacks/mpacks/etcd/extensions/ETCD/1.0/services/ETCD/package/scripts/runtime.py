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

import base64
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
from pathlib import Path

from content_files import transaction
from managed_runtime import host_value, no_links, owned_file, reload_units, result
from native_config import ConfigurationError
from observations import atomic_json, observer_python, platform_identity, unit_observation, validate_request

import etcd_archive
import etcd_config

VERSION = etcd_config.VERSION
SOURCE_URL = etcd_config.SOURCE_URL
ARCHIVE_SHA256 = etcd_config.ARCHIVE_SHA256
ARCHIVE_SHA512 = etcd_config.ARCHIVE_SHA512
ARCHIVE_SIZE = etcd_config.ARCHIVE_SIZE
ARCHIVE_PREFIX = etcd_config.ARCHIVE_PREFIX
BINARIES = etcd_config.BINARIES
REQUIRED = etcd_config.REQUIRED

HOME = etcd_config.HOME
CONF_DIR = etcd_config.CONF_DIR
CONFIG_FILE = etcd_config.CONFIG_FILE
RUNTIME = etcd_config.RUNTIME
MARKER = etcd_config.MARKER
UNIT = etcd_config.UNIT
UNIT_FILE = etcd_config.UNIT_FILE
INSTALL_RECEIPT = etcd_config.INSTALL_RECEIPT
MARKER_WAIT_SECONDS = 30


class CheckFailure(Exception):
    def __init__(self, observation):
        self.observation = observation


def require_platform():
    if platform.system() != "Linux" or platform.machine() not in {"x86_64", "amd64"}:
        raise ValueError("This ETCD package requires Linux x86_64")
    if platform_identity() != ("rocky", "8"):
        raise ValueError("This ETCD package supports only Rocky Linux 8")


def unmanaged_etcd():
    found = etcd_config.unmanaged_etcd_paths()
    if found:
        raise ConfigurationError(
            "An unmanaged etcd installation was found and will not be taken over: "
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
            raise RuntimeError("Could not create the ETCD service group")
        try:
            group = grp.getgrnam(user)
        except KeyError:
            raise RuntimeError("The ETCD service group is missing after creation")
    if account is None:
        useradd = shutil.which("useradd") or "/usr/sbin/useradd"
        completed = subprocess.run(
            [useradd, "-r", "-g", group.gr_name, "-M", "-d", "/var/lib/etcd",
             "-s", "/sbin/nologin", user],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=60, check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError("Could not create the ETCD service account")
        try:
            account = pwd.getpwnam(user)
        except KeyError:
            raise RuntimeError("The ETCD service account is missing after creation")
    if account.pw_uid == 0:
        raise RuntimeError("The ETCD service account must not be root")
    return account.pw_uid, group.gr_gid


def ensure_conf_directory(user, uid, gid):
    no_links(CONF_DIR)
    parent = CONF_DIR.parent
    if not parent.exists():
        parent.mkdir(parents=True, mode=0o755)
        os.chmod(str(parent), 0o755)
    CONF_DIR.mkdir(parents=True, exist_ok=True, mode=0o750)
    no_links(CONF_DIR)
    os.chown(str(CONF_DIR), uid, gid)
    os.chmod(str(CONF_DIR), 0o750)
    return CONF_DIR


def assert_ports_free(ports, host=None):
    conflicts = etcd_config.port_conflicts(ports)
    if conflicts:
        details = {
            "stage": "port_conflict",
            "ports": conflicts,
            "configuration_error": "ETCD TCP port is already in use: "
            + ", ".join(str(port) for port in conflicts),
        }
        if isinstance(host, str) and host:
            details["host"] = host
        raise CheckFailure(details)


def wait_ports_free(ports, host=None, timeout=10):
    deadline = time.monotonic() + timeout
    while True:
        conflicts = etcd_config.port_conflicts(ports)
        if not conflicts:
            return
        if time.monotonic() >= deadline:
            details = {
                "stage": "port_conflict",
                "ports": conflicts,
                "configuration_error": "ETCD TCP port is already in use: "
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
        raise ConfigurationError("Invalid ETCD service account for systemd")
    if (not isinstance(data_dir, str) or not data_dir.startswith("/")
            or any(character in data_dir for character in "\r\n\"\\%")):
        raise ConfigurationError("Invalid ETCD data directory for systemd")
    launcher = str(Path(CONF_DIR) / "launcher.py")
    python = observer_python()
    return """[Unit]
Description=Ambari managed etcd 3.5.18
Documentation=https://etcd.io/docs/v3.5/
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User={user}
Group={user}
WorkingDirectory={data_dir}
Environment="PYTHONDONTWRITEBYTECODE=1"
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


def runtime_document(values, host, digest, state):
    return {
        "schema_version": 1,
        "service": "ETCD",
        "software_version": VERSION,
        "host": host,
        "name": host,
        "etcd_user": values["etcd_user"],
        "data_dir": values["data_dir"],
        "client_port": values["client_port"],
        "peer_port": values["peer_port"],
        "cluster_token": values["cluster_token"],
        "config_file": str(CONFIG_FILE),
        "binary": str(Path(HOME) / "etcd"),
        "etcdctl": str(Path(HOME) / "etcdctl"),
        "config_sha256": digest,
        "initial_cluster_state": state,
        "marker_prefix": etcd_config.marker_prefix(values["cluster_token"]),
    }


def read_runtime():
    try:
        value = json.loads(Path(RUNTIME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def write_runtime_file(user, config):
    payload = json.dumps(config, sort_keys=True) + "\n"
    owned_file(RUNTIME, payload, user, 0o600)


def configuration_applied():
    try:
        runtime_data = Path(RUNTIME).read_bytes()
        runtime = json.loads(runtime_data.decode("utf-8"))
        marker = json.loads(Path(MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return False
    if not isinstance(runtime, dict) or not isinstance(marker, dict):
        return False
    digest = runtime.get("config_sha256")
    return (
        type(marker.get("schema_version")) is int and marker.get("schema_version") == 1
        and isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest) is not None
        and marker.get("config_sha256") == digest
        and marker.get("host") == runtime.get("host")
        and marker.get("name") == runtime.get("name")
        and marker.get("runtime_sha256") == hashlib.sha256(runtime_data).hexdigest()
    )


def runtime_matches(parameters, host):
    runtime = read_runtime()
    if runtime is None:
        return False
    digest = etcd_config.configuration_sha256(parameters, host)
    return (
        runtime.get("host") == host
        and runtime.get("name") == host
        and runtime.get("config_sha256") == digest
    )


def _version_matches(binary, arguments, pattern):
    path = Path(HOME) / binary
    no_links(path)
    if not path.is_file():
        raise ValueError("The installed etcd binary is missing: " + binary)
    try:
        completed = subprocess.run(
            [str(path)] + arguments, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            universal_newlines=True, timeout=30, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        raise ValueError("Could not run the installed etcd binary: " + binary)
    match = re.search(pattern, completed.stdout or "", re.MULTILINE)
    if completed.returncode != 0 or not match or match.group(1) != VERSION:
        raise ValueError("The installed etcd binary reports a different version: " + binary)
    return match.group(1)


def installed_versions():
    return {
        "etcd": _version_matches("etcd", ["--version"], r"^etcd Version: (\S+)$"),
        "etcdctl": _version_matches("etcdctl", ["version"], r"^etcdctl version: (\S+)$"),
        "etcdutl": _version_matches("etcdutl", ["version"], r"^etcdutl version: (\S+)$"),
    }


def verify_software_files():
    etcd_archive.verify_installed("etcd", VERSION, ARCHIVE_SHA256, ARCHIVE_SHA512, REQUIRED)
    for name, expected in BINARIES.items():
        path = Path(HOME) / name
        no_links(path)
        if not path.is_file() or etcd_archive.digest_file(path, "sha256") != expected:
            raise ValueError("The installed etcd binary differs from its pinned digest: " + name)
    return installed_versions()


def load_install_receipt():
    try:
        receipt = json.loads(Path(INSTALL_RECEIPT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise RuntimeError("The ETCD installation receipt is missing or unreadable")
    expected = {
        "schema_version": 1,
        "service": "ETCD",
        "version": VERSION,
        "archive_sha256": ARCHIVE_SHA256,
        "archive_sha512": ARCHIVE_SHA512,
        "binaries": BINARIES,
    }
    for key, value in expected.items():
        if type(receipt.get(key)) is not type(value) or receipt.get(key) != value:
            raise RuntimeError("The ETCD installation receipt belongs to another definition")
    if not isinstance(receipt.get("source_url"), str) or not receipt["source_url"]:
        raise RuntimeError("The ETCD installation receipt has no software source")
    return receipt


def installed():
    versions = verify_software_files()
    receipt = load_install_receipt()
    return {
        "version": VERSION,
        "tag": etcd_config.TAG,
        "source_url": receipt["source_url"],
        "default_source_url": SOURCE_URL,
        "archive_sha256": ARCHIVE_SHA256,
        "archive_sha512": ARCHIVE_SHA512,
        "binaries": dict(BINARIES),
        "versions": versions,
        "install_receipt": str(INSTALL_RECEIPT),
        "home": str(HOME),
    }


def write_install_receipt(source_url):
    payload = {
        "schema_version": 1,
        "service": "ETCD",
        "version": VERSION,
        "source_url": source_url,
        "default_source_url": SOURCE_URL,
        "archive_sha256": ARCHIVE_SHA256,
        "archive_sha512": ARCHIVE_SHA512,
        "archive_size": ARCHIVE_SIZE,
        "binaries": dict(BINARIES),
        "installed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    owned_file(
        INSTALL_RECEIPT, json.dumps(payload, sort_keys=True) + "\n", "root", 0o600
    )


def install(parameters):
    require_platform()
    values = etcd_config.settings(parameters, include_content=False)
    unmanaged_etcd()
    uid, gid = ensure_account(values["etcd_user"])
    ensure_conf_directory(values["etcd_user"], uid, gid)
    etcd_config.ensure_owned_data_directory(
        values["data_dir"], values["etcd_user"], uid, gid
    )
    if not unit_active():
        assert_ports_free(
            [values["client_port"], values["peer_port"]], parameters.get("hostname")
        )
    archive = etcd_archive.install_archive(
        "etcd", VERSION, values["source_url"], ARCHIVE_SHA256, ARCHIVE_SHA512,
        ARCHIVE_PREFIX, REQUIRED, maximum_archive=64 * 1024 * 1024,
        maximum_expanded=2 * 1024 ** 3,
    )
    write_install_receipt(values["source_url"])
    software = installed()
    return {
        "software": software,
        "etcd_user": values["etcd_user"],
        "data_dir": values["data_dir"],
        "archive": archive,
    }


def _validate_staged(staged):
    etcd_config.validate_yaml_text(staged["etcd.yaml"].read_text(encoding="utf-8"))


def configure(parameters):
    require_platform()
    values = etcd_config.settings(parameters)
    host = host_value(parameters.get("hostname"))
    if host not in values["hosts"]:
        raise ConfigurationError("The ETCD member host is not in the assigned host list")
    unmanaged_etcd()
    installed()
    uid, gid = ensure_account(values["etcd_user"])
    ensure_conf_directory(values["etcd_user"], uid, gid)
    etcd_config.ensure_owned_data_directory(
        values["data_dir"], values["etcd_user"], uid, gid
    )
    if not unit_active():
        assert_ports_free([values["client_port"], values["peer_port"]], host)
    state = etcd_config.state_for_data_dir(values["data_dir"])
    text = etcd_config.render_configuration(parameters, host, state)
    digest = etcd_config.configuration_sha256(parameters, host)
    runtime = runtime_document(values, host, digest, state)
    write_runtime_file(values["etcd_user"], runtime)
    owned_file(
        Path(CONF_DIR) / "launcher.py",
        Path(__file__).with_name("launcher.py").read_text(encoding="utf-8"),
        values["etcd_user"], 0o500,
    )
    unit = write_unit(values["etcd_user"], values["data_dir"])
    with transaction(
        CONF_DIR, {"etcd.yaml": text}, _validate_staged, values["etcd_user"]
    ) as files:
        pass
    return {
        "configuration": {
            "member_name": host,
            "hosts": values["hosts"],
            "initial_cluster": etcd_config.initial_cluster(
                values["hosts"], values["peer_port"]
            ),
            "cluster_token": values["cluster_token"],
            "config_sha256": digest,
            "initial_cluster_state": state,
            "files": files,
            "unit": unit,
            "configuration_applied": configuration_applied(),
        }
    }


def _listener_ready(host, port):
    for address in ("127.0.0.1", host):
        try:
            connection = socket.create_connection((address, port), timeout=1)
            connection.close()
            return True
        except (OSError, socket.error):
            continue
    return False


def _listeners_ready(host, client_port, peer_port):
    return _listener_ready(host, client_port) and _listener_ready(host, peer_port)


def wait_for_listeners(host, client_port, peer_port, timeout=60):
    deadline = time.monotonic() + timeout
    while True:
        if _listeners_ready(host, client_port, peer_port):
            return
        if time.monotonic() >= deadline:
            details = {
                "stage": "start",
                "host": host,
                "configuration_error": "ETCD did not open its client and peer listeners after start",
            }
            try:
                details["systemd"] = unit_observation(UNIT, None)
            except Exception:
                pass
            raise CheckFailure(details)
        time.sleep(0.5)


def start(parameters):
    values = etcd_config.settings(parameters)
    host = host_value(parameters.get("hostname"))
    if host not in values["hosts"]:
        raise ConfigurationError("The ETCD member host is not in the assigned host list")
    installed()
    if not runtime_matches(parameters, host):
        raise CheckFailure({
            "stage": "configuration",
            "host": host,
            "configuration_error": "ETCD saved configuration has not been applied; run configure before start",
        })
    state = unit_observation(UNIT, None)
    if state.get("active_state") == "active":
        if configuration_applied():
            try:
                wait_for_listeners(
                    host, values["client_port"], values["peer_port"], timeout=10
                )
            except CheckFailure:
                pass
            else:
                return {
                    "systemd": state,
                    "configuration_applied": True,
                    "restarted": False,
                    "listeners": True,
                    "cluster_health": "deferred_to_service_check",
                }
        try:
            unit_observation(UNIT, "stop")
        except Exception:
            pass
    wait_ports_free(
        [values["client_port"], values["peer_port"]], host
    )
    try:
        observed = unit_observation(UNIT, "start")
    except Exception:
        details = {
            "stage": "start",
            "host": host,
            "configuration_error": "ambari-etcd.service failed to start; inspect the service journal",
        }
        try:
            details["systemd"] = unit_observation(UNIT, None)
        except Exception:
            pass
        raise CheckFailure(details)
    wait_for_listeners(host, values["client_port"], values["peer_port"])
    if not configuration_applied():
        details = {
            "stage": "start",
            "host": host,
            "configuration_error": "ETCD local configuration marker was not written after start",
        }
        try:
            details["systemd"] = unit_observation(UNIT, None)
        except Exception:
            pass
        raise CheckFailure(details)
    return {
        "systemd": observed,
        "configuration_applied": True,
        "restarted": True,
        "listeners": True,
        "cluster_health": "deferred_to_service_check",
    }


def stop(parameters):
    return {"systemd": unit_observation(UNIT, "stop"), "data_removed": False}


def status(parameters):
    state = unit_observation(UNIT, None)
    if state.get("active_state") != "active":
        raise RuntimeError("ETCD is not active")
    return {"systemd": state, "configuration_applied": configuration_applied()}


def etcdctl_environment():
    ignored = {
        "PYTHONPATH", "PYTHONHOME", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
        "http_proxy", "https_proxy", "all_proxy", "no_proxy",
    }
    environment = {key: value for key, value in os.environ.items() if key not in ignored}
    environment["ETCDCTL_API"] = "3"
    return environment


def run_etcdctl(etcdctl, endpoint, *arguments, timeout=15):
    command = [
        etcdctl,
        "--endpoints=" + endpoint,
        "--command-timeout=10s",
        "--dial-timeout=5s",
    ] + list(arguments)
    try:
        completed = subprocess.run(
            command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            universal_newlines=True, timeout=timeout, check=False,
            env=etcdctl_environment(),
        )
        return completed.returncode, completed.stdout or "", completed.stderr or ""
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    except OSError as error:
        return 127, "", type(error).__name__


def _json(stdout):
    try:
        return json.loads(stdout)
    except (TypeError, ValueError):
        return None


def endpoint_health(etcdctl, endpoint):
    code, stdout, unused = run_etcdctl(etcdctl, endpoint, "endpoint", "health", "-w", "json")
    if code != 0:
        return False
    value = _json(stdout)
    if not isinstance(value, list) or len(value) != 1 or not isinstance(value[0], dict):
        return False
    return value[0].get("health") is True


def endpoint_status(etcdctl, endpoint):
    code, stdout, unused = run_etcdctl(etcdctl, endpoint, "endpoint", "status", "-w", "json")
    if code != 0:
        return None
    value = _json(stdout)
    if not isinstance(value, list) or len(value) != 1 or not isinstance(value[0], dict):
        return None
    status = value[0].get("Status")
    if not isinstance(status, dict) or status.get("errors"):
        return None
    version = status.get("version")
    if not isinstance(version, str):
        return None
    leader = status.get("leader")
    return {"version": version, "leader": leader}


def members_of(etcdctl, endpoint):
    code, stdout, unused = run_etcdctl(etcdctl, endpoint, "member", "list", "-w", "json")
    if code != 0:
        return None
    value = _json(stdout)
    if not isinstance(value, dict) or not isinstance(value.get("members"), list):
        return None
    result = []
    for item in value["members"]:
        if not isinstance(item, dict):
            return None
        peer_urls = item.get("peerURLs")
        client_urls = item.get("clientURLs")
        if not isinstance(peer_urls, list) or not isinstance(client_urls, list):
            return None
        if any(not isinstance(url, str) for url in peer_urls + client_urls):
            return None
        name = item.get("name")
        if not isinstance(name, str):
            return None
        member_id = item.get("ID")
        if type(member_id) is not int:
            return None
        result.append({
            "id": member_id,
            "name": name,
            "peer_urls": sorted(peer_urls),
            "client_urls": sorted(client_urls),
            "is_learner": bool(item.get("isLearner", False)),
        })
    return result


def _get_prefix(etcdctl, endpoint, prefix):
    code, stdout, unused = run_etcdctl(
        etcdctl, endpoint, "get", "--prefix", prefix, "-w", "json"
    )
    if code != 0:
        return None
    value = _json(stdout)
    if not isinstance(value, dict):
        return None
    kvs = value.get("kvs") or []
    if not isinstance(kvs, list):
        return None
    result = {}
    for item in kvs:
        if not isinstance(item, dict):
            return None
        try:
            key = base64.b64decode(item.get("key", "")).decode("utf-8")
            content = base64.b64decode(item.get("value", "")).decode("utf-8")
        except Exception:
            return None
        result[key] = content
    return result


def _quorum_facts(hosts, healthy_hosts, leader_id=None, leader_host=None):
    required = len(hosts) // 2 + 1
    return {
        "required": required,
        "healthy": len(healthy_hosts),
        "total": len(hosts),
        "available": len(healthy_hosts) >= required,
        "leader_id": leader_id,
        "leader_host": leader_host,
        "degraded_hosts": [host for host in hosts if host not in healthy_hosts],
    }


def _read_write_probe(etcdctl, endpoint, execution_id):
    key = "/ambari-mpack/etcd/checks/" + execution_id + "-" + os.urandom(8).hex()
    value = os.urandom(16).hex()
    cleanup_confirmed = False
    try:
        code, unused, unused = run_etcdctl(etcdctl, endpoint, "put", key, value)
        if code != 0:
            raise CheckFailure({
                "stage": "read_write", "key": key, "cleanup": False,
                "configuration_error": "ETCD write probe failed",
            })
        code, stdout, unused = run_etcdctl(
            etcdctl, endpoint, "get", key, "--print-value-only"
        )
        if code != 0 or stdout.strip() != value:
            raise CheckFailure({
                "stage": "read_write", "key": key, "cleanup": False,
                "configuration_error": "ETCD read probe did not return the written value",
            })
        code, unused, unused = run_etcdctl(etcdctl, endpoint, "del", key)
        if code != 0:
            raise CheckFailure({
                "stage": "cleanup", "key": key, "cleanup": False,
                "configuration_error": "ETCD probe cleanup delete failed",
            })
        code, stdout, unused = run_etcdctl(
            etcdctl, endpoint, "get", key, "--print-value-only"
        )
        if code != 0 or stdout.strip():
            raise CheckFailure({
                "stage": "cleanup", "key": key, "cleanup": False,
                "configuration_error": "ETCD probe key remains after cleanup",
            })
        cleanup_confirmed = True
        return {"key": key, "verified": True, "cleanup": True}
    finally:
        if not cleanup_confirmed:
            try:
                run_etcdctl(etcdctl, endpoint, "del", key, timeout=10)
            except Exception:
                pass


def _verify_applied_markers(etcdctl, endpoint, prefix, hosts, expected):
    deadline = time.monotonic() + MARKER_WAIT_SECONDS
    values = None
    while True:
        values = _get_prefix(etcdctl, endpoint, prefix)
        if values is None:
            if time.monotonic() >= deadline:
                raise CheckFailure({
                    "stage": "configuration", "prefix": prefix,
                    "configuration_error": "ETCD applied configuration markers could not be read",
                })
        else:
            missing = [host for host in hosts if prefix + host not in values]
            if not missing:
                break
            if time.monotonic() >= deadline:
                raise CheckFailure({
                    "stage": "configuration", "prefix": prefix,
                    "missing_hosts": missing,
                    "configuration_error": "ETCD applied configuration markers are missing for host(s): "
                    + ", ".join(missing),
                })
        time.sleep(0.5)
    stale, invalid = [], []
    for host in hosts:
        try:
            marker = json.loads(values[prefix + host])
        except (TypeError, ValueError):
            invalid.append(host)
            continue
        if (not isinstance(marker, dict) or marker.get("schema_version") != 1
                or marker.get("service") != "ETCD" or marker.get("name") != host
                or marker.get("host") != host or marker.get("software_version") != VERSION):
            invalid.append(host)
        elif marker.get("config_sha256") != expected[host]:
            stale.append(host)
    if stale or invalid:
        details = {
            "stage": "configuration",
            "prefix": prefix,
            "configuration_error": "ETCD saved configuration has not been applied on host(s): "
            + ", ".join(stale + invalid),
        }
        if stale:
            details["stale_hosts"] = stale
        if invalid:
            details["invalid_hosts"] = invalid
        raise CheckFailure(details)
    return {host: expected[host] for host in hosts}


def check(request):
    parameters = request["parameters"]
    values = etcd_config.settings(parameters)
    hosts = values["hosts"]
    installed()
    etcdctl = str(Path(HOME) / "etcdctl")
    endpoints = {
        host: etcd_config.client_url(host, values["client_port"]) for host in hosts
    }
    health = {}
    statuses = {}
    for host in hosts:
        healthy = endpoint_health(etcdctl, endpoints[host])
        health[host] = healthy
        statuses[host] = endpoint_status(etcdctl, endpoints[host]) if healthy else None
    healthy_hosts = [
        host for host in hosts if health.get(host) and statuses.get(host) is not None
    ]
    degraded = [host for host in hosts if host not in healthy_hosts]
    if not healthy_hosts:
        if any(health.values()):
            raise CheckFailure({
                "stage": "status",
                "hosts": hosts,
                "configuration_error": "ETCD endpoints are reachable but their status could not be verified",
            })
        raise CheckFailure({
            "stage": "connectivity",
            "hosts": hosts,
            "configuration_error": "No assigned ETCD member endpoint is healthy",
        })
    query_host = healthy_hosts[0]
    query_endpoint = endpoints[query_host]
    members = members_of(etcdctl, query_endpoint) or []
    membership_errors = []
    if not members:
        membership_errors.append("ETCD member list is unavailable")
    if len(members) != len(hosts):
        membership_errors.append("ETCD member count differs from the assigned hosts")
    names = [member["name"] for member in members]
    if sorted(names) != sorted(hosts):
        membership_errors.append("ETCD member names differ from the assigned hosts")
    if len(set(names)) != len(names):
        membership_errors.append("ETCD contains duplicate member names")
    id_to_host = {}
    for member in members:
        if member["is_learner"]:
            membership_errors.append("ETCD learner members are not supported")
        if member["name"] not in hosts:
            continue
        id_to_host[member["id"]] = member["name"]
        expected_peer = etcd_config.peer_url(member["name"], values["peer_port"])
        expected_client = etcd_config.client_url(member["name"], values["client_port"])
        if member["peer_urls"] != [expected_peer]:
            membership_errors.append("ETCD peer URL differs from the configured URL")
        if member["client_urls"] != [expected_client]:
            membership_errors.append("ETCD client URL differs from the configured URL")
    version_errors = [
        host for host in healthy_hosts if statuses[host]["version"] != VERSION
    ]
    leaders = []
    for host in healthy_hosts:
        leader = statuses[host].get("leader")
        if type(leader) is int and leader > 0:
            leaders.append(leader)
        else:
            leaders.append(None)
    leader_id = None
    leader_host = None
    leader_errors = []
    if not leaders or any(leader is None for leader in leaders):
        leader_errors.append("ETCD has no leader")
    elif len(set(leaders)) != 1:
        leader_errors.append("ETCD members disagree on the leader")
    else:
        leader_id = leaders[0]
        leader_host = id_to_host.get(leader_id)
        if leader_host is None:
            leader_errors.append("ETCD leader is not a known member")
        elif leader_host not in healthy_hosts:
            leader_errors.append("ETCD leader is not healthy")
    quorum = _quorum_facts(hosts, healthy_hosts, leader_id, leader_host)
    if membership_errors:
        raise CheckFailure({
            "stage": "membership",
            "hosts": hosts,
            "quorum": quorum,
            "configuration_error": "; ".join(membership_errors),
        })
    if version_errors:
        raise CheckFailure({
            "stage": "version",
            "hosts": hosts,
            "version": VERSION,
            "version_mismatch_hosts": version_errors,
            "quorum": quorum,
            "configuration_error": "ETCD member version differs from " + VERSION,
        })
    if not quorum["available"]:
        raise CheckFailure({
            "stage": "quorum",
            "hosts": hosts,
            "quorum": quorum,
            "configuration_error": "ETCD has no available quorum",
        })
    if leader_errors:
        raise CheckFailure({
            "stage": "quorum",
            "hosts": hosts,
            "quorum": quorum,
            "configuration_error": "; ".join(leader_errors),
        })
    if degraded:
        raise CheckFailure({
            "stage": "member_health",
            "hosts": hosts,
            "quorum": quorum,
            "degraded_hosts": degraded,
            "configuration_error": "ETCD is degraded: unhealthy assigned member(s): "
            + ", ".join(degraded),
        })
    probe = _read_write_probe(etcdctl, query_endpoint, request["execution_id"])
    digest = {
        host: etcd_config.configuration_sha256(parameters, host) for host in hosts
    }
    prefix = etcd_config.marker_prefix(values["cluster_token"])
    applied = _verify_applied_markers(
        etcdctl, query_endpoint, prefix, hosts, digest
    )
    return {
        "check": {
            "service": "ETCD",
            "version": VERSION,
            "hosts": hosts,
            "members": sorted(members, key=lambda member: member["name"]),
            "quorum": quorum,
            "configuration": {
                "prefix": prefix,
                "applied": applied,
                "markers_verified": True,
            },
            "read_write": probe,
            "software": {"version": VERSION, "binaries": dict(BINARIES)},
        }
    }


def execute(request):
    action = request["action"]
    parameters = request["parameters"]
    role = parameters.get("component")
    if role not in {"server", "check"}:
        raise ValueError("Unknown ETCD component role")
    if action == "check":
        return check(request)
    if action == "version":
        require_platform()
        return {"software": installed()}
    if action == "install":
        if role != "server":
            raise ValueError("Only the ETCD component can install the software")
        return install(parameters)
    if action == "configure":
        if role != "server":
            raise ValueError("Only the ETCD component can configure the service")
        return configure(parameters)
    if action == "start":
        if role != "server":
            raise ValueError("Only the ETCD component can start the service")
        return start(parameters)
    if action == "stop":
        if role != "server":
            raise ValueError("Only the ETCD component can stop the service")
        return stop(parameters)
    if action == "status":
        if role != "server":
            raise ValueError("Only the ETCD component can report status")
        return status(parameters)
    raise ValueError("Unsupported ETCD action")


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
            observation["configuration_error"] = "ETCD operation failed at stage " + str(observation["stage"])
        else:
            observation["configuration_error"] = "ETCD operation failed"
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

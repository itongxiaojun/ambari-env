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
import urllib.request
from pathlib import Path

from content_files import transaction
from managed_runtime import host_value, no_links, owned_file, reload_units, result
from native_config import ConfigurationError
from observations import (atomic_json, observer_python, platform_identity,
                          unit_observation, validate_request)

import tidb_archive
import tidb_config

VERSION = tidb_config.VERSION
PACKAGES = tidb_config.PACKAGES
HOME = tidb_config.HOME
CONF_DIR = tidb_config.CONF_DIR
INSTALL_RECEIPT = tidb_config.INSTALL_RECEIPT
ROLES = tidb_config.ROLES
CONFIG_FILES = tidb_config.CONFIG_FILES
RUNTIME_FILES = tidb_config.RUNTIME_FILES
MARKER_FILES = tidb_config.MARKER_FILES
UNITS = tidb_config.UNITS
BINARIES = tidb_config.BINARIES
CONTENT_TYPES = tidb_config.CONTENT_TYPES
OWNERSHIP_MARKER = tidb_config.OWNERSHIP_MARKER
SERVICE = tidb_config.SERVICE

TIKV_NOFILE = 131072
DEFAULT_NOFILE = 65536
SQL_VERSION = "8.0.11-TiDB-v8.5.0"


class CheckFailure(Exception):
    def __init__(self, observation):
        self.observation = observation


def require_platform():
    if platform.system() != "Linux" or platform.machine() not in {"x86_64", "amd64"}:
        raise ValueError("This TIDB package requires Linux x86_64")
    if platform_identity() != ("rocky", "8"):
        raise ValueError("This TIDB package supports only Rocky Linux 8")


def unmanaged_tidb():
    found = tidb_config.unmanaged_tidb_paths()
    if found:
        raise ConfigurationError(
            "An unmanaged TiDB/TiKV/PD installation was found and will not be taken over: "
            + ", ".join(found)
        )


def runtime_path(role):
    return CONF_DIR / RUNTIME_FILES[role]


def marker_path(role):
    return CONF_DIR / MARKER_FILES[role]


def config_path(role):
    return CONF_DIR / CONFIG_FILES[role]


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
            raise RuntimeError("Could not create the TIDB service group")
        try:
            group = grp.getgrnam(user)
        except KeyError:
            raise RuntimeError("The TIDB service group is missing after creation")
    if account is None:
        useradd = shutil.which("useradd") or "/usr/sbin/useradd"
        completed = subprocess.run(
            [useradd, "-r", "-g", group.gr_name, "-M", "-d", "/var/lib/tidb",
             "-s", "/sbin/nologin", user],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=60, check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError("Could not create the TIDB service account")
        try:
            account = pwd.getpwnam(user)
        except KeyError:
            raise RuntimeError("The TIDB service account is missing after creation")
    if account.pw_uid == 0:
        raise RuntimeError("The TIDB service account must not be root")
    return account.pw_uid, group.gr_gid


def ensure_conf_directory(uid, gid):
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


def ensure_log_directory(values, uid, gid):
    path = Path(values["log_dir"])
    no_links(path)
    if path.exists() and not path.is_dir():
        raise ConfigurationError("tidb-env/log_dir exists but is not a directory")
    path.mkdir(parents=True, exist_ok=True, mode=0o750)
    os.chown(str(path), uid, gid)
    os.chmod(str(path), 0o750)
    home = Path("/var/lib/tidb")
    no_links(home)
    if not home.exists():
        home.mkdir(parents=True, mode=0o750)
    if home.is_dir():
        os.chown(str(home), uid, gid)
        os.chmod(str(home), 0o750)


def _write_marker(path, payload):
    path = Path(path)
    no_links(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.parent / (".ambari-owned-" + os.urandom(8).hex())
    descriptor = os.open(str(temporary), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(str(temporary), str(path))
        descriptor = os.open(str(path.parent), os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    finally:
        if temporary.exists():
            temporary.unlink()


def _chown_tree(path, uid, gid, marker):
    for current, directories, files in os.walk(str(path), topdown=True, followlinks=False):
        for name in list(directories) + list(files):
            entry = Path(current) / name
            if entry.is_symlink():
                raise ConfigurationError("TIDB data directory must not contain symbolic links")
            if entry == marker:
                continue
            os.chown(str(entry), uid, gid)


def ensure_owned_data_directory(path, user, role, uid, gid):
    path = Path(path)
    try:
        no_links(path)
    except ValueError:
        raise ConfigurationError("TIDB data directory must not traverse symbolic links")
    marker = path / OWNERSHIP_MARKER
    expected = {"schema_version": 1, "service": SERVICE, "role": role,
                "service_user": user}
    if path.exists():
        if not path.is_dir():
            raise ConfigurationError("tidb-env data directory exists but is not a directory")
        if marker.is_symlink():
            raise ConfigurationError("TIDB data directory ownership marker is a symlink")
        if marker.is_file():
            try:
                payload = json.loads(marker.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raise ConfigurationError("TIDB data directory ownership marker is invalid")
            if (not isinstance(payload, dict) or payload.get("schema_version") != 1
                    or payload.get("service") != SERVICE
                    or not isinstance(payload.get("role"), str)
                    or not isinstance(payload.get("service_user"), str)):
                raise ConfigurationError("TIDB data directory ownership marker is invalid")
            if payload.get("service_user") != user:
                _chown_tree(path, uid, gid, marker)
        elif any(path.iterdir()):
            raise ConfigurationError(
                "tidb-env data directory is not empty and was not created by this TIDB service"
            )
    else:
        path.mkdir(parents=True, mode=0o700)
        os.chmod(str(path), 0o700)
    os.chown(str(path), uid, gid)
    os.chmod(str(path), 0o700)
    payload = None
    if marker.is_file():
        try:
            payload = json.loads(marker.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            payload = None
    if payload != expected:
        _write_marker(marker, expected)
    return path


def ensure_role_directories(values, role, uid, gid):
    ensure_log_directory(values, uid, gid)
    if role in ("pd", "tikv"):
        data_dir = values["pd_data_dir"] if role == "pd" else values["tikv_data_dir"]
        ensure_owned_data_directory(data_dir, values["service_user"], role, uid, gid)
    elif role == "tidb":
        ensure_log_directory(values, uid, gid)


def assert_ports_free(ports, host=None):
    conflicts = tidb_config.port_conflicts(ports)
    if conflicts:
        details = {
            "stage": "port_conflict",
            "ports": conflicts,
            "configuration_error": "TIDB TCP port is already in use: "
            + ", ".join(str(port) for port in conflicts),
        }
        if isinstance(host, str) and host:
            details["host"] = host
        raise CheckFailure(details)


def wait_ports_free(ports, host=None, timeout=30):
    deadline = time.monotonic() + timeout
    while True:
        conflicts = tidb_config.port_conflicts(ports)
        if not conflicts:
            return
        if time.monotonic() >= deadline:
            details = {
                "stage": "port_conflict",
                "ports": conflicts,
                "configuration_error": "TIDB TCP port is already in use: "
                + ", ".join(str(port) for port in conflicts),
            }
            if isinstance(host, str) and host:
                details["host"] = host
            raise CheckFailure(details)
        time.sleep(0.5)


def unit_active(role):
    try:
        return unit_observation(UNITS[role], None).get("active_state") == "active"
    except Exception:
        return False


def enable_unit(role):
    systemctl = shutil.which("systemctl") or "/usr/bin/systemctl"
    completed = subprocess.run(
        [systemctl, "enable", UNITS[role]], stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, timeout=60, check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError("Could not enable " + UNITS[role])


def unit_text(role, user, working_directory):
    if role not in ROLES:
        raise ConfigurationError("Unknown TIDB component role")
    if not isinstance(user, str) or not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", user):
        raise ConfigurationError("Invalid TIDB service account for systemd")
    if (not isinstance(working_directory, str) or not working_directory.startswith("/")
            or any(character in working_directory for character in "\r\n\"\\%")):
        raise ConfigurationError("Invalid TIDB working directory for systemd")
    launcher = str(Path(CONF_DIR) / "launcher.py")
    python = observer_python()
    limit = TIKV_NOFILE if role == "tikv" else DEFAULT_NOFILE
    return """[Unit]
Description=Ambari managed TiDB {role} {version}
Documentation=https://docs.pingcap.com/tidb/stable/
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User={user}
Group={user}
WorkingDirectory={working_directory}
Environment="PYTHONDONTWRITEBYTECODE=1"
ExecStart={python} {launcher} {role}
LimitNOFILE={limit}
Restart=no
TimeoutStopSec=120
KillMode=control-group
SuccessExitStatus=143
UMask=0027

[Install]
WantedBy=multi-user.target
""".format(role=role, version=VERSION, user=user,
           working_directory=working_directory, python=python,
           launcher=launcher, limit=limit)


def write_unit(role, user, working_directory):
    text = unit_text(role, user, working_directory)
    path = Path("/etc/systemd/system") / UNITS[role]
    path.parent.mkdir(parents=True, exist_ok=True)
    changed = not path.is_file() or path.read_text(encoding="utf-8") != text
    if changed:
        owned_file(path, text, "root", 0o644)
    reload_units()
    enable_unit(role)
    return {"path": str(path), "changed": changed, "enabled": True}


def write_launcher(user):
    content = Path(__file__).with_name("launcher.py").read_text(encoding="utf-8")
    owned_file(CONF_DIR / "launcher.py", content, user, 0o500)
    return {"path": str(CONF_DIR / "launcher.py")}


def runtime_document(values, role, host, digest, file_digest, state):
    return {
        "schema_version": 1,
        "service": SERVICE,
        "software_version": VERSION,
        "role": role,
        "host": host,
        "service_user": values["service_user"],
        "config_file": str(config_path(role)),
        "binary": str(Path(HOME) / BINARIES[role]),
        "config_sha256": digest,
        "config_file_sha256": file_digest,
        "initial_cluster_state": state,
        "data_dir": tidb_config.role_data_dir(values, role),
        "log_dir": values["log_dir"],
        "pd_hosts": values["pd_hosts"],
        "tikv_hosts": values["tikv_hosts"],
        "tidb_hosts": values["tidb_hosts"],
        "pd_endpoints": tidb_config.pd_endpoints(
            values["pd_hosts"], values["pd_client_port"]),
    }


def write_runtime_file(role, user, config):
    payload = json.dumps(config, sort_keys=True) + "\n"
    owned_file(runtime_path(role), payload, user, 0o600)


def read_runtime(role):
    try:
        value = json.loads(runtime_path(role).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def configuration_applied(role):
    try:
        runtime_data = runtime_path(role).read_bytes()
        runtime = json.loads(runtime_data.decode("utf-8"))
        marker = json.loads(marker_path(role).read_text(encoding="utf-8"))
        config = config_path(role).read_bytes()
    except (OSError, ValueError, UnicodeDecodeError):
        return False
    if not isinstance(runtime, dict) or not isinstance(marker, dict):
        return False
    digest = runtime.get("config_sha256")
    file_digest = runtime.get("config_file_sha256")
    return (
        type(marker.get("schema_version")) is int and marker.get("schema_version") == 1
        and marker.get("service") == SERVICE
        and marker.get("role") == role
        and marker.get("host") == runtime.get("host")
        and isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest) is not None
        and isinstance(file_digest, str)
        and re.fullmatch(r"[0-9a-f]{64}", file_digest) is not None
        and marker.get("config_sha256") == digest
        and marker.get("config_file_sha256") == file_digest
        and marker.get("runtime_sha256") == hashlib.sha256(runtime_data).hexdigest()
        and hashlib.sha256(config).hexdigest() == file_digest
    )


def runtime_matches(parameters, host):
    role = tidb_config.role_value(parameters)
    runtime = read_runtime(role)
    if runtime is None:
        return False
    digest = tidb_config.configuration_sha256(parameters, host, role)
    if runtime.get("role") != role or runtime.get("host") != host:
        return False
    if runtime.get("config_sha256") != digest:
        return False
    try:
        config = config_path(role).read_bytes()
    except OSError:
        return False
    return (isinstance(runtime.get("config_file_sha256"), str)
            and hashlib.sha256(config).hexdigest() == runtime["config_file_sha256"])


def _version_matches(role, arguments):
    spec = PACKAGES[role]
    path = Path(HOME) / spec["member"]
    try:
        no_links(path)
    except ValueError:
        raise ValueError("Managed TIDB binary path is unsafe: " + spec["member"])
    if not path.is_file():
        raise ValueError("The installed TiDB binary is missing: " + spec["member"])
    try:
        completed = subprocess.run(
            [str(path)] + arguments, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            universal_newlines=True, timeout=60, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        raise ValueError("Could not run the installed TiDB binary: " + spec["member"])
    match = re.search(r"Release Version:\s+(v?[0-9][0-9A-Za-z.+-]*)",
                      completed.stdout or "", re.MULTILINE)
    if completed.returncode != 0 or not match:
        raise ValueError("The installed TiDB binary reported no version: " + spec["member"])
    observed = match.group(1)
    if observed.lstrip("v") != VERSION:
        raise ValueError("The installed TiDB binary reports a different version: " + spec["member"])
    return observed


def installed_versions():
    return {
        "pd": _version_matches("pd", ["--version"]),
        "tikv": _version_matches("tikv", ["--version"]),
        "tidb": _version_matches("tidb", ["-V"]),
    }


def verify_software_files():
    tidb_archive.verify_installed()
    for role, spec in PACKAGES.items():
        path = Path(HOME) / spec["member"]
        no_links(path)
        if not path.is_file() or tidb_archive.digest_file(path, "sha256") != spec["binary_sha256"]:
            raise ValueError("The installed TiDB binary differs from its pinned digest: " + spec["member"])
    return installed_versions()


def installed():
    versions = verify_software_files()
    receipt = tidb_archive.verify_installed()
    return {
        "version": VERSION,
        "license": "Apache-2.0",
        "home": str(HOME),
        "install_receipt": str(INSTALL_RECEIPT),
        "packages": {
            role: {
                "source_url": spec["url"],
                "archive_sha256": spec["sha256"],
                "archive_sha512": spec["sha512"],
                "binary": spec["member"],
                "binary_sha256": spec["binary_sha256"],
                "git_commit": spec["git_commit"],
            }
            for role, spec in PACKAGES.items()
        },
        "versions": versions,
        "installed_at": receipt.get("installed_at"),
    }


def install(parameters):
    require_platform()
    role = tidb_config.role_value(parameters)
    if role not in ROLES:
        raise ValueError("Only a TiDB, TiKV or PD component can install the software")
    values = tidb_config.settings(parameters, include_content=False)
    host = host_value(parameters.get("hostname"))
    if host not in tidb_config.role_hosts(values, role):
        raise ConfigurationError("The TIDB component host is not in its assigned host list")
    unmanaged_tidb()
    uid, gid = ensure_account(values["service_user"])
    ensure_conf_directory(uid, gid)
    ensure_role_directories(values, role, uid, gid)
    if not unit_active(role):
        assert_ports_free(tidb_config.role_ports(values, role), host)
    receipt = tidb_archive.install_binaries()
    write_launcher(values["service_user"])
    unit = write_unit(role, values["service_user"], str(tidb_config.role_data_dir(values, role)))
    software = installed()
    return {
        "software": software,
        "role": role,
        "host": host,
        "data_dir": str(tidb_config.role_data_dir(values, role)),
        "log_dir": values["log_dir"],
        "unit": unit,
        "archive_receipt": receipt,
    }


def _binary_config_check(role, path):
    binary = str(Path(HOME) / BINARIES[role])
    if role == "pd":
        command = [binary, "--config-check", "--config", str(path)]
    elif role == "tikv":
        command = [binary, "--config-check", "-C", str(path)]
    else:
        command = [binary, "-config-check", "-config", str(path)]
    try:
        completed = subprocess.run(
            command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=60, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        raise ConfigurationError("Could not run the TiDB 8.5.0 configuration check for " + role)
    if completed.returncode != 0:
        raise ConfigurationError(
            "Native TOML configuration failed the TiDB 8.5.0 configuration check for " + role
        )


def configure(parameters):
    require_platform()
    role = tidb_config.role_value(parameters)
    if role not in ROLES:
        raise ValueError("Only a TiDB, TiKV or PD component can configure the service")
    values = tidb_config.settings(parameters)
    host = host_value(parameters.get("hostname"))
    if host not in tidb_config.role_hosts(values, role):
        raise ConfigurationError("The TIDB component host is not in its assigned host list")
    unmanaged_tidb()
    installed()
    uid, gid = ensure_account(values["service_user"])
    ensure_conf_directory(uid, gid)
    ensure_role_directories(values, role, uid, gid)
    if not unit_active(role):
        assert_ports_free(tidb_config.role_ports(values, role), host)
    state = "new"
    if role == "pd":
        state = tidb_config.state_for_data_dir(values["pd_data_dir"])
    text = tidb_config.render_configuration(parameters, role, host, state)
    digest = tidb_config.configuration_sha256(parameters, host, role)
    file_digest = tidb_config.file_sha256(text)
    runtime = runtime_document(values, role, host, digest, file_digest, state)
    write_launcher(values["service_user"])
    unit = write_unit(role, values["service_user"], str(tidb_config.role_data_dir(values, role)))

    def validate(staged):
        _binary_config_check(role, staged[CONFIG_FILES[role]])

    with transaction(CONF_DIR, {CONFIG_FILES[role]: text}, validate,
                     values["service_user"]) as files:
        pass
    write_runtime_file(role, values["service_user"], runtime)
    configuration = {
        "role": role,
        "host": host,
        "config_sha256": digest,
        "config_file_sha256": file_digest,
        "initial_cluster_state": state,
        "files": files,
        "unit": unit,
        "configuration_applied": configuration_applied(role),
    }
    if role == "pd":
        configuration["member_name"] = tidb_config.member_name(host)
        configuration["initial_cluster"] = tidb_config.initial_cluster(
            values["pd_hosts"], values["pd_peer_port"]
        )
        configuration["pd_hosts"] = values["pd_hosts"]
    return {"configuration": configuration}


def _tcp_ready(host, port):
    for address in ("127.0.0.1", host):
        try:
            connection = socket.create_connection((address, port), timeout=1)
            connection.close()
            return True
        except (OSError, socket.error):
            continue
    return False


def _local_ready(role, host, values):
    return all(_tcp_ready(host, port) for port in tidb_config.role_ports(values, role))


def wait_local_ready(role, host, values, timeout=120):
    deadline = time.monotonic() + timeout
    while True:
        if _local_ready(role, host, values):
            return True
        if time.monotonic() >= deadline:
            details = {
                "stage": "start",
                "host": host,
                "role": role,
                "configuration_error": "TiDB component did not open its listeners after start: " + role,
            }
            try:
                details["systemd"] = unit_observation(UNITS[role], None)
            except Exception:
                pass
            raise CheckFailure(details)
        time.sleep(0.5)


def _mysql_client():
    client = shutil.which("mysql") or "/usr/bin/mysql"
    if not os.path.isfile(client):
        raise ConfigurationError(
            "The MySQL client (mysql) is required for TiDB authentication and SQL checks"
        )
    return client


def run_mysql(host, port, password, statement, timeout=30):
    if not isinstance(statement, str) or not statement.strip() or len(statement) > 65536:
        raise ConfigurationError("Invalid TiDB SQL check statement")
    client = _mysql_client()
    environment = {
        key: value for key, value in os.environ.items()
        if key not in {"PYTHONPATH", "PYTHONHOME", "MYSQL_PWD",
                       "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
                       "http_proxy", "https_proxy", "all_proxy", "no_proxy"}
    }
    if password:
        environment["MYSQL_PWD"] = password
    command = [
        client, "--no-defaults", "--protocol=TCP", "--host=" + host,
        "--port=" + str(port), "--user=root", "--connect-timeout=5",
        "--batch", "--skip-column-names", "--default-character-set=utf8mb4",
        "-e", statement,
    ]
    try:
        completed = subprocess.run(
            command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            universal_newlines=True, timeout=timeout, check=False,
            env=environment,
        )
    except (OSError, subprocess.SubprocessError):
        raise CheckFailure({
            "stage": "sql_client", "host": host, "port": port,
            "configuration_error": "Could not execute the MySQL client for the TiDB SQL check",
        })
    return completed.returncode, completed.stdout or "", completed.stderr or ""


def ensure_root_password(host, port, password, timeout=90):
    deadline = time.monotonic() + timeout
    while True:
        code, stdout, unused = run_mysql(host, port, password, "SELECT 1", timeout=10)
        if code == 0 and stdout.strip() == "1":
            return True
        code, stdout, unused = run_mysql(host, port, "", "SELECT 1", timeout=10)
        if code == 0 and stdout.strip() == "1":
            escaped = password.replace("\\", "\\\\").replace("'", "\\'")
            alter = "ALTER USER 'root'@'%' IDENTIFIED BY '" + escaped + "'"
            code, unused, unused = run_mysql(host, port, "", alter, timeout=20)
            if code == 0:
                code, stdout, unused = run_mysql(host, port, password, "SELECT 1", timeout=10)
                if code == 0 and stdout.strip() == "1":
                    return True
        if time.monotonic() >= deadline:
            raise CheckFailure({
                "stage": "root_auth", "host": host, "port": port,
                "configuration_error": (
                    "TiDB root authentication could not be initialized or verified; "
                    "ensure the configured root password matches the existing TiDB root user"
                ),
            })
        time.sleep(2)


def start(parameters):
    role = tidb_config.role_value(parameters)
    if role not in ROLES:
        raise ValueError("Only a TiDB, TiKV or PD component can start the service")
    values = tidb_config.settings(parameters)
    host = host_value(parameters.get("hostname"))
    if host not in tidb_config.role_hosts(values, role):
        raise ConfigurationError("The TIDB component host is not in its assigned host list")
    installed()
    if not runtime_matches(parameters, host):
        raise CheckFailure({
            "stage": "configuration",
            "host": host,
            "configuration_error": "TIDB saved configuration has not been applied; run configure before start",
        })
    state = unit_observation(UNITS[role], None)
    if state.get("active_state") == "active":
        if configuration_applied(role):
            try:
                wait_local_ready(role, host, values, timeout=10)
            except CheckFailure:
                pass
            else:
                return {
                    "systemd": state,
                    "configuration_applied": True,
                    "restarted": False,
                    "local_ready": True,
                    "cluster_health": "deferred_to_service_check",
                }
        try:
            unit_observation(UNITS[role], "stop")
        except Exception:
            pass
    wait_ports_free(tidb_config.role_ports(values, role), host)
    try:
        observed = unit_observation(UNITS[role], "start")
    except Exception:
        details = {
            "stage": "start",
            "host": host,
            "role": role,
            "configuration_error": "Systemd unit failed to start: " + UNITS[role],
        }
        try:
            details["systemd"] = unit_observation(UNITS[role], None)
        except Exception:
            pass
        raise CheckFailure(details)
    wait_local_ready(role, host, values)
    if role == "tidb":
        ensure_root_password(host, values["tidb_mysql_port"], values["root_password"])
    if not configuration_applied(role):
        details = {
            "stage": "start",
            "host": host,
            "role": role,
            "configuration_error": "TIDB local configuration marker was not written after start",
        }
        try:
            details["systemd"] = unit_observation(UNITS[role], None)
        except Exception:
            pass
        raise CheckFailure(details)
    return {
        "systemd": observed,
        "configuration_applied": True,
        "restarted": True,
        "local_ready": True,
        "cluster_health": "deferred_to_service_check",
    }


def stop(parameters):
    role = tidb_config.role_value(parameters)
    if role not in ROLES:
        raise ValueError("Only a TiDB, TiKV or PD component can stop the service")
    return {"systemd": unit_observation(UNITS[role], "stop"), "data_removed": False}


def status(parameters):
    role = tidb_config.role_value(parameters)
    if role not in ROLES:
        raise ValueError("Only a TiDB, TiKV or PD component can report status")
    state = unit_observation(UNITS[role], None)
    if state.get("active_state") != "active":
        raise RuntimeError("TIDB component is not active: " + role)
    return {"systemd": state, "configuration_applied": configuration_applied(role),
            "role": role}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _http_get(url, timeout=8, maximum=1024 * 1024):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(url, timeout=timeout) as response:
            status_code = response.getcode()
            body = response.read(maximum + 1)
    except Exception as error:
        raise CheckFailure({
            "stage": "http", "url": url,
            "error_type": type(error).__name__,
            "configuration_error": "TIDB native HTTP endpoint is unreachable: " + url,
        })
    if status_code != 200 or len(body) > maximum:
        raise CheckFailure({
            "stage": "http", "url": url, "status": status_code,
            "configuration_error": "TIDB native HTTP endpoint returned an invalid response: " + url,
        })
    return body.decode("utf-8", "replace")


def _http_json(url):
    text = _http_get(url)
    try:
        value = json.loads(text)
    except ValueError:
        raise CheckFailure({
            "stage": "http", "url": url,
            "configuration_error": "TIDB native HTTP endpoint returned invalid JSON: " + url,
        })
    if not isinstance(value, (dict, list)):
        raise CheckFailure({
            "stage": "http", "url": url,
            "configuration_error": "TIDB native HTTP endpoint returned an unexpected object: " + url,
        })
    return value


def _nested(document, path):
    value = document
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            return False, None
        value = value[part]
    return True, value


def _require_config(component, host, document, path, expected):
    found, actual = _nested(document, path)
    if not found:
        raise CheckFailure({
            "stage": "configuration", "component": component, "host": host,
            "configuration_error": component + " running configuration does not report " + path,
        })
    if actual != expected:
        raise CheckFailure({
            "stage": "configuration", "component": component, "host": host,
            "configuration_error": component + " running configuration differs from the saved TIDB configuration: " + path,
        })


def _pd_base(host, values):
    return "http://%s:%d" % (host, values["pd_client_port"])


def _pd_members(host, values):
    base = _pd_base(host, values)
    document = _http_json(base + "/pd/api/v1/members")
    if not isinstance(document, dict) or not isinstance(document.get("members"), list):
        raise CheckFailure({
            "stage": "pd_members", "component": "PD", "host": host,
            "configuration_error": "PD member API returned an unexpected response",
        })
    members = []
    for item in document["members"]:
        if not isinstance(item, dict):
            raise CheckFailure({
                "stage": "pd_members", "component": "PD", "host": host,
                "configuration_error": "PD member API returned an unexpected member",
            })
        name = item.get("name")
        if not isinstance(name, str) or not name:
            raise CheckFailure({
                "stage": "pd_members", "component": "PD", "host": host,
                "configuration_error": "PD member API returned a member without a name",
            })
        members.append({
            "name": name,
            "member_id": item.get("member_id"),
            "client_urls": item.get("client_urls") if isinstance(item.get("client_urls"), list) else [],
            "peer_urls": item.get("peer_urls") if isinstance(item.get("peer_urls"), list) else [],
            "binary_version": item.get("binary_version"),
        })
    leader = None
    if isinstance(document.get("leader"), dict):
        leader = document["leader"].get("name")
    elif isinstance(document.get("leader"), str):
        leader = document["leader"]
    if not isinstance(leader, str) or not leader:
        for item in document["members"]:
            if isinstance(item, dict) and item.get("leader") is True:
                leader = item.get("name")
                break
    if not isinstance(leader, str) or not leader:
        leader_document = _http_json(base + "/pd/api/v1/leader")
        if isinstance(leader_document, dict) and isinstance(leader_document.get("name"), str):
            leader = leader_document["name"]
    return members, leader


def _pd_config(host, values):
    return _http_json(_pd_base(host, values) + "/pd/api/v1/config")


def _pd_stores(host, values):
    return _http_json(_pd_base(host, values) + "/pd/api/v1/stores")


def _tikv_status(host, values):
    return _http_get("http://%s:%d/status" % (host, values["tikv_status_port"]))


def _tikv_config(host, values):
    return _http_json("http://%s:%d/config" % (host, values["tikv_status_port"]))


def _tidb_status(host, values):
    return _http_get("http://%s:%d/status" % (host, values["tidb_status_port"]))


def _tidb_config(host, values):
    return _http_json("http://%s:%d/config" % (host, values["tidb_status_port"]))


def _version_ok(value):
    return isinstance(value, str) and value.lstrip("v") == VERSION


def _check_pd(values):
    pd_hosts = values["pd_hosts"]
    expected_names = {tidb_config.member_name(host) for host in pd_hosts}
    expected_clients = {
        tidb_config.member_name(host): tidb_config.pd_client_url(host, values["pd_client_port"])
        for host in pd_hosts
    }
    expected_peers = {
        tidb_config.member_name(host): tidb_config.pd_peer_url(host, values["pd_peer_port"])
        for host in pd_hosts
    }
    members = None
    leaders = set()
    observed = {}
    for host in pd_hosts:
        host_members, leader = _pd_members(host, values)
        names = [member["name"] for member in host_members]
        if len(names) != len(expected_names) or sorted(names) != sorted(expected_names):
            raise CheckFailure({
                "stage": "pd_membership", "component": "PD", "host": host,
                "expected_members": sorted(expected_names), "observed_members": sorted(names),
                "configuration_error": "PD member list differs from the Ambari-assigned PD hosts",
            })
        if len(set(names)) != len(names):
            raise CheckFailure({
                "stage": "pd_membership", "component": "PD", "host": host,
                "configuration_error": "PD contains duplicate member names",
            })
        for member in host_members:
            if member["binary_version"] is not None and not _version_ok(member["binary_version"]):
                raise CheckFailure({
                    "stage": "pd_version", "component": "PD", "host": host,
                    "member": member["name"],
                    "configuration_error": "PD member version differs from " + VERSION,
                })
            if member["binary_version"] is None:
                raise CheckFailure({
                    "stage": "pd_version", "component": "PD", "host": host,
                    "member": member["name"],
                    "configuration_error": "PD member API did not report binary_version",
                })
            expected_client = expected_clients.get(member["name"])
            expected_peer = expected_peers.get(member["name"])
            if expected_client not in member["client_urls"] or expected_peer not in member["peer_urls"]:
                raise CheckFailure({
                    "stage": "pd_membership", "component": "PD", "host": host,
                    "member": member["name"],
                    "configuration_error": "PD member advertise URLs differ from the assigned host topology",
                })
        if not isinstance(leader, str) or leader not in expected_names:
            raise CheckFailure({
                "stage": "pd_leader", "component": "PD", "host": host,
                "configuration_error": "PD has no leader among the assigned members",
            })
        leaders.add(leader)
        config = _pd_config(host, values)
        _require_config("PD", host, config, "name", tidb_config.member_name(host))
        _require_config("PD", host, config, "data-dir", values["pd_data_dir"])
        observed[host] = {"leader": leader, "members": len(host_members)}
        members = host_members
    if len(leaders) != 1:
        raise CheckFailure({
            "stage": "pd_leader", "component": "PD",
            "configuration_error": "PD members disagree on the leader",
        })
    leader_name = leaders.pop()
    required = len(pd_hosts) // 2 + 1
    return {
        "hosts": pd_hosts,
        "members": sorted(members, key=lambda member: member["name"]),
        "leader": leader_name,
        "quorum": {"required": required, "healthy": len(pd_hosts),
                   "total": len(pd_hosts), "available": len(pd_hosts) >= required},
        "binaries_verified": True,
    }


def _check_tikv(values):
    tikv_hosts = values["tikv_hosts"]
    pd_host = values["pd_hosts"][0]
    expected = {"%s:%d" % (host, values["tikv_client_port"]) for host in tikv_hosts}
    for host in tikv_hosts:
        _tikv_status(host, values)
        config = _tikv_config(host, values)
        _require_config("TiKV", host, config, "storage.data-dir", values["tikv_data_dir"])
        _require_config("TiKV", host, config, "server.addr",
                        "0.0.0.0:%d" % values["tikv_client_port"])
        _require_config("TiKV", host, config, "server.status-addr",
                        "0.0.0.0:%d" % values["tikv_status_port"])
    document = _pd_stores(pd_host, values)
    if not isinstance(document, dict) or not isinstance(document.get("stores"), list):
        raise CheckFailure({
            "stage": "tikv_stores", "component": "TiKV", "host": pd_host,
            "configuration_error": "PD store API returned an unexpected response",
        })
    stores = {}
    for item in document["stores"]:
        if not isinstance(item, dict):
            continue
        store = item.get("store") if isinstance(item.get("store"), dict) else item
        address = store.get("address")
        if not isinstance(address, str):
            continue
        stores[address] = store
    if set(stores) != expected:
        raise CheckFailure({
            "stage": "tikv_stores", "component": "TiKV", "host": pd_host,
            "expected_stores": sorted(expected), "observed_stores": sorted(stores),
            "configuration_error": "TiKV stores registered in PD differ from the Ambari-assigned TiKV hosts",
        })
    for host in tikv_hosts:
        address = "%s:%d" % (host, values["tikv_client_port"])
        store = stores[address]
        state_name = store.get("state_name")
        state = store.get("state")
        if state_name is not None:
            healthy = state_name == "Up"
        else:
            healthy = state == 0
        if not healthy:
            raise CheckFailure({
                "stage": "tikv_store_state", "component": "TiKV", "host": host,
                "store": address,
                "configuration_error": "TiKV store is not Up in PD",
            })
        version = store.get("version")
        if version is not None and not _version_ok(version):
            raise CheckFailure({
                "stage": "tikv_version", "component": "TiKV", "host": host,
                "store": address,
                "configuration_error": "TiKV store version differs from " + VERSION,
            })
    return {"hosts": tikv_hosts, "stores": sorted(stores), "all_up": True}


def _sql_probe(host, values, execution_id, index):
    port = values["tidb_mysql_port"]
    password = values["root_password"]
    code, stdout, unused = run_mysql(host, port, password, "SELECT VERSION()")
    if code != 0:
        raise CheckFailure({
            "stage": "sql_auth", "component": "TiDB", "host": host, "port": port,
            "configuration_error": "TiDB SQL authentication failed with the configured root password",
        })
    version = stdout.strip()
    if not re.fullmatch(r"8\.0\.[0-9]+-TiDB-v8\.5\.0", version):
        raise CheckFailure({
            "stage": "tidb_version", "component": "TiDB", "host": host, "port": port,
            "configuration_error": "TiDB SQL version differs from 8.5.0",
        })
    identifier = re.sub(r"[^0-9a-f]", "", execution_id)[:16] or "0000000000000000"
    database = "ambari_mpack_tidb_%s_%d" % (identifier, index)
    if not re.fullmatch(r"[a-z0-9_]+", database):
        raise CheckFailure({
            "stage": "sql_probe", "component": "TiDB", "host": host,
            "configuration_error": "Invalid operation-owned TiDB probe database name",
        })
    token = hashlib.sha256(
        (execution_id + "|" + host + "|" + str(index) + "|" + os.urandom(16).hex()).encode()
    ).hexdigest()
    table = "probe"
    cleanup = True
    dropped = False
    try:
        statements = (
            ("create_database", "CREATE DATABASE `" + database + "`"),
            ("create_table", "CREATE TABLE `" + database + "`.`" + table
             + "` (id INT PRIMARY KEY, v VARCHAR(128) NOT NULL)"),
            ("write", "INSERT INTO `" + database + "`.`" + table
             + "` (id, v) VALUES (1, '" + token + "')"),
        )
        for stage, statement in statements:
            code, unused, unused = run_mysql(host, port, password, statement)
            if code != 0:
                raise CheckFailure({
                    "stage": "sql_" + stage, "component": "TiDB", "host": host,
                    "database": database, "cleanup": False,
                    "configuration_error": "TiDB SQL probe failed at " + stage,
                })
        code, stdout, unused = run_mysql(
            host, port, password,
            "SELECT v FROM `" + database + "`.`" + table + "` WHERE id = 1",
        )
        if code != 0 or stdout.strip() != token:
            raise CheckFailure({
                "stage": "sql_read", "component": "TiDB", "host": host,
                "database": database, "cleanup": False,
                "configuration_error": "TiDB SQL probe read did not return the written value",
            })
        code, unused, unused = run_mysql(host, port, password, "DROP DATABASE `" + database + "`")
        if code != 0:
            raise CheckFailure({
                "stage": "sql_cleanup", "component": "TiDB", "host": host,
                "database": database, "cleanup": False,
                "configuration_error": "TiDB SQL probe cleanup could not drop its database",
            })
        dropped = True
        code, stdout, unused = run_mysql(
            host, port, password,
            "SELECT COUNT(*) FROM information_schema.schemata WHERE schema_name = '"
            + database + "'",
        )
        if code != 0 or stdout.strip() != "0":
            raise CheckFailure({
                "stage": "sql_cleanup", "component": "TiDB", "host": host,
                "database": database, "cleanup": False,
                "configuration_error": "TiDB SQL probe database remains after cleanup",
            })
        return {
            "host": host,
            "database": database,
            "table": table,
            "version": version,
            "verified": True,
            "cleanup": True,
        }
    finally:
        if not dropped:
            try:
                code, unused, unused = run_mysql(
                    host, port, password, "DROP DATABASE IF EXISTS `" + database + "`",
                    timeout=15,
                )
                cleanup = code == 0
            except Exception:
                cleanup = False


def _check_tidb(values, execution_id):
    tidb_hosts = values["tidb_hosts"]
    versions = {}
    for host in tidb_hosts:
        body = _tidb_status(host, values)
        if not re.search(r"8\.0\.[0-9]+-TiDB-v8\.5\.0", body):
            raise CheckFailure({
                "stage": "tidb_version", "component": "TiDB", "host": host,
                "configuration_error": "TiDB status endpoint does not report TiDB 8.5.0",
            })
        config = _tidb_config(host, values)
        _require_config("TiDB", host, config, "port", values["tidb_mysql_port"])
        _require_config("TiDB", host, config, "status.status-port",
                        values["tidb_status_port"])
        _require_config("TiDB", host, config, "store", "tikv")
        _require_config("TiDB", host, config, "path",
                        ",".join(tidb_config.pd_endpoints(
                            values["pd_hosts"], values["pd_client_port"])))
        versions[host] = "8.0.11-TiDB-v8.5.0"
    probes = []
    for index, host in enumerate(tidb_hosts):
        probe = _sql_probe(host, values, execution_id, index)
        versions[host] = probe["version"]
        probes.append(probe)
    return {"hosts": tidb_hosts, "versions": versions, "sql": probes}


def check(request):
    require_platform()
    parameters = request["parameters"]
    if tidb_config.role_value(parameters) != "check":
        raise ValueError("The TIDB service check runs only from the check component")
    values = tidb_config.settings(parameters, include_content=False)
    installed()
    pd = _check_pd(values)
    tikv = _check_tikv(values)
    tidb = _check_tidb(values, request["execution_id"])
    return {
        "service": SERVICE,
        "version": VERSION,
        "hosts": {
            "pd": values["pd_hosts"],
            "tikv": values["tikv_hosts"],
            "tidb": values["tidb_hosts"],
        },
        "pd": pd,
        "tikv": tikv,
        "tidb": tidb,
        "configuration": {"verified": True},
        "software": {"version": VERSION},
    }


def execute(request):
    action = request["action"]
    parameters = request["parameters"]
    role = tidb_config.role_value(parameters)
    if action == "check":
        return {"check": check(request)}
    if action == "version":
        require_platform()
        return {"software": installed()}
    if role not in ROLES:
        raise ValueError("Only a TiDB, TiKV or PD component can run this action")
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
    raise ValueError("Unsupported TIDB action")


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
            observation["configuration_error"] = "TIDB operation failed at stage " + str(observation["stage"])
        else:
            observation["configuration_error"] = "TIDB operation failed"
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

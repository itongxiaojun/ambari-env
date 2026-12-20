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
import json
import os
import pwd
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path

import cloudberry_archive as archive
import cloudberry_config as config
from content_files import replace as replace_file
from managed_runtime import no_links, result, validate_result
from native_config import ConfigurationError
from observations import atomic_json, validate_request

SERVICE = config.SERVICE
VERSION = config.VERSION
SERVICE_USER = config.SERVICE_USER
HOME = config.HOME
STATE_DIR = config.STATE_DIR
CONF_DIR = config.CONF_DIR
LOG_DIR = config.LOG_DIR
INIT_CONFIG = config.INIT_CONFIG
GUC_FILE = config.GUC_FILE
HOSTFILE_GPI = config.HOSTFILE_GPI
HOSTFILE_EXKEYS = config.HOSTFILE_EXKEYS
GPADMIN_ENV = config.GPADMIN_ENV
SSH_ASKPASS = config.SSH_ASKPASS
INIT_MARKER = config.INIT_MARKER
APPLIED_MARKER = config.APPLIED_MARKER
PXF_HOME = config.PXF_HOME
PXF_MANAGED_BEGIN = "# BEGIN Ambari-managed PXF settings"
PXF_MANAGED_END = "# END Ambari-managed PXF settings"
PSQL = "psql -X -q -A -t -F '|' -v ON_ERROR_STOP=1 -d postgres"
FILTERED_ENV = {"PYTHONPATH", "PYTHONHOME", "SSH_ASKPASS", "SSH_AGENT_PID",
                "SSH_AUTH_SOCK", "DISPLAY", "AMBARI_GPADMIN_PASSWORD"}
SSH_HOST_KEYS = ("/etc/ssh/ssh_host_rsa_key", "/etc/ssh/ssh_host_ecdsa_key",
                 "/etc/ssh/ssh_host_ed25519_key")


class CheckFailure(Exception):
    def __init__(self, observation):
        super(CheckFailure, self).__init__(observation.get("error_summary", "CloudBerry failure"))
        self.observation = observation


def _failure(stage, summary, **details):
    observation = {"stage": stage, "error_summary": summary}
    observation.update(details)
    return CheckFailure(observation)


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _run_root(command, timeout=300, input_data=None):
    completed = subprocess.run(
        command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        universal_newlines=True, timeout=timeout, check=False, input=input_data,
    )
    return completed.returncode, completed.stdout or "", completed.stderr or ""


def _gpadmin_identity():
    try:
        return pwd.getpwnam(SERVICE_USER)
    except KeyError:
        raise RuntimeError("The CloudBerry gpadmin operating-system user does not exist")


def _run_as_gpadmin(command, timeout=300, input_data=None, env_extra=None,
                    capture=True, log_path=None):
    account = _gpadmin_identity()
    if os.geteuid() != 0:
        raise RuntimeError("CloudBerry lifecycle scripts must run as root")
    environment = {key: value for key, value in os.environ.items()
                   if key not in FILTERED_ENV}
    environment.update({
        "HOME": account.pw_dir,
        "USER": account.pw_name,
        "LOGNAME": account.pw_name,
        "SHELL": "/bin/bash",
    })
    if env_extra:
        environment.update(env_extra)

    def demote():
        os.setgid(account.pw_gid)
        os.setgroups([account.pw_gid])
        os.setuid(account.pw_uid)

    if capture:
        completed = subprocess.run(
            command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            universal_newlines=True, timeout=timeout, check=False,
            env=environment, preexec_fn=demote, input=input_data,
        )
        return completed.returncode, completed.stdout or "", completed.stderr or "", None
    if log_path is None:
        raise RuntimeError("A log path is required for a non-captured command")
    with Path(log_path).open("wb") as handle:
        completed = subprocess.run(
            command, stdout=handle, stderr=subprocess.STDOUT,
            timeout=timeout, check=False, env=environment, preexec_fn=demote,
        )
    return completed.returncode, "", "", Path(log_path)


def _run_script(script, timeout=300, input_data=None, capture=True, log_name="command"):
    command = ["/bin/bash", "--noprofile", "--norc", "-c", script]
    if capture:
        return _run_as_gpadmin(command, timeout=timeout, input_data=input_data, capture=True)
    log_path = _new_log(log_name)
    return _run_as_gpadmin(command, timeout=timeout, input_data=input_data,
                           capture=False, log_path=log_path)


def _init_script(body):
    return "source " + shlex.quote(str(HOME / "cloudberry-env.sh")) + "\n" + body


def _env_script(body):
    return "source " + shlex.quote(str(GPADMIN_ENV)) + "\n" + body


def _new_log(name):
    _ensure_directory(LOG_DIR, 0, _gpadmin_identity().pw_gid, 0o750)
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "-", name)[:40] or "command"
    descriptor, path = tempfile.mkstemp(prefix=safe + "-", suffix=".log",
                                        dir=str(LOG_DIR))
    os.close(descriptor)
    os.chown(path, 0, _gpadmin_identity().pw_gid)
    os.chmod(path, 0o640)
    return Path(path)


def _read_tail(path, limit=2000):
    try:
        data = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return data[-limit:]


def _run_root_or_fail(command, timeout=300, input_data=None, message="System command failed"):
    code, output, error = _run_root(command, timeout=timeout, input_data=input_data)
    if code != 0:
        text = (error or output).strip()[-600:]
        raise RuntimeError(message + (": " + text if text else ""))
    return output


def _ensure_directory(path, uid, gid, mode):
    path = Path(path)
    no_links(path)
    if path.exists():
        if path.is_symlink() or not path.is_dir():
            raise RuntimeError("Managed path is not a directory: " + str(path))
    else:
        path.mkdir(parents=True, exist_ok=True)
    os.chown(str(path), uid, gid)
    os.chmod(str(path), mode)


def _write_owned(path, content, uid, gid, mode):
    data = content.encode("utf-8") if isinstance(content, str) else content
    replace_file(Path(path), data, uid, gid, mode)


def _ensure_root_directories(account):
    _ensure_directory(STATE_DIR, 0, account.pw_gid, 0o750)
    _ensure_directory(LOG_DIR, 0, account.pw_gid, 0o750)
    _ensure_directory(CONF_DIR, 0, account.pw_gid, 0o750)


def _ensure_data_directory(path, account):
    path = Path(path)
    no_links(path)
    if not path.exists():
        missing = []
        cursor = path
        while not cursor.exists():
            missing.append(cursor)
            if cursor.parent == cursor:
                raise RuntimeError("Cannot resolve CloudBerry data directory")
            cursor = cursor.parent
        if not cursor.is_dir():
            raise RuntimeError("CloudBerry data directory parent is not a directory")
        for item in reversed(missing):
            item.mkdir(mode=0o755)
            if item == Path("/data"):
                os.chown(str(item), 0, 0)
                os.chmod(str(item), 0o755)
            elif item != path:
                os.chown(str(item), 0, account.pw_gid)
                os.chmod(str(item), 0o775)
    if not path.is_dir() or path.is_symlink():
        raise RuntimeError("CloudBerry data path is not a directory: " + str(path))
    if path.stat().st_uid != account.pw_uid:
        if any(path.iterdir()):
            raise RuntimeError(
                "Existing CloudBerry data directory is not owned by gpadmin and is not empty")
        os.chown(str(path), account.pw_uid, account.pw_gid)
    os.chmod(str(path), 0o700)
    return path


def _ensure_data_directories(values, account):
    return [
        _ensure_data_directory(values.coordinator_data_dir, account),
        _ensure_data_directory(values.segment_primary_dir, account),
        _ensure_data_directory(values.segment_mirror_dir, account),
    ]


def _ensure_account(values):
    try:
        group = grp.getgrnam(SERVICE_USER)
    except KeyError:
        group = None
    groupadd = shutil.which("groupadd") or "/usr/sbin/groupadd"
    if group is None:
        _run_root_or_fail([groupadd, "-g", str(values.gpadmin_gid), SERVICE_USER],
                          message="Could not create the gpadmin group")
        group = grp.getgrnam(SERVICE_USER)
    elif group.gr_gid != values.gpadmin_gid:
        raise RuntimeError("The existing gpadmin group has a different GID")
    try:
        account = pwd.getpwnam(SERVICE_USER)
    except KeyError:
        account = None
    useradd = shutil.which("useradd") or "/usr/sbin/useradd"
    if account is None:
        _run_root_or_fail(
            [useradd, "-m", "-u", str(values.gpadmin_uid), "-g", str(values.gpadmin_gid),
             "-s", "/bin/bash", "-d", "/home/gpadmin", SERVICE_USER],
            message="Could not create the gpadmin user")
        account = pwd.getpwnam(SERVICE_USER)
    else:
        if account.pw_uid != values.gpadmin_uid or account.pw_gid != values.gpadmin_gid:
            raise RuntimeError("The existing gpadmin user has a different UID or GID")
        if os.path.basename(account.pw_shell) in {"nologin", "false"}:
            raise RuntimeError("The existing gpadmin user has no login shell")
    home = Path(account.pw_dir)
    if not home.exists():
        home.mkdir(parents=True, mode=0o700)
        os.chown(str(home), account.pw_uid, account.pw_gid)
        os.chmod(str(home), 0o700)
    if not home.is_dir() or home.is_symlink():
        raise RuntimeError("The gpadmin home directory is not a directory")
    chpasswd = shutil.which("chpasswd") or "/usr/sbin/chpasswd"
    _run_root_or_fail([chpasswd], input_data=SERVICE_USER + ":" + values.gpadmin_password + "\n",
                      message="Could not set the gpadmin operating-system password")
    return account


def _ensure_ssh_host_keys():
    if all(os.path.isfile(path) for path in SSH_HOST_KEYS):
        return
    ssh_keygen = shutil.which("ssh-keygen") or "/usr/bin/ssh-keygen"
    if not os.path.isfile(ssh_keygen):
        raise RuntimeError("ssh-keygen is required to create OpenSSH host keys")
    _run_root_or_fail([ssh_keygen, "-A"],
                      message="Could not generate OpenSSH host keys")


def _ensure_ssh_service():
    ssh = shutil.which("ssh") or "/usr/bin/ssh"
    sshd = shutil.which("sshd") or "/usr/sbin/sshd"
    if not os.path.isfile(ssh) or not os.path.isfile(sshd):
        raise RuntimeError("OpenSSH client/server are not installed")
    if shutil.which("systemctl") is None:
        raise RuntimeError("systemd is required to manage the CloudBerry SSH service")
    _ensure_ssh_host_keys()
    code, output, error = _run_root([sshd, "-T"], timeout=30)
    if code != 0:
        raise RuntimeError("sshd configuration could not be read: " + (error or output).strip()[-400:])
    settings = {}
    for line in output.splitlines():
        fields = line.split(None, 1)
        if len(fields) == 2:
            settings[fields[0].lower()] = fields[1].strip().lower()
    if settings.get("passwordauthentication", "yes") != "yes":
        raise RuntimeError("SSH password authentication must be enabled for initial key exchange")
    if settings.get("pubkeyauthentication", "yes") != "yes":
        raise RuntimeError("SSH public-key authentication must be enabled for CloudBerry")
    _run_root_or_fail(["systemctl", "enable", "--now", "sshd"],
                      message="Could not enable the OpenSSH service")
    code, output, error = _run_root(["systemctl", "is-active", "sshd"], timeout=30)
    if code != 0 or output.strip() != "active":
        raise RuntimeError("OpenSSH service is not active")


def _ensure_askpass():
    content = "#!/bin/sh\nprintf '%s\\n' \"$AMBARI_GPADMIN_PASSWORD\"\n"
    _write_owned(SSH_ASKPASS, content, 0, _gpadmin_identity().pw_gid, 0o755)


def _ensure_authorized_key_local(account, public_key):
    path = Path(account.pw_dir) / ".ssh" / "authorized_keys"
    _ensure_directory(path.parent, account.pw_uid, account.pw_gid, 0o700)
    existing = ""
    if path.exists():
        if path.is_symlink() or not path.is_file():
            raise RuntimeError("authorized_keys is not a regular file")
        existing = path.read_text(encoding="utf-8")
    keys = set()
    for line in existing.splitlines():
        fields = line.split()
        if len(fields) >= 2:
            keys.add(" ".join(fields[:2]))
    fields = public_key.split()
    if len(fields) >= 2 and " ".join(fields[:2]) not in keys:
        if existing and not existing.endswith("\n"):
            existing += "\n"
        existing += " ".join(fields[:2]) + "\n"
    _write_owned(path, existing, account.pw_uid, account.pw_gid, 0o600)


def _ensure_ssh_key(account):
    ssh_dir = Path(account.pw_dir) / ".ssh"
    _ensure_directory(ssh_dir, account.pw_uid, account.pw_gid, 0o700)
    authorized = ssh_dir / "authorized_keys"
    if not authorized.exists():
        _write_owned(authorized, "", account.pw_uid, account.pw_gid, 0o600)
    private = ssh_dir / "id_rsa"
    public = ssh_dir / "id_rsa.pub"
    if not private.exists():
        code, output, error, unused = _run_as_gpadmin(
            ["ssh-keygen", "-q", "-t", "rsa", "-b", "4096", "-N", "", "-f", str(private)],
            timeout=120)
        if code != 0:
            raise RuntimeError("Could not generate the gpadmin SSH key: " + (error or output).strip()[-400:])
    code, output, error, unused = _run_as_gpadmin(
        ["ssh-keygen", "-y", "-P", "", "-f", str(private)], timeout=60)
    if code != 0 or not output.strip():
        raise RuntimeError("The existing gpadmin SSH private key is invalid or passphrase-protected")
    derived = output.strip()
    if public.exists():
        if public.is_symlink() or not public.is_file():
            raise RuntimeError("The gpadmin SSH public key is not a regular file")
        recorded = public.read_text(encoding="utf-8").strip().split()
        fields = derived.split()
        if len(recorded) < 2 or recorded[:2] != fields[:2]:
            raise RuntimeError("The gpadmin SSH public key does not match its private key")
    else:
        _write_owned(public, derived + "\n", account.pw_uid, account.pw_gid, 0o644)
    os.chown(str(private), account.pw_uid, account.pw_gid)
    os.chmod(str(private), 0o600)
    _ensure_authorized_key_local(account, derived)
    return derived


def _ssh(host, remote, timeout=120, batch=True, password=None, input_data=None):
    account = _gpadmin_identity()
    ssh = shutil.which("ssh") or "/usr/bin/ssh"
    known_hosts = Path(account.pw_dir) / ".ssh" / "known_hosts"
    identity = Path(account.pw_dir) / ".ssh" / "id_rsa"
    command = [
        ssh,
        "-o", "StrictHostKeyChecking=accept-new",
        "-o", "UserKnownHostsFile=" + str(known_hosts),
        "-o", "IdentityFile=" + str(identity),
        "-o", "ConnectTimeout=10",
        "-o", "LogLevel=ERROR",
    ]
    environment = {}
    if batch:
        command.extend(["-o", "BatchMode=yes"])
    else:
        if not password:
            raise RuntimeError("An SSH password is required for initial key exchange")
        command.extend([
            "-o", "PreferredAuthentications=password",
            "-o", "PubkeyAuthentication=no",
            "-o", "PasswordAuthentication=yes",
            "-o", "BatchMode=no",
            "-o", "NumberOfPasswordPrompts=1",
        ])
        environment.update({
            "SSH_ASKPASS": str(SSH_ASKPASS),
            "DISPLAY": "cloudberry:0",
            "AMBARI_GPADMIN_PASSWORD": password,
        })
        setsid = shutil.which("setsid") or "/usr/bin/setsid"
        command = [setsid, "-w"] + command
    command.extend([SERVICE_USER + "@" + host, remote])
    code, output, error, unused = _run_as_gpadmin(
        command, timeout=timeout, input_data=input_data,
        env_extra=environment, capture=True)
    if code == 255 and not error.strip():
        error = "SSH connection failed"
    return code, output, error


def _remote_key_command(public_key):
    quoted = shlex.quote(public_key)
    return (
        "umask 077; mkdir -p ~/.ssh; touch ~/.ssh/authorized_keys; "
        "chmod 700 ~/.ssh; chmod 600 ~/.ssh/authorized_keys; "
        "grep -qxF " + quoted + " ~/.ssh/authorized_keys || "
        "printf '%s\\n' " + quoted + " >> ~/.ssh/authorized_keys"
    )


def _install_public_key(values, public_key, host):
    if host == values.hostname:
        _ensure_authorized_key_local(_gpadmin_identity(), public_key)
        return "local"
    remote = _remote_key_command(public_key)
    code, output, error = _ssh(host, remote, timeout=60, batch=True)
    if code == 0:
        return "existing-key"
    code, output, error = _ssh(host, remote, timeout=60, batch=False,
                               password=values.gpadmin_password)
    if code != 0:
        raise RuntimeError("Could not install the gpadmin SSH key on " + host +
                           ": " + (error or output).strip()[-400:])
    return "password"


def _ensure_ssh_bootstrap(values):
    if values.hostname != values.coordinator_host:
        raise RuntimeError("SSH bootstrap must run on the CloudBerry coordinator")
    account = _gpadmin_identity()
    _ensure_askpass()
    public_key = _ensure_ssh_key(account)
    order = [values.coordinator_host]
    if values.standby_host:
        order.append(values.standby_host)
    for host in values.segment_hosts:
        if host not in order:
            order.append(host)
    for host in order:
        _install_public_key(values, public_key, host)
    init = HOSTFILE_EXKEYS
    code, output, error, unused = _run_script(
        _init_script("gpssh-exkeys -f " + shlex.quote(str(init))),
        timeout=300, capture=True)
    if code != 0:
        raise RuntimeError("gpssh-exkeys failed: " + (error or output).strip()[-600:])
    for host in order:
        code, output, error = _ssh(host, "true", timeout=30, batch=True)
        if code != 0:
            raise RuntimeError("Passwordless SSH from the coordinator failed for " + host)
    for host in order:
        if host == values.coordinator_host:
            command = [
                shutil.which("ssh") or "/usr/bin/ssh",
                "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new",
                "-o", "ConnectTimeout=5", SERVICE_USER + "@" + values.coordinator_host, "true",
            ]
            code, output, error, unused = _run_as_gpadmin(command, timeout=30)
        else:
            remote = (
                "ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new "
                "-o ConnectTimeout=5 " + shlex.quote(SERVICE_USER + "@" + values.coordinator_host) +
                " true"
            )
            code, output, error = _ssh(host, remote, timeout=30, batch=True)
        if code != 0:
            raise RuntimeError("Passwordless SSH between " + host +
                               " and the coordinator failed")
    return {"hosts": order, "key": "ready"}


def _require_installed():
    return archive.verify_installed()


def _coordinator_data_dir(values):
    return config.coordinator_data_directory(values)


def _pg_ctl_status(directory):
    if not Path(directory).is_dir():
        return False
    code, output, error, unused = _run_script(
        _init_script("pg_ctl status -D " + shlex.quote(str(directory))),
        timeout=60, capture=True)
    return code == 0


def _coordinator_running(values):
    return _pg_ctl_status(_coordinator_data_dir(values))


def _wait_for_instance(directory, label, timeout=180):
    deadline = time.monotonic() + timeout
    while True:
        if _pg_ctl_status(directory):
            return True
        if time.monotonic() >= deadline:
            raise _failure("start", label + " instance did not start", host=os.uname()[1],
                           directory=str(directory))
        time.sleep(2)


def _segment_directories(base, prefix):
    base_path = Path(base)
    if not base_path.is_dir():
        return []
    result = []
    pattern = re.compile(re.escape(prefix) + r"[0-9]+$")
    for entry in os.scandir(str(base_path)):
        if entry.is_dir(follow_symlinks=False) and pattern.match(entry.name):
            result.append(Path(entry.path))
    return sorted(result)


def _effective_segments(values):
    primary = _segment_directories(values.segment_primary_dir, values.segment_prefix)
    mirror = _segment_directories(values.segment_mirror_dir, values.segment_prefix)
    return primary, mirror


def _wait_for_segments(values, timeout=180):
    expected_primary = values.segments_per_host
    expected_mirror = values.segments_per_host if values.mirror_mode != "none" else 0
    deadline = time.monotonic() + timeout
    while True:
        primary, mirror = _effective_segments(values)
        if len(primary) > expected_primary or len(mirror) > expected_mirror:
            raise _failure("start", "Unexpected local CloudBerry segment directories",
                           host=values.hostname, primary=len(primary), mirror=len(mirror),
                           expected_primary=expected_primary, expected_mirror=expected_mirror)
        if len(primary) == expected_primary and len(mirror) == expected_mirror:
            if all(_pg_ctl_status(path) for path in primary + mirror):
                return {"primary": len(primary), "mirror": len(mirror)}
        if time.monotonic() >= deadline:
            raise _failure("start", "CloudBerry segment instances did not become ready",
                           host=values.hostname, primary=len(primary), mirror=len(mirror),
                           expected_primary=expected_primary, expected_mirror=expected_mirror)
        time.sleep(2)


def _check_no_segment_data_on_host(values, host, directories):
    prefix = values.segment_prefix
    if host == values.hostname:
        for directory in directories:
            path = Path(directory)
            if not path.is_dir():
                continue
            for entry in os.scandir(str(path)):
                if entry.name.startswith(prefix):
                    raise _failure("initialize",
                                   "Existing CloudBerry data directory prevents initialization",
                                   host=host, directory=str(path))
        return
    commands = ["for d in " + " ".join(shlex.quote(str(path)) for path in directories) + "; do",
                "  if [ -d \"$d\" ]; then",
                "    if find \"$d\" -mindepth 1 -maxdepth 1 -name " +
                shlex.quote(prefix + "*") + " -print -quit | grep -q .; then exit 3; fi",
                "  fi",
                "done",
                "exit 0"]
    code, output, error = _ssh(host, "\n".join(commands), timeout=60, batch=True)
    if code == 3:
        raise _failure("initialize", "Existing CloudBerry data directory prevents initialization",
                       host=host)
    if code != 0:
        raise _failure("initialize", "Could not inspect CloudBerry data directories",
                       host=host, error_summary=(error or output).strip()[-400:])


def _ensure_no_existing_data(values):
    locations = {}
    locations.setdefault(values.coordinator_host, []).append(values.coordinator_data_dir)
    if values.standby_host:
        locations.setdefault(values.standby_host, []).append(values.coordinator_data_dir)
    for host in values.segment_hosts:
        locations.setdefault(host, []).extend(
            [values.segment_primary_dir, values.segment_mirror_dir])
    for host, directories in locations.items():
        _check_no_segment_data_on_host(values, host, directories)


def _write_marker(path, payload, mode=0o644):
    atomic_json(path, payload)
    try:
        Path(path).chmod(mode)
    except OSError:
        pass


def _write_init_marker(values):
    _write_marker(INIT_MARKER, {
        "schema_version": 1, "service": SERVICE, "version": VERSION,
        "coordinator_host": values.coordinator_host,
        "standby_host": values.standby_host,
        "segment_hosts": values.segment_hosts,
        "segments_per_host": values.segments_per_host,
        "mirror_mode": values.mirror_mode,
        "coordinator_port": values.coordinator_port,
        "segment_port_base": values.segment_port_base,
        "mirror_port_base": values.mirror_port_base,
        "source_commit": archive.SOURCE_COMMIT,
        "init_sha256": values.init_sha256,
        "initialized_at": _now(),
    })


def _read_init_marker(values):
    if not INIT_MARKER.is_file():
        raise _failure("configuration", "CloudBerry initialization marker is missing")
    try:
        marker = json.loads(INIT_MARKER.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise _failure("configuration", "CloudBerry initialization marker is invalid")
    if marker.get("service") != SERVICE or marker.get("version") != VERSION:
        raise _failure("configuration", "CloudBerry initialization marker has a different identity")
    if marker.get("init_sha256") != values.init_sha256:
        raise _failure(
            "configuration",
            "gpinitsystem configuration changed after initialization; reinitialization is required")
    return marker


def _read_applied_marker(values, required=True, strict_gucs=True):
    code, output, error, unused = _coordinator_exec(
        values, "cat " + shlex.quote(str(APPLIED_MARKER)), timeout=30)
    if code != 0:
        if required:
            raise _failure("configuration", "CloudBerry applied configuration marker is missing",
                           host=values.coordinator_host)
        return None
    try:
        marker = json.loads(output)
    except ValueError:
        raise _failure("configuration", "CloudBerry applied configuration marker is invalid")
    if not isinstance(marker, dict) or marker.get("service") != SERVICE:
        raise _failure("configuration", "CloudBerry applied configuration marker has a different identity")
    if marker.get("version") != VERSION:
        raise _failure("configuration", "CloudBerry applied configuration marker has a different version")
    if marker.get("init_sha256") != values.init_sha256:
        raise _failure(
            "configuration",
            "gpinitsystem configuration changed after initialization; reinitialization is required")
    if strict_gucs and marker.get("gucs_sha256") != values.gucs_sha256:
        raise _failure(
            "configuration",
            "CloudBerry runtime configuration was saved but has not been applied; restart the service")
    return marker


def _write_applied_marker(values):
    _write_marker(APPLIED_MARKER, {
        "schema_version": 1, "service": SERVICE, "version": VERSION,
        "coordinator_host": values.coordinator_host,
        "standby_host": values.standby_host,
        "segment_hosts": values.segment_hosts,
        "segments_per_host": values.segments_per_host,
        "mirror_mode": values.mirror_mode,
        "init_sha256": values.init_sha256,
        "gucs_sha256": values.gucs_sha256,
        "guc_map": dict(values.guc_map),
        "source_commit": archive.SOURCE_COMMIT,
        "applied_at": _now(),
    })


def _coordinator_exec(values, body, timeout=120, input_data=None):
    script = _env_script(body)
    if values.hostname == values.coordinator_host:
        return _run_script(script, timeout=timeout, input_data=input_data, capture=True)
    code, output, error = _ssh(values.coordinator_host, script, timeout=timeout,
                               batch=True, input_data=input_data)
    return code, output, error, None


def _coordinator_psql(values, sql, timeout=120):
    code, output, error, unused = _coordinator_exec(
        values, PSQL, timeout=timeout, input_data=sql)
    return code, output, error


def _wait_for_sql(values, timeout=180):
    deadline = time.monotonic() + timeout
    while True:
        code, output, error = _coordinator_psql(values, "SELECT 1;", timeout=15)
        if code == 0 and output.strip() == "1":
            return True
        if time.monotonic() >= deadline:
            raise _failure("start", "CloudBerry coordinator did not accept SQL connections",
                           host=values.coordinator_host,
                           error_summary=(error or output).strip()[-400:])
        time.sleep(2)


def _run_with_log(script, timeout, log_name):
    return _run_script(script, timeout=timeout, capture=False, log_name=log_name)


def _run_gpinitsystem(values):
    command = [
        "gpinitsystem", "-a", "-c", shlex.quote(str(INIT_CONFIG)),
        "-h", shlex.quote(str(HOSTFILE_GPI)),
    ]
    if values.standby_host:
        command.extend(["-s", shlex.quote(values.standby_host)])
    if values.mirror_mode == "spread":
        command.append("--mirror-mode=spread")
    return _run_with_log(
        _init_script("unset COORDINATOR_DATA_DIRECTORY PGPORT PGUSER PGDATABASE\n" +
                     " ".join(command)), 6600, "gpinitsystem")


def _run_gpstart(values):
    return _run_with_log(_env_script("gpstart -a"), 900, "gpstart")


def _run_gpstop(values):
    return _run_with_log(_env_script("gpstop -a"), 900, "gpstop")


def _run_gprestart(values):
    return _run_with_log(_env_script("gpstop -r -a"), 900, "gpstop-restart")


def _set_database_password(values):
    password = values.gpadmin_password.replace("'", "''")
    sql = "ALTER ROLE \"gpadmin\" PASSWORD '" + password + "';\n"
    code, output, error = _coordinator_psql(values, sql, timeout=60)
    if code != 0:
        raise _failure("password", "Could not apply the configured CloudBerry superuser password",
                       host=values.coordinator_host)


def _normalized_guc_value(value):
    if value is None:
        return None
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        value = value[1:-1]
    lowered = value.lower()
    if lowered in {"on", "true", "yes"}:
        return ("bool", True)
    if lowered in {"off", "false", "no"}:
        return ("bool", False)
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\s*([A-Za-z]+)?", value)
    if match:
        factors = {"": Decimal(1), "b": Decimal(1), "kb": Decimal(1024),
                   "mb": Decimal(1024 ** 2), "gb": Decimal(1024 ** 3),
                   "tb": Decimal(1024 ** 4)}
        unit = (match.group(2) or "").lower()
        if unit in factors:
            try:
                return ("bytes", int(Decimal(match.group(1)) * factors[unit]))
            except InvalidOperation:
                return ("text", lowered)
    return ("text", lowered)


def _guc_runtime_values(output):
    if "Values on all segments are consistent" not in output:
        return None
    coordinator = re.search(r"^Coordinator\s+value:\s*(.+)$", output, re.MULTILINE)
    segment = re.search(r"^Segment\s+value:\s*(.+)$", output, re.MULTILINE)
    if coordinator is None or segment is None:
        return None
    return coordinator.group(1).strip(), segment.group(1).strip()


def _guc_runtime_ok(values, name, desired):
    code, output, error, unused = _coordinator_exec(
        values, "gpconfig -s " + shlex.quote(name), timeout=60)
    if code != 0:
        return False
    runtime = _guc_runtime_values(output)
    if runtime is None:
        return False
    wanted = _normalized_guc_value(desired)
    return all(_normalized_guc_value(item) == wanted for item in runtime)


def _gpconfig_failed(output, error):
    combined = ((output or "") + "\n" + (error or "")).lower()
    return "failed validation" in combined or "critical" in combined


def _apply_gucs(values, previous, applied):
    changes = []
    removed = []
    for name, value in values.guc_map.items():
        if previous.get(name) != value:
            changes.append((name, value))
    for name in sorted(set(previous) - set(values.guc_map)):
        removed.append(name)
    current = not changes and not removed
    if current:
        for name, value in values.guc_map.items():
            if not _guc_runtime_ok(values, name, value):
                current = False
                break
    if current:
        return {"changed": False, "restarted": False, "verified": sorted(values.guc_map)}
    for name, value in changes:
        code, output, error, unused = _coordinator_exec(
            values, "gpconfig -c " + shlex.quote(name) + " -v " +
            shlex.quote(str(value)), timeout=120)
        if code != 0 or _gpconfig_failed(output, error):
            raise _failure("guc", "gpconfig could not set " + name,
                           host=values.coordinator_host,
                           error_summary=(error or output).strip()[-400:])
    for name in removed:
        code, output, error, unused = _coordinator_exec(
            values, "gpconfig -r " + shlex.quote(name), timeout=120)
        if code != 0 or _gpconfig_failed(output, error):
            raise _failure("guc", "gpconfig could not remove " + name,
                           host=values.coordinator_host,
                           error_summary=(error or output).strip()[-400:])
    code, log_path, unused, captured = _run_gprestart(values)
    if code != 0:
        raise _failure("guc", "CloudBerry did not restart after applying GUCs",
                       host=values.coordinator_host, log=str(log_path),
                       error_summary=_read_tail(log_path))
    _wait_for_sql(values, 180)
    for name, value in values.guc_map.items():
        if not _guc_runtime_ok(values, name, value):
            raise _failure("guc", "CloudBerry runtime value differs from the saved GUC: " + name,
                           host=values.coordinator_host)
    return {"changed": True, "restarted": True, "verified": sorted(values.guc_map)}


def _read_topology(values):
    code, output, error = _coordinator_psql(
        values,
        "SELECT role, status, mode, content, hostname, port "
        "FROM gp_segment_configuration ORDER BY content, role;",
        timeout=60)
    if code != 0:
        raise _failure("topology", "Could not read gp_segment_configuration",
                       host=values.coordinator_host,
                       error_summary=(error or output).strip()[-400:])
    rows = []
    for line in output.splitlines():
        line = line.strip()
        if not line:
            continue
        fields = line.split("|")
        if len(fields) != 6:
            raise _failure("topology", "Unexpected gp_segment_configuration output",
                           host=values.coordinator_host)
        role, status, mode, content, hostname, port = fields
        if content != "-1" and not re.fullmatch(r"[0-9]+", content):
            raise _failure("topology", "Unexpected segment content id",
                           host=values.coordinator_host)
        if not re.fullmatch(r"[0-9]+", port):
            raise _failure("topology", "Unexpected segment port", host=values.coordinator_host)
        rows.append({"role": role, "status": status, "mode": mode,
                     "content": int(content), "hostname": hostname, "port": int(port)})
    return rows


def _verify_topology(values, rows):
    expected_primary = len(values.segment_hosts) * values.segments_per_host
    expected_mirror = expected_primary if values.mirror_mode != "none" else 0
    coordinators = [row for row in rows if row["content"] == -1 and row["role"] == "p"]
    standbys = [row for row in rows if row["content"] == -1 and row["role"] == "m"]
    primaries = [row for row in rows if row["content"] >= 0 and row["role"] == "p"]
    mirrors = [row for row in rows if row["content"] >= 0 and row["role"] == "m"]
    if len(coordinators) != 1 or len(primaries) != expected_primary:
        raise _failure("topology", "CloudBerry primary segment count differs from configuration",
                       host=values.coordinator_host, primary=len(primaries),
                       expected_primary=expected_primary)
    if len(mirrors) != expected_mirror:
        raise _failure("topology", "CloudBerry mirror count differs from configuration",
                       host=values.coordinator_host, mirror=len(mirrors),
                       expected_mirror=expected_mirror)
    if len(standbys) != (1 if values.standby_host else 0):
        raise _failure("topology", "CloudBerry standby coordinator presence differs from configuration",
                       host=values.coordinator_host, standby=len(standbys))
    if any(row["status"] != "u" for row in rows):
        raise _failure("topology", "A CloudBerry coordinator or segment is not up",
                       host=values.coordinator_host,
                       statuses=sorted(set(row["status"] for row in rows)))
    if any(row["mode"] != "s" for row in mirrors):
        raise _failure("topology", "A CloudBerry mirror is not synchronized",
                       host=values.coordinator_host)
    if coordinators[0]["hostname"] != values.coordinator_host:
        raise _failure("topology", "CloudBerry coordinator hostname differs from configuration",
                       host=values.coordinator_host)
    if coordinators[0]["port"] != values.coordinator_port:
        raise _failure("topology", "CloudBerry coordinator port differs from configuration",
                       host=values.coordinator_host)
    if values.standby_host:
        if standbys[0]["hostname"] != values.standby_host:
            raise _failure("topology", "CloudBerry standby hostname differs from configuration",
                           host=values.coordinator_host)
        if standbys[0]["port"] != values.coordinator_port:
            raise _failure("topology", "CloudBerry standby port differs from configuration",
                           host=values.coordinator_host)
    primary_by_host = {}
    for row in primaries:
        primary_by_host[row["hostname"]] = primary_by_host.get(row["hostname"], 0) + 1
    for host in values.segment_hosts:
        if primary_by_host.get(host, 0) != values.segments_per_host:
            raise _failure("topology", "CloudBerry primary placement differs from configuration",
                           host=values.coordinator_host, segment_host=host)
    if any(row["hostname"] not in values.segment_hosts for row in primaries + mirrors):
        raise _failure("topology", "A CloudBerry segment runs on an unassigned host",
                       host=values.coordinator_host)
    for row in primaries:
        if not values.segment_port_base <= row["port"] < values.segment_port_base + values.segments_per_host:
            raise _failure("topology", "A CloudBerry primary segment port is outside its range",
                           host=values.coordinator_host)
    for row in mirrors:
        if not values.mirror_port_base <= row["port"] < values.mirror_port_base + values.segments_per_host:
            raise _failure("topology", "A CloudBerry mirror segment port is outside its range",
                           host=values.coordinator_host)
    if sorted(row["content"] for row in primaries) != list(range(expected_primary)):
        raise _failure("topology", "CloudBerry primary content ids are not contiguous",
                       host=values.coordinator_host)
    return {"primary": len(primaries), "mirror": len(mirrors),
            "standby": len(standbys), "coordinator": len(coordinators)}


def _verify_standby(values):
    if not values.standby_host:
        return {"configured": False, "synchronized": None}
    code, output, error, unused = _coordinator_exec(values, "gpstate -f", timeout=180)
    if code != 0:
        raise _failure("standby", "Could not read CloudBerry standby state",
                       host=values.coordinator_host,
                       error_summary=(error or output).strip()[-400:])
    if re.search(r"Sync state:\s*sync", output, re.IGNORECASE) is None:
        raise _failure("standby", "CloudBerry standby coordinator is not synchronized",
                       host=values.coordinator_host)
    return {"configured": True, "synchronized": True}


def _verify_gucs(values):
    verified = []
    for name, value in sorted(values.guc_map.items()):
        if not _guc_runtime_ok(values, name, value):
            raise _failure("guc", "CloudBerry runtime GUC differs from the saved value: " + name,
                           host=values.coordinator_host)
        verified.append(name)
    return verified


def _sql_round_trip(values, execution_id):
    hex_id = execution_id.replace("-", "")
    table = "cb_check_" + hex_id
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", table):
        raise _failure("sql", "Invalid CloudBerry check table name")
    sql = "\n".join([
        "BEGIN;",
        "DROP TABLE IF EXISTS " + table + ";",
        "CREATE TABLE " + table + " (id integer, value text) DISTRIBUTED BY (id);",
        "INSERT INTO " + table + " VALUES (1, '" + execution_id + "');",
        "SELECT count(*) FROM " + table + ";",
        "SELECT value FROM " + table + " WHERE id = 1;",
        "DROP TABLE " + table + ";",
        "COMMIT;",
        "",
    ])
    code, output, error = _coordinator_psql(values, sql, timeout=180)
    if code != 0:
        raise _failure("sql", "CloudBerry SQL write/read/cleanup failed",
                       host=values.coordinator_host,
                       error_summary=(error or output).strip()[-400:])
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    if lines != ["1", execution_id]:
        raise _failure("sql", "CloudBerry SQL check returned unexpected rows",
                       host=values.coordinator_host)
    return {"table": table, "rows": 1, "value_match": True, "cleanup": True}


def _version_text(values):
    code, output, error = _coordinator_psql(values, "SELECT version();", timeout=60)
    if code != 0:
        raise _failure("version", "Could not read the running CloudBerry version",
                       host=values.coordinator_host,
                       error_summary=(error or output).strip()[-400:])
    text = output.strip()
    if "cloudberry" not in text.lower():
        raise _failure("version", "The running database does not identify itself as CloudBerry")
    return text


def _pxf_base(values):
    return Path(values.pxf_base_dir)


def _pxf_environment(values):
    return {
        "PXF_BASE": str(_pxf_base(values)),
        "PXF_PORT": str(values.pxf_port),
        "PXF_JVM_OPTS": values.pxf_jvm_opts,
        "JAVA_HOME": values.pxf_java_home,
        "PATH": values.pxf_java_home + "/bin:" + os.environ.get(
            "PATH", "/usr/local/bin:/usr/bin:/bin"),
    }


def _pxf_command(values, arguments, timeout=300):
    command = [str(PXF_HOME / "bin" / "pxf")] + list(arguments)
    return _run_as_gpadmin(command, timeout=timeout,
                          env_extra=_pxf_environment(values))


def _pxf_state(values):
    code, output, error, unused = _pxf_command(values, ["status"], timeout=60)
    detail = (output + error).strip()
    running = code == 0 and "listening" in detail.lower()
    return running, detail[-600:]


def _pxf_prepare(values):
    if (_pxf_base(values) / "conf").is_dir():
        return False
    code, output, error, unused = _pxf_command(values, ["prepare"], timeout=900)
    if code != 0:
        raise _failure("install", "PXF base preparation failed",
                       host=values.hostname,
                       error_summary=(error or output).strip()[-600:])
    return True


def _pxf_register_extension():
    source_dir = PXF_HOME / "gpextable"
    target_dir = config.INSTALL_DIR / "share/postgresql/extension"
    files = sorted(source_dir.glob("pxf*.sql")) + [source_dir / "pxf.control"]
    for source in files:
        no_links(source)
        destination = target_dir / source.name
        shutil.copyfile(source, destination)
        destination.chmod(0o644)
    return [item.name for item in files]


def _pxf_install(values):
    account = _gpadmin_identity()
    software = archive.install_pxf(values.pxf_rpm_url)
    _ensure_directory(_pxf_base(values), account.pw_uid, account.pw_gid, 0o750)
    prepared = _pxf_prepare(values)
    registered = _pxf_register_extension()
    return {
        "role": values.role, "host": values.hostname, "software": software,
        "account": {"name": SERVICE_USER, "uid": account.pw_uid,
                    "gid": account.pw_gid, "home": account.pw_dir},
        "base": str(_pxf_base(values)), "prepared": prepared,
        "registered_extension_files": registered,
    }


def _pxf_managed_environment(values):
    lines = [PXF_MANAGED_BEGIN,
             "export JAVA_HOME=" + shlex.quote(values.pxf_java_home),
             "export PXF_PORT=" + str(values.pxf_port),
             "export PXF_JVM_OPTS=" + shlex.quote(values.pxf_jvm_opts)]
    if values.s3_use_ssl and not values.s3_verify_ssl:
        lines.append("# The S3 endpoint uses HTTPS with certificate checking disabled.")
        lines.append("export PXF_JVM_OPTS=\"$PXF_JVM_OPTS -Dcom.amazonaws.sdk.disableCertChecking=true\"")
    lines.append(PXF_MANAGED_END)
    return "\n".join(lines) + "\n"


def _pxf_environment_file(values, account):
    path = _pxf_base(values) / "conf" / "pxf-env.sh"
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    kept = []
    skip = False
    for line in existing.splitlines(True):
        if line.strip() == PXF_MANAGED_BEGIN:
            skip = True
            continue
        if line.strip() == PXF_MANAGED_END:
            skip = False
            continue
        if not skip:
            kept.append(line)
    content = "".join(kept)
    if content and not content.endswith("\n"):
        content += "\n"
    content += _pxf_managed_environment(values)
    _write_owned(path, content, account.pw_uid, account.pw_gid, 0o640)
    return path


def _pxf_s3_file(values, account):
    directory = _pxf_base(values) / "servers" / values.pxf_s3_server
    _ensure_directory(directory, account.pw_uid, account.pw_gid, 0o750)
    properties = [
        ("fs.s3a.endpoint", values.s3_endpoint),
        ("fs.s3a.path.style.access", str(values.s3_path_style).lower()),
        ("fs.s3a.connection.ssl.enabled", str(values.s3_use_ssl).lower()),
        ("fs.s3a.endpoint.region", values.s3_region),
        ("fs.s3a.access.key", values.s3_access_key),
        ("fs.s3a.secret.key", values.s3_secret_key),
        ("fs.s3a.aws.credentials.provider",
         "org.apache.hadoop.fs.s3a.SimpleAWSCredentialsProvider"),
    ]
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<configuration>"]
    for name, value in properties:
        escaped = (value.replace("&", "&amp;").replace("<", "&lt;")
                   .replace(">", "&gt;"))
        lines.append("    <property><name>%s</name><value>%s</value></property>"
                     % (name, escaped))
    lines.append("</configuration>")
    path = directory / "s3-site.xml"
    _write_owned(path, "\n".join(lines) + "\n", account.pw_uid, account.pw_gid, 0o600)
    return path


def _pxf_configure(values):
    account = _gpadmin_identity()
    _ensure_directory(_pxf_base(values), account.pw_uid, account.pw_gid, 0o750)
    _pxf_prepare(values)
    environment = _pxf_environment_file(values, account)
    s3 = _pxf_s3_file(values, account)
    return {
        "role": values.role, "host": values.hostname,
        "configuration": {
            "base": str(_pxf_base(values)), "port": values.pxf_port,
            "java_home": values.pxf_java_home,
            "s3_server": values.pxf_s3_server, "s3_endpoint": values.s3_endpoint,
            "s3_path_style": values.s3_path_style,
            "s3_use_ssl": values.s3_use_ssl,
            "files": [str(environment), str(s3)],
        },
    }


def _pxf_start(values):
    running, detail = _pxf_state(values)
    if running:
        return {"role": values.role, "host": values.hostname,
                "running": True, "already_running": True}
    code, output, error, unused = _pxf_command(values, ["start"], timeout=600)
    if code != 0:
        raise _failure("start", "PXF did not start", host=values.hostname,
                       error_summary=(error or output).strip()[-600:])
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        running, detail = _pxf_state(values)
        if running:
            return {"role": values.role, "host": values.hostname,
                    "running": True, "already_running": False}
        time.sleep(2)
    raise _failure("start", "PXF did not report a listening port", host=values.hostname,
                   error_summary=detail)


def _pxf_stop(values):
    running, detail = _pxf_state(values)
    if not running:
        return {"role": values.role, "host": values.hostname,
                "stopped": True, "already_stopped": True}
    code, output, error, unused = _pxf_command(values, ["stop"], timeout=600)
    if code != 0:
        raise _failure("stop", "PXF did not stop", host=values.hostname,
                       error_summary=(error or output).strip()[-600:])
    return {"role": values.role, "host": values.hostname, "stopped": True}


def _pxf_status(values):
    running, detail = _pxf_state(values)
    if not running:
        raise RuntimeError("PXF is not running on this host: " + detail[-300:])
    return {"role": values.role, "host": values.hostname, "running": True}


def _pxf_version(values):
    installed = archive._pxf_rpm_installed()
    if installed is None:
        raise RuntimeError("The PXF RPM is not installed")
    code, output, error, unused = _pxf_command(values, ["version"], timeout=120)
    detail = (output + error).strip().splitlines()
    return {"package": archive.PXF_RPM_NAME, "package_version": installed,
            "pxf_version": detail[-1] if detail else ""}


def install_action(parameters):
    values = config.settings(parameters)
    if values.role == "pxf":
        return _pxf_install(values)
    account = _ensure_account(values)
    _ensure_root_directories(account)
    _ensure_data_directories(values, account)
    software = archive.install(values.binary_url)
    _ensure_ssh_key(account)
    _ensure_ssh_service()
    return {
        "role": values.role, "host": values.hostname, "software": software,
        "account": {"name": SERVICE_USER, "uid": account.pw_uid,
                    "gid": account.pw_gid, "home": account.pw_dir},
        "data_directories": [values.coordinator_data_dir, values.segment_primary_dir,
                             values.segment_mirror_dir],
        "ssh_service": "active",
    }


def configure_action(parameters):
    values = config.settings(parameters)
    if values.role == "pxf":
        return _pxf_configure(values)
    software = _require_installed()
    account = _ensure_account(values)
    _ensure_root_directories(account)
    _ensure_data_directories(values, account)
    _ensure_ssh_key(account)
    _ensure_ssh_service()
    _write_owned(INIT_CONFIG, values.init_content, account.pw_uid, account.pw_gid, 0o600)
    _write_owned(GUC_FILE, values.gucs_content, account.pw_uid, account.pw_gid, 0o600)
    _write_owned(HOSTFILE_GPI, config.hostfile_gpinitsystem_text(values),
                 account.pw_uid, account.pw_gid, 0o640)
    _write_owned(HOSTFILE_EXKEYS, config.hostfile_exkeys_text(values),
                 account.pw_uid, account.pw_gid, 0o640)
    environment = "\n".join([
        "# Managed by Ambari - do not edit while the CloudBerry service is managed.",
        "source " + shlex.quote(str(HOME / "cloudberry-env.sh")),
        "export COORDINATOR_DATA_DIRECTORY=" + shlex.quote(str(_coordinator_data_dir(values))),
        "export PGPORT=" + str(values.coordinator_port),
        "export PGUSER=gpadmin",
        "export PGDATABASE=postgres",
        "",
    ])
    _write_owned(GPADMIN_ENV, environment, account.pw_uid, account.pw_gid, 0o640)
    return {
        "role": values.role, "host": values.hostname,
        "software": {"version": software["version"], "package": software["package"]},
        "configuration": {
            "init_sha256": values.init_sha256,
            "gucs_sha256": values.gucs_sha256,
            "guc_count": len(values.guc_map),
            "files": [str(INIT_CONFIG), str(GUC_FILE), str(HOSTFILE_GPI),
                      str(HOSTFILE_EXKEYS), str(GPADMIN_ENV)],
        },
    }


def start_action(parameters):
    values = config.settings(parameters)
    if values.role == "pxf":
        return _pxf_start(values)
    software = _require_installed()
    if values.role == "coordinator":
        account = _ensure_account(values)
        _ensure_root_directories(account)
        _ensure_data_directories(values, account)
        _ensure_ssh_service()
        _ensure_ssh_bootstrap(values)
        directory = _coordinator_data_dir(values)
        initialized = (directory / "postgresql.conf").is_file()
        if not initialized:
            if INIT_MARKER.exists() or APPLIED_MARKER.exists():
                raise _failure("initialize",
                               "CloudBerry markers exist but the coordinator data directory is missing")
            _ensure_no_existing_data(values)
            code, log_path, unused, captured = _run_gpinitsystem(values)
            if code != 0:
                raise _failure("initialize", "gpinitsystem failed",
                               host=values.hostname, log=str(log_path),
                               error_summary=_read_tail(log_path))
            _write_init_marker(values)
            initialized = True
        else:
            _read_init_marker(values)
        running = _coordinator_running(values)
        if not running:
            code, log_path, unused, captured = _run_gpstart(values)
            if code != 0:
                raise _failure("start", "CloudBerry coordinator did not start",
                               host=values.hostname, log=str(log_path),
                               error_summary=_read_tail(log_path))
            _wait_for_sql(values, 180)
        _set_database_password(values)
        applied = _read_applied_marker(values, required=False, strict_gucs=False)
        previous = (applied or {}).get("guc_map", {})
        if not isinstance(previous, dict):
            raise _failure("configuration", "CloudBerry applied marker has an invalid GUC map")
        gucs = _apply_gucs(values, previous, applied)
        _write_applied_marker(values)
        return {
            "role": values.role, "host": values.hostname,
            "software": {"version": software["version"], "package": software["package"]},
            "initialized": initialized, "started": not running,
            "restarted": gucs["restarted"],
            "configuration": {"init_sha256": values.init_sha256,
                              "gucs_sha256": values.gucs_sha256,
                              "guc_count": len(values.guc_map),
                              "gucs_verified": gucs["verified"],
                              "applied": True},
        }
    if values.role == "standby":
        _wait_for_instance(_coordinator_data_dir(values), "Standby coordinator", timeout=180)
        return {"role": values.role, "host": values.hostname, "initialized": True,
                "started": False, "restarted": False,
                "configuration": {"init_sha256": values.init_sha256,
                                  "gucs_sha256": values.gucs_sha256,
                                  "guc_count": len(values.guc_map),
                                  "applied": True}}
    if values.role == "segment":
        counts = _wait_for_segments(values, timeout=180)
        return {"role": values.role, "host": values.hostname, "initialized": True,
                "started": False, "restarted": False, "instances": counts,
                "configuration": {"init_sha256": values.init_sha256,
                                  "gucs_sha256": values.gucs_sha256,
                                  "guc_count": len(values.guc_map),
                                  "applied": True}}
    raise RuntimeError("A check component cannot start CloudBerry")


def stop_action(parameters):
    values = config.settings(parameters, include_content=False, require_password=False)
    if values.role == "pxf":
        return _pxf_stop(values)
    if values.role != "coordinator":
        return {"role": values.role, "host": values.hostname, "stopped": True,
                "data_removed": False,
                "note": "CloudBerry segments and standby stop with the coordinator gpstop"}
    directory = _coordinator_data_dir(values)
    if not (directory / "postgresql.conf").is_file():
        return {"role": values.role, "host": values.hostname, "stopped": False,
                "initialized": False, "data_removed": False}
    if not (HOME / "bin" / "gpstop").is_file():
        raise RuntimeError("CloudBerry software is not installed; cannot stop the database")
    if not _coordinator_running(values):
        return {"role": values.role, "host": values.hostname, "stopped": False,
                "already_stopped": True, "data_removed": False}
    code, log_path, unused, captured = _run_gpstop(values)
    if code != 0:
        raise _failure("stop", "gpstop failed", host=values.hostname, log=str(log_path),
                       error_summary=_read_tail(log_path))
    deadline = time.monotonic() + 120
    while _coordinator_running(values):
        if time.monotonic() >= deadline:
            raise _failure("stop", "CloudBerry coordinator did not stop in time",
                           host=values.hostname)
        time.sleep(2)
    return {"role": values.role, "host": values.hostname, "stopped": True,
            "data_removed": False}


def status_action(parameters):
    values = config.settings(parameters, include_content=False, require_password=False)
    if values.role == "pxf":
        return _pxf_status(values)
    if not (HOME / "bin" / "pg_ctl").is_file():
        raise RuntimeError("CloudBerry software is not installed")
    if values.role == "coordinator":
        if not _coordinator_running(values):
            raise RuntimeError("CloudBerry coordinator is not running")
        return {"role": values.role, "host": values.hostname, "running": True}
    if values.role == "standby":
        if not _pg_ctl_status(_coordinator_data_dir(values)):
            raise RuntimeError("CloudBerry standby coordinator is not running")
        return {"role": values.role, "host": values.hostname, "running": True}
    if values.role == "segment":
        expected_primary = values.segments_per_host
        expected_mirror = values.segments_per_host if values.mirror_mode != "none" else 0
        primary, mirror = _effective_segments(values)
        if (len(primary) != expected_primary or len(mirror) != expected_mirror
                or not all(_pg_ctl_status(path) for path in primary + mirror)):
            raise RuntimeError("CloudBerry local segment instances are not all running")
        return {"role": values.role, "host": values.hostname, "running": True,
                "primary": len(primary), "mirror": len(mirror)}
    raise RuntimeError("A check component has no running CloudBerry instance")


def version_action(parameters):
    values = config.settings(parameters, include_content=False, require_password=False)
    if values.role == "pxf":
        return {"software": _pxf_version(values)}
    return {"software": _require_installed()}


def check_action(request):
    values = config.settings(request["parameters"])
    if values.role == "pxf":
        raise RuntimeError("PXF has no service check; use its STATUS or VERSION_CHECK")
    software = _require_installed()
    _read_applied_marker(values)
    version_text = _version_text(values)
    rows = _read_topology(values)
    topology = _verify_topology(values, rows)
    standby = _verify_standby(values)
    verified_gucs = _verify_gucs(values)
    sql = _sql_round_trip(values, request["execution_id"])
    return {
        "service": SERVICE, "version": VERSION,
        "hosts": {"coordinator": values.coordinator_host,
                  "standby": values.standby_host, "segments": values.segment_hosts},
        "topology": topology, "standby": standby,
        "version_query": version_text,
        "gucs": {"count": len(values.guc_map), "verified": verified_gucs},
        "configuration": {"init_sha256": values.init_sha256,
                          "gucs_sha256": values.gucs_sha256,
                          "applied": True},
        "sql": sql, "software": software,
        "check_host": values.hostname,
    }


def execute(request):
    action = request["action"]
    parameters = request["parameters"]
    if action == "version":
        return version_action(parameters)
    if action == "install":
        return install_action(parameters)
    if action == "configure":
        return configure_action(parameters)
    if action == "start":
        return start_action(parameters)
    if action == "stop":
        return stop_action(parameters)
    if action == "status":
        return status_action(parameters)
    if action == "check":
        return check_action(request)
    raise ValueError("Unsupported CloudBerry action")


def describe(error):
    if isinstance(error, CheckFailure):
        observation = dict(error.observation)
        observation.setdefault("error_type", "CheckFailure")
    else:
        observation = {"error_type": type(error).__name__}
        message = str(error).strip()
        if message:
            observation["error_summary"] = message[:1024]
        if isinstance(error, ConfigurationError):
            observation["configuration_error"] = message[:1024]
    if "configuration_error" not in observation:
        observation["configuration_error"] = observation.get(
            "error_summary", "CloudBerry operation failed")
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

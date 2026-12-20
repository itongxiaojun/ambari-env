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

import fcntl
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
import tempfile
import time
from pathlib import Path

from managed_runtime import directory, download, no_links, owned_file, result
from native_config import ConfigurationError
from observations import atomic_json, observer_python, platform_identity, validate_request

import oracle_config


VERSION = oracle_config.VERSION
PACKAGE_NAME = oracle_config.PACKAGE_NAME
PACKAGE_VERSION = oracle_config.PACKAGE_VERSION
PACKAGE_RELEASE = oracle_config.PACKAGE_RELEASE
PREINSTALL_PACKAGE = oracle_config.PREINSTALL_PACKAGE
PREINSTALL_VERSION = oracle_config.PREINSTALL_VERSION
PREINSTALL_RELEASE = oracle_config.PREINSTALL_RELEASE
MAIN_RPM = oracle_config.MAIN_RPM
MAIN_SHA256 = oracle_config.MAIN_SHA256
MAIN_SIZE = oracle_config.MAIN_SIZE
PREINSTALL_RPM = oracle_config.PREINSTALL_RPM
PREINSTALL_SHA256 = oracle_config.PREINSTALL_SHA256
PREINSTALL_SIZE = oracle_config.PREINSTALL_SIZE
ORACLE_BASE = oracle_config.ORACLE_BASE
ORACLE_HOME = oracle_config.ORACLE_HOME
ORACLE_SID = oracle_config.ORACLE_SID
PDB_NAME = oracle_config.PDB_NAME
LISTENER_NAME = oracle_config.LISTENER_NAME
SYSCONFIG = oracle_config.SYSCONFIG
INIT_SCRIPT = oracle_config.INIT_SCRIPT
ORATAB = oracle_config.ORATAB
DEFAULT_DB_FILE_DEST = oracle_config.DEFAULT_DB_FILE_DEST
CACHE_DIR = Path(oracle_config.CACHE_DIR)
STATE_DIR = Path(oracle_config.STATE_DIR)
LOG_DIR = Path(oracle_config.LOG_DIR)
STATE_FILE = STATE_DIR / "state.json"
RECEIPT_FILE = STATE_DIR / "install.json"
LOCK_FILE = STATE_DIR / ".lock"
INSTALL_LOG = LOG_DIR / "install.log"
CONFIGURE_LOG = LOG_DIR / "configure.log"
SQLPLUS = ORACLE_HOME + "/bin/sqlplus"
LSNRCTL = ORACLE_HOME + "/bin/lsnrctl"
READY_SECONDS = 240
STOP_SECONDS = 300
START_TIMEOUT = 7200
INSTALL_TIMEOUT = 7200
CONFIGURE_TIMEOUT = 7200

KERNEL_FILES = {
    "fs.aio-max-nr": "/proc/sys/fs/aio-max-nr",
    "fs.file-max": "/proc/sys/fs/file-max",
    "kernel.sem": "/proc/sys/kernel/sem",
    "kernel.shmmni": "/proc/sys/kernel/shmmni",
    "kernel.shmall": "/proc/sys/kernel/shmall",
    "kernel.shmmax": "/proc/sys/kernel/shmmax",
    "kernel.panic_on_oops": "/proc/sys/kernel/panic_on_oops",
    "net.ipv4.ip_local_port_range": "/proc/sys/net/ipv4/ip_local_port_range",
}


class CheckFailure(Exception):
    def __init__(self, observation):
        self.observation = observation


def require_platform():
    if platform.system() != "Linux" or platform.machine() not in {"x86_64", "amd64"}:
        raise ConfigurationError("This Oracle package requires Linux x86_64")
    if platform_identity() != ("rocky", "8"):
        raise ConfigurationError("This Oracle package supports only Rocky Linux 8")
    if not Path("/run/systemd/system").is_dir():
        raise ConfigurationError("This Oracle package requires a running systemd")


def host_key(value):
    return (value or "").rstrip(".").lower()


def require_host(settings):
    if not settings.get("hostname"):
        raise ConfigurationError("The Ambari agent hostname is missing")
    if host_key(settings["hostname"]) != host_key(settings["server_host"]):
        raise ConfigurationError(
            "This ORACLE command was sent to host %s but the assigned ORACLE_SERVER host is %s"
            % (settings["hostname"], settings["server_host"]))


def require_component(settings, allowed):
    if settings.get("component") not in allowed:
        raise ConfigurationError("Unsupported ORACLE component role")


def require_terms(settings):
    if not settings["accept_free_terms"]:
        raise ConfigurationError(
            "accept_free_terms must be true to acknowledge the Oracle Free Use Terms and Conditions")


def rpm_query(package):
    rpm = shutil.which("rpm") or "/usr/bin/rpm"
    completed = subprocess.run(
        [rpm, "-q", "--qf", "%{NAME}|%{VERSION}|%{RELEASE}|%{ARCH}\n", package],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        universal_newlines=True, timeout=60, check=False)
    if completed.returncode:
        return None
    rows = [line for line in completed.stdout.splitlines() if line.strip()]
    if len(rows) != 1:
        raise RuntimeError("Required RPM has no unique installed identity: " + package)
    name, version, release, architecture = rows[0].split("|")
    return {"name": name, "version": version, "release": release,
            "architecture": architecture}


def installed_info(require_preinstall=False):
    main = rpm_query(PACKAGE_NAME)
    if main is None:
        raise ConfigurationError("The Oracle AI Database Free RPM is not installed")
    if (main["version"] != PACKAGE_VERSION or main["release"] != PACKAGE_RELEASE
            or main["architecture"] != oracle_config.ARCHITECTURE):
        raise ConfigurationError("The installed Oracle Free RPM version differs from the pinned version")
    preinstall = rpm_query(PREINSTALL_PACKAGE)
    if require_preinstall and preinstall is None:
        raise ConfigurationError("The Oracle preinstallation RPM is not installed")
    if preinstall is not None and (preinstall["version"] != PREINSTALL_VERSION
                                   or preinstall["release"] != PREINSTALL_RELEASE):
        raise ConfigurationError("The installed Oracle preinstallation RPM version differs from the pinned version")
    for path in (ORACLE_HOME, SQLPLUS, LSNRCTL, INIT_SCRIPT, SYSCONFIG):
        if not Path(path).exists():
            raise ConfigurationError("The installed Oracle runtime is incomplete")
    return {"package": main, "preinstall": preinstall}


def require_unmanaged_absent():
    found = []
    for path in ("/etc/oraInst.loc", ORACLE_HOME, INIT_SCRIPT, SYSCONFIG):
        if Path(path).exists() or Path(path).is_symlink():
            found.append(path)
    try:
        oratab = Path(ORATAB).read_text(encoding="utf-8", errors="replace")
    except OSError:
        oratab = ""
    if any(line.strip() and not line.lstrip().startswith("#") for line in oratab.splitlines()):
        found.append(ORATAB)
    if found:
        raise ConfigurationError(
            "An unmanaged Oracle installation is present and will not be taken over: "
            + ", ".join(sorted(set(found))))


def read_installed_receipt():
    if not RECEIPT_FILE.exists():
        return None
    no_links(RECEIPT_FILE)
    try:
        value = json.loads(RECEIPT_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ConfigurationError("The Oracle installation receipt is unreadable")
    if (not isinstance(value, dict) or value.get("schema_version") != 1
            or value.get("service") != "ORACLE"):
        raise ConfigurationError("The Oracle installation receipt has an invalid identity")
    return value


def write_installed_receipt(value):
    directory(STATE_DIR, "root", 0o700)
    atomic_json(RECEIPT_FILE, value)
    try:
        os.chmod(str(RECEIPT_FILE), 0o600)
    except OSError:
        pass


def read_state():
    if not STATE_FILE.exists():
        return None
    no_links(STATE_FILE)
    try:
        value = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ConfigurationError("The Oracle applied state file is unreadable")
    if (not isinstance(value, dict) or value.get("schema_version") != 1
            or value.get("service") != "ORACLE"):
        raise ConfigurationError("The Oracle applied state file has an invalid identity")
    return value


def write_state(value):
    directory(STATE_DIR, "root", 0o700)
    atomic_json(STATE_FILE, value)
    try:
        os.chmod(str(STATE_FILE), 0o600)
    except OSError:
        pass


def now():
    return int(time.time())


def hit(value, key):
    return value.get(key) if isinstance(value, dict) else None


def state_for(settings, installed):
    return {
        "schema_version": 1,
        "service": "ORACLE",
        "software_version": VERSION,
        "package": installed["package"],
        "preinstall": installed.get("preinstall"),
        "host": settings["server_host"],
        "created_at": now(),
        "database_created": True,
        "config": oracle_config.initial_identity(settings),
        "config_sha256": oracle_config.identity_sha256(settings),
        "password": oracle_config.new_password_record(settings["password"]),
        "listener_port": settings["listener_port"],
        "sid": ORACLE_SID,
        "pdb": PDB_NAME,
    }


def applied_state(settings, required=True):
    state = read_state()
    configured = database_configured()
    if not configured:
        if state is not None:
            raise CheckFailure({
                "stage": "state", "host": settings["server_host"],
                "configuration_error": "The ORACLE state file exists but /etc/oratab has no FREE database",
            })
        if required:
            raise CheckFailure({
                "stage": "state", "host": settings["server_host"],
                "configuration_error": "The ORACLE database is not configured",
            })
        return None, False
    if state is None:
        raise CheckFailure({
            "stage": "state", "host": settings["server_host"],
            "configuration_error": "A configured FREE database exists without this management pack's applied state",
        })
    if hit(state, "host") != settings["server_host"]:
        raise CheckFailure({
            "stage": "state", "host": settings["server_host"],
            "configuration_error": "The Oracle applied state belongs to a different host",
        })
    desired = oracle_config.initial_identity(settings)
    if state.get("config") != desired:
        raise CheckFailure({
            "stage": "configuration", "host": settings["server_host"],
            "configuration_error": "The Oracle creation settings differ from the applied settings; a database recreate is required",
            "requires_database_recreate": True,
        })
    if not oracle_config.password_matches(settings["password"], state.get("password")):
        raise CheckFailure({
            "stage": "credential", "host": settings["server_host"],
            "configuration_error": "oracle_sys_password differs from the password recorded at database creation; manual Oracle password rotation is required",
            "requires_password_rotation": True,
        })
    if state.get("software_version") != VERSION:
        raise CheckFailure({
            "stage": "version", "host": settings["server_host"],
            "configuration_error": "The Oracle applied state version differs from this management pack version",
        })
    return state, True


def database_configured():
    try:
        source = Path(ORATAB).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    for line in source.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and line.split(":", 1)[0] == ORACLE_SID:
            return True
    return False


def sql_facts(timeout=90):
    query = (
        "SET HEADING OFF FEEDBACK OFF PAGESIZE 0 VERIFY OFF ECHO OFF TRIMSPOOL ON LINESIZE 2000\n"
        "SELECT 'INSTANCE|'||instance_name||'|'||status||'|'||version||'|'||database_status FROM v$instance;\n"
        "SELECT 'BANNER|'||banner FROM v$version WHERE banner LIKE 'Oracle AI Database 26ai Free%';\n"
        "SELECT 'DATABASE|'||name||'|'||open_mode||'|'||database_role FROM v$database;\n"
        "SELECT 'PDB|'||name||'|'||open_mode FROM v$pdbs WHERE name='FREEPDB1';\n"
        "SELECT 'PARAM|'||name||'|'||NVL(value,'') FROM v$parameter WHERE name IN ('db_domain','db_name','db_unique_name') ORDER BY name;\n"
        "SELECT 'CHARSET|'||value FROM nls_database_parameters WHERE parameter='NLS_CHARACTERSET';\n"
        "SELECT 'DATAFILE|'||name FROM v$datafile ORDER BY name;\n"
        "EXIT\n"
    )
    try:
        completed = run_oracle([SQLPLUS, "-s", "/", "as", "sysdba"],
                               input_text=query, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"available": False, "error": type(error).__name__}
    output = completed.stdout or ""
    if completed.returncode != 0 or "ORA-01034" in output or "ORA-01012" in output or "ORA-27101" in output:
        return {"available": False, "error": "database connection failed"}
    facts = parse_sql_facts(output)
    if "instance" not in facts:
        facts = {"available": False, "error": "database instance is not queryable"}
    else:
        facts["available"] = True
    return facts


def parse_sql_facts(output):
    facts = {"params": {}, "datafiles": []}
    for raw in output.splitlines():
        line = raw.strip()
        if not line or "|" not in line:
            continue
        fields = line.split("|")
        kind = fields[0]
        if kind == "INSTANCE" and len(fields) >= 5:
            facts["instance"] = {"name": fields[1], "status": fields[2],
                                 "version": fields[3], "database_status": fields[4]}
        elif kind == "BANNER" and len(fields) >= 2:
            facts["banner"] = "|".join(fields[1:])
        elif kind == "DATABASE" and len(fields) >= 4:
            facts["database"] = {"name": fields[1], "open_mode": fields[2],
                                 "role": fields[3]}
        elif kind == "PDB" and len(fields) >= 3:
            facts.setdefault("pdbs", {})[fields[1]] = fields[2]
        elif kind == "PARAM" and len(fields) >= 3:
            facts["params"][fields[1]] = fields[2]
        elif kind == "CHARSET" and len(fields) >= 2:
            facts["charset"] = fields[1]
        elif kind == "DATAFILE" and len(fields) >= 2:
            facts["datafiles"].append(fields[1])
    return facts


def run_oracle(argv, input_text=None, timeout=60):
    runuser = shutil.which("runuser") or "/usr/sbin/runuser"
    environment = os.environ.copy()
    environment["ORACLE_HOME"] = ORACLE_HOME
    environment["ORACLE_BASE"] = ORACLE_BASE
    environment["ORACLE_SID"] = ORACLE_SID
    environment["PATH"] = ORACLE_HOME + "/bin:" + environment.get(
        "PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin")
    environment["LD_LIBRARY_PATH"] = ORACLE_HOME + "/lib:/usr/lib64"
    return subprocess.run(
        [runuser, "-u", "oracle", "--", "/usr/bin/env",
         "ORACLE_HOME=" + ORACLE_HOME, "ORACLE_BASE=" + ORACLE_BASE,
         "ORACLE_SID=" + ORACLE_SID, "PATH=" + environment["PATH"],
         "LD_LIBRARY_PATH=" + environment["LD_LIBRARY_PATH"]] + list(argv),
        input=input_text, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        universal_newlines=True, timeout=timeout, check=False, env=environment)


def listener_facts(timeout=45):
    try:
        completed = run_oracle([LSNRCTL, "status", LISTENER_NAME], timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"available": False, "error": type(error).__name__}
    output = completed.stdout or ""
    if completed.returncode != 0 or "TNS-12541" in output or "TNS-12560" in output:
        return {"available": False, "error": "listener is not available"}
    if "The command completed successfully" not in output:
        return {"available": False, "error": "listener status did not complete"}
    ports = sorted(set(int(port) for port in re.findall(r"\(PORT=([0-9]{1,5})\)", output)))
    services = sorted(set(re.findall(r'Service "([^"]+)" has', output)))
    instances = {}
    for name, status in re.findall(r'Instance "([^"]+)", status ([A-Z]+)', output):
        instances[name] = status
    facts = {
        "available": True,
        "ports": ports,
        "services": services,
        "instances": instances,
        "completed": True,
    }
    if "Listening Endpoints Summary" not in output:
        facts["available"] = False
        facts["error"] = "listener endpoints were not reported"
    return facts


def database_running():
    try:
        facts = sql_facts(timeout=30)
    except Exception:
        return False
    return bool(facts.get("available") and facts.get("instance", {}).get("status") == "OPEN")


def pmon_running():
    pgrep = shutil.which("pgrep") or "/usr/bin/pgrep"
    completed = subprocess.run([pgrep, "-u", "oracle", "-f", "pmon_" + ORACLE_SID],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=30, check=False)
    return completed.returncode == 0


def listening_ports():
    ports = set()
    found_table = False
    for name in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            lines = Path(name).read_text(encoding="utf-8").splitlines()[1:]
        except OSError:
            continue
        found_table = True
        for line in lines:
            fields = line.split()
            if len(fields) < 4 or fields[3] != "0A":
                continue
            try:
                ports.add(int(fields[1].rsplit(":", 1)[1], 16))
            except (IndexError, ValueError):
                continue
    if not found_table:
        raise ConfigurationError("Cannot inspect local listening TCP ports")
    return ports


def port_conflicts(port):
    return port in listening_ports()


def disk_free_bytes(path):
    while not Path(path).exists() and path != "/":
        path = str(Path(path).parent)
    return shutil.disk_usage(path).free


def memory_info():
    values = {}
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            key, separator, rest = line.partition(":")
            if separator:
                values[key.strip()] = int(rest.strip().split()[0]) * 1024
    except (OSError, ValueError, IndexError):
        raise CheckFailure({"stage": "preflight", "configuration_error": "Cannot read /proc/meminfo"})
    return values


def shm_bytes():
    try:
        status = os.statvfs("/dev/shm")
        return status.f_frsize * status.f_blocks
    except OSError:
        return 0


def sysctl_snapshot():
    result = {}
    for name, path in sorted(KERNEL_FILES.items()):
        try:
            result[name] = Path(path).read_text(encoding="utf-8").strip()
        except OSError:
            result[name] = None
    return result


def host_resources():
    memory = memory_info()
    return {
        "memory_total_bytes": memory.get("MemTotal"),
        "memory_available_bytes": memory.get("MemAvailable"),
        "swap_total_bytes": memory.get("SwapTotal"),
        "shm_bytes": shm_bytes(),
        "root_free_bytes": disk_free_bytes("/"),
        "opt_free_bytes": disk_free_bytes("/opt"),
        "sysctl": sysctl_snapshot(),
    }


def sanitize_output(text, secret):
    text = text or ""
    if secret:
        text = text.replace(secret, "<redacted>")
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", text)
    return text[-6000:]


def write_log(path, text):
    directory(LOG_DIR, "root", 0o700)
    no_links(path)
    descriptor, temporary = tempfile.mkstemp(prefix=".oracle-log-", dir=str(path.parent))
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, str(path))
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def digest_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def fetch_rpm(url, filename, expected_sha256, expected_size):
    directory(CACHE_DIR, "root", 0o755)
    target = CACHE_DIR / filename
    no_links(target)
    if target.exists():
        if target.stat().st_size != expected_size or digest_file(target) != expected_sha256:
            raise ConfigurationError("Cached Oracle RPM differs from its pinned size or digest: " + filename)
        return target
    descriptor, temporary = tempfile.mkstemp(prefix=".oracle-download-", dir=str(CACHE_DIR))
    os.close(descriptor)
    os.unlink(temporary)
    try:
        download(url, temporary, expected_sha256, algorithm="sha256",
                 maximum=max(expected_size + 1, 2 * 1024 ** 3))
        if Path(temporary).stat().st_size != expected_size:
            raise ConfigurationError("Downloaded Oracle RPM has the wrong size: " + filename)
        os.chmod(temporary, 0o600)
        os.replace(temporary, str(target))
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return target


def install(settings):
    require_platform()
    require_host(settings)
    require_component(settings, {"server"})
    require_terms(settings)
    resources = host_resources()
    if resources["root_free_bytes"] < 16 * 1024 ** 3:
        raise CheckFailure({
            "stage": "preflight", "host": settings["server_host"],
            "configuration_error": "At least 16 GiB free disk space is required before installing Oracle Free",
            "disk_free_bytes": resources["root_free_bytes"],
        })
    port_conflict = port_conflicts(settings["listener_port"])
    receipt = read_installed_receipt()
    if receipt is not None:
        if port_conflict and not database_running():
            raise CheckFailure({
                "stage": "preflight", "host": settings["server_host"],
                "configuration_error": "The configured Oracle listener port is already in use",
            })
        installed = installed_info(require_preinstall=True)
        if receipt.get("package") != installed["package"]:
            raise ConfigurationError("The Oracle receipt does not match the installed RPM")
        return {
            "installed": installed,
            "receipt_present": True,
            "software_version": VERSION,
            "resources": resources,
        }
    installed = installed_info(require_preinstall=False) if rpm_query(PACKAGE_NAME) else None
    if installed is not None:
        raise ConfigurationError("An Oracle AI Database Free RPM is already installed without this management pack receipt")
    require_unmanaged_absent()
    if port_conflict:
        raise CheckFailure({
            "stage": "preflight", "host": settings["server_host"],
            "configuration_error": "TCP port %d is already in use" % settings["listener_port"],
        })
    before = resources["sysctl"]
    main_rpm = fetch_rpm(settings["source_url"], MAIN_RPM, MAIN_SHA256, MAIN_SIZE)
    preinstall_rpm = fetch_rpm(settings["preinstall_url"], PREINSTALL_RPM,
                               PREINSTALL_SHA256, PREINSTALL_SIZE)
    directory(LOG_DIR, "root", 0o700)
    command = [shutil.which("dnf") or "/usr/bin/dnf", "-y", "install", "--nogpgcheck",
               str(preinstall_rpm), str(main_rpm)]
    try:
        completed = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   universal_newlines=True, timeout=INSTALL_TIMEOUT, check=False)
    except subprocess.TimeoutExpired:
        raise CheckFailure({
            "stage": "install", "host": settings["server_host"],
            "configuration_error": "The Oracle RPM installation exceeded its timeout",
        })
    write_log(INSTALL_LOG, sanitize_output(completed.stdout, settings["password"]))
    if completed.returncode != 0:
        raise CheckFailure({
            "stage": "install", "host": settings["server_host"],
            "configuration_error": "The Oracle RPM installation failed; inspect " + str(INSTALL_LOG),
            "install_exit_code": completed.returncode,
        })
    installed = installed_info(require_preinstall=True)
    after = sysctl_snapshot()
    resources_after = host_resources()
    receipt = {
        "schema_version": 1,
        "service": "ORACLE",
        "software_version": VERSION,
        "package": installed["package"],
        "preinstall": installed["preinstall"],
        "source": {
            "rpm": str(main_rpm), "url": settings["source_url"],
            "sha256": MAIN_SHA256, "size_bytes": MAIN_SIZE,
        },
        "preinstall_source": {
            "rpm": str(preinstall_rpm), "url": settings["preinstall_url"],
            "sha256": PREINSTALL_SHA256, "size_bytes": PREINSTALL_SIZE,
        },
        "host": settings["server_host"],
        "installed_at": now(),
        "sysctl_before": before,
        "sysctl_after": after,
        "resources_after_install": resources_after,
    }
    write_installed_receipt(receipt)
    resource_fields = {
        "memory_total_bytes": resources_after["memory_total_bytes"],
        "memory_available_bytes": resources_after["memory_available_bytes"],
        "swap_total_bytes": resources_after["swap_total_bytes"],
        "shm_bytes": resources_after["shm_bytes"],
        "root_free_bytes": resources_after["root_free_bytes"],
        "opt_free_bytes": resources_after["opt_free_bytes"],
    }
    return {
        "installed": installed,
        "software_version": VERSION,
        "source_sha256": MAIN_SHA256,
        "preinstall_sha256": PREINSTALL_SHA256,
        "sysctl_before": before,
        "sysctl_after": after,
        "resources": resource_fields,
        "oracle_home": ORACLE_HOME,
        "oracle_sid": ORACLE_SID,
        "listener_started": False,
    }


def ensure_sysconfig_directory():
    if not Path(SYSCONFIG).parent.exists():
        raise ConfigurationError("The Oracle sysconfig directory is missing")
    if not Path(INIT_SCRIPT).is_file():
        raise ConfigurationError("The Oracle init script is missing")


def data_directory(settings):
    path = Path(settings["db_file_dest"])
    no_links(Path(ORACLE_BASE))
    no_links(path)
    account = pwd.getpwnam("oracle")
    if not Path(ORACLE_BASE).is_dir():
        raise ConfigurationError("The Oracle base directory is missing")
    if not path.exists():
        path.mkdir(mode=0o750, parents=True)
    if not path.is_dir():
        raise ConfigurationError("DBFILE_DEST is not a directory")
    if path.stat().st_uid != account.pw_uid:
        if not database_configured():
            os.chown(str(path), account.pw_uid, account.pw_gid)
        else:
            raise ConfigurationError("The existing Oracle data directory is not owned by oracle")
    os.chmod(str(path), 0o750)
    return path


def configure(settings):
    require_platform()
    require_host(settings)
    require_component(settings, {"server"})
    require_terms(settings)
    ensure_sysconfig_directory()
    installed_info(require_preinstall=True)
    state, configured = applied_state(settings, required=False)
    if not configured and read_installed_receipt() is None:
        raise ConfigurationError("The Oracle management pack installation receipt is missing")
    if not configured:
        if port_conflicts(settings["listener_port"]):
            raise CheckFailure({
                "stage": "configuration", "host": settings["server_host"],
                "configuration_error": "The Oracle listener port is already in use",
                "port": settings["listener_port"],
            })
        if Path(settings["db_file_dest"]).exists() and any(Path(settings["db_file_dest"]).iterdir()):
            raise ConfigurationError("The Oracle data directory already contains files before database creation")
        data_directory(settings)
    current = None
    try:
        current = Path(SYSCONFIG).read_text(encoding="utf-8")
    except OSError:
        current = None
    changed = current != settings["sysconfig_content"]
    owned_file(SYSCONFIG, settings["sysconfig_content"], user="root", mode=0o644)
    observation = {
        "config_sha256": hashlib.sha256(settings["sysconfig_content"].encode("utf-8")).hexdigest(),
        "config_changed": changed,
        "database_configured": configured,
        "listener_port": settings["listener_port"],
        "charset": settings["charset"],
        "db_file_dest": settings["db_file_dest"],
        "db_domain": settings["db_domain"],
        "database_created": bool(configured),
    }
    if state is not None:
        observation["applied_config_sha256"] = state.get("config_sha256")
    return observation


def init_script_environment():
    environment = os.environ.copy()
    environment["ORACLE_HOME"] = ORACLE_HOME
    environment["ORACLE_BASE"] = ORACLE_BASE
    environment["ORACLE_SID"] = ORACLE_SID
    environment["PATH"] = ORACLE_HOME + "/bin:" + environment.get(
        "PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin")
    return environment


def systemctl_action(action, timeout):
    systemctl = shutil.which("systemctl") or "/usr/bin/systemctl"
    completed = subprocess.run(
        [systemctl, action, "oracle-free-26ai.service"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        universal_newlines=True, timeout=timeout, check=False)
    write_log(Path(LOG_DIR) / ("%s.log" % action), sanitize_output(completed.stdout, None))
    return completed


def run_init(action, password=None, timeout=CONFIGURE_TIMEOUT):
    if not Path(INIT_SCRIPT).is_file():
        raise ConfigurationError("The Oracle init script is missing")
    environment = init_script_environment()
    arguments = [INIT_SCRIPT, action]
    environment.pop("ORACLE_PASSWORD", None)
    if action == "configure":
        arguments = [INIT_SCRIPT, "configure"]
    command = arguments
    completed = subprocess.run(
        command, input=(password + "\n" + password + "\n") if action == "configure" else None,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        universal_newlines=True, timeout=timeout, check=False, env=environment)
    write_log(CONFIGURE_LOG if action == "configure" else Path(LOG_DIR) / ("%s.log" % action),
              sanitize_output(completed.stdout, password))
    return completed


def ensure_database_created(settings, installed):
    state, configured = applied_state(settings, required=False)
    if configured:
        return True
    if read_installed_receipt() is None:
        raise ConfigurationError("The Oracle management pack installation receipt is missing")
    created = run_init("configure", password=settings["password"], timeout=CONFIGURE_TIMEOUT)
    if created.returncode != 0:
        if database_configured():
            write_state(state_for(settings, installed))
            raise CheckFailure({
                "stage": "configure", "host": settings["server_host"],
                "configuration_error": "Oracle configure returned a failure after creating FREE; the applied state was recorded, retry START and inspect " + str(CONFIGURE_LOG),
                "configure_exit_code": created.returncode,
            })
        raise CheckFailure({
            "stage": "configure", "host": settings["server_host"],
            "configuration_error": "Oracle database creation failed; inspect " + str(CONFIGURE_LOG),
            "configure_exit_code": created.returncode,
        })
    if not database_configured():
        raise CheckFailure({
            "stage": "configure", "host": settings["server_host"],
            "configuration_error": "Oracle configure returned success but /etc/oratab has no FREE database",
        })
    state = state_for(settings, installed)
    write_state(state)
    return True


def readiness(settings, facts, listener, expected_version=VERSION):
    errors = []
    instance = facts.get("instance") if facts.get("available") else None
    database = facts.get("database") if facts.get("available") else None
    pdbs = facts.get("pdbs", {}) if facts.get("available") else {}
    if not facts.get("available"):
        errors.append("database is not queryable")
    if not instance or instance.get("name") != ORACLE_SID or instance.get("status") != "OPEN":
        errors.append("instance FREE is not OPEN")
    banner = facts.get("banner") if facts.get("available") else None
    if not banner or expected_version not in banner:
        errors.append("Oracle version banner is not " + expected_version)
    if not database or database.get("name") != ORACLE_SID or database.get("open_mode") != "READ WRITE":
        errors.append("database FREE is not READ WRITE")
    if pdbs.get(PDB_NAME) != "READ WRITE":
        errors.append("pluggable database " + PDB_NAME + " is not READ WRITE")
    if not listener.get("available"):
        errors.append("listener status is unavailable")
    else:
        if settings["listener_port"] not in listener.get("ports", []):
            errors.append("listener does not report configured port %d" % settings["listener_port"])
        if listener.get("instances", {}).get(ORACLE_SID) != "READY":
            errors.append("listener does not report instance FREE READY")
        if PDB_NAME.lower() not in [name.lower() for name in listener.get("services", [])]:
            errors.append("listener does not report service " + PDB_NAME)
    return errors


def wait_ready(settings, timeout=READY_SECONDS):
    deadline = time.monotonic() + timeout
    last_facts = {"available": False}
    last_listener = {"available": False}
    last_errors = []
    while True:
        last_facts = sql_facts()
        last_listener = listener_facts()
        last_errors = readiness(settings, last_facts, last_listener)
        if not last_errors:
            return last_facts, last_listener
        if time.monotonic() >= deadline:
            raise CheckFailure({
                "stage": "start", "host": settings["server_host"],
                "configuration_error": "Oracle did not become ready: " + "; ".join(last_errors),
                "facts": facts_for_observation(last_facts),
                "listener": last_listener,
            })
        time.sleep(2)


def facts_for_observation(facts):
    if not facts.get("available"):
        return {"available": False}
    result = {
        "available": True,
        "instance": facts.get("instance"),
        "database": facts.get("database"),
        "version_banner": facts.get("banner"),
        "pdbs": facts.get("pdbs", {}),
        "charset": facts.get("charset"),
        "params": facts.get("params", {}),
        "datafile_count": len(facts.get("datafiles", [])),
    }
    return result


def enable_boot_unit():
    systemctl = shutil.which("systemctl") or "/usr/bin/systemctl"
    completed = subprocess.run(
        [systemctl, "enable", "oracle-free-26ai.service"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        universal_newlines=True, timeout=60, check=False)
    if completed.returncode != 0:
        raise RuntimeError("Could not enable the Oracle vendor systemd unit")


def start(settings):
    require_platform()
    require_host(settings)
    require_component(settings, {"server"})
    require_terms(settings)
    installed = installed_info(require_preinstall=True)
    ensure_sysconfig_directory()
    directory(STATE_DIR, "root", 0o700)
    no_links(LOCK_FILE)
    descriptor = os.open(str(LOCK_FILE), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        state, configured = applied_state(settings, required=False)
        if not configured:
            if port_conflicts(settings["listener_port"]):
                raise CheckFailure({
                    "stage": "start", "host": settings["server_host"],
                    "configuration_error": "The Oracle listener port is already in use",
                })
            ensure_database_created(settings, installed)
        elif not database_running() and port_conflicts(settings["listener_port"]):
            raise CheckFailure({
                "stage": "start", "host": settings["server_host"],
                "configuration_error": "The Oracle listener port is held by another process",
            })
        if not database_configured():
            raise CheckFailure({
                "stage": "start", "host": settings["server_host"],
                "configuration_error": "The Oracle database is not configured",
            })
        result_start = systemctl_action("start", timeout=START_TIMEOUT)
        if result_start.returncode != 0 and not database_running():
            raise CheckFailure({
                "stage": "start", "host": settings["server_host"],
                "configuration_error": "The Oracle init script could not start the database; inspect " + str(Path(LOG_DIR) / "start.log"),
                "start_exit_code": result_start.returncode,
            })
        if not listener_facts().get("available"):
            listener_start = run_oracle([LSNRCTL, "start", LISTENER_NAME], timeout=120)
            if listener_start.returncode != 0:
                raise CheckFailure({
                    "stage": "start", "host": settings["server_host"],
                    "configuration_error": "The Oracle instance is running but the listener could not be started",
                })
        facts, listener = wait_ready(settings)
        enable_boot_unit()
        return {
            "database_created": bool(not configured),
            "software_version": VERSION,
            "config_sha256": state.get("config_sha256") if state else oracle_config.identity_sha256(settings),
            "facts": facts_for_observation(facts),
            "listener": listener,
        }
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def stop(settings):
    require_platform()
    require_host(settings)
    require_component(settings, {"server"})
    installed_info(require_preinstall=False)
    if not Path(INIT_SCRIPT).is_file():
        raise ConfigurationError("The Oracle init script is missing")
    if not pmon_running():
        if listener_facts().get("available"):
            completed = run_oracle([LSNRCTL, "stop", LISTENER_NAME], timeout=120)
            if completed.returncode != 0 and listener_facts().get("available"):
                raise CheckFailure({
                    "stage": "stop", "host": settings["server_host"],
                    "configuration_error": "Oracle instance is stopped but the listener did not stop",
                })
        return {"stopped": True, "database_remains": True}
    completed = systemctl_action("stop", timeout=STOP_SECONDS)
    deadline = time.monotonic() + STOP_SECONDS
    while pmon_running() and time.monotonic() < deadline:
        time.sleep(2)
    if pmon_running():
        fallback = run_init("stop", timeout=STOP_SECONDS)
        deadline = time.monotonic() + STOP_SECONDS
        while pmon_running() and time.monotonic() < deadline:
            time.sleep(2)
        if pmon_running():
            raise CheckFailure({
                "stage": "stop", "host": settings["server_host"],
                "configuration_error": "Oracle PMON process is still running after stop",
                "stop_exit_code": fallback.returncode,
            })
    if listener_facts().get("available"):
        raise CheckFailure({
            "stage": "stop", "host": settings["server_host"],
            "configuration_error": "Oracle listener is still available after stop",
        })
    return {"stopped": True, "database_remains": True}


def status(settings):
    require_platform()
    require_host(settings)
    require_component(settings, {"server"})
    installed_info(require_preinstall=False)
    if not database_configured():
        raise CheckFailure({
            "stage": "status", "host": settings["server_host"],
            "configuration_error": "The Oracle database is not configured",
        })
    facts = sql_facts(timeout=30)
    listener = listener_facts(timeout=30)
    errors = readiness(settings, facts, listener)
    if errors:
        raise CheckFailure({
            "stage": "status", "host": settings["server_host"],
            "configuration_error": "Oracle is not running correctly: " + "; ".join(errors),
            "facts": facts_for_observation(facts), "listener": listener,
        })
    return {"running": True, "facts": facts_for_observation(facts), "listener": listener}


def validate_against_state(settings, state, facts, listener):
    errors = []
    applied = state.get("config", {})
    desired = oracle_config.initial_identity(settings)
    if applied != desired:
        errors.append("creation settings are not applied")
    if not oracle_config.password_matches(settings["password"], state.get("password")):
        errors.append("recorded database password differs from the protected configuration")
    params = facts.get("params", {})
    if params.get("db_domain", "").lower() != settings["db_domain"].lower():
        errors.append("DB_DOMAIN is not applied")
    if facts.get("charset") != settings["charset"]:
        errors.append("CHARSET is not applied")
    data_dir = settings["db_file_dest"].rstrip("/") + "/"
    datafiles = facts.get("datafiles", [])
    if not datafiles:
        errors.append("no database datafiles were reported")
    elif any(not path.startswith(data_dir) for path in datafiles):
        errors.append("a database datafile is outside DBFILE_DEST")
    port = settings["listener_port"]
    if port not in listener.get("ports", []):
        errors.append("listener port is not applied")
    return errors


def check(settings):
    require_platform()
    require_host(settings)
    require_component(settings, {"server", "check"})
    installed = installed_info(require_preinstall=True)
    state, configured = applied_state(settings, required=True)
    facts = sql_facts()
    listener = listener_facts()
    errors = readiness(settings, facts, listener, expected_version=VERSION)
    errors.extend(validate_against_state(settings, state, facts, listener))
    if errors:
        raise CheckFailure({
            "stage": "service_check", "host": settings["server_host"],
            "configuration_error": "Oracle service check failed: " + "; ".join(errors),
            "facts": facts_for_observation(facts), "listener": listener,
        })
    instance = facts.get("instance") or {}
    return {
        "service": "ORACLE",
        "host": settings["server_host"],
        "software_version": VERSION,
        "sid": instance.get("name"),
        "pdb": PDB_NAME,
        "listener_port": settings["listener_port"],
        "datafile_dest": settings["db_file_dest"],
        "sysconfig_sha256": hashlib.sha256(settings["sysconfig_content"].encode("utf-8")).hexdigest(),
        "applied_config_sha256": state.get("config_sha256"),
        "installed": installed,
        "facts": facts_for_observation(facts),
        "listener": listener,
        "configuration_applied": True,
        "database_configured": configured,
        "password_authentication_checked": False,
        "password_fingerprint_checked": True,
    }


def version(settings):
    require_platform()
    require_host(settings)
    require_component(settings, {"server", "check"})
    installed = installed_info(require_preinstall=True)
    database = None
    configured = database_configured()
    if configured:
        facts = sql_facts(timeout=60)
        if not facts.get("available") or not facts.get("instance"):
            raise CheckFailure({
                "stage": "version", "host": settings["server_host"],
                "configuration_error": "The Oracle database is configured but is not running; the running version cannot be verified",
            })
        database = {
            "version": facts.get("banner"),
            "instance_version": facts["instance"].get("version"),
            "status": facts["instance"].get("status"),
            "name": facts["instance"].get("name"),
        }
        if not facts.get("banner") or VERSION not in facts["banner"]:
            raise CheckFailure({
                "stage": "version", "host": settings["server_host"],
                "configuration_error": "The running Oracle version banner differs from " + VERSION,
            })
    return {
        "service": "ORACLE",
        "software_version": VERSION,
        "installed": installed,
        "database": database,
        "configured": configured,
        "oracle_home": ORACLE_HOME,
    }


def describe(error):
    if isinstance(error, CheckFailure):
        observation = dict(error.observation)
    else:
        observation = {"error_type": type(error).__name__}
        message = str(error).strip()
        if message:
            observation["configuration_error"] = message[:600]
    if "error_type" not in observation:
        observation["error_type"] = type(error).__name__
    if "configuration_error" not in observation:
        text = str(error).strip()
        if text:
            observation["configuration_error"] = text[:600]
        elif observation.get("stage"):
            observation["configuration_error"] = "ORACLE operation failed at stage " + str(observation["stage"])
        else:
            observation["configuration_error"] = "ORACLE operation failed"
    return observation


def execute(request):
    action = request["action"]
    parameters = request["parameters"]
    role = parameters.get("component")
    if role not in {"server", "check"}:
        raise ConfigurationError("Unknown ORACLE component role")
    settings = oracle_config.parse_parameters(parameters)
    if action == "check":
        return check(settings)
    if action == "version":
        return version(settings)
    if role != "server":
        raise ConfigurationError("Only the ORACLE_SERVER component can perform this action")
    if action == "install":
        return install(settings)
    if action == "configure":
        return configure(settings)
    if action == "start":
        return start(settings)
    if action == "stop":
        return stop(settings)
    if action == "status":
        return status(settings)
    raise ConfigurationError("Unsupported ORACLE action")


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

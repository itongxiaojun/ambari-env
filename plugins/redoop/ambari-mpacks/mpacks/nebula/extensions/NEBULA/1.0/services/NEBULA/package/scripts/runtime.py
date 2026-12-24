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

import errno
import fcntl
import grp
import hashlib
import json
import os
import platform
import pwd
import re
import resource
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

import nebula_console
import nebula_config as cfg
from managed_runtime import download, no_links, reload_units, result
from native_config import ConfigurationError
from nebula_archive import install_archive
from observations import atomic_json, unit_observation, validate_request
from verified_archive import digest_file, verify_install

NEBULA_USER = "nebula"
NEBULA_GROUP = "nebula"
INITIAL_ROOT_PASSWORD = "nebula"
HOME_SKELETON = {".bashrc", ".bash_profile", ".bash_logout", ".profile", ".cshrc", ".tcshrc"}


class Failure(Exception):
    def __init__(self, observation):
        self.observation = observation
        super(Failure, self).__init__(observation.get("configuration_error", "Nebula operation failed"))


def failure(stage, message, **details):
    value = {"stage": stage, "configuration_error": message}
    value.update(details)
    return Failure(value)


def safe(error):
    return str(error).strip()[:512]


def libc_version_info():
    """Return the running C library version without relying on Python's ELF parse.

    Python 3.6 on Rocky Linux 8 can report glibc 2.28 as 2.3.4 through
    platform.libc_ver(). Ask the C library directly, then ldd, and use
    platform.libc_ver() only as a last resort.
    """
    try:
        value = os.confstr("CS_GNU_LIBC_VERSION")
    except (AttributeError, OSError, ValueError):
        value = None
    if value:
        match = re.match(r"\s*glibc\s+([0-9]+(?:\.[0-9]+)+)\s*$", value)
        if match:
            return "glibc", match.group(1)
    try:
        output = subprocess.check_output(["ldd", "--version"], stderr=subprocess.STDOUT)
    except (OSError, subprocess.SubprocessError):
        output = b""
    if isinstance(output, bytes):
        output = output.decode("utf-8", "replace")
    match = (re.search(r"GNU libc\)\s*([0-9]+(?:\.[0-9]+)+)", output)
             or re.search(r"glibc\s+([0-9]+(?:\.[0-9]+)+)", output))
    if match:
        return "glibc", match.group(1)
    return platform.libc_ver()


def require_platform():
    if platform.system() != "Linux" or platform.machine() not in {"x86_64", "amd64"}:
        raise failure("platform", "NebulaGraph 3.8.0 requires Linux x86_64 with systemd")
    release = {}
    try:
        for line in Path("/etc/os-release").read_text(encoding="utf-8").splitlines():
            key, separator, raw = line.partition("=")
            if separator and key in {"ID", "VERSION_ID"}:
                release[key] = raw.strip().strip('"').strip("'")
    except OSError as error:
        raise failure("platform", "Cannot read the operating system identity: " + safe(error))
    if release.get("ID") != "rocky" or not release.get("VERSION_ID", "").startswith("8."):
        raise failure("platform", "NebulaGraph 3.8.0 is supported only on Rocky Linux 8")
    libc_name, libc_version = libc_version_info()
    parts = tuple(int(item) for item in re.findall(r"[0-9]+", libc_version)[:2])
    if libc_name != "glibc" or len(parts) < 2 or parts < (2, 28):
        raise failure("platform", "NebulaGraph 3.8.0 requires glibc 2.28 or newer")
    if not Path("/run/systemd/system").is_dir():
        raise failure("platform", "systemd is required to manage the NEBULA components")
    return {"os": "rocky", "version": release.get("VERSION_ID"), "architecture": "x86_64",
            "glibc": libc_version}


def require_resources():
    cpus = os.cpu_count() or 0
    if cpus < 2:
        raise failure("resources", "At least two CPU cores are required for NebulaGraph 3.8.0")
    memory = 0
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal:"):
                memory = int(line.split()[1]) * 1024
                break
    except (OSError, ValueError, IndexError) as error:
        raise failure("resources", "Cannot determine available memory: " + safe(error))
    if memory < 4 * 1024 ** 3:
        raise failure("resources", "At least 4 GiB of memory is required for NebulaGraph 3.8.0")
    free = {}
    for name in ("/opt", "/var/lib"):
        path = Path(name)
        while not path.exists() and path != path.parent:
            path = path.parent
        try:
            free[name] = shutil.disk_usage(str(path)).free
        except OSError as error:
            raise failure("resources", "Cannot determine free space for " + name + ": " + safe(error))
        if free[name] < 2 * 1024 ** 3:
            raise failure("resources", "At least 2 GiB of free space is required for " + name)
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if hard != resource.RLIM_INFINITY and hard < 65536:
        raise failure("resources", "The open-file hard limit must be at least 65536 for NebulaGraph 3.8.0")
    return {"cpu": cpus, "memory_bytes": memory, "free_bytes": free,
            "nofile_soft": soft, "nofile_hard": hard}


def require_environment():
    return {"platform": require_platform(), "resources": require_resources()}


def foreign_installation():
    if Path("/usr/local/nebula").exists():
        raise failure("ownership", "Foreign NebulaGraph installation found at /usr/local/nebula; refusing to manage it")
    for name in ("nebula.service", "nebula-metad.service", "nebula-graphd.service",
                 "nebula-storaged.service", "nebula-storaged-listener.service"):
        for directory in ("/etc/systemd/system", "/usr/lib/systemd/system"):
            if (Path(directory) / name).exists():
                raise failure("ownership", "Foreign NebulaGraph systemd unit found: " + directory + "/" + name)
    names = set(cfg.BINARIES.values())
    foreign = []
    try:
        entries = list(Path("/proc").iterdir())
    except OSError:
        entries = []
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            comm = (entry / "comm").read_text(encoding="utf-8").strip()
            if comm not in names:
                continue
            executable = os.readlink(str(entry / "exe"))
            executable = executable[:-len(" (deleted)")] if executable.endswith(" (deleted)") else executable
            if not executable.startswith(str(cfg.HOME) + os.sep):
                foreign.append({"pid": int(entry.name), "process": comm, "executable": executable})
        except (OSError, ValueError):
            continue
    if foreign:
        raise failure("ownership", "Foreign NebulaGraph process is running; refusing to take it over",
                      foreign_processes=foreign)
    return {"checked_processes": len(entries), "foreign_processes": []}


def process_comm(pid):
    """Return the kernel thread name for a PID."""
    return (Path("/proc") / str(pid) / "comm").read_text(encoding="utf-8").strip()


def clear_stale_pidfile(role):
    """Remove a PID file that does not belong to this role's Nebula binary.

    On an unclean host restart a recorded PID can be reused by an unrelated
    process owned by another user. Nebula's ProcessUtils::isPidAvailable() then
    gets EPERM from kill(pid, 0) and refuses to start ("already existed but
    denied to access"). The PID file belongs to this component only while
    /proc/<pid>/comm is the role binary; keep it in that case and remove it
    when the PID is gone or belongs to another process.
    """
    path = cfg.RUN_DIR / ("nebula-" + role + ".pid")
    try:
        no_links(path)
        content = path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return False
    match = re.match(r"\s*(\d+)", content)
    if not match:
        return False
    try:
        comm = process_comm(int(match.group(1)))
    except FileNotFoundError:
        comm = None
    except OSError:
        return False
    if comm == cfg.BINARIES[role]:
        return False
    try:
        path.unlink()
    except OSError:
        return False
    return True


def secure_dir(path, owner, group, mode):
    path = Path(path)
    no_links(path)
    path.mkdir(parents=True, exist_ok=True, mode=mode)
    os.chown(str(path), pwd.getpwnam(owner).pw_uid, grp.getgrnam(group).gr_gid)
    os.chmod(str(path), mode)
    return path


def secure_write(path, content, owner, group, mode):
    path = Path(path)
    no_links(path)
    account = pwd.getpwnam(owner)
    gid = grp.getgrnam(group).gr_gid
    descriptor, temporary = tempfile.mkstemp(prefix=".ambari-", dir=str(path.parent))
    try:
        with os.fdopen(descriptor, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            os.fchown(stream.fileno(), account.pw_uid, gid)
            stream.write(content.encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, str(path))
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def ownership(create=False):
    root, marker = cfg.DATA_ROOT, cfg.OWNED_MARKER
    try:
        no_links(root)
    except ValueError as error:
        raise failure("ownership", str(error))
    if root.exists():
        if marker.is_file():
            try:
                no_links(marker)
                value = json.loads(marker.read_text(encoding="utf-8"))
            except (OSError, ValueError) as error:
                raise failure("ownership", "Invalid NebulaGraph ownership marker: " + safe(error))
            expected = {"schema_version": 1, "service": "NEBULA", "package": "nebula",
                        "software": "NebulaGraph", "software_version": cfg.VERSION}
            if any(type(value.get(key)) is not type(item) or value.get(key) != item
                   for key, item in expected.items()):
                raise failure("ownership", "NebulaGraph data directory belongs to a different or foreign installation")
            return value
        entries = {item.name for item in root.iterdir()}
        if entries - HOME_SKELETON:
            raise failure("ownership", "Unowned non-empty NebulaGraph data directory at " + str(root))
    if not create:
        raise failure("ownership", "NebulaGraph data directory is not owned by this package; run install first")
    secure_dir(root, NEBULA_USER, NEBULA_GROUP, 0o750)
    value = {"schema_version": 1, "service": "NEBULA", "package": "nebula",
             "software": "NebulaGraph", "software_version": cfg.VERSION}
    secure_write(marker, json.dumps(value, sort_keys=True) + "\n", "root", "root", 0o600)
    return value


def prepare_directories():
    secure_dir(cfg.CONF_ROOT, "root", "root", 0o755)
    secure_dir(cfg.CONF_DIR, "root", NEBULA_GROUP, 0o750)
    secure_dir(cfg.DATA_ROOT, NEBULA_USER, NEBULA_GROUP, 0o750)
    secure_dir(cfg.STATE_DIR, "root", "root", 0o750)
    secure_dir(cfg.LOG_DIR, NEBULA_USER, NEBULA_GROUP, 0o750)
    secure_dir(cfg.RUN_DIR, NEBULA_USER, NEBULA_GROUP, 0o750)
    secure_dir(cfg.UDF_DIR, NEBULA_USER, NEBULA_GROUP, 0o750)
    for path in cfg.DATA_DIRS.values():
        secure_dir(path, NEBULA_USER, NEBULA_GROUP, 0o750)


def installed():
    try:
        value = verify_install(cfg.HOME, "nebula", cfg.VERSION, cfg.TAR_SHA512, cfg.TAR_REQUIRED)
    except Exception as error:
        raise failure("software", "NebulaGraph 3.8.0 installation is missing or has a different receipt: " + safe(error))
    return value


def installed_console():
    no_links(cfg.CONSOLE)
    if not cfg.CONSOLE.is_file():
        raise failure("software", "nebula-console 3.8.0 is not installed at " + str(cfg.CONSOLE))
    digest = digest_file(cfg.CONSOLE, "sha256")
    if digest != cfg.CONSOLE_SHA256:
        raise failure("software", "nebula-console differs from its pinned SHA-256")
    return {"path": str(cfg.CONSOLE), "sha256": digest}


def install_tar(value):
    if cfg.HOME.exists() and not cfg.RECEIPT.is_file():
        raise failure("software", "Foreign or incomplete NebulaGraph installation at " + str(cfg.HOME))
    try:
        observed = install_archive(
            "nebula", cfg.VERSION, value["source_url"], cfg.TAR_SHA512, cfg.TAR_PREFIX,
            cfg.TAR_REQUIRED, maximum_archive=512 * 1024 ** 2,
            maximum_expanded=2 * 1024 ** 3)
    except Exception as error:
        raise failure("software", "NebulaGraph 3.8.0 archive installation failed: " + safe(error))
    return observed


def install_console(value):
    no_links(cfg.CONSOLE)
    if cfg.CONSOLE.exists():
        digest = digest_file(cfg.CONSOLE, "sha256")
        if digest != cfg.CONSOLE_SHA256:
            raise failure("software", "An existing nebula-console at " + str(cfg.CONSOLE) +
                          " differs from the pinned binary")
    else:
        lock = cfg.HOME / ".console.lock"
        descriptor = os.open(str(lock), os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            if cfg.CONSOLE.exists():
                digest = digest_file(cfg.CONSOLE, "sha256")
                if digest != cfg.CONSOLE_SHA256:
                    raise failure("software", "An existing nebula-console differs from the pinned binary")
            else:
                with tempfile.TemporaryDirectory(prefix=".console-", dir=str(cfg.HOME)) as work:
                    target = Path(work) / "nebula-console"
                    try:
                        download(value["console_url"], target, cfg.CONSOLE_SHA256,
                                 algorithm="sha256", maximum=64 * 1024 * 1024)
                    except Exception as error:
                        raise failure("software", "nebula-console 3.8.0 download failed: " + safe(error))
                    if digest_file(target, "sha512") != cfg.CONSOLE_SHA512:
                        raise failure("software", "nebula-console differs from its pinned SHA-512")
                    os.chmod(str(target), 0o755)
                    account = pwd.getpwnam("root")
                    os.chown(str(target), account.pw_uid, account.pw_gid)
                    no_links(cfg.CONSOLE)
                    os.replace(str(target), str(cfg.CONSOLE))
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)
    observation = installed_console()
    observation["version"] = console_version()
    return observation


def console_version():
    completed = subprocess.run(
        [str(cfg.CONSOLE), "-v"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        universal_newlines=True, timeout=30, check=False)
    first = (completed.stdout or "").strip().splitlines()[0] if (completed.stdout or "").strip() else ""
    if completed.returncode != 0 or not first.startswith("nebula-console version"):
        raise failure("version", "nebula-console failed to report its version")
    return first


def binary_version(role):
    binary = cfg.HOME / "bin" / cfg.BINARIES[role]
    no_links(binary)
    if not binary.is_file():
        raise failure("version", "NebulaGraph " + role + " binary is missing at " + str(binary))
    completed = subprocess.run(
        [str(binary), "--version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        universal_newlines=True, timeout=30, check=False)
    first = (completed.stdout or "").strip().splitlines()[0] if (completed.stdout or "").strip() else ""
    match = re.fullmatch(
        r"nebula-(metad|storaged|graphd) version 3\.8\.0, Git: ([0-9a-f]+), Build Time: (.*)", first)
    if (completed.returncode != 0 or not match or match.group(1) != role
            or match.group(2) != cfg.BINARY_GIT):
        raise failure("version", "NebulaGraph " + role + " binary does not report the pinned 3.8.0 build")
    return {"version": cfg.VERSION, "git": match.group(2), "role": role}


def install(value):
    environment = require_environment()
    foreign_installation()
    ownership(create=True)
    prepare_directories()
    try:
        pwd.getpwnam(NEBULA_USER)
    except KeyError:
        raise failure("install", "The NEBULA service user has not been created")
    software = install_tar(value)
    console = install_console(value)
    versions = {role: binary_version(role) for role in cfg.ROLES}
    return {"component": cfg.COMPONENTS.get(value["role"], value["role"]),
            "hostname": value["hostname"], "software": software, "console": console,
            "versions": versions, "environment": environment}


def read_marker():
    marker = cfg.APPLIED_MARKER
    try:
        no_links(marker)
        if not marker.is_file():
            return None
        value = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if (not isinstance(value, dict) or type(value.get("schema_version")) is not int
            or value["schema_version"] != 1
            or not isinstance(value.get("applied_sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", value["applied_sha256"])):
        return None
    return value


def configuration_applied(value):
    marker = read_marker()
    return bool(marker and marker["applied_sha256"] == value["applied_sha256"])


def write_marker(value):
    marker = {
        "schema_version": 1,
        "service": "NEBULA",
        "software_version": cfg.VERSION,
        "configuration_sha256": value["configuration_sha256"],
        "applied_sha256": value["applied_sha256"],
    }
    secure_write(cfg.APPLIED_MARKER, json.dumps(marker, sort_keys=True) + "\n", "root", "root", 0o600)


def read_password():
    try:
        no_links(cfg.PASSWORD_FILE)
        if not cfg.PASSWORD_FILE.is_file():
            return None
        value = cfg.PASSWORD_FILE.read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return None
    return value or None


def write_password(value):
    secure_write(cfg.PASSWORD_FILE, value + "\n", "root", "root", 0o600)


def expected_unit(role):
    lines = [
        "[Unit]",
        "Description=Ambari managed NEBULA " + cfg.COMPONENTS[role],
        "After=network-online.target",
        "Wants=network-online.target",
        "",
        "[Service]",
        "Type=simple",
        "User=" + NEBULA_USER,
        "Group=" + NEBULA_GROUP,
        "WorkingDirectory=" + str(cfg.HOME),
        "LimitNOFILE=65536",
        "ExecStart=" + str(cfg.HOME / "bin" / cfg.BINARIES[role]) +
        " --flagfile " + str(cfg.CONF_DIR / cfg.ROLE_FILES[role]),
        "Restart=no",
        "TimeoutStopSec=120",
        "KillMode=control-group",
        "SuccessExitStatus=143",
        "UMask=0027",
        "",
        "[Install]",
        "WantedBy=multi-user.target",
        "",
    ]
    return "\n".join(lines)


def configure(parameters, value):
    role = value["role"]
    if role not in cfg.ROLES:
        raise failure("configure", "A service check host cannot configure a NebulaGraph component")
    require_platform()
    ownership(create=False)
    installed()
    installed_console()
    foreign_installation()
    prepare_directories()
    target = cfg.CONF_DIR / cfg.ROLE_FILES[role]
    content = value["configs"][role][value["hostname"]]
    previous = None
    if target.exists():
        no_links(target)
        previous = target.read_text(encoding="utf-8")
    if previous != content:
        if previous is not None:
            secure_write(Path(str(target) + ".ambari-before"), previous,
                         "root", NEBULA_GROUP, 0o640)
        secure_write(target, content, "root", NEBULA_GROUP, 0o640)
    else:
        os.chown(str(target), 0, grp.getgrnam(NEBULA_GROUP).gr_gid)
        os.chmod(str(target), 0o640)
    unit_path = Path("/etc/systemd/system") / cfg.UNITS[role]
    secure_write(unit_path, expected_unit(role), "root", "root", 0o644)
    try:
        reload_units()
    except Exception as error:
        raise failure("configure", "systemd unit reload failed: " + safe(error))
    return {"role": role, "component": cfg.COMPONENTS[role], "hostname": value["hostname"],
            "config_path": str(target), "unit": cfg.UNITS[role], "ports": value["ports"],
            "configuration_sha256": value["configuration_sha256"],
            "configuration_applied": configuration_applied(value)}


def tcp_ready(host, port):
    try:
        connection = socket.create_connection((host, port), timeout=2)
    except OSError:
        return False
    try:
        connection.close()
    except OSError:
        pass
    return True


def wait_tcp(host, port, timeout=60, stage="start"):
    deadline = time.monotonic() + timeout
    while time.monotonic() <= deadline:
        if tcp_ready(host, port):
            return True
        time.sleep(1)
    raise failure(stage, "NebulaGraph listener did not become ready on %s:%d" % (host, port),
                  host=host, port=port)


def port_free(host, number):
    try:
        infos = socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_STREAM)
    except OSError as error:
        raise failure("port", "Cannot resolve host %s: %s" % (host, safe(error)), host=host)
    if not infos:
        raise failure("port", "Cannot resolve host " + host, host=host)
    address = infos[0][4][0]
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((address, number))
        return True
    except OSError as error:
        if error.errno in {errno.EADDRINUSE, errno.EACCES}:
            return False
        raise failure("port", "Cannot test TCP port %d on %s: %s" % (number, host, safe(error)),
                      host=host, port=number)
    finally:
        sock.close()


def wait_ports_free(host, numbers, timeout=30):
    deadline = time.monotonic() + timeout
    blocked = []
    while time.monotonic() <= deadline:
        blocked = [number for number in sorted(numbers) if not port_free(host, number)]
        if not blocked:
            return True
        time.sleep(1)
    raise failure("port", "TCP port(s) already in use on %s: %s" %
                  (host, ",".join(str(item) for item in blocked)), host=host, ports=blocked)


def flags_at(host, port):
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    request = urllib.request.Request("http://%s:%d/flags" % (host, port),
                                     headers={"Accept": "text/plain"})
    try:
        with opener.open(request, timeout=15) as response:
            payload = response.read(4 * 1024 * 1024 + 1)
            if response.getcode() != 200 or len(payload) > 4 * 1024 * 1024:
                raise ValueError("invalid response")
    except Exception as error:
        raise failure("flags", "NebulaGraph runtime flags are unavailable on %s:%d: %s" %
                      (host, port, type(error).__name__), host=host, port=port)
    values = {}
    for line in payload.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("--"):
            line = line[2:]
        if "=" not in line:
            raise failure("flags", "Invalid runtime flag line on %s:%d" % (host, port),
                          host=host, port=port)
        name, value = line.split("=", 1)
        values[name.strip()] = value.strip()
    return values


def verify_flags(value, role, host, stage="flags"):
    # Compare the topology, path, listener and authentication flags managed by
    # basic settings.  Other flags can be resolved or normalized by the running
    # process (for example 0 thread counts become the CPU-derived value), so the
    # applied marker and local file comparison cover those saved values.
    expected = cfg.managed_flags(role, host, value["ports"], value["topology"])
    actual = flags_at(host, value["ports"][role + "_http_port"])
    for name in sorted(expected):
        if name not in actual:
            raise failure(stage, "Runtime configuration lacks %s/%s on %s; restart the component" %
                          (role, name, host), host=host, role=role, flag=name)
        if not cfg.flags_equal(expected[name], actual[name]):
            raise failure(stage, "Runtime flag %s/%s on %s differs from the saved configuration" %
                          (role, name, host), host=host, role=role, flag=name)
    return len(expected)


def wait_flags(value, role, host, timeout=120):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() <= deadline:
        try:
            verify_flags(value, role, host)
            return True
        except Failure as error:
            last = error
            time.sleep(1)
    if last is not None:
        raise failure("start", last.observation.get("configuration_error", "Native configuration is not applied"),
                      host=host, role=role)
    raise failure("start", "NebulaGraph native configuration did not become active on " + host,
                  host=host, role=role)


def console_run(host, port, statements, password, timeout=60, stage="console", redact=()):
    try:
        return nebula_console.run(host, port, statements, password, timeout=timeout,
                                  executable=str(cfg.CONSOLE), redact=redact)
    except nebula_console.ConsoleError as error:
        messages = {
            "authentication": "NebulaGraph authentication failed on graphd %s:%d" % (host, port),
            "connection": "NebulaGraph console could not connect to graphd %s:%d" % (host, port),
            "query": "NebulaGraph query failed on graphd %s:%d" % (host, port),
            "timeout": "NebulaGraph console timed out on graphd %s:%d" % (host, port),
            "oversized-output": "NebulaGraph console returned an oversized result on graphd %s:%d" % (host, port),
            "console": "NebulaGraph console exited with status %s on graphd %s:%d" %
                       (error.exit_code, host, port),
        }
        observation = {"stage": stage, "host": host, "port": port, "component": "NEBULA_GRAPHD",
                       "kind": error.kind, "configuration_error": messages.get(
                           error.kind, "NebulaGraph console failed on graphd %s:%d" % (host, port))}
        if error.error_code is not None:
            observation["error_code"] = error.error_code
        if error.exit_code is not None:
            observation["exit_code"] = error.exit_code
        raise Failure(observation)


def console_works(host, port, password):
    try:
        console_run(host, port, "SHOW USERS;", password, timeout=30, stage="authentication")
        return True
    except Failure as error:
        if error.observation.get("kind") == "authentication":
            return False
        raise


def ensure_root_password(value):
    host, port = value["hostname"], value["ports"]["graphd_port"]
    configured = value["password"]
    candidates = []
    for item in (read_password(), configured, INITIAL_ROOT_PASSWORD):
        if item and item not in candidates:
            candidates.append(item)
    for candidate in candidates:
        if not console_works(host, port, candidate):
            continue
        if candidate == configured:
            write_password(configured)
            return
        statement = "ALTER USER root WITH PASSWORD '%s';\n" % configured
        try:
            console_run(host, port, statement, candidate, timeout=60,
                        stage="authentication", redact=(candidate, configured))
        except Failure:
            if console_works(host, port, configured):
                write_password(configured)
                return
            continue
        if console_works(host, port, configured):
            write_password(configured)
            return
    raise failure("authentication", "NebulaGraph root authentication could not be established on graphd %s:%d" %
                  (host, port), host=host, port=port, kind="authentication")


def query_any(value, statements, timeout=60, stage="query", prefer=None):
    targets = []
    if prefer:
        targets.append(prefer)
    for host in value["topology"]["graphd"]:
        if host not in targets:
            targets.append(host)
    last = None
    for host in targets:
        try:
            return console_run(host, value["ports"]["graphd_port"], statements,
                               value["password"], timeout=timeout, stage=stage)
        except Failure as error:
            last = error
            if error.observation.get("kind") in {"connection", "timeout", "console"}:
                continue
            raise
    if last is not None:
        raise last
    raise failure(stage, "No NEBULA_GRAPHD host is reachable")


def storage_hosts(value, prefer=None):
    text = query_any(value, "SHOW HOSTS STORAGE;", timeout=60, stage="registration", prefer=prefer)
    return [item["host"] for item in nebula_console.hosts(text)]


def ensure_storaged_registered(value, prefer=None, only=None):
    wanted = [only] if only else list(value["topology"]["storaged"])
    added = []
    last_error = None
    deadline = time.monotonic() + 120
    while time.monotonic() <= deadline:
        try:
            observed = set(storage_hosts(value, prefer=prefer))
        except Failure as error:
            last_error = error
            if error.observation.get("kind") == "authentication":
                raise
            time.sleep(2)
            continue
        missing = [host for host in wanted if host not in observed]
        if not missing:
            return {"registered": sorted(observed), "added": added}
        for host in missing:
            statement = 'ADD HOSTS "%s":%d;\n' % (host, value["ports"]["storaged_port"])
            try:
                query_any(value, statement, timeout=60, stage="registration", prefer=prefer)
                added.append(host)
            except Failure as error:
                last_error = error
                if error.observation.get("kind") == "authentication":
                    raise
            time.sleep(1)
    if last_error is not None:
        raise last_error
    raise failure("registration", "NebulaGraph storage hosts could not be registered: " + ",".join(wanted),
                  hosts=wanted)


def wait_meta_online(value, target, timeout=120):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() <= deadline:
        try:
            text = console_run(target, value["ports"]["graphd_port"], "SHOW HOSTS META;",
                               value["password"], timeout=60, stage="check")
            verify_role(value, "metad", text, "check")
            leader = console_run(target, value["ports"]["graphd_port"], "SHOW META LEADER;",
                                 value["password"], timeout=60, stage="check")
            verify_leader(value, leader)
            return
        except Failure as error:
            last = error
            if error.observation.get("kind") == "authentication":
                raise
            time.sleep(2)
    if last is not None:
        raise last
    raise failure("check", "NebulaGraph Meta quorum did not become ready")


def wait_storage_online(value, host, timeout=120):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() <= deadline:
        try:
            text = query_any(value, "SHOW HOSTS STORAGE;", timeout=60, stage="check")
            rows = {item["host"]: item for item in nebula_console.hosts(text)}
            row = rows.get(host)
            if row and row["status"] == "ONLINE" and row["version"] == cfg.VERSION:
                return row
            last = failure("check", "NebulaGraph storage host is not online: " + host, host=host)
        except Failure as error:
            last = error
            if error.observation.get("kind") == "authentication":
                raise
        time.sleep(2)
    if last is not None:
        raise last
    raise failure("check", "NebulaGraph storage host did not become online: " + host, host=host)


def wait_graphd_online(value, host, timeout=120):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() <= deadline:
        try:
            text = console_run(host, value["ports"]["graphd_port"], "SHOW HOSTS GRAPH;",
                               value["password"], timeout=60, stage="check")
            rows = {item["host"]: item for item in nebula_console.hosts(text)}
            row = rows.get(host)
            if row and row["status"] == "ONLINE" and row["version"] == cfg.VERSION:
                return row
            last = failure("check", "NebulaGraph graph host is not online: " + host, host=host)
        except Failure as error:
            last = error
            if error.observation.get("kind") == "authentication":
                raise
        time.sleep(2)
    if last is not None:
        raise last
    raise failure("check", "NebulaGraph graph host did not become online: " + host, host=host)


def verify_role(value, role, text, stage):
    expected = value["topology"][role]
    port = str(value["ports"][role + "_port"])
    label = {"metad": "META", "storaged": "STORAGE", "graphd": "GRAPH"}[role]
    rows = nebula_console.hosts(text)
    observed = {item["host"] for item in rows}
    missing = sorted(set(expected) - observed)
    unexpected = sorted(observed - set(expected))
    if missing:
        raise failure(stage, "NebulaGraph " + label + " report lacks assigned host(s): " + ",".join(missing),
                      role=role, missing=missing, host=",".join(missing))
    if unexpected:
        raise failure(stage, "NebulaGraph " + label + " report has unassigned host(s): " + ",".join(unexpected),
                      role=role, unexpected=unexpected, host=",".join(unexpected))
    for row in rows:
        if row["port"] != port:
            raise failure(stage, "NebulaGraph " + label + " host %s reports port %s instead of %s" %
                          (row["host"], row["port"], port), role=role, host=row["host"], port=row["port"])
        if row["status"] != "ONLINE":
            raise failure(stage, "NebulaGraph " + label + " host %s is %s, not ONLINE" %
                          (row["host"], row["status"]), role=role, host=row["host"])
        if row["version"] != cfg.VERSION:
            raise failure(stage, "NebulaGraph " + label + " host %s reports version %s instead of %s" %
                          (row["host"], row["version"], cfg.VERSION), role=role, host=row["host"])
        if row["role"] and row["role"] != label:
            raise failure(stage, "NebulaGraph host %s reports role %s instead of %s" %
                          (row["host"], row["role"], label), role=role, host=row["host"])
    return rows


def verify_leader(value, text):
    leader = nebula_console.meta_leader(text)
    expected = {"%s:%d" % (host, value["ports"]["metad_port"]) for host in value["topology"]["metad"]}
    if leader not in expected:
        raise failure("check", "NebulaGraph Meta leader is missing or is not an assigned Meta host",
                      leader=leader or "")
    return leader


def service_check_environment(value):
    verified = 0
    for role in cfg.ROLES:
        for host in value["topology"][role]:
            try:
                verified += verify_flags(value, role, host)
            except Failure as error:
                raise failure("check", error.observation.get("configuration_error", "runtime configuration differs"),
                              role=role, host=host)
    return verified


def check_space(value, graphd_host, execution_id):
    token = re.sub(r"[^0-9a-f]", "", str(execution_id).lower())[:16]
    if len(token) != 16:
        token = hashlib.sha256(str(execution_id).encode("utf-8")).hexdigest()[:16]
    space = "ambari_mpack_" + token
    tag = "ambari_check"
    vertex = "ambari_vertex_" + token
    expected = "ambari_value_" + token
    port = value["ports"]["graphd_port"]
    primary = None
    try:
        create = ("CREATE SPACE IF NOT EXISTS %s "
                  "(partition_num=1, replica_factor=1, vid_type=FIXED_STRING(32));\n" % space)
        console_run(graphd_host, port, create, value["password"], timeout=60, stage="check")
        deadline = time.monotonic() + 120
        while time.monotonic() <= deadline:
            script = (
                "USE %s;\n"
                "CREATE TAG IF NOT EXISTS %s (name string);\n"
                "INSERT VERTEX IF NOT EXISTS %s(name) VALUES \"%s\": (\"%s\");\n"
                "FETCH PROP ON %s \"%s\" YIELD properties(vertex).name;\n"
            ) % (space, tag, tag, vertex, expected, tag, vertex)
            try:
                text = console_run(graphd_host, port, script, value["password"],
                                   timeout=60, stage="check")
                if nebula_console.contains(text, expected):
                    break
            except Failure as error:
                if error.observation.get("kind") == "authentication":
                    raise
            time.sleep(2)
        else:
            raise failure("check", "NebulaGraph service check space did not become ready on %s:%d" %
                          (graphd_host, port), host=graphd_host, port=port, space=space)
    except Failure as error:
        primary = error
    except Exception as error:
        primary = failure("check", "NebulaGraph service check space failed: " + safe(error),
                          host=graphd_host, port=port, space=space)
    finally:
        try:
            console_run(graphd_host, port, "DROP SPACE IF EXISTS %s;\n" % space,
                        value["password"], timeout=60, stage="cleanup")
        except Failure as error:
            if primary is None:
                primary = failure("cleanup", "NebulaGraph service check space could not be removed: " +
                                  error.observation.get("configuration_error", "cleanup failed"),
                                  host=graphd_host, port=port, space=space)
            else:
                primary.observation["cleanup_error"] = error.observation.get("configuration_error")
    if primary is not None:
        if "space" not in primary.observation:
            primary.observation["space"] = space
        raise primary
    return {"space": space, "cleanup": True, "vertex": vertex}


def verify_local(value, host, local):
    for role in local:
        target = cfg.CONF_DIR / cfg.ROLE_FILES[role]
        if not target.is_file():
            raise failure("check", "Local configuration for %s is missing on %s" % (role, host),
                          role=role, host=host)
        if target.read_text(encoding="utf-8") != value["configs"][role][host]:
            raise failure("check", "Local configuration for %s on %s differs from the saved configuration" %
                          (role, host), role=role, host=host)
        unit_file = Path("/etc/systemd/system") / cfg.UNITS[role]
        if not unit_file.is_file() or unit_file.read_text(encoding="utf-8") != expected_unit(role):
            raise failure("check", "Local systemd unit for %s on %s differs from the definition" %
                          (role, host), role=role, host=host)
        try:
            observed = unit_observation(cfg.UNITS[role], None)
        except Exception as error:
            raise failure("check", "Cannot observe the %s systemd unit on %s: %s" %
                          (role, host, safe(error)), role=role, host=host)
        if observed.get("active_state") != "active":
            raise failure("check", "Local NEBULA systemd unit for %s on %s is not active" %
                          (role, host), role=role, host=host)


def service_check(value, request):
    require_platform()
    ownership(create=False)
    installed()
    installed_console()
    foreign_installation()
    host = value["hostname"]
    local = cfg.local_roles(host, value["topology"])
    if not local:
        raise failure("check", "The service check host %s has no assigned NEBULA component" % host)
    verify_local(value, host, local)
    if not configuration_applied(value):
        raise failure("check", "NebulaGraph has saved configuration that has not been applied on %s; "
                      "restart the changed components" % host, host=host)
    flags_verified = service_check_environment(value)
    graphd = value["topology"]["graphd"]
    for item in graphd:
        text = console_run(item, value["ports"]["graphd_port"], "SHOW HOSTS GRAPH;",
                           value["password"], timeout=60, stage="check")
        verify_role(value, "graphd", text, "check")
    first = graphd[0]
    meta_text = console_run(first, value["ports"]["graphd_port"], "SHOW HOSTS META;",
                            value["password"], timeout=60, stage="check")
    verify_role(value, "metad", meta_text, "check")
    storage_text = console_run(first, value["ports"]["graphd_port"], "SHOW HOSTS STORAGE;",
                               value["password"], timeout=60, stage="check")
    verify_role(value, "storaged", storage_text, "check")
    leader_text = console_run(first, value["ports"]["graphd_port"], "SHOW META LEADER;",
                              value["password"], timeout=60, stage="check")
    leader = verify_leader(value, leader_text)
    space = check_space(value, first, request["execution_id"])
    return {"hostname": host, "local_roles": local, "metad": value["topology"]["metad"],
            "storaged": value["topology"]["storaged"], "graphd": graphd,
            "meta_leader": leader, "space": space["space"], "cleanup": space["cleanup"],
            "configuration_sha256": value["configuration_sha256"],
            "versions": {role: cfg.VERSION for role in cfg.ROLES},
            "flags_verified": flags_verified}


def health(role, value):
    host = value["hostname"]
    observed = unit_observation(cfg.UNITS[role], None)
    if observed.get("active_state") != "active":
        return False
    if not tcp_ready(host, value["ports"][role + "_port"]):
        return False
    try:
        verify_flags(value, role, host)
    except Failure:
        return False
    if role == "graphd":
        try:
            return console_works(host, value["ports"]["graphd_port"], value["password"])
        except Failure:
            return False
    return True


def start(parameters, value):
    role = value["role"]
    if role not in cfg.ROLES:
        raise failure("start", "Only a NEBULA component can be started")
    host = value["hostname"]
    require_platform()
    ownership(create=False)
    installed()
    installed_console()
    foreign_installation()
    try:
        current = unit_observation(cfg.UNITS[role], None)
    except Exception as error:
        raise failure("start", "Cannot observe the %s systemd unit on %s: %s" %
                      (role, host, safe(error)), role=role, host=host)
    if current.get("active_state") == "active":
        if configuration_applied(value) and health(role, value):
            return {"role": role, "component": cfg.COMPONENTS[role], "hostname": host,
                    "systemd": current, "configuration_applied": True, "idempotent": True}
        unit_observation(cfg.UNITS[role], "stop")
        time.sleep(1)
    groups = cfg.port_groups(value["ports"], value["topology"])
    wait_ports_free(host, groups[role], timeout=30)
    if role == "graphd":
        meta_deadline = time.monotonic() + 60
        while True:
            pending = [(item, value["ports"]["metad_port"]) for item in value["topology"]["metad"]
                       if not tcp_ready(item, value["ports"]["metad_port"])]
            if not pending:
                break
            if time.monotonic() >= meta_deadline:
                item, port = pending[0]
                raise failure("start", "NebulaGraph Meta listener is not reachable at %s:%d" %
                              (item, port), host=item, port=port)
            time.sleep(1)
    if role == "storaged":
        ensure_storaged_registered(value, only=host)
    clear_stale_pidfile(role)
    try:
        observed = unit_observation(cfg.UNITS[role], "start")
    except Exception as error:
        raise failure("start", "The %s systemd unit failed to start on %s: %s" %
                      (role, host, safe(error)), role=role, host=host)
    try:
        wait_flags(value, role, host)
        wait_tcp(host, value["ports"][role + "_port"])
    except Failure:
        raise
    if role == "graphd":
        deadline = time.monotonic() + 60
        while True:
            try:
                ensure_root_password(value)
                break
            except Failure as error:
                if (error.observation.get("kind") in {"connection", "timeout", "console",
                                                       "query", "authentication"}
                        and time.monotonic() < deadline):
                    time.sleep(2)
                    continue
                raise
        wait_meta_online(value, host)
        ensure_storaged_registered(value, prefer=host)
        wait_graphd_online(value, host)
    elif role == "storaged":
        wait_storage_online(value, host)
    write_marker(value)
    return {"role": role, "component": cfg.COMPONENTS[role], "hostname": host,
            "systemd": observed, "configuration_applied": True, "idempotent": False}


def stop(parameters, value):
    role = value["role"]
    if role not in cfg.ROLES:
        raise failure("stop", "Only a NEBULA component can be stopped")
    unit_file = Path("/etc/systemd/system") / cfg.UNITS[role]
    if not unit_file.is_file():
        return {"role": role, "unit": cfg.UNITS[role], "active_state": "not-found",
                "data_preserved": True}
    try:
        observed = unit_observation(cfg.UNITS[role], "stop")
    except Exception as error:
        raise failure("stop", "The %s systemd unit failed to stop: %s" % (role, safe(error)),
                      role=role)
    return {"role": role, "unit": cfg.UNITS[role],
            "active_state": observed.get("active_state"), "data_preserved": True}


def status(parameters, value):
    role = value["role"]
    if role not in cfg.ROLES:
        raise failure("status", "Only a NEBULA component can report status")
    try:
        observed = unit_observation(cfg.UNITS[role], None)
    except Exception as error:
        raise failure("status", "The %s systemd unit is not available: %s" % (role, safe(error)),
                      role=role)
    if observed.get("active_state") != "active":
        raise failure("status", "NebulaGraph " + role + " is not active",
                      role=role, active_state=observed.get("active_state"))
    host = value["hostname"]
    if not tcp_ready(host, value["ports"][role + "_port"]):
        raise failure("status", "NebulaGraph " + role + " is not listening on its RPC port",
                      role=role, host=host, port=value["ports"][role + "_port"])
    return {"role": role, "component": cfg.COMPONENTS[role], "hostname": host,
            "systemd": observed, "configuration_applied": configuration_applied(value)}


def version(parameters, value):
    role = value["role"]
    installed()
    installed_console()
    roles = cfg.ROLES if role == "check" else (role,)
    return {"hostname": value["hostname"], "console": console_version(),
            "versions": {name: binary_version(name) for name in roles}}


def execute(request):
    action, parameters = request["action"], request["parameters"]
    if action == "install":
        if request["parameters"].get("component") not in cfg.COMPONENTS:
            raise failure("install", "Only a NEBULA component host can install the software")
        return install(cfg.install_settings(parameters))
    if action == "version":
        return version(parameters, cfg.install_settings(parameters))
    if action == "stop":
        value = cfg.role_settings(parameters)
        if value["role"] not in cfg.ROLES:
            raise failure("stop", "Only a NEBULA component can be stopped")
        return stop(parameters, value)
    if action == "configure":
        return configure(parameters, cfg.settings(parameters))
    if action == "start":
        return start(parameters, cfg.settings(parameters))
    if action == "status":
        return status(parameters, cfg.settings(parameters))
    if action == "check":
        value = cfg.settings(parameters)
        if value["role"] != "check":
            raise failure("check", "The service check must use the NEBULA check role")
        return service_check(value, request)
    raise failure("action", "Unsupported NEBULA action: " + str(action))


def describe(error):
    if isinstance(error, Failure):
        observation = dict(error.observation)
    else:
        observation = {"error_type": type(error).__name__, "configuration_error": safe(error)}
        if not observation["configuration_error"]:
            observation["configuration_error"] = "Nebula operation failed"
    if "configuration_error" not in observation:
        observation["configuration_error"] = "Nebula operation failed"
    return observation


def main():
    import sys
    request = validate_request(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    try:
        value = result(request, "APPLIED", execute(request))
    except Failure as error:
        value = result(request, "UNRESOLVED", describe(error))
        atomic_json(sys.argv[2], value)
        raise SystemExit(1)
    except Exception as error:
        value = result(request, "UNRESOLVED", describe(error))
        atomic_json(sys.argv[2], value)
        raise SystemExit(1)
    atomic_json(sys.argv[2], value)


if __name__ == "__main__":
    main()

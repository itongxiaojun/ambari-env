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

import contextlib
import fcntl
import hashlib
import http.client
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

import jumpserver_config as cfg
from managed_runtime import result
from native_config import ConfigurationError
from observations import atomic_json, platform_identity, validate_request

MAX_CONFIG = cfg.MAX_CONFIG_BYTES
MAX_INSTALLER_EXPANDED = 64 * 1024 * 1024
MAX_DOCKER_EXPANDED = 700 * 1024 * 1024


class CheckFailure(Exception):
    """A bounded, credential-free service observation."""

    def __init__(self, observation, message=None):
        self.observation = dict(observation)
        if message:
            self.observation.setdefault("configuration_error", message[:600])
        super(CheckFailure, self).__init__(
            self.observation.get("configuration_error", "JumpServer check failed"))


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def refuse_links(path):
    current = Path(path)
    for candidate in (current,) + tuple(current.parents):
        if candidate.is_symlink():
            raise RuntimeError("Managed path must not traverse symbolic links")


def ensure_directory(path, mode=0o700):
    path = Path(path)
    refuse_links(path)
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(str(path), mode)


def atomic_write(path, text, mode=0o600):
    path = Path(path)
    refuse_links(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        prefix=".ambari-jumpserver-", dir=str(path.parent))
    try:
        os.fchmod(descriptor, mode)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, str(path))
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def read_text(path, maximum=MAX_CONFIG):
    path = Path(path)
    refuse_links(path)
    if not path.is_file():
        raise RuntimeError("Required file is missing: " + str(path))
    data = path.read_bytes()
    if len(data) > maximum:
        raise RuntimeError("File exceeds its size limit: " + str(path))
    return data.decode("utf-8")


def read_json(path, required=True):
    path = Path(path)
    if not path.exists():
        if required:
            raise RuntimeError("Required state file is missing: " + str(path))
        return None
    try:
        value = json.loads(read_text(path, 1024 * 1024))
    except ValueError:
        raise RuntimeError("Invalid JSON state file: " + str(path))
    if not isinstance(value, dict):
        raise RuntimeError("Invalid state file object: " + str(path))
    return value


def write_json(path, value):
    atomic_write(path, json.dumps(value, sort_keys=True, indent=2) + "\n", 0o600)


def local_names():
    names = set()
    try:
        names.add(socket.gethostname().lower())
    except OSError:
        pass
    try:
        names.add(socket.getfqdn().lower())
    except OSError:
        pass
    for name in list(names):
        if "." in name:
            names.add(name.split(".")[0])
    return names


def is_local_host(value):
    value = (value or "").lower()
    if value in local_names():
        return True
    try:
        return socket.gethostbyname(value) == socket.gethostbyname(socket.gethostname())
    except OSError:
        return False


def tcp_reachable(host, port, timeout=4):
    connection = None
    try:
        connection = socket.create_connection((host, int(port)), timeout=timeout)
        return True
    except OSError:
        return False
    finally:
        if connection is not None:
            connection.close()


def wait_for_remote_ports(settings, timeout=600):
    deadline = time.monotonic() + timeout
    pending = list(settings["data_ports"])
    while time.monotonic() < deadline:
        pending = [port for port in settings["data_ports"]
                   if not tcp_reachable(settings["data_host"], port)]
        if not pending:
            return
        time.sleep(3)
    raise CheckFailure({
        "stage": "data",
        "host": settings["data_host"],
        "configuration_error": "JumpServer data host %s is not reachable on port(s) %s"
                               % (settings["data_host"],
                                  ", ".join(str(port) for port in pending)),
    })


@contextlib.contextmanager
def install_lock(settings):
    path = Path(settings["volume_dir"]) / ".ambari-jumpserver-install.lock"
    ensure_directory(path.parent, 0o700)
    refuse_links(path)
    descriptor = os.open(str(path), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        os.ftruncate(descriptor, 0)
        os.write(descriptor, (now() + " " + socket.gethostname() + "\n").encode("utf-8"))
        os.fsync(descriptor)
        yield
    finally:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        finally:
            os.close(descriptor)


def _shared_mount(path):
    best = None
    with open("/proc/self/mounts", "r") as stream:
        for line in stream:
            fields = line.split()
            if len(fields) < 3:
                continue
            mount = fields[1].replace("\\040", " ")
            if path == mount or path.startswith(mount.rstrip("/") + "/"):
                if best is None or len(mount) > len(best[0]):
                    best = (mount, fields[2])
    return best


def require_shared_volume(settings):
    if len(settings["server_hosts"]) < 2:
        return
    volume = settings["volume_dir"]
    if not Path(volume).is_dir():
        raise RuntimeError("Shared JumpServer volume is missing: " + volume)
    mount = _shared_mount(volume)
    allowed = {"nfs", "nfs4", "fuse.juicefs", "ceph", "cephfs", "cifs", "glusterfs"}
    if mount is None or mount[1] not in allowed:
        raise CheckFailure({
            "stage": "volume",
            "host": settings["server_host"],
            "configuration_error": "Multi-node JumpServer volume_dir must be on a shared filesystem (NFS, JuiceFS, CephFS or similar)",
        })


def require_platform():
    if platform.system() != "Linux" or platform.machine() not in ("x86_64", "amd64"):
        raise RuntimeError("This JumpServer definition supports only Linux x86_64")
    if platform_identity() != ("rocky", "8"):
        raise RuntimeError("This JumpServer definition supports only Rocky Linux 8")


def require_component(settings, allowed):
    if settings.get("component") not in allowed:
        raise ConfigurationError(
            "Unsupported JUMPSERVER component role: " + str(settings.get("component")))


def require_local(settings, action):
    if not is_local_host(settings["server_host"]):
        raise CheckFailure({
            "stage": action,
            "host": settings["server_host"],
            "configuration_error": "JUMPSERVER action %s must run on the assigned host %s"
                                   % (action, settings["server_host"]),
        })


def command_environment(settings):
    environment = dict(os.environ)
    environment["PATH"] = cfg.DOCKER_BIN_DIR + ":" + environment.get(
        "PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin")
    environment["DOCKER_HOST"] = cfg.DOCKER_HOST
    environment["DOCKER_CONFIG"] = cfg.DOCKER_CONFIG_DIR
    environment.setdefault("HOME", "/root")
    environment["JS_CONFIG_DIR"] = cfg.CONFIG_DIR
    return environment


def log_path(name):
    ensure_directory(cfg.LOG_DIR, 0o700)
    return Path(cfg.LOG_DIR) / (name + ".log")


def run_capture(args, timeout=120, environment=None, cwd=None):
    try:
        completed = subprocess.run(
            args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            universal_newlines=True, timeout=timeout, env=environment,
            cwd=cwd, check=False)
    except subprocess.TimeoutExpired:
        raise RuntimeError("Command timed out: " + os.path.basename(args[0]))
    except OSError as error:
        raise RuntimeError("Command could not start: " + str(error))
    return completed.returncode, completed.stdout or "", completed.stderr or ""


def docker_cli(settings, args, timeout=120, check=True):
    command = [str(Path(cfg.DOCKER_BIN_DIR) / "docker")] + list(args)
    code, output, error = run_capture(
        command, timeout=timeout, environment=command_environment(settings))
    if check and code != 0:
        raise RuntimeError(
            "Docker command failed (%s) with exit code %d"
            % (" ".join(args[:2]), code))
    return code, output.strip(), error.strip()


def run_logged(args, timeout, environment, cwd, name):
    path = log_path(name)
    with Path(path).open("ab") as stream:
        os.chmod(str(path), 0o600)
        stream.write(
            ("\n----- " + now() + " -----\n").encode("utf-8"))
        stream.flush()
        try:
            process = subprocess.Popen(
                args, stdout=stream, stderr=subprocess.STDOUT,
                env=environment, cwd=cwd)
        except OSError as error:
            raise RuntimeError("Command could not start: " + str(error))
        try:
            code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            raise RuntimeError("Command timed out after %d seconds; see %s"
                               % (timeout, str(path)))
    if code != 0:
        raise RuntimeError("Command failed with exit code %d; see %s"
                           % (code, str(path)))
    return code


def systemctl(settings, args, timeout=120, check=False):
    code, output, error = run_capture(
        ["systemctl"] + list(args), timeout=timeout,
        environment=command_environment(settings))
    if check and code != 0:
        raise RuntimeError("systemctl %s failed with exit code %d"
                           % (" ".join(args[:2]), code))
    return code, output.strip()


def jmsctl(settings, action, timeout=1800, extra_environment=None, attempts=1):
    installer = Path(cfg.INSTALLER_DIR) / "jmsctl.sh"
    if not installer.is_file():
        raise RuntimeError("JumpServer installer is not installed")
    environment = command_environment(settings)
    # The upstream installer assigns DOCKER_CONFIG=/etc/docker/daemon.json
    # internally.  Do not export a Docker CLI configuration directory to it:
    # the assignment would become an invalid CLI config path and hide the
    # Compose plugin.  The system plugin installed by ensure_docker_installed
    # is used by the installer instead.
    environment.pop("DOCKER_CONFIG", None)
    if extra_environment:
        environment.update(extra_environment)
    last = None
    for attempt in range(attempts):
        try:
            run_logged(
                ["/bin/bash", str(installer), action], timeout, environment,
                cfg.INSTALLER_DIR, "jmsctl-" + action)
            return
        except RuntimeError as error:
            last = error
            if attempt + 1 < attempts:
                time.sleep(5)
    raise last


def download_artifact(url, target, expected_sha, expected_size, maximum):
    target = Path(target)
    ensure_directory(target.parent, 0o700)
    refuse_links(target)
    if target.exists():
        if target.is_symlink() or not target.is_file():
            raise RuntimeError("Artifact cache path is not a regular file: " + str(target))
        if (target.stat().st_size == expected_size
                and sha256_file(target) == expected_sha):
            return target
        target.unlink()
    last = None
    for attempt in range(1, 4):
        temporary = target.parent / (target.name + ".part")
        try:
            if temporary.exists():
                temporary.unlink()
            parsed = urllib.parse.urlsplit(url)
            if (parsed.scheme not in {"http", "https"} or not parsed.hostname
                    or parsed.username or parsed.password or parsed.query
                    or parsed.fragment):
                raise ValueError("Invalid artifact URL")
            request = urllib.request.Request(
                url, headers={"User-Agent": "ambari-jumpserver-mpack"})
            count = 0
            digest = hashlib.sha256()
            with urllib.request.urlopen(request, timeout=60) as response:
                final = urllib.parse.urlsplit(response.geturl())
                if final.scheme not in {"http", "https"}:
                    raise ValueError("Artifact redirect left HTTP(S)")
                with temporary.open("xb") as stream:
                    while True:
                        block = response.read(1024 * 1024)
                        if not block:
                            break
                        count += len(block)
                        if count > maximum:
                            raise ValueError("Artifact exceeds its download limit")
                        digest.update(block)
                        stream.write(block)
                    stream.flush()
                    os.fsync(stream.fileno())
            if count != expected_size:
                raise ValueError("Artifact size differs from the pinned size")
            if digest.hexdigest() != expected_sha:
                raise ValueError("Artifact SHA-256 differs from the pinned digest")
            os.chmod(str(temporary), 0o600)
            os.replace(str(temporary), str(target))
            return target
        except Exception as error:
            last = error
            if temporary.exists():
                try:
                    temporary.unlink()
                except OSError:
                    pass
            if attempt < 3:
                time.sleep(2 * attempt)
    raise RuntimeError("Artifact download failed: %s" % str(last)[:300])


def extract_archive(archive, stage, root_name, maximum):
    stage = Path(stage)
    ensure_directory(stage, 0o755)
    expanded = 0
    count = 0
    with tarfile.open(str(archive), "r:gz") as source:
        for entry in source:
            parts = Path(entry.name).parts
            if parts and parts[0] == ".":
                parts = parts[1:]
            if not parts or parts[0] != root_name:
                raise ValueError("Archive member is outside the pinned root")
            relative = Path(*parts[1:]) if len(parts) > 1 else Path(".")
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError("Archive member contains an unsafe path")
            if entry.issym() or entry.islnk() or entry.isdev() or entry.isfifo():
                raise ValueError("Archive member is not a regular file or directory")
            if relative == Path("."):
                if not entry.isdir():
                    raise ValueError("Archive root is not a directory")
                continue
            destination = stage / relative
            if entry.isdir():
                destination.mkdir(parents=True, exist_ok=True)
            elif entry.isreg():
                count += 1
                if count > 100000:
                    raise ValueError("Archive contains too many members")
                expanded += entry.size
                if expanded > maximum:
                    raise ValueError("Expanded archive exceeds its limit")
                destination.parent.mkdir(parents=True, exist_ok=True)
                incoming = source.extractfile(entry)
                if incoming is None:
                    raise ValueError("Archive member cannot be read")
                with incoming, destination.open("xb") as outgoing:
                    shutil.copyfileobj(incoming, outgoing)
                os.chmod(str(destination), 0o755 if entry.mode & 0o111 else 0o644)
            else:
                raise ValueError("Unsupported archive member type")
    return count


def install_docker_configuration(settings):
    config, digest = cfg.docker_profile(settings)
    path = Path(cfg.DOCKER_DAEMON_CONFIG)
    marker = read_json(cfg.DOCKER_OWNERSHIP_MARKER, required=False)
    refuse_links(path)
    if path.exists():
        if (marker is None or marker.get("managed") is not True
                or marker.get("name") != "jumpserver"
                or marker.get("sha256") != sha256_file(path)):
            raise RuntimeError(
                "Existing /etc/docker/daemon.json is not managed by this package")
    elif marker is not None:
        Path(cfg.DOCKER_OWNERSHIP_MARKER).unlink()
        marker = None
    desired_text = json.dumps(config, sort_keys=True, indent=2) + "\n"
    changed = not path.exists() or read_text(path, 1024 * 1024) != desired_text
    if changed:
        atomic_write(path, desired_text, 0o644)
    write_json(cfg.DOCKER_OWNERSHIP_MARKER, {
        "managed": True, "name": "jumpserver",
        "sha256": sha256_text(desired_text),
        "profile_sha256": digest})
    return digest, changed


def docker_unit_text():
    return """# Managed by the Ambari JUMPSERVER management pack.
[Unit]
Description=Ambari JumpServer private Docker daemon
After=network-online.target
Wants=network-online.target

[Service]
Type=notify
Environment=PATH=%s:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
ExecStart=%s/dockerd --host=%s --default-ulimit nofile=65535:65535
ExecReload=/bin/kill -s HUP $MAINPID
LimitNOFILE=infinity
LimitNPROC=infinity
LimitCORE=infinity
TimeoutStartSec=0
Delegate=yes
KillMode=process
Restart=on-failure
StartLimitBurst=3
StartLimitInterval=60s

[Install]
WantedBy=multi-user.target
""" % (cfg.DOCKER_BIN_DIR, cfg.DOCKER_BIN_DIR, cfg.DOCKER_HOST)


def install_docker_unit():
    path = Path(cfg.DOCKER_UNIT)
    text = docker_unit_text()
    if path.exists():
        existing = read_text(path, 64 * 1024)
        if "# Managed by the Ambari JUMPSERVER management pack." not in existing:
            raise RuntimeError("Existing Docker unit is not managed by this package")
        if existing == text:
            return
    atomic_write(path, text, 0o644)


def wait_for_docker(settings, timeout=90):
    deadline = time.monotonic() + timeout
    last = "Docker daemon did not start"
    while time.monotonic() < deadline:
        code, output, error = docker_cli(
            settings, ["version", "--format", "{{.Server.Version}}"],
            timeout=20, check=False)
        if code == 0 and output:
            version = output.strip()
            if version != cfg.DOCKER_VERSION:
                raise RuntimeError("Unsupported Docker Server version: " + version)
            code, root, error = docker_cli(
                settings, ["info", "--format", "{{.DockerRootDir}}"],
                timeout=20, check=False)
            if code == 0 and root.strip().rstrip("/") != settings["docker_dir"].rstrip("/"):
                raise RuntimeError("Docker daemon is using an unexpected data-root")
            code, driver, error = docker_cli(
                settings, ["info", "--format", "{{.Driver}}"],
                timeout=20, check=False)
            if code == 0 and driver.strip() != "vfs":
                raise RuntimeError("Docker daemon is using an unexpected storage driver")
            code, compose, error = docker_cli(
                settings, ["compose", "version"], timeout=20, check=False)
            if code == 0 and cfg.COMPOSE_VERSION.lstrip("v") in compose:
                return version
            last = "Docker Compose plugin is not available"
            if not compose and error:
                last = "Docker Compose plugin is unavailable"
        else:
            last = "Docker daemon is not reachable"
        time.sleep(2)
    raise RuntimeError(last)


def apply_docker(settings):
    desired, _ = install_docker_configuration(settings)
    install_docker_unit()
    systemctl(settings, ["daemon-reload"], check=True)
    code, state = systemctl(settings, ["is-active", cfg.DOCKER_UNIT_NAME])
    active = code == 0 and state.strip() == "active"
    applied_path = Path(cfg.DOCKER_APPLIED_HASH)
    applied = None
    if applied_path.is_file():
        applied = read_text(applied_path, 4096).strip()
    if not active:
        systemctl(settings, ["enable", cfg.DOCKER_UNIT_NAME], timeout=30, check=True)
        systemctl(settings, ["start", cfg.DOCKER_UNIT_NAME], timeout=120, check=True)
    elif applied != desired:
        systemctl(settings, ["restart", cfg.DOCKER_UNIT_NAME], timeout=180, check=True)
    version = wait_for_docker(settings)
    atomic_write(applied_path, desired + "\n", 0o600)
    return {"docker_version": version, "docker_config_sha256": desired}


def ensure_system_compose_plugin(compose_binary):
    target = Path(cfg.SYSTEM_COMPOSE_PLUGIN)
    refuse_links(target)
    ensure_directory(target.parent, 0o755)
    if target.exists():
        if target.is_symlink() or not target.is_file():
            raise RuntimeError("Existing Compose plugin at %s is not a regular file" % target)
        if sha256_file(target) != cfg.COMPOSE_SHA256:
            raise RuntimeError("Existing Compose plugin at %s is not managed by this package" % target)
        return
    descriptor, temporary = tempfile.mkstemp(
        prefix=".compose-", dir=str(target.parent))
    try:
        os.close(descriptor)
        shutil.copyfile(str(compose_binary), temporary)
        os.chmod(temporary, 0o755)
        os.replace(temporary, str(target))
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def ensure_docker_installed(settings):
    refuse_links(cfg.ROOT)
    ensure_directory(cfg.ROOT, 0o755)
    ensure_directory(cfg.CACHE_DIR, 0o700)
    docker_archive = download_artifact(
        settings["docker_url"], Path(cfg.CACHE_DIR) / cfg.DOCKER_FILE,
        cfg.DOCKER_SHA256, cfg.DOCKER_SIZE, 160 * 1024 * 1024)
    compose_binary = download_artifact(
        settings["compose_url"], Path(cfg.CACHE_DIR) / cfg.COMPOSE_FILE,
        cfg.COMPOSE_SHA256, cfg.COMPOSE_SIZE, 160 * 1024 * 1024)
    target = Path(cfg.DOCKER_BIN_DIR)
    ensure_directory(target.parent, 0o755)
    refuse_links(target)
    marker = read_json(cfg.DOCKER_MARKER, required=False)
    if target.exists():
        if (marker is None or marker.get("name") != "docker"
                or marker.get("version") != cfg.DOCKER_VERSION
                or marker.get("sha256") != cfg.DOCKER_SHA256):
            raise RuntimeError("Existing JumpServer Docker installation is not managed by this package")
        if not (target / "docker").is_file() or not (target / "dockerd").is_file():
            raise RuntimeError("Existing JumpServer Docker installation is incomplete")
    else:
        ensure_directory(Path(cfg.ROOT), 0o755)
        stage = Path(tempfile.mkdtemp(prefix=".docker-", dir=cfg.ROOT))
        try:
            extract_archive(docker_archive, stage, "docker", MAX_DOCKER_EXPANDED)
            if not (stage / "docker").is_file() or not (stage / "dockerd").is_file():
                raise RuntimeError("Docker archive does not contain the expected binaries")
            write_json(stage / ".ambari-jumpserver-docker.json", {
                "name": "docker", "version": cfg.DOCKER_VERSION,
                "sha256": cfg.DOCKER_SHA256})
            os.rename(str(stage), str(target))
        except Exception:
            shutil.rmtree(str(stage), ignore_errors=True)
            raise
    ensure_directory(cfg.DOCKER_CONFIG_DIR, 0o700)
    plugin_dir = Path(cfg.DOCKER_CONFIG_DIR) / "cli-plugins"
    ensure_directory(plugin_dir, 0o700)
    plugin_target = plugin_dir / "docker-compose"
    if not plugin_target.exists() or sha256_file(plugin_target) != cfg.COMPOSE_SHA256:
        descriptor, temporary = tempfile.mkstemp(
            prefix=".compose-", dir=str(plugin_dir))
        try:
            os.close(descriptor)
            shutil.copyfile(str(compose_binary), temporary)
            os.chmod(temporary, 0o755)
            os.replace(temporary, str(plugin_target))
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    write_json(Path(cfg.DOCKER_CONFIG_DIR) / ".ambari-jumpserver-docker-config.json", {
        "name": "docker-cli", "compose_version": cfg.COMPOSE_VERSION,
        "compose_sha256": cfg.COMPOSE_SHA256})
    if settings.get("component") != "data":
        ensure_system_compose_plugin(compose_binary)
    return {"docker_version": cfg.DOCKER_VERSION, "compose_version": cfg.COMPOSE_VERSION}


def ensure_installer(settings):
    archive = download_artifact(
        settings["installer_url"], Path(cfg.CACHE_DIR) / cfg.INSTALLER_FILE,
        cfg.INSTALLER_SHA256, cfg.INSTALLER_SIZE, 16 * 1024 * 1024)
    target = Path(cfg.INSTALLER_DIR)
    refuse_links(target)
    marker = read_json(cfg.INSTALLER_MARKER, required=False)
    if target.exists():
        if (marker is None or marker.get("version") != cfg.INSTALLER_VERSION
                or marker.get("sha256") != cfg.INSTALLER_SHA256):
            raise RuntimeError("Existing JumpServer installer is not managed by this package")
        if not (target / "jmsctl.sh").is_file():
            raise RuntimeError("Existing JumpServer installer is incomplete")
        return
    ensure_directory(Path(cfg.ROOT), 0o755)
    stage = Path(tempfile.mkdtemp(prefix=".installer-", dir=cfg.ROOT))
    try:
        extract_archive(
            archive, stage, "jumpserver-installer-v" + cfg.INSTALLER_VERSION,
            MAX_INSTALLER_EXPANDED)
        if not (stage / "jmsctl.sh").is_file():
            raise RuntimeError("JumpServer installer archive does not contain jmsctl.sh")
        write_json(stage / ".ambari-jumpserver-installer.json", {
            "version": cfg.INSTALLER_VERSION, "sha256": cfg.INSTALLER_SHA256})
        os.rename(str(stage), str(target))
    except Exception:
        shutil.rmtree(str(stage), ignore_errors=True)
        raise


def preflight_unmanaged():
    if Path("/opt/jumpserver").exists():
        raise RuntimeError(
            "An existing /opt/jumpserver deployment is not managed by this package")
    current = Path("/opt/current/installer")
    if current.exists() or current.is_symlink():
        try:
            resolved = current.resolve()
        except OSError:
            raise RuntimeError("Existing /opt/current/installer link cannot be resolved")
        if str(resolved) != cfg.INSTALLER_DIR:
            raise RuntimeError(
                "Existing /opt/current/installer does not belong to this package")
    command = Path("/usr/bin/jmsctl")
    if command.exists():
        try:
            text = read_text(command, 64 * 1024)
        except Exception:
            raise RuntimeError("Existing /usr/bin/jmsctl is not managed by this package")
        if cfg.INSTALLER_DIR not in text:
            raise RuntimeError("Existing /usr/bin/jmsctl is not managed by this package")


def preflight_existing_docker():
    path = Path(cfg.DOCKER_DAEMON_CONFIG)
    marker = read_json(cfg.DOCKER_OWNERSHIP_MARKER, required=False)
    if path.exists():
        if (marker is None or marker.get("managed") is not True
                or marker.get("name") != "jumpserver"
                or marker.get("sha256") != sha256_file(path)):
            raise RuntimeError(
                "Existing /etc/docker/daemon.json is not managed by this package")
    elif marker is not None:
        # A stale ownership marker can be removed only for our own state file.
        raise RuntimeError("Docker configuration ownership marker has no configuration file")


def ensure_runtime_directories(settings):
    ensure_directory(cfg.CACHE_DIR, 0o700)
    ensure_directory(cfg.STATE_DIR, 0o700)
    ensure_directory(cfg.LOG_DIR, 0o700)
    ensure_directory(cfg.ROOT, 0o755)
    ensure_directory(cfg.CONFIG_ROOT, 0o700)
    ensure_directory(cfg.CONFIG_DIR, 0o700)
    ensure_directory(settings["volume_dir"], 0o700)
    ensure_directory(settings["docker_dir"], 0o700)


def read_config_state():
    path = Path(cfg.CONFIG_KEYS_FILE)
    if not path.exists():
        return []
    values = read_json(path, required=True)
    keys = values.get("keys")
    if not isinstance(keys, list) or any(not isinstance(key, str) for key in keys):
        raise RuntimeError("Invalid managed configuration key state")
    return keys


def write_configuration(settings):
    ensure_runtime_directories(settings)
    path = Path(cfg.CONFIG_FILE)
    existing = ""
    if path.exists():
        existing = read_text(path, MAX_CONFIG)
    previous = read_config_state()
    text, keys = cfg.merge_config(settings["config_rendered"], existing, previous)
    changed = text != existing
    if changed:
        atomic_write(path, text, 0o600)
    write_json(cfg.CONFIG_KEYS_FILE, {"keys": keys})
    return {"changed": changed, "configuration_sha256": settings["config_sha256"]}


def read_installed_config(settings):
    text = read_text(cfg.CONFIG_FILE, MAX_CONFIG)
    values = cfg.parse_config_text(text)
    expected = settings["config_values"]
    differences = sorted(key for key in expected if values.get(key) != expected[key])
    if differences:
        raise CheckFailure({
            "stage": "configuration",
            "host": settings["server_host"],
            "configuration_error": "JumpServer config.txt differs from Ambari settings for: "
                                   + ", ".join(differences),
        })
    return values


class _Response(object):
    def __init__(self, status, headers, body):
        self.status = status
        self.headers = headers
        self.body = body

    def text(self):
        return self.body.decode("utf-8", "replace")


def http_get(host, port, path, timeout=12, maximum=512 * 1024):
    connection = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        connection.request(
            "GET", path, headers={
                "User-Agent": "ambari-jumpserver-check",
                "Accept": "application/json,text/html;q=0.9,*/*;q=0.8",
                "Connection": "close",
            })
        response = connection.getresponse()
        headers = dict((key.lower(), value) for key, value in response.getheaders())
        body = response.read(maximum)
        return _Response(response.status, headers, body)
    except (OSError, http.client.HTTPException) as error:
        raise CheckFailure({
            "stage": "http",
            "host": host,
            "configuration_error": "HTTP request to %s:%s failed: %s"
                                   % (host, port, type(error).__name__),
        })
    finally:
        connection.close()


def health_status(host, port, timeout=12):
    response = http_get(host, port, "/api/health/", timeout=timeout)
    if response.status != 200:
        raise CheckFailure({
            "stage": "health",
            "host": host,
            "configuration_error": "JumpServer health endpoint returned HTTP %s"
                                   % response.status,
        })
    try:
        document = json.loads(response.text())
    except ValueError:
        raise CheckFailure({
            "stage": "health",
            "host": host,
            "configuration_error": "JumpServer health endpoint did not return JSON",
        })
    if not isinstance(document, dict):
        raise CheckFailure({
            "stage": "health",
            "host": host,
            "configuration_error": "JumpServer health endpoint returned a non-object",
        })
    for key in ("status", "db_status", "redis_status"):
        if document.get(key) is not True:
            raise CheckFailure({
                "stage": "health",
                "host": host,
                "configuration_error": "JumpServer health endpoint reports " + key
                                       + " is not true",
            })
    return {
        "status": True,
        "db_status": True,
        "redis_status": True,
        "time": document.get("time") if isinstance(document.get("time"), int) else None,
    }


def web_status(host, port, timeout=12):
    response = http_get(host, port, "/web/health/", timeout=timeout)
    if response.status != 200:
        raise CheckFailure({
            "stage": "web",
            "host": host,
            "configuration_error": "JumpServer web health endpoint returned HTTP %s"
                                   % response.status,
        })
    try:
        document = json.loads(response.text())
    except ValueError:
        raise CheckFailure({
            "stage": "web",
            "host": host,
            "configuration_error": "JumpServer web health endpoint did not return JSON",
        })
    if not isinstance(document, dict) or document.get("status") != "ok":
        raise CheckFailure({
            "stage": "web",
            "host": host,
            "configuration_error": "JumpServer web health endpoint did not report ok",
        })
    path = "/"
    for _ in range(4):
        page = http_get(host, port, path, timeout=timeout)
        if page.status in (301, 302, 303, 307, 308):
            location = page.headers.get("location", "")
            parsed = urllib.parse.urlsplit(location)
            if (parsed.scheme and parsed.scheme != "http") or (
                    parsed.hostname and parsed.hostname.lower() != host.lower()) or (
                    parsed.port and parsed.port != port):
                raise CheckFailure({
                    "stage": "web",
                    "host": host,
                    "configuration_error": "JumpServer UI redirected outside the assigned endpoint",
                })
            path = parsed.path or "/"
            if parsed.query:
                path += "?" + parsed.query
            continue
        if page.status != 200:
            raise CheckFailure({
                "stage": "web",
                "host": host,
                "configuration_error": "JumpServer UI returned HTTP %s" % page.status,
            })
        content_type = page.headers.get("content-type", "").lower()
        if "text/html" not in content_type:
            raise CheckFailure({
                "stage": "web",
                "host": host,
                "configuration_error": "JumpServer UI did not return an HTML page",
            })
        return {
            "status": True,
            "web_health": True,
            "ui_http_status": page.status,
            "content_type": content_type,
        }
    raise CheckFailure({
        "stage": "web",
        "host": host,
        "configuration_error": "JumpServer UI redirected too many times",
    })


def wait_for_service(settings, timeout=300):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            health = health_status(settings["server_host"], settings["http_port"])
            web = web_status(settings["server_host"], settings["http_port"])
            states = container_states(settings)
            if all(item.get("running") for item in states.values()) and all(
                    item.get("health") == "healthy" for item in states.values()):
                return health, web, states
            last = "JumpServer containers are not all healthy yet"
        except (CheckFailure, RuntimeError) as error:
            last = error.observation.get("configuration_error") if isinstance(
                error, CheckFailure) else str(error)
        time.sleep(5)
    raise CheckFailure({
        "stage": "start",
        "host": settings["server_host"],
        "configuration_error": "JumpServer did not become healthy within %d seconds: %s"
                               % (timeout, (last or "unknown reason")[:400]),
    })


def image_ids(settings, refs=None):
    refs = cfg.APP_IMAGE_REFS if refs is None else refs
    values = {}
    for image in refs:
        code, output, error = docker_cli(
            settings, ["image", "inspect", "--format", "{{.Id}}", image],
            timeout=30, check=False)
        if code != 0 or not re.fullmatch(r"sha256:[a-f0-9]{64}", output):
            raise RuntimeError("Required JumpServer image is missing: " + image)
        values[image] = output
    return values


def verify_receipt_images(settings, receipt, refs=None):
    refs = cfg.APP_IMAGE_REFS if refs is None else refs
    expected = receipt.get("images") if isinstance(receipt, dict) else None
    if not isinstance(expected, dict) or set(expected) != set(refs):
        raise RuntimeError("JumpServer installation receipt has an invalid image inventory")
    current = image_ids(settings, refs)
    mismatched = sorted(image for image in refs if current.get(image) != expected.get(image))
    if mismatched:
        raise RuntimeError(
            "Installed JumpServer image identity differs from the receipt: "
            + ", ".join(mismatched))
    return current


def container_states(settings, names=None):
    names = cfg.APP_CONTAINER_NAMES if names is None else names
    states = {}
    for name in names:
        code, output, error = docker_cli(
            settings, ["inspect", "--format",
                       '{{.Name}}|{{.State.Running}}|{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}|{{if .Config.Labels}}{{index .Config.Labels "com.docker.compose.project"}}{{end}}|{{.Config.Image}}',
                       name], timeout=30, check=False)
        if code != 0 or not output:
            states[name] = {"name": name, "running": False, "health": "missing",
                            "project": "", "image": ""}
            continue
        fields = output.strip().split("|")
        if len(fields) != 5:
            states[name] = {"name": name, "running": False, "health": "invalid",
                            "project": "", "image": ""}
            continue
        observed_name = fields[0].lstrip("/")
        states[name] = {
            "name": observed_name if observed_name else name,
            "running": fields[1] == "true",
            "health": fields[2],
            "project": fields[3],
            "image": fields[4],
        }
    return states


def containers_running(states):
    return bool(states) and all(item.get("running") for item in states.values())


def containers_healthy(states):
    return bool(states) and all(
        item.get("running") and item.get("health") == "healthy"
        for item in states.values())


def port_in_use(port):
    family = socket.AF_INET
    probe = socket.socket(family, socket.SOCK_STREAM)
    try:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind(("0.0.0.0", int(port)))
        return False
    except OSError:
        return True
    finally:
        probe.close()


def check_ports(settings, states, previous_ports=None, ports=None, stage="start"):
    ports = settings["ports"] if ports is None else ports
    if containers_running(states) and previous_ports is None:
        # We cannot identify which running socket belongs to this deployment.
        return
    if containers_running(states):
        owned = set(int(port) for port in (previous_ports or []))
    else:
        owned = set()
    occupied = [str(port) for port in ports
                if port not in owned and port_in_use(port)]
    if occupied:
        raise CheckFailure({
            "stage": stage,
            "host": settings["server_host"],
            "configuration_error": "JumpServer port(s) already in use on the assigned host: "
                                   + ", ".join(occupied),
        })


def installed_receipt():
    receipt = read_json(cfg.INSTALL_RECEIPT, required=False)
    if receipt is None:
        raise RuntimeError("JumpServer is not installed by this service definition")
    if (receipt.get("schema_version") != 1 or receipt.get("name") != "jumpserver"
            or receipt.get("software_version") != cfg.SOFTWARE_VERSION
            or receipt.get("installer_sha256") != cfg.INSTALLER_SHA256):
        raise RuntimeError("JumpServer installation receipt belongs to another definition")
    return receipt


def install(settings):
    require_platform()
    require_local(settings, "install")
    preflight_unmanaged()
    preflight_existing_docker()
    ensure_runtime_directories(settings)
    require_shared_volume(settings)
    ensure_docker_installed(settings)
    apply_docker(settings)
    ensure_installer(settings)
    write_configuration(settings)
    existing = read_json(cfg.INSTALL_RECEIPT, required=False)
    if existing is not None:
        existing = installed_receipt()
        cfg.preflight_receipt_consistency(settings, existing)
        try:
            images = verify_receipt_images(settings, existing)
            return {
                "service": cfg.SERVICE,
                "host": settings["server_host"],
                "software_version": cfg.SOFTWARE_VERSION,
                "installer_version": cfg.INSTALLER_VERSION,
                "installer_sha256": cfg.INSTALLER_SHA256,
                "docker_version": cfg.DOCKER_VERSION,
                "compose_version": cfg.COMPOSE_VERSION,
                "images": images,
                "already_installed": True,
                "volume_dir": settings["volume_dir"],
                "docker_dir": settings["docker_dir"],
            }
        except RuntimeError:
            pass
    wait_for_remote_ports(settings)
    with install_lock(settings):
        jmsctl(settings, "install", timeout=3000, attempts=2,
               extra_environment={"AUTO_INSTALL": "1"})
    images = image_ids(settings)
    write_configuration(settings)
    receipt = {
        "schema_version": 1,
        "name": "jumpserver",
        "software_version": cfg.SOFTWARE_VERSION,
        "image_version": cfg.IMAGE_VERSION,
        "installer_version": cfg.INSTALLER_VERSION,
        "installer_sha256": cfg.INSTALLER_SHA256,
        "package_version": cfg.PACKAGE_VERSION,
        "docker_version": cfg.DOCKER_VERSION,
        "compose_version": cfg.COMPOSE_VERSION,
        "images": images,
        "volume_dir": settings["volume_dir"],
        "data_host": settings["data_host"],
        "docker_dir": settings["docker_dir"],
        "installed_at": now(),
    }
    write_json(cfg.INSTALL_RECEIPT, receipt)
    return {
        "service": cfg.SERVICE,
        "host": settings["server_host"],
        "software_version": cfg.SOFTWARE_VERSION,
        "installer_version": cfg.INSTALLER_VERSION,
        "installer_sha256": cfg.INSTALLER_SHA256,
        "package_version": cfg.PACKAGE_VERSION,
        "docker_version": cfg.DOCKER_VERSION,
        "compose_version": cfg.COMPOSE_VERSION,
        "images": images,
        "already_installed": False,
        "volume_dir": settings["volume_dir"],
        "docker_dir": settings["docker_dir"],
    }


def configure(settings):
    require_platform()
    require_local(settings, "configure")
    receipt = installed_receipt()
    cfg.preflight_receipt_consistency(settings, receipt)
    write_configuration(settings)
    require_shared_volume(settings)
    install_docker_configuration(settings)
    install_docker_unit()
    return {
        "service": cfg.SERVICE,
        "host": settings["server_host"],
        "configuration_sha256": settings["config_sha256"],
        "configuration_applied": False,
        "restart_required": True,
    }


def start(settings):
    require_platform()
    require_local(settings, "start")
    receipt = installed_receipt()
    cfg.preflight_receipt_consistency(settings, receipt)
    write_configuration(settings)
    require_shared_volume(settings)
    apply_docker(settings)
    wait_for_remote_ports(settings)
    states = container_states(settings)
    marker = read_json(cfg.STARTED_MARKER, required=False)
    current_digest = settings["config_sha256"]
    if containers_healthy(states):
        try:
            health_status(settings["server_host"], settings["http_port"], timeout=5)
            web_status(settings["server_host"], settings["http_port"], timeout=5)
            healthy = True
        except CheckFailure:
            healthy = False
        if healthy and marker and marker.get("applied_config_sha256") == current_digest:
            return _started_observation(settings, health=True, web=True, states=states,
                                        restarted=False, already_running=True)
    check_ports(settings, states, marker.get("ports") if marker else None)
    marker_digest = marker.get("applied_config_sha256") if marker else None
    # If some containers are running, recreate the stack so a pending
    # configuration change or an unhealthy component is actually replaced.
    if containers_running(states) and (marker_digest != current_digest
                                        or not containers_healthy(states)):
        action = "restart"
    elif containers_running(states):
        action = "restart"
    else:
        action = "start"
    jmsctl(settings, action, timeout=900, attempts=2)
    health, web, states = wait_for_service(settings)
    marker = _started_marker(settings, states, action)
    write_json(cfg.STARTED_MARKER, marker)
    return _started_observation(settings, health=health, web=web, states=states,
                                restarted=(action == "restart"), already_running=False,
                                marker=marker)


def _started_observation(settings, health, web, states, restarted,
                         already_running, marker=None):
    running = containers_running(states)
    return {
        "service": cfg.SERVICE,
        "host": settings["server_host"],
        "software_version": cfg.SOFTWARE_VERSION,
        "http_port": settings["http_port"],
        "configuration_sha256": settings["config_sha256"],
        "configuration_applied": True,
        "applied_config_sha256": (marker or {}).get("applied_config_sha256",
                                                    settings["config_sha256"]),
        "containers_running": running,
        "containers_healthy": containers_healthy(states),
        "restarted": restarted,
        "already_running": already_running,
        "health": token_health(health),
        "web": web if web is not True else {"status": True},
    }


def _started_marker(settings, states, action):
    return {
        "schema_version": 1,
        "name": "jumpserver",
        "software_version": cfg.SOFTWARE_VERSION,
        "image_version": cfg.IMAGE_VERSION,
        "installer_sha256": cfg.INSTALLER_SHA256,
        "applied_config_sha256": settings["config_sha256"],
        "docker_config_sha256": cfg.docker_profile(settings)[1],
        "started_at": now(),
        "action": action,
        "ports": settings["ports"],
        "containers": {name: {"running": item.get("running"),
                              "health": item.get("health"),
                              "image": item.get("image")}
                       for name, item in states.items()},
    }


def token_health(value):
    if isinstance(value, dict):
        return value
    return {"status": bool(value)}


def ensure_docker_active(settings):
    code, state = systemctl(settings, ["is-active", cfg.DOCKER_UNIT_NAME])
    if code != 0 or state.strip() != "active":
        systemctl(settings, ["daemon-reload"], check=True)
        systemctl(settings, ["enable", cfg.DOCKER_UNIT_NAME], timeout=30, check=True)
        systemctl(settings, ["start", cfg.DOCKER_UNIT_NAME], timeout=120, check=True)
        wait_for_docker(settings)


def stop(settings):
    require_platform()
    require_local(settings, "stop")
    receipt = installed_receipt()
    cfg.preflight_receipt_consistency(settings, receipt)
    ensure_docker_active(settings)
    jmsctl(settings, "stop", timeout=900, attempts=1)
    states = container_states(settings)
    if containers_running(states):
        raise CheckFailure({
            "stage": "stop",
            "host": settings["server_host"],
            "configuration_error": "JumpServer components are still running after stop",
        })
    marker = Path(cfg.STARTED_MARKER)
    if marker.exists():
        refuse_links(marker)
        marker.unlink()
    return {
        "service": cfg.SERVICE,
        "host": settings["server_host"],
        "stopped": True,
        "containers_running": False,
        "data_preserved": Path(settings["volume_dir"]).is_dir(),
    }


def status(settings):
    require_platform()
    require_local(settings, "status")
    installed_receipt()
    code, state = systemctl(settings, ["is-active", cfg.DOCKER_UNIT_NAME])
    if code != 0 or state.strip() != "active":
        raise RuntimeError("JumpServer Docker daemon is not active")
    states = container_states(settings)
    if not containers_running(states):
        raise RuntimeError("JumpServer containers are not all running")
    marker = read_json(cfg.STARTED_MARKER, required=False)
    applied = bool(marker and marker.get("applied_config_sha256") == settings["config_sha256"])
    return {
        "service": cfg.SERVICE,
        "host": settings["server_host"],
        "software_version": cfg.SOFTWARE_VERSION,
        "configuration_applied": applied,
        "configuration_sha256": settings["config_sha256"],
        "containers_running": True,
        "containers_healthy": containers_healthy(states),
    }


def check_app_local(settings):
    require_shared_volume(settings)
    receipt = installed_receipt()
    cfg.preflight_receipt_consistency(settings, receipt)
    code, state = systemctl(settings, ["is-active", cfg.DOCKER_UNIT_NAME])
    if code != 0 or state.strip() != "active":
        raise CheckFailure({
            "stage": "docker", "host": settings["server_host"],
            "configuration_error": "JumpServer Docker daemon is not active"})
    desired_docker = cfg.docker_profile(settings)[1]
    applied_docker = None
    applied_path = Path(cfg.DOCKER_APPLIED_HASH)
    if applied_path.is_file():
        applied_docker = read_text(applied_path, 4096).strip()
    if applied_docker != desired_docker:
        raise CheckFailure({
            "stage": "docker", "host": settings["server_host"],
            "configuration_error": "Docker daemon configuration is saved but not applied"})
    images = verify_receipt_images(settings, receipt)
    read_installed_config(settings)
    states = container_states(settings)
    if not containers_healthy(states):
        raise CheckFailure({
            "stage": "containers", "host": settings["server_host"],
            "configuration_error": "JumpServer containers are not all running and healthy"})
    marker = read_json(cfg.STARTED_MARKER, required=False)
    if marker is None:
        raise CheckFailure({
            "stage": "configuration", "host": settings["server_host"],
            "configuration_error": "JumpServer has no Ambari start marker"})
    if marker.get("applied_config_sha256") != settings["config_sha256"]:
        raise CheckFailure({
            "stage": "configuration", "host": settings["server_host"],
            "configuration_error": "JumpServer configuration is saved but not restarted"})
    if marker.get("software_version") != cfg.SOFTWARE_VERSION:
        raise CheckFailure({
            "stage": "version", "host": settings["server_host"],
            "configuration_error": "JumpServer start marker has an unexpected software version"})
    return {
        "configuration_applied": True,
        "applied_config_sha256": marker.get("applied_config_sha256"),
        "containers_running": True,
        "containers_healthy": True,
        "images": images,
        "container_count": len(states),
    }


def check(settings):
    require_platform()
    require_component(settings, {"server", "check"})
    servers = {}
    for host in settings["server_hosts"]:
        health = health_status(host, settings["http_port"])
        web = web_status(host, settings["http_port"])
        servers[host] = {
            "health": health,
            "web": web if web is not True else {"status": True},
        }
    data_ports = {}
    for port in settings["data_ports"]:
        if not tcp_reachable(settings["data_host"], port):
            raise CheckFailure({
                "stage": "data", "host": settings["data_host"],
                "configuration_error": "JumpServer data host %s is not reachable on port %s"
                                       % (settings["data_host"], port)})
        data_ports[str(port)] = True
    result_value = {
        "service": cfg.SERVICE,
        "host": settings["server_host"],
        "software_version": cfg.SOFTWARE_VERSION,
        "http_port": settings["http_port"],
        "server_hosts": settings["server_hosts"],
        "servers": servers,
        "data_host": settings["data_host"],
        "data_ports": data_ports,
        "configuration_applied": False,
        "local_state_checked": settings["local_role"] in {"server", "data"},
        "local_role": settings["local_role"],
    }
    if settings["local_role"] == "server":
        local = check_app_local(settings)
        result_value.update({
            "local_server": local,
            "configuration_applied": local["configuration_applied"],
        })
    elif settings["local_role"] == "data":
        local = check_data_local(settings)
        result_value.update({
            "local_data": local,
        })
    return result_value


def version(settings):
    require_platform()
    require_local(settings, "version")
    require_component(settings, {"server", "check"})
    receipt = installed_receipt()
    cfg.preflight_receipt_consistency(settings, receipt)
    code, state = systemctl(settings, ["is-active", cfg.DOCKER_UNIT_NAME])
    if code != 0 or state.strip() != "active":
        raise CheckFailure({
            "stage": "version",
            "host": settings["server_host"],
            "configuration_error": "JumpServer Docker daemon is not active",
        })
    images = verify_receipt_images(settings, receipt)
    states = container_states(settings)
    return {
        "service": cfg.SERVICE,
        "host": settings["server_host"],
        "software_version": cfg.SOFTWARE_VERSION,
        "image_version": cfg.IMAGE_VERSION,
        "installer_version": receipt.get("installer_version"),
        "installer_sha256": receipt.get("installer_sha256"),
        "docker_version": receipt.get("docker_version"),
        "compose_version": receipt.get("compose_version"),
        "images": images,
        "containers_running": containers_running(states),
        "installed_at": receipt.get("installed_at"),
    }


def data_environment(settings):
    environment = command_environment(settings)
    values = settings["config_values"]
    environment.update({
        "VOLUME_DIR": settings["data_volume_dir"],
        "CONFIG_DIR": cfg.DATA_CONFIG_DIR,
        "DB_NAME": values["DB_NAME"],
        "DB_USER": values["DB_USER"],
        "DB_PASSWORD": settings["db_password"],
        "REDIS_PASSWORD": settings["redis_password"],
        "REDIS_PORT": "6379",
        "POSTGRESQL_EXPOSE_HOST": settings["db_expose_host"],
        "POSTGRESQL_EXPOSE_PORT": str(settings["db_expose_port"]),
        "REDIS_EXPOSE_PORT": str(settings["redis_expose_port"]),
        "DOCKER_SUBNET": values["DOCKER_SUBNET"],
        "DOCKER_EXECUTOR_SUBNET": values["DOCKER_EXECUTOR_SUBNET"],
        "TZ": values["TZ"],
        "COMPOSE_PROJECT_NAME": "jms",
        "AUTO_INSTALL": "1",
    })
    return environment


def ensure_data_directories(settings):
    ensure_directory(cfg.CACHE_DIR, 0o700)
    ensure_directory(cfg.STATE_DIR, 0o700)
    ensure_directory(cfg.LOG_DIR, 0o700)
    ensure_directory(cfg.ROOT, 0o755)
    ensure_directory(cfg.CONFIG_ROOT, 0o700)
    ensure_directory(cfg.DATA_CONFIG_DIR, 0o700)
    ensure_directory(Path(cfg.DATA_CONFIG_DIR) / "redis", 0o700)
    ensure_directory(settings["data_volume_dir"], 0o700)
    ensure_directory(settings["docker_dir"], 0o700)


def ensure_data_files(settings):
    source = Path(cfg.INSTALLER_DIR) / "config_init" / "redis" / "redis.conf"
    if not source.is_file():
        raise RuntimeError("JumpServer installer is missing its Redis configuration")
    target = Path(cfg.DATA_REDIS_CONF)
    desired = read_text(source, 64 * 1024)
    changed = not target.exists() or read_text(target, 64 * 1024) != desired
    if changed:
        atomic_write(target, desired, 0o644)


def ensure_data_image(settings, image, timeout=1800):
    code, output, error = docker_cli(
        settings, ["image", "inspect", "--format", "{{.Id}}", image],
        timeout=30, check=False)
    if code == 0 and re.fullmatch(r"sha256:[a-f0-9]{64}", output):
        return
    for attempt in range(1, 4):
        code, output, error = docker_cli(
            settings, ["pull", image], timeout=timeout, check=False)
        if code == 0:
            return
        time.sleep(5 * attempt)
    raise RuntimeError("Docker image pull failed: " + image)


def data_compose(settings, args, timeout=1800, name="data-compose"):
    compose_dir = Path(cfg.INSTALLER_DIR) / "compose"
    command = [str(Path(cfg.DOCKER_BIN_DIR) / "docker"), "compose", "-p", "jms"]
    for filename in (
            "network.yml", "postgresql.yml", "postgresql.port.yml",
            "redis.yml", "redis.port.yml"):
        path = compose_dir / filename
        if not path.is_file():
            raise RuntimeError("JumpServer installer Compose file is missing: " + filename)
        command += ["-f", str(path)]
    command += list(args)
    run_logged(command, timeout, data_environment(settings), cfg.INSTALLER_DIR, name)


def wait_for_data_containers(settings, timeout=300):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        states = container_states(settings, cfg.DATA_CONTAINER_NAMES)
        if containers_healthy(states):
            if all(tcp_reachable(settings["data_host"], port)
                   for port in settings["data_ports"]):
                return states
            last = "JumpServer data ports are not reachable yet"
        else:
            last = "JumpServer data containers are not all healthy yet"
        time.sleep(5)
    raise CheckFailure({
        "stage": "data-start",
        "host": settings["data_host"],
        "configuration_error": "JumpServer data did not become healthy within %d seconds: %s"
                               % (timeout, (last or "unknown reason")[:400]),
    })


def verify_data_credentials(settings, receipt):
    for field, setting in (
            ("db_password_sha256", "db_password"),
            ("redis_password_sha256", "redis_password")):
        stored = receipt.get(field)
        if stored and stored != sha256_text(settings[setting]):
            raise ConfigurationError(
                "Changing the installed %s requires manual database/cache rotation; "
                "this definition refuses to restart with an unapplied credential" % setting)


def installed_data_receipt():
    receipt = read_json(cfg.DATA_INSTALL_RECEIPT, required=False)
    if receipt is None:
        raise RuntimeError("JumpServer data is not installed by this service definition")
    if (receipt.get("schema_version") != 1
            or receipt.get("name") != "jumpserver-data"
            or receipt.get("software_version") != cfg.SOFTWARE_VERSION
            or receipt.get("installer_sha256") != cfg.INSTALLER_SHA256):
        raise RuntimeError("JumpServer data installation receipt belongs to another definition")
    return receipt


def _data_observation(settings, images, states, marker, restarted=False,
                      already_running=False):
    return {
        "service": cfg.SERVICE,
        "component": "data",
        "host": settings["server_host"],
        "data_host": settings["data_host"],
        "software_version": cfg.SOFTWARE_VERSION,
        "configuration_sha256": settings["data_sha256"],
        "configuration_applied": True,
        "applied_config_sha256": marker.get("applied_config_sha256"),
        "containers_running": containers_running(states),
        "containers_healthy": containers_healthy(states),
        "restarted": restarted,
        "already_running": already_running,
        "images": images,
        "ports": settings["data_ports"],
    }


def _data_started_marker(settings, states, action):
    return {
        "schema_version": 1,
        "name": "jumpserver-data",
        "software_version": cfg.SOFTWARE_VERSION,
        "installer_sha256": cfg.INSTALLER_SHA256,
        "applied_config_sha256": settings["data_sha256"],
        "docker_config_sha256": cfg.docker_profile(settings)[1],
        "started_at": now(),
        "action": action,
        "ports": settings["data_ports"],
        "containers": {name: {"running": item.get("running"),
                              "health": item.get("health"),
                              "image": item.get("image")}
                       for name, item in states.items()},
    }


def install_data(settings):
    require_platform()
    require_component(settings, {"data"})
    require_local(settings, "install")
    preflight_unmanaged()
    preflight_existing_docker()
    ensure_data_directories(settings)
    ensure_docker_installed(settings)
    apply_docker(settings)
    ensure_installer(settings)
    ensure_data_files(settings)
    for image in cfg.DATA_IMAGE_REFS:
        ensure_data_image(settings, image)
    images = image_ids(settings, cfg.DATA_IMAGE_REFS)
    existing = read_json(cfg.DATA_INSTALL_RECEIPT, required=False)
    installed = existing is not None
    if installed:
        existing = installed_data_receipt()
        cfg.preflight_data_receipt_consistency(settings, existing)
        verify_data_credentials(settings, existing)
        images = verify_receipt_images(settings, existing, cfg.DATA_IMAGE_REFS)
    states = container_states(settings, cfg.DATA_CONTAINER_NAMES)
    marker = read_json(cfg.DATA_STARTED_MARKER, required=False)
    check_ports(settings, states, marker.get("ports") if marker else None,
                ports=settings["data_ports"], stage="data")
    data_compose(settings, ["up", "-d"], timeout=1800, name="data-install")
    states = wait_for_data_containers(settings)
    if not installed:
        receipt = {
            "schema_version": 1,
            "name": "jumpserver-data",
            "software_version": cfg.SOFTWARE_VERSION,
            "installer_version": cfg.INSTALLER_VERSION,
            "installer_sha256": cfg.INSTALLER_SHA256,
            "package_version": cfg.PACKAGE_VERSION,
            "docker_version": cfg.DOCKER_VERSION,
            "compose_version": cfg.COMPOSE_VERSION,
            "images": images,
            "data_volume_dir": settings["data_volume_dir"],
            "docker_dir": settings["docker_dir"],
            "db_password_sha256": sha256_text(settings["db_password"]),
            "redis_password_sha256": sha256_text(settings["redis_password"]),
            "installed_at": now(),
        }
        write_json(cfg.DATA_INSTALL_RECEIPT, receipt)
    marker = _data_started_marker(settings, states, "install")
    write_json(cfg.DATA_STARTED_MARKER, marker)
    return _data_observation(settings, images, states, marker,
                             already_running=installed)


def configure_data(settings):
    require_platform()
    require_component(settings, {"data"})
    require_local(settings, "configure")
    receipt = installed_data_receipt()
    cfg.preflight_data_receipt_consistency(settings, receipt)
    verify_data_credentials(settings, receipt)
    ensure_data_directories(settings)
    ensure_data_files(settings)
    install_docker_configuration(settings)
    install_docker_unit()
    return {
        "service": cfg.SERVICE,
        "component": "data",
        "host": settings["server_host"],
        "configuration_sha256": settings["data_sha256"],
        "configuration_applied": False,
        "restart_required": True,
    }


def start_data(settings):
    require_platform()
    require_component(settings, {"data"})
    require_local(settings, "start")
    receipt = installed_data_receipt()
    cfg.preflight_data_receipt_consistency(settings, receipt)
    verify_data_credentials(settings, receipt)
    ensure_data_files(settings)
    apply_docker(settings)
    states = container_states(settings, cfg.DATA_CONTAINER_NAMES)
    marker = read_json(cfg.DATA_STARTED_MARKER, required=False)
    current_digest = settings["data_sha256"]
    if containers_healthy(states):
        if (marker and marker.get("applied_config_sha256") == current_digest
                and all(tcp_reachable(settings["data_host"], port)
                        for port in settings["data_ports"])):
            return _data_observation(settings, receipt.get("images", {}), states,
                                     marker, already_running=True)
    check_ports(settings, states, marker.get("ports") if marker else None,
                ports=settings["data_ports"], stage="data-start")
    data_compose(settings, ["up", "-d"], timeout=1800, name="data-start")
    states = wait_for_data_containers(settings)
    marker = _data_started_marker(settings, states, "start")
    write_json(cfg.DATA_STARTED_MARKER, marker)
    return _data_observation(settings, receipt.get("images", {}), states, marker)


def stop_data(settings):
    require_platform()
    require_component(settings, {"data"})
    require_local(settings, "stop")
    receipt = installed_data_receipt()
    cfg.preflight_data_receipt_consistency(settings, receipt)
    ensure_docker_active(settings)
    data_compose(settings, ["down"], timeout=600, name="data-stop")
    states = container_states(settings, cfg.DATA_CONTAINER_NAMES)
    if containers_running(states):
        raise CheckFailure({
            "stage": "stop", "host": settings["server_host"],
            "configuration_error": "JumpServer data containers are still running after stop"})
    marker = Path(cfg.DATA_STARTED_MARKER)
    if marker.exists():
        refuse_links(marker)
        marker.unlink()
    return {
        "service": cfg.SERVICE,
        "component": "data",
        "host": settings["server_host"],
        "stopped": True,
        "containers_running": False,
        "data_preserved": Path(settings["data_volume_dir"]).is_dir(),
    }


def status_data(settings):
    require_platform()
    require_component(settings, {"data"})
    require_local(settings, "status")
    receipt = installed_data_receipt()
    cfg.preflight_data_receipt_consistency(settings, receipt)
    code, state = systemctl(settings, ["is-active", cfg.DOCKER_UNIT_NAME])
    if code != 0 or state.strip() != "active":
        raise RuntimeError("JumpServer Docker daemon is not active")
    states = container_states(settings, cfg.DATA_CONTAINER_NAMES)
    if not containers_running(states):
        raise RuntimeError("JumpServer data containers are not all running")
    marker = read_json(cfg.DATA_STARTED_MARKER, required=False)
    applied = bool(marker and marker.get("applied_config_sha256") == settings["data_sha256"])
    return {
        "service": cfg.SERVICE,
        "component": "data",
        "host": settings["server_host"],
        "configuration_applied": applied,
        "configuration_sha256": settings["data_sha256"],
        "containers_running": True,
        "containers_healthy": containers_healthy(states),
        "ports": settings["data_ports"],
    }


def check_data_local(settings):
    receipt = installed_data_receipt()
    cfg.preflight_data_receipt_consistency(settings, receipt)
    verify_data_credentials(settings, receipt)
    code, state = systemctl(settings, ["is-active", cfg.DOCKER_UNIT_NAME])
    if code != 0 or state.strip() != "active":
        raise CheckFailure({
            "stage": "docker", "host": settings["server_host"],
            "configuration_error": "JumpServer data Docker daemon is not active"})
    desired_docker = cfg.docker_profile(settings)[1]
    applied_path = Path(cfg.DOCKER_APPLIED_HASH)
    applied_docker = read_text(applied_path, 4096).strip() if applied_path.is_file() else None
    if applied_docker != desired_docker:
        raise CheckFailure({
            "stage": "docker", "host": settings["server_host"],
            "configuration_error": "JumpServer data Docker daemon configuration is saved but not applied"})
    images = verify_receipt_images(settings, receipt, cfg.DATA_IMAGE_REFS)
    states = container_states(settings, cfg.DATA_CONTAINER_NAMES)
    if not containers_healthy(states):
        raise CheckFailure({
            "stage": "containers", "host": settings["server_host"],
            "configuration_error": "JumpServer data containers are not all running and healthy"})
    marker = read_json(cfg.DATA_STARTED_MARKER, required=False)
    if marker is None:
        raise CheckFailure({
            "stage": "configuration", "host": settings["server_host"],
            "configuration_error": "JumpServer data has no Ambari start marker"})
    if marker.get("applied_config_sha256") != settings["data_sha256"]:
        raise CheckFailure({
            "stage": "configuration", "host": settings["server_host"],
            "configuration_error": "JumpServer data configuration is saved but not restarted"})
    for port in settings["data_ports"]:
        if not tcp_reachable(settings["data_host"], port):
            raise CheckFailure({
                "stage": "data", "host": settings["server_host"],
                "configuration_error": "JumpServer data port %s is not reachable" % port})
    return {
        "configuration_applied": True,
        "applied_config_sha256": marker.get("applied_config_sha256"),
        "containers_running": True,
        "containers_healthy": True,
        "images": images,
        "ports": settings["data_ports"],
        "container_count": len(states),
    }


def version_data(settings):
    require_platform()
    require_component(settings, {"data"})
    require_local(settings, "version")
    receipt = installed_data_receipt()
    cfg.preflight_data_receipt_consistency(settings, receipt)
    verify_data_credentials(settings, receipt)
    code, state = systemctl(settings, ["is-active", cfg.DOCKER_UNIT_NAME])
    if code != 0 or state.strip() != "active":
        raise CheckFailure({
            "stage": "version", "host": settings["server_host"],
            "configuration_error": "JumpServer data Docker daemon is not active"})
    images = verify_receipt_images(settings, receipt, cfg.DATA_IMAGE_REFS)
    states = container_states(settings, cfg.DATA_CONTAINER_NAMES)
    return {
        "service": cfg.SERVICE,
        "component": "data",
        "host": settings["server_host"],
        "software_version": cfg.SOFTWARE_VERSION,
        "installer_version": receipt.get("installer_version"),
        "installer_sha256": receipt.get("installer_sha256"),
        "docker_version": receipt.get("docker_version"),
        "compose_version": receipt.get("compose_version"),
        "images": images,
        "containers_running": containers_running(states),
        "installed_at": receipt.get("installed_at"),
    }


def describe(error):
    if isinstance(error, CheckFailure):
        observation = dict(error.observation)
    else:
        observation = {"error_type": type(error).__name__}
        message = str(error).strip()
        if message:
            observation["configuration_error"] = message[:600]
    observation.setdefault("error_type", type(error).__name__)
    if "configuration_error" not in observation:
        observation["configuration_error"] = "JumpServer operation failed"
    return observation


def execute(request):
    action = request["action"]
    parameters = request["parameters"]
    role = parameters.get("component")
    if role not in {"server", "data", "check"}:
        raise ConfigurationError("Unknown JUMPSERVER component role")
    settings = cfg.parse_parameters(parameters)
    if role == "data":
        if action == "install":
            return install_data(settings)
        if action == "configure":
            return configure_data(settings)
        if action == "start":
            return start_data(settings)
        if action == "stop":
            return stop_data(settings)
        if action == "status":
            return status_data(settings)
        if action == "check":
            return check_data_local(settings)
        if action == "version":
            return version_data(settings)
        raise ConfigurationError("Unsupported JUMPSERVER_DATA action")
    if action == "check":
        return check(settings)
    if action == "version":
        return version(settings)
    if role != "server":
        raise ConfigurationError("Only JUMPSERVER_SERVER can perform this action")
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
    raise ConfigurationError("Unsupported JUMPSERVER action")


def main():
    request = validate_request(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    try:
        observed = execute(request)
        value = result(request, "APPLIED", observed)
        atomic_json(sys.argv[2], value)
    except Exception as error:
        value = result(request, "UNRESOLVED", describe(error))
        atomic_json(sys.argv[2], value)
        raise SystemExit(1)


if __name__ == "__main__":
    main()

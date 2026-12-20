"""Ambari HAI Platform lifecycle runtime.

Runs the pinned official HAI Platform all-in-one image with a private Docker
daemon on the HAIPLATFORM_SERVER host.  Kubernetes (through a supplied
kubeconfig) and the shared filesystem are external deployment prerequisites.
Only the structured observations are returned to Ambari; credentials remain in
mode-0600 native configuration files and are never echoed.
"""

import grp
import hashlib
import http.client
import json
import os
import platform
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

import haiplatform_config as cfg
from managed_runtime import result
from native_config import ConfigurationError
from observations import atomic_json, platform_identity, validate_request

VERSION = cfg.PACKAGE_VERSION
SOFTWARE_VERSION = cfg.SOFTWARE_VERSION
MAX_ARTIFACT = 160 * 1024 * 1024
MAX_DOCKER_EXPANDED = 700 * 1024 * 1024
MAX_CONFIG = 1024 * 1024
START_TIMEOUT = 900
STOP_TIMEOUT = 300
INSTALL_TIMEOUT = 1800


class CheckFailure(Exception):
    """A bounded, credential-free service observation error."""

    def __init__(self, observation, message=None):
        self.observation = dict(observation)
        if message:
            self.observation.setdefault("configuration_error", message[:600])
        super(CheckFailure, self).__init__(
            self.observation.get("configuration_error", "HAI Platform check failed"))


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def sha256_text(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def refuse_links(path):
    current = Path(path)
    for candidate in (current,) + tuple(current.parents):
        if candidate.is_symlink():
            raise RuntimeError("Managed path must not traverse symbolic links")


def ensure_directory(path, mode=0o700):
    path = Path(path)
    refuse_links(path)
    if path.exists() and not path.is_dir():
        raise RuntimeError("Managed path is not a directory: " + str(path))
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(str(path), mode)
    return path


def atomic_write(path, text, mode=0o600):
    path = Path(path)
    refuse_links(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        prefix=".ambari-haiplatform-", dir=str(path.parent))
    try:
        os.fchmod(descriptor, mode)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(text.encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, str(path))
        os.chmod(str(path), mode)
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


def require_platform():
    if platform.system() != "Linux" or platform.machine() not in ("x86_64", "amd64"):
        raise RuntimeError("This HAI Platform definition supports only Linux x86_64")
    if platform_identity() != ("rocky", "8"):
        raise RuntimeError("This HAI Platform definition supports only Rocky Linux 8")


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


def port_in_use(port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("0.0.0.0", int(port)))
        return False
    except OSError:
        return True
    finally:
        sock.close()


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


def run_logged(args, timeout, environment, cwd, name):
    path = Path(cfg.LOG_DIR) / (name + ".log")
    ensure_directory(cfg.LOG_DIR, 0o700)
    with path.open("ab") as stream:
        os.chmod(str(path), 0o600)
        stream.write(("\n----- " + now() + " -----\n").encode("utf-8"))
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
            raise RuntimeError(
                "Command timed out after %d seconds; see %s" % (timeout, str(path)))
    if code != 0:
        raise RuntimeError(
            "Command failed with exit code %d; see %s" % (code, str(path)))
    return code


def command_environment(settings=None):
    environment = dict(os.environ)
    environment["PATH"] = cfg.DOCKER_BIN_DIR + ":" + environment.get(
        "PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin")
    environment["DOCKER_HOST"] = cfg.DOCKER_HOST
    environment["DOCKER_CONFIG"] = cfg.DOCKER_CONFIG_DIR
    environment.setdefault("HOME", "/root")
    return environment


def docker_cli(settings, args, timeout=120, check=True):
    command = [str(Path(cfg.DOCKER_BIN_DIR) / "docker")] + list(args)
    code, output, error = run_capture(
        command, timeout=timeout, environment=command_environment(settings))
    if check and code != 0:
        raise RuntimeError(
            "Docker command failed (%s) with exit code %d"
            % (" ".join(args[:2]), code))
    return code, output.strip(), error.strip()


def systemctl(settings, args, timeout=120, check=False):
    code, output, error = run_capture(
        ["systemctl"] + list(args), timeout=timeout,
        environment=command_environment(settings))
    if check and code != 0:
        raise RuntimeError(
            "systemctl %s failed with exit code %d"
            % (" ".join(args[:2]), code))
    return code, output.strip()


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
                url, headers={"User-Agent": "ambari-haiplatform-mpack"})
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


def docker_configuration(settings):
    config = {
        "data-root": cfg.STATE_DIR + "/docker",
        "features": {"containerd-snapshotter": True},
        "storage-driver": "native",
        "log-driver": "json-file",
        "log-opts": {"max-size": "10m", "max-file": "3"},
        "live-restore": True,
        "iptables": True,
        "ip-forward": True,
        "bridge": "none",
    }
    if settings.get("registry_mirrors"):
        config["registry-mirrors"] = list(settings["registry_mirrors"])
    if settings.get("insecure_registries"):
        config["insecure-registries"] = list(settings["insecure_registries"])
    return config


def docker_profile(settings):
    config = docker_configuration(settings)
    payload = json.dumps(config, sort_keys=True, separators=(",", ":"))
    return config, hashlib.sha256(payload.encode("utf-8")).hexdigest()


def docker_unit_text():
    return """# Managed by the Ambari HAIPLATFORM management pack.
[Unit]
Description=Ambari HAI Platform private Docker daemon
After=network-online.target ambari-haiplatform-containerd.service
Wants=network-online.target
Requires=ambari-haiplatform-containerd.service

[Service]
Type=notify
Environment=PATH=%(bin)s:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
ExecStart=%(bin)s/dockerd --config-file=%(config)s --host=%(host)s --exec-root=%(exec_root)s --pidfile=%(pidfile)s --containerd=%(containerd)s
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
""" % {
        "bin": cfg.DOCKER_BIN_DIR,
        "config": cfg.DOCKER_DAEMON_CONFIG,
        "host": cfg.DOCKER_HOST,
        "exec_root": cfg.DOCKER_EXEC_ROOT,
        "pidfile": cfg.DOCKER_PIDFILE,
        "containerd": cfg.CONTAINERD_SOCKET,
    }


def containerd_configuration_text():
    return """version = 2
root = '%(root)s'
state = '%(state)s'
disabled_plugins = ['io.containerd.grpc.v1.cri']

[grpc]
  address = '%(socket)s'

[debug]
  address = '%(debug_socket)s'

[plugins."io.containerd.transfer.v1.local"]
  unpack_config = [{ platform = "linux/amd64", snapshotter = "native", differ = "walking" }]
""" % {
        "root": cfg.CONTAINERD_ROOT,
        "state": cfg.CONTAINERD_STATE_DIR,
        "socket": cfg.CONTAINERD_SOCKET,
        "debug_socket": cfg.CONTAINERD_STATE_DIR + "/containerd-debug.sock",
    }


def containerd_unit_text():
    return """# Managed by the Ambari HAIPLATFORM management pack.
[Unit]
Description=Ambari HAI Platform private containerd daemon
After=network-online.target
Wants=network-online.target
Before=ambari-haiplatform-docker.service

[Service]
Type=notify
ExecStartPre=/bin/mkdir -p %(state)s %(root)s
ExecStart=%(bin)s/containerd --config %(config)s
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
""" % {
        "bin": cfg.DOCKER_BIN_DIR,
        "config": cfg.CONTAINERD_CONFIG,
        "state": cfg.CONTAINERD_STATE_DIR,
        "root": cfg.CONTAINERD_ROOT,
    }


def containerd_desired_hash():
    return sha256_text(containerd_configuration_text() + "\n" + containerd_unit_text())


def docker_desired_hash(settings):
    return sha256_text(
        json.dumps(docker_configuration(settings), sort_keys=True) + "\n"
        + docker_unit_text() + "\n"
        + containerd_configuration_text() + "\n" + containerd_unit_text())


def install_containerd_configuration():
    ensure_directory(cfg.CONTAINERD_ROOT, 0o700)
    ensure_directory(cfg.CONTAINERD_STATE_DIR, 0o700)
    path = Path(cfg.CONTAINERD_CONFIG)
    marker = read_json(cfg.CONTAINERD_OWNERSHIP_MARKER, required=False)
    refuse_links(path)
    text = containerd_configuration_text()
    if path.exists():
        if (marker is None or marker.get("managed") is not True
                or marker.get("name") != "containerd"
                or marker.get("sha256") != sha256_file(path)):
            raise RuntimeError(
                "Existing HAI Platform containerd configuration is not managed by this package")
    elif marker is not None:
        Path(cfg.CONTAINERD_OWNERSHIP_MARKER).unlink()
        marker = None
    if not path.exists() or read_text(path, 1024 * 1024) != text:
        atomic_write(path, text, 0o600)
    write_json(cfg.CONTAINERD_OWNERSHIP_MARKER, {
        "managed": True, "name": "containerd", "sha256": sha256_text(text)})
    return text


def install_containerd_unit():
    path = Path(cfg.CONTAINERD_UNIT)
    text = containerd_unit_text()
    if path.exists():
        existing = read_text(path, 64 * 1024)
        if "# Managed by the Ambari HAIPLATFORM management pack." not in existing:
            raise RuntimeError(
                "Existing HAI Platform containerd unit is not managed by this package")
        if existing == text:
            return
    atomic_write(path, text, 0o644)


def wait_for_containerd(settings, timeout=120):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        code, state = systemctl(settings, ["is-active", cfg.CONTAINERD_UNIT_NAME])
        if code == 0 and state.strip() == "active" and Path(cfg.CONTAINERD_SOCKET).exists():
            return True
        time.sleep(2)
    raise RuntimeError("HAI Platform containerd daemon did not become ready")


def apply_containerd(settings):
    install_containerd_configuration()
    install_containerd_unit()
    desired = containerd_desired_hash()
    applied_path = Path(cfg.CONTAINERD_APPLIED_HASH)
    applied = None
    if applied_path.is_file():
        applied = read_text(applied_path, 4096).strip()
    systemctl(settings, ["daemon-reload"], check=True)
    code, state = systemctl(settings, ["is-active", cfg.CONTAINERD_UNIT_NAME])
    active = code == 0 and state.strip() == "active"
    if not active:
        systemctl(settings, ["enable", cfg.CONTAINERD_UNIT_NAME], timeout=30, check=True)
        systemctl(settings, ["start", cfg.CONTAINERD_UNIT_NAME], timeout=120, check=True)
    elif applied != desired:
        systemctl(settings, ["restart", cfg.CONTAINERD_UNIT_NAME], timeout=180, check=True)
    wait_for_containerd(settings)
    atomic_write(applied_path, desired + "\n", 0o600)
    return {"containerd_config_sha256": desired}


def install_docker_configuration(settings):
    config, digest = docker_profile(settings)
    path = Path(cfg.DOCKER_DAEMON_CONFIG)
    marker = read_json(cfg.DOCKER_OWNERSHIP_MARKER, required=False)
    refuse_links(path)
    if path.exists():
        if (marker is None or marker.get("managed") is not True
                or marker.get("name") != "haiplatform"
                or marker.get("sha256") != sha256_file(path)):
            raise RuntimeError(
                "Existing HAI Platform Docker configuration is not managed by this package")
    elif marker is not None:
        Path(cfg.DOCKER_OWNERSHIP_MARKER).unlink()
        marker = None
    desired_text = json.dumps(config, sort_keys=True, indent=2) + "\n"
    changed = not path.exists() or read_text(path, 1024 * 1024) != desired_text
    if changed:
        atomic_write(path, desired_text, 0o600)
    write_json(cfg.DOCKER_OWNERSHIP_MARKER, {
        "managed": True, "name": "haiplatform",
        "sha256": sha256_text(desired_text),
        "profile_sha256": digest})
    return digest, changed


def install_docker_unit():
    path = Path(cfg.DOCKER_UNIT)
    text = docker_unit_text()
    if path.exists():
        existing = read_text(path, 64 * 1024)
        if "# Managed by the Ambari HAIPLATFORM management pack." not in existing:
            raise RuntimeError(
                "Existing HAI Platform Docker unit is not managed by this package")
        if existing == text:
            return
    atomic_write(path, text, 0o644)


def wait_for_docker(settings, timeout=120):
    deadline = time.monotonic() + timeout
    last = "Docker daemon did not start"
    while time.monotonic() < deadline:
        code, output, error = docker_cli(
            settings, ["version", "--format", "{{.Server.Version}}"],
            timeout=20, check=False)
        if code == 0 and output.strip():
            version = output.strip()
            if version != cfg.DOCKER_VERSION:
                raise RuntimeError("Unsupported Docker Server version: " + version)
            code, root, error = docker_cli(
                settings, ["info", "--format", "{{.DockerRootDir}}"],
                timeout=20, check=False)
            if code == 0 and root.strip().rstrip("/") != (cfg.STATE_DIR + "/docker").rstrip("/"):
                raise RuntimeError("Docker daemon is using an unexpected data-root")
            code, driver, error = docker_cli(
                settings, ["info", "--format", "{{.Driver}}"],
                timeout=20, check=False)
            if code == 0 and driver.strip() != "native":
                raise RuntimeError("Docker daemon is using an unexpected storage driver")
            code, compose, error = docker_cli(
                settings, ["compose", "version"], timeout=20, check=False)
            if code == 0 and cfg.COMPOSE_VERSION.lstrip("v") in compose:
                return version
            last = "Docker Compose plugin is not available"
        else:
            last = "Docker daemon is not reachable"
        time.sleep(2)
    raise RuntimeError(last)


def apply_docker(settings):
    apply_containerd(settings)
    desired_config, _ = install_docker_configuration(settings)
    install_docker_unit()
    desired = docker_desired_hash(settings)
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


def ensure_docker_installed(settings):
    refuse_links(cfg.ROOT)
    ensure_directory(cfg.ROOT, 0o755)
    ensure_directory(cfg.CACHE_DIR, 0o700)
    ensure_directory(cfg.STATE_DIR, 0o700)
    ensure_directory(cfg.CONTAINERD_ROOT, 0o700)
    ensure_directory(cfg.CONTAINERD_STATE_DIR, 0o700)
    ensure_directory(cfg.CONFIG_ROOT, 0o700)
    ensure_directory(cfg.DOCKER_CONFIG_DIR, 0o700)
    docker_archive = download_artifact(
        settings["docker_url"], Path(cfg.CACHE_DIR) / cfg.DOCKER_FILE,
        cfg.DOCKER_SHA256, cfg.DOCKER_SIZE, MAX_ARTIFACT)
    compose_binary = download_artifact(
        settings["compose_url"], Path(cfg.CACHE_DIR) / cfg.COMPOSE_FILE,
        cfg.COMPOSE_SHA256, cfg.COMPOSE_SIZE, MAX_ARTIFACT)
    target = Path(cfg.DOCKER_BIN_DIR)
    ensure_directory(target.parent, 0o755)
    refuse_links(target)
    marker = read_json(cfg.DOCKER_BIN_MARKER, required=False)
    if target.exists():
        if (marker is None or marker.get("name") != "docker"
                or marker.get("version") != cfg.DOCKER_VERSION
                or marker.get("sha256") != cfg.DOCKER_SHA256):
            raise RuntimeError(
                "Existing HAI Platform Docker installation is not managed by this package")
        if not (target / "docker").is_file() or not (target / "dockerd").is_file():
            raise RuntimeError("Existing HAI Platform Docker installation is incomplete")
    else:
        ensure_directory(Path(cfg.ROOT), 0o755)
        stage = Path(tempfile.mkdtemp(prefix=".docker-", dir=cfg.ROOT))
        try:
            extract_archive(docker_archive, stage, "docker", MAX_DOCKER_EXPANDED)
            if not (stage / "docker").is_file() or not (stage / "dockerd").is_file():
                raise RuntimeError("Docker archive does not contain the expected binaries")
            write_json(stage / ".ambari-haiplatform-docker.json", {
                "name": "docker", "version": cfg.DOCKER_VERSION,
                "sha256": cfg.DOCKER_SHA256})
            os.rename(str(stage), str(target))
        except Exception:
            shutil.rmtree(str(stage), ignore_errors=True)
            raise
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
    write_json(cfg.DOCKER_CONFIG_MARKER, {
        "name": "docker-cli", "compose_version": cfg.COMPOSE_VERSION,
        "compose_sha256": cfg.COMPOSE_SHA256})
    return {"docker_version": cfg.DOCKER_VERSION, "compose_version": cfg.COMPOSE_VERSION}


def inspect_image(settings):
    ref = settings["image_ref"]
    digest = ref.split("@", 1)[1]
    code, output, error = docker_cli(
        settings, ["image", "inspect", "--format", "{{.Id}}\n{{json .RepoDigests}}", ref],
        timeout=60, check=False)
    if code != 0 or not output:
        return None
    lines = output.splitlines()
    if len(lines) < 2:
        raise RuntimeError("Docker returned an invalid image inspection")
    image_id = lines[0].strip()
    try:
        repo_digests = json.loads(lines[1])
    except ValueError:
        raise RuntimeError("Docker returned invalid image repo digests")
    if not isinstance(repo_digests, list) or not any(
            isinstance(item, str) and item.endswith("@" + digest) for item in repo_digests):
        raise RuntimeError("Pulled HAI Platform image digest does not match the pinned digest")
    if not image_id.startswith("sha256:"):
        raise RuntimeError("Docker returned an invalid image identity")
    return {"image_ref": ref, "image_id": image_id, "repo_digests": sorted(repo_digests)}


def ensure_image(settings):
    image = inspect_image(settings)
    if image is not None:
        return image
    run_logged(
        [str(Path(cfg.DOCKER_BIN_DIR) / "docker"), "pull", settings["image_ref"]],
        INSTALL_TIMEOUT, command_environment(settings), None, "docker-pull")
    image = inspect_image(settings)
    if image is None:
        raise RuntimeError("Pinned HAI Platform image is not available after pull")
    return image


def validate_kubeconfig(path):
    path = Path(path)
    refuse_links(path)
    if not path.is_file():
        raise RuntimeError("Configured kubeconfig file is missing: " + str(path))
    data = path.read_bytes()
    if not data or len(data) > 1024 * 1024:
        raise RuntimeError("Configured kubeconfig file is empty or too large")
    text = data.decode("utf-8", "strict")
    if ("apiVersion" not in text or "clusters" not in text or "users" not in text
            or "contexts" not in text or "server:" not in text):
        raise RuntimeError("Configured kubeconfig is not a Kubernetes client configuration")
    return hashlib.sha256(data).hexdigest()


def prepare_kubeconfig(settings):
    source = Path(settings["kubeconfig_path"])
    refuse_links(source)
    if not source.is_file():
        raise RuntimeError("Configured kubeconfig file is missing: " + str(source))
    data = source.read_bytes()
    if not data or len(data) > 1024 * 1024:
        raise RuntimeError("Configured kubeconfig file is empty or too large")
    text = data.decode("utf-8", "strict")
    if ("apiVersion" not in text or "clusters" not in text or "users" not in text
            or "contexts" not in text or "server:" not in text):
        raise RuntimeError("Configured kubeconfig is not a Kubernetes client configuration")
    destination = Path(settings["kubeconfig_copy"])
    ensure_directory(Path(settings["kubeconfig_bundle_dir"]), 0o700)
    if str(destination) != str(source):
        atomic_write(destination, text, 0o600)
    return hashlib.sha256(data).hexdigest()


def kube_manifest_text(settings):
    return """apiVersion: v1
kind: Namespace
metadata:
  name: %(namespace)s
---
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRoleBinding
metadata:
  name: %(namespace)s
roleRef:
  apiGroup: rbac.authorization.k8s.io
  kind: ClusterRole
  name: cluster-admin
subjects:
- kind: ServiceAccount
  name: default
  namespace: %(namespace)s
""" % {"namespace": settings["task_namespace"]}


def kubectl(settings, args, timeout=120):
    image = inspect_image(settings)
    if image is None:
        raise RuntimeError("Pinned HAI Platform image is required for Kubernetes operations")
    command = [
        str(Path(cfg.DOCKER_BIN_DIR) / "docker"), "run", "--rm", "--pull", "never",
        "--network", "host", "--entrypoint", "/usr/local/bin/kubectl",
        "-e", "KUBECONFIG=/root/.kube/config",
        "-v", settings["kubeconfig_bundle_dir"] + ":/root/.kube:ro",
        "-v", cfg.KUBE_MANIFEST + ":/tmp/kube-apply.yaml:ro",
        settings["image_ref"],
    ] + list(args)
    code, output, error = run_capture(
        command, timeout=timeout, environment=command_environment(settings))
    if code != 0:
        raise RuntimeError("Kubernetes command failed: %s" % " ".join(args[:2]))
    return output


def ensure_kube_access(settings):
    ensure_directory(cfg.CONFIG_ROOT, 0o700)
    atomic_write(cfg.KUBE_MANIFEST, kube_manifest_text(settings), 0o600)
    kubectl(settings, ["apply", "-f", "/tmp/kube-apply.yaml"], timeout=180)
    output = kubectl(
        settings, ["get", "nodes", "-o", "json", "--request-timeout=60s"], timeout=120)
    try:
        nodes = json.loads(output)
        items = nodes.get("items") if isinstance(nodes, dict) else None
    except ValueError:
        raise RuntimeError("Kubernetes returned an invalid node list")
    if not isinstance(items, list):
        raise RuntimeError("Kubernetes returned an invalid node list")
    ready = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        name = (item.get("metadata") or {}).get("name")
        if not isinstance(name, str):
            continue
        conditions = ((item.get("status") or {}).get("conditions") or [])
        ready[name] = any(
            isinstance(condition, dict) and condition.get("type") == "Ready"
            and condition.get("status") == "True" for condition in conditions)
    configured = set(settings["training_nodes"]) | set(settings["jupyter_nodes"]) | set(settings["manager_nodes"])
    missing = sorted(name for name in configured if name not in ready)
    if missing:
        raise RuntimeError("Configured Kubernetes node is missing: " + ", ".join(missing))
    not_ready = sorted(name for name in configured if not ready.get(name))
    if not_ready:
        raise RuntimeError("Configured Kubernetes node is not Ready: " + ", ".join(not_ready))
    return {"namespace": settings["task_namespace"], "nodes": sorted(configured)}


def ensure_platform_layout(settings):
    shared_root = Path(settings["shared_fs_root"])
    refuse_links(shared_root)
    if not shared_root.is_dir():
        raise RuntimeError("Configured shared_fs_root is not a directory: " + str(shared_root))
    platform = Path(settings["platform_path"])
    refuse_links(platform)
    marker_path = platform / ".ambari-haiplatform.json"
    marker = None
    if marker_path.exists():
        marker = read_json(marker_path, required=True)
        if marker.get("name") != "haiplatform" or marker.get("platform_path") != settings["platform_path"]:
            raise RuntimeError("Existing shared platform path is not managed by this package")
    elif platform.exists():
        if not platform.is_dir():
            raise RuntimeError("Existing shared platform path is not a directory")
        try:
            nonempty = next(platform.iterdir(), None) is not None
        except OSError:
            nonempty = True
        if nonempty:
            raise RuntimeError(
                "Existing non-empty shared platform path is not managed by this package: " + str(platform))
    ensure_directory(platform, 0o755)
    if marker is None:
        write_json(marker_path, {
            "name": "haiplatform", "platform_path": settings["platform_path"],
            "created_at": now()})
    ensure_directory(settings["workspace_path"], 0o777)
    ensure_directory(settings["log_path"], 0o755)
    ensure_directory(settings["log_path"] + "/postgresql", 0o777)
    ensure_directory(settings["log_path"] + "/redis", 0o777)
    ensure_directory(settings["platform_path"] + "/workspace/log", 0o777)
    ensure_directory(settings["db_path"], 0o755)
    ensure_directory(settings["redis_path"], 0o755)
    ensure_directory(settings["kubeconfig_bundle_dir"], 0o700)
    for user_name, uid in ((settings["admin_user"], settings["admin_uid"]),
                           ("bff_admin", cfg.BFF_ADMIN_UID)):
        user_dir = Path(settings["workspace_path"]) / user_name
        ensure_directory(user_dir, 0o755)
        ensure_directory(user_dir / "jupyter", 0o755)
        try:
            os.chown(str(user_dir), uid, uid)
            os.chown(str(user_dir / "jupyter"), uid, uid)
        except OSError:
            raise RuntimeError("Unable to set ownership of the managed workspace directory")


def write_configuration(settings):
    ensure_platform_layout(settings)
    kubeconfig_sha256 = prepare_kubeconfig(settings)
    files, digest = cfg.render_configuration(settings, kubeconfig_sha256)
    ensure_directory(cfg.CONFIG_ROOT, 0o700)
    atomic_write(cfg.OVERRIDE_FILE, files["override.toml"], 0o600)
    atomic_write(cfg.INIT_SQL_FILE, files["init.sql"], 0o600)
    atomic_write(cfg.COMPOSE_FILE_PATH, files["docker-compose.yaml"], 0o600)
    return {
        "configuration_sha256": digest,
        "files": ["override.toml", "init.sql", "docker-compose.yaml"],
        "platform_path": settings["platform_path"],
        "kubeconfig_sha256": kubeconfig_sha256,
    }


def expected_configuration(settings):
    kubeconfig_sha256 = validate_kubeconfig(settings["kubeconfig_path"])
    files, digest = cfg.render_configuration(settings, kubeconfig_sha256)
    return files, digest, kubeconfig_sha256


def installed_receipt():
    receipt = read_json(cfg.INSTALL_RECEIPT, required=True)
    if (receipt.get("schema_version") != 1 or receipt.get("name") != "haiplatform"
            or receipt.get("software_version") != cfg.SOFTWARE_VERSION
            or not isinstance(receipt.get("image_id"), str)
            or not isinstance(receipt.get("image_ref"), str)
            or not isinstance(receipt.get("platform_path"), str)
            or not isinstance(receipt.get("server_host"), str)):
        raise RuntimeError("Invalid HAI Platform installation receipt")
    return receipt


def preflight_receipt_consistency(settings, receipt):
    if receipt.get("platform_path") != settings["platform_path"]:
        raise ConfigurationError(
            "Changing shared_fs_root after installation is refused because it would hide existing data")
    if receipt.get("server_host") != settings["server_host"]:
        raise ConfigurationError(
            "Changing the assigned HAIPLATFORM_SERVER host requires a coordinated reinstall")
    if receipt.get("image_ref") != settings["image_ref"]:
        raise ConfigurationError(
            "image_ref changed after installation; run install to pull and record the new image")
    return True


def compose(settings, args, timeout=1800, name="compose"):
    command = [
        str(Path(cfg.DOCKER_BIN_DIR) / "docker"), "compose",
        "-f", cfg.COMPOSE_FILE_PATH, "-p", cfg.COMPOSE_PROJECT,
    ] + list(args)
    run_logged(command, timeout, command_environment(settings), None, name)


def container_info(settings):
    code, output, error = docker_cli(
        settings,
        ["inspect", "--format",
         "{{.Id}}|{{.Image}}|{{.State.Running}}|{{json .Config.Labels}}|{{json .NetworkSettings.Ports}}",
         cfg.CONTAINER_NAME],
        timeout=30, check=False)
    if code != 0:
        return None
    parts = output.split("|", 4)
    if len(parts) != 5:
        raise RuntimeError("Docker returned an invalid container inspection")
    try:
        labels = json.loads(parts[3]) if parts[3] else {}
        ports = json.loads(parts[4]) if parts[4] else {}
    except ValueError:
        raise RuntimeError("Docker returned invalid container metadata")
    return {
        "id": parts[0],
        "image_id": parts[1],
        "running": parts[2].strip().lower() == "true",
        "labels": labels or {},
        "ports": ports or {},
    }


def container_owns_port(info, port):
    if not info or not info.get("running"):
        return False
    for bindings in (info.get("ports") or {}).values():
        if not bindings:
            continue
        for binding in bindings:
            if not isinstance(binding, dict):
                continue
            try:
                if int(binding.get("HostPort", "0")) == int(port):
                    return True
            except (TypeError, ValueError):
                continue
    return False


def check_ports(settings, info=None):
    for port in (settings["http_port"], settings["studio_port"],
                 settings["postgres_port"], settings["redis_port"]):
        if port_in_use(port) and not container_owns_port(info, port):
            raise RuntimeError("Configured HAI Platform port is already in use: %d" % port)


def wait_for_http(host, port, path, timeout=10):
    connection = None
    try:
        connection = http.client.HTTPConnection(host, int(port), timeout=timeout)
        connection.request("GET", path)
        response = connection.getresponse()
        response.read(4096)
        return response.status
    except (OSError, http.client.HTTPException) as error:
        raise RuntimeError("HTTP probe failed for %s on %s:%s" % (path, host, port))
    finally:
        if connection is not None:
            connection.close()


def probe_api_prefixes(host, port, timeout=10):
    results = {}
    for path in ("/query/", "/operating/", "/ugc/", "/monitor_v2/"):
        status = wait_for_http(host, port, path, timeout=timeout)
        if status >= 500 or status in (502, 503, 504):
            raise CheckFailure({
                "stage": "api", "host": host,
                "configuration_error": "HAI Platform API prefix %s returned HTTP %d"
                                       % (path, status)})
        results[path] = status
    return results


def probe_service(settings, timeout=10):
    host = settings["server_address"]
    if not tcp_reachable(host, settings["postgres_port"], timeout=timeout):
        raise CheckFailure({
            "stage": "postgres", "host": host,
            "configuration_error": "HAI Platform PostgreSQL port is not reachable"})
    if not tcp_reachable(host, settings["redis_port"], timeout=timeout):
        raise CheckFailure({
            "stage": "redis", "host": host,
            "configuration_error": "HAI Platform Redis port is not reachable"})
    studio = wait_for_http(host, settings["studio_port"], "/", timeout=timeout)
    if studio < 200 or studio >= 400:
        raise CheckFailure({
            "stage": "studio", "host": host,
            "configuration_error": "HAI Platform Studio returned HTTP %d" % studio})
    api = probe_api_prefixes(host, settings["http_port"], timeout=timeout)
    return {"studio_status": studio, "api_status": api}


def wait_for_service(settings, timeout=START_TIMEOUT):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        info = container_info(settings)
        if not info or not info.get("running"):
            last = "container is not running"
            time.sleep(3)
            continue
        try:
            probe = probe_service(settings, timeout=8)
            return info, probe
        except (CheckFailure, RuntimeError) as error:
            last = str(error)
            time.sleep(3)
    raise RuntimeError("HAI Platform did not become ready: %s" % (last or "timeout"))


def write_start_marker(settings, info, image):
    marker = {
        "schema_version": 1,
        "name": "haiplatform",
        "software_version": SOFTWARE_VERSION,
        "image_ref": settings["image_ref"],
        "image_id": image["image_id"],
        "applied_config_sha256": settings.get("_config_digest"),
        "container_id": info["id"],
        "server_host": settings["server_host"],
        "server_address": settings["server_address"],
        "started_at": now(),
        "ports": [settings["http_port"], settings["studio_port"],
                  settings["postgres_port"], settings["redis_port"]],
    }
    write_json(cfg.START_MARKER, marker)
    return marker


def configuration_observation(settings, digest=None):
    return {
        "configuration_sha256": digest or settings.get("_config_digest"),
        "server_host": settings["server_host"],
        "platform_path": settings["platform_path"],
        "configuration_applied": None,
    }


def installed_image_matches(settings, receipt):
    image = ensure_image(settings)
    if image["image_id"] != receipt.get("image_id"):
        raise RuntimeError("Installed HAI Platform image differs from the installation receipt")
    return image


def check_local(settings):
    receipt = installed_receipt()
    preflight_receipt_consistency(settings, receipt)
    if not Path(settings["platform_path"]).is_dir():
        raise CheckFailure({
            "stage": "shared", "host": settings["server_host"],
            "configuration_error": "Shared platform directory is missing"})
    files, digest, kubeconfig_sha256 = expected_configuration(settings)
    for path, name in ((cfg.OVERRIDE_FILE, "override.toml"),
                       (cfg.INIT_SQL_FILE, "init.sql"),
                       (cfg.COMPOSE_FILE_PATH, "docker-compose.yaml")):
        if not Path(path).is_file() or read_text(path, MAX_CONFIG) != files[name]:
            raise CheckFailure({
                "stage": "configuration", "host": settings["server_host"],
                "configuration_error": "HAI Platform configuration file %s differs from the current saved settings" % name})
    kubeconfig_path = Path(settings["kubeconfig_copy"])
    if not kubeconfig_path.is_file():
        raise CheckFailure({
            "stage": "kubeconfig", "host": settings["server_host"],
            "configuration_error": "Managed kubeconfig is missing"})
    if sha256_file(kubeconfig_path) != kubeconfig_sha256:
        raise CheckFailure({
            "stage": "kubeconfig", "host": settings["server_host"],
            "configuration_error": "Managed kubeconfig differs from the configured kubeconfig_path"})
    code, state = systemctl(settings, ["is-active", cfg.CONTAINERD_UNIT_NAME])
    if code != 0 or state.strip() != "active":
        raise CheckFailure({
            "stage": "containerd", "host": settings["server_host"],
            "configuration_error": "HAI Platform containerd daemon is not active"})
    applied_containerd = Path(cfg.CONTAINERD_APPLIED_HASH)
    if (not applied_containerd.is_file()
            or read_text(applied_containerd, 4096).strip() != containerd_desired_hash()):
        raise CheckFailure({
            "stage": "containerd", "host": settings["server_host"],
            "configuration_error": "containerd configuration is saved but not applied"})
    code, state = systemctl(settings, ["is-active", cfg.DOCKER_UNIT_NAME])
    if code != 0 or state.strip() != "active":
        raise CheckFailure({
            "stage": "docker", "host": settings["server_host"],
            "configuration_error": "HAI Platform Docker daemon is not active"})
    desired_docker = docker_desired_hash(settings)
    applied_path = Path(cfg.DOCKER_APPLIED_HASH)
    if not applied_path.is_file() or read_text(applied_path, 4096).strip() != desired_docker:
        raise CheckFailure({
            "stage": "docker", "host": settings["server_host"],
            "configuration_error": "Docker daemon configuration is saved but not applied"})
    image = inspect_image(settings)
    if image is None:
        raise CheckFailure({
            "stage": "image", "host": settings["server_host"],
            "configuration_error": "Pinned HAI Platform image is not present"})
    if image["image_id"] != receipt.get("image_id"):
        raise CheckFailure({
            "stage": "image", "host": settings["server_host"],
            "configuration_error": "Installed HAI Platform image differs from the installation receipt"})
    info = container_info(settings)
    if not info or not info.get("running"):
        raise CheckFailure({
            "stage": "container", "host": settings["server_host"],
            "configuration_error": "HAI Platform container is not running"})
    labels = info.get("labels") or {}
    if labels.get(cfg.DOCKER_IMAGE_LABEL) != settings["image_ref"]:
        raise CheckFailure({
            "stage": "image", "host": settings["server_host"],
            "configuration_error": "Running container image reference differs from configuration"})
    if labels.get(cfg.DOCKER_CONFIG_LABEL) != digest:
        raise CheckFailure({
            "stage": "configuration", "host": settings["server_host"],
            "configuration_error": "HAI Platform configuration is saved but not restarted"})
    marker = read_json(cfg.START_MARKER, required=False)
    if (marker is None or marker.get("applied_config_sha256") != digest
            or marker.get("container_id") != info.get("id")):
        raise CheckFailure({
            "stage": "start_marker", "host": settings["server_host"],
            "configuration_error": "HAI Platform start marker is missing or stale"})
    return {
        "configuration_applied": True,
        "configuration_sha256": digest,
        "containers_running": True,
        "container_id": info["id"],
        "image_id": image["image_id"],
        "software_version": receipt.get("software_version"),
        "docker_version": receipt.get("docker_version"),
        "compose_version": receipt.get("compose_version"),
        "kubeconfig_sha256": kubeconfig_sha256,
    }


def check(settings):
    require_platform()
    if settings["component"] not in ("server", "check"):
        raise RuntimeError("Unsupported HAI Platform component role")
    host = settings["server_address"]
    observed = {
        "service": cfg.SERVICE,
        "server_host": settings["server_host"],
        "server_address": host,
        "software_version": SOFTWARE_VERSION,
        "configuration_sha256": settings.get("_config_digest"),
        "local_role": "server" if settings["hostname"] == settings["server_host"] else "remote",
        "local_state_checked": False,
    }
    try:
        probe = probe_service(settings, timeout=12)
    except CheckFailure:
        raise
    observed.update({
        "studio_status": probe["studio_status"],
        "api_status": probe["api_status"],
        "postgres_port": settings["postgres_port"],
        "redis_port": settings["redis_port"],
    })
    if settings["hostname"] == settings["server_host"]:
        try:
            local = check_local(settings)
        except CheckFailure:
            raise
        observed.update({"local_state_checked": True, "local": local,
                         "configuration_sha256": local["configuration_sha256"]})
    return observed


def install(settings):
    require_platform()
    if settings["component"] not in ("server", "check"):
        raise RuntimeError("Unsupported HAI Platform component role")
    if settings["hostname"] != settings["server_host"]:
        raise RuntimeError("Install must run on the assigned HAIPLATFORM_SERVER host")
    existing = read_json(cfg.INSTALL_RECEIPT, required=False)
    if existing is not None:
        if existing.get("platform_path") and existing.get("platform_path") != settings["platform_path"]:
            raise ConfigurationError(
                "Changing shared_fs_root after installation is refused because it would hide existing data")
        if existing.get("server_host") and existing.get("server_host") != settings["server_host"]:
            raise ConfigurationError(
                "Changing the assigned HAIPLATFORM_SERVER host requires a coordinated reinstall")
    written = write_configuration(settings)
    settings["_config_digest"] = written["configuration_sha256"]
    docker = ensure_docker_installed(settings)
    apply_docker(settings)
    image = ensure_image(settings)
    ensure_kube_access(settings)
    receipt = {
        "schema_version": 1,
        "name": "haiplatform",
        "package_version": cfg.PACKAGE_VERSION,
        "software_version": SOFTWARE_VERSION,
        "image_ref": settings["image_ref"],
        "image_id": image["image_id"],
        "repo_digests": image["repo_digests"],
        "docker_version": docker["docker_version"],
        "compose_version": docker["compose_version"],
        "platform_path": settings["platform_path"],
        "server_host": settings["server_host"],
        "installed_at": (existing or {}).get("installed_at") or now(),
    }
    write_json(cfg.INSTALL_RECEIPT, receipt)
    return {
        "service": cfg.SERVICE,
        "host": settings["server_host"],
        "software_version": SOFTWARE_VERSION,
        "image_ref": settings["image_ref"],
        "image_id": image["image_id"],
        "docker_version": docker["docker_version"],
        "compose_version": docker["compose_version"],
        "configuration_sha256": written["configuration_sha256"],
        "platform_path": settings["platform_path"],
        "installed_at": receipt["installed_at"],
    }


def configure(settings):
    require_platform()
    if settings["hostname"] != settings["server_host"]:
        raise RuntimeError("Configure must run on the assigned HAIPLATFORM_SERVER host")
    receipt = installed_receipt()
    preflight_receipt_consistency(settings, receipt)
    written = write_configuration(settings)
    return {
        "service": cfg.SERVICE,
        "host": settings["server_host"],
        "configuration_sha256": written["configuration_sha256"],
        "files": written["files"],
        "platform_path": written["platform_path"],
    }


def start(settings):
    require_platform()
    if settings["hostname"] != settings["server_host"]:
        raise RuntimeError("Start must run on the assigned HAIPLATFORM_SERVER host")
    receipt = installed_receipt()
    preflight_receipt_consistency(settings, receipt)
    written = write_configuration(settings)
    settings["_config_digest"] = written["configuration_sha256"]
    apply_docker(settings)
    image = ensure_image(settings)
    if image["image_id"] != receipt.get("image_id"):
        raise RuntimeError("Installed HAI Platform image differs from the installation receipt")
    ensure_kube_access(settings)
    info = container_info(settings)
    if (info and info.get("running")
            and info.get("labels", {}).get(cfg.DOCKER_CONFIG_LABEL) == settings["_config_digest"]
            and info.get("labels", {}).get(cfg.DOCKER_IMAGE_LABEL) == settings["image_ref"]):
        try:
            probe = probe_service(settings, timeout=8)
            marker = read_json(cfg.START_MARKER, required=False)
            if marker and marker.get("applied_config_sha256") == settings["_config_digest"] \
                    and marker.get("container_id") == info.get("id"):
                return {
                    "service": cfg.SERVICE, "host": settings["server_host"],
                    "software_version": SOFTWARE_VERSION,
                    "configuration_sha256": settings["_config_digest"],
                    "configuration_applied": True,
                    "already_running": True,
                    "studio_status": probe["studio_status"],
                    "api_status": probe["api_status"],
                    "container_id": info["id"],
                }
        except (CheckFailure, RuntimeError):
            pass
    check_ports(settings, info)
    existed = info is not None
    action = "up -d --force-recreate" if existed else "up -d"
    compose(settings, action.split(), timeout=1200, name="compose-up")
    info, probe = wait_for_service(settings)
    labels = info.get("labels") or {}
    if (labels.get(cfg.DOCKER_CONFIG_LABEL) != settings["_config_digest"]
            or labels.get(cfg.DOCKER_IMAGE_LABEL) != settings["image_ref"]):
        raise RuntimeError("HAI Platform container did not adopt the current configuration")
    if info.get("image_id") != image["image_id"]:
        raise RuntimeError("HAI Platform container is not using the pinned image")
    marker = write_start_marker(settings, info, image)
    return {
        "service": cfg.SERVICE, "host": settings["server_host"],
        "software_version": SOFTWARE_VERSION,
        "configuration_sha256": settings["_config_digest"],
        "configuration_applied": True,
        "already_running": False,
        "restarted": existed,
        "studio_status": probe["studio_status"],
        "api_status": probe["api_status"],
        "container_id": info["id"],
        "started_at": marker["started_at"],
    }


def stop(settings):
    require_platform()
    if settings["hostname"] != settings["server_host"]:
        raise RuntimeError("Stop must run on the assigned HAIPLATFORM_SERVER host")
    installed_receipt()
    code, state = systemctl(settings, ["is-active", cfg.DOCKER_UNIT_NAME])
    if code == 0 and state.strip() == "active":
        info = container_info(settings)
        if info is not None:
            if Path(cfg.COMPOSE_FILE_PATH).is_file():
                compose(settings, ["down", "--remove-orphans"], timeout=STOP_TIMEOUT, name="compose-down")
            else:
                docker_cli(settings, ["rm", "-f", cfg.CONTAINER_NAME], timeout=120, check=False)
        info = container_info(settings)
        if info is not None and info.get("running"):
            raise CheckFailure({
                "stage": "stop", "host": settings["server_host"],
                "configuration_error": "HAI Platform container is still running after stop"})
    marker = Path(cfg.START_MARKER)
    if marker.exists():
        refuse_links(marker)
        marker.unlink()
    return {
        "service": cfg.SERVICE,
        "host": settings["server_host"],
        "stopped": True,
        "data_preserved": Path(settings["platform_path"]).is_dir(),
    }


def status(settings):
    require_platform()
    if settings["hostname"] != settings["server_host"]:
        raise RuntimeError("Status must run on the assigned HAIPLATFORM_SERVER host")
    receipt = installed_receipt()
    preflight_receipt_consistency(settings, receipt)
    code, state = systemctl(settings, ["is-active", cfg.CONTAINERD_UNIT_NAME])
    if code != 0 or state.strip() != "active":
        raise RuntimeError("HAI Platform containerd daemon is not active")
    code, state = systemctl(settings, ["is-active", cfg.DOCKER_UNIT_NAME])
    if code != 0 or state.strip() != "active":
        raise RuntimeError("HAI Platform Docker daemon is not active")
    info = container_info(settings)
    if not info or not info.get("running"):
        raise RuntimeError("HAI Platform container is not running")
    applied = False
    digest = None
    try:
        files, digest, _ = expected_configuration(settings)
        applied = (info.get("labels", {}).get(cfg.DOCKER_CONFIG_LABEL) == digest)
    except (RuntimeError, ConfigurationError, OSError):
        applied = False
    return {
        "service": cfg.SERVICE,
        "host": settings["server_host"],
        "software_version": SOFTWARE_VERSION,
        "containers_running": True,
        "container_id": info["id"],
        "configuration_applied": applied,
        "configuration_sha256": digest,
        "image_id": info.get("image_id"),
    }


def version(settings):
    require_platform()
    if settings["hostname"] != settings["server_host"]:
        raise RuntimeError("Version check must run on the assigned HAIPLATFORM_SERVER host")
    receipt = installed_receipt()
    preflight_receipt_consistency(settings, receipt)
    code, state = systemctl(settings, ["is-active", cfg.DOCKER_UNIT_NAME])
    if code != 0 or state.strip() != "active":
        raise CheckFailure({
            "stage": "version", "host": settings["server_host"],
            "configuration_error": "HAI Platform Docker daemon is not active"})
    image = inspect_image(settings)
    if image is None or image["image_id"] != receipt.get("image_id"):
        raise CheckFailure({
            "stage": "version", "host": settings["server_host"],
            "configuration_error": "Installed HAI Platform image is missing or differs from the installation receipt"})
    return {
        "service": cfg.SERVICE,
        "host": settings["server_host"],
        "software_version": SOFTWARE_VERSION,
        "image_ref": settings["image_ref"],
        "image_id": image["image_id"],
        "docker_version": receipt.get("docker_version"),
        "compose_version": receipt.get("compose_version"),
        "installed_at": receipt.get("installed_at"),
    }


def execute(request_value):
    action = request_value["action"]
    values = cfg.parse_parameters(request_value["parameters"])
    if action == "install":
        return install(values)
    if action == "configure":
        return configure(values)
    if action == "start":
        return start(values)
    if action == "stop":
        return stop(values)
    if action == "status":
        return status(values)
    if action == "version":
        return version(values)
    if action == "check":
        return check(values)
    raise ValueError("Unsupported HAI Platform operation: " + str(action))


def main():
    request_value = validate_request(
        json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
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

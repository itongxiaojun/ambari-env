"""Cloudeon Ambari service lifecycle runtime.

This module is run by the Ambari management pack execution protocol.  It
installs the pinned CloudEon assembly, writes a protected runtime document,
and manages a single systemd unit.  It never publishes credentials.
"""

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

from managed_runtime import directory, no_links, owned_file, unit, reload_units, result
from observations import atomic_json, observer_python, platform_identity, unit_observation, validate_request
from native_config import ConfigurationError

import cloudeon_config as cfg

ARCHIVE_PREFIX = "cloudeon-assembly-v" + cfg.VERSION
MAX_ARCHIVE = 1024 * 1024 * 1024
MAX_EXPANDED = 2 * 1024 * 1024 * 1024


def run(args, timeout=120):
    return subprocess.run(
        args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        universal_newlines=True, timeout=timeout, check=False
    )


def require_platform():
    if platform.system() != "Linux" or platform.machine() not in ("x86_64", "amd64"):
        raise RuntimeError("This Cloudeon definition supports only Linux x86_64")
    if platform_identity() != ("rocky", "8"):
        raise RuntimeError("This Cloudeon definition supports only Rocky Linux 8")


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def java_binary():
    candidates = []
    if os.environ.get("JAVA_HOME"):
        candidates.append(Path(os.environ["JAVA_HOME"]) / "bin" / "java")
    located = shutil.which("java")
    if located:
        candidates.append(Path(located))
    candidates.extend([
        Path("/usr/lib/jvm/java-1.8.0-openjdk/bin/java"),
        Path("/usr/lib/jvm/java-1.8.0-openjdk-headless/bin/java"),
        Path("/usr/bin/java"),
    ])
    seen = set()
    wrong = None
    for candidate in candidates:
        value = str(candidate)
        if value in seen or not candidate.is_file() or not os.access(value, os.X_OK):
            continue
        seen.add(value)
        result = run([value, "-version"], timeout=30)
        text = (result.stdout or "") + (result.stderr or "")
        if result.returncode == 0 and re.search(r'version "1\.8\.0', text):
            return value
        wrong = value
    if wrong:
        raise RuntimeError("OpenJDK 8 is required; a different Java runtime was found at " + wrong)
    raise RuntimeError("OpenJDK 8 is required on the Cloudeon server host")


def download(url, target, expected, maximum=MAX_ARCHIVE):
    parts = urllib.parse.urlsplit(url)
    if (parts.scheme not in ("http", "https") or not parts.netloc
            or parts.username or parts.password or parts.fragment):
        raise ValueError("Cloudeon archive URL is not a plain HTTP(S) URL")
    digest = hashlib.sha256()
    count = 0
    request = urllib.request.Request(url, headers={"User-Agent": "ambari-cloudeon-mpack"})
    with urllib.request.urlopen(request, timeout=60) as response, Path(target).open("xb") as stream:
        final = urllib.parse.urlsplit(response.geturl())
        if final.scheme not in ("http", "https"):
            raise ValueError("Cloudeon archive redirect left HTTP(S)")
        while True:
            block = response.read(1024 * 1024)
            if not block:
                break
            count += len(block)
            if count > maximum:
                raise ValueError("Cloudeon archive exceeds its download limit")
            stream.write(block)
            digest.update(block)
        stream.flush()
        os.fsync(stream.fileno())
    if digest.hexdigest() != expected:
        raise ValueError("Cloudeon archive differs from the pinned SHA-256")
    return digest.hexdigest()


def extract(archive, target):
    target = Path(target)
    target.mkdir(mode=0o755, exist_ok=True)
    seen = set()
    expanded = 0
    with tarfile.open(str(archive), "r:gz") as source:
        for entry in source:
            parts = Path(entry.name).parts
            if not parts or parts[0] != ARCHIVE_PREFIX:
                raise ValueError("Archive member leaves the pinned Cloudeon distribution")
            relative = Path(*parts[1:]) if len(parts) > 1 else Path(".")
            if relative != Path(".") and (".." in relative.parts or relative.is_absolute()):
                raise ValueError("Archive member contains an unsafe path")
            if relative != Path("."):
                if len(seen) >= 250000 or str(relative) in seen:
                    raise ValueError("Duplicate or excessive Cloudeon archive members")
                seen.add(str(relative))
            destination = target / relative
            if relative == Path("."):
                if not entry.isdir() or entry.size:
                    raise ValueError("Invalid Cloudeon distribution root")
                continue
            if entry.isdir() and entry.size == 0:
                destination.mkdir(parents=True, exist_ok=True)
                destination.chmod(0o755)
            elif entry.isfile() and not entry.issparse() and not entry.issym() and not entry.islnk():
                expanded += entry.size
                if expanded > MAX_EXPANDED:
                    raise ValueError("Expanded Cloudeon archive exceeds its limit")
                destination.parent.mkdir(parents=True, exist_ok=True)
                with source.extractfile(entry) as incoming, destination.open("xb") as outgoing:
                    shutil.copyfileobj(incoming, outgoing)
                destination.chmod(0o755 if entry.mode & 0o111 else 0o644)
            else:
                raise ValueError("Unsupported Cloudeon archive member")
    return len(seen)


def installed_identity():
    try:
        receipt = json.loads(cfg.RECEIPT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise RuntimeError("Cloudeon is not installed by this service definition")
    if (not isinstance(receipt, dict) or receipt.get("schema_version") != 1
            or receipt.get("name") != "cloudeon" or receipt.get("version") != cfg.VERSION
            or receipt.get("archive_sha256") != cfg.SOURCE_SHA256):
        raise RuntimeError("The Cloudeon installation receipt belongs to a different definition")
    if not cfg.JAR.is_file() or not cfg.RECEIPT.is_file():
        raise RuntimeError("The Cloudeon server JAR or installation receipt is missing")
    no_links(cfg.JAR)
    digest = sha256_file(cfg.JAR)
    if digest != receipt.get("jar_sha256"):
        raise RuntimeError("The Cloudeon server JAR differs from the installed receipt")
    return dict(receipt)


def ensure_runtime_directories(values):
    data = Path(values["data_directory"])
    directory(data, "cloudeon", 0o750)
    for name in ("db", "tmp", "tmp/log"):
        directory(data / name, "cloudeon", 0o750)
    directory(cfg.CONF_DIR, "cloudeon", 0o750)
    directory(cfg.INSTALL_HOME / "log", "cloudeon", 0o750)
    link = cfg.INSTALL_HOME / "db"
    desired = data / "db"
    if link.is_symlink():
        if link.resolve() != desired.resolve():
            link.unlink()
            os.symlink(str(desired), str(link))
    elif link.exists():
        raise RuntimeError("The Cloudeon installation contains a non-link db directory")
    else:
        os.symlink(str(desired), str(link))


def install_software(values):
    require_platform()
    install_root = cfg.INSTALL_ROOT
    directory(install_root, "root", 0o755)
    home = cfg.INSTALL_HOME
    if home.is_symlink():
        raise RuntimeError("Refusing to replace a symlinked Cloudeon installation")
    if home.exists():
        if cfg.RECEIPT.is_file():
            return installed_identity()
        if cfg.OWNED.is_file():
            shutil.rmtree(str(home))
        else:
            raise RuntimeError("Refusing to replace an unrelated Cloudeon installation directory")
    with tempfile.TemporaryDirectory(prefix=".install-", dir="/var/tmp") as work:
        archive = Path(work) / "cloudeon-assembly.tar.gz"
        download(values["source_url"], archive, cfg.SOURCE_SHA256)
        stage = Path(tempfile.mkdtemp(prefix=".home-", dir=str(install_root)))
        try:
            extract(archive, stage)
            if not (stage / "lib" / cfg.JAR_NAME).is_file():
                raise RuntimeError("The Cloudeon archive does not contain the expected server JAR")
            jar_digest = sha256_file(stage / "lib" / cfg.JAR_NAME)
            receipt = {
                "schema_version": 1,
                "name": "cloudeon",
                "version": cfg.VERSION,
                "archive_sha256": cfg.SOURCE_SHA256,
                "archive_sha512": cfg.SOURCE_SHA512,
                "jar_sha256": jar_digest,
                "source_url": values["source_url"],
                "installed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
            (stage / ".ambari-cloudeon-receipt.json").write_text(
                json.dumps(receipt, sort_keys=True) + "\n", encoding="utf-8"
            )
            (stage / ".ambari-cloudeon-owned").write_text(
                cfg.SOURCE_SHA256 + "\n", encoding="ascii"
            )
            os.chmod(stage / ".ambari-cloudeon-receipt.json", 0o644)
            os.chmod(stage / ".ambari-cloudeon-owned", 0o644)
            os.chmod(stage, 0o755)
            os.rename(str(stage), str(home))
            stage = None
        finally:
            if stage is not None and Path(stage).exists():
                shutil.rmtree(str(stage), ignore_errors=True)
    return installed_identity()


def runtime_document(values):
    java = java_binary()
    data = Path(values["data_directory"])
    environment = {
        "CLOUDEON_HOME": str(cfg.INSTALL_HOME),
        "SERVER_PORT": str(values["server_port"]),
        "DB_ACTIVE": values["db_mode"],
        "PROFILE_ACTIVE": "prod",
    }
    if values["db_mode"] == "mysql":
        environment.update({
            "MYSQL_HOST": values["mysql_host"],
            "MYSQL_PORT": str(values["mysql_port"]),
            "MYSQL_DB_NAME": values["mysql_database"],
            "MYSQL_USER": values["mysql_user"],
            "MYSQL_PASSWORD": values["mysql_password"],
        })
    command = [
        java,
        "-Xms%dM" % values["jvm_min_mb"],
        "-Xmx%dM" % values["jvm_max_mb"],
        "-XX:+UseG1GC",
        "-XX:MaxGCPauseMillis=250",
        "-Djava.awt.headless=true",
        "-Dfile.encoding=UTF-8",
        "-Dspring.config.location=" + str(cfg.APPLICATION_CONF),
        "-Djava.io.tmpdir=" + str(data / "tmp"),
        "-Dcloudeon.home.path=" + str(cfg.INSTALL_HOME),
        "-Djpom.application.tag=CloudEonApplication",
        "-jar", str(cfg.JAR),
        "--spring.h2.console.enabled=false",
    ]
    return {
        "schema_version": 1,
        "service": "cloudeon",
        "version": cfg.VERSION,
        "home": str(cfg.INSTALL_HOME),
        "data_directory": values["data_directory"],
        "configuration_sha256": cfg.configuration_digest(values),
        "java": java,
        "command": command,
        "environment": environment,
    }


def runtime_bytes(runtime):
    return (json.dumps(runtime, sort_keys=True) + "\n").encode("utf-8")


def configuration_applied():
    try:
        marker = json.loads(cfg.MARKER.read_text(encoding="utf-8"))
        digest = hashlib.sha256(cfg.RUNTIME.read_bytes()).hexdigest()
    except (OSError, ValueError):
        return False
    return (isinstance(marker, dict) and marker.get("schema_version") == 1
            and marker.get("runtime_sha256") == digest)


def write_runtime(values):
    runtime = runtime_document(values)
    owned_file(cfg.RUNTIME, runtime_bytes(runtime).decode("utf-8"), "cloudeon", 0o600)
    owned_file(cfg.LAUNCHER, Path(__file__).with_name("launcher.py").read_text(encoding="utf-8"),
               "root", 0o755)
    unit(cfg.UNIT, "cloudeon", observer_python(), {"PYTHONDONTWRITEBYTECODE": "1"},
         str(cfg.INSTALL_HOME), str(cfg.LAUNCHER))
    reload_units()
    return runtime


def configure(values):
    installed_identity()
    ensure_runtime_directories(values)
    runtime = write_runtime(values)
    return {
        "host": values["server_host"],
        "port": values["server_port"],
        "data_directory": values["data_directory"],
        "db_mode": values["db_mode"],
        "configuration_sha256": runtime["configuration_sha256"],
        "configuration_applied": configuration_applied(),
    }


def health(host, port):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    url = "http://%s:%d/actuator/health" % (host, port)
    try:
        with opener.open(url, timeout=10) as response:
            if response.getcode() != 200:
                raise RuntimeError("HTTP status " + str(response.getcode()))
            payload = response.read(1024 * 1024)
    except Exception as error:
        raise RuntimeError("Cloudeon health check failed on %s:%d: %s" % (
            host, port, type(error).__name__))
    try:
        value = json.loads(payload.decode("utf-8"))
    except ValueError:
        raise RuntimeError("Cloudeon health response is not JSON")
    if not isinstance(value, dict) or value.get("status") != "UP":
        raise RuntimeError("Cloudeon health endpoint is not UP")
    components = value.get("components", {})
    if isinstance(components, dict):
        database = components.get("db", {})
        if isinstance(database, dict) and database.get("status") not in (None, "UP"):
            raise RuntimeError("Cloudeon database health is not UP")
    return True


def wait_ready(host, port, seconds=240):
    deadline = time.monotonic() + seconds
    last = None
    while time.monotonic() <= deadline:
        try:
            health(host, port)
            return
        except RuntimeError as error:
            last = error
        time.sleep(1)
    if last is not None:
        raise RuntimeError("Cloudeon did not become healthy on %s:%d: %s" % (host, port, last))
    raise RuntimeError("Cloudeon did not become healthy on %s:%d" % (host, port))


def start_service(values):
    current = unit_observation(cfg.UNIT, None)
    if current.get("active_state") == "active":
        if configuration_applied():
            try:
                health("127.0.0.1", values["server_port"])
                return {"systemd": current, "health": True, "configuration_applied": True}
            except RuntimeError:
                pass
        unit_observation(cfg.UNIT, "stop")
    observed = unit_observation(cfg.UNIT, "start")
    wait_ready("127.0.0.1", values["server_port"])
    return {"systemd": observed, "health": True, "configuration_applied": True}


def verify_platform():
    require_platform()


def execute(request):
    action = request["action"]
    parameters = request["parameters"]
    values = cfg.settings(parameters)
    require_platform()
    if action == "install":
        java_binary()
        software = install_software(values)
        ensure_runtime_directories(values)
        return {"software": software}
    if action == "version":
        return {"software": installed_identity()}
    installed_identity()
    if action == "configure":
        return {"configuration": configure(values)}
    if action == "start":
        return {
            "configuration": configure(values),
            "service": start_service(values),
        }
    if action == "stop":
        return {"systemd": unit_observation(cfg.UNIT, "stop")}
    if action == "status":
        observed = unit_observation(cfg.UNIT, None)
        if observed.get("active_state") != "active":
            raise RuntimeError("Cloudeon systemd unit is not active")
        return {"systemd": observed}
    if action == "check":
        health(values["server_host"], values["server_port"])
        return {"host": values["server_host"], "port": values["server_port"], "health": "UP"}
    raise ValueError("Unsupported Cloudeon operation")


def main():
    import sys
    request = validate_request(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    try:
        observed = execute(request)
        value = result(request, "APPLIED", observed)
    except Exception as error:
        observation = {"error_type": type(error).__name__}
        message = str(error).strip()
        if message:
            observation["configuration_error"] = message[:800]
        value = result(request, "UNRESOLVED", observation)
        atomic_json(sys.argv[2], value)
        raise SystemExit(1)
    atomic_json(sys.argv[2], value)


if __name__ == "__main__":
    main()

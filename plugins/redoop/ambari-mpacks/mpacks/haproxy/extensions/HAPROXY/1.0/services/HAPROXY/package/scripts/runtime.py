"""HAProxy Ambari service observer: build, configure, lifecycle and checks."""

import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from content_files import render as render_content
from managed_runtime import directory, no_links, owned_file, reload_units
from native_config import content as native_content, section
from observations import atomic_json, observer_python, unit_observation, validate_request
from verified_archive import digest_file
import proxygen

VERSION = "3.4.9"
SOURCE_URL = "https://www.haproxy.org/download/3.4/src/haproxy-3.4.9.tar.gz"
SOURCE_SHA256 = "896c55b6029ec2a841617e92a327a335f36a8968e7d51a47eada159673c2f320"
SOURCE_SHA512 = "40f626ebd1e24ca869612b01adee57b70c4f9d71352607034d2f7c3a634d19d416ed29b51ba3bbb8a93328c1fe8d9ee188d711925e163e1b99f209ac0ff18264"
SOURCE_REQUIRED = ["Makefile", "LICENSE", "INSTALL", "src/haproxy.c"]

PREFIX = Path("/opt/ambari-haproxy")
SOURCE_HOME = Path("/opt/ambari-mpacks/haproxy") / VERSION
BINARY = PREFIX / "sbin" / "haproxy"
RECEIPT = PREFIX / "receipt.json"
CONF = Path("/etc/ambari-haproxy")
PORTAL_DIR = CONF / "portal"
PORTAL_MANIFEST = CONF / "portal.json"
DATA = Path("/var/lib/ambari-haproxy")
LOG = Path("/var/log/ambari-haproxy")
RUN = Path("/run/ambari-haproxy")
UNIT = "ambari-haproxy.service"
PORTAL_UNIT = "ambari-haproxy-portal.service"
MANAGED_FILE = CONF / "ambari-managed.cfg"
GENERATED_FILE = CONF / "proxy-generated.cfg"
USER_FILE = CONF / "haproxy.cfg"
MANIFEST_FILE = CONF / "proxy-manifest.json"

BUILD_FLAGS = ["TARGET=linux-glibc", "USE_OPENSSL=1", "USE_PCRE2=1", "USE_ZLIB=1", "USE_SYSTEMD=1"]
ENV_KEYS = ("management_port", "enable_stats", "stats_port", "stats_username", "stats_password",
            "runtime_socket", "maxconn", "nbthread", "log_level", "source_url")


class CheckFailure(Exception):
    def __init__(self, observation):
        self.observation = observation


def _bool(value, default=False):
    if value is None or value == "":
        return default
    text = str(value).strip().lower()
    if text in ("true", "1", "yes", "on"):
        return True
    if text in ("false", "0", "no", "off"):
        return False
    raise ValueError("Invalid boolean value")


def _int(value, minimum, maximum, name):
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError("Invalid integer value for " + name)
    if not minimum <= number <= maximum:
        raise ValueError("Value out of range for " + name)
    return number


def environment(parameters):
    management_port = _int(parameters.get("management_port", "8405"), 1, 65535, "management_port")
    enable_stats = _bool(parameters.get("enable_stats"), False)
    stats_port = _int(parameters.get("stats_port", "8404"), 1, 65535, "stats_port")
    stats_username = (parameters.get("stats_username") or "").strip()
    stats_password = parameters.get("stats_password") or ""
    if enable_stats:
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", stats_username):
            raise ValueError("A valid stats_username is required when enable_stats is true")
        if not re.fullmatch(r"[A-Za-z0-9._@%+=-]{6,128}", stats_password):
            raise ValueError("A stats_password of 6-128 safe characters is required when enable_stats is true")
    runtime_socket = parameters.get("runtime_socket") or "/run/ambari-haproxy/admin.sock"
    if not re.fullmatch(r"/run/ambari-haproxy/[A-Za-z0-9_.-]+", runtime_socket):
        raise ValueError("runtime_socket must be a file directly under /run/ambari-haproxy")
    source_url = (parameters.get("source_url") or "").strip()
    if source_url and not source_url.startswith("https://"):
        raise ValueError("source_url must use HTTPS")
    return {
        "management_port": management_port,
        "log_level": _check_log_level((parameters.get("log_level") or "info").strip().lower()),
        "enable_stats": enable_stats,
        "stats_port": stats_port,
        "stats_username": stats_username,
        "stats_password": stats_password,
        "runtime_socket": runtime_socket,
        "maxconn": _int(parameters.get("maxconn", "4096"), 16, 1048576, "maxconn"),
        "nbthread": _int(parameters.get("nbthread", "1"), 1, 256, "nbthread"),
        "source_url": source_url,
    }


def _check_log_level(value):
    if value not in ("emerg", "alert", "crit", "err", "warning", "notice", "info", "debug"):
        raise ValueError("Invalid log_level")
    return value


def _install_source(url):
    # The shared installer is x86_64-agnostic except for its platform guard.
    import verified_archive
    saved = verified_archive.require_platform
    verified_archive.require_platform = _require_x86_64
    try:
        return verified_archive.install_archive("haproxy", VERSION, url, SOURCE_SHA512,
                                                "haproxy-" + VERSION, SOURCE_REQUIRED,
                                                maximum_archive=64 * 1024 ** 2,
                                                maximum_expanded=512 * 1024 ** 2)
    finally:
        verified_archive.require_platform = saved


def _require_x86_64():
    import platform as _platform
    if _platform.system() != "Linux" or _platform.machine() not in ("x86_64", "amd64"):
        raise ValueError("This HAProxy package requires Linux x86_64")


def installed_version(binary=BINARY):
    no_links(binary)
    if not binary.is_file():
        raise ValueError("HAProxy binary is not installed")
    completed = subprocess.run([str(binary), "-vv"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               timeout=30, check=False, universal_newlines=True)
    if completed.returncode != 0:
        raise ValueError("HAProxy -vv failed")
    output = completed.stdout or ""
    match = re.search(r"^HAProxy version ([0-9A-Za-z._-]+)", output, re.M)
    if not match or not (match.group(1) == VERSION or match.group(1).startswith(VERSION + "-")):
        raise ValueError("HAProxy binary does not report version " + VERSION)
    return {"version": VERSION, "first_line": output.splitlines()[0] if output.splitlines() else "",
            "has_quic": "USE_QUIC" in output or "QUIC" in output.splitlines()[0],
            "sha256": digest_file(binary, "sha256")}


def _receipt():
    if not RECEIPT.is_file():
        return None
    try:
        value = json.loads(RECEIPT.read_text(encoding="utf-8"))
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _ensure_installed():
    receipt = _receipt()
    if receipt and receipt.get("version") == VERSION and receipt.get("source_sha256") == SOURCE_SHA256:
        current = installed_version()
        if receipt.get("binary_sha256") == current["sha256"]:
            return {"version": VERSION, "binary_sha256": current["sha256"], "cached": True}
    raise ValueError("HAProxy is not installed; run install first")


def install(parameters):
    env = environment(parameters)
    _check_log_level(env["log_level"])
    receipt = _receipt()
    if receipt and receipt.get("version") == VERSION and receipt.get("source_sha256") == SOURCE_SHA256:
        try:
            current = installed_version()
            if receipt.get("binary_sha256") == current["sha256"]:
                return {"version": VERSION, "binary_sha256": current["sha256"], "cached": True}
        except ValueError:
            pass
    url = env["source_url"] or SOURCE_URL
    source = _install_source(url)
    if not (SOURCE_HOME / "haproxy").is_file():
        # build from the extracted pinned source; keep build output in the tree
        jobs = str(os.cpu_count() or 2)
        process = subprocess.run(["make", "-j" + jobs] + BUILD_FLAGS, cwd=str(SOURCE_HOME),
                                 stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                 timeout=3600, check=False, universal_newlines=True)
        if process.returncode != 0 or not (SOURCE_HOME / "haproxy").is_file():
            detail = (process.stderr or "").strip().splitlines()[-1:] or ["unknown build error"]
            raise ValueError("HAProxy build failed: " + str(detail[0])[:300])
    no_links(PREFIX)
    directory(PREFIX, "root", 0o755)
    sbin = PREFIX / "sbin"
    directory(sbin, "root", 0o755)
    target = sbin / "haproxy"
    no_links(target)
    if (SOURCE_HOME / "haproxy").is_file():
        shutil.copyfile(str(SOURCE_HOME / "haproxy"), str(target) + ".new")
        os.chmod(str(target) + ".new", 0o755)
        os.replace(str(target) + ".new", str(target))
    version = installed_version()
    receipt_value = {
        "schema_version": 1, "version": VERSION, "source_url": url,
        "source_sha256": SOURCE_SHA256, "source_sha512": SOURCE_SHA512,
        "archive_receipt": source, "binary_sha256": version["sha256"],
        "build_flags": BUILD_FLAGS,
    }
    owned_file(RECEIPT, json.dumps(receipt_value, sort_keys=True), "root", 0o644)
    return {"version": VERSION, "binary_sha256": version["sha256"], "cached": False}


def _proxy_and_portal(parameters):
    proxy_raw = section(parameters, "haproxy-proxy")
    portal_raw = section(parameters, "haproxy-portal")
    proxy = proxygen.parse_proxy(proxy_raw)
    portal = proxygen.parse_portal(portal_raw)
    links_text = native_content(parameters, "haproxy-links", fallback="")
    links = proxygen.parse_links(links_text)
    return proxy, portal, links


def _cluster_configs(parameters):
    value = parameters.get("cluster_configurations")
    if isinstance(value, dict) and value:
        return value
    path = Path("/var/lib/ambari-agent/cache/cluster_cache/configurations.json")
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data:
            first = next(iter(data.values()))
            if isinstance(first, dict) and isinstance(first.get("configurations"), dict):
                return first["configurations"]
    return {}


def _stack_values(parameters):
    stack = parameters.get("stack_name")
    version = parameters.get("stack_version")
    cluster = parameters.get("cluster_name")
    if not (isinstance(stack, str) and stack and isinstance(version, str) and version):
        # Some Ambari task types (for example SERVICE_CHECK) omit stack_name and
        # stack_version from the command configuration. The agent cache keeps
        # them in metadata.json per cluster; this package only targets the
        # REDOOP 9.2.0 stack, so prefer that pair when several are cached.
        try:
            data = json.loads(Path("/var/lib/ambari-agent/cache/cluster_cache/metadata.json").read_text(encoding="utf-8"))
            found = set()
            for value in data.values():
                if isinstance(value, dict):
                    level = value.get("clusterLevelParams") or {}
                    name = level.get("stack_name")
                    number = level.get("stack_version")
                    if isinstance(name, str) and name and isinstance(number, str) and number:
                        found.add((name, number))
            if ("REDOOP", "9.2.0") in found:
                stack, version = "REDOOP", "9.2.0"
            elif len(found) == 1:
                stack, version = next(iter(found))
            else:
                raise ValueError("The stack name and version are not available in this execution")
        except OSError:
            raise ValueError("The stack name and version are not available in this execution")
    if not (isinstance(cluster, str) and cluster):
        try:
            data = json.loads(Path("/var/lib/ambari-agent/cache/cluster_cache/configurations.json").read_text(encoding="utf-8"))
            if isinstance(data, dict) and data:
                cluster = next(iter(data))
        except OSError:
            pass
    return stack, version, cluster if isinstance(cluster, str) else ""


def _discover(proxy, parameters):
    source = proxy["ambari_source"]
    has_api = bool(proxy["ambari_url"] and proxy["ambari_user"] and proxy["ambari_password"])
    if source == "auto":
        source = "api" if has_api else "local"
    if source not in ("local", "api"):
        raise ValueError("Invalid ambari_source")
    stack, version, cluster = _stack_values(parameters)
    if source == "api":
        if not has_api:
            raise ValueError("ambari_url, ambari_user and ambari_password are required for the API source")
        return proxygen.discover_api(proxy["ambari_url"], proxy["ambari_user"], proxy["ambari_password"],
                                     cluster, stack, version)
    return proxygen.discover_local(stack, version, snapshot=parameters.get("definition_snapshot"))


def _user_digest(rendered):
    masked = re.sub(r"(?m)^(\s*stats\s+auth\s+)\S+", r"\1<redacted>", rendered)
    masked = re.sub(r"(?m)^(\s*user\s+\S+\s+(?:password|insecure-password)\s+)\S+",
                    r"\1<redacted>", masked)
    return hashlib.sha256(masked.encode("utf-8")).hexdigest()


def _binds(text):
    ports = set()
    for match in re.finditer(r"(?m)^\s*bind\s+([^#\n]+)", text):
        for token in re.split(r"[\s,]+", match.group(1)):
            found = re.search(r":(\d+)$", token)
            if found:
                ports.add(int(found.group(1)))
    return ports


def _render_user(parameters, env):
    _check_log_level(env["log_level"])
    rendered = render_content(parameters, "haproxy-conf", {
        "maxconn": env["maxconn"], "nbthread": env["nbthread"],
        "runtime_socket": env["runtime_socket"], "log_level": env["log_level"],
    })
    if not rendered or not rendered.strip():
        raise ValueError("haproxy-conf/content must not be empty")
    left = sorted(set(re.findall(r"\{\{[A-Za-z0-9_]+\}\}", rendered)))
    if left:
        raise ValueError("Unknown placeholder(s) in haproxy-conf: " + ", ".join(left))
    if not re.search(r"(?m)^\s*stats\s+socket\s+" + re.escape(env["runtime_socket"]) + r"\b", rendered):
        raise ValueError("haproxy.cfg must define: stats socket %s mode 660 level admin" % env["runtime_socket"])
    if not re.search(r"(?m)^\s*user\s+haproxy\b", rendered) or not re.search(r"(?m)^\s*group\s+haproxy\b", rendered):
        raise ValueError("haproxy.cfg must drop privileges with user/group haproxy")
    bind_ports = _binds(rendered)
    if env["management_port"] in bind_ports:
        raise ValueError("management_port must not also be bound by haproxy.cfg")
    if env["enable_stats"] and env["stats_port"] in bind_ports:
        raise ValueError("stats_port must not also be bound by haproxy.cfg")
    return rendered


def _managed_block(env, config_digest, proxy_digest, proxy_links):
    lines = [
        "# Ambari managed health block; regenerated on every configure.",
        "listen ambari_haproxy_health",
        "    mode http",
        "    bind *:%d" % env["management_port"],
        "    acl ambari_health_path path /__ambari/health",
        "    http-request return status 200 content-type text/plain string \"service=HAPROXY version=%s config_sha256=%s proxy_manifest_sha256=%s proxy_links=%d\" if ambari_health_path" % (
            VERSION, config_digest, proxy_digest, proxy_links),
        "    http-request return status 404 content-type text/plain string \"not found\"",
        "",
    ]
    if env["enable_stats"]:
        lines.extend([
            "listen ambari_haproxy_stats",
            "    mode http",
            "    bind *:%d" % env["stats_port"],
            "    stats enable",
            "    stats uri /__ambari/stats",
            "    stats refresh 10s",
            "    stats show-legends",
            "    stats auth %s:%s" % (env["stats_username"], env["stats_password"]),
            "",
        ])
    return "\n".join(lines)


def _manifest_digest(manifest):
    return hashlib.sha256(json.dumps(manifest, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=True).encode("utf-8")).hexdigest()


def _proxy_digest(manifest, config):
    payload = json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n" + config
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _build_proxy(parameters, proxy, portal, links, env):
    configs = _cluster_configs(parameters)
    if proxy["enabled"]:
        data = _discover(proxy, parameters)
        proxy = dict(proxy)
        proxy["ambari_source"] = data["source"]
        services = data["services"]
        quicklinks = data["quicklinks"]
        topology = data["topology"]
    else:
        services, quicklinks, topology = [], {}, {}
    reserved = {env["management_port"], env["stats_port"], proxy["public_port"]}
    pieces = proxygen.build(proxy, portal, links, configs, services, quicklinks, topology,
                            hostname=parameters.get("hostname", ""), reserved_ports=reserved)
    pieces["digest"] = _proxy_digest(pieces["manifest"], pieces["config"])
    pieces["links_count"] = len(pieces["public_links"]) if portal["enabled"] else 0
    return pieces


def _write_config(parameters, generate):
    env = environment(parameters)
    proxy, portal, links = _proxy_and_portal(parameters)
    for path, mode in ((CONF, 0o750), (PORTAL_DIR, 0o755), (DATA, 0o750), (LOG, 0o750), (RUN, 0o755)):
        directory(path, "root", mode)
    try:
        shutil.chown(str(CONF), "root", "haproxy")
    except (LookupError, OSError):
        raise ValueError("The haproxy group must exist before configuring the service")
    if generate:
        pieces = _build_proxy(parameters, proxy, portal, links, env)
    else:
        if not GENERATED_FILE.is_file() or not MANIFEST_FILE.is_file():
            raise ValueError("Generated proxy files are missing; enable refresh to generate them")
        manifest = json.loads(MANIFEST_FILE.read_text(encoding="utf-8"))
        config = GENERATED_FILE.read_text(encoding="utf-8")
        pieces = {"config": config, "manifest": manifest, "public": None,
                  "digest": _proxy_digest(manifest, config), "public_links": manifest.get("links", []),
                  "links_count": len(manifest.get("links", []))}
        if portal["enabled"] and PORTAL_MANIFEST.is_file():
            pieces["public"] = json.loads(PORTAL_MANIFEST.read_text(encoding="utf-8"))
    user_text = _render_user(parameters, env)
    digest = _user_digest(user_text)
    managed = _managed_block(env, digest, pieces["digest"], pieces["links_count"])
    generated_ports = _binds(pieces["config"])
    if generated_ports & _binds(user_text):
        raise ValueError("Generated proxy ports conflict with bind ports in haproxy.cfg")
    if env["management_port"] in generated_ports or (env["enable_stats"] and env["stats_port"] in generated_ports):
        raise ValueError("Generated proxy routes conflict with the management or statistics port")
    if portal["enabled"]:
        reserved_portal = {env["management_port"], env["stats_port"], proxy["public_port"], portal["portal_port"]}
        if portal["portal_backend_port"] in reserved_portal:
            raise ValueError("portal_backend_port conflicts with another HAProxy listener")

    files = {USER_FILE.name: (user_text, "root", 0o640),
             GENERATED_FILE.name: (pieces["config"], "root", 0o640),
             MANAGED_FILE.name: (managed, "root", 0o640),
             MANIFEST_FILE.name: (json.dumps(pieces["manifest"], indent=2, sort_keys=True) + "\n", "root", 0o640)}
    if portal["enabled"]:
        if pieces.get("public") is None:
            raise ValueError("The portal manifest is missing while the portal is enabled")
        files[PORTAL_MANIFEST.name] = (json.dumps(pieces["public"], indent=2, sort_keys=True) + "\n", "root", 0o644)
        # The generated configuration refers to these files by absolute path,
        # so they must exist before haproxy -c resolves the configuration.
        _write_portal_assets()
        owned_file(PORTAL_MANIFEST, files[PORTAL_MANIFEST.name][0], "root", 0o644)

    with tempfile.TemporaryDirectory(prefix=".haproxy-stage-", dir=str(CONF)) as work:
        stage = Path(work)
        candidates = []
        for name, (text, _, _) in files.items():
            path = stage / name
            path.write_text(text, encoding="utf-8")
            candidates.append(str(path))
        command = [str(BINARY), "-c", "-f", candidates[0], "-f", candidates[1], "-f", candidates[2]]
        process = subprocess.run(command, cwd=str(CONF), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 timeout=120, check=False, universal_newlines=True)
        if process.returncode != 0:
            detail = (process.stderr or "").strip()
            detail = re.sub(r"(stats\s+auth\s+)\S+", r"\1<redacted>", detail)
            raise ValueError("haproxy -c rejected the configuration: " + detail[:500])
    for name, (text, user, mode) in files.items():
        owned_file(CONF / name, text, user, mode)
    return {"files": sorted(files), "config_sha256": digest, "proxy_manifest_sha256": pieces["digest"],
            "proxy_links": pieces["links_count"], "portal_origin": pieces.get("portal_origin"),
            "needs_reload": _running_digest() != (digest, pieces["digest"])}


def _write_portal_assets():
    source = Path(__file__).with_name("portal")
    for name in ("index.html", "portal.js", "portal.css", "empty.html"):
        owned_file(PORTAL_DIR / name, (source / name).read_text(encoding="utf-8"), "root", 0o644)
    owned_file(CONF / "portal_server.py", Path(__file__).with_name("portal_server.py").read_text(encoding="utf-8"),
               "root", 0o755)
    vendor = PORTAL_DIR / "vendor"
    directory(vendor, "root", 0o755)
    for name in ("wujie.iife.js", "LICENSE.wujie.txt"):
        owned_file(vendor / name, (source / "vendor" / name).read_text(encoding="utf-8"), "root", 0o644)


def _health(host, port, timeout=8):
    url = "http://%s:%d/__ambari/health" % (host, port)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url, timeout=timeout) as response:
        if response.status != 200:
            raise CheckFailure({"stage": "health", "host": host, "port": port,
                                "error_type": "HTTPStatus", "configuration_error": "Health endpoint returned an unexpected status"})
        body = response.read(4096)
    text = body.decode("utf-8", "replace").strip()
    values = {}
    for token in text.split():
        key, _, value = token.partition("=")
        values[key] = value
    if values.get("service") != "HAPROXY" or "config_sha256" not in values:
        raise CheckFailure({"stage": "health", "host": host, "port": port,
                            "configuration_error": "Unexpected health endpoint payload"})
    return values


def _running_digest(host="127.0.0.1"):
    if not BINARY.is_file():
        return None
    if not (CONF / "haproxy.cfg").is_file():
        return None
    try:
        parameters = {}
        env = environment({"management_port": _env_management_port()})
        values = _health(host, env["management_port"])
        return values.get("config_sha256"), values.get("proxy_manifest_sha256")
    except Exception:
        return None


def _env_management_port():
    for line in (CONF / "ambari-managed.cfg").read_text(encoding="utf-8").splitlines() if (CONF / "ambari-managed.cfg").is_file() else []:
        match = re.match(r"\s*bind\s+\*:(\d+)\s*$", line)
        if match:
            return match.group(1)
    return "8405"


def _wait_ready(host, port, expected_config, expected_proxy, seconds=40):
    deadline = time.monotonic() + seconds
    last_error = None
    while time.monotonic() <= deadline:
        try:
            values = _health(host, port)
            if values.get("version") != VERSION:
                raise CheckFailure({"stage": "health", "host": host,
                                    "configuration_error": "HAProxy version mismatch"})
            if values.get("config_sha256") != expected_config or values.get("proxy_manifest_sha256") != expected_proxy:
                raise CheckFailure({"stage": "health", "host": host,
                                    "configuration_error": "HAProxy has not loaded the saved configuration"})
            return values
        except Exception as error:
            last_error = error
            time.sleep(0.5)
    details = {"stage": "start", "host": host, "port": port,
               "configuration_error": "HAProxy did not become ready after start"}
    if isinstance(last_error, CheckFailure):
        details.update(last_error.observation)
    try:
        details["systemd"] = unit_observation(UNIT, None)
    except Exception:
        pass
    raise CheckFailure(details)


def _portal_unit(port):
    source = Path(__file__).with_name("portal_server.py")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    return "\n".join([
        "[Unit]", "Description=Ambari managed HAProxy portal static server",
        "After=network-online.target", "",
        "[Service]", "Type=simple", "User=haproxy", "Group=haproxy",
        'Environment="AMBARI_PORTAL_SOURCE_SHA256=%s"' % digest,
        "ExecStart=%s %s 127.0.0.1 %d" % (observer_python(), CONF / "portal_server.py", port),
        "Restart=no", "TimeoutStopSec=20", "KillMode=control-group",
        "SuccessExitStatus=143", "UMask=0027", "",
        "[Install]", "WantedBy=multi-user.target", ""])


def _sync_portal(portal):
    path = Path("/etc/systemd/system") / PORTAL_UNIT
    try:
        state = unit_observation(PORTAL_UNIT, None)
    except Exception:
        state = {}
    active = state.get("active_state") == "active"
    if not portal["enabled"]:
        if active:
            unit_observation(PORTAL_UNIT, "stop")
        return {"unit": PORTAL_UNIT, "active_state": "inactive"}
    text = _portal_unit(portal["portal_backend_port"])
    changed = True
    if path.is_file():
        try:
            changed = path.read_text(encoding="utf-8") != text
        except OSError:
            changed = True
    if changed:
        owned_file(path, text, "root", 0o644)
        reload_units()
    if active and changed:
        unit_observation(PORTAL_UNIT, "stop")
        active = False
    if not active:
        state = unit_observation(PORTAL_UNIT, "start")
    return state


def _write_unit():
    unit = "\n".join([
        "[Unit]", "Description=Ambari managed HAProxy", "After=network-online.target", "",
        "[Service]", "Type=notify", "User=root", "Group=root",
        "WorkingDirectory=" + str(DATA), "RuntimeDirectory=ambari-haproxy",
        "RuntimeDirectoryMode=0755", "RuntimeDirectoryPreserve=yes",
        "ExecStart=%s -Ws -f %s -f %s -f %s -p %s" % (
            BINARY, USER_FILE, GENERATED_FILE, MANAGED_FILE, RUN / "haproxy.pid"),
        "ExecReload=/bin/kill -USR2 $MAINPID",
        "LimitNOFILE=65536", "Restart=no", "TimeoutStopSec=90", "KillMode=control-group",
        "SuccessExitStatus=143", "UMask=0027", "",
        "[Install]", "WantedBy=multi-user.target", ""])
    owned_file(Path("/etc/systemd/system") / UNIT, unit, "root", 0o644)


def _reload_unit():
    completed = subprocess.run(["systemctl", "reload", UNIT], stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, timeout=90, check=False,
                               universal_newlines=True)
    if completed.returncode != 0:
        detail = (completed.stderr or "").strip().splitlines()[-1:] or ["unknown error"]
        raise RuntimeError("HAProxy reload failed: " + str(detail[0])[:300])
    try:
        return unit_observation(UNIT, None)
    except Exception:
        return {}


def _unit(action):
    _write_unit()
    reload_units()
    return unit_observation(UNIT, action)


def _start_or_reload(parameters):
    env = environment(parameters)
    proxy, portal, _ = _proxy_and_portal(parameters)
    generated = _write_config(parameters, generate=bool(proxy["refresh_on_start"]))
    _write_unit()
    reload_units()
    _sync_portal(portal)
    state = unit_observation(UNIT, None)
    active = state.get("active_state") == "active"
    hostname = parameters.get("hostname") or "127.0.0.1"
    if active:
        try:
            values = _health(hostname, env["management_port"])
        except Exception:
            values = None
        if values and values.get("config_sha256") == generated["config_sha256"] and \
                values.get("proxy_manifest_sha256") == generated["proxy_manifest_sha256"]:
            return {"systemd": state, "reloaded": False, "health": values,
                    "config_sha256": generated["config_sha256"],
                    "proxy_manifest_sha256": generated["proxy_manifest_sha256"]}
        if not proxy["reload_on_change"]:
            raise ValueError("Configuration changed while the service is running; reload_on_change is false")
        # A running master reloads itself through SIGUSR2 (ExecReload).
        state = _reload_unit()
    else:
        state = _unit("start")
    values = _wait_ready(hostname, env["management_port"], generated["config_sha256"],
                         generated["proxy_manifest_sha256"])
    return {"systemd": state, "reloaded": True, "health": values,
            "config_sha256": generated["config_sha256"],
            "proxy_manifest_sha256": generated["proxy_manifest_sha256"]}


def check(request):
    parameters = request["parameters"]
    env = environment(parameters)
    hostname = parameters.get("hostname") or ""
    if not hostname:
        raise ValueError("The current host name is not available")
    try:
        version = installed_version()
    except Exception as error:
        raise CheckFailure({"stage": "install", "configuration_error": str(error)[:300]})
    _ensure_installed()
    proxy, portal, links = _proxy_and_portal(parameters)
    user_text = _render_user(parameters, env)
    expected_config = _user_digest(user_text)
    pieces = _build_proxy(parameters, proxy, portal, links, env)
    expected_proxy = pieces["digest"]
    hosts = parameters.get("server_hosts") or hostname
    if isinstance(hosts, str):
        hosts = [item.strip() for item in hosts.split(",") if item.strip()]
    if not hosts:
        raise ValueError("No HAProxy host is assigned")
    observed = {}
    for host in hosts:
        try:
            values = _health(host, env["management_port"])
        except CheckFailure as error:
            raise error
        except Exception as error:
            raise CheckFailure({"stage": "health", "host": host, "port": env["management_port"],
                                "error_type": type(error).__name__,
                                "configuration_error": "HAProxy health endpoint is unreachable on %s:%d" % (host, env["management_port"])})
        if values.get("version") != VERSION:
            raise CheckFailure({"stage": "health", "host": host, "error_type": "VERSION_MISMATCH",
                                "configuration_error": "HAProxy version on %s does not match %s" % (host, VERSION)})
        if values.get("config_sha256") != expected_config:
            raise CheckFailure({"stage": "health", "host": host, "error_type": "CONFIG_NOT_APPLIED",
                                "configuration_error": "HAProxy on %s has not loaded the saved configuration" % host})
        if values.get("proxy_manifest_sha256") != expected_proxy:
            raise CheckFailure({"stage": "health", "host": host, "error_type": "PROXY_MANIFEST_MISMATCH",
                                "configuration_error": "HAProxy on %s serves a different proxy manifest" % host})
        if values.get("proxy_links") != str(pieces["links_count"]):
            raise CheckFailure({"stage": "health", "host": host, "error_type": "PROXY_LINK_COUNT_MISMATCH",
                                "configuration_error": "HAProxy on %s reports a different proxy link count" % host})
        observed[host] = values
    checked_binds = []
    if hostname in hosts:
        ports = set()
        ports |= _binds(user_text)
        ports |= _binds(pieces["config"])
        for port in sorted(ports):
            if port in (env["management_port"], env["stats_port"]):
                continue
            try:
                sock = socket.create_connection(("127.0.0.1", port), timeout=3)
                sock.close()
                checked_binds.append(port)
            except OSError:
                raise CheckFailure({"stage": "listener", "host": hostname, "port": port,
                                    "error_type": "LISTENER_DOWN",
                                    "configuration_error": "HAProxy listener %d is not reachable on %s" % (port, hostname)})
    portal_checked = False
    if portal["enabled"]:
        if proxy["mode"] == "vhost":
            portal_host = pieces.get("portal_vhost") or ("portal." + proxy["base_domain"])
            portal_url = "http://127.0.0.1:%d/" % proxy["public_port"]
            headers = {"Host": portal_host}
            manifest_url = "http://127.0.0.1:%d/__ambari/portal.json" % proxy["public_port"]
            manifest_headers = {"Host": portal_host}
        else:
            portal_url = "http://127.0.0.1:%d/" % portal["portal_port"]
            headers = {}
            manifest_url = "http://127.0.0.1:%d/__ambari/portal.json" % portal["portal_port"]
            manifest_headers = {}
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(urllib.request.Request(portal_url, headers=headers), timeout=10) as response:
                if response.status != 200:
                    raise ValueError("portal page HTTP status")
                body = response.read(1024 * 1024)
            if b"<html" not in body.lower():
                raise ValueError("portal page is not HTML")
            with opener.open(urllib.request.Request(manifest_url, headers=manifest_headers), timeout=10) as response:
                if response.status != 200:
                    raise ValueError("portal manifest HTTP status")
                public = json.loads(response.read(1024 * 1024).decode("utf-8"))
            if public.get("portal_origin") != pieces.get("portal_origin"):
                raise ValueError("portal manifest origin differs from the generated configuration")
            portal_checked = True
        except Exception as error:
            raise CheckFailure({"stage": "portal", "host": hostname, "error_type": "PORTAL_UNAVAILABLE",
                                "configuration_error": "HAProxy portal is not reachable: " + type(error).__name__})
    return {"version": version["version"], "hosts": sorted(hosts), "config_sha256": expected_config,
            "proxy_manifest_sha256": expected_proxy, "proxy_links": pieces["links_count"],
            "listeners_checked": checked_binds, "health": observed, "portal_checked": portal_checked}


def execute(request):
    parameters, action = request["parameters"], request["action"]
    if action == "install":
        return {"software": install(parameters)}
    if action == "version":
        return {"software": installed_version()}
    if action == "configure":
        return {"configuration": _write_config(parameters, generate=True)}
    if action == "check":
        return {"check": check(request)}
    if action == "refresh_proxy":
        generated = _write_config(parameters, generate=True)
        proxy, portal, _ = _proxy_and_portal(parameters)
        _sync_portal(portal)
        state = unit_observation(UNIT, None)
        reloaded = False
        if state.get("active_state") == "active":
            if proxy["reload_on_change"]:
                _reload_unit()
                _wait_ready(parameters.get("hostname") or "127.0.0.1",
                            environment(parameters)["management_port"],
                            generated["config_sha256"], generated["proxy_manifest_sha256"])
                reloaded = True
            else:
                raise ValueError("Configuration changed while the service is running; reload_on_change is false")
        return {"configuration": generated, "reloaded": reloaded}
    if action == "start":
        return _start_or_reload(parameters)
    if action == "stop":
        _sync_portal({"enabled": False})
        return {"systemd": _unit("stop")}
    if action == "status":
        observed = unit_observation(UNIT, None)
        if observed.get("active_state") != "active":
            raise RuntimeError("HAProxy is not active")
        return {"systemd": observed}
    raise ValueError("Unsupported HAProxy action")


def describe(error):
    if isinstance(error, CheckFailure):
        observation = dict(error.observation)
    else:
        observation = {"error_type": type(error).__name__}
        message = str(error).strip()
        if message:
            observation["configuration_error"] = re.sub(r"(stats\s+auth\s+)\S+", r"\1<redacted>", message)[:512]
    if "configuration_error" not in observation:
        text = str(error).strip()
        if text:
            observation["configuration_error"] = text[:512]
        elif observation.get("stage"):
            observation["configuration_error"] = "HAProxy operation failed at stage " + str(observation["stage"])
        else:
            observation["configuration_error"] = "HAProxy operation failed"
    return observation


def main():
    request = validate_request(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    if isinstance(request.get("parameters"), dict):
        request["parameters"].setdefault("definition_snapshot", request.get("definition_snapshot", ""))
    try:
        value = result(request, "APPLIED", execute(request))
    except CheckFailure as error:
        value = result(request, "UNRESOLVED", describe(error))
        atomic_json(sys.argv[2], value)
        raise SystemExit(1)
    except Exception as error:
        value = result(request, "UNRESOLVED", describe(error))
        atomic_json(sys.argv[2], value)
        raise SystemExit(1)
    atomic_json(sys.argv[2], value)


def result(request, outcome, observations):
    return dict({key: request[key] for key in
                 ("schema_version", "definition_snapshot", "execution_id", "task_id", "action")},
                outcome=outcome, observations=observations)


if __name__ == "__main__":
    main()

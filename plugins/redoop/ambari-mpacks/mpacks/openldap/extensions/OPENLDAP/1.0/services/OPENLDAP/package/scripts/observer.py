#!/usr/bin/env python3
"""Structured OpenLDAP observation and lifecycle actions for Ambari."""

import base64
import hashlib
import json
import os
import pwd
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from content_files import render, replace as replace_file, result as action_result, transaction
from native_config import ConfigurationError
from observations import atomic_json, platform_identity, unit_observation, validate_request

import openldap_config as cfg

BUILD_TIMEOUT = 1800
COMMAND_TIMEOUT = 120


def run(args, timeout=COMMAND_TIMEOUT, cwd=None):
    return subprocess.run(
        args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        universal_newlines=True, timeout=timeout, cwd=cwd, check=False)


def tail(result, limit=1600):
    text = ((result.stderr or "") + "\n" + (result.stdout or "")).strip()
    text = re.sub(r"[ \t]+", " ", text)
    return text[-limit:]


def sha256_file(path):
    digest = hashlib.sha256()
    with open(str(path), "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def require_platform():
    try:
        identity = platform_identity()
    except Exception:
        identity = None
    if identity != ("rocky", "8"):
        raise ValueError("This OpenLDAP definition supports only Rocky Linux 8")


def ensure_account():
    try:
        account = pwd.getpwnam("openldap")
    except KeyError:
        group = run(["groupadd", "-r", "openldap"], timeout=60)
        if group.returncode not in (0, 9):
            raise RuntimeError("Could not create the openldap group: " + tail(group))
        user = run(["useradd", "-r", "-g", "openldap", "-M", "-d", cfg.DATA_DIR,
                    "-s", "/sbin/nologin", "openldap"], timeout=60)
        if user.returncode != 0:
            raise RuntimeError("Could not create the openldap user: " + tail(user))
        try:
            account = pwd.getpwnam("openldap")
        except KeyError:
            raise RuntimeError("The openldap account is missing after creation")
    if account.pw_uid == 0:
        raise RuntimeError("The openldap account must not be root")
    return account


def ensure_directories(account):
    os.makedirs(cfg.CONF_DIR, mode=0o755, exist_ok=True)
    os.chown(cfg.CONF_DIR, 0, 0)
    os.chmod(cfg.CONF_DIR, 0o755)
    for path, mode in ((cfg.DATA_DIR, 0o700), (cfg.RUN_DIR, 0o750), (cfg.LOG_DIR, 0o750)):
        os.makedirs(path, mode=mode, exist_ok=True)
        os.chown(path, account.pw_uid, account.pw_gid)
        os.chmod(path, mode)


def read_version():
    result = run([cfg.SLAPD, "-VV"], timeout=30)
    text = (result.stdout or "") + (result.stderr or "")
    match = re.search(r"slapd (\d+\.\d+\.\d+)", text)
    if not match:
        raise RuntimeError("Could not identify the installed OpenLDAP server version")
    return match.group(1)


def verify_installed():
    receipt_path = Path(cfg.RECEIPT)
    if not receipt_path.is_file():
        raise RuntimeError("OpenLDAP is not installed by this service definition")
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise RuntimeError("The OpenLDAP installation receipt is unreadable")
    if (not isinstance(receipt, dict) or receipt.get("schema_version") != 1
            or receipt.get("version") != cfg.VERSION
            or receipt.get("source_sha256") != cfg.SOURCE_SHA256):
        raise RuntimeError("The OpenLDAP installation receipt belongs to a different definition")
    if not Path(cfg.SLAPD).is_file():
        raise RuntimeError("The OpenLDAP slapd binary is missing")
    binary_digest = sha256_file(cfg.SLAPD)
    if binary_digest != receipt.get("slapd_sha256"):
        raise RuntimeError("The OpenLDAP slapd binary differs from the installed receipt")
    version = read_version()
    if version != cfg.VERSION:
        raise RuntimeError("The OpenLDAP binary reports a different version")
    return {"name": "openldap", "version": version,
            "source_url": receipt.get("source_url"),
            "source_sha256": receipt.get("source_sha256"),
            "slapd_sha256": binary_digest, "prefix": cfg.PREFIX,
            "receipt": str(receipt_path)}


def ensure_secret(explicit_password):
    explicit_password = cfg.password(explicit_password)
    stored = None
    path = Path(cfg.SECRET_FILE)
    if path.is_file():
        try:
            stored = json.loads(path.read_text(encoding="utf-8"))
            if (not isinstance(stored, dict) or not isinstance(stored.get("password"), str)
                    or not isinstance(stored.get("salt"), str)):
                raise ValueError
            salt = base64.b64decode(stored["salt"].encode("ascii"))
            if len(salt) < 4:
                raise ValueError
        except (OSError, ValueError):
            raise ConfigurationError(
                "The OpenLDAP secret file is invalid; restore it or remove it to generate a new password")
        stored_salt = salt
    else:
        stored_salt = None

    if explicit_password:
        password = explicit_password
    elif stored is not None:
        password = stored["password"]
    else:
        password = base64.b64encode(os.urandom(18)).decode("ascii")
    salt = stored_salt if stored_salt is not None else os.urandom(8)

    state = {"password": password, "salt": base64.b64encode(salt).decode("ascii")}
    if stored != state:
        replace_file(path, (json.dumps(state, sort_keys=True) + "\n").encode("utf-8"),
                     0, 0, 0o600)
    return password, salt


def build_software(source_url):
    if Path(cfg.RECEIPT).is_file():
        return verify_installed()
    prefix = Path(cfg.PREFIX)
    if prefix.exists():
        if not (prefix / Path(cfg.OWNED).name).is_file():
            raise RuntimeError("Refusing to replace /opt/ambari-openldap because it was not created by Ambari")
        shutil.rmtree(str(prefix))
    os.makedirs(cfg.PREFIX, mode=0o755)
    owned = Path(cfg.OWNED)
    owned.write_text(cfg.SOURCE_SHA256 + "\n", encoding="ascii")
    os.chmod(str(owned), 0o644)

    workspace = tempfile.mkdtemp(prefix="ambari-openldap-build-", dir="/var/tmp")
    try:
        archive = os.path.join(workspace, "openldap-2.6.16.tgz")
        download = run(["curl", "--fail", "--location", "--silent", "--show-error",
                        "--retry", "3", "--connect-timeout", "20", "--max-time", "900",
                        "--output", archive, source_url], timeout=960)
        if download.returncode != 0:
            raise RuntimeError("OpenLDAP source download failed: " + tail(download))
        if sha256_file(archive) != cfg.SOURCE_SHA256:
            raise RuntimeError("OpenLDAP source archive does not match the pinned SHA-256")
        with tarfile.open(archive, "r:gz") as tar:
            for member in tar.getmembers():
                name = member.name
                if name.startswith("/") or ".." in name.split("/"):
                    raise RuntimeError("OpenLDAP source archive contains an unsafe path")
            tar.extractall(workspace)
        source = os.path.join(workspace, "openldap-2.6.16")
        options = ["--prefix=" + cfg.PREFIX, "--sysconfdir=" + cfg.CONF_DIR,
                   "--localstatedir=/var", "--enable-mdb", "--enable-modules=no",
                   "--without-cyrus-sasl", "--with-tls=openssl", "--disable-sql"]
        stages = [
            (["./configure"] + options, 900, "configure"),
            (["/usr/bin/make", "depend"], 600, "make depend"),
            (["/usr/bin/make", "-j%d" % max(1, min(8, os.cpu_count() or 2))], BUILD_TIMEOUT, "make"),
            (["/usr/bin/make", "install"], 600, "make install"),
        ]
        for command, timeout, label in stages:
            result = run(command, timeout=timeout, cwd=source)
            if result.returncode != 0:
                raise RuntimeError("OpenLDAP %s failed: %s" % (label, tail(result)))
    finally:
        shutil.rmtree(workspace, ignore_errors=True)

    if not Path(cfg.SLAPD).is_file():
        raise RuntimeError("The OpenLDAP build did not install slapd")
    version = read_version()
    if version != cfg.VERSION:
        raise RuntimeError("The OpenLDAP build reports a different version")
    receipt = {
        "schema_version": 1, "version": cfg.VERSION, "source_url": source_url,
        "source_sha256": cfg.SOURCE_SHA256, "source_sha512": cfg.SOURCE_SHA512,
        "source_sha3_512": cfg.SOURCE_SHA3_512, "slapd_sha256": sha256_file(cfg.SLAPD),
        "installed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    replace_file(Path(cfg.RECEIPT), (json.dumps(receipt, sort_keys=True) + "\n").encode("utf-8"),
                 0, 0, 0o600)
    return verify_installed()


def write_unit(port):
    text = """[Unit]
Description=Apache OpenLDAP server (Ambari managed)
Documentation=https://www.openldap.org/
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=openldap
Group=openldap
RuntimeDirectory=ambari-openldap
RuntimeDirectoryMode=0750
ExecStart={slapd} -d 0 -f {config} -h ldap://0.0.0.0:{port}/
Restart=on-failure
RestartSec=5
LimitNOFILE=65536
AmbientCapabilities=CAP_NET_BIND_SERVICE

[Install]
WantedBy=multi-user.target
""".format(slapd=cfg.SLAPD, config=cfg.CONF_FILE, port=port)
    path = Path(cfg.UNIT_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    changed = not path.is_file() or path.read_text(encoding="utf-8") != text
    if changed:
        replace_file(path, text.encode("utf-8"), 0, 0, 0o644)
    reload_result = run(["systemctl", "daemon-reload"], timeout=60)
    if reload_result.returncode != 0:
        raise RuntimeError("systemd daemon-reload failed: " + tail(reload_result))
    return {"path": str(path), "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "changed": changed}


def configure(request):
    parameters = request["parameters"]
    values = cfg.settings(parameters)
    account = ensure_account()
    ensure_directories(account)
    password, salt = ensure_secret(parameters.get("root_password"))
    content = render(parameters, "openldap-conf", {
        "base_dn": values["base_dn"], "root_dn": values["root_dn"],
        "root_password_hash": cfg.ssha(password, salt),
    })
    if content is None or "{{" in content:
        raise ConfigurationError("openldap-conf contains an unknown placeholder")

    def validate(staged):
        result = run([cfg.SLAPTEST, "-f", str(staged["slapd.conf"]), "-u"], timeout=120)
        if result.returncode != 0:
            raise ConfigurationError("slapd.conf failed slaptest; the previous configuration was kept: " + tail(result))

    with transaction(cfg.CONF_DIR, {"slapd.conf": content}, validate, "openldap") as files:
        unit = write_unit(values["ldap_port"])
        return {"files": files, "unit": unit, "configuration_sha256": cfg.digest_for(values)}


@contextmanager
def password_file(password):
    descriptor, name = tempfile.mkstemp(prefix="ambari-openldap-pw-", dir="/var/tmp")
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(password)
            stream.flush()
            os.fsync(stream.fileno())
        descriptor = -1
        yield name
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        try:
            os.unlink(name)
        except OSError:
            pass


def ldap_search(password, base, scope, attributes, url, bind_dn=None, timeout=30):
    args = [cfg.LDAPSEARCH, "-LLL", "-o", "ldif-wrap=no", "-x", "-H", url]
    if bind_dn:
        with password_file(password) as secret:
            args += ["-D", bind_dn, "-y", secret]
            args += ["-b", base, "-s", scope] + attributes
            return run(args, timeout=timeout)
    args += ["-b", base, "-s", scope] + attributes
    return run(args, timeout=timeout)


def lookup_entry(dn, values, password, url):
    result = ldap_search(password, dn, "base", ["dn", "description"], url,
                         bind_dn=values["root_dn"])
    if result.returncode == 32:
        return None
    if result.returncode != 0:
        raise RuntimeError("LDAP search for %s failed (exit %d): %s"
                           % (dn, result.returncode, tail(result)))
    entries = cfg.parse_ldif(result.stdout or "")
    if not entries:
        return None
    if (entries[0].get("dn") or [""])[0].lower() != dn.lower():
        raise RuntimeError("LDAP returned a foreign entry for " + dn)
    return entries[0]


def ldap_write(tool, ldif, values, password, url):
    descriptor, name = tempfile.mkstemp(prefix="ambari-openldap-ldif-", dir="/var/tmp")
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(ldif)
            stream.flush()
            os.fsync(stream.fileno())
        with password_file(password) as secret:
            return run([tool, "-x", "-H", url, "-D", values["root_dn"], "-y", secret,
                        "-f", name], timeout=60)
    finally:
        try:
            os.unlink(name)
        except OSError:
            pass


def ensure_entries(values, password):
    url = "ldap://127.0.0.1:%d" % values["ldap_port"]
    base = values["base_dn"]
    digest = cfg.digest_for(values)
    created = None

    if lookup_entry(base, values, password, url) is None:
        result = ldap_write(cfg.LDAPADD, cfg.base_entry_ldif(base), values, password, url)
        if result.returncode != 0:
            raise RuntimeError("Could not create the OpenLDAP base entry: " + tail(result))
        created = True
        if lookup_entry(base, values, password, url) is None:
            raise RuntimeError("The OpenLDAP base entry is missing after creation")

    marker_dn = cfg.marker_dn(base)
    updated = False
    marker = lookup_entry(marker_dn, values, password, url)
    if marker is None:
        result = ldap_write(cfg.LDAPADD, cfg.marker_entry_ldif(base, digest),
                            values, password, url)
        if result.returncode != 0:
            raise RuntimeError("Could not create the OpenLDAP health marker: " + tail(result))
        updated = True
    elif (marker.get("description") or [None])[0] != digest:
        result = ldap_write(cfg.LDAPMODIFY, cfg.marker_modify_ldif(base, digest),
                            values, password, url)
        if result.returncode != 0:
            raise RuntimeError("Could not update the OpenLDAP health marker: " + tail(result))
        updated = True

    final = lookup_entry(marker_dn, values, password, url)
    if final is None or (final.get("description") or [None])[0] != digest:
        raise RuntimeError("The OpenLDAP health marker does not match the requested configuration")
    return {"base_dn": base, "base_created": bool(created), "marker_dn": marker_dn,
            "marker_updated": updated, "configuration_sha256": digest}


def wait_for_bind(values, password, timeout=30):
    url = "ldap://127.0.0.1:%d" % values["ldap_port"]
    deadline = time.monotonic() + timeout
    last = None
    while True:
        last = ldap_search(password, "", "base", ["namingContexts"], url,
                           bind_dn=values["root_dn"], timeout=10)
        if last.returncode == 0:
            return
        if time.monotonic() >= deadline:
            break
        time.sleep(0.5)
    raise RuntimeError("OpenLDAP did not accept the rootdn bind after start (exit %d): %s"
                       % (last.returncode, tail(last)))


def slapd_processes():
    pids = []
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            with open("/proc/" + name + "/cmdline", "rb") as stream:
                raw = stream.read()
        except OSError:
            continue
        args = [item.decode("utf-8", "replace") for item in raw.split(b"\0") if item]
        if args and args[0] == cfg.SLAPD and cfg.CONF_FILE in args:
            pids.append(int(name))
    return sorted(pids)


def health(values):
    url = "ldap://127.0.0.1:%d" % values["ldap_port"]
    digest = cfg.digest_for(values)
    systemd = unit_observation(cfg.UNIT)
    if systemd.get("active_state") != "active":
        raise RuntimeError("ambari-openldap.service is not active")
    pids = slapd_processes()
    if not pids:
        raise RuntimeError("No OpenLDAP slapd process is running")
    base_result = ldap_search(None, values["base_dn"], "base", ["dn"], url, timeout=10)
    if base_result.returncode != 0:
        raise RuntimeError("OpenLDAP base entry query failed (exit %d): %s"
                           % (base_result.returncode, tail(base_result)))
    base_entries = cfg.parse_ldif(base_result.stdout or "")
    if not base_entries or (base_entries[0].get("dn") or [""])[0].lower() != values["base_dn"].lower():
        raise RuntimeError("OpenLDAP base entry does not match the configured base_dn")
    marker_dn = cfg.marker_dn(values["base_dn"])
    marker_result = ldap_search(None, marker_dn, "base", ["description"], url, timeout=10)
    if marker_result.returncode != 0:
        raise RuntimeError("OpenLDAP health marker query failed (exit %d): %s"
                           % (marker_result.returncode, tail(marker_result)))
    marker_entries = cfg.parse_ldif(marker_result.stdout or "")
    if not marker_entries or (marker_entries[0].get("description") or [None])[0] != digest:
        raise RuntimeError("OpenLDAP has not loaded the requested configuration")
    return {"endpoint": {"host": "127.0.0.1", "port": values["ldap_port"],
                         "base_dn": values["base_dn"], "marker_dn": marker_dn,
                         "configuration_sha256": digest},
            "systemd": systemd, "processes": pids}


def start_unit():
    state = unit_observation(cfg.UNIT)
    if state.get("active_state") == "active":
        unit_observation(cfg.UNIT, "stop")
    elif slapd_processes():
        raise RuntimeError("An OpenLDAP process is running outside ambari-openldap.service")
    return unit_observation(cfg.UNIT, "start")


def stop_unit():
    systemd = unit_observation(cfg.UNIT, "stop")
    deadline = time.monotonic() + 10
    while slapd_processes() and time.monotonic() < deadline:
        time.sleep(0.2)
    if slapd_processes():
        raise RuntimeError("OpenLDAP processes remain after stopping the unit")
    return systemd


def execute(request):
    action = request["action"]
    parameters = request["parameters"]
    require_platform()
    if action == "install":
        account = ensure_account()
        ensure_directories(account)
        software = build_software(cfg.source_url(parameters.get("source_url")))
        return action_result(request, "APPLIED", {"software": software})

    observed = {"software": verify_installed()}
    if action == "version":
        pass
    elif action == "configure":
        observed.update(configure(request))
    elif action == "start":
        observed.update(configure(request))
        values = cfg.settings(parameters)
        password, unused_salt = ensure_secret(parameters.get("root_password"))
        observed["systemd"] = start_unit()
        wait_for_bind(values, password)
        observed["entries"] = ensure_entries(values, password)
        observed["health"] = health(values)
    elif action == "stop":
        observed["systemd"] = stop_unit()
    elif action == "health":
        observed["health"] = health(cfg.settings(parameters))
    else:
        raise ValueError("Unsupported OpenLDAP operation")
    return action_result(request, "APPLIED", observed)


if __name__ == "__main__":
    request = validate_request(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    try:
        result = execute(request)
    except Exception as error:
        details = {"error_type": type(error).__name__}
        message = str(error)
        if isinstance(error, ConfigurationError):
            details["configuration_error"] = message
        details["detail"] = message[:800]
        atomic_json(sys.argv[2], action_result(request, "UNRESOLVED", details))
        raise SystemExit(1)
    atomic_json(sys.argv[2], result)

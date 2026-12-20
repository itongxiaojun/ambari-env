#!/usr/bin/env python3
"""Structured KDC observation and lifecycle actions for Ambari."""

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from content_files import replace as replace_file, result as action_result, transaction
from native_config import ConfigurationError
from observations import atomic_json, package_observation, platform_identity, unit_observation, validate_request

import kdc_config as cfg
import ldap_support
import probe

KDB5_UTIL = "/usr/sbin/kdb5_util"
KDB5_LDAP_UTIL = "/usr/sbin/kdb5_ldap_util"
LDAPSEARCH = "/usr/bin/ldapsearch"
KADMIN_LOCAL = "/usr/sbin/kadmin.local"
KDC = "/usr/sbin/krb5kdc"
KADMIN = "/usr/sbin/kadmind"
CORE_PACKAGES = (
    "krb5-server",
    "krb5-workstation",
    "krb5-libs",
    "python3-dbus",
    "python3-gobject-base",
)
LDAP_PACKAGES = (
    "krb5-server-ldap",
    "openldap-clients",
)
PACKAGES = CORE_PACKAGES + LDAP_PACKAGES
CORE_BINARIES = (
    KDC, KADMIN, KDB5_UTIL, KADMIN_LOCAL,
    "/usr/bin/kinit", "/usr/bin/klist", "/usr/bin/kadmin",
)
LDAP_BINARIES = (KDB5_LDAP_UTIL, LDAPSEARCH)
BINARIES = CORE_BINARIES + LDAP_BINARIES


def run(args, timeout=120, input_text=None, env=None):
    options = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "universal_newlines": True,
        "timeout": timeout,
        "env": env,
        "check": False,
    }
    if input_text is None:
        options["stdin"] = subprocess.DEVNULL
    else:
        options["input"] = input_text
    return subprocess.run(args, **options)


def tail(result, limit=1600):
    text = ((result.stderr or "") + "\n" + (result.stdout or "")).strip()
    text = re.sub(r"[ \t]+", " ", text)
    return text[-limit:]


def require_platform():
    try:
        identity = platform_identity()
    except Exception:
        identity = None
    if identity != ("rocky", "8"):
        raise ValueError("This Kerberos KDC definition supports only Rocky Linux 8")


def sha256_text(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def output_text(result):
    return (result.stdout or "") + "\n" + (result.stderr or "")


def package_versions(ldap=True):
    names = PACKAGES if ldap else CORE_PACKAGES
    return {name: package_observation(name) for name in names}


def binary_checks(ldap=True):
    paths = BINARIES if ldap else CORE_BINARIES
    values = {}
    for path in paths:
        candidate = Path(path)
        if not candidate.is_file():
            raise RuntimeError("Required Kerberos program is missing: " + path)
        values[path] = {"present": True}
    return values


def kadmin_local(query, input_text=None, timeout=120):
    return run([KADMIN_LOCAL, "-q", query], timeout=timeout, input_text=input_text,
               env=cfg.kdc_environment())


def principal_exists(principal_name):
    result = kadmin_local("getprinc " + principal_name)
    return result.returncode == 0 and ("Principal: " + principal_name) in output_text(result)


def generate_password():
    return base64.b64encode(os.urandom(24)).decode("ascii")


def secure_temp_path(directory, prefix):
    descriptor, path = tempfile.mkstemp(prefix=prefix, dir=directory)
    os.close(descriptor)
    os.unlink(path)
    return path


def install_keytab(query, destination, prefix):
    temporary = secure_temp_path(str(Path(destination).parent), prefix)
    try:
        result = kadmin_local("ktadd -k " + temporary + " " + query)
        if result.returncode != 0:
            raise RuntimeError("kadmin.local could not export a keytab: " + tail(result))
        if not Path(temporary).is_file() or Path(temporary).stat().st_size == 0:
            raise RuntimeError("kadmin.local did not create the keytab")
        os.chmod(temporary, 0o600)
        os.chown(temporary, 0, 0)
        os.replace(temporary, destination)
        temporary = None
        return {"path": destination,
                "sha256": hashlib.sha256(Path(destination).read_bytes()).hexdigest()}
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass


def write_units():
    kdc_unit = """[Unit]
Description=Apache Kerberos KDC (Ambari managed)
Documentation=https://web.mit.edu/kerberos/
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStart=/usr/sbin/krb5kdc -n
Environment=KRB5_CONFIG=/etc/ambari-kdc/krb5.conf
Environment=KRB5_KDC_PROFILE=/etc/ambari-kdc/kdc.conf
Environment=KRB5RCACHEDIR=/run/ambari-kdc
RuntimeDirectory=ambari-kdc
RuntimeDirectoryMode=0750
Restart=on-failure
RestartSec=5
LimitNOFILE=65536

[Install]
WantedBy=multi-user.target
"""
    kadmin_unit = """[Unit]
Description=Kerberos administration server (Ambari managed)
Documentation=https://web.mit.edu/kerberos/
After=network-online.target ambari-kdc.service
Wants=network-online.target
Requires=ambari-kdc.service

[Service]
Type=simple
ExecStart=/usr/sbin/kadmind -nofork
Environment=KRB5_CONFIG=/etc/ambari-kdc/krb5.conf
Environment=KRB5_KDC_PROFILE=/etc/ambari-kdc/kdc.conf
Environment=KRB5RCACHEDIR=/run/ambari-kdc
Restart=on-failure
RestartSec=5
LimitNOFILE=65536

[Install]
WantedBy=multi-user.target
"""
    texts = {cfg.UNIT_KDC: kdc_unit, cfg.UNIT_KADMIN: kadmin_unit}
    observations = {}
    for name, text in texts.items():
        path = Path(cfg.UNIT_FILES[name])
        current = path.read_text(encoding="utf-8") if path.is_file() else None
        changed = current != text
        if changed:
            replace_file(path, text.encode("utf-8"), 0, 0, 0o644)
        observations[name] = {"path": str(path), "sha256": sha256_text(text), "changed": changed}
    result = run(["systemctl", "daemon-reload"], timeout=60)
    if result.returncode != 0:
        raise RuntimeError("systemd daemon-reload failed: " + tail(result))
    return observations


def unit_state(name):
    path = cfg.UNIT_FILES.get(name)
    if path is None or not Path(path).is_file():
        return None
    try:
        return unit_observation(name)
    except Exception:
        return None


def kdc_processes():
    pids = []
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            with open("/proc/" + name + "/cmdline", "rb") as stream:
                raw = stream.read()
            with open("/proc/" + name + "/environ", "rb") as stream:
                environment = stream.read().split(b"\0")
        except OSError:
            continue
        arguments = [item.decode("utf-8", "replace") for item in raw.split(b"\0") if item]
        if not arguments or os.path.basename(arguments[0]) not in ("krb5kdc", "kadmind"):
            continue
        if b"KRB5_KDC_PROFILE=" + cfg.KDC_CONF.encode("ascii") in environment:
            pids.append(int(name))
    return sorted(pids)


def stop_units():
    observations = {}
    for name in (cfg.UNIT_KADMIN, cfg.UNIT_KDC):
        state = unit_state(name)
        if state is None:
            observations[name] = None
            continue
        if state.get("active_state") != "inactive":
            observations[name] = unit_observation(name, "stop")
        else:
            observations[name] = state
    for name in (cfg.UNIT_KADMIN, cfg.UNIT_KDC):
        state = unit_state(name)
        if state is not None and state.get("active_state") != "inactive":
            raise RuntimeError(name + " did not become inactive (" + str(state.get("active_state")) + ")")
    pids = kdc_processes()
    if pids:
        raise RuntimeError("KDC processes remain after stopping the service: " + " ".join(str(pid) for pid in pids))
    return observations


def _net_ports(path, tcp):
    ports = set()
    try:
        with open(path, "rt", encoding="ascii") as stream:
            next(stream)
            for line in stream:
                fields = line.split()
                if len(fields) < 4:
                    continue
                if tcp and fields[3] != "0A":
                    continue
                port = int(fields[1].rsplit(":", 1)[1], 16)
                ports.add(port)
    except (OSError, ValueError):
        pass
    return ports


def used_ports():
    result = {}
    for path, tcp, protocol in (("/proc/net/tcp", True, "tcp"),
                                ("/proc/net/tcp6", True, "tcp"),
                                ("/proc/net/udp", False, "udp"),
                                ("/proc/net/udp6", False, "udp")):
        for port in _net_ports(path, tcp):
            result.setdefault(port, set()).add(protocol)
    return result


def port_conflicts(values):
    used = used_ports()
    conflicts = []
    for port, protocols in ((values["kdc_port"], ("tcp", "udp")),
                            (values["kadmin_port"], ("tcp",)),
                            (values["kpasswd_port"], ("tcp", "udp"))):
        actual = used.get(port, set()).intersection(protocols)
        if actual:
            conflicts.append({"port": port, "protocols": sorted(actual)})
    return conflicts


def ensure_directories():
    for directory, mode, marker in ((cfg.CONF_DIR, 0o700, cfg.CONF_OWNED),
                                    (cfg.DATA_DIR, 0o700, cfg.DATA_OWNED)):
        path = Path(directory)
        if path.is_symlink():
            raise RuntimeError("Refusing a symbolic-link KDC directory: " + directory)
        if path.exists():
            owned = Path(marker)
            if not owned.is_file():
                entries = [item.name for item in path.iterdir()]
                if entries:
                    raise RuntimeError("Refusing to use " + directory + " because it was not created by Ambari")
        else:
            path.mkdir(mode=mode, parents=True)
        os.chmod(directory, mode)
        if not Path(marker).is_file():
            replace_file(Path(marker), b"ambari-kdc 1\n", 0, 0, 0o644)
    for directory, mode in ((cfg.LOG_DIR, 0o750), (cfg.RUN_DIR, 0o750)):
        path = Path(directory)
        if not path.exists():
            path.mkdir(mode=mode, parents=True)
        if not path.is_symlink():
            os.chmod(directory, mode)


def _cleanup_partial_database():
    for child in Path(cfg.DATA_DIR).iterdir():
        if child.name.startswith("principal"):
            try:
                if child.is_dir() and not child.is_symlink():
                    shutil.rmtree(str(child))
                else:
                    child.unlink()
            except OSError:
                pass
    for path in (cfg.STASH, cfg.ADMIN_KEYTAB, cfg.CHECK_KEYTAB, cfg.ADMIN_SECRET):
        try:
            os.unlink(path)
        except OSError:
            pass


def _master_password():
    path = Path(cfg.MASTER_PASSWORD)
    if path.is_file():
        value = path.read_text(encoding="utf-8").strip()
        if len(value) < 8:
            raise RuntimeError("The KDC master password file is empty or invalid")
        return value
    value = generate_password()
    replace_file(path, (value + "\n").encode("utf-8"), 0, 0, 0o600)
    return value


def _ldap_input(values, *parts):
    return "\n".join((values["ldap_admin_password"],) + parts) + "\n"


def create_ldap_realm(values):
    master = _master_password()
    result = run(
        [
            KDB5_LDAP_UTIL, "-D", values["ldap_admin_dn"], "-H", values["ldap_servers"][0],
            "-r", values["realm"], "create", "-s", "-sf", cfg.STASH,
        ],
        timeout=300,
        input_text=_ldap_input(values, master, master),
        env=cfg.kdc_environment(),
    )
    if result.returncode != 0:
        raise RuntimeError("kdb5_ldap_util create failed: " + tail(result))
    if not Path(cfg.STASH).is_file():
        raise RuntimeError("kdb5_ldap_util did not create the master key stash file")
    if not ldap_support.realm_principal_exists(values):
        raise RuntimeError("The created Kerberos realm principal is missing from OpenLDAP")


def _ldap_state(values, status, existing=None):
    value = {
        "schema_version": 1,
        "backend": cfg.BACKEND_OPENLDAP,
        "realm": values["realm"],
        "host": values["kdc_host"],
        "status": status,
        "ldap_kerberos_container_dn": values["ldap_kerberos_container_dn"],
        "created_at": (existing or {}).get("created_at") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    return value


def ensure_ldap_database(values):
    state = None
    if Path(cfg.STATE).is_file():
        state = cfg.check_state_identity(values)
    exists = ldap_support.realm_principal_exists(values)
    if state is not None and state.get("status") == "ready":
        if not exists:
            raise RuntimeError("The configured OpenLDAP realm principal is missing; restore it from backup")
        if not Path(cfg.STASH).is_file():
            raise RuntimeError("The KDC master key stash file is missing; restore it from backup")
        return {"state": state, "created": False, "recovered": False}
    if state is not None and state.get("status") == "initializing":
        if exists:
            if not Path(cfg.STASH).is_file():
                raise RuntimeError("The LDAP realm exists but the local master key stash is missing")
            state = dict(state, status="ready")
            cfg.write_state(state)
            return {"state": state, "created": False, "recovered": True}
    elif state is None:
        if exists:
            if not Path(cfg.STASH).is_file():
                raise RuntimeError(
                    "The LDAP realm already exists but the local master key stash is missing; "
                    "restore the KDC master password and stash before starting"
                )
            state = _ldap_state(values, "ready")
            cfg.write_state(state)
            return {"state": state, "created": False, "recovered": True}
        state = _ldap_state(values, "initializing")
        cfg.write_state(state)
    elif state is not None and state.get("status") != "initializing":
        raise RuntimeError("The KDC database state has an unsupported status")
    try:
        create_ldap_realm(values)
    except Exception:
        # The state remains initializing so a later START can inspect and retry.
        raise
    state = dict(state, status="ready")
    cfg.write_state(state)
    return {"state": state, "created": True, "recovered": False}


def ensure_ldap_service_password(values):
    temporary = secure_temp_path(cfg.CONF_DIR, ".service.keyfile-")
    try:
        for label, service_dn, service_password in (
            ("ldap_kdc_dn", values["ldap_kdc_dn"], values["ldap_kdc_password"]),
            ("ldap_kadmind_dn", values["ldap_kadmind_dn"], values["ldap_kadmind_password"]),
        ):
            result = run(
                [
                    KDB5_LDAP_UTIL, "-D", values["ldap_admin_dn"], "-H", values["ldap_servers"][0],
                    "stashsrvpw", "-f", temporary, service_dn,
                ],
                timeout=120,
                input_text=_ldap_input(values, service_password, service_password),
                env=cfg.kdc_environment(),
            )
            if result.returncode != 0:
                raise RuntimeError(
                    "kdb5_ldap_util stashsrvpw failed for " + label + ": " + tail(result)
                )
        if not Path(temporary).is_file() or Path(temporary).stat().st_size == 0:
            raise RuntimeError("kdb5_ldap_util did not create the LDAP service password file")
        os.chmod(temporary, 0o600)
        os.chown(temporary, 0, 0)
        os.replace(temporary, cfg.SERVICE_PASSWORD_FILE)
        temporary = None
        return {
            "path": cfg.SERVICE_PASSWORD_FILE,
            "sha256": hashlib.sha256(Path(cfg.SERVICE_PASSWORD_FILE).read_bytes()).hexdigest(),
        }
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass


def ensure_database(values):
    state_path = Path(cfg.STATE)
    database = Path(cfg.DB)
    stash = Path(cfg.STASH)
    state = None
    if state_path.is_file():
        state = cfg.check_state_identity(values)
    elif database.is_file():
        cfg.check_state_identity(values)

    if state is not None and state.get("status") == "ready":
        if not database.is_file() or not stash.is_file():
            raise RuntimeError("The KDC database or stash file is missing; restore it from backup")
        return {"state": state, "created": False, "recovered": False}
    if state is not None and state.get("status") == "initializing":
        if database.is_file() and stash.is_file():
            result = kadmin_local("listprincs")
            if result.returncode == 0 and cfg.krbtgt_full(values) in output_text(result):
                state["status"] = "ready"
                cfg.write_state(state)
                return {"state": state, "created": False, "recovered": True}
        _cleanup_partial_database()
    elif state is not None:
        raise RuntimeError("The KDC database state has an unsupported status")
    else:
        state = {
            "schema_version": 1,
            "realm": values["realm"],
            "host": values["kdc_host"],
            "status": "initializing",
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        cfg.write_state(state)

    master = _master_password()
    result = run([KDB5_UTIL, "create", "-s", "-r", values["realm"]],
                 timeout=300, input_text=master + "\n" + master + "\n",
                 env=cfg.kdc_environment())
    if result.returncode != 0:
        raise RuntimeError("kdb5_util create failed: " + tail(result))
    if not database.is_file() or not stash.is_file():
        raise RuntimeError("kdb5_util did not create the expected database and stash files")
    result = kadmin_local("listprincs")
    if result.returncode != 0 or cfg.krbtgt_full(values) not in output_text(result):
        raise RuntimeError("The newly created KDC database does not list the realm key")
    state["status"] = "ready"
    cfg.write_state(state)
    return {"state": state, "created": True, "recovered": False}


def ensure_admin(values):
    administrator = cfg.admin_full(values)
    secret = cfg.read_admin_secret()
    configured = values["admin_password"]
    if configured:
        desired = configured
    elif secret is not None and secret.get("principal") == administrator:
        desired = secret["password"]
    else:
        desired = generate_password()
    exists = principal_exists(administrator)
    created = not exists
    changed = False
    if exists:
        if secret is None or secret.get("principal") != administrator or secret.get("password") != desired:
            result = kadmin_local("cpw " + administrator, desired + "\n" + desired + "\n")
            if result.returncode != 0:
                raise RuntimeError("Changing the KDC administrator password failed: " + tail(result))
            changed = True
    else:
        result = kadmin_local("addprinc " + administrator, desired + "\n" + desired + "\n")
        if result.returncode != 0:
            raise RuntimeError("Creating the KDC administrator failed: " + tail(result))
        changed = True
    if not principal_exists(administrator):
        raise RuntimeError("The KDC administrator principal is missing after creation")
    cfg.write_admin_secret(administrator, desired)
    return {"principal": administrator, "created": created, "password_changed": changed,
            "secret": cfg.ADMIN_SECRET}


def ensure_kadmin_keytab(values):
    names = " ".join(("kadmin/admin@" + values["realm"], "kadmin/changepw@" + values["realm"]))
    for name in ("kadmin/admin@" + values["realm"], "kadmin/changepw@" + values["realm"]):
        if not principal_exists(name):
            raise RuntimeError("The KDC database lacks the required principal " + name)
    return install_keytab(names, cfg.ADMIN_KEYTAB, ".kadm5.keytab-")


def ensure_check_principal(values):
    check = cfg.check_full(values)
    exists = principal_exists(check)
    if not exists:
        result = kadmin_local("addprinc -randkey " + check)
        if result.returncode != 0:
            raise RuntimeError("Creating the KDC service-check principal failed: " + tail(result))
    keytab = install_keytab(check, cfg.CHECK_KEYTAB, ".check.keytab-")
    return {"principal": check, "created": not exists, "keytab": keytab}


def wait_for_health(values, timeout=60):
    deadline = time.monotonic() + timeout
    last = None
    while True:
        try:
            return probe.check(cfg.probe_settings(values))
        except Exception as error:
            last = error
            if time.monotonic() >= deadline:
                raise RuntimeError("The KDC did not pass its health check: " + str(last))
            time.sleep(1)


def start_units(values):
    stop_units()
    conflicts = port_conflicts(values)
    if conflicts:
        raise RuntimeError("Required KDC ports are already in use: " +
                           ", ".join("%d/%s" % (item["port"], ",".join(item["protocols"])) for item in conflicts))
    try:
        kdc = unit_observation(cfg.UNIT_KDC, "start")
        kadmin = unit_observation(cfg.UNIT_KADMIN, "start")
        return {cfg.UNIT_KDC: kdc, cfg.UNIT_KADMIN: kadmin}
    except Exception:
        try:
            stop_units()
        except Exception:
            pass
        raise


def configure_action(request):
    values = cfg.settings(request["parameters"])
    rendered = cfg.render_configuration(request["parameters"])
    cfg.validate_configuration(values, rendered)
    cfg.check_state_identity(values)
    ensure_directories()

    def validate(staged):
        actual = {}
        for filename in ("krb5.conf", "kdc.conf", "kadm5.acl"):
            actual[filename] = Path(staged[filename]).read_text(encoding="utf-8")
        if actual != rendered:
            raise ConfigurationError("The staged KDC configuration differs from the requested configuration")
        cfg.validate_configuration(values, actual)

    with transaction(cfg.CONF_DIR, rendered, validate, "root") as files:
        units = write_units()
    return {"files": files, "systemd_units": units,
            "configuration_sha256": cfg.digest_for(values, rendered)}


def install_action(request):
    require_platform()
    software = package_versions()
    ensure_directories()
    units = write_units()
    return {"software": software, "systemd_units": units}


def start_action(request):
    require_platform()
    configured = configure_action(request)
    values = cfg.settings(request["parameters"])
    state = None
    if Path(cfg.STATE).is_file():
        state = cfg.read_state()
    if state is None or state.get("status") != "ready":
        stop_units()
    if values["backend"] == cfg.BACKEND_OPENLDAP:
        ldap_support.preflight(values)
        database = ensure_ldap_database(values)
        service_password = ensure_ldap_service_password(values)
    else:
        database = ensure_database(values)
        service_password = None
    administrator = ensure_admin(values)
    kadmin_keytab = ensure_kadmin_keytab(values)
    check_principal = ensure_check_principal(values)
    units = start_units(values)
    health = wait_for_health(values)
    rendered = cfg.render_configuration(request["parameters"])
    digest = cfg.write_marker(values, rendered)
    applied = cfg.verify_applied(values, rendered)
    result = {
        "configuration": configured,
        "database": database,
        "admin": administrator,
        "kadmin_keytab": kadmin_keytab,
        "check_principal": check_principal,
        "systemd": units,
        "health": health,
        "configuration_sha256": digest,
        "applied": applied,
    }
    if service_password is not None:
        result["ldap_service_password"] = service_password
    return result


def stop_action(request):
    require_platform()
    units = stop_units()
    return {"systemd": units, "processes": []}


def health_action(request):
    require_platform()
    values = cfg.settings(request["parameters"])
    rendered = cfg.render_configuration(request["parameters"])
    cfg.validate_configuration(values, rendered)
    applied = cfg.verify_applied(values, rendered)
    health = probe.check(cfg.probe_settings(values))
    return {"applied": applied, "health": health}


def version_action(request):
    require_platform()
    values = cfg.settings(request["parameters"])
    ldap = values["backend"] == cfg.BACKEND_OPENLDAP
    return {"software": package_versions(ldap), "binaries": binary_checks(ldap)}


def execute(request):
    action = request["action"]
    require_platform()
    if action == "install":
        observations = install_action(request)
    elif action == "configure":
        observations = configure_action(request)
    elif action == "start":
        observations = start_action(request)
    elif action == "stop":
        observations = stop_action(request)
    elif action == "health":
        observations = health_action(request)
    elif action == "version":
        observations = version_action(request)
    else:
        raise ValueError("Unsupported Kerberos KDC operation")
    return action_result(request, "APPLIED", observations)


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

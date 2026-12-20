#!/usr/bin/env python3
"""Read-only KDC health probe used by the observer and the Ambari service check."""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile

from observations import package_observation, unit_observation

import kdc_config as cfg
import ldap_support

KINIT = "/usr/bin/kinit"
KLIST = "/usr/bin/klist"
KADMIN = "/usr/bin/kadmin"
KADMIN_LOCAL = "/usr/sbin/kadmin.local"


def run(args, environment, timeout=30, input_text=None):
    options = {
        "env": environment,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "universal_newlines": True,
        "timeout": timeout,
        "check": False,
    }
    if input_text is None:
        options["stdin"] = subprocess.DEVNULL
    else:
        options["input"] = input_text
    return subprocess.run(args, **options)


def output_text(result):
    return (result.stdout or "") + "\n" + (result.stderr or "")


def check(settings):
    units = {}
    for unit in (cfg.UNIT_KDC, cfg.UNIT_KADMIN):
        observation = unit_observation(unit)
        state = observation.get("active_state")
        if state != "active":
            raise RuntimeError(unit + " is not active (" + str(state) + ")")
        units[unit] = observation

    software_names = ["krb5-server", "krb5-workstation", "krb5-libs"]
    if settings.get("backend") == cfg.BACKEND_OPENLDAP:
        software_names.extend(("krb5-server-ldap", "openldap-clients"))
    software = {name: package_observation(name) for name in software_names}
    environment = cfg.kdc_environment()
    admin = cfg.admin_full(settings)
    check_principal = cfg.check_full(settings)
    krbtgt = cfg.krbtgt_full(settings)
    ldap = None
    if settings.get("backend") == cfg.BACKEND_OPENLDAP:
        ldap_support.health(settings)
        ldap = {
            "servers": list(settings["ldap_servers"]),
            "realm_principal": True,
            "service_credentials": True,
        }

    result = run([KADMIN_LOCAL, "-q", "getprinc " + admin], environment, timeout=60)
    if result.returncode != 0 or ("Principal: " + admin) not in output_text(result):
        raise RuntimeError("kadmin.local does not find the configured administrator principal")

    directory = tempfile.mkdtemp(prefix="ambari-kdc-check-", dir="/var/tmp")
    os.chmod(directory, 0o700)
    try:
        ticket_environment = dict(environment)
        ticket_environment["KRB5CCNAME"] = "FILE:" + os.path.join(directory, "ccache")
        result = run(
            [KINIT, "-kt", cfg.CHECK_KEYTAB, check_principal],
            ticket_environment, timeout=60,
        )
        if result.returncode != 0:
            raise RuntimeError("kinit with the service-check keytab failed")
        result = run(
            [KLIST, "-c", os.path.join(directory, "ccache")],
            ticket_environment, timeout=30,
        )
        text = output_text(result)
        if result.returncode != 0 or "Default principal: " + check_principal not in text or krbtgt not in text:
            raise RuntimeError("klist does not show the expected service-check ticket")

        admin_environment = dict(environment)
        admin_environment["KRB5CCNAME"] = "FILE:" + os.path.join(directory, "admin-ccache")
        result = run(
            [KADMIN, "-p", check_principal, "-k", "-t", cfg.CHECK_KEYTAB, "-q", "listprincs"],
            admin_environment, timeout=60,
        )
        text = output_text(result)
        if result.returncode != 0 or admin not in text or krbtgt not in text:
            raise RuntimeError("the kadmin network service did not list the expected principals")
    finally:
        shutil.rmtree(directory, ignore_errors=True)

    observations = {
        "hostname": socket.gethostname(),
        "fqdn": socket.getfqdn(),
        "backend": settings.get("backend", cfg.BACKEND_LOCAL),
        "systemd": units,
        "software": software,
        "admin": {"principal": admin, "present": True},
        "ticket": {"principal": check_principal, "service": krbtgt, "cache": "temporary"},
        "kadmin": {"principal": check_principal, "listprincs": True},
    }
    if ldap is not None:
        observations["ldap"] = ldap
    return observations


def main():
    try:
        with open(sys.argv[1], encoding="utf-8") as source:
            settings = json.load(source)
        observations = check(settings)
        value = {"ok": True, "observations": observations}
        status = 0
    except Exception as error:
        value = {"ok": False, "error_type": type(error).__name__, "detail": str(error)[:800]}
        status = 1
    with open(sys.argv[2], "w", encoding="utf-8") as output:
        json.dump(value, output, sort_keys=True, allow_nan=False)
        output.flush()
        os.fsync(output.fileno())
    raise SystemExit(status)


if __name__ == "__main__":
    main()

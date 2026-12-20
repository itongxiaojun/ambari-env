"""Read-only OpenLDAP checks for the Ambari KDC OpenLDAP backend."""

import os
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

LDAPSEARCH = "/usr/bin/ldapsearch"


@contextmanager
def _credential_file(password):
    directory = tempfile.mkdtemp(prefix="ambari-kdc-ldap-")
    os.chmod(directory, 0o700)
    path = Path(directory) / "credential"
    try:
        path.write_text(password, encoding="utf-8")
        os.chmod(str(path), 0o600)
        yield str(path)
    finally:
        shutil.rmtree(directory, ignore_errors=True)


def _run(arguments, timeout=30):
    return subprocess.run(
        arguments, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        universal_newlines=True, timeout=timeout, check=False,
    )


def escape_filter(value):
    for character, replacement in (
        ("\\", "\\5c"), ("*", "\\2a"), ("(", "\\28"), (")", "\\29"), ("\x00", "\\00")
    ):
        value = value.replace(character, replacement)
    return value


def _search(values, base, scope, filter_text, attributes, bind_dn=None, password=None):
    binary = shutil.which("ldapsearch") or LDAPSEARCH
    if not os.path.isfile(binary):
        raise RuntimeError("ldapsearch is not installed; declare openldap-clients for this service")
    bind_dn = values["ldap_admin_dn"] if bind_dn is None else bind_dn
    password = values["ldap_admin_password"] if password is None else password
    errors = []
    missing = None
    with _credential_file(password) as credential:
        for server in values["ldap_servers"]:
            arguments = [
                binary, "-LLL", "-x", "-o", "ldif-wrap=no",
                "-H", server, "-D", bind_dn, "-y", credential,
                "-b", base, "-s", scope, filter_text,
            ] + list(attributes)
            result = _run(arguments)
            if result.returncode == 0:
                return result
            if result.returncode in (32, 34):
                missing = result
                continue
            errors.append(server + ": " + (result.stderr or "").strip()[:240])
    if missing is not None:
        return missing
    raise RuntimeError("OpenLDAP query failed against all configured servers: " + "; ".join(errors)[:800])


def bind_check(values, dn=None, password=None, label="the configured administrator"):
    result = _search(
        values, "", "base", "(objectClass=*)", ["dn"],
        bind_dn=dn, password=password,
    )
    if result.returncode != 0:
        raise RuntimeError("OpenLDAP bind failed for " + label + "; check the DN and password")
    return True


def schema_check(values):
    result = _search(values, "cn=Subschema", "base", "(objectClass=subschema)", ["attributeTypes"])
    if result.returncode != 0:
        raise RuntimeError(
            "OpenLDAP does not expose the Kerberos schema (krbPrincipalName); load kerberos.schema first"
        )
    if "krbPrincipalName" not in (result.stdout or ""):
        raise RuntimeError(
            "OpenLDAP does not load the Kerberos schema (krbPrincipalName); load kerberos.schema first"
        )
    return True


def service_credentials_check(values):
    bind_check(values, values["ldap_kdc_dn"], values["ldap_kdc_password"], "ldap_kdc_dn")
    bind_check(values, values["ldap_kadmind_dn"], values["ldap_kadmind_password"], "ldap_kadmind_dn")
    return True


def realm_principal_exists(values):
    principal = "krbtgt/" + values["realm"] + "@" + values["realm"]
    result = _search(
        values, values["ldap_kerberos_container_dn"], "sub",
        "(krbPrincipalName=" + escape_filter(principal) + ")",
        ["dn", "krbPrincipalName"],
    )
    if result.returncode in (32, 34):
        return False
    return "dn:" in (result.stdout or "")


def preflight(values):
    bind_check(values)
    schema_check(values)
    service_credentials_check(values)
    return True


def health(values):
    bind_check(values)
    if not realm_principal_exists(values):
        raise RuntimeError("the Kerberos realm principal is missing from the configured OpenLDAP container")
    service_credentials_check(values)
    return True

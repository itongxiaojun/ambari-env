"""Shared configuration, identity and applied-state helpers for the Ambari KDC service."""

import fnmatch
import hashlib
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from native_config import ConfigurationError, section

SERVICE = "KRB5"
COMPONENT = "KRB5_MASTER"
CHECK_PRINCIPAL = "ambari-kdc-check"

BACKEND_LOCAL = "local"
BACKEND_OPENLDAP = "openldap"
BACKENDS = (BACKEND_LOCAL, BACKEND_OPENLDAP)

CONF_DIR = "/etc/ambari-kdc"
KRB5_CONF = CONF_DIR + "/krb5.conf"
KDC_CONF = CONF_DIR + "/kdc.conf"
ACL_FILE = CONF_DIR + "/kadm5.acl"
ADMIN_SECRET = CONF_DIR + "/admin.secret"
MASTER_PASSWORD = CONF_DIR + "/master.password"
CHECK_KEYTAB = CONF_DIR + "/check.keytab"
ADMIN_KEYTAB = CONF_DIR + "/kadm5.keytab"
STASH = CONF_DIR + "/stash"
SERVICE_PASSWORD_FILE = CONF_DIR + "/service.keyfile"
CONF_OWNED = CONF_DIR + "/.ambari-kdc-owned"

DATA_DIR = "/var/lib/ambari-kdc"
DB = DATA_DIR + "/principal"
STATE = DATA_DIR + "/state.json"
MARKER = DATA_DIR + "/configuration.sha256"
DATA_OWNED = DATA_DIR + "/.ambari-kdc-owned"
LOG_DIR = "/var/log/ambari-kdc"
RUN_DIR = "/run/ambari-kdc"

UNIT_KDC = "ambari-kdc.service"
UNIT_KADMIN = "ambari-kadmin.service"
UNIT_FILES = {
    UNIT_KDC: "/etc/systemd/system/ambari-kdc.service",
    UNIT_KADMIN: "/etc/systemd/system/ambari-kadmin.service",
}

REALM_RE = re.compile(r"^[A-Z0-9](?:[A-Z0-9.-]*[A-Z0-9])?$")
DOMAIN_RE = re.compile(r"^[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?$")
PRINCIPAL_RE = re.compile(r"^[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*$")
HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]*$")
ACL_PRIVILEGES = set("admilpx*")


def backend(value):
    if value is None:
        return BACKEND_LOCAL
    if not isinstance(value, str):
        raise ConfigurationError("krb5-config/kdc.backend must be text")
    value = value.strip().lower()
    if not value:
        return BACKEND_LOCAL
    if value not in BACKENDS:
        raise ConfigurationError("krb5-config/kdc.backend must be local or openldap")
    return value


def ldap_dn(value, name):
    if not isinstance(value, str):
        raise ConfigurationError(name + " must be an LDAP distinguished name")
    value = value.strip()
    if not value or any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise ConfigurationError(name + " must be an LDAP distinguished name without control characters")
    labels = []
    for raw in value.split(","):
        label = raw.strip()
        attribute, separator, attribute_value = label.partition("=")
        attribute = attribute.strip()
        attribute_value = attribute_value.strip()
        if (not separator or not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]*", attribute)
                or not attribute_value or "," in attribute_value or "=" in attribute_value
                or any(character in attribute_value for character in "\\\"\r\n\x00")):
            raise ConfigurationError(name + " must be a comma-separated LDAP distinguished name")
        labels.append(attribute + "=" + attribute_value)
    return ",".join(labels)


def credential(value, name):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ConfigurationError(name + " must be text")
    if value and len(value) < 8:
        raise ConfigurationError(name + " must contain at least 8 characters when set")
    if any(character in value for character in "\r\n\x00"):
        raise ConfigurationError(name + " must not contain line breaks or NUL")
    return value


def ldap_server_list(value, name):
    if value is None:
        return []
    if not isinstance(value, str):
        raise ConfigurationError(name + " must be a whitespace- or comma-separated list of LDAP URLs")
    result = []
    for token in [item for item in re.split(r"[\s,]+", value.strip()) if item]:
        try:
            parts = urlsplit(token)
            port_value = parts.port
        except ValueError:
            raise ConfigurationError(name + " contains an invalid LDAP URL")
        if (parts.scheme not in ("ldap", "ldaps") or not parts.hostname
                or parts.username is not None or parts.password is not None
                or parts.query or parts.fragment or parts.path not in ("", "/")
                or port_value is not None and not 1 <= port_value <= 65535):
            raise ConfigurationError(
                name + " entries must look like ldap://host[:port] or ldaps://host[:port] without credentials or query"
            )
        normalized = token.rstrip("/") + "/"
        if normalized not in result:
            result.append(normalized)
    return result


def ldap_host(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ConfigurationError(name + " must be a host name")
    value = value.strip()
    if not HOST_RE.fullmatch(value):
        raise ConfigurationError(name + " must be a host name without whitespace")
    return value


def resolved_ldap_settings(parameters, values):
    if values["backend"] != BACKEND_OPENLDAP:
        return
    stored = parameters.get("openldap", {})
    if not isinstance(stored, dict):
        raise ConfigurationError("Invalid OpenLDAP service context")
    admin_dn = parameters.get("kdc.ldap_admin_dn") or stored.get("root_dn") or ""
    admin_password = parameters.get("kdc.ldap_admin_password") or stored.get("root_password") or ""
    values["ldap_admin_dn"] = ldap_dn(admin_dn, "krb5-config/kdc.ldap_admin_dn or openldap-env/root_dn")
    values["ldap_admin_password"] = credential(
        admin_password, "krb5-config/kdc.ldap_admin_password or openldap-env/root_password"
    )
    if not values["ldap_admin_dn"] or not values["ldap_admin_password"]:
        raise ConfigurationError(
            "The OpenLDAP backend requires a protected LDAP administrator DN and password; "
            "set kdc.ldap_admin_password explicitly or set openldap-env/root_password on the KDC host"
        )
    values["ldap_kerberos_container_dn"] = ldap_dn(
        parameters.get("ldap_kerberos_container_dn"), "krb5-config/ldap_kerberos_container_dn"
    )
    values["ldap_kdc_dn"] = ldap_dn(parameters.get("ldap_kdc_dn"), "krb5-config/ldap_kdc_dn")
    values["ldap_kadmind_dn"] = ldap_dn(parameters.get("ldap_kadmind_dn"), "krb5-config/ldap_kadmind_dn")
    values["ldap_kdc_password"] = credential(
        parameters.get("kdc.ldap_kdc_password"), "krb5-config/kdc.ldap_kdc_password"
    )
    values["ldap_kadmind_password"] = credential(
        parameters.get("kdc.ldap_kadmind_password"), "krb5-config/kdc.ldap_kadmind_password"
    )
    if not values["ldap_kdc_password"] or not values["ldap_kadmind_password"]:
        raise ConfigurationError(
            "The OpenLDAP backend requires protected passwords for ldap_kdc_dn and ldap_kadmind_dn"
        )
    explicit = parameters.get("kdc.ldap_servers")
    servers = ldap_server_list(explicit, "krb5-config/kdc.ldap_servers")
    if not servers:
        hosts = stored.get("hosts", [])
        if not isinstance(hosts, list) or not hosts:
            raise ConfigurationError(
                "krb5-config/kdc.ldap_servers must be set or an OPENLDAP_SERVER host must be assigned"
            )
        raw_port = stored.get("port")
        if raw_port in (None, ""):
            raw_port = 389
        ldap_port = port(raw_port, "openldap-env/ldap_port", 389)
        for index, item in enumerate(hosts):
            server_host = ldap_host(item, "clusterHostInfo/openldap_server_hosts[" + str(index) + "]")
            url = "ldap://" + server_host + ":" + str(ldap_port) + "/"
            if url not in servers:
                servers.append(url)
    values["ldap_servers"] = servers


def state_backend(state):
    value = state.get("backend", BACKEND_LOCAL)
    if value not in BACKENDS:
        raise ConfigurationError("The KDC database state uses an unsupported backend")
    return value


def realm(value):
    if not isinstance(value, str):
        raise ConfigurationError("krb5-config/kdc.realm must be text")
    value = value.strip()
    if not value or not REALM_RE.fullmatch(value):
        raise ConfigurationError(
            "krb5-config/kdc.realm must be an uppercase Kerberos realm such as EXAMPLE.COM"
        )
    return value


def domain(value):
    if not isinstance(value, str):
        raise ConfigurationError("krb5-config/kdc.domain must be text")
    value = value.strip()
    if not value or not DOMAIN_RE.fullmatch(value):
        raise ConfigurationError(
            "krb5-config/kdc.domain must be a lowercase DNS domain such as example.com"
        )
    return value


def principal(value):
    if not isinstance(value, str):
        raise ConfigurationError("krb5-config/kdc.admin must be text")
    value = value.strip()
    if not value or "@" in value or not PRINCIPAL_RE.fullmatch(value):
        raise ConfigurationError(
            "krb5-config/kdc.admin must be a principal name without the realm, such as root/admin"
        )
    return value


def host(value):
    if not isinstance(value, str) or not value.strip():
        raise ConfigurationError("krb5-config/kdc_host must be a host name")
    value = value.strip()
    if not HOST_RE.fullmatch(value):
        raise ConfigurationError("krb5-config/kdc_host must be a host name without whitespace")
    return value


def port(value, name, default):
    if value is None:
        return default
    if isinstance(value, bool):
        raise ConfigurationError(name + " must be an integer")
    if isinstance(value, int):
        number = value
    elif isinstance(value, str) and value.strip().isdigit():
        number = int(value.strip())
    else:
        raise ConfigurationError(name + " must be an integer between 1 and 65535")
    if not 1 <= number <= 65535:
        raise ConfigurationError(name + " must be an integer between 1 and 65535")
    return number


def password(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ConfigurationError("krb5-config/kdc.adminpassword must be text")
    if value and len(value) < 8:
        raise ConfigurationError("krb5-config/kdc.adminpassword must contain at least 8 characters when set")
    if any(character in value for character in "\r\n\x00"):
        raise ConfigurationError("krb5-config/kdc.adminpassword must not contain line breaks or NUL")
    return value


def settings(parameters):
    if not isinstance(parameters, dict):
        raise ConfigurationError("Invalid KDC service parameters")
    values = {
        "realm": realm(parameters.get("kdc.realm")),
        "domain": domain(parameters.get("kdc.domain")),
        "admin": principal(parameters.get("kdc.admin")),
        "admin_password": password(parameters.get("kdc.adminpassword")),
        "kdc_port": port(parameters.get("kdc.port"), "krb5-config/kdc.port", 88),
        "kadmin_port": port(parameters.get("kdc.kadmin_port"), "krb5-config/kdc.kadmin_port", 749),
        "kpasswd_port": port(parameters.get("kdc.kpasswd_port"), "krb5-config/kdc.kpasswd_port", 464),
        "kdc_host": host(parameters.get("kdc_host")),
        "check_principal": CHECK_PRINCIPAL,
        "backend": backend(parameters.get("kdc.backend")),
        "ldap_servers": [],
        "ldap_kerberos_container_dn": "",
        "ldap_kdc_dn": "",
        "ldap_kadmind_dn": "",
        "ldap_admin_dn": "",
        "ldap_admin_password": "",
        "ldap_kdc_password": "",
        "ldap_kadmind_password": "",
        "ldap_service_password_file": SERVICE_PASSWORD_FILE,
    }
    resolved_ldap_settings(parameters, values)
    return values


def admin_full(settings):
    return settings["admin"] + "@" + settings["realm"]


def check_full(settings):
    return settings["check_principal"] + "@" + settings["realm"]


def krbtgt_full(settings):
    return "krbtgt/" + settings["realm"] + "@" + settings["realm"]


def kdc_environment():
    environment = dict(os.environ)
    environment["KRB5_CONFIG"] = KRB5_CONF
    environment["KRB5_KDC_PROFILE"] = KDC_CONF
    environment["KRB5RCACHEDIR"] = RUN_DIR
    return environment


def probe_settings(values):
    result = {
        "realm": values["realm"],
        "admin": values["admin"],
        "kdc_host": values["kdc_host"],
        "kdc_port": values["kdc_port"],
        "kadmin_port": values["kadmin_port"],
        "kpasswd_port": values["kpasswd_port"],
        "check_principal": values["check_principal"],
        "backend": values["backend"],
    }
    if values["backend"] == BACKEND_OPENLDAP:
        result.update({
            "ldap_servers": values["ldap_servers"],
            "ldap_kerberos_container_dn": values["ldap_kerberos_container_dn"],
            "ldap_kdc_dn": values["ldap_kdc_dn"],
            "ldap_kdc_password": values["ldap_kdc_password"],
            "ldap_kadmind_dn": values["ldap_kadmind_dn"],
            "ldap_kadmind_password": values["ldap_kadmind_password"],
            "ldap_admin_dn": values["ldap_admin_dn"],
            "ldap_admin_password": values["ldap_admin_password"],
        })
    return result


def parameters_from_configurations(configurations, kdc_host, cluster_host_info=None, require_host=True):
    if not isinstance(configurations, dict):
        raise ConfigurationError("Invalid Ambari configuration map")
    basic = configurations.get("krb5-config", {})
    if not isinstance(basic, dict):
        raise ConfigurationError("Invalid krb5-config configuration")
    types = {}
    for name in ("krb5-env", "kdc-conf", "kdc-ldap-conf", "kadm5-acl"):
        values = configurations.get(name, {})
        if not isinstance(values, dict):
            raise ConfigurationError("Invalid " + name + " configuration")
        types[name] = dict(values)
    environment = dict(basic)
    environment["native_configs"] = {"schema_version": 1, "types": types}
    if require_host or kdc_host:
        environment["kdc_host"] = host(kdc_host)
    else:
        environment["kdc_host"] = ""
    if str(basic.get("kdc.backend", "")).strip().lower() == BACKEND_OPENLDAP:
        openldap = configurations.get("openldap-env", {})
        if not isinstance(openldap, dict):
            raise ConfigurationError("Invalid openldap-env configuration")
        info = cluster_host_info if isinstance(cluster_host_info, dict) else {}
        hosts = info.get("openldap_server_hosts", [])
        environment["openldap"] = {
            "hosts": [item for item in hosts if isinstance(item, str)] if isinstance(hosts, list) else [],
            "port": openldap.get("ldap_port", ""),
            "root_dn": openldap.get("root_dn", ""),
            "root_password": openldap.get("root_password", ""),
        }
    return environment


def kdc_host_from_config(config, required=True):
    info = config.get("clusterHostInfo", {})
    hosts = info.get("krb5_master_hosts", []) if isinstance(info, dict) else []
    if not isinstance(hosts, list) or len(hosts) != 1 or not isinstance(hosts[0], str) or not hosts[0].strip():
        if required:
            raise ConfigurationError("Exactly one KRB5_MASTER host is required")
        return ""
    return host(hosts[0])


def render_configuration(parameters):
    from content_files import render

    values = settings(parameters)
    variables = {
        "kdc_realm": values["realm"],
        "kdc_domain": values["domain"],
        "kdc_host": values["kdc_host"],
        "kdc_port": str(values["kdc_port"]),
        "kadmin_port": str(values["kadmin_port"]),
        "kpasswd_port": str(values["kpasswd_port"]),
        "kdc_admin": values["admin"],
        "check_principal": values["check_principal"],
    }
    if values["backend"] == BACKEND_OPENLDAP:
        variables.update({
            "ldap_servers": " ".join(values["ldap_servers"]),
            "ldap_kerberos_container_dn": values["ldap_kerberos_container_dn"],
            "ldap_kdc_dn": values["ldap_kdc_dn"],
            "ldap_kadmind_dn": values["ldap_kadmind_dn"],
            "ldap_service_password_file": values["ldap_service_password_file"],
        })
    result = {}
    for kind, filename in (
        ("krb5-env", "krb5.conf"),
        ("kdc-ldap-conf" if values["backend"] == BACKEND_OPENLDAP else "kdc-conf", "kdc.conf"),
        ("kadm5-acl", "kadm5.acl"),
    ):
        value = render(parameters, kind, variables)
        if value is None:
            raise ConfigurationError("Missing content configuration: " + kind)
        if "{{" in value:
            raise ConfigurationError("Unknown placeholder in " + kind)
        result[filename] = value
    return result


def digest_for(values, rendered):
    payload = {
        "schema_version": 1,
        "kdc.backend": values["backend"],
        "kdc.realm": values["realm"],
        "kdc.domain": values["domain"],
        "kdc.admin": values["admin"],
        "kdc_host": values["kdc_host"],
        "kdc.port": values["kdc_port"],
        "kdc.kadmin_port": values["kadmin_port"],
        "kdc.kpasswd_port": values["kpasswd_port"],
        "check_principal": values["check_principal"],
        "files": rendered,
    }
    if values["backend"] == BACKEND_OPENLDAP:
        payload.update({
            "ldap_servers": values["ldap_servers"],
            "ldap_kerberos_container_dn": values["ldap_kerberos_container_dn"],
            "ldap_kdc_dn": values["ldap_kdc_dn"],
            "ldap_kadmind_dn": values["ldap_kadmind_dn"],
            "ldap_admin_dn": values["ldap_admin_dn"],
            "ldap_service_password_file": values["ldap_service_password_file"],
        })
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def expected(parameters):
    values = settings(parameters)
    rendered = render_configuration(parameters)
    return values, rendered, digest_for(values, rendered)


def _profile_info(text):
    depth = 0
    current_section = None
    current_block = None
    sections = set()
    scalars = {}
    blocks = {}
    nested = {}
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            if depth != 0:
                raise ValueError("A section header appears inside a block")
            current_section = line[1:-1].strip()
            if not current_section:
                raise ValueError("A configuration section name is empty")
            sections.add(current_section)
            current_block = None
            continue
        if current_section is None:
            raise ValueError("A configuration value appears before the first section")
        if "=" in line:
            name, unused, value = line.partition("=")
            name = name.strip()
            value = value.strip()
            if not name:
                raise ValueError("A configuration assignment has no name")
            if depth == 0:
                if value.startswith("{"):
                    blocks.setdefault(current_section, set()).add(name)
                    current_block = name
                else:
                    scalars[(current_section, name)] = value
            elif depth == 1 and current_block is not None:
                nested[(current_section, current_block, name)] = value
        for character in line:
            if character == "{":
                depth += 1
            elif character == "}":
                depth -= 1
            if depth < 0:
                raise ValueError("A configuration block closes before it opens")
        if depth == 0:
            current_block = None
    if depth != 0:
        raise ValueError("A configuration block is not closed")
    return sections, scalars, blocks, nested


def _validate_profile(text, filename, expected_realm, need_default_realm, need_kdc_ports=None):
    try:
        sections, scalars, blocks, nested = _profile_info(text)
    except ValueError as error:
        raise ConfigurationError("Invalid " + filename + ": " + str(error))
    if "realms" not in sections:
        raise ConfigurationError(filename + " must contain a [realms] section")
    if expected_realm not in blocks.get("realms", set()):
        raise ConfigurationError(filename + " does not define the configured realm " + expected_realm)
    if need_default_realm:
        if "libdefaults" not in sections:
            raise ConfigurationError(filename + " must contain a [libdefaults] section")
        if scalars.get(("libdefaults", "default_realm")) != expected_realm:
            raise ConfigurationError(filename + " default_realm must equal the configured realm")
    if need_kdc_ports is not None:
        if "kdcdefaults" not in sections:
            raise ConfigurationError(filename + " must contain a [kdcdefaults] section")
        for key in ("kdc_ports", "kdc_tcp_ports"):
            if scalars.get(("kdcdefaults", key)) != str(need_kdc_ports):
                raise ConfigurationError(filename + " must set " + key + " to the configured KDC port")
    return {"sections": sections, "scalars": scalars, "blocks": blocks, "nested": nested}


def _validate_acl(text, values):
    admin = admin_full(values)
    check = check_full(values)
    admin_allowed = False
    check_allowed = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        fields = line.split(None, 1)
        if len(fields) != 2:
            raise ConfigurationError("kadm5.acl entries require a principal pattern and privileges")
        pattern, privileges = fields[0], fields[1].replace(" ", "")
        if not privileges or any(character not in ACL_PRIVILEGES for character in privileges):
            raise ConfigurationError("kadm5.acl has unsupported privileges")
        if fnmatch.fnmatchcase(admin, pattern) and ("*" in privileges or set("admilpx").issubset(privileges)):
            admin_allowed = True
        if fnmatch.fnmatchcase(check, pattern) and ("*" in privileges or "l" in privileges):
            check_allowed = True
    if not admin_allowed:
        raise ConfigurationError("kadm5.acl must grant all privileges to the configured administrator")
    if not check_allowed:
        raise ConfigurationError("kadm5.acl must grant list privileges to the service-check principal")


def _validate_ldap_profile(profile, values):
    nested = profile["nested"]
    realm = values["realm"]
    module = nested.get(("realms", realm, "database_module"))
    if not module or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*", module):
        raise ConfigurationError("kdc.conf [realms] must set database_module to an LDAP database module")
    if module not in profile["blocks"].get("dbmodules", set()):
        raise ConfigurationError("kdc.conf must define the LDAP database module " + module)
    if ("realms", realm, "database_name") in nested:
        raise ConfigurationError("kdc.conf must not set database_name when the OpenLDAP backend is configured")
    for key, expected_value in (
        ("key_stash_file", STASH),
        ("acl_file", ACL_FILE),
        ("admin_keytab", ADMIN_KEYTAB),
    ):
        if nested.get(("realms", realm, key)) != expected_value:
            raise ConfigurationError("kdc.conf " + key + " must remain " + expected_value)
    for key, expected_value in (
        ("kadmind_port", str(values["kadmin_port"])),
        ("kpasswd_port", str(values["kpasswd_port"])),
    ):
        if nested.get(("realms", realm, key)) != expected_value:
            raise ConfigurationError("kdc.conf " + key + " must equal the configured port")
    expected_fields = {
        "db_library": "kldap",
        "ldap_kerberos_container_dn": values["ldap_kerberos_container_dn"],
        "ldap_kdc_dn": values["ldap_kdc_dn"],
        "ldap_kadmind_dn": values["ldap_kadmind_dn"],
        "ldap_service_password_file": values["ldap_service_password_file"],
    }
    for key, expected_value in expected_fields.items():
        if nested.get(("dbmodules", module, key)) != expected_value:
            if key == "db_library":
                raise ConfigurationError("kdc.conf database module must set db_library = kldap")
            raise ConfigurationError("kdc.conf database module " + key + " must equal the configured value")
    servers = nested.get(("dbmodules", module, "ldap_servers"))
    if not servers or sorted(servers.split()) != sorted(values["ldap_servers"]):
        raise ConfigurationError("kdc.conf database module ldap_servers must match the configured LDAP servers")
    connections = nested.get(("dbmodules", module, "ldap_conns_per_server"))
    if connections is not None:
        if not connections.isdigit() or not 1 <= int(connections) <= 100:
            raise ConfigurationError("kdc.conf ldap_conns_per_server must be an integer between 1 and 100")


def validate_configuration(values, rendered):
    _validate_profile(rendered["krb5.conf"], "krb5.conf", values["realm"], True)
    profile = _validate_profile(
        rendered["kdc.conf"], "kdc.conf", values["realm"], False, values["kdc_port"]
    )
    nested = profile["nested"]
    if values["backend"] == BACKEND_OPENLDAP:
        _validate_ldap_profile(profile, values)
    else:
        expected_paths = {
            "database_name": DB,
            "key_stash_file": STASH,
            "acl_file": ACL_FILE,
            "admin_keytab": ADMIN_KEYTAB,
        }
        for key, expected_value in expected_paths.items():
            if nested.get(("realms", values["realm"], key)) != expected_value:
                raise ConfigurationError("kdc.conf " + key + " must remain " + expected_value)
        for key, expected_value in (
            ("kadmind_port", str(values["kadmin_port"])),
            ("kpasswd_port", str(values["kpasswd_port"])),
        ):
            if nested.get(("realms", values["realm"], key)) != expected_value:
                raise ConfigurationError("kdc.conf " + key + " must equal the configured port")
    _validate_acl(rendered["kadm5.acl"], values)
    return rendered


def _read_json(path, description):
    path = Path(path)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ConfigurationError(description + " is missing or invalid")
    if not isinstance(value, dict) or value.get("schema_version") != 1:
        raise ConfigurationError(description + " has an unsupported identity")
    return value


def read_state(state_path=STATE):
    return _read_json(state_path, "The KDC database state")


def check_state_identity(values, state_path=STATE):
    path = Path(state_path)
    if not path.is_file():
        if Path(DB).is_file():
            if values["backend"] == BACKEND_LOCAL:
                raise ConfigurationError(
                    "The KDC database exists without its state file; restore it or reinstall the service"
                )
            raise ConfigurationError(
                "A local KDC database exists while the OpenLDAP backend is configured; "
                "restore the previous definition or migrate the database explicitly"
            )
        return None
    state = read_state(path)
    found = state_backend(state)
    if found != values["backend"]:
        raise ConfigurationError(
            "The KDC database uses the " + found + " backend; changing backends requires an explicit migration"
        )
    if state.get("realm") != values["realm"]:
        raise ConfigurationError(
            "The KDC database belongs to realm " + str(state.get("realm")) +
            "; changing the realm requires a new KDC service and database migration"
        )
    if state.get("host") != values["kdc_host"]:
        raise ConfigurationError(
            "The KDC database belongs to host " + str(state.get("host")) +
            "; moving the KDC requires a new service and database migration"
        )
    if (values["backend"] == BACKEND_OPENLDAP
            and state.get("ldap_kerberos_container_dn") != values["ldap_kerberos_container_dn"]):
        raise ConfigurationError(
            "The KDC database state belongs to another LDAP container; changing it requires an explicit migration"
        )
    return state


def read_admin_secret(secret_path=ADMIN_SECRET):
    path = Path(secret_path)
    if not path.is_file():
        return None
    secret = _read_json(path, "The KDC administrator secret")
    if not isinstance(secret.get("principal"), str) or not isinstance(secret.get("password"), str):
        raise ConfigurationError("The KDC administrator secret is incomplete")
    return secret


def effective_admin_password(values, secret_path=ADMIN_SECRET):
    if values["admin_password"]:
        return values["admin_password"]
    secret = read_admin_secret(secret_path)
    if secret is not None and secret.get("principal") == admin_full(values):
        return secret["password"]
    return ""


def verify_applied(values, rendered, conf_dir=CONF_DIR, data_dir=DATA_DIR):
    marker_path = Path(data_dir) / "configuration.sha256"
    state_path = Path(data_dir) / "state.json"
    if not marker_path.is_file():
        raise ConfigurationError("The KDC configuration has not been applied; start the service")
    try:
        marker = marker_path.read_text(encoding="utf-8").strip()
    except OSError:
        raise ConfigurationError("The KDC configuration marker is unreadable")
    if marker != digest_for(values, rendered):
        raise ConfigurationError("The KDC service has not applied the saved configuration; restart it")
    for filename, expected_text in rendered.items():
        path = Path(conf_dir) / filename
        if not path.is_file():
            raise ConfigurationError("The KDC configuration file is missing: " + filename)
        try:
            actual = path.read_text(encoding="utf-8")
        except OSError:
            raise ConfigurationError("The KDC configuration file is unreadable: " + filename)
        if actual != expected_text:
            raise ConfigurationError("The KDC configuration file differs from the saved configuration: " + filename)
    state = check_state_identity(values, str(state_path))
    if state is None:
        raise ConfigurationError("The KDC database state is missing")
    if state.get("status") != "ready":
        raise ConfigurationError("The KDC database is not initialized")
    secret = read_admin_secret(str(Path(conf_dir) / "admin.secret"))
    if secret is None:
        raise ConfigurationError("The KDC administrator secret is missing")
    if secret.get("principal") != admin_full(values):
        raise ConfigurationError("The KDC administrator secret belongs to another principal")
    desired = effective_admin_password(values, str(Path(conf_dir) / "admin.secret"))
    if not desired or secret.get("password") != desired:
        raise ConfigurationError("The KDC administrator password has not been applied; restart the service")
    return {
        "configuration_sha256": marker,
        "files": {filename: hashlib.sha256(rendered[filename].encode("utf-8")).hexdigest()
                  for filename in sorted(rendered)},
        "state": {
            "backend": state_backend(state),
            "realm": state.get("realm"),
            "host": state.get("host"),
            "status": state.get("status"),
            "ldap_kerberos_container_dn": state.get("ldap_kerberos_container_dn", ""),
        },
        "admin_principal": secret.get("principal"),
        "check_principal": check_full(values),
    }


def write_marker(values, rendered, data_dir=DATA_DIR):
    marker = digest_for(values, rendered)
    from content_files import replace as replace_file
    replace_file(Path(data_dir) / "configuration.sha256", (marker + "\n").encode("utf-8"), 0, 0, 0o600)
    return marker


def write_admin_secret(principal_name, password_value, secret_path=ADMIN_SECRET):
    from content_files import replace as replace_file
    value = {
        "schema_version": 1,
        "principal": principal_name,
        "password": password_value,
    }
    replace_file(Path(secret_path),
                 (json.dumps(value, sort_keys=True) + "\n").encode("utf-8"), 0, 0, 0o600)


def write_state(value, state_path=STATE):
    from content_files import replace as replace_file
    replace_file(Path(state_path), (json.dumps(value, sort_keys=True) + "\n").encode("utf-8"), 0, 0, 0o600)

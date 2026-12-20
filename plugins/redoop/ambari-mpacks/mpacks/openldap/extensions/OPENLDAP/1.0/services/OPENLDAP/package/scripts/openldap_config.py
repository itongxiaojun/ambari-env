"""Shared configuration and identity helpers for the Ambari OpenLDAP service."""

import base64
import hashlib
import json
import re
from urllib.parse import urlsplit

from native_config import ConfigurationError, collect, section

SERVICE = "OPENLDAP"
COMPONENT = "OPENLDAP_SERVER"
VERSION = "2.6.16"

DEFAULT_SOURCE_URL = (
    "https://www.openldap.org/software/download/OpenLDAP/openldap-release/"
    "openldap-2.6.16.tgz"
)
SOURCE_SHA256 = "8d8452bc3f56aa7a392c62dd377733f83d1314eed6c52fe44028439a3bb4df18"
SOURCE_SHA512 = (
    "7e932d77618f22d4907aaa276f99a97b80151423895d99b0edcde7f755b597a3"
    "ccaa5fac050e88b7cf39101d1ab0cd2bc9627994a2e58149c10962cc137229d6"
)
SOURCE_SHA3_512 = (
    "e160488ef0dc24beb5addfbdf7f0f65e08ddc3e73b54bc5f68f3488895a5681b"
    "3b82f983c53b20aed0a3de204a4f104bbdca8d5091e8eed76cb383207d5c7322"
)

PREFIX = "/opt/ambari-openldap"
SLAPD = PREFIX + "/libexec/slapd"
SLAPPASSWD = PREFIX + "/sbin/slappasswd"
SLAPTEST = PREFIX + "/sbin/slaptest"
LDAPSEARCH = PREFIX + "/bin/ldapsearch"
LDAPADD = PREFIX + "/bin/ldapadd"
LDAPMODIFY = PREFIX + "/bin/ldapmodify"
RECEIPT = PREFIX + "/.ambari-source-receipt.json"
OWNED = PREFIX + "/.ambari-openldap-owned"

CONF_DIR = "/etc/ambari-openldap"
CONF_FILE = CONF_DIR + "/slapd.conf"
SCHEMA_DIR = CONF_DIR + "/openldap/schema"
SECRET_FILE = CONF_DIR + "/rootpw.secret"
DATA_DIR = "/var/lib/ambari-openldap"
RUN_DIR = "/run/ambari-openldap"
LOG_DIR = "/var/log/ambari-openldap"

UNIT = "ambari-openldap.service"
UNIT_FILE = "/etc/systemd/system/ambari-openldap.service"
MARKER_CN = "ambari-openldap-health"

BASE_DN = re.compile(r"^(?:dc=[A-Za-z0-9][A-Za-z0-9-]*)(?:,dc=[A-Za-z0-9][A-Za-z0-9-]*)+$")
ROOT_DN = re.compile(r"^cn=[A-Za-z0-9][A-Za-z0-9._-]*,(?:dc=[A-Za-z0-9][A-Za-z0-9-]*)(?:,dc=[A-Za-z0-9][A-Za-z0-9-]*)+$")


def base_dn(value):
    if not isinstance(value, str) or not BASE_DN.fullmatch(value):
        raise ConfigurationError(
            "openldap-env/base_dn must contain dc= labels, for example dc=example,dc=com"
        )
    return value


def root_dn(value, base):
    if not isinstance(value, str) or not ROOT_DN.fullmatch(value):
        raise ConfigurationError("openldap-env/root_dn must be cn=<name>,<base_dn>")
    if not value.lower().endswith("," + base.lower()):
        raise ConfigurationError("openldap-env/root_dn must end with the configured base_dn")
    return value


def port(value):
    if isinstance(value, bool):
        raise ConfigurationError("openldap-env/ldap_port must be an integer")
    if isinstance(value, int):
        number = value
    elif isinstance(value, str) and value.isdigit():
        number = int(value)
    else:
        raise ConfigurationError("openldap-env/ldap_port must be an integer between 1 and 65535")
    if not 1 <= number <= 65535:
        raise ConfigurationError("openldap-env/ldap_port must be an integer between 1 and 65535")
    return number


def source_url(value):
    if value is None or (isinstance(value, str) and not value.strip()):
        return DEFAULT_SOURCE_URL
    if not isinstance(value, str):
        raise ConfigurationError("openldap-env/source_url must be an HTTP(S) URL")
    value = value.strip()
    parts = urlsplit(value)
    if (parts.scheme not in ("http", "https") or not parts.netloc
            or parts.username or parts.password or parts.query or parts.fragment
            or not parts.path.endswith(".tgz")):
        raise ConfigurationError(
            "openldap-env/source_url must be a plain HTTP(S) .tgz URL without credentials, query or fragment"
        )
    return value


def password(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ConfigurationError("openldap-env/root_password must be text")
    if value and len(value) < 8:
        raise ConfigurationError("openldap-env/root_password must contain at least 8 characters when set")
    if any(character in value for character in "\r\n\x00"):
        raise ConfigurationError("openldap-env/root_password must not contain line breaks or NUL")
    return value


def native_content(parameters):
    values = section(parameters, "openldap-conf")
    content = values.get("content", "")
    if not isinstance(content, str) or not content.strip():
        raise ConfigurationError("openldap-conf/content must not be empty")
    return content


def settings(parameters):
    base = base_dn(parameters.get("base_dn"))
    return {
        "base_dn": base,
        "root_dn": root_dn(parameters.get("root_dn"), base),
        "ldap_port": port(parameters.get("ldap_port")),
        "content": native_content(parameters),
        "source_url": source_url(parameters.get("source_url")),
    }


def parameters_from_configurations(configurations):
    environment = dict(configurations.get("openldap-env", {}))
    environment["native_configs"] = collect(configurations, "openldap")
    return environment


def digest_for(values):
    payload = {
        "base_dn": values["base_dn"],
        "root_dn": values["root_dn"],
        "ldap_port": values["ldap_port"],
        "content": values["content"],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def configuration_digest(parameters):
    return digest_for(settings(parameters))


def ssha(value, salt):
    if not isinstance(value, str) or not value:
        raise ConfigurationError("The OpenLDAP administrator password must not be empty")
    if not isinstance(salt, bytes) or len(salt) < 4:
        raise ConfigurationError("The SSHA salt must contain at least four bytes")
    digest = hashlib.sha1(value.encode("utf-8") + salt).digest()
    return "{SSHA}" + base64.b64encode(digest + salt).decode("ascii")


def marker_dn(base):
    return "cn=" + MARKER_CN + "," + base


def base_entry_ldif(base):
    first = base.split(",", 1)[0]
    if not first.lower().startswith("dc="):
        raise ConfigurationError("openldap-env/base_dn must start with a dc= label")
    return (
        "dn: " + base + "\n"
        "objectClass: top\n"
        "objectClass: dcObject\n"
        "objectClass: organization\n"
        "o: Ambari OpenLDAP\n"
        "dc: " + first[3:] + "\n"
    )


def marker_entry_ldif(base, digest):
    return (
        "dn: " + marker_dn(base) + "\n"
        "objectClass: top\n"
        "objectClass: person\n"
        "cn: " + MARKER_CN + "\n"
        "sn: health\n"
        "description: " + digest + "\n"
    )


def marker_modify_ldif(base, digest):
    return (
        "dn: " + marker_dn(base) + "\n"
        "changetype: modify\n"
        "replace: description\n"
        "description: " + digest + "\n"
    )


def parse_ldif(text):
    """Parse the small LDIF subset returned by ldapsearch -LLL -o ldif-wrap=no."""
    entries = []
    current = {}
    for line in (text or "").splitlines():
        if not line.strip():
            if current:
                entries.append(current)
                current = {}
            continue
        if line.startswith("#") or ":" not in line:
            continue
        name, value = line.split(":", 1)
        current.setdefault(name.strip().lower(), []).append(value.lstrip(" "))
    if current:
        entries.append(current)
    return entries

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

import hashlib
import hmac
import os
import re
from urllib.parse import urlsplit

from native_config import ConfigurationError, content

SERVICE = "ORACLE"
VERSION = "23.26.4"
EXTENSION = "ORACLE/1.0"
PACKAGE_NAME = "oracle-ai-database-free-26ai"
PREINSTALL_PACKAGE = "oracle-ai-database-preinstall-26ai"
PACKAGE_VERSION = "23.26.4"
PACKAGE_RELEASE = "1"
PREINSTALL_VERSION = "1.0"
PREINSTALL_RELEASE = "1.el8"
ARCHITECTURE = "x86_64"

ORACLE_BASE = "/opt/oracle"
ORACLE_HOME = "/opt/oracle/product/26ai/dbhomeFree"
ORACLE_SID = "FREE"
PDB_NAME = "FREEPDB1"
LISTENER_NAME = "LISTENER"
SYSCONFIG = "/etc/sysconfig/oracle-free-26ai.conf"
INIT_SCRIPT = "/etc/init.d/oracle-free-26ai"
ORATAB = "/etc/oratab"
DEFAULT_DB_FILE_DEST = "/opt/oracle/oradata"
CACHE_DIR = "/var/cache/ambari-mpacks/oracle"
STATE_DIR = "/var/lib/ambari-mpacks/oracle"
LOG_DIR = "/var/log/ambari-mpacks/oracle"

MAIN_RPM = "oracle-ai-database-free-26ai-23.26.4-1.el8.x86_64.rpm"
MAIN_URL = (
    "https://download.oracle.com/otn-pub/otn_software/db-free/"
    + MAIN_RPM
)
MAIN_SHA256 = "2d8e6e9e1a8b65b1f7f77295db4856a81262f9e77efe235ee3edd3f714e1bae1"
MAIN_SIZE = 1528894184
PREINSTALL_RPM = "oracle-ai-database-preinstall-26ai-1.0-1.el8.x86_64.rpm"
PREINSTALL_URL = (
    "https://yum.oracle.com/repo/OracleLinux/OL8/appstream/x86_64/getPackage/"
    + PREINSTALL_RPM
)
PREINSTALL_SHA256 = "050f1c3f3214f5979519147d08661d5670317288bd9a09d0863f3419206158e4"
PREINSTALL_SIZE = 30036

REQUIRED_KEYS = (
    "LISTENER_PORT", "CHARSET", "DBFILE_DEST", "DB_DOMAIN",
    "CONFIGURE_TDE", "ENCRYPT_TABLESPACES", "SKIP_VALIDATIONS",
)
CHARSETS = ("AL32UTF8", "UTF8", "WE8MSWIN1252", "WE8ISO8859P1")
SAFE_PASSWORD = re.compile(r"^[A-Za-z0-9_.-]{12,30}$")

DEFAULT_SYSCONFIG = """# Managed by the Ambari Oracle management pack.
# This is the complete /etc/sysconfig/oracle-free-26ai.conf used by the
# Oracle vendor configuration script. All seven keys are required.
# These values are used when Oracle creates the FREE database. After the
# database exists, changing them requires a database recreate; save and
# restart cannot apply a different value.

# Database listener port. Empty lets Oracle pick an automatic port; this
# management pack requires an explicit port so service checks are deterministic.
LISTENER_PORT=1521

# Database character set. AL32UTF8 is the preferred Unicode character set.
CHARSET=AL32UTF8

# Directory that holds the database files. The selected oracle OS user must own
# it. The default is the Oracle base's oradata directory.
DBFILE_DEST=/opt/oracle/oradata

# Optional database domain. Leave empty for the standalone default.
DB_DOMAIN=

# Transparent Data Encryption is not implemented by this first version.
CONFIGURE_TDE=false

# No tablespace is automatically encrypted until TDE support is added.
ENCRYPT_TABLESPACES=

# Validation skips are intentionally not allowed; the runtime records the
# required host resources and fails rather than hiding a precondition failure.
SKIP_VALIDATIONS=false
"""


def boolean(value, name):
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in {"true", "false"}:
        return value.strip().lower() == "true"
    raise ConfigurationError("Invalid boolean configuration: " + name)


def _host(value, name):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", value):
        raise ConfigurationError("Invalid host configuration: " + name)
    return value


def _url(value, name):
    if value is None:
        value = ""
    if not isinstance(value, str) or any(ord(char) < 33 for char in value):
        raise ConfigurationError("Invalid HTTPS source URL: " + name)
    if not value:
        return ""
    try:
        parsed = urlsplit(value)
    except ValueError:
        raise ConfigurationError("Invalid HTTPS source URL: " + name)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username
            or parsed.password or parsed.query or parsed.fragment):
        raise ConfigurationError("Source URL must be HTTPS without credentials, query or fragment: " + name)
    return value


def password_value(value):
    if not isinstance(value, str) or not SAFE_PASSWORD.fullmatch(value):
        raise ConfigurationError(
            "oracle_sys_password must be 12-30 characters with upper, lower, digit and only A-Z, a-z, 0-9, underscore, dot and hyphen")
    if not any(character.isupper() for character in value):
        raise ConfigurationError("oracle_sys_password requires an uppercase character")
    if not any(character.islower() for character in value):
        raise ConfigurationError("oracle_sys_password requires a lowercase character")
    if not any(character.isdigit() for character in value):
        raise ConfigurationError("oracle_sys_password requires a digit")
    return value


def _integer(value, name, low, high):
    if isinstance(value, bool):
        raise ConfigurationError("Invalid integer configuration: " + name)
    if isinstance(value, int):
        number = value
    elif isinstance(value, str) and re.fullmatch(r"[0-9]{1,5}", value.strip()):
        number = int(value.strip())
    else:
        raise ConfigurationError("Invalid integer configuration: " + name)
    if number < low or number > high:
        raise ConfigurationError("Out-of-range configuration: " + name)
    return number


def _path(value):
    if not isinstance(value, str) or not value or len(value) > 200:
        raise ConfigurationError("Invalid Oracle data directory")
    if not re.fullmatch(r"/opt/oracle/[A-Za-z0-9_./-]+", value):
        raise ConfigurationError("DBFILE_DEST must be an absolute path below /opt/oracle")
    parts = value.split("/")
    if ".." in parts or "." in parts or "" in parts[1:]:
        raise ConfigurationError("DBFILE_DEST must not contain empty, dot or parent components")
    return value


def parse_sysconfig(source):
    if not isinstance(source, str) or len(source.encode("utf-8")) > 65536:
        raise ConfigurationError("Invalid Oracle sysconfig content")
    if "\x00" in source or "\r" in source:
        raise ConfigurationError("Oracle sysconfig must use LF line endings and no NUL")
    values = {}
    for line in source.split("\n"):
        if not line or line.lstrip().startswith("#"):
            continue
        if line != line.strip() or not line:
            raise ConfigurationError("Oracle sysconfig values must not have surrounding whitespace")
        match = re.fullmatch(r"([A-Z][A-Z0-9_]*)=(.*)", line)
        if not match:
            raise ConfigurationError("Invalid Oracle sysconfig assignment")
        key, value = match.group(1), match.group(2)
        if key not in REQUIRED_KEYS:
            raise ConfigurationError("Unsupported Oracle sysconfig key: " + key)
        if key in values:
            raise ConfigurationError("Duplicate Oracle sysconfig key: " + key)
        if any(character in value for character in "\"'`$;&|<>()\\"):
            raise ConfigurationError("Unsafe character in Oracle sysconfig key: " + key)
        if len(value) > 300:
            raise ConfigurationError("Oracle sysconfig value is too long: " + key)
        values[key] = value
    missing = [key for key in REQUIRED_KEYS if key not in values]
    if missing:
        raise ConfigurationError("Missing Oracle sysconfig key(s): " + ", ".join(missing))
    result = dict(values)
    result["LISTENER_PORT"] = str(_integer(values["LISTENER_PORT"], "LISTENER_PORT", 1, 65535))
    if values["CHARSET"] not in CHARSETS:
        raise ConfigurationError("Unsupported Oracle CHARSET")
    result["DBFILE_DEST"] = _path(values["DBFILE_DEST"])
    if values["DB_DOMAIN"] and not re.fullmatch(
            r"[A-Za-z][A-Za-z0-9-]*(\.[A-Za-z][A-Za-z0-9-]*)*", values["DB_DOMAIN"]):
        raise ConfigurationError("Invalid Oracle DB_DOMAIN")
    if values["CONFIGURE_TDE"] != "false":
        raise ConfigurationError("CONFIGURE_TDE is not supported by this management pack")
    if values["ENCRYPT_TABLESPACES"]:
        raise ConfigurationError("ENCRYPT_TABLESPACES is not supported by this management pack")
    if values["SKIP_VALIDATIONS"] != "false":
        raise ConfigurationError("SKIP_VALIDATIONS must remain false")
    return result


def parse_parameters(parameters):
    if not isinstance(parameters, dict):
        raise ConfigurationError("Missing Oracle service parameters")
    password = password_value(parameters.get("oracle_sys_password"))
    terms = boolean(parameters.get("accept_free_terms"), "accept_free_terms")
    source_url = _url(parameters.get("source_url"), "source_url")
    preinstall_url = _url(parameters.get("preinstall_url"), "preinstall_url")
    native = content(parameters, "oracle-conf", fallback=DEFAULT_SYSCONFIG)
    sysconfig = parse_sysconfig(native)
    return {
        "server_host": _host(parameters.get("server_host"), "server_host"),
        "hostname": (parameters.get("hostname") or "").strip(),
        "component": parameters.get("component") or "",
        "password": password,
        "accept_free_terms": terms,
        "source_url": source_url or MAIN_URL,
        "preinstall_url": preinstall_url or PREINSTALL_URL,
        "sysconfig": sysconfig,
        "sysconfig_content": native if native.endswith("\n") else native + "\n",
        "listener_port": int(sysconfig["LISTENER_PORT"]),
        "charset": sysconfig["CHARSET"],
        "db_file_dest": sysconfig["DBFILE_DEST"],
        "db_domain": sysconfig["DB_DOMAIN"],
    }


def initial_identity(settings):
    return {
        "listener_port": settings["listener_port"],
        "charset": settings["charset"],
        "db_file_dest": settings["db_file_dest"],
        "db_domain": settings["db_domain"],
        "configure_tde": "false",
        "encrypt_tablespaces": "",
        "skip_validations": "false",
    }


def identity_sha256(settings):
    parts = initial_identity(settings)
    import json
    return hashlib.sha256(json.dumps(parts, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def new_password_record(password, salt=None):
    if salt is None:
        salt = os.urandom(16)
    elif isinstance(salt, str):
        salt = bytes.fromhex(salt)
    iterations = 120000
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return {
        "algorithm": "pbkdf2-sha256",
        "iterations": iterations,
        "salt": salt.hex(),
        "digest": digest.hex(),
    }


def password_matches(password, record):
    try:
        if (not isinstance(record, dict) or record.get("algorithm") != "pbkdf2-sha256"
                or type(record.get("iterations")) is not int or record["iterations"] < 1000
                or len(bytes.fromhex(record["salt"])) < 8
                or not re.fullmatch(r"[0-9a-f]{64}", record["digest"])):
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(record["salt"]),
            record["iterations"])
        return hmac.compare_digest(digest.hex(), record["digest"])
    except (TypeError, ValueError):
        return False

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
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from managed_runtime import host_value
from native_config import ConfigurationError

SERVICE = "DBX"
COMPONENT = "DBX_SERVER"
VERSION = "0.6.81"
BUILD_VERSION = "0.6.81-beta.20261214.1"
TAG = "v0.6.81"
COMMIT = "b7755a8a0dba6a73c925f3a16833050edbd0eb62"
REPOSITORY = "https://github.com/t8y2/dbx"
SOURCE_URL = (
    "https://dl.dbxio.com/releases/stable/v0.6.81/"
    "DBX_0.6.81_x64-browser-static.tar.gz?v=0.6.81"
)
ARCHIVE_SHA256 = "cea7eeddb65cd189eda66e348250ca9d088d5d672ddb9d0352d2832217ec88a2"
ARCHIVE_SIZE = 51807374
ARCHIVE_PREFIX = "dbx-linux-x64-browser-static"
REQUIRED = ["dbx", "bin/dbx-web-bin", "README.txt"]
FILE_SHA256 = {
    "dbx": "2d571c1d72241ab3a3f505e39bce33024922641022bc2ab018d918dbf714c876",
    "bin/dbx-web-bin": "46f50c6d7103f6949af520bb47a4e068d1378a09c59bd4b900449eb192b45394",
    "README.txt": "363d3963aedfe66576a21d7737bc7e5c6ee02dfb475edf430bf48a2a1c3b690f",
}
SYMLINKS = {"dbx-web": "dbx"}

ROOT = Path("/opt/ambari-dbx")
HOME = ROOT / VERSION
CURRENT = ROOT / "current"
CACHE = Path("/var/cache/ambari-dbx")
CONF_DIR = Path("/etc/ambari-dbx")
ENV_FILE = CONF_DIR / "dbx.env"
RUNTIME = CONF_DIR / "runtime.json"
STARTED = CONF_DIR / "started.json"
INSTALL_RECEIPT = CONF_DIR / "install-receipt.json"
DATA_ROOT = Path("/var/lib/ambari-dbx")
DATA_DIR = DATA_ROOT / "data"
UNIT = "ambari-dbx.service"
UNIT_FILE = Path("/etc/systemd/system") / UNIT
SERVICE_USER = "dbx"
DEFAULT_PORT = 4224
DEFAULT_LOG_LEVEL = "info"
LOG_LEVELS = ("error", "warn", "info", "debug", "trace")
CAPTCHA_MODES = ("off", "auto", "always")
PUBLIC_BASE_PATH = "/"
PASSWORD_MINIMUM = 8
PASSWORD_MAXIMUM = 256

HOST = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]*$")
USER = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")


def host(value):
    if not isinstance(value, str) or not value:
        raise ConfigurationError(
            "dbx-env/server_host must be the Ambari-assigned DBX_SERVER host"
        )
    try:
        return host_value(value)
    except ValueError:
        raise ConfigurationError("dbx-env/server_host is not a valid host name")


def port(value):
    if isinstance(value, bool):
        raise ConfigurationError("dbx-env/dbx_port must be an integer port")
    if isinstance(value, int):
        number = value
    elif isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,4}", value):
        number = int(value)
    else:
        raise ConfigurationError("dbx-env/dbx_port must be an integer port")
    if not 1 <= number <= 65535:
        raise ConfigurationError("dbx-env/dbx_port must be between 1 and 65535")
    return number


def password(value):
    if not isinstance(value, str) or not value:
        raise ConfigurationError("dbx-env/dbx_password is required")
    if len(value) < PASSWORD_MINIMUM or len(value) > PASSWORD_MAXIMUM:
        raise ConfigurationError(
            "dbx-env/dbx_password must contain between %d and %d characters"
            % (PASSWORD_MINIMUM, PASSWORD_MAXIMUM)
        )
    if any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise ConfigurationError("dbx-env/dbx_password must not contain control characters")
    if not value.strip():
        raise ConfigurationError("dbx-env/dbx_password must not be blank")
    return value


def boolean(value, name, default=False):
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("true", "yes", "1", "on"):
            return True
        if text in ("false", "no", "0", "off"):
            return False
    raise ConfigurationError("dbx-env/%s must be true or false" % name)


def captcha(value):
    if value is None or value == "":
        return "off"
    if not isinstance(value, str) or value.strip().lower() not in CAPTCHA_MODES:
        raise ConfigurationError("dbx-env/dbx_web_captcha must be off, auto or always")
    return value.strip().lower()


def log_level(value):
    if value is None or value == "":
        return DEFAULT_LOG_LEVEL
    if not isinstance(value, str) or value.strip().lower() not in LOG_LEVELS:
        raise ConfigurationError(
            "dbx-env/dbx_log_level must be one of " + ", ".join(LOG_LEVELS)
        )
    return value.strip().lower()


def public_base_path(value):
    if value is None or value == "":
        return PUBLIC_BASE_PATH
    if not isinstance(value, str) or value != PUBLIC_BASE_PATH:
        raise ConfigurationError(
            "This DBX package version supports only dbx_public_base_path=/"
        )
    return value


def source_url(value):
    if value in (None, ""):
        return SOURCE_URL
    if not isinstance(value, str):
        raise ConfigurationError("dbx-env/source_url must be an HTTP(S) URL")
    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname
    except ValueError:
        raise ConfigurationError("dbx-env/source_url is not a valid URL")
    if parsed.scheme not in ("http", "https") or not hostname:
        raise ConfigurationError("dbx-env/source_url must be a plain HTTP(S) URL")
    if parsed.username or parsed.password or parsed.fragment:
        raise ConfigurationError("dbx-env/source_url must not contain credentials or a fragment")
    if not parsed.path.endswith(".tar.gz"):
        raise ConfigurationError("dbx-env/source_url must point at a .tar.gz archive")
    return value


def settings(parameters):
    if not isinstance(parameters, dict):
        raise ConfigurationError("Invalid DBX configuration parameters")
    assigned_host = host(parameters.get("server_host"))
    return {
        "host": assigned_host,
        "port": port(parameters.get("dbx_port", DEFAULT_PORT)),
        "password": password(parameters.get("dbx_password")),
        "public_base_path": public_base_path(parameters.get("dbx_public_base_path")),
        "web_captcha": captcha(parameters.get("dbx_web_captcha")),
        "web_cookie_secure": boolean(
            parameters.get("dbx_web_cookie_secure"), "dbx_web_cookie_secure"
        ),
        "disable_password_viewer": boolean(
            parameters.get("dbx_disable_password_viewer"), "dbx_disable_password_viewer"
        ),
        "log_level": log_level(parameters.get("dbx_log_level")),
        "source_url": source_url(parameters.get("source_url")),
    }


def validate_runtime_settings(values):
    if not isinstance(values, dict):
        raise ConfigurationError("Invalid DBX runtime settings")
    if values.get("web_cookie_secure"):
        raise ConfigurationError(
            "This DBX package version serves plain HTTP only; "
            "dbx_web_cookie_secure=true requires a validated HTTPS reverse proxy and a later package version"
        )
    if values.get("public_base_path") != PUBLIC_BASE_PATH:
        raise ConfigurationError(
            "This DBX package version supports only dbx_public_base_path=/"
        )
    return values


def configuration_digest(values):
    """Return a digest of the effective runtime configuration, never logged.

    The digest includes a one-way password fingerprint so a saved but
    unapplied password change is detectable without ever writing the password
    itself to runtime state. The caller stores the digest only in root-only
    files and never publishes it in structured observations.
    """
    material = {
        "schema_version": 1,
        "service": SERVICE,
        "software_version": VERSION,
        "host": values["host"].lower(),
        "port": values["port"],
        "public_base_path": values["public_base_path"],
        "web_captcha": values["web_captcha"],
        "web_cookie_secure": bool(values["web_cookie_secure"]),
        "disable_password_viewer": bool(values["disable_password_viewer"]),
        "log_level": values["log_level"],
        "password_sha256": hashlib.sha256(
            ("dbxio:" + values["password"]).encode("utf-8")
        ).hexdigest(),
    }
    encoded = json.dumps(
        material, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _environment_quote(value):
    if not isinstance(value, str) or any(character in value for character in "\r\n\0"):
        raise ConfigurationError("DBX environment values must not contain line breaks or NUL")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def environment_text(values):
    validate_runtime_settings(values)
    entries = [
        ("DBX_PORT", str(values["port"])),
        ("DBX_DATA_DIR", str(DATA_DIR)),
        ("DBX_PUBLIC_BASE_PATH", values["public_base_path"]),
        ("DBX_PASSWORD", values["password"]),
        ("DBX_WEB_CAPTCHA", values["web_captcha"]),
        ("RUST_LOG", values["log_level"]),
    ]
    if values["disable_password_viewer"]:
        entries.append(("DBX_DISABLE_PASSWORD_VIEWER", "1"))
    return "".join(
        key + "=" + _environment_quote(value) + "\n" for key, value in entries
    )


def configuration_summary(values):
    return {
        "host": values["host"],
        "port": values["port"],
        "public_base_path": values["public_base_path"],
        "web_captcha": values["web_captcha"],
        "web_cookie_secure": bool(values["web_cookie_secure"]),
        "disable_password_viewer": bool(values["disable_password_viewer"]),
        "log_level": values["log_level"],
        "password_configured": True,
    }


def listening_ports():
    ports = set()
    found_table = False
    for name in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            lines = Path(name).read_text().splitlines()[1:]
        except OSError:
            continue
        found_table = True
        for line in lines:
            fields = line.split()
            if len(fields) < 4 or fields[3] != "0A":
                continue
            try:
                ports.add(int(fields[1].rsplit(":", 1)[1], 16))
            except (IndexError, ValueError):
                continue
    if not found_table:
        raise ConfigurationError("Cannot inspect local listening TCP ports")
    return ports


def port_conflicts(ports):
    active = listening_ports()
    return sorted(set(int(port) for port in ports) & active)

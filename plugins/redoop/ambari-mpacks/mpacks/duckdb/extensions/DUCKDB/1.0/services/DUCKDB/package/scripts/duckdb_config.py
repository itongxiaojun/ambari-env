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
import urllib.parse
from pathlib import Path

from managed_runtime import host_value
from native_config import ConfigurationError

VERSION = "2.0.1"
REPORTED_VERSION = "v2.0.1"
BINARY_URL = "https://install.duckdb.org/v2.0.1/duckdb-cli-linux-amd64.tar.gz"
EXTENSION_URL = "https://extensions.duckdb.org/v2.0.1/linux_amd64/quack.duckdb_extension.gz"
HTTPFS_URL = "https://extensions.duckdb.org/v2.0.1/linux_amd64/httpfs.duckdb_extension.gz"
BINARY_SHA512 = "e7ea23dc7f13bb9bc09e59b4ac0af2722de5d4ed3b95e3c6d9d83b8c94cf0880ab8c0467ada60ef1ddc7e3438eeb1ec8325351c4e3b1def7bd87a6a8dfa49a77"
EXTENSION_SHA512 = "afc476e447f95226eec6187d164525175075786c835ea938794aefb1358948ce694ea969d4762c591a10e0c020d3451e1f3468f44bf2b7eae3e74fc1743e6b52"
EXTENSION_GZIP_SHA256 = "f213adc7c1a810599604f39f1d9a4bdbc70f366dd159883092ef72d223fab9b5"
EXTENSION_BINARY_SHA512 = "b855c86ad57cbea6c2ff19a2a1bf1a476c74ee0c4cffe49f4265df91cffd5f6b9251eb223116dd3ff9fee6ced1375ad8e7655800521a525533f8ca9c61418499"
EXTENSION_SHA256 = "3b6d81cbde2e5296ad389fed6a880fad5e331a3f6c6237a7c4c9fe5c91d91a5d"
HTTPFS_GZIP_SHA512 = "4d90137ad04136b2b816b75fbc8da2f2713b674517510eee2348d0b8a1f2943ba3bc690f77d2dee3d70ec102bdae930e3ce44b1c8021425d2dc92be792b0c5df"
HTTPFS_GZIP_SHA256 = "c88a9686336b93d2cde3ef574ad7101f1c7be5396a2af8a6eb53c9cad1db2dc2"
HTTPFS_GZIP_SIZE = 8521226
HTTPFS_SHA512 = "fcf3257e2ca8deed2c35401dccb49ffbe6c9ae8bafddaf9dd85fe5b35c94edccbbaad7be5125224df42bdf6de9609705bdbafdc981b86a97bdc69e91cd01dc7e"
HTTPFS_SHA256 = "b66f800b84197768a9cc4d65c293d824c94f37f04b3d640c970d2e79aad8f7b0"
HTTPFS_SIZE = 26161078
BINARY_SHA256 = "47d96c334a04beb3b6b9d6571eb49b97af9f6ab2d4f96d4d8eb9a3f406962117"
BINARY_ARCHIVE_SIZE = 24797496
BINARY_SIZE = 78117056
EXTENSION_GZIP_SIZE = 19252446
EXTENSION_SIZE = 60038054
INSTALL_HOME = Path("/opt/ambari-mpacks/duckdb") / VERSION
BINARY = INSTALL_HOME / "duckdb"
EXTENSION = INSTALL_HOME / "quack.duckdb_extension"
HTTPFS_EXTENSION = INSTALL_HOME / "httpfs.duckdb_extension"
CONFIG_DIR = Path("/etc/ambari-duckdb")
DEFAULT_DATA = Path("/var/lib/ambari-duckdb")
UNIT = "ambari-duckdb.service"
SERVICE_USER = "duckdb"
MARKER_SCHEMA = "ambari_duckdb_runtime"
DEFAULT_DATABASE = "duckdb.duckdb"
DEFAULT_PORT = 9494
EXTENSIONS = {
    "httpfs": {
        "path": HTTPFS_EXTENSION, "url": HTTPFS_URL,
        "gzip_sha512": HTTPFS_GZIP_SHA512, "gzip_sha256": HTTPFS_GZIP_SHA256,
        "gzip_size": HTTPFS_GZIP_SIZE, "sha512": HTTPFS_SHA512,
        "sha256": HTTPFS_SHA256, "size": HTTPFS_SIZE,
    },
    "quack": {
        "path": EXTENSION, "url": EXTENSION_URL,
        "gzip_sha512": EXTENSION_SHA512, "gzip_sha256": EXTENSION_GZIP_SHA256,
        "gzip_size": EXTENSION_GZIP_SIZE, "sha512": EXTENSION_BINARY_SHA512,
        "sha256": EXTENSION_SHA256, "size": EXTENSION_SIZE,
    },
}


def sql_literal(value):
    if not isinstance(value, str):
        raise ConfigurationError("Invalid SQL literal type")
    return value.replace("'", "''")


def sha256_text(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def token_value(value):
    if (not isinstance(value, str) or not 24 <= len(value) <= 128
            or not re.fullmatch(r"[A-Za-z0-9._~-]+", value)):
        raise ConfigurationError(
            "quack_token must be 24 to 128 characters from A-Z, a-z, 0-9, dot, underscore, tilde or hyphen")
    return value


def token_fingerprint(token):
    return sha256_text(token_value(token))


def integer_value(value, name, minimum, maximum):
    if isinstance(value, bool):
        raise ConfigurationError("Invalid integer setting: " + name)
    text = str(value)
    if not re.fullmatch(r"[0-9]{1,7}", text):
        raise ConfigurationError("Invalid integer setting: " + name)
    result = int(text)
    if result < minimum or result > maximum:
        raise ConfigurationError("Integer setting is out of range: " + name)
    return result


def memory_limit(value):
    if not isinstance(value, str):
        raise ConfigurationError("memory_limit must be a string such as 2GB or 512MB")
    match = re.fullmatch(r"([1-9][0-9]{0,5})(MB|GB|TB)", value.strip().upper())
    if not match:
        raise ConfigurationError("memory_limit must use MB, GB or TB, for example 2GB")
    return match.group(1) + match.group(2)


def listen_host(value):
    try:
        value = host_value(value)
    except ValueError:
        raise ConfigurationError("listen_host must be a plain IPv4 address or hostname")
    if len(value) > 255:
        raise ConfigurationError("listen_host is too long")
    return value


def database_file(value):
    if (not isinstance(value, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\.duckdb", value)
            or value.startswith(".")):
        raise ConfigurationError("database_file must be a plain .duckdb file name in data_directory")
    return value


def data_directory(value):
    if (not isinstance(value, str) or not re.fullmatch(r"/var/lib/[A-Za-z0-9_./-]+", value)
            or ".." in Path(value).parts or value.endswith("/")):
        raise ConfigurationError("data_directory must be an absolute path under /var/lib")
    return Path(value)


def https_url(value):
    if not isinstance(value, str) or not value:
        raise ConfigurationError("Software URL must be a non-empty HTTPS URL")
    parsed = urllib.parse.urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
        raise ConfigurationError("Software URL must be HTTPS without credentials or fragments")
    return value


def config_sql(parameters, digest, token_hash):
    token = token_value(parameters["quack_token"])
    listen = listen_host(parameters["listen_host"])
    host = host_value(parameters["server_host"])
    port = integer_value(parameters["quack_port"], "quack_port", 1, 65535)
    threads = integer_value(parameters["threads"], "threads", 1, 1024)
    memory = memory_limit(parameters["memory_limit"])
    data = data_directory(parameters["data_directory"])
    temp = data / "tmp"
    lines = [
        ".bail on",
        ".output /dev/null",
        "LOAD '" + sql_literal(str(HTTPFS_EXTENSION)) + "';",
        "LOAD '" + sql_literal(str(EXTENSION)) + "';",
        '.serve_command "CALL quack_serve(\'quack:' + listen + ":" + str(port)
        + "', allow_other_hostname=true, disable_ssl=true, token='" + token + "')" + '"',
        "SET threads = " + str(threads) + ";",
        "SET memory_limit = '" + sql_literal(memory) + "';",
        "SET temp_directory = '" + sql_literal(str(temp)) + "';",
        "CREATE SCHEMA IF NOT EXISTS " + MARKER_SCHEMA + ";",
        "CREATE OR REPLACE TABLE " + MARKER_SCHEMA + ".identity AS SELECT '"
        + sql_literal(digest) + "' AS configuration_sha256, '" + sql_literal(token_hash)
        + "' AS token_sha256, '" + VERSION + "' AS software_version, '" + sql_literal(host)
        + "' AS hostname, " + str(port) + " AS port, '" + sql_literal(listen) + "' AS listen_host;",
    ]
    return "\n".join(lines) + "\n"


def client_sql(parameters):
    token = token_value(parameters["quack_token"])
    host = host_value(parameters["server_host"])
    port = integer_value(parameters["quack_port"], "quack_port", 1, 65535)
    lines = [
        ".startup_text none",
        ".bail on",
        ".output /dev/null",
        "LOAD '" + sql_literal(str(HTTPFS_EXTENSION)) + "';",
        "LOAD '" + sql_literal(str(EXTENSION)) + "';",
        "CREATE SECRET ambari_duckdb_client (TYPE quack, TOKEN '" + sql_literal(token)
        + "', SCOPE 'quack:" + host + ":" + str(port) + "');",
        ".output",
    ]
    return "\n".join(lines) + "\n"


def identity_query(parameters):
    host = host_value(parameters["server_host"])
    port = integer_value(parameters["quack_port"], "quack_port", 1, 65535)
    inner = (
        "SELECT version() AS version, current_setting('threads') AS threads, "
        "(SELECT count(*) FROM " + MARKER_SCHEMA + ".identity) AS marker_rows, "
        "configuration_sha256, token_sha256, software_version, hostname, port, listen_host "
        "FROM " + MARKER_SCHEMA + ".identity"
    )
    return ("SELECT * FROM quack_query('quack:" + host + ":" + str(port) + "', '"
            + sql_literal(inner) + "', disable_ssl = true)")


def configuration(parameters):
    token = token_value(parameters["quack_token"])
    token_hash = token_fingerprint(token)
    host = host_value(parameters["server_host"])
    listen = listen_host(parameters["listen_host"])
    port = integer_value(parameters["quack_port"], "quack_port", 1, 65535)
    data = data_directory(parameters["data_directory"])
    database = database_file(parameters["database_file"])
    threads = integer_value(parameters["threads"], "threads", 1, 1024)
    memory = memory_limit(parameters["memory_limit"])
    material = {
        "schema_version": 1,
        "service": "duckdb",
        "software_version": VERSION,
        "host": host,
        "listen_host": listen,
        "port": port,
        "data_directory": str(data),
        "database_file": database,
        "temp_directory": str(data / "tmp"),
        "threads": threads,
        "memory_limit": memory,
        "token_sha256": token_hash,
    }
    encoded = json.dumps(material, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    return {
        "digest": digest,
        "token_sha256": token_hash,
        "material": material,
        "config_sql": config_sql(parameters, digest, token_hash),
        "client_sql": client_sql(parameters),
    }

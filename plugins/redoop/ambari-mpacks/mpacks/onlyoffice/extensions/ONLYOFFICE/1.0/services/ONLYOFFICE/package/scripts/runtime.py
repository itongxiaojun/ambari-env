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

import grp
import hashlib
import json
import os
import re
import socket
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

from managed_runtime import directory, download, host_value, no_links, port_value, result
from native_config import ConfigurationError, content
from observations import atomic_json, package_observation, platform_identity, unit_observation, validate_request
from verified_archive import digest_file

VERSION = "9.0.2"
RPM_NAME = "onlyoffice-documentserver"
RPM_VERSION = "9.0.2"
RPM_RELEASE = "9.el7"
RPM_ARCH = "x86_64"
RPM_FILE = "onlyoffice-documentserver.x86_64.rpm"
RPM_URL = ("https://github.com/ONLYOFFICE/DocumentServer/releases/download/"
           "v9.0.2/onlyoffice-documentserver.x86_64.rpm")
RPM_SHA256 = "5d6614d7e05b28f87d3a65eda926b8963097c539e431e06bed923a44158612b5"
RPM_SIZE = 640629358

LOCAL_JSON = Path("/etc/onlyoffice/documentserver/local.json")
AMBARI_DIR = Path("/etc/onlyoffice/ambari")
BACKUP = AMBARI_DIR / "local.json.original"
MARKER = AMBARI_DIR / "started.json"
CACHE_DIR = Path("/var/cache/ambari-mpacks/onlyoffice")
CACHED_RPM = CACHE_DIR / RPM_FILE
DATA = Path("/var/www/onlyoffice/Data")

# Ordered for start; stop runs in reverse. The service check requires all three.
SERVICE_UNITS = ("ds-converter.service", "ds-docservice.service", "ds-metrics.service")
DEPENDENCY_UNITS = {
    "postgresql": "postgresql.service",
    "rabbitmq": "rabbitmq-server.service",
    "redis": "redis.service",
    "nginx": "nginx.service",
}

JWT_PLACEHOLDER = "${ONLYOFFICE_JWT_SECRET}"
SECRET_PLACEHOLDERS = ("ONLYOFFICE_JWT_SECRET", "ONLYOFFICE_DB_PASSWORD",
                       "ONLYOFFICE_REDIS_PASSWORD", "ONLYOFFICE_RABBITMQ_URL")
WEAK_SECRETS = {"onlyoffice", "secret", "changeme", "password", "admin", "onlyoffice-documentserver"}

DEFAULT_LOCAL_JSON = '''{
  "queue": {"type": "rabbitmq"},
  "rabbitmq": {"url": "${ONLYOFFICE_RABBITMQ_URL}"},
  "services": {
    "CoAuthoring": {
      "sql": {
        "type": "postgres",
        "dbHost": "${ONLYOFFICE_DB_HOST}",
        "dbPort": "${ONLYOFFICE_DB_PORT}",
        "dbName": "${ONLYOFFICE_DB_NAME}",
        "dbUser": "${ONLYOFFICE_DB_USER}",
        "dbPass": "${ONLYOFFICE_DB_PASSWORD}"
      },
      "redis": {
        "host": "${ONLYOFFICE_REDIS_HOST}",
        "port": "${ONLYOFFICE_REDIS_PORT}",
        "password": "${ONLYOFFICE_REDIS_PASSWORD}"
      },
      "secret": {
        "browser": {"string": "${ONLYOFFICE_JWT_SECRET}"},
        "inbox": {"string": "${ONLYOFFICE_JWT_SECRET}"},
        "outbox": {"string": "${ONLYOFFICE_JWT_SECRET}"},
        "session": {"string": "${ONLYOFFICE_JWT_SECRET}"}
      },
      "token": {
        "enable": {
          "browser": true,
          "request": {"inbox": true, "outbox": true}
        }
      }
    }
  }
}
'''


class CheckFailure(Exception):
    def __init__(self, observation):
        self.observation = observation


def secret_value(parameters, name, minimum):
    value = parameters.get(name)
    if (not isinstance(value, str) or len(value) < minimum or len(value) > 1024
            or any(character in value for character in "\x00\r\n") or value.strip() != value):
        raise ValueError("The " + name + " property must be a protected secret of at least " +
                         str(minimum) + " characters")
    if value.lower() in WEAK_SECRETS or len(set(value)) < 4:
        raise ValueError("The " + name + " property uses a weak, example or vendor-default secret")
    return value


def settings(parameters):
    role = parameters.get("component")
    if role not in {"server", "check"}:
        raise ValueError("Unknown ONLYOFFICE component")
    host = host_value(parameters.get("server_host"))
    assigned = host_value(parameters.get("hostname"))
    if role == "server" and assigned != host:
        raise ValueError("ONLYOFFICE server placement differs from the assigned host")
    scheme = parameters.get("scheme", "http")
    if scheme not in {"http", "https"}:
        raise ValueError("The scheme must be http or https")
    port = port_value(parameters.get("port", "80"))
    jwt_secret = secret_value(parameters, "jwt_secret", 32)
    db_host = host_value(parameters.get("db_host"))
    db_port = port_value(parameters.get("db_port"))
    db_name = parameters.get("db_name")
    db_user = parameters.get("db_user")
    if not isinstance(db_name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", db_name):
        raise ValueError("Invalid PostgreSQL database name")
    if not isinstance(db_user, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,62}", db_user):
        raise ValueError("Invalid PostgreSQL user name")
    db_password = secret_value(parameters, "db_password", 12)
    rabbitmq_host = host_value(parameters.get("rabbitmq_host"))
    rabbitmq_port = port_value(parameters.get("rabbitmq_port"))
    rabbitmq_vhost = parameters.get("rabbitmq_vhost")
    if (not isinstance(rabbitmq_vhost, str)
            or not re.fullmatch(r"/|[A-Za-z0-9_./-]{1,128}", rabbitmq_vhost)):
        raise ValueError("Invalid RabbitMQ virtual host")
    rabbitmq_user = parameters.get("rabbitmq_user")
    if not isinstance(rabbitmq_user, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,62}", rabbitmq_user):
        raise ValueError("Invalid RabbitMQ user name")
    rabbitmq_password = secret_value(parameters, "rabbitmq_password", 12)
    redis_host = host_value(parameters.get("redis_host"))
    redis_port = port_value(parameters.get("redis_port"))
    redis_password = secret_value(parameters, "redis_password", 12)
    source_url = parameters.get("source_url") or RPM_URL
    parsed = urllib.parse.urlsplit(source_url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or parsed.fragment or parsed.query):
        raise ValueError("The optional source_url must be a plain HTTPS URL without credentials or query")
    return {"role": role, "host": host, "assigned": assigned, "scheme": scheme, "port": port,
            "jwt_secret": jwt_secret, "db_host": db_host, "db_port": db_port,
            "db_name": db_name, "db_user": db_user, "db_password": db_password,
            "rabbitmq_host": rabbitmq_host, "rabbitmq_port": rabbitmq_port,
            "rabbitmq_vhost": rabbitmq_vhost, "rabbitmq_user": rabbitmq_user,
            "rabbitmq_password": rabbitmq_password, "redis_host": redis_host,
            "redis_port": redis_port, "redis_password": redis_password, "source_url": source_url}


def rabbitmq_url(values):
    quote = lambda value: urllib.parse.quote(value, safe="")
    return ("amqp://" + quote(values["rabbitmq_user"]) + ":" + quote(values["rabbitmq_password"])
            + "@" + values["rabbitmq_host"] + ":" + str(values["rabbitmq_port"]) + "/"
            + quote(values["rabbitmq_vhost"]))


def placeholder_values(values):
    return {
        "ONLYOFFICE_JWT_SECRET": values["jwt_secret"],
        "ONLYOFFICE_DB_HOST": values["db_host"],
        "ONLYOFFICE_DB_PORT": str(values["db_port"]),
        "ONLYOFFICE_DB_NAME": values["db_name"],
        "ONLYOFFICE_DB_USER": values["db_user"],
        "ONLYOFFICE_DB_PASSWORD": values["db_password"],
        "ONLYOFFICE_REDIS_HOST": values["redis_host"],
        "ONLYOFFICE_REDIS_PORT": str(values["redis_port"]),
        "ONLYOFFICE_REDIS_PASSWORD": values["redis_password"],
        "ONLYOFFICE_RABBITMQ_URL": rabbitmq_url(values),
    }


def unique_pairs(pairs):
    observed = {}
    for key, value in pairs:
        if key in observed:
            raise ConfigurationError("Duplicate key in onlyoffice-settings: " + str(key))
        observed[key] = value
    return observed


def parse_document(text):
    try:
        document = json.loads(text, object_pairs_hook=unique_pairs)
    except ConfigurationError:
        raise
    except ValueError:
        raise ConfigurationError("Invalid JSON in onlyoffice-settings")
    if not isinstance(document, dict):
        raise ConfigurationError("onlyoffice-settings must contain a JSON object")
    return document


def coauthoring(document, message):
    services = document.get("services")
    coauthoring = services.get("CoAuthoring") if isinstance(services, dict) else None
    if not isinstance(coauthoring, dict):
        raise ConfigurationError("onlyoffice-settings lacks services.CoAuthoring: " + message)
    return coauthoring


def require_jwt_enabled(coauthoring):
    token = coauthoring.get("token")
    enable = token.get("enable") if isinstance(token, dict) else None
    request_flags = enable.get("request") if isinstance(enable, dict) else None
    if (not isinstance(enable, dict) or enable.get("browser") is not True
            or not isinstance(request_flags, dict) or request_flags.get("inbox") is not True
            or request_flags.get("outbox") is not True):
        raise ConfigurationError("JWT must be enabled for browser, inbox and outbox in onlyoffice-settings")
    secret = coauthoring.get("secret")
    if not isinstance(secret, dict):
        raise ConfigurationError("onlyoffice-settings lacks the JWT secret section")
    for name in ("browser", "inbox", "outbox", "session"):
        entry = secret.get(name)
        if not isinstance(entry, dict) or not isinstance(entry.get("string"), str) or not entry["string"]:
            raise ConfigurationError("onlyoffice-settings JWT secret is missing: " + name)


def render_local_json(parameters):
    values = settings(parameters)
    source = content(parameters, "onlyoffice-settings", DEFAULT_LOCAL_JSON)
    tokens = set(re.findall(r"\$\{([^}]*)\}", source))
    allowed = set(placeholder_values(values))
    if tokens - allowed:
        raise ConfigurationError("Unknown placeholder in onlyoffice-settings: " +
                                 ", ".join(sorted(tokens - allowed)))
    stripped = re.sub(r"\$\{[^}]*\}", "", source)
    if "${" in stripped:
        raise ConfigurationError("Malformed or unresolved placeholder in onlyoffice-settings")
    missing = set(SECRET_PLACEHOLDERS) - tokens
    if missing:
        raise ConfigurationError("onlyoffice-settings must reference managed secret placeholders: " +
                                 ", ".join(sorted(missing)))
    raw = parse_document(source)
    raw_coauthoring = coauthoring(raw, "missing CoAuthoring object")
    require_jwt_enabled(raw_coauthoring)
    raw_secret = raw_coauthoring.get("secret")
    if any(not isinstance(raw_secret.get(name), dict)
           or raw_secret[name].get("string") != JWT_PLACEHOLDER
           for name in ("browser", "inbox", "outbox", "session")):
        raise ConfigurationError("JWT secrets must reference the managed ONLYOFFICE_JWT_SECRET placeholder")
    raw_sql = raw_coauthoring.get("sql")
    raw_redis = raw_coauthoring.get("redis")
    raw_rabbitmq = raw.get("rabbitmq")
    expected_raw = ((raw_sql, "sql", {"dbHost": "${ONLYOFFICE_DB_HOST}",
                     "dbPort": "${ONLYOFFICE_DB_PORT}", "dbName": "${ONLYOFFICE_DB_NAME}",
                     "dbUser": "${ONLYOFFICE_DB_USER}", "dbPass": "${ONLYOFFICE_DB_PASSWORD}"}),
                    (raw_redis, "redis", {"host": "${ONLYOFFICE_REDIS_HOST}",
                     "port": "${ONLYOFFICE_REDIS_PORT}", "password": "${ONLYOFFICE_REDIS_PASSWORD}"}),
                    (raw_rabbitmq, "rabbitmq", {"url": "${ONLYOFFICE_RABBITMQ_URL}"}))
    for value, label, fields in expected_raw:
        if not isinstance(value, dict):
            raise ConfigurationError("onlyoffice-settings lacks the " + label + " section")
        for key, placeholder in fields.items():
            if value.get(key) != placeholder:
                raise ConfigurationError("onlyoffice-settings " + label + "." + key +
                                         " must reference its managed placeholder")
    raw_queue = raw.get("queue")
    if (raw_sql.get("type") != "postgres" or not isinstance(raw_queue, dict)
            or raw_queue.get("type") != "rabbitmq"):
        raise ConfigurationError("onlyoffice-settings must use the postgres and rabbitmq backends")
    rendered = source
    for name, value in placeholder_values(values).items():
        rendered = rendered.replace("${" + name + "}", json.dumps(value, ensure_ascii=True)[1:-1])
    final = parse_document(rendered)
    final_coauthoring = coauthoring(final, "missing CoAuthoring object")
    require_jwt_enabled(final_coauthoring)
    if any(final_coauthoring["secret"][name].get("string") != values["jwt_secret"]
           for name in ("browser", "inbox", "outbox", "session")):
        raise ConfigurationError("Rendered JWT secrets do not match the protected jwt_secret")
    final_sql = final_coauthoring.get("sql")
    final_redis = final_coauthoring.get("redis")
    final_rabbitmq = final.get("rabbitmq")
    if (not isinstance(final_sql, dict) or final_sql.get("dbPass") != values["db_password"]
            or final_sql.get("dbHost") != values["db_host"]
            or str(final_sql.get("dbPort")) != str(values["db_port"])
            or final_sql.get("dbName") != values["db_name"]
            or final_sql.get("dbUser") != values["db_user"]):
        raise ConfigurationError("Rendered PostgreSQL settings do not match Basic Settings")
    if (not isinstance(final_redis, dict) or final_redis.get("password") != values["redis_password"]
            or final_redis.get("host") != values["redis_host"]
            or str(final_redis.get("port")) != str(values["redis_port"])):
        raise ConfigurationError("Rendered Redis settings do not match Basic Settings")
    if not isinstance(final_rabbitmq, dict) or final_rabbitmq.get("url") != rabbitmq_url(values):
        raise ConfigurationError("Rendered RabbitMQ URL does not match Basic Settings")
    return json.dumps(final, sort_keys=True, indent=2, ensure_ascii=True) + "\n"


import platform


def protected_dir(path, mode=0o750):
    path = Path(path)
    no_links(path)
    path.mkdir(parents=True, exist_ok=True)
    if os.geteuid() == 0:
        os.chown(str(path), 0, 0)
        os.chmod(str(path), mode)
    return path


def local_json_owner():
    gid = 0
    try:
        gid = grp.getgrnam("ds").gr_gid
    except KeyError:
        try:
            gid = LOCAL_JSON.stat().st_gid
        except OSError:
            gid = 0
    return 0, gid, (0o640 if gid else 0o600)


def atomic_write(path, data, mode, uid, gid):
    path = Path(path)
    no_links(path)
    parent = Path(path.parent)
    no_links(parent)
    if not parent.exists():
        protected_dir(parent)
    descriptor, temporary = tempfile.mkstemp(prefix=".ambari-", dir=str(parent))
    try:
        os.fchmod(descriptor, mode)
        if os.geteuid() == 0:
            os.fchown(descriptor, uid, gid)
        with os.fdopen(descriptor, "wb") as stream:
            descriptor = -1
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, str(path))
        directory_descriptor = os.open(str(parent), os.O_RDONLY)
        try:
            os.fsync(directory_descriptor)
        finally:
            os.close(directory_descriptor)
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        if os.path.exists(temporary):
            os.unlink(temporary)


def backup_original():
    backup_created = False
    if LOCAL_JSON.is_file() and not BACKUP.exists():
        atomic_write(BACKUP, LOCAL_JSON.read_bytes(), 0o600, 0, 0)
        backup_created = True
    return backup_created


def write_local_json(text):
    expected = text.encode("utf-8")
    try:
        current = LOCAL_JSON.read_bytes()
    except FileNotFoundError:
        current = None
    if current == expected:
        return False
    if not LOCAL_JSON.parent.is_dir():
        raise ConfigurationError("OnlyOffice configuration directory is missing; install the pinned RPM first")
    if current is not None:
        backup_original()
    uid, gid, mode = local_json_owner()
    atomic_write(LOCAL_JSON, expected, mode, uid, gid)
    return True


def configuration_sha256():
    return hashlib.sha256(LOCAL_JSON.read_bytes()).hexdigest()


def configuration_applied():
    try:
        marker = json.loads(MARKER.read_text(encoding="utf-8"))
        current = configuration_sha256()
    except (OSError, ValueError):
        return False
    digest = marker.get("runtime_sha256") if isinstance(marker, dict) else None
    return (isinstance(marker, dict) and type(marker.get("schema_version")) is int
            and marker.get("schema_version") == 1 and isinstance(digest, str)
            and re.fullmatch(r"[0-9a-f]{64}", digest) is not None and digest == current)


def write_marker():
    digest = configuration_sha256()
    atomic_write(MARKER, json.dumps({"schema_version": 1, "runtime_sha256": digest},
                                    sort_keys=True).encode("utf-8"), 0o600, 0, 0)


def require_platform():
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise ValueError("This package requires Linux x86_64")
    if platform_identity() != ("rocky", "8"):
        raise ValueError("This package supports Rocky Linux 8 only")


def require_systemd():
    if not Path("/run/systemd/system").is_dir():
        raise ValueError("This package requires a systemd host")


def installed_package():
    try:
        return package_observation(RPM_NAME)
    except RuntimeError as error:
        message = str(error).lower()
        if "not installed" in message or "no unique installed identity" in message:
            return None
        raise


def installed_version():
    observed = installed_package()
    if observed is None:
        raise ValueError("onlyoffice-documentserver is not installed")
    if (observed.get("version") != RPM_VERSION or observed.get("release") != RPM_RELEASE
            or observed.get("architecture") != RPM_ARCH):
        raise ValueError("onlyoffice-documentserver is not the pinned 9.0.2-9.el7 x86_64 build")
    return observed


def verify_cached_rpm(path):
    no_links(path)
    if not Path(path).is_file():
        return None
    if Path(path).stat().st_size != RPM_SIZE:
        raise ValueError("Cached ONLYOFFICE RPM size differs from the pinned asset")
    digest = digest_file(path, "sha256")
    if digest != RPM_SHA256:
        raise ValueError("Cached ONLYOFFICE RPM differs from the pinned SHA-256")
    return digest


def ensure_rpm(source_url):
    protected_dir(CACHE_DIR, 0o755)
    no_links(CACHED_RPM)
    if verify_cached_rpm(CACHED_RPM):
        return CACHED_RPM, False
    with tempfile.TemporaryDirectory(prefix=".download-", dir=str(CACHE_DIR)) as work:
        target = Path(work) / RPM_FILE
        download(source_url, target, RPM_SHA256, algorithm="sha256", maximum=700 * 1024 ** 2)
        if target.stat().st_size != RPM_SIZE:
            raise ValueError("Downloaded ONLYOFFICE RPM size differs from the pinned asset")
        os.chmod(target, 0o644)
        os.replace(target, str(CACHED_RPM))
    return CACHED_RPM, True


def rpm_environment():
    environment = dict(os.environ)
    environment.update(LC_ALL="C", LANG="C")
    return environment


def rpm_summary(output):
    missing = []
    for line in (output or "").splitlines():
        match = re.match(r"\s*(\S+) is needed by\b", line)
        if match and match.group(1) not in missing:
            missing.append(match.group(1))
    if missing:
        return "missing RPM requirements: " + ", ".join(missing[:16])
    text = " ".join((output or "").split())
    return text[:300] if text else "rpm reported a package error"


def run_rpm(arguments, host, stage, timeout=900):
    try:
        completed = subprocess.run(["rpm"] + arguments, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, universal_newlines=True,
                                   timeout=timeout, check=False, env=rpm_environment())
    except FileNotFoundError:
        raise CheckFailure({"stage": stage, "host": host, "rpm": RPM_NAME,
                            "configuration_error": "The rpm command is unavailable"})
    except subprocess.TimeoutExpired:
        raise CheckFailure({"stage": stage, "host": host, "rpm": RPM_NAME,
                            "configuration_error": "The rpm command timed out"})
    if completed.returncode != 0:
        raise CheckFailure({"stage": stage, "host": host, "rpm": RPM_NAME,
                            "configuration_error": "ONLYOFFICE RPM " + stage +
                            " failed: " + rpm_summary(completed.stdout)})
    return completed.stdout


def install(parameters, role):
    if role != "server":
        raise ValueError("Only the ONLYOFFICE_DOCUMENTSERVER component can install the software")
    require_platform()
    require_systemd()
    existing = installed_package()
    if existing is not None:
        installed_version()
        return {"package": existing, "already_installed": True, "rpm_url": RPM_URL,
                "rpm_sha256": RPM_SHA256, "rpm_size": RPM_SIZE}
    values = settings(parameters)
    rpm, downloaded = ensure_rpm(values["source_url"])
    rpm_test_output = run_rpm(["-Uvh", "--test", str(rpm)], values["host"], "dependencies")
    backup_original()
    run_rpm(["-Uvh", str(rpm)], values["host"], "rpm", timeout=1800)
    package = installed_version()
    return {"package": package, "already_installed": False, "rpm_url": values["source_url"],
            "rpm_sha256": RPM_SHA256, "rpm_size": RPM_SIZE, "downloaded": downloaded,
            "dependency_test": "passed" if rpm_test_output is not None else "passed",
            "data_directory": str(DATA), "data_directory_preserved": DATA.exists()}


def is_local_host(value, values):
    return value in {"localhost", "127.0.0.1", "::1", values["host"]}


def tcp_reachable(host, port, timeout=5):
    connection = socket.create_connection((host, port), timeout=timeout)
    connection.close()


def preflight_dependencies(values):
    host = values["host"]
    observed = unit_observation(DEPENDENCY_UNITS["nginx"], None)
    if observed.get("active_state") != "active":
        raise CheckFailure({"stage": "dependencies", "host": host, "unit": DEPENDENCY_UNITS["nginx"],
                            "configuration_error": "Required shared dependency " +
                            DEPENDENCY_UNITS["nginx"] + " is not active; start it explicitly"})
    result_dependencies = []
    for name, address, port in (("postgresql", values["db_host"], values["db_port"]),
                                ("rabbitmq", values["rabbitmq_host"], values["rabbitmq_port"]),
                                ("redis", values["redis_host"], values["redis_port"])):
        if is_local_host(address, values):
            unit_name = DEPENDENCY_UNITS[name]
            observed = unit_observation(unit_name, None)
            if observed.get("active_state") != "active":
                raise CheckFailure({"stage": "dependencies", "host": host, "unit": unit_name,
                                    "configuration_error": "Required shared dependency " + unit_name +
                                    " is not active; this pack does not start or stop shared dependencies"})
        try:
            tcp_reachable(address, port)
        except OSError as error:
            raise CheckFailure({"stage": "dependencies", "host": host,
                                "endpoint": address + ":" + str(port),
                                "error_type": type(error).__name__,
                                "configuration_error": "ONLYOFFICE dependency " + name +
                                " is unreachable at " + address + ":" + str(port)})
        result_dependencies.append({"name": name, "endpoint": address + ":" + str(port),
                                    "reachable": True})
    return result_dependencies


def no_redirect_opener():
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def fetch(values, path, stage):
    endpoint = values["scheme"] + "://" + values["host"] + ":" + str(values["port"])
    url = endpoint + path
    try:
        with no_redirect_opener().open(url, timeout=15) as response:
            status = response.getcode()
            data = response.read(2 * 1024 * 1024 + 1)
    except Exception as error:
        raise CheckFailure({"stage": stage, "host": values["host"], "endpoint": endpoint,
                            "path": path, "error_type": type(error).__name__,
                            "configuration_error": "ONLYOFFICE endpoint " + url + " is unreachable"})
    if status != 200 or len(data) > 2 * 1024 * 1024:
        raise CheckFailure({"stage": stage, "host": values["host"], "endpoint": endpoint,
                            "path": path,
                            "configuration_error": "ONLYOFFICE endpoint " + url +
                            " did not return a bounded HTTP 200 response"})
    return endpoint, data


def health(values):
    endpoint, data = fetch(values, "/healthcheck", "health")
    if data.strip().lower() != b"true":
        raise CheckFailure({"stage": "health", "host": values["host"], "endpoint": endpoint,
                            "path": "/healthcheck",
                            "configuration_error": "ONLYOFFICE healthcheck did not return true"})
    return True


def editor_asset(values):
    endpoint, data = fetch(values, "/web-apps/apps/api/documents/api.js", "editor")
    if b"DocsAPI" not in data:
        raise CheckFailure({"stage": "editor", "host": values["host"], "endpoint": endpoint,
                            "path": "/web-apps/apps/api/documents/api.js",
                            "configuration_error": "ONLYOFFICE editor API asset is not present"})
    return True


def wait_ready(values, seconds=60):
    deadline = time.monotonic() + seconds
    last_error = None
    while time.monotonic() <= deadline:
        try:
            health(values)
            return True
        except CheckFailure as error:
            last_error = error
        time.sleep(1)
    details = {"stage": "start", "host": values["host"],
               "endpoint": values["scheme"] + "://" + values["host"] + ":" + str(values["port"]),
               "configuration_error": "ONLYOFFICE did not become healthy after start on " +
               values["host"] + ":" + str(values["port"])}
    if last_error is not None:
        details["health_error"] = last_error.observation.get("configuration_error")
    for unit in SERVICE_UNITS:
        try:
            details[unit] = unit_observation(unit, None).get("active_state")
        except Exception:
            details[unit] = "unknown"
    raise CheckFailure(details)


def check(request):
    parameters = request["parameters"]
    values = settings(parameters)
    require_platform()
    package = installed_version()
    expected = render_local_json(parameters).encode("utf-8")
    try:
        current = LOCAL_JSON.read_bytes()
    except FileNotFoundError:
        raise CheckFailure({"stage": "configuration", "host": values["host"],
                            "configuration_error": "ONLYOFFICE local.json is not installed"})
    if current != expected:
        raise CheckFailure({"stage": "configuration", "host": values["host"],
                            "configuration_error": "ONLYOFFICE has saved configuration that has not been applied"})
    if not configuration_applied():
        raise CheckFailure({"stage": "configuration", "host": values["host"],
                            "configuration_error": "ONLYOFFICE has not loaded the saved configuration; restart the service"})
    dependencies = preflight_dependencies(values)
    states = {}
    for unit in SERVICE_UNITS:
        observed = unit_observation(unit, None)
        if observed.get("active_state") != "active":
            raise CheckFailure({"stage": "systemd", "host": values["host"], "unit": unit,
                                "configuration_error": "ONLYOFFICE unit " + unit + " is not active"})
        states[unit] = "active"
    health(values)
    editor_asset(values)
    return {"host": values["host"],
            "endpoint": values["scheme"] + "://" + values["host"] + ":" + str(values["port"]),
            "version": VERSION, "package": package, "health": True, "editor_asset": True,
            "configuration_applied": True, "jwt_enabled": True,
            "dependencies": dependencies, "systemd": states}


def start(parameters):
    values = settings(parameters)
    if values["role"] != "server":
        raise ValueError("Only the ONLYOFFICE_DOCUMENTSERVER component can start the service")
    require_platform()
    installed_version()
    dependencies = preflight_dependencies(values)
    expected = render_local_json(parameters).encode("utf-8")
    try:
        current = LOCAL_JSON.read_bytes()
    except FileNotFoundError:
        current = None
    if current != expected:
        raise CheckFailure({"stage": "configuration", "host": values["host"],
                            "configuration_error": "ONLYOFFICE saved configuration is not installed; run configure"})
    states = {unit: unit_observation(unit, None) for unit in SERVICE_UNITS}
    active = all(state.get("active_state") == "active" for state in states.values())
    if active and configuration_applied():
        try:
            health(values)
            return {"systemd": states, "configuration_applied": True, "health": True,
                    "restarted": False, "dependencies": dependencies}
        except CheckFailure:
            pass
    for unit in reversed(SERVICE_UNITS):
        if states.get(unit, {}).get("active_state") == "active":
            try:
                unit_observation(unit, "stop")
            except Exception as error:
                raise CheckFailure({"stage": "start", "host": values["host"], "unit": unit,
                                    "error_type": type(error).__name__,
                                    "configuration_error": "ONLYOFFICE unit " + unit +
                                    " failed to stop for configuration reload"})
    for unit in SERVICE_UNITS:
        try:
            unit_observation(unit, "start")
        except Exception as error:
            raise CheckFailure({"stage": "start", "host": values["host"], "unit": unit,
                                "error_type": type(error).__name__,
                                "configuration_error": "ONLYOFFICE unit " + unit + " failed to start"})
    wait_ready(values)
    write_marker()
    final = {unit: unit_observation(unit, None) for unit in SERVICE_UNITS}
    return {"systemd": final, "configuration_applied": True, "health": True,
            "restarted": True, "dependencies": dependencies}


def stop(parameters):
    values = settings(parameters)
    if values["role"] != "server":
        raise ValueError("Only the ONLYOFFICE_DOCUMENTSERVER component can stop the service")
    states = {}
    for unit in reversed(SERVICE_UNITS):
        observed = unit_observation(unit, None)
        states[unit] = observed.get("active_state")
        if observed.get("active_state") == "active":
            try:
                unit_observation(unit, "stop")
            except Exception as error:
                raise CheckFailure({"stage": "stop", "host": values["host"], "unit": unit,
                                    "error_type": type(error).__name__,
                                    "configuration_error": "ONLYOFFICE unit " + unit + " failed to stop"})
            states[unit] = "inactive"
    return {"systemd": states,
            "dependencies_untouched": [DEPENDENCY_UNITS[name] for name in
                                       ("postgresql", "rabbitmq", "redis", "nginx")],
            "data_preserved": True}


def status(parameters):
    values = settings(parameters)
    if values["role"] != "server":
        raise ValueError("Only the ONLYOFFICE_DOCUMENTSERVER component reports service status")
    states = {}
    for unit in SERVICE_UNITS:
        observed = unit_observation(unit, None)
        if observed.get("active_state") != "active":
            raise RuntimeError("ONLYOFFICE unit " + unit + " is not active")
        states[unit] = "active"
    return {"systemd": states}


def configure(parameters):
    values = settings(parameters)
    if values["role"] != "server":
        raise ValueError("Only the ONLYOFFICE_DOCUMENTSERVER component can configure the service")
    require_platform()
    installed_version()
    text = render_local_json(parameters)
    changed = write_local_json(text)
    return {"host": values["host"], "configuration_file": str(LOCAL_JSON),
            "configuration_changed": changed, "configuration_applied": configuration_applied()}


def describe(error):
    if isinstance(error, CheckFailure):
        observation = dict(error.observation)
    else:
        observation = {"error_type": type(error).__name__}
        message = str(error).strip()
        if message:
            observation["configuration_error"] = message[:512]
    if "configuration_error" not in observation:
        text = str(error).strip()
        if text:
            observation["configuration_error"] = text[:512]
        elif observation.get("stage"):
            observation["configuration_error"] = "ONLYOFFICE operation failed at stage " + str(observation["stage"])
        else:
            observation["configuration_error"] = "ONLYOFFICE operation failed"
    return observation


def execute(request):
    parameters, action = request["parameters"], request["action"]
    values = settings(parameters)
    if action == "install":
        return {"software": install(parameters, values["role"])}
    if action == "version":
        require_platform()
        return {"software": {"package": installed_version(), "version": VERSION,
                             "rpm_sha256": RPM_SHA256, "rpm_url": RPM_URL}}
    if action == "configure":
        return {"configuration": configure(parameters)}
    if action == "check":
        return {"service": check(request)}
    if action == "start":
        return {"service": start(parameters)}
    if action == "stop":
        return {"service": stop(parameters)}
    if action == "status":
        return {"service": status(parameters)}
    raise ValueError("Unsupported ONLYOFFICE action")


def main():
    import sys
    request = validate_request(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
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


if __name__ == "__main__":
    main()

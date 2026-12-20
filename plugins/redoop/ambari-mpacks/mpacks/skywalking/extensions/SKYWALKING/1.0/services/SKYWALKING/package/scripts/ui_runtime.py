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
import os
import re
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from managed_runtime import (directory, host_value, owned_file, port_value,
                             reload_units, unit)
from native_config import ConfigurationError
from observations import atomic_json, unit_observation
from skywalking_archive import install_archive, require_x86_64
from skywalking_ui_archive import install_archive as install_ui_archive
from skywalking_errors import CheckFailure
from verified_archive import verify_install

VERSION = "1.1.0"
SOURCE_URL = "https://downloads.apache.org/skywalking/horizon-ui/1.1.0/apache-skywalking-horizon-ui-1.1.0-bin.tar.gz"
SOURCE_SHA512 = "5b2d1469aa4ba5a6b84f49bc2d08e80b5bd348c03d9ffca0fb479bcae7946df30188fdb3a9c6428eab77184b4bb8426fccafcc5cf84b7da4b1292a78d107f3c3"
ARCHIVE_PREFIX = "apache-skywalking-horizon-ui-1.1.0-bin"
REQUIRED = ["server.js", "horizon.yaml", "package.json", "LICENSE", "NOTICE",
            "static/index.html"]
ARCHIVE_LIMIT = 1024 ** 3
EXPANDED_LIMIT = 2 * 1024 ** 3

NODE_VERSION = "24.24.0"
NODE_SOURCE_URL = "https://nodejs.org/dist/v24.24.0/node-v24.24.0-linux-x64.tar.gz"
NODE_SHA512 = "9cbfe27b408a4689affe2fc6a64cf07d183235ac2c1079cd2324715190d78447ab34156ac730657ecbb963c0060fb830cc4f11624dff25d88554b7e3f0ac1978"
NODE_SHA256 = "dde10a3a9dc4b3a942ecd0aef322dd9ed3ad869eebe7988cfba8101efd6ea937"
NODE_ARCHIVE_PREFIX = "node-v24.24.0-linux-x64"
NODE_REQUIRED = ["bin/node", "LICENSE"]
NODE_ARCHIVE_LIMIT = 1024 ** 3
NODE_EXPANDED_LIMIT = 2 * 1024 ** 3

UI_HOME = Path("/opt/ambari-mpacks/skywalking-ui") / VERSION
NODE_HOME = Path("/opt/ambari-mpacks/nodejs") / NODE_VERSION
CONF = Path("/etc/skywalking-ui")
STATE = CONF / "ambari"
CONFIG = CONF / "horizon.yaml"
RUNTIME = STATE / "runtime.json"
MARKER = STATE / "started.json"
UNIT = "ambari-skywalking-ui.service"
USER = "skywalking"
NODE_BINARY_NAME = "nodejs"
UI_BINARY_NAME = "skywalking-ui"
NODE_BINARY = NODE_HOME / "bin" / "node"
UI_PACKAGE_NAME = "@skywalking-horizon-ui/bff"
OAP_ADMIN_PORT = 17128
OAP_ADMIN_GRPC_PORT = 17129
OAP_ZIPKIN_PORT = 9412
OAP_TRACEQL_PORT = 3200
MAX_RESPONSE = 1024 * 1024
HASH_PATTERN = re.compile(
    r"\$argon2id\$v=19\$m=[0-9]+,t=[0-9]+,p=[0-9]+\$[A-Za-z0-9+/]+\$[A-Za-z0-9+/]+")
USERNAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.@-]{0,63}")
HOST_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]*")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def safe_message(prefix, error):
    text = str(error).strip()
    return (prefix + ": " + text)[:512] if text else prefix


def boolean_value(value, default=False):
    if value in (None, ""):
        return default
    if isinstance(value, bool):
        return value
    if not isinstance(value, str):
        raise ValueError("Invalid boolean value for SkyWalking UI setting")
    text = value.strip().lower()
    if text in {"true", "1", "yes", "on"}:
        return True
    if text in {"false", "0", "no", "off"}:
        return False
    raise ValueError("Invalid boolean value for SkyWalking UI setting")


def integer_value(value, minimum, maximum, label, default=None):
    if value in (None, ""):
        if default is not None:
            return default
        raise ValueError("Missing integer value for " + label)
    if isinstance(value, bool):
        raise ValueError("Invalid integer value for " + label)
    text = str(value).strip()
    if not re.fullmatch(r"[0-9]+", text):
        raise ValueError("Invalid integer value for " + label)
    number = int(text)
    if not minimum <= number <= maximum:
        raise ValueError("Value out of range for " + label)
    return number


def base_url_value(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Missing URL for " + label)
    value = value.strip()
    parsed = urllib.parse.urlsplit(value)
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname
            or parsed.username or parsed.password or parsed.query or parsed.fragment
            or "@" in parsed.netloc or parsed.path not in {"", "/"}):
        raise ValueError("Invalid SkyWalking OAP URL for " + label)
    if not HOST_PATTERN.fullmatch(parsed.hostname):
        raise ValueError("Invalid host in " + label)
    try:
        port = parsed.port
    except ValueError:
        raise ValueError("Invalid port in " + label)
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("Invalid port in " + label)
    netloc = parsed.hostname
    if port is not None:
        netloc = netloc + ":" + str(port)
    return parsed.scheme + "://" + netloc


def https_url_value(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Missing HTTPS URL for " + label)
    value = value.strip()
    parsed = urllib.parse.urlsplit(value)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username
            or parsed.password or parsed.fragment or "@" in parsed.netloc):
        raise ValueError("Invalid HTTPS URL for " + label)
    if not HOST_PATTERN.fullmatch(parsed.hostname):
        raise ValueError("Invalid host in " + label)
    try:
        port = parsed.port
    except ValueError:
        raise ValueError("Invalid port in " + label)
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("Invalid port in " + label)
    return value


def hash_value(value):
    if not isinstance(value, str) or len(value) > 512 or not HASH_PATTERN.fullmatch(value):
        raise ValueError("SkyWalking UI admin password hash must be an Argon2id hash")
    return value


def username_value(value):
    if not isinstance(value, str) or not USERNAME_PATTERN.fullmatch(value):
        raise ValueError("Invalid SkyWalking UI admin username")
    return value


def settings(parameters, require_auth=True, local=True):
    raw_ui_host = parameters.get("ui_host")
    if not raw_ui_host:
        raise ValueError("Missing SkyWalking UI host assignment")
    ui_host = host_value(raw_ui_host)
    server_host = host_value(parameters.get("server_host"))
    hostname = host_value(parameters.get("hostname"))
    if local and hostname != ui_host:
        raise ValueError("SkyWalking UI operations must execute on the assigned SKYWALKING_UI host")
    ui_port = port_value(parameters.get("ui_port"))
    rest_port = port_value(parameters.get("rest_port"))
    grpc_port = port_value(parameters.get("grpc_port"))
    if ui_port in {rest_port, grpc_port, OAP_ADMIN_PORT, OAP_ADMIN_GRPC_PORT}:
        raise ValueError("SkyWalking UI port must not conflict with OAP ports")

    query_value = parameters.get("ui_oap_query_url") or ""
    if query_value:
        oap_query_url = base_url_value(query_value, "ui_oap_query_url")
    else:
        oap_query_url = "http://%s:%d" % (server_host, rest_port)
    admin_value = parameters.get("ui_oap_admin_url") or ""
    if admin_value:
        oap_admin_url = base_url_value(admin_value, "ui_oap_admin_url")
    else:
        oap_admin_url = "http://%s:%d" % (server_host, OAP_ADMIN_PORT)

    templates_mode = parameters.get("ui_templates_mode") or "live"
    if templates_mode not in {"live", "readonly"}:
        raise ValueError("SkyWalking UI templates mode must be live or readonly")
    ttl = integer_value(parameters.get("ui_session_ttl_minutes"), 1, 10080,
                        "ui_session_ttl_minutes", default=60)
    cookie_secure = boolean_value(parameters.get("ui_cookie_secure"), default=False)
    admin_username = username_value(parameters.get("ui_admin_username") or "admin")
    raw_hash = parameters.get("ui_admin_password_hash") or ""
    if not isinstance(raw_hash, str):
        raise ValueError("SkyWalking UI admin password hash must be an Argon2id hash")
    password_hash = raw_hash.strip()
    if password_hash:
        password_hash = hash_value(password_hash)
    elif require_auth:
        raise ValueError("SkyWalking UI admin password hash is required before configure, start or check")

    ui_source = parameters.get("ui_source_url") or ""
    if ui_source:
        ui_source = https_url_value(ui_source, "ui_source_url")
    else:
        ui_source = SOURCE_URL
    node_source = parameters.get("ui_node_source_url") or ""
    if node_source:
        node_source = https_url_value(node_source, "ui_node_source_url")
    else:
        node_source = NODE_SOURCE_URL

    return {
        "ui_host": ui_host,
        "server_host": server_host,
        "hostname": hostname,
        "ui_port": ui_port,
        "rest_port": rest_port,
        "grpc_port": grpc_port,
        "oap_query_url": oap_query_url,
        "oap_admin_url": oap_admin_url,
        "templates_mode": templates_mode,
        "session_ttl_minutes": ttl,
        "cookie_secure": cookie_secure,
        "admin_username": admin_username,
        "admin_password_hash": password_hash,
        "ui_source_url": ui_source,
        "node_source_url": node_source,
    }


def build_configuration(current):
    if not current["admin_password_hash"]:
        raise ValueError("SkyWalking UI admin password hash is required to render horizon.yaml")
    config = {
        "server": {"host": "0.0.0.0", "port": current["ui_port"]},
        "templates": {"mode": current["templates_mode"]},
        "oap": {
            "queryUrl": current["oap_query_url"],
            "adminUrl": current["oap_admin_url"],
            "zipkinUrl": "http://%s:%d/zipkin" % (current["server_host"], OAP_ZIPKIN_PORT),
            "traceql": {"url": "http://%s:%d" % (current["server_host"], OAP_TRACEQL_PORT)},
        },
        "auth": {
            "backend": "local",
            "local": {"users": [{
                "username": current["admin_username"],
                "passwordHash": current["admin_password_hash"],
                "roles": ["admin"],
            }]},
        },
        "session": {
            "ttlMinutes": current["session_ttl_minutes"],
            "cookieSecure": current["cookie_secure"],
        },
    }
    config_text = json.dumps(config, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
    config_sha = hashlib.sha256(config_text.encode("utf-8")).hexdigest()
    runtime = {
        "schema_version": 1,
        "version": VERSION,
        "component": "SKYWALKING_UI",
        "ui_home": str(UI_HOME),
        "node_home": str(NODE_HOME),
        "node_version": NODE_VERSION,
        "host": current["ui_host"],
        "server_host": current["server_host"],
        "port": current["ui_port"],
        "oap_query_url": current["oap_query_url"],
        "oap_admin_url": current["oap_admin_url"],
        "templates_mode": current["templates_mode"],
        "session_ttl_minutes": current["session_ttl_minutes"],
        "cookie_secure": current["cookie_secure"],
        "auth_backend": "local",
        "admin_username": current["admin_username"],
        "admin_configured": True,
        "config_path": str(CONFIG),
        "config_sha256": config_sha,
    }
    return config_text, runtime


def runtime_configuration(parameters, require_auth=True, local=True):
    current = settings(parameters, require_auth=require_auth, local=local)
    config_text, runtime = build_configuration(current)
    return current, config_text, runtime


def configuration_applied():
    try:
        marker = json.loads(MARKER.read_text(encoding="utf-8"))
        runtime_digest = hashlib.sha256(RUNTIME.read_bytes()).hexdigest()
    except (OSError, ValueError):
        return False
    return (isinstance(marker, dict)
            and set(marker) == {"schema_version", "runtime_sha256"}
            and type(marker.get("schema_version")) is int and marker["schema_version"] == 1
            and marker.get("runtime_sha256") == runtime_digest)


def write_marker():
    atomic_json(MARKER, {"schema_version": 1,
                         "runtime_sha256": hashlib.sha256(RUNTIME.read_bytes()).hexdigest()})


def node_environment():
    ignored = {"NODE_OPTIONS", "NODE_PATH", "PYTHONPATH", "PYTHONHOME", "LD_PRELOAD"}
    return {key: value for key, value in os.environ.items() if key not in ignored}


def node_runtime_version(binary):
    try:
        completed = subprocess.run([str(binary), "--version"], stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, timeout=30, check=False,
                                   universal_newlines=True, env=node_environment())
    except (OSError, subprocess.SubprocessError):
        raise ValueError("SkyWalking UI Node runtime version command failed")
    if completed.returncode != 0:
        raise ValueError("SkyWalking UI Node runtime version command failed")
    return (completed.stdout or "").strip()


def installed_software():
    node = verify_install(NODE_HOME, NODE_BINARY_NAME, NODE_VERSION, NODE_SHA512, NODE_REQUIRED)
    ui = verify_install(UI_HOME, UI_BINARY_NAME, VERSION, SOURCE_SHA512, REQUIRED)
    if not os.access(str(NODE_BINARY), os.X_OK):
        raise ValueError("Installed SkyWalking UI Node binary is not executable")
    try:
        package = json.loads((UI_HOME / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("Installed SkyWalking UI package metadata is unreadable")
    if (not isinstance(package, dict) or package.get("version") != VERSION
            or package.get("name") != UI_PACKAGE_NAME):
        raise ValueError("Installed SkyWalking UI package identity differs")
    node_version = node_runtime_version(NODE_BINARY)
    if node_version != "v" + NODE_VERSION:
        raise ValueError("Installed Node runtime version differs")
    return {"node": node, "ui": ui, "node_version": node_version, "ui_version": VERSION}


def port_open(host, port, timeout=2):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _http_get(url, timeout, label, accept="application/json", max_bytes=MAX_RESPONSE):
    request = urllib.request.Request(url, headers={"Accept": accept})
    opener = urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            payload = response.read() if max_bytes is None else response.read(max_bytes + 1)
            status = response.status
    except urllib.error.HTTPError as error:
        raise ConfigurationError("%s returned HTTP %d" % (label, error.code))
    except (urllib.error.URLError, OSError):
        raise ConfigurationError("%s is not reachable" % label)
    if status != 200 or (max_bytes is not None and len(payload) > max_bytes):
        raise ConfigurationError("%s returned an invalid response" % label)
    return payload, status


def ui_health(host, port, timeout=10):
    url = "http://%s:%d/api/health" % (host, port)
    label = "SkyWalking UI health on %s:%d" % (host, port)
    payload, status = _http_get(url, timeout, label)
    try:
        value = json.loads(payload.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise ConfigurationError(label + " returned invalid JSON")
    if not isinstance(value, dict) or value.get("status") != "ok":
        raise ConfigurationError(label + " reports unhealthy")
    result = {"status": status, "url": url}
    if isinstance(value.get("version"), str):
        result["version"] = value["version"]
    return result


def oap_query_health(current, timeout=10):
    url = current["oap_query_url"].rstrip("/") + "/healthcheck"
    _http_get(url, timeout, "SkyWalking OAP query health")
    return {"status": 200, "url": url}


def oap_admin_health(current, timeout=10):
    url = current["oap_admin_url"].rstrip("/") + "/ui-management/templates"
    # Live mode seeds the OAP template store; this endpoint can legitimately
    # return a payload larger than the 1 MiB cap used for small health probes.
    _http_get(url, timeout, "SkyWalking OAP admin template API", max_bytes=None)
    return {"status": 200, "url": url}


def check_oap_endpoints(current):
    result = {"query": oap_query_health(current)}
    if current["templates_mode"] == "live":
        result["admin"] = oap_admin_health(current)
    return result


def wait_oap_ready(current, seconds=300):
    deadline = time.monotonic() + seconds
    last_error = None
    while time.monotonic() <= deadline:
        try:
            oap_query_health(current)
            if current["templates_mode"] == "live":
                oap_admin_health(current)
            return True
        except Exception as error:
            last_error = error
        time.sleep(0.5)
    details = {"stage": "oap", "host": current["server_host"],
               "configuration_error": "SkyWalking OAP did not become ready for the UI on %s"
                                      % current["server_host"]}
    if last_error is not None:
        details["error_type"] = type(last_error).__name__
        details["configuration_error"] = safe_message(
            "SkyWalking OAP did not become ready for the UI on " + current["server_host"], last_error)
    raise CheckFailure(details)


def wait_ready(current, seconds=180):
    deadline = time.monotonic() + seconds
    last_unit = None
    last_error = None
    while time.monotonic() <= deadline:
        if configuration_applied():
            try:
                state = unit_observation(UNIT, None)
                last_unit = state
                if state.get("active_state") == "active":
                    ui_health(current["ui_host"], current["ui_port"])
                    return True
            except Exception as error:
                last_error = error
        time.sleep(0.5)
    details = {"stage": "start", "host": current["ui_host"], "port": current["ui_port"],
               "configuration_error": "SkyWalking UI did not become ready after start on %s"
                                      % current["ui_host"]}
    if last_unit is not None:
        details["systemd"] = last_unit
    if last_error is not None:
        details["error_type"] = type(last_error).__name__
        details["configuration_error"] = safe_message(
            "SkyWalking UI did not become ready after start on " + current["ui_host"], last_error)
    raise CheckFailure(details)


def install(parameters):
    current = settings(parameters, require_auth=False, local=True)
    require_x86_64()
    node = install_archive(NODE_BINARY_NAME, NODE_VERSION, current["node_source_url"],
                           NODE_SHA512, NODE_ARCHIVE_PREFIX, NODE_REQUIRED,
                           maximum_archive=NODE_ARCHIVE_LIMIT,
                           maximum_expanded=NODE_EXPANDED_LIMIT)
    ui = install_ui_archive(UI_BINARY_NAME, VERSION, current["ui_source_url"],
                            SOURCE_SHA512, ARCHIVE_PREFIX, REQUIRED,
                            maximum_archive=ARCHIVE_LIMIT,
                            maximum_expanded=EXPANDED_LIMIT)
    installed = installed_software()
    return {"node": node, "ui": ui, "node_version": installed["node_version"],
            "ui_version": installed["ui_version"]}


def configure(parameters):
    current, config_text, runtime = runtime_configuration(parameters, require_auth=True, local=True)
    installed = installed_software()
    directory(CONF, USER, 0o750)
    directory(STATE, USER, 0o750)
    owned_file(CONFIG, config_text, USER, 0o600)
    owned_file(RUNTIME, json.dumps(runtime, sort_keys=True), USER, 0o600)
    environment = {"HORIZON_CONFIG": str(CONFIG), "NODE_ENV": "production"}
    unit(UNIT, USER, NODE_BINARY, environment, UI_HOME, str(UI_HOME / "server.js"))
    reload_units()
    return {"ui": {
        "host": current["ui_host"],
        "port": current["ui_port"],
        "version": installed["ui_version"],
        "node_version": installed["node_version"],
        "oap_query_url": current["oap_query_url"],
        "oap_admin_url": current["oap_admin_url"],
        "templates_mode": current["templates_mode"],
        "session_ttl_minutes": current["session_ttl_minutes"],
        "cookie_secure": current["cookie_secure"],
        "auth_backend": "local",
        "admin_username": current["admin_username"],
        "admin_configured": True,
        "configuration_applied": configuration_applied(),
        "config_sha256": runtime["config_sha256"],
    }}


def local_verification(parameters):
    current, config_text, runtime = runtime_configuration(parameters, require_auth=True, local=True)
    host = current["ui_host"]
    try:
        installed = installed_software()
    except Exception as error:
        raise CheckFailure({"stage": "software", "host": host, "error_type": type(error).__name__,
                            "configuration_error": safe_message(
                                "SkyWalking UI software verification failed on " + host, error)})
    expected_runtime = json.dumps(runtime, sort_keys=True).encode("utf-8")
    try:
        current_runtime = RUNTIME.read_bytes()
    except OSError:
        raise CheckFailure({"stage": "configuration", "host": host,
                            "configuration_error": "SkyWalking UI runtime configuration is not installed on " + host})
    if current_runtime != expected_runtime:
        raise CheckFailure({"stage": "configuration", "host": host,
                            "configuration_error": "SkyWalking UI saved configuration has not been applied on " + host})
    try:
        current_config = CONFIG.read_bytes()
    except OSError:
        raise CheckFailure({"stage": "configuration", "host": host,
                            "configuration_error": "SkyWalking UI horizon.yaml is not installed on " + host})
    if current_config != config_text.encode("utf-8"):
        raise CheckFailure({"stage": "configuration", "host": host,
                            "configuration_error": "SkyWalking UI saved horizon.yaml differs on " + host})
    if not configuration_applied():
        raise CheckFailure({"stage": "configuration", "host": host,
                            "configuration_error": "SkyWalking UI has not loaded the saved configuration on "
                                                  + host + "; restart the service"})
    try:
        state = unit_observation(UNIT, None)
    except Exception as error:
        raise CheckFailure({"stage": "systemd", "host": host, "error_type": type(error).__name__,
                            "configuration_error": "Systemd could not report the SkyWalking UI unit on " + host})
    if state.get("active_state") != "active":
        raise CheckFailure({"stage": "systemd", "host": host, "systemd": state,
                            "configuration_error": "SkyWalking UI unit is not active on " + host})
    try:
        health_result = ui_health(host, current["ui_port"], 10)
    except Exception as error:
        raise CheckFailure({"stage": "health", "host": host, "port": current["ui_port"],
                            "error_type": type(error).__name__,
                            "configuration_error": safe_message(
                                "SkyWalking UI health verification failed on " + host, error)})
    result = {
        "host": host,
        "port": current["ui_port"],
        "version": installed["ui_version"],
        "node_version": installed["node_version"],
        "systemd": state,
        "configuration_applied": True,
        "health": health_result,
        "templates_mode": current["templates_mode"],
        "oap_query_url": current["oap_query_url"],
        "oap_admin_url": current["oap_admin_url"],
    }
    return result, installed


def check_local(parameters):
    result, _installed = local_verification(parameters)
    return result


def version_check(parameters):
    result, installed = local_verification(parameters)
    return {"software": installed["ui"], "node": installed["node"],
            "node_version": installed["node_version"], "systemd": result["systemd"],
            "health": result["health"], "configuration_applied": True}


def check_remote(parameters, current=None):
    if current is None:
        current = settings(parameters, require_auth=True, local=False)
    return {"host": current["ui_host"], "port": current["ui_port"], "remote": True,
            "health": ui_health(current["ui_host"], current["ui_port"], 10)}


def wait_port_free(current, seconds=10):
    deadline = time.monotonic() + seconds
    while time.monotonic() <= deadline:
        if not port_open(current["ui_host"], current["ui_port"], 2):
            return True
        time.sleep(0.2)
    raise CheckFailure({"stage": "port", "host": current["ui_host"], "port": current["ui_port"],
                        "configuration_error": "SkyWalking UI port %d is still in use on %s after stopping the managed unit"
                                               % (current["ui_port"], current["ui_host"])})


def start(parameters):
    current = settings(parameters, require_auth=True, local=True)
    installed_software()
    wait_oap_ready(current, 300)
    observed = unit_observation(UNIT, None)
    if observed["active_state"] == "active":
        if configuration_applied():
            try:
                ui_health(current["ui_host"], current["ui_port"], 10)
                return {"systemd": observed, "configuration_applied": True,
                        "port": current["ui_port"], "oap_ready": True}
            except Exception:
                pass
        unit_observation(UNIT, "stop")
        wait_port_free(current, 10)
    else:
        if observed["active_state"] not in {"inactive", "failed"}:
            unit_observation(UNIT, "stop")
            wait_port_free(current, 10)
        if port_open(current["ui_host"], current["ui_port"], 2):
            raise CheckFailure({"stage": "port", "host": current["ui_host"], "port": current["ui_port"],
                                "configuration_error": "SkyWalking UI port %d is already in use on %s by a process not managed by Ambari"
                                                       % (current["ui_port"], current["ui_host"])})
    write_marker()
    started = unit_observation(UNIT, "start")
    wait_ready(current, 180)
    return {"systemd": started, "configuration_applied": True,
            "port": current["ui_port"], "oap_ready": True}


def stop(parameters):
    settings(parameters, require_auth=False, local=True)
    observed = unit_observation(UNIT, None)
    if observed["active_state"] in {"inactive", "failed"}:
        return {"systemd": observed, "already_stopped": True}
    return {"systemd": unit_observation(UNIT, "stop")}


def execute(request):
    parameters = request["parameters"]
    action = request["action"]
    if parameters.get("component") != "ui":
        raise ValueError("Unsupported SkyWalking UI component")
    if action == "install":
        return install(parameters)
    if action == "version":
        return version_check(parameters)
    if action == "configure":
        return {"configuration": configure(parameters)}
    if action == "check":
        return {"ui": check_local(parameters)}
    if action == "status":
        settings(parameters, require_auth=False, local=True)
        state = unit_observation(UNIT, None)
        if state["active_state"] != "active":
            raise RuntimeError("SkyWalking UI is not active")
        return {"systemd": state, "configuration_applied": configuration_applied()}
    if action == "start":
        return start(parameters)
    if action == "stop":
        return stop(parameters)
    raise ValueError("Unsupported SkyWalking UI action")

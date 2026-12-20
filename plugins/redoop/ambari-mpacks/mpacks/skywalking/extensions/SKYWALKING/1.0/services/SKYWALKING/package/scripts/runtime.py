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
import urllib.request
from pathlib import Path

from content_formats import parse_environment
from managed_runtime import (directory, host_value, no_links, owned_file, port_value,
                             reload_units, result, unit)
from native_config import ConfigurationError, jvm_options, section
from observations import atomic_json, unit_observation, validate_request
from skywalking_archive import install_archive, require_x86_64
from skywalking_errors import CheckFailure
from verified_archive import verify_install
import ui_runtime

VERSION = "11.1.0"
SOURCE_URL = "https://downloads.apache.org/skywalking/11.1.0/apache-skywalking-apm-11.1.0-bin.tar.gz"
SOURCE_SHA512 = "1ba4de809d9a4c6c0ed71cbf89e6773d4fce07c3829e3a5d7c83158839ea91be1d7d6cb9d4ad436907287870dd14c0d60ec8f48089dbba2560a336cfe20e2439"
ARCHIVE_PREFIX = "apache-skywalking-apm-bin"
REQUIRED = [
    "bin/oapService.sh",
    "config/application.yml",
    "config/log4j2.xml",
    "oap-libs/server-starter-11.1.0.jar",
]
ARCHIVE_LIMIT = 1024 ** 3
EXPANDED_LIMIT = 4 * 1024 ** 3

HOME = Path("/opt/ambari-mpacks/skywalking") / VERSION
CONF = Path("/etc/skywalking/ambari")
DATA_ROOT = Path("/var/lib/skywalking")
LOGS = Path("/var/log/skywalking")
RUNTIME = CONF / "runtime.json"
MARKER = CONF / "started.json"
SECRETS = CONF / "es-secrets.properties"
UNIT = "ambari-skywalking-oap.service"
JVM_ROOT = Path("/usr/lib/jvm")
SUPPORTED_JDK = {11, 17, 21, 25}
RESERVED_ENV = {
    "JAVA_HOME", "JAVA_OPTS", "OAP_LOG_DIR", "OAP_HOME",
    "SW_STORAGE", "SW_STORAGE_ES_CLUSTER_NODES", "SW_STORAGE_ES_HTTP_PROTOCOL",
    "SW_NAMESPACE", "SW_ES_USER", "SW_ES_PASSWORD", "SW_ES_SECRETS_MANAGEMENT_FILE",
    "SW_CORE_REST_HOST", "SW_CORE_REST_PORT", "SW_CORE_GRPC_HOST", "SW_CORE_GRPC_PORT",
    "SW_CLUSTER",
}


def managed_path(value, base):
    if (not isinstance(value, str) or not re.fullmatch(r"/[A-Za-z0-9_./-]+", value)
            or ".." in Path(value).parts or not (value == base or value.startswith(base + "/"))):
        raise ValueError("Invalid managed SkyWalking path")
    return Path(value)


def heap_value(value, label):
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,5}[mMgG]", value):
        raise ValueError("Invalid SkyWalking " + label)
    return value


def java_home_value(value):
    if value in (None, ""):
        return None
    if not isinstance(value, str) or ".." in Path(value).parts:
        raise ValueError("Invalid SkyWalking JDK path")
    path = Path(value)
    if not str(path).startswith(str(JVM_ROOT) + "/") or not re.fullmatch(r"/[A-Za-z0-9_./-]+", str(path)):
        raise ValueError("SkyWalking JDK path must be a directory under /usr/lib/jvm")
    return path


def settings(parameters):
    role = parameters.get("component")
    if role not in {"server", "check"}:
        raise ValueError("Unknown SkyWalking component")
    host = host_value(parameters.get("server_host"))
    assigned = host_value(parameters.get("hostname"))
    if role == "server" and assigned != host:
        raise ValueError("SkyWalking operations must execute on the assigned SKYWALKING_SERVER host")
    rest_port = port_value(parameters.get("rest_port"))
    grpc_port = port_value(parameters.get("grpc_port"))
    if rest_port == grpc_port:
        raise ValueError("SkyWalking REST and gRPC ports must differ")
    storage_host = host_value(parameters.get("storage_host"))
    storage_port = port_value(parameters.get("storage_port"))
    protocol = parameters.get("storage_protocol")
    if protocol not in {"http", "https"}:
        raise ValueError("Invalid SkyWalking storage protocol")
    namespace = parameters.get("storage_namespace")
    if not isinstance(namespace, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", namespace):
        raise ValueError("Invalid SkyWalking storage namespace")
    user = parameters.get("storage_user") or ""
    password = parameters.get("storage_password") or ""
    for value, label in ((user, "storage user"), (password, "storage password")):
        if not isinstance(value, str) or "\r" in value or "\n" in value or "\x00" in value:
            raise ValueError("Invalid SkyWalking " + label)
    if bool(user) != bool(password):
        raise ValueError("SkyWalking storage user and password must be set together")
    truststore_path = parameters.get("storage_truststore_path") or ""
    truststore_password = parameters.get("storage_truststore_password") or ""
    for value, label in ((truststore_path, "storage truststore path"),
                         (truststore_password, "storage truststore password")):
        if not isinstance(value, str) or "\r" in value or "\n" in value or "\x00" in value:
            raise ValueError("Invalid SkyWalking " + label)
    if bool(truststore_path) != bool(truststore_password):
        raise ValueError("SkyWalking storage truststore path and password must be set together")
    if truststore_path:
        truststore_path = str(managed_path(truststore_path, "/etc/skywalking/ambari"))
    return {
        "role": role,
        "host": host,
        "rest_port": rest_port,
        "grpc_port": grpc_port,
        "storage_host": storage_host,
        "storage_port": storage_port,
        "storage_protocol": protocol,
        "storage_namespace": namespace,
        "storage_user": user,
        "storage_password": password,
        "truststore_path": truststore_path,
        "truststore_password": truststore_password,
        "data": managed_path(parameters.get("data_directory"), "/var/lib/skywalking"),
        "logs": managed_path(parameters.get("log_directory"), "/var/log/skywalking"),
        "heap": heap_value(parameters.get("heap_size"), "heap size"),
        "metaspace": heap_value(parameters.get("metaspace_size"), "metaspace size"),
        "java_home": java_home_value(parameters.get("java_home")),
    }


def java_environment():
    ignored = {
        "CLASSPATH", "PYTHONPATH", "PYTHONHOME", "JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS",
        "JDK_JAVA_OPTIONS", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
        "http_proxy", "https_proxy", "all_proxy", "no_proxy",
    }
    return {key: value for key, value in os.environ.items() if key not in ignored}


def java_version_parts(text):
    first = next((line for line in text.splitlines() if line.strip()), "")
    match = re.search(r'version "([^"]+)"', first)
    if not match:
        raise ValueError("Unrecognized Java version output")
    version = match.group(1)
    if version.startswith("1."):
        fields = version.split(".")
        if len(fields) < 2 or not fields[1].isdigit():
            raise ValueError("Unrecognized Java version output")
        major = int(fields[1])
    else:
        lead = re.match(r"(\d+)", version)
        if not lead:
            raise ValueError("Unrecognized Java version output")
        major = int(lead.group(1))
    return version, major


def java_version(binary):
    completed = subprocess.run([str(binary), "-version"], stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, timeout=30, check=False,
                               universal_newlines=True, env=java_environment())
    if completed.returncode != 0:
        raise ValueError("SkyWalking JDK version command failed")
    return java_version_parts(completed.stdout or "")


def jdk_info(java_home=None):
    if java_home is not None:
        candidates = [Path(java_home)]
    else:
        try:
            candidates = sorted((path for path in JVM_ROOT.iterdir() if (path / "bin" / "java").is_file()),
                                key=lambda path: (0 if "17" in path.name else 1, path.name))
        except OSError:
            candidates = []
    for path in candidates:
        binary = path / "bin" / "java"
        if not binary.is_file():
            continue
        try:
            version, major = java_version(binary)
        except (OSError, subprocess.SubprocessError, ValueError):
            continue
        if major in SUPPORTED_JDK:
            return {"java_home": str(Path(path)), "java_binary": str(binary),
                    "version": version, "major": major}
    raise ValueError("SkyWalking 11.1.0 requires JDK 11, 17, 21 or 25")


def extra_environment(parameters):
    values = section(parameters, "skywalking-oap-env")
    if "content" in values:
        if set(values) - {"content"}:
            raise ConfigurationError("This configuration type accepts only content: skywalking-oap-env")
        source = values["content"]
        if not isinstance(source, str):
            raise ConfigurationError("Invalid SkyWalking environment content")
        try:
            values = parse_environment(source)
        except Exception:
            raise ConfigurationError("Invalid native environment content: skywalking-oap-env")
    result = {}
    for key, value in values.items():
        if not isinstance(key, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]*", key):
            raise ConfigurationError("Invalid environment variable name in skywalking-oap-env")
        if key in RESERVED_ENV:
            raise ConfigurationError("Property is managed by the basic settings: skywalking-oap-env/" + key)
        if not isinstance(value, str) or "\x00" in value or "\r" in value or "\n" in value:
            raise ConfigurationError("Invalid environment value in skywalking-oap-env: " + key)
        result[key] = value
    return result


def storage_secrets(current):
    if not current["storage_user"] and not current["truststore_path"]:
        return None
    lines = ["# Managed by the Ambari SkyWalking service definition."]
    if current["storage_user"]:
        lines.extend(["user=" + current["storage_user"],
                      "password=" + current["storage_password"]])
    if current["truststore_path"]:
        lines.append("trustStorePass=" + current["truststore_password"])
    return "\n".join(lines) + "\n"


def environment_map(parameters, current, jdk):
    extras = extra_environment(parameters)
    jvm = jvm_options(parameters, "skywalking-jvm", "")
    options = ["-Xms" + current["heap"], "-Xmx" + current["heap"],
               "-XX:MaxMetaspaceSize=" + current["metaspace"]] + jvm
    environment = {
        "JAVA_HOME": jdk["java_home"],
        "JAVA_OPTS": " ".join(options),
        "OAP_LOG_DIR": str(current["logs"]),
        "SW_CLUSTER": "standalone",
        "SW_CORE_GRPC_HOST": "0.0.0.0",
        "SW_CORE_GRPC_PORT": str(current["grpc_port"]),
        "SW_CORE_REST_HOST": "0.0.0.0",
        "SW_CORE_REST_PORT": str(current["rest_port"]),
        "SW_NAMESPACE": current["storage_namespace"],
        "SW_STORAGE": "elasticsearch",
        "SW_STORAGE_ES_CLUSTER_NODES": "%s:%d" % (current["storage_host"], current["storage_port"]),
        "SW_STORAGE_ES_HTTP_PROTOCOL": current["storage_protocol"],
    }
    if current["storage_user"] or current["truststore_path"]:
        environment["SW_ES_SECRETS_MANAGEMENT_FILE"] = str(SECRETS)
    if current["truststore_path"]:
        environment["SW_STORAGE_ES_SSL_JKS_PATH"] = current["truststore_path"]
    environment.update(extras)
    return environment


def runtime_configuration(parameters):
    current = settings(parameters)
    jdk = jdk_info(current["java_home"])
    environment = environment_map(parameters, current, jdk)
    material = {
        "schema_version": 1,
        "version": VERSION,
        "host": current["host"],
        "rest_port": current["rest_port"],
        "grpc_port": current["grpc_port"],
        "storage": {
            "host": current["storage_host"],
            "port": current["storage_port"],
            "protocol": current["storage_protocol"],
            "namespace": current["storage_namespace"],
            "authenticated": bool(current["storage_user"]),
            "truststore": current["truststore_path"],
        },
        "java_home": jdk["java_home"],
        "heap_size": current["heap"],
        "metaspace_size": current["metaspace"],
        "data_directory": str(current["data"]),
        "log_directory": str(current["logs"]),
        "environment": environment,
    }
    encoded = json.dumps(material, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    runtime = {
        "schema_version": 1,
        "version": VERSION,
        "server_home": str(HOME),
        "host": current["host"],
        "rest_port": current["rest_port"],
        "grpc_port": current["grpc_port"],
        "storage_host": current["storage_host"],
        "storage_port": current["storage_port"],
        "storage_protocol": current["storage_protocol"],
        "storage_namespace": current["storage_namespace"],
        "storage_authenticated": bool(current["storage_user"]),
        "storage_truststore": current["truststore_path"],
        "java_home": jdk["java_home"],
        "heap_size": current["heap"],
        "metaspace_size": current["metaspace"],
        "data_directory": str(current["data"]),
        "log_directory": str(current["logs"]),
        "environment_sha256": hashlib.sha256(
            json.dumps(environment, sort_keys=True).encode("utf-8")).hexdigest(),
        "configuration_sha256": digest,
    }
    return current, jdk, runtime, environment, storage_secrets(current)


def installed():
    software = verify_install(HOME, "skywalking", VERSION, SOURCE_SHA512, REQUIRED)
    launch = HOME / "bin" / "oapService.sh"
    no_links(launch)
    if not os.access(str(launch), os.X_OK):
        raise ValueError("Installed SkyWalking launch script is not executable")
    return software


def install(parameters):
    current = settings(parameters)
    if current["role"] != "server":
        raise ValueError("Only the SKYWALKING_SERVER can install the software")
    source = parameters.get("source_url")
    if source not in (None, "") and (not isinstance(source, str) or not source.startswith("https://")):
        raise ValueError("SkyWalking optional mirror URL must use HTTPS")
    require_x86_64()
    jdk = jdk_info(current["java_home"])
    distribution = install_archive(
        "skywalking", VERSION, source or SOURCE_URL, SOURCE_SHA512, ARCHIVE_PREFIX, REQUIRED,
        maximum_archive=ARCHIVE_LIMIT, maximum_expanded=EXPANDED_LIMIT)
    return {"software": installed(), "jdk": jdk, "distribution": distribution}


def configure(parameters):
    current, jdk, runtime, environment, secrets = runtime_configuration(parameters)
    if current["role"] != "server":
        raise ValueError("Only the SKYWALKING_SERVER can configure the service")
    software = installed()
    for path in (DATA_ROOT, current["data"], current["logs"], CONF):
        directory(path, "skywalking")
    if secrets is not None:
        owned_file(SECRETS, secrets, "skywalking", 0o600)
    else:
        no_links(SECRETS)
        if SECRETS.exists():
            SECRETS.unlink()
    runtime_text = json.dumps(runtime, sort_keys=True)
    owned_file(RUNTIME, runtime_text, "skywalking", 0o600)
    unit(UNIT, "skywalking", HOME / "bin" / "oapService.sh", environment, DATA_ROOT)
    reload_units()
    return {
        "server": current["host"],
        "rest_port": current["rest_port"],
        "grpc_port": current["grpc_port"],
        "version": software["version"],
        "jdk_version": jdk["version"],
        "storage": "%s://%s:%d" % (current["storage_protocol"], current["storage_host"],
                                  current["storage_port"]),
        "storage_namespace": current["storage_namespace"],
        "storage_authenticated": bool(current["storage_user"]),
        "data_directory": str(current["data"]),
        "log_directory": str(current["logs"]),
        "configuration_sha256": runtime["configuration_sha256"],
        "environment_sha256": runtime["environment_sha256"],
        "configuration_applied": configuration_applied(),
    }


def write_marker():
    atomic_json(MARKER, {"schema_version": 1,
                         "runtime_sha256": hashlib.sha256(RUNTIME.read_bytes()).hexdigest()})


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


def port_open(host, port, timeout=2):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def health(host, port, timeout=10):
    url = "http://%s:%d/healthcheck" % (host, port)
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    opener = urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            payload = response.read(1024 * 1024 + 1)
            status = response.status
    except urllib.error.HTTPError as error:
        if error.code == 503:
            raise ConfigurationError("SkyWalking OAP health check reports unhealthy on %s:%d" % (host, port))
        if error.code == 404:
            raise ConfigurationError("SkyWalking OAP health check endpoint is not enabled on %s:%d" % (host, port))
        raise ConfigurationError("SkyWalking OAP health check returned HTTP %d on %s:%d"
                                 % (error.code, host, port))
    if status != 200 or len(payload) > 1024 * 1024:
        raise ConfigurationError("Invalid SkyWalking OAP health response on %s:%d" % (host, port))
    return {"status": status, "url": url}


def wait_ready(host, rest_port, grpc_port, seconds=300):
    deadline = time.monotonic() + seconds
    last_unit = None
    last_error = None
    while time.monotonic() <= deadline:
        if configuration_applied():
            try:
                state = unit_observation(UNIT, None)
                last_unit = state
                if state.get("active_state") == "active":
                    health(host, rest_port)
                    if port_open(host, grpc_port):
                        return True
            except Exception as error:
                last_error = error
        time.sleep(0.5)
    details = {"stage": "start", "host": host, "rest_port": rest_port, "grpc_port": grpc_port,
               "configuration_error": "SkyWalking OAP did not become ready after start on %s" % host}
    if last_unit is not None:
        details["systemd"] = last_unit
    if last_error is not None:
        details["error_type"] = type(last_error).__name__
        if isinstance(last_error, ConfigurationError):
            details["configuration_error"] = str(last_error)
    raise CheckFailure(details)


def safe_message(prefix, error):
    text = str(error).strip()
    return (prefix + ": " + text)[:512] if text else prefix


def check_oap_local(parameters):
    current = settings(parameters)
    if current["role"] != "check":
        raise ValueError("Only the SkyWalking service check can verify the service")
    host, rest_port, grpc_port = current["host"], current["rest_port"], current["grpc_port"]
    try:
        software = installed()
    except Exception as error:
        raise CheckFailure({"stage": "software", "host": host, "error_type": type(error).__name__,
                            "configuration_error": safe_message("SkyWalking software verification failed on " + host, error)})
    try:
        ignored, jdk, expected, ignored_env, expected_secrets = runtime_configuration(parameters)
    except Exception as error:
        raise CheckFailure({"stage": "configuration", "host": host, "error_type": type(error).__name__,
                            "configuration_error": safe_message("SkyWalking configuration verification failed on " + host, error)})
    try:
        current_runtime = RUNTIME.read_bytes()
    except OSError:
        raise CheckFailure({"stage": "configuration", "host": host,
                            "configuration_error": "SkyWalking runtime configuration is not installed on " + host})
    if current_runtime != json.dumps(expected, sort_keys=True).encode("utf-8"):
        raise CheckFailure({"stage": "configuration", "host": host,
                            "configuration_error": "SkyWalking saved configuration has not been applied on " + host})
    try:
        no_links(SECRETS)
        current_secrets = SECRETS.read_text(encoding="utf-8") if SECRETS.exists() else None
    except OSError:
        raise CheckFailure({"stage": "configuration", "host": host,
                            "configuration_error": "SkyWalking storage credentials are unreadable on " + host})
    if current_secrets != expected_secrets:
        raise CheckFailure({"stage": "configuration", "host": host,
                            "configuration_error": "SkyWalking saved storage credentials have not been applied on " + host})
    if not configuration_applied():
        raise CheckFailure({"stage": "configuration", "host": host,
                            "configuration_error": "SkyWalking has not loaded the saved configuration on " + host + "; restart the service"})
    try:
        state = unit_observation(UNIT, None)
    except Exception as error:
        raise CheckFailure({"stage": "systemd", "host": host, "error_type": type(error).__name__,
                            "configuration_error": "Systemd could not report the SkyWalking unit on " + host})
    if state.get("active_state") != "active":
        raise CheckFailure({"stage": "systemd", "host": host, "systemd": state,
                            "configuration_error": "SkyWalking unit is not active on " + host})
    try:
        health_result = health(host, rest_port, 10)
    except Exception as error:
        raise CheckFailure({"stage": "health", "host": host, "rest_port": rest_port,
                            "error_type": type(error).__name__,
                            "configuration_error": safe_message("SkyWalking OAP health verification failed on " + host, error)})
    if not port_open(host, grpc_port, 10):
        raise CheckFailure({"stage": "grpc", "host": host, "grpc_port": grpc_port,
                            "configuration_error": "SkyWalking gRPC port is not reachable on " + host})
    return {
        "host": host,
        "rest_port": rest_port,
        "grpc_port": grpc_port,
        "version": software["version"],
        "jdk": {"version": jdk["version"], "major": jdk["major"]},
        "systemd": state,
        "configuration_applied": True,
        "storage_namespace": current["storage_namespace"],
        "storage_authenticated": bool(current["storage_user"]),
        "health": health_result,
        "grpc_port_open": True,
    }



def _ui_host(parameters):
    value = parameters.get("ui_host") or ""
    if not value:
        return ""
    if not isinstance(value, str) or "," in value:
        raise ValueError("SkyWalking UI must have exactly one assigned host")
    return host_value(value)


def check_oap_remote(parameters):
    current = settings(parameters)
    if current["role"] != "check":
        raise ValueError("Only the SkyWalking service check can verify the service")
    host = current["host"]
    try:
        result = health(host, current["rest_port"], 10)
    except Exception as error:
        raise CheckFailure({"stage": "health", "host": host, "remote": True,
                            "error_type": type(error).__name__,
                            "configuration_error": safe_message(
                                "SkyWalking OAP remote health verification failed on " + host, error)})
    return {"host": host, "rest_port": current["rest_port"], "remote": True, "health": result}


def service_check(parameters):
    current = settings(parameters)
    if current["role"] != "check":
        raise ValueError("Only the SkyWalking service check can verify the service")
    hostname = host_value(parameters.get("hostname"))
    ui_host = _ui_host(parameters)
    server_host = current["host"]
    observed = {"host": hostname, "server_host": server_host, "ui_host": ui_host or None}
    if hostname == server_host:
        observed["oap"] = check_oap_local(parameters)
    else:
        observed["oap"] = check_oap_remote(parameters)
    if ui_host:
        try:
            ui = ui_runtime.settings(parameters, require_auth=True, local=False)
            observed["oap_for_ui"] = ui_runtime.check_oap_endpoints(ui)
            if hostname == ui_host:
                observed["ui"] = ui_runtime.check_local(parameters)
            else:
                observed["ui"] = ui_runtime.check_remote(parameters, current=ui)
        except CheckFailure:
            raise
        except Exception as error:
            raise CheckFailure({"stage": "ui", "host": ui_host,
                                "error_type": type(error).__name__,
                                "configuration_error": safe_message(
                                    "SkyWalking UI verification failed on " + ui_host, error)})
    return observed


def version_check(parameters):
    current = settings(parameters)
    if current["role"] != "server":
        raise ValueError("Only the SKYWALKING_SERVER can report its version")
    software = installed()
    jdk = jdk_info(current["java_home"])
    ignored, ignored_jdk, expected, ignored_env, expected_secrets = runtime_configuration(parameters)
    try:
        current_runtime = RUNTIME.read_bytes()
        current_secrets = SECRETS.read_text(encoding="utf-8") if SECRETS.exists() else None
    except OSError:
        raise CheckFailure({"stage": "configuration", "host": current["host"],
                            "configuration_error": "SkyWalking runtime configuration is not installed on " + current["host"]})
    if (current_runtime != json.dumps(expected, sort_keys=True).encode("utf-8")
            or current_secrets != expected_secrets):
        raise CheckFailure({"stage": "configuration", "host": current["host"],
                            "configuration_error": "SkyWalking saved configuration differs from the current request on " + current["host"]})
    if not configuration_applied():
        raise CheckFailure({"stage": "configuration", "host": current["host"],
                            "configuration_error": "SkyWalking has not loaded the saved configuration on " + current["host"] + "; restart the service"})
    state = unit_observation(UNIT, None)
    if state.get("active_state") != "active":
        raise CheckFailure({"stage": "systemd", "host": current["host"], "systemd": state,
                            "configuration_error": "SkyWalking unit is not active on " + current["host"]})
    health_result = health(current["host"], current["rest_port"])
    return {"software": software, "jdk": jdk, "systemd": state,
            "configuration_applied": True, "health": health_result}


def execute(request):
    parameters, action = request["parameters"], request["action"]
    if parameters.get("component") == "ui":
        return ui_runtime.execute(request)
    current = settings(parameters)
    if action == "install":
        return install(parameters)
    if action == "version":
        return version_check(parameters)
    if action == "configure":
        if current["role"] != "server":
            raise ValueError("Only the SKYWALKING_SERVER can configure the service")
        return {"configuration": configure(parameters)}
    if action == "check":
        if current["role"] != "check":
            raise ValueError("Only the SkyWalking service check can verify the service")
        return {"service": service_check(parameters)}
    if current["role"] != "server" or action not in {"start", "stop", "status"}:
        raise ValueError("Unsupported SkyWalking action")
    host, rest_port, grpc_port = current["host"], current["rest_port"], current["grpc_port"]
    if action == "status":
        state = unit_observation(UNIT, None)
        if state["active_state"] != "active":
            raise RuntimeError("SkyWalking OAP is not active")
        return {"systemd": state, "configuration_applied": configuration_applied()}
    if action == "start":
        observed = unit_observation(UNIT, None)
        if observed["active_state"] == "active":
            if configuration_applied() and port_open(host, rest_port, 2) and port_open(host, grpc_port, 2):
                return {"systemd": observed, "configuration_applied": True,
                        "rest_port": True, "grpc_port": True}
            unit_observation(UNIT, "stop")
        else:
            if observed["active_state"] not in {"inactive", "failed"}:
                unit_observation(UNIT, "stop")
            for port in (rest_port, grpc_port):
                if port_open(host, port, 2):
                    raise CheckFailure({"stage": "port", "host": host, "port": port,
                                        "configuration_error": "SkyWalking port %d is already in use on %s by a process not managed by Ambari"
                                                               % (port, host)})
        if not port_open(current["storage_host"], current["storage_port"], 5):
            raise CheckFailure({"stage": "storage", "host": current["storage_host"],
                                "port": current["storage_port"],
                                "configuration_error": "SkyWalking storage endpoint is not reachable on %s:%d"
                                                       % (current["storage_host"], current["storage_port"])})
        write_marker()
        started = unit_observation(UNIT, "start")
        wait_ready(host, rest_port, grpc_port)
        return {"systemd": started, "configuration_applied": True,
                "rest_port": True, "grpc_port": True}
    if action == "stop":
        observed = unit_observation(UNIT, None)
        if observed["active_state"] in {"inactive", "failed"}:
            return {"systemd": observed, "already_stopped": True}
        return {"systemd": unit_observation(UNIT, "stop")}
    raise ValueError("Unsupported SkyWalking action")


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
            observation["configuration_error"] = "SkyWalking operation failed at stage " + str(observation["stage"])
        else:
            observation["configuration_error"] = "SkyWalking operation failed"
    return observation


def main():
    import sys
    request = validate_request(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    try:
        value = result(request, "APPLIED", execute(request))
    except Exception as error:
        value = result(request, "UNRESOLVED", describe(error))
        atomic_json(sys.argv[2], value)
        raise SystemExit(1)
    atomic_json(sys.argv[2], value)


if __name__ == "__main__":
    main()

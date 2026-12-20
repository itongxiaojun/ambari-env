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
import pwd
import re
import shutil
import socket
import stat
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path

from content_files import transaction as configuration_transaction
from content_formats import parse_yaml
from managed_runtime import (directory, download, host_value, no_links, owned_file,
                             port_value, reload_units, result, unit)
from native_config import ConfigurationError, section, yaml_properties
from observations import atomic_json, unit_observation, validate_request
from seata_archive import install_archive, require_x86_64
from verified_archive import digest_file, verify_install

VERSION = "2.5.0"
SOURCE_URL = "https://archive.apache.org/dist/incubator/seata/2.5.0/apache-seata-2.5.0-incubating-bin.tar.gz"
SOURCE_SHA512 = "44052638019e19dc7cf530a83ffdb0284972db5a69d1224c9ba4bc77fde4545f330545f414278977e5d8390b289c106401d29631d43576d1665cf7df94f52ac7"
ARCHIVE_PREFIX = "apache-seata-2.5.0-incubating-bin"
CHECK_URL = "https://repo1.maven.org/maven2/org/apache/seata/seata-all/2.5.0/seata-all-2.5.0.jar"
CHECK_SHA512 = "336bdada2395ef4267d18b7fcc609862e474178db6f93163851e094a2b054cf486b1bcfd4200fdf4a63452eb53472a1c54e26936abae96ad1c99ba2d93ad68dd"
REQUIRED = [
    "DISCLAIMER",
    "seata-server/bin/seata-server.sh",
    "seata-server/bin/seata-setup.sh",
    "seata-server/conf/application.yml",
    "seata-server/conf/application.example.yml",
    "seata-server/conf/logback-spring.xml",
    "seata-server/lib/seata-core-2.5.0.jar",
    "seata-server/target/seata-server.jar",
    "seata-server/LICENSE",
    "seata-server/NOTICE",
]
ARCHIVE_LIMIT = 512 * 1024 ** 2
EXPANDED_LIMIT = 2 * 1024 ** 3

HOME = Path("/opt/ambari-mpacks/seata") / VERSION
SERVER = HOME / "seata-server"
CHECK_JAR = HOME / "check" / "seata-all-2.5.0.jar"
CHECK_CACHE = Path("/var/cache/ambari-mpacks") / "seata-all-2.5.0.jar"
CONF = Path("/etc/seata/ambari")
DATA_ROOT = Path("/var/lib/seata")
DATA = DATA_ROOT / "data"
LOGS = Path("/var/log/seata")
RUNTIME = CONF / "runtime.json"
APPLICATION = CONF / "application.yml"
MARKER = CONF / "started.json"
LAUNCHER = CONF / "launcher.py"
UNIT = "ambari-seata.service"
JVM_ROOT = Path("/usr/lib/jvm")

RESERVED_APPLICATION_PREFIXES = (
    "seata.registry.nacos", "seata.registry.eureka", "seata.registry.redis",
    "seata.registry.zk", "seata.registry.consul", "seata.registry.etcd3",
    "seata.registry.sofa", "seata.registry.seata", "seata.config.nacos",
    "seata.config.consul", "seata.config.apollo", "seata.config.zk",
    "seata.config.etcd3", "seata.config.spring-cloud", "seata.store.db",
    "seata.store.redis", "seata.store.raft", "seata.server.raft",
    "seata.security", "seata.console",
)


class CheckFailure(Exception):
    def __init__(self, observation):
        self.observation = observation


def managed_path(value, base):
    if (not isinstance(value, str) or not re.fullmatch(r"/[A-Za-z0-9_./-]+", value)
            or ".." in Path(value).parts or not (value == base or value.startswith(base + "/"))):
        raise ValueError("Invalid managed Seata path")
    return Path(value)


def node_value(value):
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,9}", value):
        raise ValueError("Invalid Seata server node identifier")
    return int(value)


def heap_value(value):
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,5}[mMgG]", value):
        raise ValueError("Invalid Seata heap size")
    return value


def java_home_value(value):
    if value in (None, ""):
        return None
    if not isinstance(value, str) or ".." in Path(value).parts:
        raise ValueError("Invalid Seata JDK path")
    path = Path(value)
    if not str(path).startswith(str(JVM_ROOT) + "/") or not re.fullmatch(r"/[A-Za-z0-9_./-]+", str(path)):
        raise ValueError("Seata JDK path must be a directory under /usr/lib/jvm")
    return path


def settings(parameters):
    role = parameters.get("component")
    if role not in {"server", "check"}:
        raise ValueError("Unknown Seata component")
    host = host_value(parameters.get("server_host"))
    assigned = host_value(parameters.get("hostname"))
    if assigned != host:
        raise ValueError("Seata operations must execute on the assigned SEATA_SERVER host")
    port = port_value(parameters.get("server_port"))
    data = managed_path(parameters.get("data_directory"), "/var/lib/seata")
    logs = managed_path(parameters.get("log_directory"), "/var/log/seata")
    node = node_value(parameters.get("server_node"))
    heap = heap_value(parameters.get("heap_size"))
    java_home = java_home_value(parameters.get("java_home"))
    return role, host, port, data, logs, node, heap, java_home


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
        raise ValueError("Seata JDK version command failed")
    return java_version_parts(completed.stdout or "")


def jdk_has_compiler(binary):
    completed = subprocess.run([str(binary), "--list-modules"], stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, timeout=30, check=False,
                               universal_newlines=True, env=java_environment())
    return completed.returncode == 0 and any(
        line.startswith("jdk.compiler@") for line in (completed.stdout or "").splitlines())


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
            if major != 17 or not jdk_has_compiler(binary):
                continue
        except (OSError, subprocess.SubprocessError, ValueError):
            continue
        return {"java_home": str(Path(path)), "java_binary": str(binary),
                "version": version, "major": major}
    raise ValueError("Seata 2.5.0 package requires JDK 17 with jdk.compiler")


def is_reserved_application(key):
    return any(key == prefix or key.startswith(prefix + ".") for prefix in RESERVED_APPLICATION_PREFIXES)


def render_application(parameters, port, store_directory, log_directory):
    values = section(parameters, "seata-application")
    if set(values) - {"content"}:
        raise ConfigurationError("This configuration type accepts only content: seata-application")
    source = values.get("content", "")
    if not isinstance(source, str) or not source.strip():
        raise ConfigurationError("Seata application.yml content is required")
    if "{{" in source or "}}" in source:
        raise ConfigurationError("Unresolved Ambari placeholder in seata-application")
    try:
        document = parse_yaml(source)
    except Exception:
        raise ConfigurationError("Invalid native YAML content: seata-application")
    for key in list(document):
        if not isinstance(key, str) or is_reserved_application(key):
            raise ConfigurationError("Unsupported Seata configuration setting: seata-application/" + str(key))
    managed = {
        "server.port": str(port),
        "spring.main.web-application-type": "none",
        "logging.config": "classpath:logback-spring.xml",
        "logging.file.path": str(log_directory),
        "seata.config.type": "file",
        "seata.registry.type": "file",
        "seata.store.mode": "file",
        "seata.store.session.mode": "file",
        "seata.store.lock.mode": "file",
        "seata.store.file.dir": str(store_directory),
        "seata.server.service-port": str(port),
    }
    existing = set(document)
    for key in managed:
        parts = key.split(".")
        for index in range(1, len(parts)):
            if ".".join(parts[:index]) in existing:
                raise ConfigurationError("Ambiguous YAML setting in seata-application: " + ".".join(parts[:index]))
        if any(other.startswith(key + ".") for other in existing):
            raise ConfigurationError("Ambiguous YAML setting in seata-application: " + key)
    for key, value in managed.items():
        if key in document and str(document[key]) != value:
            raise ConfigurationError("Property is managed by Basic Settings: seata-application/" + key)
        document[key] = value
    rendered = yaml_properties(document)
    try:
        verified = parse_yaml(rendered)
    except Exception:
        raise ConfigurationError("Invalid rendered YAML content: seata-application")
    for key, value in managed.items():
        if str(verified.get(key)) != value:
            raise ConfigurationError("Managed setting did not survive rendering: seata-application/" + key)
    return rendered


def runtime_configuration(parameters):
    role, host, port, data, logs, node, heap, java_home = settings(parameters)
    jdk = jdk_info(java_home)
    store = data / "sessionStore"
    application = render_application(parameters, port, store, logs)
    runtime = {
        "schema_version": 1,
        "version": VERSION,
        "java_home": jdk["java_home"],
        "java_binary": jdk["java_binary"],
        "server_home": str(SERVER),
        "application": str(APPLICATION),
        "port": port,
        "node": node,
        "heap_size": heap,
        "data_directory": str(data),
        "store_directory": str(store),
        "log_directory": str(logs),
    }
    return role, host, runtime, application, jdk


def configuration_current():
    return (hashlib.sha256(RUNTIME.read_bytes()).hexdigest(),
            hashlib.sha256(APPLICATION.read_bytes()).hexdigest())


def configuration_applied():
    try:
        marker = json.loads(MARKER.read_text(encoding="utf-8"))
        runtime_digest, application_digest = configuration_current()
    except (OSError, ValueError):
        return False
    return (isinstance(marker, dict)
            and set(marker) == {"schema_version", "runtime_sha256", "application_sha256"}
            and type(marker.get("schema_version")) is int and marker["schema_version"] == 1
            and marker.get("runtime_sha256") == runtime_digest
            and marker.get("application_sha256") == application_digest)


def installed_version():
    jar = SERVER / "target" / "seata-server.jar"
    no_links(jar)
    try:
        with zipfile.ZipFile(str(jar)) as archive:
            manifest = archive.read("META-INF/MANIFEST.MF").decode("utf-8", "replace")
    except (OSError, zipfile.BadZipFile, KeyError):
        raise ValueError("Seata server jar has no readable manifest")
    fields = {}
    for line in manifest.splitlines():
        if not line or line.startswith(" ") or ":" not in line:
            continue
        key, value = line.split(":", 1)
        fields[key.strip()] = value.strip()
    if (fields.get("Implementation-Version") != VERSION
            or "seata-server" not in fields.get("Implementation-Title", "")):
        raise ValueError("Seata server jar version does not match " + VERSION)
    return VERSION


def verify_check_client():
    no_links(CHECK_JAR)
    if not CHECK_JAR.is_file():
        raise ValueError("Seata check client is not installed")
    if digest_file(CHECK_JAR, "sha512") != CHECK_SHA512:
        raise ValueError("Seata check client differs from its pinned digest")
    return {"sha512": CHECK_SHA512}


def installed_check_client():
    return verify_check_client()


def install_check_client(override=None):
    url = override or CHECK_URL
    if not isinstance(url, str) or not url.startswith("https://"):
        raise ValueError("Seata check client download URL must use HTTPS")
    if CHECK_JAR.exists():
        verify_check_client()
        return
    no_links(CHECK_JAR)
    if CHECK_CACHE.exists():
        no_links(CHECK_CACHE)
        if digest_file(CHECK_CACHE, "sha512") != CHECK_SHA512:
            raise ValueError("Cached Seata check client differs from its pinned digest")
    else:
        directory(CHECK_CACHE.parent, "root", 0o755)
        with tempfile.TemporaryDirectory(prefix=".seata-check-", dir=str(CHECK_CACHE.parent)) as work:
            temporary = Path(work) / "seata-all.jar"
            download(url, temporary, CHECK_SHA512)
            os.replace(str(temporary), str(CHECK_CACHE))
    directory(CHECK_JAR.parent, "root", 0o755)
    with tempfile.TemporaryDirectory(prefix=".seata-check-", dir=str(CHECK_JAR.parent)) as work:
        temporary = Path(work) / "seata-all.jar"
        with CHECK_CACHE.open("rb") as source, temporary.open("xb") as destination:
            shutil.copyfileobj(source, destination)
            destination.flush()
            os.fsync(destination.fileno())
        if digest_file(temporary, "sha512") != CHECK_SHA512:
            raise ValueError("Copied Seata check client differs from its pinned digest")
        os.chmod(str(temporary), 0o644)
        os.replace(str(temporary), str(CHECK_JAR))


def built():
    source = verify_install(HOME, "seata", VERSION, SOURCE_SHA512, REQUIRED)
    check = verify_check_client()
    version = installed_version()
    return {
        "name": "Apache Seata (Incubating)",
        "version": version,
        "archive_sha512": source["archive_sha512"],
        "verified_files": source["verified_files"],
        "check_client_sha512": check["sha512"],
        "server_jar_sha256": digest_file(SERVER / "target" / "seata-server.jar", "sha256"),
    }


def build(parameters):
    role, host, port, data, logs, node, heap, java_home = settings(parameters)
    if role != "server":
        raise ValueError("Only the SEATA_SERVER can install the software")
    for key in ("source_url", "check_source_url"):
        value = parameters.get(key)
        if value not in (None, "") and (not isinstance(value, str) or not value.startswith("https://")):
            raise ValueError("Seata optional mirror URL must use HTTPS")
    require_x86_64()
    jdk = jdk_info(java_home)
    source = install_archive("seata", VERSION, parameters.get("source_url") or SOURCE_URL,
                             SOURCE_SHA512, ARCHIVE_PREFIX, REQUIRED,
                             maximum_archive=ARCHIVE_LIMIT, maximum_expanded=EXPANDED_LIMIT)
    install_check_client(parameters.get("check_source_url"))
    software = built()
    return {"software": software, "jdk": jdk, "distribution": source}


def configure(parameters):
    role, host, runtime, application, jdk = runtime_configuration(parameters)
    if role != "server":
        raise ValueError("Only the SEATA_SERVER can configure the service")
    software = built()
    for path in (DATA_ROOT, LOGS, CONF, Path(runtime["data_directory"]),
                 Path(runtime["store_directory"]), Path(runtime["log_directory"])):
        directory(path, "seata")

    def validate_staged(staged):
        try:
            parse_yaml(staged["application.yml"].read_text(encoding="utf-8"))
        except Exception:
            raise ConfigurationError("Invalid native YAML content: seata-application")

    runtime_text = json.dumps(runtime, sort_keys=True)
    with configuration_transaction(CONF, {"application.yml": application,
                                          "runtime.json": runtime_text},
                                   validate_staged, "seata") as receipt:
        pass
    owned_file(LAUNCHER, Path(__file__).with_name("launcher.py").read_text(encoding="utf-8"),
               "seata", 0o500)
    unit(UNIT, "seata", "/usr/libexec/platform-python",
         {"PYTHONDONTWRITEBYTECODE": "1", "JAVA_HOME": runtime["java_home"]},
         DATA_ROOT, str(LAUNCHER))
    reload_units()
    return {
        "server": host,
        "port": runtime["port"],
        "node": runtime["node"],
        "version": software["version"],
        "jdk_version": jdk["version"],
        "data_directory": runtime["data_directory"],
        "store_directory": runtime["store_directory"],
        "log_directory": runtime["log_directory"],
        "application_sha256": receipt["application.yml"],
        "configuration_applied": configuration_applied(),
    }


def port_open(host, port, timeout=2):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def wait_ready(host, port, seconds=60):
    deadline = time.monotonic() + seconds
    last_unit = None
    last_error = None
    while time.monotonic() <= deadline:
        if configuration_applied():
            try:
                state = unit_observation(UNIT, None)
                last_unit = state
                if state.get("active_state") == "active" and port_open(host, port, 2):
                    return True
            except Exception as error:
                last_error = error
        time.sleep(0.5)
    details = {"stage": "start", "host": host, "port": port,
               "configuration_error": "Seata did not become ready after start on %s:%d" % (host, port)}
    if last_unit is not None:
        details["systemd"] = last_unit
    if last_error is not None:
        details["error_type"] = type(last_error).__name__
    raise CheckFailure(details)


def protocol_classpath(runtime):
    library = Path(runtime["server_home"]) / "lib"
    jars = [CHECK_JAR]
    jars.extend(sorted(path for path in library.glob("*.jar") if not path.name.startswith("seata-")))
    return os.pathsep.join(str(path) for path in jars)


def protocol_probe(request, host, port, runtime, jdk):
    source = Path(__file__).with_name("SeataCheck.java").read_text(encoding="utf-8")
    classpath = protocol_classpath(runtime)
    account = pwd.getpwnam("seata")
    try:
        with tempfile.TemporaryDirectory(prefix=".seata-check-", dir=str(DATA_ROOT)) as temporary:
            work = Path(temporary)
            os.chown(str(work), account.pw_uid, account.pw_gid)
            os.chmod(str(work), 0o700)
            registry = work / "registry.conf"
            configuration = work / "file.conf"
            owned_file(registry, "registry {\n  type = \"file\"\n  file {\n    name = \"file:%s\"\n  }\n}\n"
                       "config {\n  type = \"file\"\n  file {\n    name = \"file:%s\"\n  }\n}\n"
                       % (configuration, configuration), "seata", 0o600)
            owned_file(configuration, "service {\n  vgroupMapping.default_tx_group = \"default\"\n"
                       "  default.grouplist = \"%s:%d\"\n  disableGlobalTransaction = false\n}\n"
                       "client {\n  tm {\n    commitRetryCount = 1\n    rollbackRetryCount = 1\n  }\n}\n"
                       % (host, port), "seata", 0o600)
            source_path = work / "SeataCheck.java"
            output = work / "result.json"
            owned_file(source_path, source, "seata", 0o400)
            command = ["/usr/sbin/runuser", "-u", "seata", "--", runtime["java_binary"],
                       "-Dseata.config.name=file:" + str(work / "registry"),
                       "--class-path", classpath,
                       str(source_path), host, str(port), request["execution_id"], str(output)]
            environment = java_environment()
            environment.update(HOME=str(work), TMPDIR=str(work), JAVA_HOME=runtime["java_home"])
            try:
                completed = subprocess.run(command, cwd=str(work), env=environment,
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                           timeout=180, check=False)
            except subprocess.TimeoutExpired:
                raise CheckFailure({"stage": "protocol", "host": host, "port": port,
                                    "configuration_error": "Seata TM protocol probe timed out on %s:%d" % (host, port)})
            if completed.returncode != 0:
                raise CheckFailure({"stage": "protocol", "host": host, "port": port,
                                    "exit_code": completed.returncode,
                                    "configuration_error": "Seata TM protocol probe failed on %s:%d with exit code %d"
                                                           % (host, port, completed.returncode)})
            if not output.is_file() or output.stat().st_size > 16384:
                raise CheckFailure({"stage": "protocol", "host": host, "port": port,
                                    "configuration_error": "Seata TM protocol probe produced no bounded result on %s:%d"
                                                           % (host, port)})
            try:
                observed = json.loads(output.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raise CheckFailure({"stage": "protocol", "host": host, "port": port,
                                    "configuration_error": "Seata TM protocol probe returned an invalid result on %s:%d"
                                                           % (host, port)})
            if (not isinstance(observed, dict) or type(observed.get("schema_version")) is not int
                    or observed["schema_version"] != 1
                    or observed.get("execution_id") != request["execution_id"]
                    or observed.get("host") != host or str(observed.get("port")) != str(port)
                    or not isinstance(observed.get("xid"), str)
                    or not re.fullmatch(r"[^\s\"]{1,255}", observed["xid"])
                    or ":" not in observed["xid"] or observed.get("begin_status") != "Begin"
                    or observed.get("rollback_status") not in {"Finished", "Rollbacked"}):
                raise CheckFailure({"stage": "protocol", "host": host, "port": port,
                                    "configuration_error": "Seata TM protocol observation does not match this execution on %s:%d"
                                                           % (host, port)})
            return {"name": "ambari-mpack-seata-check", "branchless": True, "xid": observed["xid"],
                    "begin_status": observed["begin_status"],
                    "rollback_status": observed["rollback_status"]}
    except OSError as error:
        raise CheckFailure({"stage": "protocol", "host": host, "port": port,
                            "error_type": type(error).__name__,
                            "configuration_error": "Unable to stage the Seata TM protocol probe on %s:%d" % (host, port)})


def safe_message(prefix, error):
    text = str(error).strip()
    return (prefix + ": " + text)[:512] if text else prefix


def check(request):
    parameters = request["parameters"]
    role, host, port, data, logs, node, heap, java_home = settings(parameters)
    if role != "check":
        raise ValueError("Only the Seata service check can verify the service")
    try:
        software = built()
    except Exception as error:
        raise CheckFailure({"stage": "software", "host": host, "error_type": type(error).__name__,
                            "configuration_error": safe_message("Seata software verification failed on " + host, error)})
    try:
        expected_role, expected_host, expected_runtime, expected_application, jdk = runtime_configuration(parameters)
    except Exception as error:
        raise CheckFailure({"stage": "configuration", "host": host, "error_type": type(error).__name__,
                            "configuration_error": safe_message("Seata configuration verification failed on " + host, error)})
    try:
        current_runtime = RUNTIME.read_bytes()
        current_application = APPLICATION.read_bytes()
    except OSError:
        raise CheckFailure({"stage": "configuration", "host": host,
                            "configuration_error": "Seata runtime configuration is not installed on " + host})
    if current_runtime != json.dumps(expected_runtime, sort_keys=True).encode("utf-8"):
        raise CheckFailure({"stage": "configuration", "host": host,
                            "configuration_error": "Seata saved runtime configuration has not been applied on " + host})
    if current_application != expected_application.encode("utf-8"):
        raise CheckFailure({"stage": "configuration", "host": host,
                            "configuration_error": "Seata saved application.yml has not been applied on " + host})
    if not configuration_applied():
        raise CheckFailure({"stage": "configuration", "host": host,
                            "configuration_error": "Seata has not loaded the saved configuration on " + host + "; restart the service"})
    try:
        state = unit_observation(UNIT, None)
    except Exception as error:
        raise CheckFailure({"stage": "systemd", "host": host, "error_type": type(error).__name__,
                            "configuration_error": "Systemd could not report the Seata unit on " + host})
    if state.get("active_state") != "active":
        raise CheckFailure({"stage": "systemd", "host": host, "systemd": state,
                            "configuration_error": "Seata unit is not active on " + host})
    try:
        account = pwd.getpwnam("seata")
    except KeyError:
        raise CheckFailure({"stage": "store", "host": host,
                            "configuration_error": "The seata service account is missing on " + host})
    store = Path(expected_runtime["store_directory"])
    try:
        no_links(store)
        info = store.stat()
    except OSError:
        raise CheckFailure({"stage": "store", "host": host,
                            "configuration_error": "Seata file store directory is missing on " + host})
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != account.pw_uid
            or not info.st_mode & stat.S_IWUSR):
        raise CheckFailure({"stage": "store", "host": host,
                            "configuration_error": "Seata file store directory is not owned and writable by seata on " + host})
    if not port_open(host, port, 10):
        raise CheckFailure({"stage": "port", "host": host, "port": port,
                            "configuration_error": "Seata port is not reachable on %s:%d" % (host, port)})
    protocol = protocol_probe(request, host, port, expected_runtime, jdk)
    return {
        "host": host,
        "port": port,
        "version": software["version"],
        "jdk": {"version": jdk["version"], "major": jdk["major"]},
        "systemd": state,
        "configuration_applied": True,
        "registry": {"type": "file", "resolution": "static-grouplist"},
        "store": {"mode": "file", "directory": expected_runtime["store_directory"]},
        "transaction": protocol,
    }


def execute(request):
    parameters, action = request["parameters"], request["action"]
    role, host, port, data, logs, node, heap, java_home = settings(parameters)
    if action == "install":
        if role != "server":
            raise ValueError("Only the SEATA_SERVER can install the software")
        return build(parameters)
    if action == "version":
        if role != "server":
            raise ValueError("Only the SEATA_SERVER can report its version")
        return {"software": built(), "jdk": jdk_info(java_home)}
    if action == "configure":
        if role != "server":
            raise ValueError("Only the SEATA_SERVER can configure the service")
        return {"configuration": configure(parameters)}
    if action == "check":
        if role != "check":
            raise ValueError("Only the Seata service check can verify the service")
        return {"protocol": check(request)}
    if role != "server" or action not in {"start", "stop", "status"}:
        raise ValueError("Unsupported Seata action")
    if action == "status":
        state = unit_observation(UNIT, None)
        if state["active_state"] != "active":
            raise RuntimeError("Seata is not active")
        return {"systemd": state, "configuration_applied": configuration_applied()}
    if action == "start":
        current = unit_observation(UNIT, None)
        if current["active_state"] == "active":
            if configuration_applied() and port_open(host, port, 2):
                return {"systemd": current, "configuration_applied": True, "port": True}
            unit_observation(UNIT, "stop")
        else:
            if current["active_state"] not in {"inactive", "failed"}:
                unit_observation(UNIT, "stop")
            if port_open(host, port, 2):
                raise CheckFailure({"stage": "port", "host": host, "port": port,
                                    "configuration_error": "Seata port %d is already in use on %s by a process not managed by Ambari"
                                                           % (port, host)})
        observed = unit_observation(UNIT, "start")
        wait_ready(host, port)
        return {"systemd": observed, "configuration_applied": True, "port": True}
    if action == "stop":
        current = unit_observation(UNIT, None)
        if current["active_state"] in {"inactive", "failed"}:
            return {"systemd": current, "already_stopped": True}
        return {"systemd": unit_observation(UNIT, "stop")}
    raise ValueError("Unsupported Seata action")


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
            observation["configuration_error"] = "Seata operation failed at stage " + str(observation["stage"])
        else:
            observation["configuration_error"] = "Seata operation failed"
    return observation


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

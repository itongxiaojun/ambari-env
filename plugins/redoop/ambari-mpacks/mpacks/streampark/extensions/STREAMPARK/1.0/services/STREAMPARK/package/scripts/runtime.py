"""Ambari Apache StreamPark lifecycle runtime.

Installs the pinned upstream distribution, renders the managed config.yaml,
and supervises the console JVM with a systemd unit. One host can use embedded
H2. Multiple hosts use external MySQL-compatible metadata and a shared
workspace. Credentials come from Ambari configuration on each request and are
never written to observations.
"""

import contextlib
import grp
import hashlib
import json
import os
import pwd
import platform
import re
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from managed_runtime import directory, download, no_links, owned_file, reload_units, result, unit
from observations import atomic_json, platform_identity, unit_observation, validate_request
import streampark_archive
import streampark_config as cfg

VERSION = cfg.VERSION
HOME = cfg.INSTALL_HOME
CONFIG = cfg.CONFIG
LOGBACK = cfg.LOGBACK
CONF_DIR = cfg.CONF_DIR
RUNTIME = cfg.RUNTIME
MARKER = cfg.MARKER
LAUNCHER = cfg.LAUNCHER
UNIT = cfg.UNIT
MAIN = "org.apache.streampark.console.StreamParkConsoleBootstrap"
SHIM_PATTERN = re.compile(r"^streampark-flink-shims_.*\.jar$")
MAX_RESPONSE = 1024 * 1024
HEALTH_TIMEOUT = 240
MYSQL_DRIVER_CACHE = Path("/var/cache/ambari-mpacks") / cfg.MYSQL_DRIVER_NAME
MYSQL_DRIVER_LICENSE = HOME / "licenses" / "mysql-connector-j-LICENSE.txt"
START_LOCK = ".ambari-streampark-start.lock"
NODE_MARKER_PREFIX = ".ambari-streampark-node-"


class AuthenticationError(RuntimeError):
    pass


def require_platform():
    if platform.system() != "Linux" or platform.machine() not in ("x86_64", "amd64"):
        raise RuntimeError("This StreamPark definition supports only Linux x86_64")
    if platform_identity() != ("rocky", "8"):
        raise RuntimeError("This StreamPark definition supports only Rocky Linux 8")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def digest_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def install_software(values):
    return streampark_archive.install_archive(values["source_url"])


def installed_identity():
    return streampark_archive.verify_install()


def ensure_runtime_directories(values):
    directory(Path(values["data_directory"]), "streampark", 0o750)
    if values["db_mode"] == "h2":
        directory(Path(values["h2_data_directory"]), "streampark", 0o750)
    directory(CONF_DIR, "streampark", 0o750)
    directory(HOME / "logs", "streampark", 0o750)
    directory(HOME / "temp", "streampark", 0o750)
    workspace = Path(values["workspace_directory"])
    if len(values["server_hosts"]) == 1:
        directory(workspace, "streampark", 0o750)
    else:
        if workspace.is_symlink() or not workspace.is_dir():
            raise RuntimeError(
                "The shared workspace %s must already exist and be mounted on every "
                "STREAMPARK_SERVER host" % workspace
            )
        service_can_write(workspace)


def service_can_write(path):
    runuser = shutil.which("runuser") or "/usr/sbin/runuser"
    completed = subprocess.run(
        [runuser, "-u", "streampark", "--", "test", "-w", str(path)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, timeout=30,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            "The shared workspace %s is not writable by the streampark service user" % path
        )


def service_identity():
    try:
        user = pwd.getpwnam("streampark")
        group = grp.getgrnam("streampark")
    except KeyError:
        raise RuntimeError("The streampark service user or group is missing")
    if user.pw_gid != group.gr_gid:
        raise RuntimeError("The streampark user primary group does not match the service group")
    return {"uid": user.pw_uid, "gid": group.gr_gid}


def check_shared_identity(values):
    if len(values["server_hosts"]) < 2:
        return
    identity = service_identity()
    for host in values["server_hosts"]:
        path = node_marker_path(values["workspace_directory"], host)
        try:
            marker = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(marker, dict) or marker.get("uid") is None or marker.get("gid") is None:
            continue
        if marker.get("uid") != identity["uid"] or marker.get("gid") != identity["gid"]:
            raise RuntimeError(
                "The streampark service user on this host has UID:GID %d:%d, but the "
                "shared workspace marker for %s records %s:%s. Multi-server StreamPark "
                "requires the same UID and GID on every server."
                % (identity["uid"], identity["gid"], host, marker.get("uid"), marker.get("gid"))
            )


def classpath():
    jars = [path for path in sorted((HOME / "lib").glob("*.jar"))
            if not SHIM_PATTERN.match(path.name)]
    if not any(path.name == cfg.CONSOLE_JAR for path in jars):
        raise ValueError("The StreamPark console JAR is missing from the installed distribution")
    return ":".join(str(path) for path in jars)


def ensure_mysql_driver(values):
    if values["db_mode"] != "mysql":
        return None
    no_links(HOME / "lib")
    if HOME.joinpath("lib", cfg.MYSQL_DRIVER_NAME).is_file():
        if digest_file(HOME / "lib" / cfg.MYSQL_DRIVER_NAME) != cfg.MYSQL_DRIVER_SHA256:
            raise RuntimeError("Installed MySQL Connector/J differs from the pinned SHA-256")
    else:
        if MYSQL_DRIVER_CACHE.is_file():
            if digest_file(MYSQL_DRIVER_CACHE) != cfg.MYSQL_DRIVER_SHA256:
                raise RuntimeError("Cached MySQL Connector/J differs from the pinned SHA-256")
        else:
            directory(MYSQL_DRIVER_CACHE.parent, "root", 0o755)
            with tempfile.TemporaryDirectory(prefix=".mysql-driver-", dir=str(MYSQL_DRIVER_CACHE.parent)) as work:
                temporary = Path(work) / cfg.MYSQL_DRIVER_NAME
                download(values["mysql_driver_url"], temporary, cfg.MYSQL_DRIVER_SHA256,
                         algorithm="sha256", maximum=64 * 1024 * 1024)
                os.replace(str(temporary), str(MYSQL_DRIVER_CACHE))
        target = HOME / "lib" / cfg.MYSQL_DRIVER_NAME
        with tempfile.TemporaryDirectory(prefix=".mysql-driver-", dir=str(HOME / "lib")) as work:
            temporary = Path(work) / cfg.MYSQL_DRIVER_NAME
            shutil.copyfile(str(MYSQL_DRIVER_CACHE), str(temporary))
            os.chmod(str(temporary), 0o644)
            os.replace(str(temporary), str(target))
    directory(MYSQL_DRIVER_LICENSE.parent, "root", 0o755)
    license_source = Path(__file__).with_name("mysql-connector-j-LICENSE.txt")
    if not license_source.is_file():
        raise RuntimeError("The MySQL Connector/J license text is missing from the service package")
    if sha256(license_source.read_bytes()) != cfg.MYSQL_DRIVER_LICENSE_SHA256:
        raise RuntimeError("The MySQL Connector/J license text differs from the pinned value")
    owned_file(MYSQL_DRIVER_LICENSE, license_source.read_text(encoding="utf-8"), "root", 0o644)
    return {"name": cfg.MYSQL_DRIVER_NAME, "sha256": cfg.MYSQL_DRIVER_SHA256}


def verify_mysql_driver(values):
    if values["db_mode"] != "mysql":
        return None
    driver = HOME / "lib" / cfg.MYSQL_DRIVER_NAME
    no_links(driver)
    if not driver.is_file() or digest_file(driver) != cfg.MYSQL_DRIVER_SHA256:
        raise RuntimeError("MySQL Connector/J is missing or differs from its pinned SHA-256")
    return {"name": cfg.MYSQL_DRIVER_NAME, "sha256": cfg.MYSQL_DRIVER_SHA256}


def mysql_environment(values):
    environment = dict(os.environ)
    environment["MYSQL_PWD"] = values["db_password"]
    return environment


def mysql_command(values):
    client = shutil.which("mysql")
    if not client:
        raise RuntimeError("The mariadb/mysql client is required to initialize StreamPark metadata")
    return [client, "--protocol=TCP", "--connect-timeout=10", "--default-character-set=utf8mb4",
            "-h", values["db_host"], "-P", str(values["db_port"]), "-u", values["db_user"]]


def mysql_has_tables(values):
    command = mysql_command(values) + [
        "-N", "-B", "-e",
        "SELECT COUNT(*) FROM information_schema.tables "
        "WHERE table_schema='streampark' AND table_name='t_user'",
    ]
    completed = subprocess.run(
        command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60,
        check=False, universal_newlines=True, env=mysql_environment(values),
    )
    if completed.returncode != 0:
        raise RuntimeError("Cannot inspect the StreamPark MySQL metadata schema on %s:%d"
                           % (values["db_host"], values["db_port"]))
    return (completed.stdout or "").strip() not in ("", "0")


def mysql_execute(values, path):
    command = mysql_command(values)
    with Path(path).open("rb") as script:
        completed = subprocess.run(
            command, stdin=script, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=600, check=False, env=mysql_environment(values),
        )
    if completed.returncode != 0:
        raise RuntimeError("StreamPark MySQL initialization failed while running %s" % Path(path).name)


def initialize_database(values):
    if values["db_mode"] != "mysql":
        return {"mode": "h2", "initialized": False}
    schema = HOME / "script" / "schema" / "mysql-schema.sql"
    data = HOME / "script" / "data" / "mysql-data.sql"
    if not schema.is_file() or not data.is_file():
        raise RuntimeError("The StreamPark MySQL schema or seed SQL is missing from the installation")
    initialized = False
    if not mysql_has_tables(values):
        mysql_execute(values, schema)
        mysql_execute(values, data)
        if not mysql_has_tables(values):
            raise RuntimeError("StreamPark MySQL initialization did not create the t_user table")
        initialized = True
    return {"mode": "mysql", "initialized": initialized,
            "host": values["db_host"], "port": values["db_port"],
            "database": values["db_name"], "user": values["db_user"]}


def runtime_document(values, jdk, config_content):
    command = [
        jdk["java_binary"],
        "-server",
        "-Xms%dM" % values["jvm_min_mb"],
        "-Xmx%dM" % values["jvm_max_mb"],
        "-XX:+ExitOnOutOfMemoryError",
        "-XX:+HeapDumpOnOutOfMemoryError",
        "-Djava.awt.headless=true",
        "-Dfile.encoding=UTF-8",
        "-Dapp.home=" + str(HOME),
        "-Djava.io.tmpdir=" + str(HOME / "temp"),
        "-Dlogging.config=" + str(LOGBACK),
        "-classpath", classpath(),
        MAIN,
    ]
    environment = {
        "HOME": "/var/lib/streampark",
        "JAVA_HOME": jdk["java_home"],
        "SPRING_APPLICATION_JSON": json.dumps(
            {"spring.h2.console.enabled": False}, separators=(",", ":")
        ),
    }
    return {
        "schema_version": 1,
        "service": "streampark",
        "version": VERSION,
        "home": str(HOME),
        "config": str(CONFIG),
        "port": values["server_port"],
        "server_hosts": values["server_hosts"],
        "data_directory": values["data_directory"],
        "h2_data_directory": values["h2_data_directory"],
        "workspace_directory": values["workspace_directory"],
        "db_mode": values["db_mode"],
        "db_host": values["db_host"],
        "db_port": values["db_port"],
        "db_name": values["db_name"],
        "db_user": values["db_user"],
        "java_home": jdk["java_home"],
        "java_binary": jdk["java_binary"],
        "command": command,
        "environment": environment,
        "config_sha256": sha256(config_content.encode("utf-8")),
        "configuration_sha256": cfg.configuration_digest(values),
    }


def configuration_applied():
    try:
        runtime_bytes = RUNTIME.read_bytes()
        runtime = json.loads(runtime_bytes.decode("utf-8"))
        marker = json.loads(MARKER.read_text(encoding="utf-8"))
        config_bytes = CONFIG.read_bytes()
    except (OSError, ValueError):
        return False
    return (isinstance(marker, dict)
            and type(marker.get("schema_version")) is int
            and marker.get("schema_version") == 1
            and marker.get("runtime_sha256") == sha256(runtime_bytes)
            and isinstance(runtime, dict)
            and runtime.get("config_sha256") == sha256(config_bytes))


def write_runtime(values):
    jdk = cfg.jdk_info(values["java_home"])
    config_content = cfg.render_config(values)
    owned_file(CONFIG, config_content, "streampark", 0o640)
    runtime = runtime_document(values, jdk, config_content)
    owned_file(RUNTIME, json.dumps(runtime, sort_keys=True) + "\n", "streampark", 0o600)
    owned_file(LAUNCHER, Path(__file__).with_name("launcher.py").read_text(encoding="utf-8"),
               "root", 0o755)
    unit(UNIT, "streampark", unit_python(),
         {"PYTHONDONTWRITEBYTECODE": "1"}, str(HOME), str(LAUNCHER))
    reload_units()
    return runtime


def unit_python():
    from observations import observer_python
    return observer_python()


def configure(values):
    installed_identity()
    ensure_runtime_directories(values)
    ensure_mysql_driver(values)
    runtime = write_runtime(values)
    return {
        "hosts": values["server_hosts"],
        "port": values["server_port"],
        "data_directory": values["data_directory"],
        "workspace_directory": values["workspace_directory"],
        "db_mode": values["db_mode"],
        "db_host": values["db_host"],
        "db_port": values["db_port"],
        "db_name": values["db_name"],
        "configuration_sha256": runtime["configuration_sha256"],
        "configuration_applied": configuration_applied(),
    }


def node_marker_path(workspace, host):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", host):
        raise ValueError("Invalid StreamPark node hostname")
    return Path(workspace) / (NODE_MARKER_PREFIX + host + ".json")


def write_shared_marker(values):
    path = node_marker_path(values["workspace_directory"], values["hostname"])
    identity = service_identity()
    value = {
        "schema_version": 1,
        "service": "streampark",
        "version": VERSION,
        "host": values["hostname"],
        "uid": identity["uid"],
        "gid": identity["gid"],
        "configuration_sha256": cfg.configuration_digest(values),
        "config_sha256": sha256(CONFIG.read_bytes()),
        "written_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    atomic_json(path, value)
    os.chmod(str(path), 0o644)


def check_shared_markers(values):
    config_digest = sha256(CONFIG.read_bytes())
    expected = cfg.configuration_digest(values)
    identity = service_identity()
    for host in values["server_hosts"]:
        path = node_marker_path(values["workspace_directory"], host)
        try:
            marker = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise RuntimeError(
                "The shared workspace does not contain the node marker for %s; "
                "check the shared mount and start that node" % host
            )
        if (not isinstance(marker, dict) or marker.get("schema_version") != 1
                or marker.get("service") != "streampark" or marker.get("version") != VERSION
                or marker.get("host") != host
                or marker.get("configuration_sha256") != expected
                or marker.get("config_sha256") != config_digest):
            raise RuntimeError("StreamPark node marker for %s does not match the saved configuration" % host)
        if marker.get("uid") is not None or marker.get("gid") is not None:
            if marker.get("uid") != identity["uid"] or marker.get("gid") != identity["gid"]:
                raise RuntimeError(
                    "StreamPark node marker for %s records a different streampark UID/GID" % host
                )


@contextlib.contextmanager
def shared_start_lock(workspace, timeout=600, stale=900):
    path = Path(workspace) / START_LOCK
    deadline = time.monotonic() + timeout
    acquired = False
    while True:
        try:
            os.mkdir(str(path), 0o700)
            acquired = True
            break
        except FileExistsError:
            try:
                age = time.time() - path.stat().st_mtime
            except OSError:
                continue
            if age > stale:
                shutil.rmtree(str(path), ignore_errors=True)
                continue
            if time.monotonic() >= deadline:
                raise RuntimeError("Timed out waiting for the StreamPark shared start lock")
            time.sleep(1)
        except OSError:
            raise RuntimeError("Cannot create the StreamPark shared start lock under %s" % workspace)
    try:
        owner = {"host": socket.gethostname(), "pid": os.getpid(), "started": time.time()}
        (path / "owner.json").write_text(json.dumps(owner, sort_keys=True) + "\n", encoding="utf-8")
        yield
    finally:
        if acquired:
            shutil.rmtree(str(path), ignore_errors=True)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def request(host, port, path, data=None, method=None, headers=None, timeout=15):
    url = "http://%s:%d%s" % (host, port, path)
    body = None
    if data is not None:
        body = urllib.parse.urlencode(data).encode("ascii")
    request_headers = {"Accept": "application/json"}
    if body is not None:
        request_headers["Content-Type"] = "application/x-www-form-urlencoded"
    request_headers.update(headers or {})
    http_request = urllib.request.Request(
        url, data=body, method=method or ("POST" if body is not None else "GET"),
        headers=request_headers,
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(http_request, timeout=timeout) as response:
            payload = response.read(MAX_RESPONSE + 1)
            if len(payload) > MAX_RESPONSE:
                raise RuntimeError("StreamPark response exceeded its size limit")
            return response.getcode(), response.headers, payload
    except urllib.error.HTTPError as error:
        try:
            payload = error.read(MAX_RESPONSE + 1)
        finally:
            error.close()
        if len(payload) > MAX_RESPONSE:
            raise RuntimeError("StreamPark response exceeded its size limit")
        return error.code, error.headers, payload
    except (urllib.error.URLError, OSError) as error:
        raise RuntimeError("StreamPark endpoint %s:%d%s is unreachable (%s)"
                           % (host, port, path, type(error).__name__))


def json_body(body, label):
    try:
        value = json.loads(body.decode("utf-8"))
    except (UnicodeError, ValueError):
        raise RuntimeError("StreamPark " + label + " response is not JSON")
    if not isinstance(value, dict):
        raise RuntimeError("StreamPark " + label + " response is not a JSON object")
    return value


def health(host, port):
    status, headers, body = request(host, port, "/")
    if status != 200:
        raise RuntimeError("StreamPark UI returned HTTP %s on %s:%d" % (status, host, port))
    if headers.get_content_type() != "text/html":
        raise RuntimeError("StreamPark UI did not return HTML on %s:%d" % (host, port))
    text = body.decode("utf-8", "replace")
    if "Apache StreamPark" not in text:
        raise RuntimeError("StreamPark UI page is not the expected application on %s:%d"
                           % (host, port))
    match = re.search(r"/_app\.config\.js\?v=([0-9][A-Za-z0-9._-]*)", text)
    if not match:
        raise RuntimeError("StreamPark UI did not expose its build version on %s:%d"
                           % (host, port))
    build = match.group(1)
    if build != VERSION and not build.startswith(VERSION + "-"):
        raise RuntimeError("StreamPark UI on %s:%d reports build %s, expected %s"
                           % (host, port, build, VERSION))
    return build


def login(host, port, password):
    status, headers, body = request(
        host, port, "/passport/signin",
        data={"username": cfg.ADMIN_USERNAME, "password": password, "loginType": "PASSWORD"},
        timeout=30,
    )
    if status in (401, 403):
        raise AuthenticationError("StreamPark rejected the configured admin credential on %s:%d"
                                  % (host, port))
    if status != 200:
        raise RuntimeError("StreamPark sign-in endpoint returned HTTP %s on %s:%d"
                           % (status, host, port))
    payload = json_body(body, "sign-in")
    data = payload.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("token"), str) or not data["token"]:
        raise AuthenticationError("StreamPark rejected the configured admin credential on %s:%d"
                                  % (host, port))
    user = data.get("user")
    if not isinstance(user, dict) or user.get("userId") in (None, ""):
        raise RuntimeError("StreamPark sign-in response has no user identity")
    return data["token"], str(user["userId"])


def change_password(host, port, token, user_id, old_password, new_password):
    status, headers, body = request(
        host, port, "/user/password",
        data={"userId": user_id, "oldPassword": old_password, "password": new_password},
        method="PUT", headers={"Authorization": token},
    )
    if status == 401 or status == 403:
        raise AuthenticationError("StreamPark rejected the admin session while changing password")
    if status != 200:
        raise RuntimeError("StreamPark password endpoint returned HTTP %s on %s:%d"
                           % (status, host, port))
    payload = json_body(body, "password")
    if str(payload.get("code")) != "200" and payload.get("status") != "success":
        raise RuntimeError("StreamPark did not apply the admin password change on %s:%d"
                           % (host, port))


def ensure_admin_password(host, port, password):
    """Make the configured credential authoritative for the shared StreamPark admin user."""
    try:
        login(host, port, password)
        return {"admin_password_applied": True, "credentials_bootstrapped": False}
    except AuthenticationError:
        pass
    try:
        token, user_id = login(host, port, cfg.UPSTREAM_DEFAULT_PASSWORD)
    except AuthenticationError:
        try:
            login(host, port, password)
            return {"admin_password_applied": True, "credentials_bootstrapped": False}
        except AuthenticationError:
            raise AuthenticationError(
                "StreamPark admin login failed on %s:%d; set streampark-env/admin_password "
                "to the current console password" % (host, port)
            )
    try:
        change_password(host, port, token, user_id, cfg.UPSTREAM_DEFAULT_PASSWORD, password)
    except (AuthenticationError, RuntimeError):
        try:
            login(host, port, password)
            return {"admin_password_applied": True, "credentials_bootstrapped": False}
        except AuthenticationError:
            raise AuthenticationError("StreamPark admin password was not updated on %s:%d"
                                      % (host, port))
    try:
        login(host, port, password)
    except AuthenticationError:
        raise AuthenticationError("StreamPark admin password was not updated on %s:%d"
                                  % (host, port))
    return {"admin_password_applied": True, "credentials_bootstrapped": True}


def wait_ready(host, port, seconds=HEALTH_TIMEOUT):
    deadline = time.monotonic() + seconds
    last = None
    while time.monotonic() <= deadline:
        try:
            return health(host, port)
        except RuntimeError as error:
            last = error
        time.sleep(1)
    if last is not None:
        raise RuntimeError("StreamPark did not become ready on %s:%d: %s"
                           % (host, port, last))
    raise RuntimeError("StreamPark did not become ready on %s:%d" % (host, port))


def port_available(port):
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind(("0.0.0.0", port))
        return True
    except OSError:
        return False
    finally:
        probe.close()


def start_service(values):
    current = unit_observation(UNIT, None)
    if current.get("active_state") == "active":
        if configuration_applied():
            try:
                version = health("127.0.0.1", values["server_port"])
            except RuntimeError:
                pass
            else:
                credentials = ensure_admin_password(
                    "127.0.0.1", values["server_port"], values["admin_password"]
                )
                return {
                    "systemd": current, "health": True, "version": version,
                    "configuration_applied": True, "admin_auth": credentials,
                }
        unit_observation(UNIT, "stop")
    if not port_available(values["server_port"]):
        raise RuntimeError("StreamPark port %d is already in use on this host"
                           % values["server_port"])
    observed = unit_observation(UNIT, "start")
    version = wait_ready("127.0.0.1", values["server_port"])
    credentials = ensure_admin_password(
        "127.0.0.1", values["server_port"], values["admin_password"]
    )
    if not configuration_applied():
        raise RuntimeError("StreamPark started without the saved runtime configuration")
    return {
        "systemd": observed, "health": True, "version": version,
        "configuration_applied": True, "admin_auth": credentials,
    }


def stop_service():
    try:
        current = unit_observation(UNIT, None)
    except RuntimeError:
        return {"unit": UNIT, "active_state": "inactive", "job": {}}
    if current.get("active_state") == "inactive":
        return current
    return unit_observation(UNIT, "stop")


def check_local(host, values):
    installed = installed_identity()
    try:
        runtime_bytes = RUNTIME.read_bytes()
        runtime = json.loads(runtime_bytes.decode("utf-8"))
        marker = json.loads(MARKER.read_text(encoding="utf-8"))
        config_bytes = CONFIG.read_bytes()
    except (OSError, ValueError, RuntimeError) as error:
        raise RuntimeError("StreamPark local installation is incomplete on %s: %s"
                           % (host, str(error)[:300]))
    if runtime.get("configuration_sha256") != cfg.configuration_digest(values):
        raise RuntimeError(
            "StreamPark has saved configuration that has not been applied on %s; "
            "restart the service" % host
        )
    if runtime.get("config_sha256") != sha256(config_bytes):
        raise RuntimeError("StreamPark config.yaml differs from the saved runtime on %s" % host)
    if (not isinstance(marker, dict)
            or marker.get("runtime_sha256") != sha256(runtime_bytes)):
        raise RuntimeError(
            "StreamPark has not loaded the saved runtime configuration on %s; "
            "restart the service" % host
        )
    verify_mysql_driver(values)
    if len(values["server_hosts"]) > 1:
        check_shared_markers(values)
    observed = unit_observation(UNIT, None)
    if observed.get("active_state") != "active":
        raise RuntimeError("StreamPark systemd unit is not active on %s" % host)
    return installed


def service_check(values):
    nodes = []
    for host in values["server_hosts"]:
        build = health(host, values["server_port"])
        login(host, values["server_port"], values["admin_password"])
        nodes.append({"host": host, "ui_build": build, "login": True})
    local_verification = False
    if values["hostname"] in values["server_hosts"]:
        check_local(values["hostname"], values)
        local_verification = True
    return {
        "hosts": values["server_hosts"],
        "nodes": nodes,
        "port": values["server_port"],
        "ui": True,
        "login": True,
        "software_version": VERSION,
        "db_mode": values["db_mode"],
        "local_verification": local_verification,
        "configuration_applied": local_verification,
        "shared_workspace": len(values["server_hosts"]) > 1,
    }


def start_flow(values):
    ensure_runtime_directories(values)
    check_shared_identity(values)
    ensure_mysql_driver(values)
    initialize_database(values)
    configuration = configure(values)
    service = start_service(values)
    write_shared_marker(values)
    return {"configuration": configuration, "service": service,
            "database": {"mode": values["db_mode"], "host": values["db_host"],
                         "port": values["db_port"], "name": values["db_name"]}}


def execute(request_value):
    action = request_value["action"]
    values = cfg.settings(request_value["parameters"])
    require_platform()
    if action == "install":
        jdk = cfg.jdk_info(values["java_home"])
        software = install_software(values)
        driver = ensure_mysql_driver(values)
        return {"software": software, "jdk": jdk, "mysql_driver": driver}
    if action == "version":
        return {"software": installed_identity(), "jdk": cfg.jdk_info(values["java_home"]),
                "mysql_driver": verify_mysql_driver(values)}
    if action == "check":
        return service_check(values)
    installed_identity()
    if action == "configure":
        return {"configuration": configure(values)}
    if action == "start":
        if len(values["server_hosts"]) > 1:
            ensure_runtime_directories(values)
            with shared_start_lock(values["workspace_directory"]):
                return start_flow(values)
        return start_flow(values)
    if action == "stop":
        return {"systemd": stop_service()}
    if action == "status":
        observed = unit_observation(UNIT, None)
        if observed.get("active_state") != "active":
            raise RuntimeError("StreamPark systemd unit is not active")
        return {"systemd": observed, "configuration_applied": configuration_applied()}
    raise ValueError("Unsupported StreamPark operation: " + str(action))


def main():
    import sys
    request_value = validate_request(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    try:
        observed = execute(request_value)
        value = result(request_value, "APPLIED", observed)
    except Exception as error:
        observation = {"error_type": type(error).__name__}
        message = str(error).strip()
        if message:
            observation["configuration_error"] = message[:800]
        value = result(request_value, "UNRESOLVED", observation)
        atomic_json(sys.argv[2], value)
        raise SystemExit(1)
    atomic_json(sys.argv[2], value)


if __name__ == "__main__":
    main()

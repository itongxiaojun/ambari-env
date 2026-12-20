"""Ambari lifecycle runtime for multi-node MaxKey 4.2.0 on external OceanBase.

Installs the pinned Linux MaxKey program archive, renders native MaxKey and
nginx configuration for every assigned MAXKEY_SERVER host, initializes the
shared external OceanBase schema once from the first sorted host, waits for a
cluster-readiness marker on peer hosts, and supervises three local systemd
units on each node. Database credentials, the admin password and the shared JWT
secrets come from Ambari PASSWORD properties and are never placed in
observations, logs or arguments.
"""

import grp
import hashlib
import json
import os
import platform
import pwd
import re
import shutil
import socket
import stat
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from managed_runtime import no_links, owned_file, reload_units, result, unit
from native_config import ConfigurationError
from observations import atomic_json, platform_identity, unit_observation, validate_request
import maxkey_archive
import maxkey_config as cfg

BACKEND_TIMEOUT = 300
GATEWAY_TIMEOUT = 120
HTTP_TIMEOUT = 15
MAX_HTTP_BODY = 512 * 1024
SCHEMA_IMPORT_TIMEOUT = 900
SCHEMA_WAIT_TIMEOUT = 600
SCHEMA_WAIT_INTERVAL = 2.0
CLUSTER_META_TABLE = "ambari_maxkey_meta"
SCHEMA_READY_KEY = "schema_ready"

def require_platform():
    if platform.system() != "Linux" or platform.machine() not in ("x86_64", "amd64"):
        raise RuntimeError("This MaxKey definition supports only Linux x86_64")
    if platform_identity() != ("rocky", "8"):
        raise RuntimeError("This MaxKey definition supports only Rocky Linux 8")


def sha256(data):
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _scrub(text, secrets=(), limit=800):
    value = str(text)
    for secret in secrets:
        if isinstance(secret, str) and secret:
            value = value.replace(secret, "<redacted>")
    return " ".join(value.split())[:limit]


def _secrets_from_request(request_value):
    parameters = request_value.get("parameters", {}) if isinstance(request_value, dict) else {}
    if not isinstance(parameters, dict):
        return []
    return [
        parameters.get("database_password", ""), parameters.get("admin_password", ""),
        parameters.get("jwt_secret", ""), parameters.get("jwt_refresh_secret", ""),
    ]


def _uid(user):
    return pwd.getpwnam(user).pw_uid


def _gid(group):
    return grp.getgrnam(group).gr_gid


def _ensure_directory(path, user, group, mode):
    path = Path(path)
    no_links(path)
    if path.exists() and not path.is_dir():
        raise RuntimeError("Managed MaxKey path is not a directory: " + str(path))
    path.mkdir(parents=True, exist_ok=True, mode=mode)
    os.chown(str(path), _uid(user), _gid(group))
    os.chmod(str(path), mode)
    return path


def _owned_group_file(path, content, user="root", group="maxkey", mode=0o640):
    path = Path(path)
    no_links(path)
    if not path.parent.is_dir():
        raise RuntimeError("Managed MaxKey directory is missing: " + str(path.parent))
    descriptor, temporary = tempfile.mkstemp(prefix=".ambari-maxkey-", dir=str(path.parent))
    try:
        with os.fdopen(descriptor, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            os.fchown(stream.fileno(), _uid(user), _gid(group))
            stream.write(content.encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, str(path))
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def ensure_account():
    user = "maxkey"
    try:
        account = pwd.getpwnam(user)
    except KeyError:
        account = None
    try:
        group = grp.getgrnam(user)
    except KeyError:
        group = None
    if group is None:
        groupadd = shutil.which("groupadd") or "/usr/sbin/groupadd"
        completed = subprocess.run(
            [groupadd, "-r", user], stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, timeout=60, check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError("Could not create the MaxKey service group")
        try:
            group = grp.getgrnam(user)
        except KeyError:
            raise RuntimeError("The MaxKey service group is missing after creation")
    if account is None:
        useradd = shutil.which("useradd") or "/usr/sbin/useradd"
        completed = subprocess.run(
            [useradd, "-r", "-g", group.gr_name, "-M", "-d", cfg.DEFAULT_DATA_DIRECTORY,
             "-s", "/sbin/nologin", user],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=60, check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError("Could not create the MaxKey service account")
        try:
            account = pwd.getpwnam(user)
        except KeyError:
            raise RuntimeError("The MaxKey service account is missing after creation")
    if account.pw_uid == 0:
        raise RuntimeError("The MaxKey service account must not be root")
    return account.pw_uid, group.gr_gid


def ensure_directories(values):
    ensure_account()
    paths = cfg.layout(values)
    _ensure_directory(cfg.CONFIG_DIR, "root", "maxkey", 0o750)
    _ensure_directory(paths["data"], "root", "maxkey", 0o750)
    _ensure_directory(paths["logs"], "maxkey", "maxkey", 0o750)
    _ensure_directory(paths["secrets"], "root", "root", 0o700)
    for key in ("run", "nginx", "nginx_client_body", "nginx_proxy", "nginx_fastcgi",
                "nginx_uwsgi", "nginx_scgi", "work_backend", "work_mgt", "dump"):
        _ensure_directory(paths[key], "maxkey", "maxkey", 0o750)
    return paths


def check_admin_password(values):
    path = Path(cfg.layout(values)["admin_fingerprint"])
    no_links(path)
    if not path.exists():
        return
    if not path.is_file():
        raise RuntimeError("Managed MaxKey admin fingerprint is not a regular file")
    stored = path.read_text(encoding="utf-8").strip()
    expected = cfg.admin_password_fingerprint(values)
    if stored != expected:
        raise ConfigurationError(
            "maxkey-env/admin_password is applied only when the schema is first "
            "initialized; restore the original value or change the administrator "
            "password in the MaxKey console"
        )


def _write_admin_fingerprint(values):
    path = Path(cfg.layout(values)["admin_fingerprint"])
    expected = cfg.admin_password_fingerprint(values)
    if path.exists():
        check_admin_password(values)
        return
    _write_config_text(path, expected + "\n", "root", "root", 0o600)


def _bcrypt_hash(password):
    try:
        import crypt
    except ImportError:
        raise RuntimeError("Python crypt support is required to hash the MaxKey admin password")
    alphabet = "./ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    salt = "$2a$10$" + "".join(alphabet[byte % 64] for byte in bytearray(os.urandom(22)))
    hashed = crypt.crypt(password, salt)
    if not isinstance(hashed, str) or len(hashed) != 60 or not hashed.startswith("$2a$10$"):
        raise RuntimeError("The platform crypt(3) does not provide bcrypt password hashing")
    return hashed


def _write_config_text(path, content, user, group, mode):
    _owned_group_file(path, content, user, group, mode)


def _configuration_error(values, files, digest, paths):
    try:
        runtime_bytes = Path(paths["runtime"]).read_bytes()
        runtime = json.loads(runtime_bytes.decode("utf-8"))
        current = {
            name: Path(cfg.CONFIG_DIR, name).read_bytes() for name in cfg.CONFIG_FILES
        }
    except (OSError, ValueError) as error:
        return (
            "MaxKey local runtime state is incomplete on %s (%s); run Configure "
            "and start the service" % (values["hostname"], type(error).__name__)
        )
    if (not isinstance(runtime, dict) or runtime.get("service") != cfg.SERVICE
            or runtime.get("service_version") != cfg.VERSION):
        return "MaxKey local runtime state has an unexpected identity; run Configure"
    if runtime.get("configuration_sha256") != digest:
        return "MaxKey has saved configuration that has not been applied; restart the service"
    expected_hashes = {name: sha256(files[name]) for name in cfg.CONFIG_FILES}
    if (current != {name: files[name].encode("utf-8") for name in cfg.CONFIG_FILES}
            or runtime.get("file_sha256") != expected_hashes):
        return (
            "MaxKey configuration files differ from the saved Ambari configuration; "
            "run Configure and restart the service"
        )
    marker_path = Path(paths["marker"])
    try:
        marker = json.loads(marker_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        marker = None
    if (not isinstance(marker, dict) or marker.get("service") != cfg.SERVICE
            or marker.get("service_version") != cfg.VERSION
            or marker.get("configuration_sha256") != digest
            or marker.get("runtime_sha256") != sha256(runtime_bytes)):
        return (
            "MaxKey has not loaded the saved runtime configuration; "
            "start or restart the service"
        )
    return None


def _runtime_document(values, files, digest, jdk):
    return {
        "schema_version": 1,
        "service": cfg.SERVICE,
        "service_version": cfg.VERSION,
        "software_version": cfg.VERSION,
        "maxkey_hosts": values["maxkey_hosts"],
        "bootstrap_host": values["bootstrap_host"],
        "hostname": values["hostname"],
        "gateway_url": values["gateway_url"],
        "ports": {
            "gateway": values["gateway_port"],
            "sign": values["sign_port"],
            "mgt": values["mgt_port"],
        },
        "database": {
            "host": values["database_host"],
            "port": values["database_port"],
            "name": values["database_name"],
            "user": values["database_user"],
        },
        "data_directory": values["data_directory"],
        "log_directory": values["log_directory"],
        "java_home": jdk["java_home"],
        "java_version": jdk["version"],
        "configuration_sha256": digest,
        "file_sha256": {name: sha256(files[name]) for name in cfg.CONFIG_FILES},
    }


def _write_runtime_document(values, files, digest, jdk):
    paths = cfg.layout(values)
    document = _runtime_document(values, files, digest, jdk)
    text = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n"
    owned_file(paths["runtime"], text, "root", 0o600)
    os.chmod(str(paths["runtime"]), 0o600)


def _write_marker(values, digest):
    paths = cfg.layout(values)
    runtime_path = Path(paths["runtime"])
    runtime_bytes = runtime_path.read_bytes()
    marker = {
        "schema_version": 1,
        "service": cfg.SERVICE,
        "service_version": cfg.VERSION,
        "configuration_sha256": digest,
        "runtime_sha256": sha256(runtime_bytes),
    }
    owned_file(paths["marker"], json.dumps(marker, sort_keys=True) + "\n", "root", 0o600)
    os.chmod(str(paths["marker"]), 0o600)


def _app_arguments(values, jdk, jar_name):
    paths = cfg.layout(values)
    return (
        "-Xms%dm -Xmx%dm -XX:MaxMetaspaceSize=512m "
        "-XX:+HeapDumpOnOutOfMemoryError -XX:HeapDumpPath=%s "
        "-Dfile.encoding=UTF-8 -Duser.timezone=Asia/Shanghai "
        "-Djava.security.egd=file:/dev/./urandom -jar %s %s"
        "--spring.config.additional-location=file:/etc/ambari-maxkey/"
        % (values["jvm_min_mb"], values["jvm_max_mb"], str(paths["dump"]),
           str(cfg.APP_HOME / jar_name), "")
    )


def _write_units(values, jdk, paths):
    java_env = {
        "JAVA_HOME": jdk["java_home"],
        "PATH": jdk["java_home"] + "/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "TZ": "Asia/Shanghai",
    }
    unit(cfg.BACKEND_UNIT, "maxkey", jdk["java_binary"], java_env,
         str(paths["work_backend"]),
         _app_arguments(values, jdk, "maxkey-boot.jar"))
    unit(cfg.MGT_UNIT, "maxkey", jdk["java_binary"], java_env,
         str(paths["work_mgt"]),
         _app_arguments(values, jdk, "maxkey-mgt-boot.jar"))
    unit(cfg.GATEWAY_UNIT, "maxkey", cfg.NGINX_BIN,
         {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
          "TZ": "Asia/Shanghai"},
         str(paths["run"]),
         "-c %s -g 'daemon off;'" % (cfg.CONFIG_DIR / cfg.NGINX_CONF))
    reload_units()


def _run_validator(command, timeout=60):
    completed = subprocess.run(
        command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
        check=False,
    )
    output = (completed.stdout or b"") + b"\n" + (completed.stderr or b"")
    return completed.returncode, output.decode("utf-8", "replace")


def _validate_nginx_config(values, content):
    if not os.path.isfile(cfg.NGINX_BIN):
        raise ConfigurationError("nginx binary is not installed: " + cfg.NGINX_BIN)
    runuser = shutil.which("runuser") or "/usr/sbin/runuser"
    if not os.path.isfile(runuser):
        raise ConfigurationError("runuser is required to validate nginx configuration as maxkey")
    check_path = Path(cfg.CONFIG_DIR) / ".nginx-check.conf"
    _write_config_text(check_path, content, "root", "maxkey", 0o640)
    try:
        code, output = _run_validator(
            [runuser, "-u", "maxkey", "--", cfg.NGINX_BIN, "-t", "-c", str(check_path)]
        )
        if code != 0:
            raise ConfigurationError(
                "nginx -t rejected maxkey-gateway-config: " +
                _scrub(output, [values["database_password"], values["admin_password"]], 400)
            )
    finally:
        try:
            check_path.unlink()
        except OSError:
            pass


def _validate_native_configs(values, files):
    _validate_nginx_config(values, files[cfg.NGINX_CONF])


def _write_configuration_files(values, files):
    for name in cfg.CONFIG_FILES:
        _owned_group_file(cfg.CONFIG_DIR / name, files[name], "root", "maxkey", 0o640)


def _prepare_configuration(values, parameters, jdk=None, require_installed=True):
    if jdk is None:
        jdk = cfg.jdk_info(values["java_home"])
    if require_installed:
        try:
            maxkey_archive.verify_app()
        except ValueError as error:
            raise RuntimeError("MaxKey is not installed; run Install first: " + str(error))
    check_admin_password(values)
    paths = ensure_directories(values)
    files, digest = cfg.render_configuration(values, parameters, jdk)
    _validate_native_configs(values, files)
    _write_configuration_files(values, files)
    _write_runtime_document(values, files, digest, jdk)
    _write_units(values, jdk, paths)
    return files, digest, jdk, paths


def _http_get(url, timeout=HTTP_TIMEOUT, limit=MAX_HTTP_BODY):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "http" or not parsed.netloc or parsed.username or parsed.password:
        raise RuntimeError("MaxKey check URL must be a plain HTTP URL")

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None

    request = urllib.request.Request(
        url, headers={"User-Agent": "ambari-maxkey-service-check/1.0", "Accept": "*/*"}
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            body = response.read(limit + 1)
            if len(body) > limit:
                raise RuntimeError("MaxKey endpoint response exceeded its size limit: " + url)
            return response.getcode(), dict(response.headers), body
    except urllib.error.HTTPError as error:
        try:
            error.read(4096)
        except Exception:
            pass
        return error.code, {}, b""
    except (urllib.error.URLError, OSError) as error:
        raise RuntimeError(
            "MaxKey endpoint %s is unreachable (%s)" % (url, type(error).__name__)
        )


def _http_json(url):
    status, _headers, body = _http_get(url)
    if status != 200:
        raise RuntimeError("MaxKey endpoint %s returned HTTP %d" % (url, status))
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise RuntimeError("MaxKey endpoint %s did not return JSON" % url)
    if not isinstance(payload, dict):
        raise RuntimeError("MaxKey endpoint %s returned a non-object JSON response" % url)
    return payload


def _login_initialization(payload, label, url):
    if not isinstance(payload, dict) or type(payload.get("code")) is not int \
            or payload.get("code") != 0:
        raise RuntimeError(
            "MaxKey %s login endpoint %s did not return a successful initialization payload"
            % (label, url)
        )
    data = payload.get("data")
    if not isinstance(data, dict):
        raise RuntimeError(
            "MaxKey %s login endpoint %s returned no initialization data" % (label, url)
        )
    if "captcha" not in data or not isinstance(data.get("inst"), dict):
        raise RuntimeError(
            "MaxKey %s login endpoint %s returned an incomplete initialization payload"
            % (label, url)
        )
    if data.get("captcha") is not None and not isinstance(data.get("captcha"), str):
        raise RuntimeError(
            "MaxKey %s login endpoint %s returned an invalid captcha field" % (label, url)
        )
    state = data.get("state")
    if state is not None and (not isinstance(state, str) or len(state) < 20 or len(state) > 4096):
        raise RuntimeError(
            "MaxKey %s login endpoint %s returned an invalid state field" % (label, url)
        )
    return {"state_present": isinstance(state, str)}


def _check_login_endpoint(host, port, path, label):
    url = "http://%s:%d%s" % (host, port, path)
    payload = _http_json(url)
    details = _login_initialization(payload, label, url)
    return {
        "label": label, "host": host, "port": port, "path": path,
        "http_status": 200, "response_code": 0,
        "state_present": details["state_present"],
    }


def _check_frontend(host, port, path, base_href):
    url = "http://%s:%d%s" % (host, port, path)
    status, headers, body = _http_get(url)
    if status != 200:
        raise RuntimeError("MaxKey frontend %s returned HTTP %d" % (url, status))
    text = body.decode("utf-8", "replace").lower()
    marker = '<base href="%s">' % base_href.lower()
    if marker not in text:
        raise RuntimeError(
            "MaxKey frontend %s did not return the expected %s index document"
            % (url, base_href)
        )
    return {"path": path, "http_status": 200, "base_href": base_href}


def _check_captcha_for_host(host, port):
    path = "/sign/captcha?_allow_anonymous=true&captcha=TEXT"
    url = "http://%s:%d%s" % (host, port, path)
    payload = _http_json(url)
    if type(payload.get("code")) is not int or payload.get("code") != 0:
        raise RuntimeError(
            "MaxKey captcha endpoint %s did not return a successful response" % url
        )
    data = payload.get("data")
    if not isinstance(data, dict):
        raise RuntimeError(
            "MaxKey captcha endpoint %s returned no captcha data" % url
        )
    image = data.get("image")
    if not isinstance(image, str) or len(image) < 32:
        raise RuntimeError(
            "MaxKey captcha endpoint %s returned no captcha image" % url
        )
    state = data.get("state")
    if state is not None and not isinstance(state, str):
        raise RuntimeError(
            "MaxKey captcha endpoint %s returned an invalid state field" % url
        )
    return {
        "path": "/sign/captcha",
        "http_status": 200,
        "response_code": 0,
        "image_present": True,
        "state_present": isinstance(state, str) and len(state) >= 20,
    }


def _check_gateway_health_for_host(host, values):
    port = values["gateway_port"]
    backend = _check_login_endpoint(host, port, "/sign/login/get", "backend")
    management = _check_login_endpoint(host, port, "/maxkey-mgt-api/login/get", "management")
    captcha = _check_captcha_for_host(host, port)
    frontend = _check_frontend(host, port, "/maxkey/", "/maxkey/")
    mgt_frontend = _check_frontend(host, port, "/maxkey-mgt/", "/maxkey-mgt/")
    return {
        "host": host,
        "gateway_url": "http://%s:%d" % (host, port),
        "gateway_port": port,
        "backend_login": backend,
        "management_login": management,
        "captcha": captcha,
        "frontends": [frontend, mgt_frontend],
    }


def _check_gateway_health(values):
    hosts = cfg.assigned_hosts(values)
    results = [_check_gateway_health_for_host(host, values) for host in hosts]
    return {
        "hosts": results,
        "host_count": len(hosts),
        "gateway_port": values["gateway_port"],
    }


def _retry(operation, timeout, message, interval=1.0):
    deadline = time.monotonic() + timeout
    last_error = None
    while time.monotonic() <= deadline:
        try:
            return operation()
        except Exception as error:
            last_error = error
        time.sleep(interval)
    detail = _scrub(str(last_error), [], 400) if last_error is not None else ""
    raise RuntimeError(message + (": " + detail if detail else ""))


def _wait_direct_ready(values):
    def probe():
        _check_login_endpoint("127.0.0.1", values["sign_port"], "/sign/login/get", "backend")
        _check_login_endpoint("127.0.0.1", values["mgt_port"],
                              "/maxkey-mgt-api/login/get", "management")
        return True

    _retry(probe, BACKEND_TIMEOUT,
           "MaxKey backends did not become ready on %s" % values["hostname"], 2.0)


def _wait_gateway_ready(values):
    return _retry(lambda: _check_gateway_health_for_host(values["hostname"], values),
                  GATEWAY_TIMEOUT,
                  "MaxKey gateway did not become ready on %s:%d"
                  % (values["hostname"], values["gateway_port"]), 2.0)


def _mysql_client():
    for name in ("mysql", "mariadb"):
        path = shutil.which(name)
        if path:
            return path
    raise RuntimeError("The mariadb/mysql command-line client is required for the MaxKey schema import")


def _run_schema_import(values, paths):
    client = _mysql_client()
    options = [
        "[client]",
        'host="%s"' % values["database_host"],
        'port=%d' % values["database_port"],
        'user="%s"' % values["database_user"],
        'password="%s"' % values["database_password"],
        "protocol=TCP",
        "",
    ]
    descriptor, cnf_path = tempfile.mkstemp(prefix=".maxkey-client-", dir=str(paths["run"]))
    try:
        os.chmod(cnf_path, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write("\n".join(options))
        command = [
            client, "--defaults-extra-file=" + cnf_path,
            "--default-character-set=utf8mb4", "--connect-timeout=15",
            values["database_name"],
        ]
        with open(str(paths["schema"]), "rb") as schema:
            completed = subprocess.run(
                command, stdin=schema, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                timeout=SCHEMA_IMPORT_TIMEOUT, check=False,
            )
        if completed.returncode != 0:
            output = ((completed.stdout or b"") + b"\n" + (completed.stderr or b"")).decode(
                "utf-8", "replace"
            )
            raise RuntimeError(
                "MaxKey schema import failed on %s:%d: %s"
                % (values["database_host"], values["database_port"],
                   _scrub(output, [values["database_password"]], 500))
            )
    finally:
        try:
            os.unlink(cnf_path)
        except OSError:
            pass


def _database_connect(values, database=True):
    try:
        import pymysql
    except ImportError:
        raise RuntimeError("python3-PyMySQL is required for MaxKey database operations")
    kwargs = {
        "host": values["database_host"],
        "port": values["database_port"],
        "user": values["database_user"],
        "password": values["database_password"],
        "charset": "utf8mb4",
        "connect_timeout": 15,
        "read_timeout": 120,
        "write_timeout": 120,
        "autocommit": True,
    }
    if database:
        kwargs["database"] = values["database_name"]
    try:
        return pymysql.connect(**kwargs)
    except Exception as error:
        raise RuntimeError(
            "OceanBase connection failed on %s:%d: %s"
            % (values["database_host"], values["database_port"],
               _scrub(str(error), [values["database_password"]], 300))
        )


def _sql_identifier(value):
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", value):
        raise RuntimeError("Invalid database identifier")
    return "`" + value + "`"


def _drop_mxk_tables(values):
    connection = _database_connect(values)
    try:
        cursor = connection.cursor()
        cursor.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema=%s",
            (values["database_name"],),
        )
        for row in cursor.fetchall():
            table = row[0] if row else None
            if isinstance(table, str) and re.fullmatch(r"mxk_[A-Za-z0-9_]+", table):
                cursor.execute("DROP TABLE IF EXISTS `" + table + "`")
    finally:
        connection.close()


def _schema_ready(values):
    connection = _database_connect(values)
    try:
        cursor = connection.cursor()
        cursor.execute(
            "SELECT meta_value FROM ambari_maxkey_meta WHERE meta_key=%s",
            (SCHEMA_READY_KEY,),
        )
        row = cursor.fetchone()
    finally:
        connection.close()
    return bool(row and isinstance(row[0], str) and row[0] == cfg.VERSION)


def _wait_for_schema(values, timeout=SCHEMA_WAIT_TIMEOUT, interval=SCHEMA_WAIT_INTERVAL):
    deadline = time.monotonic() + timeout
    last_error = None
    while True:
        try:
            if _schema_ready(values):
                return True
            last_error = RuntimeError("cluster readiness marker is not present")
        except Exception as error:
            last_error = error
        if time.monotonic() >= deadline:
            break
        time.sleep(max(interval, 0.0))
    detail = ""
    if last_error is not None:
        detail = ": " + _scrub(
            str(last_error), [values["database_password"]], 300
        )
    raise RuntimeError(
        "MaxKey schema readiness did not appear within %s seconds on %s; "
        "the bootstrap host %s must import the schema and write %s%s"
        % (timeout, values["hostname"], values["bootstrap_host"],
           CLUSTER_META_TABLE, detail)
    )


def _write_schema_ready(values):
    connection = _database_connect(values)
    try:
        cursor = connection.cursor()
        cursor.execute(
            "CREATE TABLE IF NOT EXISTS ambari_maxkey_meta ("
            "meta_key VARCHAR(64) NOT NULL PRIMARY KEY, "
            "meta_value VARCHAR(255) NOT NULL)"
        )
        cursor.execute(
            "INSERT INTO ambari_maxkey_meta (meta_key, meta_value) VALUES (%s, %s) "
            "ON DUPLICATE KEY UPDATE meta_value=%s",
            (SCHEMA_READY_KEY, cfg.VERSION, cfg.VERSION),
        )
    finally:
        connection.close()


def _set_admin_password(values, paths, fresh_schema):
    fingerprint_path = Path(paths["admin_fingerprint"])
    if fingerprint_path.exists():
        check_admin_password(values)
        return
    connection = _database_connect(values)
    try:
        cursor = connection.cursor()
        cursor.execute("SELECT password FROM mxk_userinfo WHERE username=%s", ("admin",))
        row = cursor.fetchone()
        if not row:
            raise RuntimeError("MaxKey schema does not contain an admin account")
        current = row[0]
        if not fresh_schema and current != "{plain}maxkey":
            _write_admin_fingerprint(values)
            return
        hashed = "{bcrypt}" + _bcrypt_hash(values["admin_password"])
        cursor.execute(
            "UPDATE mxk_userinfo SET password=%s WHERE username=%s", (hashed, "admin")
        )
        cursor.execute(
            "SELECT COUNT(*) FROM mxk_userinfo WHERE username=%s AND password LIKE %s",
            ("admin", "{bcrypt}%"),
        )
        verified = cursor.fetchone()
        if not verified or verified[0] != 1:
            raise RuntimeError("MaxKey admin password was not persisted")
    finally:
        connection.close()
    _write_admin_fingerprint(values)


def _ensure_schema(values, paths):
    name = values["database_name"]
    bootstrap_host = values["bootstrap_host"]
    if values["hostname"] != bootstrap_host:
        _wait_for_schema(values)
        _set_admin_password(values, paths, False)
        return {
            "database": name, "created": False, "schema_imported": False,
            "role": "peer", "bootstrap_host": bootstrap_host,
        }
    db = _sql_identifier(name)
    connection = _database_connect(values, database=False)
    created = False
    try:
        cursor = connection.cursor()
        cursor.execute(
            "SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME=%s",
            (name,),
        )
        exists = cursor.fetchone() is not None
        if not exists:
            try:
                cursor.execute(
                    "CREATE DATABASE " + db +
                    " CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"
                )
                created = True
            except Exception as error:
                raise RuntimeError(
                    "OceanBase database %s does not exist and database_user cannot create "
                    "it; pre-create it or grant CREATE DATABASE: %s"
                    % (name, _scrub(str(error), [values["database_password"]], 300))
                )
    finally:
        connection.close()

    connection = _database_connect(values, database=True)
    try:
        cursor = connection.cursor()
        cursor.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema=%s",
            (name,),
        )
        tables = [row[0] for row in cursor.fetchall() if row]
    finally:
        connection.close()
    mxk_tables = [table for table in tables if isinstance(table, str) and table.startswith("mxk_")]
    has_schema = "mxk_userinfo" in tables
    if not has_schema:
        if mxk_tables:
            raise RuntimeError(
                "OceanBase database %s contains MaxKey tables but no mxk_userinfo; "
                "refusing to overwrite existing data" % name
            )
        try:
            _run_schema_import(values, paths)
        except Exception:
            try:
                _drop_mxk_tables(values)
            except Exception:
                pass
            raise
        connection = _database_connect(values, database=True)
        try:
            cursor = connection.cursor()
            cursor.execute(
                "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=%s "
                "AND table_name=%s", (name, "mxk_userinfo"),
            )
            verified = cursor.fetchone()
        finally:
            connection.close()
        if not verified or verified[0] != 1:
            raise RuntimeError("MaxKey schema import did not create mxk_userinfo")
        _set_admin_password(values, paths, True)
    else:
        _set_admin_password(values, paths, False)
    _write_schema_ready(values)
    return {
        "database": name, "created": created, "schema_imported": not has_schema,
        "role": "bootstrap", "bootstrap_host": bootstrap_host,
    }


def _port_available(port):
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind(("0.0.0.0", port))
        return True
    except OSError:
        return False
    finally:
        probe.close()


def _wait_ports_free(values, timeout=30):
    ports = (values["gateway_port"], values["sign_port"], values["mgt_port"])
    deadline = time.monotonic() + timeout
    while time.monotonic() <= deadline:
        if all(_port_available(port) for port in ports):
            return
        time.sleep(1.0)
    busy = [port for port in ports if not _port_available(port)]
    raise RuntimeError(
        "MaxKey ports are already in use on %s: %s"
        % (values["hostname"], ", ".join(str(port) for port in busy))
    )


def _observe_unit(name):
    return unit_observation(name, None)


def _require_all_active(values):
    observed = {}
    for name in cfg.UNIT_ORDER:
        try:
            item = _observe_unit(name)
        except Exception as error:
            raise RuntimeError(
                "MaxKey systemd unit %s could not be observed on %s (%s)"
                % (name, values["hostname"], type(error).__name__)
            )
        if item.get("active_state") != "active":
            raise RuntimeError(
                "MaxKey systemd unit %s is not active on %s (state %s)"
                % (name, values["hostname"], item.get("active_state"))
            )
        observed[name] = item
    return observed


def _start_unit(name):
    observed = unit_observation(name, "start")
    if observed.get("active_state") != "active":
        raise RuntimeError("MaxKey systemd unit %s did not become active" % name)
    return observed


def _stop_all(values):
    results = []
    errors = []
    for name in reversed(cfg.UNIT_ORDER):
        try:
            try:
                current = _observe_unit(name)
            except Exception:
                results.append({"unit": name, "active_state": "inactive", "job": {}})
                continue
            if current.get("active_state") == "inactive":
                results.append(current)
            else:
                results.append(unit_observation(name, "stop"))
        except Exception as error:
            errors.append("%s: %s" % (name, _scrub(str(error), [], 200)))
    if errors:
        raise RuntimeError("Failed to stop MaxKey units: " + "; ".join(errors))
    return results


def stop_service(values):
    units = _stop_all(values)
    return {
        "host": values["hostname"],
        "assigned_hosts": cfg.assigned_hosts(values),
        "units": units,
        "data_preserved": True,
    }


def status_service(values):
    units = _require_all_active(values)
    return {
        "host": values["hostname"],
        "assigned_hosts": cfg.assigned_hosts(values),
        "units": {name: item.get("active_state") for name, item in units.items()},
    }


def _check_database(values):
    name = values["database_name"]
    connection = _database_connect(values)
    try:
        cursor = connection.cursor()
        cursor.execute(
            "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=%s "
            "AND table_name IN (%s, %s)",
            (name, "mxk_userinfo", CLUSTER_META_TABLE),
        )
        schema = cursor.fetchone()
        cursor.execute(
            "SELECT COUNT(*) FROM ambari_maxkey_meta WHERE meta_key=%s AND meta_value=%s",
            (SCHEMA_READY_KEY, cfg.VERSION),
        )
        marker = cursor.fetchone()
        cursor.execute(
            "SELECT COUNT(*) FROM mxk_userinfo WHERE username=%s AND password LIKE %s",
            ("admin", "{bcrypt}%"),
        )
        admin = cursor.fetchone()
    finally:
        connection.close()
    if (not schema or schema[0] != 2 or not marker or marker[0] != 1
            or not admin or admin[0] != 1):
        raise RuntimeError(
            "MaxKey database check failed on %s:%d: schema, readiness marker or "
            "admin password state is unexpected"
            % (values["database_host"], values["database_port"])
        )
    return {
        "database": name,
        "host": values["database_host"],
        "port": values["database_port"],
        "schema_present": True,
        "schema_ready": True,
        "admin_password_initialized": True,
    }


def _nginx_version():
    if not os.path.isfile(cfg.NGINX_BIN):
        raise RuntimeError("nginx binary is not installed: " + cfg.NGINX_BIN)
    completed = subprocess.run(
        [cfg.NGINX_BIN, "-v"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        timeout=15, check=False,
    )
    text = ((completed.stdout or b"") + b"\n" + (completed.stderr or b"")).decode(
        "utf-8", "replace"
    )
    match = re.search(r"nginx/([0-9][0-9A-Za-z._-]*)", text)
    if completed.returncode != 0 or not match:
        raise RuntimeError("Unable to determine the installed nginx version")
    return match.group(1)


def install_service(values):
    app = maxkey_archive.install_app(values["source_url"], values["sql_source_url"])
    jdk = cfg.jdk_info(values["java_home"])
    if not os.path.isfile(cfg.NGINX_BIN):
        raise RuntimeError("nginx binary is not installed: " + cfg.NGINX_BIN)
    paths = ensure_directories(values)
    return {
        "host": values["hostname"],
        "assigned_hosts": cfg.assigned_hosts(values),
        "bootstrap_host": values["bootstrap_host"],
        "software": {"name": "MaxKey", "version": cfg.VERSION, "license": cfg.SOFTWARE_LICENSE},
        "app": app,
        "jdk": jdk,
        "database": {
            "host": values["database_host"],
            "port": values["database_port"],
            "name": values["database_name"],
            "user": values["database_user"],
        },
        "directories": {
            "data": str(paths["data"]),
            "logs": str(paths["logs"]),
            "config": str(cfg.CONFIG_DIR),
        },
    }


def configure_service(values, parameters):
    files, digest, jdk, paths = _prepare_configuration(values, parameters)
    applied = _configuration_error(values, files, digest, paths) is None
    return {
        "host": values["hostname"],
        "assigned_hosts": cfg.assigned_hosts(values),
        "bootstrap_host": values["bootstrap_host"],
        "gateway_url": values["gateway_url"],
        "ports": {
            "gateway": values["gateway_port"],
            "sign": values["sign_port"],
            "mgt": values["mgt_port"],
        },
        "database": {
            "host": values["database_host"],
            "port": values["database_port"],
            "name": values["database_name"],
        },
        "configuration_sha256": digest,
        "configuration_applied": applied,
        "data_directory": values["data_directory"],
        "log_directory": values["log_directory"],
    }


def service_check(values, parameters):
    hosts = cfg.assigned_hosts(values)
    local = values["hostname"] in hosts
    try:
        jdk = cfg.jdk_info(values["java_home"])
    except (ValueError, OSError, subprocess.SubprocessError):
        if local:
            raise
        jdk = {
            "java_home": values["java_home"] or "/usr/lib/jvm",
            "version": "unknown",
            "java_binary": "",
        }
    files, digest = cfg.render_configuration(values, parameters, jdk)
    local_observation = None
    if local:
        check_admin_password(values)
        maxkey_archive.verify_app()
        problem = _configuration_error(values, files, digest, cfg.layout(values))
        if problem:
            raise RuntimeError(problem + " on " + values["hostname"])
        units = _require_all_active(values)
        local_observation = {
            "host": values["hostname"],
            "units": {name: item.get("active_state") for name, item in units.items()},
            "jdk_version": jdk["version"],
            "software_version": cfg.VERSION,
        }
    database = _check_database(values)
    endpoints = _check_gateway_health(values)
    return {
        "assigned_hosts": hosts,
        "bootstrap_host": values["bootstrap_host"],
        "host": values["hostname"],
        "gateway_url": values["gateway_url"],
        "ports": {
            "gateway": values["gateway_port"],
            "sign": values["sign_port"],
            "mgt": values["mgt_port"],
        },
        "software_version": cfg.VERSION,
        "jdk_version": jdk["version"],
        "configuration_sha256": digest,
        "configuration_applied": True,
        "endpoints": endpoints,
        "database": database,
        "local_verification": local_observation,
        "local": local,
    }


def version_info(values):
    app = maxkey_archive.verify_app()
    jdk = cfg.jdk_info(values["java_home"])
    return {
        "host": values["hostname"],
        "assigned_hosts": cfg.assigned_hosts(values),
        "bootstrap_host": values["bootstrap_host"],
        "gateway_url": values["gateway_url"],
        "software": {"name": "MaxKey", "version": cfg.VERSION,
                     "license": cfg.SOFTWARE_LICENSE},
        "database": {
            "kind": "OceanBase external (MySQL protocol)",
            "host": values["database_host"],
            "port": values["database_port"],
            "name": values["database_name"],
        },
        "jdk": jdk,
        "nginx_version": _nginx_version(),
        "app": app,
    }


def start_service(values, parameters):
    jdk = cfg.jdk_info(values["java_home"])
    try:
        maxkey_archive.verify_app()
    except ValueError as error:
        raise RuntimeError("MaxKey is not installed; run Install first: " + str(error))
    check_admin_password(values)
    parts = _prepare_configuration(values, parameters, jdk=jdk, require_installed=False)
    files, digest, jdk, paths = parts
    current_error = _configuration_error(values, files, digest, paths)
    if current_error is None:
        try:
            units = _require_all_active(values)
            endpoints = _check_gateway_health_for_host(values["hostname"], values)
            database = _check_database(values)
        except Exception:
            pass
        else:
            return {
                "host": values["hostname"],
                "assigned_hosts": cfg.assigned_hosts(values),
                "bootstrap_host": values["bootstrap_host"],
                "gateway_url": values["gateway_url"],
                "configuration_sha256": digest,
                "configuration_applied": True,
                "restarted": False,
                "jdk_version": jdk["version"],
                "units": {name: item.get("active_state") for name, item in units.items()},
                "endpoints": endpoints,
                "database": database,
            }
    _stop_all(values)
    try:
        _wait_ports_free(values)
        database = _ensure_schema(values, paths)
        _start_unit(cfg.BACKEND_UNIT)
        _start_unit(cfg.MGT_UNIT)
        _wait_direct_ready(values)
        _start_unit(cfg.GATEWAY_UNIT)
        endpoints = _wait_gateway_ready(values)
        _check_database(values)
        _write_marker(values, digest)
        problem = _configuration_error(values, files, digest, paths)
        if problem:
            raise RuntimeError(problem)
        return {
            "host": values["hostname"],
            "assigned_hosts": cfg.assigned_hosts(values),
            "bootstrap_host": values["bootstrap_host"],
            "gateway_url": values["gateway_url"],
            "configuration_sha256": digest,
            "configuration_applied": True,
            "restarted": True,
            "jdk_version": jdk["version"],
            "units": {name: "active" for name in cfg.UNIT_ORDER},
            "endpoints": endpoints,
            "database": database,
        }
    except Exception:
        try:
            _stop_all(values)
        except Exception:
            pass
        raise


def execute(request_value):
    action = request_value["action"]
    parameters = request_value["parameters"]
    values = cfg.settings(parameters)
    require_platform()
    if action == "check":
        return service_check(values, parameters)
    hosts = cfg.assigned_hosts(values)
    if values["hostname"] not in hosts:
        raise RuntimeError(
            "MaxKey action %s must run on an assigned MAXKEY_SERVER host (%s), not %s"
            % (action, ", ".join(hosts), values["hostname"])
        )
    if action == "install":
        return install_service(values)
    if action == "configure":
        return configure_service(values, parameters)
    if action == "start":
        return start_service(values, parameters)
    if action == "stop":
        return stop_service(values)
    if action == "status":
        return status_service(values)
    if action == "version":
        return version_info(values)
    raise ValueError("Unsupported MaxKey operation: " + str(action))


def main():
    import sys
    request_value = validate_request(
        json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    )
    try:
        observed = execute(request_value)
        value = result(request_value, "APPLIED", observed)
    except Exception as error:
        observation = {"error_type": type(error).__name__}
        message = _scrub(str(error), _secrets_from_request(request_value))
        if message:
            observation["error"] = message
        if isinstance(error, ConfigurationError):
            observation["configuration_error"] = message
        value = result(request_value, "UNRESOLVED", observation)
        atomic_json(sys.argv[2], value)
        raise SystemExit(1)
    atomic_json(sys.argv[2], value)


if __name__ == "__main__":
    main()

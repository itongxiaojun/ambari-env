"""Ambari OceanBase Community Edition observer lifecycle runtime.

Installs the pinned OceanBase CE 4.4.2.3 EL8 x86_64 RPM payload, renders the
native observer parameter file, supervises one observer per host with a
systemd unit and bootstraps/checks the OceanBase cluster over the MySQL
protocol. Credentials are only read from the Ambari request and are never
written to files, logs or structured observations.
"""

import hashlib
import json
import os
import platform
import pwd
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

from managed_runtime import directory, no_links, owned_file, reload_units, result
from observations import atomic_json, platform_identity, unit_observation, validate_request
import oceanbase_config as cfg

INSTALL_TIMEOUT = 3600
PORT_TIMEOUT = 180
CLUSTER_TIMEOUT = 300
BOOTSTRAP_IO_TIMEOUT = 300


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _safe_error(error, secret=None):
    text = "%s: %s" % (type(error).__name__, error)
    if secret:
        text = text.replace(secret, "***")
    return text[:400]


def _error_code(error):
    try:
        code = error.args[0]
        if isinstance(code, int):
            return code
    except Exception:
        pass
    return None


def _sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def require_platform():
    if platform.system() != "Linux" or platform.machine() not in ("x86_64", "amd64"):
        raise RuntimeError("This OceanBase definition supports only Linux x86_64")
    identity = platform_identity()
    if identity != ("rocky", "8"):
        raise RuntimeError("This OceanBase definition supports only Rocky Linux 8")


def resolve_ip(host):
    try:
        infos = socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_STREAM)
    except socket.gaierror as error:
        raise RuntimeError(
            "OceanBase host %s does not resolve: %s" % (host, _safe_error(error))
        )
    addresses = sorted(set(item[4][0] for item in infos))
    if len(addresses) != 1:
        raise RuntimeError(
            "OceanBase host %s must resolve to exactly one IPv4 address, got %d"
            % (host, len(addresses))
        )
    return addresses[0]


def _all_ips(hosts):
    return dict((host, resolve_ip(host)) for host in hosts)


def _bootstrap_sql(entries):
    clauses = []
    for zone, ip, rpc_port in entries:
        clauses.append("ZONE '%s' SERVER '%s:%d'" % (zone, ip, rpc_port))
    return "ALTER SYSTEM BOOTSTRAP " + ", ".join(clauses)


def _rs_list(values, ips):
    return ";".join(
        "%s:%d:%d" % (ips[host], values["rpc_port"], values["mysql_port"])
        for host in values["observer_hosts"]
    )


class _NoBadRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlsplit(newurl)
        if (parsed.scheme not in {"http", "https"} or parsed.username
                or parsed.password):
            raise ValueError("Software URL redirected outside a plain HTTP(S) URL")
        return super(_NoBadRedirect, self).redirect_request(
            req, fp, code, msg, headers, newurl
        )


def _download(url, target):
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme not in {"http", "https"} or not parsed.netloc
            or parsed.username or parsed.password or parsed.query or parsed.fragment):
        raise RuntimeError("OceanBase source_url must be a plain HTTP(S) URL without credentials, query or fragment")
    digest = hashlib.sha256()
    count = 0
    target = Path(target)
    try:
        opener = urllib.request.build_opener(_NoBadRedirect)
        request = urllib.request.Request(
            url, headers={"User-Agent": "ambari-mpack-oceanbase/1.0"}
        )
        with opener.open(request, timeout=120) as response:
            final = urllib.parse.urlsplit(response.geturl())
            if final.scheme not in {"http", "https"}:
                raise RuntimeError("OceanBase download redirected outside HTTP(S)")
            with target.open("xb") as stream:
                while True:
                    block = response.read(1024 * 1024)
                    if not block:
                        break
                    count += len(block)
                    if count > cfg.SOURCE_SIZE:
                        raise RuntimeError("OceanBase RPM exceeds its pinned size")
                    stream.write(block)
                    digest.update(block)
                stream.flush()
                os.fsync(stream.fileno())
    except Exception:
        try:
            target.unlink()
        except OSError:
            pass
        raise
    if count != cfg.SOURCE_SIZE:
        target.unlink()
        raise RuntimeError(
            "OceanBase RPM size differs from its pinned size: got %d, expected %d"
            % (count, cfg.SOURCE_SIZE)
        )
    if digest.hexdigest() != cfg.SOURCE_SHA256:
        target.unlink()
        raise RuntimeError("OceanBase RPM differs from its pinned SHA-256")
    return count


def _extract_rpm(rpm_path, staging):
    with open(os.devnull, "wb") as devnull:
        producer = subprocess.Popen(
            ["rpm2cpio", str(rpm_path)], stdout=subprocess.PIPE, stderr=devnull
        )
        try:
            consumer = subprocess.Popen(
                ["cpio", "-idm", "--quiet"], stdin=producer.stdout,
                stdout=devnull, stderr=subprocess.PIPE, cwd=str(staging)
            )
        except OSError as error:
            producer.kill()
            raise RuntimeError("cpio is required to install OceanBase: " + _safe_error(error))
        producer.stdout.close()
        try:
            _, consumer_error = consumer.communicate(timeout=INSTALL_TIMEOUT)
        except subprocess.TimeoutExpired:
            consumer.kill()
            producer.kill()
            raise RuntimeError("OceanBase RPM extraction timed out")
        producer_code = producer.wait()
    if producer_code != 0 or consumer.returncode != 0:
        detail = (consumer_error or b"").decode("utf-8", "replace").strip()[-300:]
        raise RuntimeError("OceanBase RPM extraction failed: " + detail)


def _verify_home_binary(home):
    binary = Path(home) / cfg.BINARY_RELATIVE_PATH
    if binary.is_symlink() or not binary.is_file():
        raise RuntimeError("OceanBase observer binary is missing: " + str(binary))
    if binary.stat().st_size != cfg.BINARY_SIZE:
        raise RuntimeError("OceanBase observer binary size differs from the pinned build")
    if _sha256_file(binary) != cfg.BINARY_SHA256:
        raise RuntimeError("OceanBase observer binary differs from the pinned SHA-256")
    return binary


def _read_receipt(required=True):
    path = cfg.RECEIPT
    if path.is_symlink() or not path.is_file():
        if required:
            raise RuntimeError(
                "OceanBase is not installed: missing managed receipt " + str(path)
            )
        return None
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        if required:
            raise RuntimeError("OceanBase install receipt is unreadable")
        return None
    try:
        ok = (
            isinstance(document, dict)
            and document.get("schema_version") == 1
            and document.get("service") == cfg.SERVICE
            and document.get("version") == cfg.VERSION
            and document.get("source_sha256") == cfg.SOURCE_SHA256
            and document.get("source_size") == cfg.SOURCE_SIZE
            and document.get("binary_sha256") == cfg.BINARY_SHA256
            and document.get("binary_size") == cfg.BINARY_SIZE
            and document.get("home") == str(cfg.HOME)
        )
    except Exception:
        ok = False
    if not ok:
        if required:
            raise RuntimeError("OceanBase install receipt does not match this package version")
        return None
    try:
        _verify_home_binary(cfg.HOME)
    except Exception:
        if required:
            raise
        return None
    return {
        "version": document["version"],
        "software": "OceanBase Database Community Edition",
        "rpm_sha256": document["source_sha256"],
        "rpm_size": document["source_size"],
        "binary_path": str(cfg.BINARY),
        "binary_sha256": document["binary_sha256"],
        "binary_size": document["binary_size"],
        "home": document["home"],
    }


def _check_unmanaged():
    candidates = (
        "/home/admin/oceanbase/bin/observer",
        "/usr/local/oceanbase/bin/observer",
        "/etc/systemd/system/oceanbase.service",
        "/usr/lib/systemd/system/oceanbase.service",
        "/usr/lib/systemd/system/oceanbase-ce.service",
    )
    for name in candidates:
        path = Path(name)
        if path.exists() or path.is_symlink():
            raise RuntimeError(
                "An unmanaged OceanBase installation was found at %s; this package will not take it over"
                % name
            )


def _make_root_traversable():
    account = pwd.getpwnam("oceanbase")
    no_links(cfg.ROOT)
    os.chown(str(cfg.ROOT), 0, account.pw_gid)
    os.chmod(str(cfg.ROOT), 0o750)


def _ensure_root():
    root = cfg.ROOT
    no_links(root)
    if root.exists():
        if not root.is_dir():
            raise RuntimeError("Managed OceanBase root is not a directory")
        marker = root / cfg.OWNERSHIP_MARKER
        if marker.is_symlink():
            raise RuntimeError("Managed OceanBase ownership marker is a symlink")
        if not marker.is_file():
            try:
                entries = list(root.iterdir())
            except OSError as error:
                raise RuntimeError("Cannot inspect OceanBase root: " + _safe_error(error))
            if entries:
                raise RuntimeError(
                    "Refusing to manage non-empty directory without an ownership marker: "
                    + str(root)
                )
            owned_file(marker, "ambari-oceanbase\n", user="root", mode=0o640)
    else:
        root.mkdir(parents=True, mode=0o750)
        os.chmod(str(root), 0o750)
        owned_file(root / cfg.OWNERSHIP_MARKER, "ambari-oceanbase\n",
                   user="root", mode=0o640)
    _make_root_traversable()


def _ensure_data_directories(values):
    data = Path(values["data_directory"])
    no_links(data)
    if data.exists():
        if not data.is_dir():
            raise RuntimeError("OceanBase data path is not a directory: " + str(data))
        marker = data / cfg.DATA_MARKER
        if not marker.is_file():
            try:
                entries = list(data.iterdir())
            except OSError as error:
                raise RuntimeError("Cannot inspect OceanBase data directory: " + _safe_error(error))
            if entries:
                raise RuntimeError(
                    "Refusing to adopt a non-empty OceanBase data directory without its marker: "
                    + str(data)
                )
    directory(data, "oceanbase", 0o750)
    marker = data / cfg.DATA_MARKER
    if marker.is_symlink() or not marker.is_file():
        owned_file(marker, "ambari-oceanbase-data\n", user="oceanbase", mode=0o640)
    store = data / "store"
    directory(store, "oceanbase", 0o750)
    for name in ("clog", "slog", "ilog", "sstable"):
        directory(store / name, "oceanbase", 0o750)
    return {
        "data_root": str(data),
        "store": str(store),
        "directories": ["clog", "slog", "ilog", "sstable"],
    }


def _ensure_runtime_directories(values):
    _ensure_root()
    if not cfg.HOME.is_dir() or cfg.HOME.is_symlink():
        raise RuntimeError("OceanBase software home is missing; reinstall the package")
    account = pwd.getpwnam("oceanbase")
    no_links(cfg.HOME)
    os.chown(str(cfg.HOME), 0, account.pw_gid)
    os.chmod(str(cfg.HOME), 0o1775)
    for name in ("etc", "log", "run", "audit", "wallet"):
        directory(cfg.HOME / name, "oceanbase", 0o750)
    return _ensure_data_directories(values)


def _expected_configuration(values, parameters):
    content, options, options_string, digest = cfg.render_configuration(parameters, values)
    ips = _all_ips(values["observer_hosts"])
    hostname = values["hostname"]
    local_zone = values["zones"][hostname]
    local_ip = ips[hostname]
    rs_list = _rs_list(values, ips)
    bootstrap_sql = _bootstrap_sql(
        [(values["zones"][host], ips[host], values["rpc_port"])
         for host in values["observer_hosts"]]
    )
    runtime_document = {
        "schema_version": 1,
        "service": cfg.SERVICE,
        "version": cfg.VERSION,
        "hostname": hostname,
        "local_ip": local_ip,
        "zone": local_zone,
        "observer_hosts": list(values["observer_hosts"]),
        "zones": values["zones"],
        "host_ips": ips,
        "cluster_name": values["cluster_name"],
        "cluster_id": values["cluster_id"],
        "mysql_port": values["mysql_port"],
        "rpc_port": values["rpc_port"],
        "data_directory": values["data_directory"],
        "options": options,
        "options_string": options_string,
        "rs_list": rs_list,
        "bootstrap_sql": bootstrap_sql,
        "config_sha256": digest,
    }
    runtime_text = json.dumps(runtime_document, sort_keys=True, indent=2) + "\n"
    unit_text = "\n".join([
        "[Unit]",
        "Description=Ambari managed OceanBase Database observer",
        "After=network-online.target",
        "Wants=network-online.target",
        "",
        "[Service]",
        "Type=simple",
        "User=oceanbase",
        "Group=oceanbase",
        "WorkingDirectory=" + str(cfg.HOME),
        "ExecStart=%s -N -I %s -z %s -p %d -P %d -d %s -r %s -n %s -c %d -o %s" % (
            cfg.BINARY, local_ip, local_zone, values["mysql_port"],
            values["rpc_port"], str(Path(values["data_directory"]) / "store"),
            rs_list, values["cluster_name"], values["cluster_id"], options_string,
        ),
        "Restart=no",
        "LimitNOFILE=655350",
        "TimeoutStopSec=120",
        "KillMode=control-group",
        "SuccessExitStatus=143",
        "UMask=0027",
        "",
    ])
    return {
        "content": content,
        "options": options,
        "options_string": options_string,
        "digest": digest,
        "ips": ips,
        "local_ip": local_ip,
        "local_zone": local_zone,
        "rs_list": rs_list,
        "bootstrap_sql": bootstrap_sql,
        "runtime_document": runtime_document,
        "runtime_text": runtime_text,
        "unit_text": unit_text,
    }


def _systemd_state():
    return unit_observation(cfg.UNIT, None)


def _reset_failed_unit():
    import dbus
    bus = dbus.SystemBus()
    try:
        manager = dbus.Interface(
            bus.get_object("org.freedesktop.systemd1", "/org/freedesktop/systemd1"),
            "org.freedesktop.systemd1.Manager",
        )
        manager.ResetFailedUnit(cfg.UNIT)
    finally:
        bus.close()


def _configuration_staged(expected):
    if cfg.RUNTIME.is_symlink() or not cfg.RUNTIME.is_file():
        return False
    try:
        document = json.loads(cfg.RUNTIME.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return (isinstance(document, dict)
            and document.get("config_sha256") == expected["digest"]
            and document.get("hostname") == expected["runtime_document"]["hostname"])


def _configuration_applied(values, expected):
    if not _configuration_staged(expected):
        return False
    if cfg.MARKER.is_symlink() or not cfg.MARKER.is_file():
        return False
    try:
        marker = json.loads(cfg.MARKER.read_text(encoding="utf-8"))
        runtime_bytes = cfg.RUNTIME.read_bytes()
    except (OSError, ValueError):
        return False
    if not isinstance(marker, dict):
        return False
    if marker.get("config_sha256") != expected["digest"]:
        return False
    if marker.get("runtime_sha256") != hashlib.sha256(runtime_bytes).hexdigest():
        return False
    try:
        return _systemd_state().get("active_state") == "active"
    except Exception:
        return False


def _port_open(host, port, timeout=1.0):
    candidate = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    candidate.settimeout(timeout)
    try:
        return candidate.connect_ex((host, port)) == 0
    finally:
        candidate.close()


def _wait_ports(ips, port, timeout):
    deadline = time.monotonic() + timeout
    pending = list(ips)
    while pending and time.monotonic() < deadline:
        pending = [ip for ip in pending if not _port_open(ip, port, 0.5)]
        if pending:
            time.sleep(1)
    return pending


def _wait_local_observer(ip, port, timeout):
    deadline = time.monotonic() + timeout
    state = {}
    while time.monotonic() < deadline:
        if _port_open(ip, port, 0.5):
            return
        try:
            state = _systemd_state()
        except Exception:
            state = {}
        if state.get("active_state") in ("failed", "inactive"):
            raise RuntimeError(
                "OceanBase systemd unit is %s after start; inspect journalctl -u %s"
                % (state.get("active_state"), cfg.UNIT)
            )
        time.sleep(1)
    raise RuntimeError(
        "OceanBase SQL port %d did not start listening on %s within %d seconds "
        "(unit state=%s); inspect journalctl -u %s"
        % (port, ip, timeout, state.get("active_state", "unknown"), cfg.UNIT)
    )


def _port_free(port):
    candidate = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        candidate.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        candidate.bind(("0.0.0.0", port))
        return True
    except OSError:
        return False
    finally:
        candidate.close()


def _connect(ip, values, password, timeout=5, io_timeout=60):
    import pymysql
    return pymysql.connect(
        host=ip, port=values["mysql_port"], user="root", password=password,
        connect_timeout=timeout, read_timeout=io_timeout, write_timeout=io_timeout,
        autocommit=True,
    )


def _mysql_version(connection):
    with connection.cursor() as cursor:
        cursor.execute("SELECT VERSION()")
        row = cursor.fetchone()
    if not row or not isinstance(row[0], str):
        raise RuntimeError("OceanBase returned no version string")
    return row[0]


def _server_rows(connection):
    with connection.cursor() as cursor:
        cursor.execute("SELECT * FROM oceanbase.DBA_OB_SERVERS")
        columns = [item[0].upper() for item in cursor.description]
        raw_rows = cursor.fetchall()
    rows = []
    for raw in raw_rows:
        row = dict(zip(columns, raw))
        required = ("SVR_IP", "SVR_PORT", "ZONE", "SQL_PORT", "STATUS",
                    "WITH_ROOTSERVER", "BUILD_VERSION")
        for key in required:
            if key not in row:
                raise RuntimeError("OceanBase DBA_OB_SERVERS lacks column " + key)
        rows.append(row)
    return rows


def _verify_server_rows(rows, values, ips):
    expected = set()
    for host in values["observer_hosts"]:
        expected.add((ips[host], values["rpc_port"], values["zones"][host]))
    observed = set()
    root_servers = 0
    details = []
    for row in rows:
        try:
            entry = (str(row["SVR_IP"]), int(row["SVR_PORT"]), str(row["ZONE"]))
        except (TypeError, ValueError):
            raise RuntimeError("OceanBase DBA_OB_SERVERS returned invalid server identity")
        observed.add(entry)
        if str(row["STATUS"]).upper() != "ACTIVE":
            raise RuntimeError(
                "OceanBase server %s:%s in zone %s is %s, not ACTIVE"
                % (entry[0], entry[1], entry[2], row["STATUS"])
            )
        if int(row["SQL_PORT"]) != values["mysql_port"]:
            raise RuntimeError(
                "OceanBase server %s reports SQL port %s, expected %d"
                % (entry[0], row["SQL_PORT"], values["mysql_port"])
            )
        build = str(row.get("BUILD_VERSION") or "")
        if cfg.VERSION not in build:
            raise RuntimeError(
                "OceanBase server %s reports an unexpected build version" % entry[0]
            )
        is_root = str(row["WITH_ROOTSERVER"]).upper() == "YES"
        if is_root:
            root_servers += 1
        details.append({
            "svr_ip": entry[0], "svr_port": entry[1], "zone": entry[2],
            "sql_port": int(row["SQL_PORT"]), "status": str(row["STATUS"]),
            "with_rootserver": bool(is_root), "build_version": build[:200],
        })
    if observed != expected:
        missing = sorted(expected - observed)
        unexpected = sorted(observed - expected)
        raise RuntimeError(
            "OceanBase cluster membership differs from the Ambari assignment; missing=%s unexpected=%s"
            % (missing, unexpected)
        )
    if root_servers < 1:
        raise RuntimeError(
            "OceanBase cluster has no root server replica; at least one is required"
        )
    if len(values["observer_hosts"]) == 1 and root_servers != 1:
        raise RuntimeError(
            "Single-node OceanBase cluster must have exactly one root server, observed %d"
            % root_servers
        )
    return details


def _normalize_parameter(value, data_type=""):
    text = str(value).strip()
    if text.lower() in ("true", "false"):
        return text.lower()
    if data_type.upper() == "CAPACITY" or text[:1].isdigit():
        match = None
        if text and text[-1:].upper() in ("K", "M", "G", "T"):
            match = text[:-1] + text[-1:].upper()
        else:
            match = text
        try:
            units = {"K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4}
            if match and match[:-1].isdigit() and match[-1:] in units:
                return int(match[:-1]) * units[match[-1]]
            return int(text)
        except (TypeError, ValueError):
            pass
    return text


def _verify_live_parameters(connection, values, options, ips):
    names = list(options.keys()) + ["cluster", "cluster_id"]
    placeholders = ",".join(["%s"] * len(names))
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT SVR_IP, SVR_PORT, NAME, VALUE, DATA_TYPE "
            "FROM oceanbase.GV$OB_PARAMETERS WHERE NAME IN (" + placeholders + ")",
            tuple(names),
        )
        raw_rows = cursor.fetchall()
    observed = {}
    types = {}
    for svr_ip, svr_port, name, value, data_type in raw_rows:
        observed[(str(svr_ip), int(svr_port), str(name))] = str(value)
        types[(str(svr_ip), int(svr_port), str(name))] = str(data_type or "")
    expected = dict(options)
    expected["cluster"] = values["cluster_name"]
    expected["cluster_id"] = str(values["cluster_id"])
    checked = 0
    for host in values["observer_hosts"]:
        ip = ips[host]
        for name in sorted(expected):
            key = (ip, values["rpc_port"], name)
            if key not in observed:
                raise RuntimeError(
                    "OceanBase parameter %s is missing on %s; the saved configuration is not applied"
                    % (name, host)
                )
            wanted = _normalize_parameter(expected[name], types.get(key, ""))
            actual = _normalize_parameter(observed[key], types.get(key, ""))
            if wanted != actual:
                raise RuntimeError(
                    "OceanBase parameter %s on %s is %s, expected %s; restart the service to apply the saved configuration"
                    % (name, host, observed[key], expected[name])
                )
            checked += 1
    return checked


def _wait_cluster(ip, values, ips, timeout=CLUSTER_TIMEOUT):
    deadline = time.monotonic() + timeout
    last = "no connection attempt completed"
    while time.monotonic() < deadline:
        try:
            connection = _connect(ip, values, values["root_password"], timeout=3)
        except Exception as error:
            last = _safe_error(error, values["root_password"])
            time.sleep(2)
            continue
        try:
            rows = _server_rows(connection)
            details = _verify_server_rows(rows, values, ips)
            return connection, details
        except Exception as error:
            last = _safe_error(error, values["root_password"])
            connection.close()
            time.sleep(2)
    raise RuntimeError(
        "OceanBase cluster on %s did not become ready within %d seconds: %s"
        % (values["hostname"], timeout, last)
    )


def _wait_empty_cluster(ip, values, ips, timeout=CLUSTER_TIMEOUT):
    deadline = time.monotonic() + timeout
    last = "no connection attempt completed"
    while time.monotonic() < deadline:
        try:
            connection = _connect(ip, values, "", timeout=3)
        except Exception as error:
            last = _safe_error(error)
            time.sleep(2)
            continue
        try:
            rows = _server_rows(connection)
            details = _verify_server_rows(rows, values, ips)
            return connection, details
        except Exception as error:
            last = _safe_error(error)
            connection.close()
            time.sleep(2)
    raise RuntimeError(
        "OceanBase initial cluster on %s did not become ready within %d seconds: %s"
        % (values["hostname"], timeout, last)
    )


def _bootstrap_cluster(values, ips):
    hostname = values["hostname"]
    local_ip = ips[hostname]
    coordinator = values["observer_hosts"][0] == hostname
    if not coordinator:
        connection, details = _wait_cluster(local_ip, values, ips)
        connection.close()
        return "follower", details

    pending = _wait_ports(ips.values(), values["mysql_port"], CLUSTER_TIMEOUT)
    if pending:
        raise RuntimeError(
            "OceanBase bootstrap coordinator %s did not see every assigned host listening; "
            "start tasks may still be running, retry START. Pending hosts: %s"
            % (hostname, ", ".join(sorted(
                host for host, ip in ips.items() if ip in pending)))
        )

    password = values["root_password"]
    deadline = time.monotonic() + CLUSTER_TIMEOUT
    last = "no connection attempt completed"
    while time.monotonic() < deadline:
        password_error = None
        empty_error = None
        authenticated = None
        empty_connection = None
        try:
            authenticated = _connect(local_ip, values, password, timeout=5)
        except Exception as error:
            password_error = error
        if authenticated is not None:
            try:
                authenticated.close()
            except Exception:
                pass
            connection, details = _wait_cluster(local_ip, values, ips)
            connection.close()
            return "bootstrap_coordinator", details

        try:
            empty_connection = _connect(
                local_ip, values, "", timeout=5, io_timeout=BOOTSTRAP_IO_TIMEOUT
            )
        except Exception as error:
            empty_error = error
        if empty_connection is not None:
            try:
                bootstrapped = False
                try:
                    _verify_server_rows(_server_rows(empty_connection), values, ips)
                    bootstrapped = True
                except Exception:
                    bootstrapped = False
                if not bootstrapped:
                    with empty_connection.cursor() as cursor:
                        cursor.execute("SET SESSION ob_query_timeout=1000000000")
                        try:
                            cursor.execute(_bootstrap_sql(
                                [(values["zones"][host], ips[host], values["rpc_port"])
                                 for host in values["observer_hosts"]]
                            ))
                        except Exception as error:
                            text = str(error).lower()
                            reconnect_after = (
                                "already" in text or "bootstrap" in text
                                or "lost connection" in text or "timed out" in text
                            )
                            if not reconnect_after:
                                raise RuntimeError(
                                    "OceanBase bootstrap failed on %s: %s"
                                    % (hostname, _safe_error(error, password))
                                )
            finally:
                try:
                    empty_connection.close()
                except Exception:
                    pass
            ready_connection, details = _wait_empty_cluster(local_ip, values, ips)
            try:
                with ready_connection.cursor() as cursor:
                    cursor.execute(
                        "ALTER USER 'root'@'%%' IDENTIFIED BY %s", (password,)
                    )
            finally:
                try:
                    ready_connection.close()
                except Exception:
                    pass
            connection, details = _wait_cluster(local_ip, values, ips)
            connection.close()
            return "bootstrap_coordinator", details

        if _error_code(password_error) == 1045 and _error_code(empty_error) == 1045:
            raise RuntimeError(
                "OceanBase on %s cannot authenticate with the configured root_password or the "
                "empty bootstrap password. Password changes after bootstrap require an explicit "
                "rotation. initial=%s empty=%s"
                % (hostname, _safe_error(password_error, password),
                   _safe_error(empty_error, password))
            )
        try:
            state = _systemd_state()
        except Exception:
            state = {}
        if state.get("active_state") in ("failed", "inactive"):
            raise RuntimeError(
                "OceanBase systemd unit is %s while waiting for login readiness; inspect journalctl -u %s"
                % (state.get("active_state"), cfg.UNIT)
            )
        last = "initial=%s empty=%s" % (
            _safe_error(password_error, password), _safe_error(empty_error, password)
        )
        time.sleep(2)
    raise RuntimeError(
        "OceanBase on %s did not become ready for bootstrap within %d seconds: %s"
        % (hostname, CLUSTER_TIMEOUT, last)
    )

def install(values, parameters):
    require_platform()
    _check_unmanaged()
    _ensure_root()
    existing = _read_receipt(required=False)
    if existing is not None:
        directories = _ensure_runtime_directories(values)
        return {
            "software_version": cfg.VERSION,
            "idempotent": True,
            "software": existing,
            "directories": directories,
        }
    rpm_path = None
    staging = None
    try:
        descriptor, rpm_name = tempfile.mkstemp(
            prefix=".oceanbase-rpm-", suffix=".rpm", dir=str(cfg.ROOT)
        )
        os.close(descriptor)
        os.unlink(rpm_name)
        rpm_path = Path(rpm_name)
        staging = Path(tempfile.mkdtemp(prefix=".staging-", dir=str(cfg.ROOT)))
        _download(values["source_url"], rpm_path)
        _extract_rpm(rpm_path, staging)
        package = staging / cfg.RPM_PAYLOAD_PREFIX
        if not package.is_dir():
            raise RuntimeError("OceanBase RPM did not contain " + cfg.RPM_PAYLOAD_PREFIX)
        _verify_home_binary(package)
        if cfg.HOME.exists() or cfg.HOME.is_symlink():
            if cfg.HOME.is_symlink() or not cfg.HOME.is_dir():
                raise RuntimeError("Managed OceanBase home is not a directory")
            shutil.rmtree(str(cfg.HOME))
        shutil.move(str(package), str(cfg.HOME))
        directories = _ensure_runtime_directories(values)
        receipt = {
            "schema_version": 1,
            "service": cfg.SERVICE,
            "software": "OceanBase Database Community Edition",
            "version": cfg.VERSION,
            "home": str(cfg.HOME),
            "source_url": values["source_url"],
            "source_sha256": cfg.SOURCE_SHA256,
            "source_size": cfg.SOURCE_SIZE,
            "binary_sha256": cfg.BINARY_SHA256,
            "binary_size": cfg.BINARY_SIZE,
            "installed_at": _now(),
        }
        owned_file(cfg.RECEIPT, json.dumps(receipt, sort_keys=True, indent=2) + "\n",
                   user="root", mode=0o640)
        return {
            "software_version": cfg.VERSION,
            "idempotent": False,
            "software": {
                "version": cfg.VERSION,
                "software": "OceanBase Database Community Edition",
                "rpm_sha256": cfg.SOURCE_SHA256,
                "rpm_size": cfg.SOURCE_SIZE,
                "binary_path": str(cfg.BINARY),
                "binary_sha256": cfg.BINARY_SHA256,
                "binary_size": cfg.BINARY_SIZE,
                "home": str(cfg.HOME),
            },
            "directories": directories,
        }
    finally:
        for path in (rpm_path, staging):
            if path is None:
                continue
            try:
                if path.is_dir():
                    shutil.rmtree(str(path))
                elif path.exists():
                    path.unlink()
            except OSError:
                pass


def configure(values, parameters):
    _read_receipt(required=True)
    require_platform()
    expected = _expected_configuration(values, parameters)
    _ensure_runtime_directories(values)
    directory(cfg.ETC, "root", 0o750)
    owned_file(cfg.OPTIONS_FILE, expected["content"], user="root", mode=0o640)
    owned_file(cfg.RUNTIME, expected["runtime_text"], user="root", mode=0o640)
    owned_file(cfg.UNIT_PATH, expected["unit_text"], user="root", mode=0o644)
    reload_units()
    return {
        "host": values["hostname"],
        "zone": expected["local_zone"],
        "observer_hosts": list(values["observer_hosts"]),
        "cluster_name": values["cluster_name"],
        "cluster_id": values["cluster_id"],
        "mysql_port": values["mysql_port"],
        "rpc_port": values["rpc_port"],
        "config_sha256": expected["digest"],
        "options_count": len(expected["options"]),
        "configuration_applied": _configuration_applied(values, expected),
    }


def start(values, parameters):
    _read_receipt(required=True)
    require_platform()
    expected = _expected_configuration(values, parameters)
    _ensure_runtime_directories(values)
    if not _configuration_staged(expected):
        raise RuntimeError("OceanBase configuration is not staged; run Configure first")
    if cfg.UNIT_PATH.is_symlink() or not cfg.UNIT_PATH.is_file():
        raise RuntimeError("OceanBase systemd unit is missing; run Configure first")
    if cfg.UNIT_PATH.read_text(encoding="utf-8") != expected["unit_text"]:
        raise RuntimeError("OceanBase systemd unit differs from the saved configuration")

    state = _systemd_state()
    if state.get("active_state") != "active":
        for port in (values["mysql_port"], values["rpc_port"]):
            if not _port_free(port):
                raise RuntimeError(
                    "OceanBase port %d on %s is already in use by another process"
                    % (port, values["hostname"])
                )
        try:
            unit_observation(cfg.UNIT, "start")
        except Exception as error:
            raise RuntimeError(
                "OceanBase systemd unit failed to start: %s; inspect journalctl -u %s"
                % (_safe_error(error), cfg.UNIT)
            )
    _wait_local_observer(expected["local_ip"], values["mysql_port"], PORT_TIMEOUT)
    role, details = _bootstrap_cluster(values, expected["ips"])
    marker = {
        "schema_version": 1,
        "service": cfg.SERVICE,
        "version": cfg.VERSION,
        "hostname": values["hostname"],
        "zone": expected["local_zone"],
        "config_sha256": expected["digest"],
        "runtime_sha256": hashlib.sha256(expected["runtime_text"].encode("utf-8")).hexdigest(),
        "role": role,
        "started_at": _now(),
    }
    owned_file(cfg.MARKER, json.dumps(marker, sort_keys=True, indent=2) + "\n",
               user="root", mode=0o640)
    return {
        "host": values["hostname"],
        "zone": expected["local_zone"],
        "observer_hosts": list(values["observer_hosts"]),
        "role": role,
        "cluster_servers": details,
        "config_sha256": expected["digest"],
        "configuration_applied": _configuration_applied(values, expected),
        "software_version": cfg.VERSION,
    }


def stop(values, parameters):
    stop_error = None
    try:
        unit_observation(cfg.UNIT, "stop")
    except Exception as error:
        stop_error = error
    deadline = time.monotonic() + 120
    observation = None
    while time.monotonic() < deadline:
        try:
            state = _systemd_state()
        except Exception as error:
            state = {"active_state": "unknown"}
            state_error = error
        else:
            state_error = None
        if state.get("active_state") in ("inactive", "failed"):
            if state.get("active_state") == "failed":
                try:
                    _reset_failed_unit()
                    state = _systemd_state()
                except Exception as error:
                    raise RuntimeError(
                        "OceanBase observer stopped but failed state could not be cleared: "
                        + _safe_error(error)
                    )
            observation = state
            break
        time.sleep(1)
    if observation is None:
        raise RuntimeError(
            "OceanBase systemd unit did not stop within 120 seconds (state=%s, stop_error=%s)"
            % (state.get("active_state", "unknown"),
               _safe_error(stop_error) if stop_error else "none")
        )
    if cfg.MARKER.exists() or cfg.MARKER.is_symlink():
        if cfg.MARKER.is_symlink() or not cfg.MARKER.is_file():
            raise RuntimeError("OceanBase start marker is not a regular file")
        cfg.MARKER.unlink()
    return {
        "systemd": observation,
        "data_preserved": True,
        "configuration_applied": False,
    }


def status(values, parameters):
    observation = _systemd_state()
    if observation.get("active_state") != "active":
        raise RuntimeError("OceanBase systemd unit is not active")
    expected = _expected_configuration(values, parameters)
    return {
        "systemd": observation,
        "host": values["hostname"],
        "configuration_applied": _configuration_applied(values, expected),
    }


def version(values, parameters):
    software = _read_receipt(required=True)
    require_platform()
    answer = {
        "software_version": cfg.VERSION,
        "software": software,
    }
    try:
        state = _systemd_state()
    except Exception:
        state = {"active_state": "unknown"}
    if state.get("active_state") == "active":
        expected = _expected_configuration(values, parameters)
        try:
            connection = _connect(expected["local_ip"], values, values["root_password"], timeout=5)
            try:
                answer["sql_version"] = _mysql_version(connection)
            finally:
                connection.close()
            answer["service_active"] = True
        except Exception as error:
            raise RuntimeError(
                "OceanBase installed build is present but the running service version query failed: "
                + _safe_error(error, values["root_password"])
            )
    else:
        answer["service_active"] = False
    return answer


def check(values, parameters):
    require_platform()
    expected = _expected_configuration(values, parameters)
    ips = expected["ips"]
    hosts = list(values["observer_hosts"])
    local_verification = False
    if values["hostname"] in hosts:
        _read_receipt(required=True)
        state = _systemd_state()
        if state.get("active_state") != "active":
            raise RuntimeError(
                "OceanBase systemd unit is not active on assigned host %s" % values["hostname"]
            )
        if not _configuration_applied(values, expected):
            raise RuntimeError(
                "OceanBase on %s has saved configuration that has not been applied; restart the service"
                % values["hostname"]
            )
        local_verification = True

    checked_hosts = []
    first_connection = None
    try:
        for host in hosts:
            ip = ips[host]
            try:
                connection = _connect(ip, values, values["root_password"], timeout=8)
            except Exception as error:
                raise RuntimeError(
                    "OceanBase service check could not connect to assigned host %s (%s:%d): %s"
                    % (host, ip, values["mysql_port"], _safe_error(error, values["root_password"]))
                )
            if first_connection is None:
                first_connection = connection
            try:
                observed_version = _mysql_version(connection)
                if "OceanBase" not in observed_version or cfg.VERSION not in observed_version:
                    raise RuntimeError(
                        "OceanBase on %s reports version %s, expected %s"
                        % (host, observed_version[:120], cfg.VERSION)
                    )
                rows = _server_rows(connection)
                details = _verify_server_rows(rows, values, ips)
            except Exception as error:
                connection.close()
                raise RuntimeError(
                    "OceanBase check failed on assigned host %s: %s"
                    % (host, _safe_error(error, values["root_password"]))
                )
            self_row = [item for item in details if item["svr_ip"] == ip]
            if len(self_row) != 1:
                connection.close()
                raise RuntimeError(
                    "OceanBase on %s does not report itself in DBA_OB_SERVERS" % host
                )
            checked_hosts.append({
                "host": host,
                "ip": ip,
                "sql_version": observed_version[:120],
                "zone": self_row[0]["zone"],
                "status": self_row[0]["status"],
                "with_rootserver": self_row[0]["with_rootserver"],
            })
            if connection is not first_connection:
                connection.close()
        checked_parameters = _verify_live_parameters(
            first_connection, values, expected["options"], ips
        )
    finally:
        if first_connection is not None:
            try:
                first_connection.close()
            except Exception:
                pass
    return {
        "assigned_hosts": hosts,
        "hosts": checked_hosts,
        "cluster_name": values["cluster_name"],
        "cluster_id": values["cluster_id"],
        "mysql_port": values["mysql_port"],
        "rpc_port": values["rpc_port"],
        "config_sha256": expected["digest"],
        "configuration_applied": True,
        "parameters_checked": checked_parameters,
        "local_verification": local_verification,
    }


def execute(action, parameters):
    require_platform()
    values = cfg.settings(parameters)
    if action == "install":
        return install(values, parameters)
    if action == "configure":
        return configure(values, parameters)
    if action == "start":
        return start(values, parameters)
    if action == "stop":
        return stop(values, parameters)
    if action == "status":
        return status(values, parameters)
    if action == "version":
        return version(values, parameters)
    if action == "check":
        return check(values, parameters)
    raise ValueError("Unsupported OceanBase operation: " + str(action))


def main():
    import sys
    request = validate_request(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    try:
        observed = execute(request["action"], request["parameters"])
        value = result(request, "APPLIED", observed)
    except Exception as error:
        observation = {"error_type": type(error).__name__}
        message = str(error).strip()
        if message:
            observation["configuration_error"] = message[:800]
        value = result(request, "UNRESOLVED", observation)
        atomic_json(sys.argv[2], value)
        raise SystemExit(1)
    atomic_json(sys.argv[2], value)


if __name__ == "__main__":
    main()

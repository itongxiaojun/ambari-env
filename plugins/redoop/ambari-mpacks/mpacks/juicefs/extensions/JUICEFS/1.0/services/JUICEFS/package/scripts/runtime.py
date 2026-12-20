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
import platform
import pwd
import re
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

from managed_runtime import (directory, host_value, no_links, owned_file,
                             reload_units, result, unit)
from observations import (atomic_json, observer_python, platform_identity,
                          unit_observation, validate_request)
from native_config import ConfigurationError, content
from juicefs_archive import digest_file, install_archive, verify_install

VERSION = "1.4.2"
BUILD_VERSION = "1.4.2+2026-10-22.46af7af"
SOURCE_URL = "https://github.com/juicedata/juicefs/releases/download/v1.4.2/juicefs-1.4.2-linux-amd64.tar.gz"
SOURCE_SHA256 = "79648a0a67145bf42ca4e8336578c13a5bbc9a0bd34df340b3b93dac1e975247"
SOURCE_SHA512 = "6911e13b9f1297ff9fb27b279e6701bc9ca05c64e07e6114e21ba66c0e9ce41262f6e18e43805d48b45869dae02b621667498594507cdfc0398290e413c078f6"
CHECKSUMS_URL = "https://github.com/juicedata/juicefs/releases/download/v1.4.2/checksums.txt"
CHECKSUMS_SHA256 = "b2ce3a5fa0cb2a2f45c58c0cc41f01f9cc9b0f990fdf8a6a4c8eaff4d0aa4baa"
BINARY_SHA256 = "6d450d3c151b6affede364d9a198d2505111b0612a5fb4d31613444c635174cc"
REQUIRED_FILES = ("juicefs", "LICENSE")

HOME = Path("/opt/ambari-mpacks/juicefs") / VERSION
BINARY = HOME / "juicefs"
PROBE = HOME / "ambari-check" / "probe.py"
CONF = Path("/etc/juicefs/ambari")
RUNTIME = CONF / "runtime.json"
MARKER = CONF / "started.json"
VOLUME_RECORD = CONF / "volume.json"
UNIT = "ambari-juicefs.service"
DATA = Path("/var/lib/juicefs")
FUSE_CONF = Path("/etc/fuse.conf")

DEFAULT_OPTIONS = """# JuiceFS FUSE mount options. Use a comma-separated list; '#' starts a comment.
# "allow_other" lets users other than the service account access the mount.
allow_other
"""

META_SCHEMES = {"redis", "rediss", "unix", "mysql", "postgres", "sqlite3",
                "tikv", "etcd", "fdb", "badger"}
LOCAL_META_SCHEMES = {"sqlite3", "badger", "unix"}
META_PASSWORD_SCHEMES = {"redis", "rediss", "unix", "mysql", "postgres"}
STORAGE_TYPES = {"file", "s3", "minio", "hdfs"}
MOUNT_POINT_ROOTS = ("/mnt/", "/srv/", "/var/lib/juicefs/")
CACHE_ROOTS = ("/var/lib/juicefs/", "/var/cache/juicefs/")
EXACT_OPTIONS = {
    "allow_other", "default_permissions", "noatime", "nodiratime", "sync", "async",
    "kernel_cache", "auto_cache", "use_ino", "nonempty", "writeback_cache",
    "async_dio", "dirsync",
}
RUNUSER_CANDIDATES = ("/usr/sbin/runuser", "/sbin/runuser", "/usr/bin/runuser", "/bin/runuser")
SECRET_VALUES = set()
# The volume metadata carries an Ambari ownership tag so that every host in a
# shared-metadata deployment can recognise a volume created by this pack.
OWNER_TAG_KEY = "ambari-mpacks-juicefs-volume"
OWNER_TAG_WAIT_SECONDS = 30


class CheckFailure(Exception):
    def __init__(self, observation):
        self.observation = observation


def _remember(*values):
    for value in values:
        if isinstance(value, str) and value:
            SECRET_VALUES.add(value)


def _safe_message(text, limit=512):
    text = str(text)
    text = re.sub(r"(://[^/@\s]*):[^@/\s]+@", r"\1:***@", text)
    for value in sorted(SECRET_VALUES, key=len, reverse=True):
        if value:
            text = text.replace(value, "***")
    text = " ".join(text.split())
    if len(text) > limit:
        text = text[:limit]
    return text


def _scrub(value):
    if isinstance(value, str):
        return _safe_message(value, 4096)
    if isinstance(value, dict):
        return {key: _scrub(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_scrub(item) for item in value]
    return value


def _detail_line(text):
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    for line in reversed(lines):
        if "FATAL" in line or "ERROR" in line:
            return line
    return lines[-1] if lines else ""


def _text(parameters, name, required=False, default=""):
    value = parameters.get(name, default)
    if value is None:
        raise ConfigurationError("Missing configuration property: " + name)
    if not isinstance(value, str):
        raise ConfigurationError("Configuration property must be text: " + name)
    if required and not value.strip():
        raise ConfigurationError("Configuration property is required: " + name)
    return value


def _no_placeholder(value, name):
    if any(token in value for token in ("{{", "}}", "${", "%{")):
        raise ConfigurationError("Unresolved configuration placeholder: " + name)


def _managed_path(value, name, roots):
    _no_placeholder(value, name)
    if (not isinstance(value, str) or not re.fullmatch(r"/[A-Za-z0-9_./-]+", value)
            or ".." in Path(value).parts
            or not any(value.startswith(root) for root in roots)
            or value.rstrip("/") in {root.rstrip("/") for root in roots}):
        raise ConfigurationError("Invalid managed path: " + name)
    return str(Path(value))


def _same_host(left, right):
    left = left.lower()
    right = right.lower()
    return left == right or left.split(".")[0] == right.split(".")[0]


def _host_list(value):
    if not isinstance(value, str) or not value.strip():
        raise ConfigurationError("Missing JUICEFS_CLIENT host assignment")
    hosts = value.split(",")
    if len(hosts) != len(set(hosts)):
        raise ConfigurationError("Duplicate JUICEFS_CLIENT host assignment")
    for host in hosts:
        host_value(host)
    return sorted(hosts)


def _url_parts(value, name):
    if "://" not in value:
        raise ConfigurationError("Invalid URL: " + name)
    scheme, rest = value.split("://", 1)
    authority, separator, path = rest.partition("/")
    userinfo, at, hostpart = authority.rpartition("@")
    if at and ":" in userinfo:
        raise ConfigurationError("Credentials must not be embedded in " + name
                                 + "; use the protected credential properties")
    if hostpart.startswith("(") and hostpart.endswith(")"):
        hostpart = hostpart[1:-1]
    return scheme, hostpart, ("/" + path) if separator else ""


def _query_keys(value):
    without_fragment = value.split("#", 1)[0]
    if "?" not in without_fragment:
        return []
    query = without_fragment.split("?", 1)[1]
    return [part.split("=", 1)[0].lower() for part in query.split("&") if part]


def _reject_credential_query(value, name):
    for key in _query_keys(value):
        if (any(word in key for word in ("password", "secret", "token", "credential",
                                         "access-key", "secret-key"))
                or key == "tls-insecure-skip-verify"):
            raise ConfigurationError("Credentials or insecure TLS switches must not be embedded in " + name)


def _metadata_identity(value, hosts):
    _no_placeholder(value, "metadata_url")
    if any(character.isspace() for character in value):
        raise ConfigurationError("Invalid whitespace in metadata_url")
    scheme, hostpart, path = _url_parts(value, "metadata_url")
    if scheme != scheme.lower() or scheme not in META_SCHEMES:
        raise ConfigurationError("Unsupported JuiceFS metadata engine: " + scheme)
    if len(hosts) > 1 and scheme in LOCAL_META_SCHEMES:
        raise ConfigurationError("Local metadata engine cannot be shared by multiple hosts: " + scheme)
    if scheme in {"sqlite3", "badger"}:
        if hostpart or "?" in value or "#" in value:
            raise ConfigurationError("Local JuiceFS metadata URL must be an absolute path")
        local = _managed_path(path, "metadata_url path", ("/var/lib/juicefs/",))
        return scheme, local
    if scheme == "unix":
        if hostpart or "?" in value or "#" in value:
            raise ConfigurationError("Unix-socket metadata URL must be an absolute path")
        local = _managed_path(path, "metadata_url path",
                              ("/run/", "/var/run/", "/var/lib/juicefs/"))
        return scheme, local
    if not hostpart:
        raise ConfigurationError("JuiceFS metadata URL requires a host")
    if len(hosts) > 1:
        lowered = hostpart.lower()
        if ("localhost" in lowered or "127.0.0.1" in lowered or "[::1]" in lowered):
            raise ConfigurationError("JuiceFS metadata URL must not point at localhost for multiple hosts")
    _reject_credential_query(value, "metadata_url")
    return scheme, None


def _bucket_identity(storage, value):
    _no_placeholder(value, "bucket")
    if any(character.isspace() for character in value):
        raise ConfigurationError("Invalid whitespace in bucket")
    if storage == "file":
        if "://" in value:
            raise ConfigurationError("File storage bucket must be a directory path")
        return _managed_path(value, "bucket", ("/var/lib/juicefs/",))
    if storage == "hdfs":
        if "@" in value or "?" in value or "#" in value:
            raise ConfigurationError("Invalid HDFS bucket URL")
        if not re.fullmatch(r"(hdfs://)?[A-Za-z0-9_.:,\[\]-]+(/[A-Za-z0-9_./-]*)?", value):
            raise ConfigurationError("Invalid HDFS bucket address")
        if ".." in value.split("/"):
            raise ConfigurationError("Invalid HDFS bucket path")
        return value.rstrip("/")
    if "://" not in value:
        raise ConfigurationError("Object storage bucket must be an HTTP(S) URL")
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ConfigurationError("Invalid object storage bucket URL")
    if parsed.username is not None or parsed.password is not None or parsed.fragment:
        raise ConfigurationError("Credentials or fragments must not be embedded in bucket")
    _reject_credential_query(value, "bucket")
    return parsed._replace(path=parsed.path.rstrip("/")).geturl()


def _source_url(parameters):
    value = _text(parameters, "source_url")
    if not value:
        return ""
    _no_placeholder(value, "source_url")
    if any(character.isspace() for character in value):
        raise ConfigurationError("Invalid whitespace in source_url")
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ConfigurationError("source_url must be an HTTPS URL")
    if parsed.username is not None or parsed.password is not None or parsed.fragment:
        raise ConfigurationError("source_url must not contain credentials or a fragment")
    _reject_credential_query(value, "source_url")
    return value


def _credential_value(value, name):
    if not isinstance(value, str) or len(value) > 4096:
        raise ConfigurationError("Invalid credential property: " + name)
    if any(character in value for character in ("\x00", "\r", "\n")):
        raise ConfigurationError("Invalid control character in credential property: " + name)
    return value


def settings(parameters):
    if not isinstance(parameters, dict):
        raise ConfigurationError("Invalid JuiceFS service parameters")
    role = parameters.get("component")
    if role not in {"client", "check"}:
        raise ConfigurationError("Unknown JuiceFS component")
    hostname = host_value(parameters.get("hostname"))
    hosts = _host_list(_text(parameters, "client_hosts", required=True))
    if not any(_same_host(hostname, host) for host in hosts):
        raise ConfigurationError("Current host is not assigned to JUICEFS_CLIENT")
    metadata_url = _text(parameters, "metadata_url", required=True)
    scheme, metadata_path = _metadata_identity(metadata_url, hosts)
    metadata_password = _credential_value(_text(parameters, "metadata_password"), "metadata_password")
    if metadata_password and scheme not in META_PASSWORD_SCHEMES:
        raise ConfigurationError("metadata_password is not supported by metadata engine: " + scheme)
    volume_name = _text(parameters, "volume_name", required=True)
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", volume_name):
        raise ConfigurationError("Invalid JuiceFS volume name")
    storage = _text(parameters, "storage", required=True)
    if storage not in STORAGE_TYPES:
        raise ConfigurationError("Unsupported JuiceFS storage type: " + storage)
    bucket = _bucket_identity(storage, _text(parameters, "bucket", required=True))
    access_key = _credential_value(_text(parameters, "access_key"), "access_key")
    secret_key = _credential_value(_text(parameters, "secret_key"), "secret_key")
    if storage == "file" and (access_key or secret_key):
        raise ConfigurationError("File storage does not accept access_key or secret_key")
    if storage == "hdfs" and secret_key:
        raise ConfigurationError("HDFS storage accepts only a username in access_key")
    if storage in {"s3", "minio"} and bool(access_key) != bool(secret_key):
        raise ConfigurationError("S3 or MinIO credentials require both access_key and secret_key")
    if storage == "hdfs" and access_key and not re.fullmatch(r"[A-Za-z0-9_.-]{1,255}", access_key):
        raise ConfigurationError("Invalid HDFS username in access_key")
    if len(hosts) > 1 and storage == "file":
        raise ConfigurationError("File object storage cannot be shared by multiple JUICEFS_CLIENT hosts")
    mount_point = _managed_path(_text(parameters, "mount_point", required=True), "mount_point",
                                MOUNT_POINT_ROOTS)
    cache_dir = _managed_path(_text(parameters, "cache_dir", required=True), "cache_dir", CACHE_ROOTS)
    hadoop_conf_dir = _text(parameters, "hadoop_conf_dir", default="/etc/hadoop/conf")
    if hadoop_conf_dir:
        hadoop_conf_dir = _managed_path(hadoop_conf_dir, "hadoop_conf_dir", ("/etc/", "/opt/"))
    adopt = _text(parameters, "adopt_existing_volume", default="false").strip().lower()
    if adopt not in {"true", "false"}:
        raise ConfigurationError("adopt_existing_volume must be true or false")
    source_url = _source_url(parameters)
    _remember(metadata_password, access_key, secret_key)
    return {"role": role, "host": hostname, "client_hosts": hosts,
            "client_hosts_text": ",".join(hosts), "metadata_url": metadata_url,
            "metadata_engine": scheme, "metadata_path": metadata_path,
            "metadata_password": metadata_password, "volume_name": volume_name,
            "storage": storage, "bucket": bucket, "access_key": access_key,
            "secret_key": secret_key, "mount_point": mount_point, "cache_dir": cache_dir,
            "hadoop_conf_dir": hadoop_conf_dir, "adopt_existing_volume": adopt == "true",
            "source_url": source_url}


def parse_mount_options(text):
    if not isinstance(text, str) or "\x00" in text:
        raise ConfigurationError("Invalid JuiceFS mount option document")
    _no_placeholder(text, "juicefs-options")
    options = []
    seen = set()
    for line in text.splitlines():
        content_line = line.split("#", 1)[0]
        for token in re.split(r"[,\s]+", content_line):
            if not token or token in seen:
                continue
            if token in EXACT_OPTIONS:
                seen.add(token)
                options.append(token)
                continue
            match = re.fullmatch(r"max_(read|write|readahead)=([0-9]+)", token)
            if match and 4096 <= int(match.group(2)) <= 1 << 30:
                seen.add(token)
                options.append(token)
                continue
            if token in {"ro", "readonly", "read-only", "allow_root"}:
                raise ConfigurationError("Unsupported JuiceFS mount option: " + token)
            raise ConfigurationError("Unsupported JuiceFS mount option: " + token)
    return options


def runtime_configuration(parameters):
    selected = settings(parameters)
    options = parse_mount_options(content(parameters, "juicefs-options", DEFAULT_OPTIONS))
    runtime = {
        "schema_version": 1,
        "binary": str(BINARY),
        "metadata_url": selected["metadata_url"],
        "metadata_password": selected["metadata_password"],
        "volume_name": selected["volume_name"],
        "storage": selected["storage"],
        "bucket": selected["bucket"],
        "access_key": selected["access_key"],
        "secret_key": selected["secret_key"],
        "mount_point": selected["mount_point"],
        "cache_dir": selected["cache_dir"],
        "mount_options": ",".join(options),
        "allow_other": "allow_other" in options,
        "hadoop_conf_dir": selected["hadoop_conf_dir"] if selected["storage"] == "hdfs" else "",
    }
    return selected, runtime, options


def runtime_text(runtime):
    return json.dumps(runtime, sort_keys=True)


def runtime_bytes(runtime):
    return runtime_text(runtime).encode("utf-8")


def configuration_sha256():
    return hashlib.sha256(RUNTIME.read_bytes()).hexdigest()


def marker_observation():
    try:
        marker = json.loads(MARKER.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if (not isinstance(marker, dict) or type(marker.get("schema_version")) is not int
            or marker["schema_version"] != 1):
        return None
    digest = marker.get("runtime_sha256")
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        return None
    mount_point = marker.get("mount_point")
    volume_name = marker.get("volume_name")
    if mount_point is not None:
        if not isinstance(mount_point, str):
            return None
        try:
            mount_point = _managed_path(mount_point, "started.json mount_point", MOUNT_POINT_ROOTS)
        except ConfigurationError:
            return None
    if volume_name is not None:
        if not isinstance(volume_name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", volume_name):
            return None
    return {"runtime_sha256": digest, "mount_point": mount_point, "volume_name": volume_name}


def configuration_applied():
    marker = marker_observation()
    if marker is None:
        return False
    try:
        return marker["runtime_sha256"] == configuration_sha256()
    except OSError:
        return False


def read_runtime():
    no_links(RUNTIME)
    document = json.loads(RUNTIME.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or type(document.get("schema_version")) is not int or document.get("schema_version") != 1:
        raise ConfigurationError("Invalid protected JuiceFS runtime document")
    for key in ("binary", "metadata_url", "metadata_password", "volume_name", "storage",
                "bucket", "access_key", "secret_key", "mount_point", "cache_dir",
                "mount_options", "hadoop_conf_dir"):
        if not isinstance(document.get(key), str):
            raise ConfigurationError("Incomplete protected JuiceFS runtime document")
    if type(document.get("allow_other")) is not bool:
        raise ConfigurationError("Incomplete protected JuiceFS runtime document")
    _remember(document["metadata_password"], document["access_key"], document["secret_key"])
    return document


def base_environment():
    return {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
            "HOME": str(DATA), "LANG": "C.UTF-8"}


def metadata_environment(runtime):
    environment = base_environment()
    if runtime.get("metadata_password"):
        environment["META_PASSWORD"] = runtime["metadata_password"]
    return environment


def storage_environment(runtime):
    environment = {}
    storage = runtime.get("storage")
    access_key = runtime.get("access_key") or ""
    secret_key = runtime.get("secret_key") or ""
    if storage == "s3" and access_key:
        environment["AWS_ACCESS_KEY_ID"] = access_key
        environment["AWS_SECRET_ACCESS_KEY"] = secret_key
    elif storage == "minio" and access_key:
        environment["MINIO_ACCESS_KEY"] = access_key
        environment["MINIO_SECRET_KEY"] = secret_key
    elif storage == "hdfs":
        if access_key:
            environment["HADOOP_USER_NAME"] = access_key
        if runtime.get("hadoop_conf_dir"):
            environment["HADOOP_CONF_DIR"] = runtime["hadoop_conf_dir"]
    return environment


def full_environment(runtime):
    environment = metadata_environment(runtime)
    environment.update(storage_environment(runtime))
    return environment


def _runuser_path():
    for candidate in RUNUSER_CANDIDATES:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    raise ConfigurationError("runuser from util-linux is required")


def _run(command, environment, timeout):
    return subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=timeout, check=False, env=environment,
                          universal_newlines=True)


def _run_as_juicefs(arguments, environment, timeout):
    command = [_runuser_path(), "-u", "juicefs", "--preserve-environment", "--"] + arguments
    return _run(command, environment, timeout)


def _binary_path():
    no_links(BINARY)
    if not BINARY.is_file() or not os.access(str(BINARY), os.X_OK):
        raise ConfigurationError("The JuiceFS binary is not installed")
    return str(BINARY)


def installed_version():
    completed = _run([_binary_path(), "version"], base_environment(), 30)
    if completed.returncode != 0 or completed.stdout.strip() != "juicefs version " + BUILD_VERSION:
        raise ConfigurationError("Installed JuiceFS binary does not report the pinned 1.4.2 build")
    return VERSION


def built():
    verified = verify_install(HOME, "juicefs", VERSION, SOURCE_SHA256, SOURCE_SHA512,
                              REQUIRED_FILES, BINARY_SHA256)
    installed_version()
    return {"version": VERSION, "build": BUILD_VERSION, "binary": str(BINARY),
            "binary_sha256": BINARY_SHA256, "tarball_sha256": SOURCE_SHA256,
            "tarball_sha512": SOURCE_SHA512, "license": "Apache-2.0",
            "install": verified["install"], "verified_files": verified["verified_files"]}


def _local_environment_access(st_mode, st_uid, st_gid, uid, gid):
    if st_uid == uid:
        bits = (st_mode >> 6) & 7
    elif st_gid == gid:
        bits = (st_mode >> 3) & 7
    else:
        bits = st_mode & 7
    return bits & 6 == 6


def fuse_environment():
    state = {"device": {"path": "/dev/fuse", "exists": False},
             "filesystem": False, "fusermount3": None, "systemd": False,
             "fuse_conf": {"path": str(FUSE_CONF), "user_allow_other": False},
             "service_user": None}
    try:
        account = pwd.getpwnam("juicefs")
        state["service_user"] = {"name": "juicefs", "uid": account.pw_uid, "gid": account.pw_gid}
    except KeyError:
        account = None
    try:
        device = os.stat("/dev/fuse")
        state["device"] = {"path": "/dev/fuse", "exists": True,
                           "character": stat.S_ISCHR(device.st_mode),
                           "mode": oct(stat.S_IMODE(device.st_mode)),
                           "uid": device.st_uid, "gid": device.st_gid}
        if account is not None and stat.S_ISCHR(device.st_mode):
            state["device"]["service_read_write"] = _local_environment_access(
                device.st_mode, device.st_uid, device.st_gid, account.pw_uid, account.pw_gid)
    except OSError:
        pass
    try:
        filesystems = Path("/proc/filesystems").read_text(encoding="utf-8")
        state["filesystem"] = any(line.split()[-1:] == ["fuse"] for line in filesystems.splitlines())
    except OSError:
        pass
    for candidate in ("/usr/bin/fusermount3", "/bin/fusermount3", "/usr/sbin/fusermount3", "/sbin/fusermount3"):
        if os.path.isfile(candidate):
            item = os.stat(candidate)
            state["fusermount3"] = {"path": candidate, "mode": oct(stat.S_IMODE(item.st_mode)),
                                    "setuid_root": bool(item.st_mode & stat.S_ISUID) and item.st_uid == 0}
            break
    try:
        state["systemd"] = Path("/proc/1/comm").read_text(encoding="utf-8").strip() == "systemd"
    except OSError:
        pass
    try:
        if FUSE_CONF.is_file():
            for line in FUSE_CONF.read_text(encoding="utf-8").splitlines():
                stripped = line.strip()
                if stripped and not stripped.startswith("#") and stripped == "user_allow_other":
                    state["fuse_conf"]["user_allow_other"] = True
                    break
    except OSError:
        pass
    return state


def _fuse_problems(state):
    problems = []
    device = state.get("device", {})
    if not device.get("exists"):
        problems.append("/dev/fuse is missing")
    elif not device.get("character"):
        problems.append("/dev/fuse is not a character device")
    elif device.get("service_read_write") is False:
        problems.append("the juicefs service user cannot read and write /dev/fuse")
    if state.get("service_user") is None:
        problems.append("the juicefs service user does not exist")
    if not state.get("filesystem"):
        problems.append("the kernel does not advertise the fuse filesystem")
    fusermount = state.get("fusermount3")
    if not fusermount:
        problems.append("fusermount3 is missing; the fuse3 package is required")
    elif not fusermount.get("setuid_root"):
        problems.append("fusermount3 is not setuid root; non-root FUSE mounts require it")
    if not state.get("systemd"):
        problems.append("PID 1 is not systemd")
    return problems


def require_fuse(state, allow_other=False):
    problems = _fuse_problems(state)
    if allow_other and not state.get("fuse_conf", {}).get("user_allow_other"):
        problems.append("allow_other requires user_allow_other in /etc/fuse.conf")
    if problems:
        raise CheckFailure({"stage": "fuse", "problems": problems,
                            "fuse": state,
                            "configuration_error": "FUSE prerequisite check failed: " + "; ".join(problems)})


def ensure_fuse_conf(allow_other):
    def present(text):
        for line in text.splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and stripped == "user_allow_other":
                return True
        return False
    try:
        existing = FUSE_CONF.read_text(encoding="utf-8") if FUSE_CONF.is_file() else ""
    except OSError:
        existing = ""
    if not allow_other:
        return {"changed": False, "user_allow_other": present(existing)}
    if present(existing):
        return {"changed": False, "user_allow_other": True}
    no_links(FUSE_CONF)
    updated = existing
    if updated and not updated.endswith("\n"):
        updated += "\n"
    updated += "# Added by Ambari managed JuiceFS service\nuser_allow_other\n"
    owned_file(FUSE_CONF, updated, "root", 0o644)
    return {"changed": True, "user_allow_other": True}


def require_target_platform():
    if platform.system() != "Linux" or platform.machine() not in {"x86_64", "amd64"}:
        raise ConfigurationError("This JuiceFS REDOOP package requires Linux x86_64")
    if platform_identity() != ("rocky", "8"):
        raise ConfigurationError("This JuiceFS REDOOP package requires Rocky Linux 8")


def _unescape_mount(value):
    return (value.replace("\\040", " ").replace("\\011", "\t")
            .replace("\\012", "\n").replace("\\134", "\\"))


def mount_info(mount_point):
    try:
        lines = Path("/proc/self/mountinfo").read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    result = None
    for line in lines:
        parts = line.split()
        if "-" not in parts:
            continue
        index = parts.index("-")
        if index < 6 or len(parts) < index + 4:
            continue
        entry = {"mount_point": _unescape_mount(parts[4]), "options": parts[5],
                 "fstype": parts[index + 1], "source": parts[index + 2],
                 "super_options": parts[index + 3]}
        if entry["mount_point"] == str(mount_point):
            result = entry
    return result


def mount_is_ours(entry, mount_point, volume_name):
    if entry is None or entry["mount_point"] != str(mount_point):
        return False
    if entry["source"] != "JuiceFS:" + volume_name:
        return False
    return entry["fstype"] in {"fuse.juicefs", "fuse"}


def mount_observation(entry, mount_point, volume_name):
    if entry is None:
        return {"present": False}
    allow_other = "allow_other" in entry["super_options"].split(",") or \
        "allow_other" in entry["options"].split(",")
    return {"present": True, "ours": mount_is_ours(entry, mount_point, volume_name),
            "fstype": entry["fstype"], "source": entry["source"], "allow_other": allow_other}


def _volume_tag_text(setting):
    tiers = setting.get("Tiers")
    if not isinstance(tiers, dict):
        return ""
    tags = []
    for key in sorted(tiers, key=str):
        tier = tiers[key]
        if isinstance(tier, dict) and isinstance(tier.get("Tag"), str) and tier["Tag"]:
            tags.append(tier["Tag"])
    return ",".join(tags)


def _volume_status(runtime, allow_absent=False, host=None):
    # Run metadata inspection as the service user. Local metadata engines such
    # as SQLite create database and WAL files even for a status probe; creating
    # them as root would leave the service unable to format or mount.
    completed = _run_as_juicefs([_binary_path(), "status", runtime["metadata_url"]],
                                metadata_environment(runtime), 120)
    combined = (completed.stdout or "") + "\n" + (completed.stderr or "")
    if completed.returncode != 0:
        if "database is not formatted" in combined.lower():
            if allow_absent:
                return None
            raise CheckFailure({"stage": "metadata", "host": host,
                                "configuration_error": "JuiceFS volume is not formatted"})
        detail = _detail_line(combined)
        raise CheckFailure({"stage": "metadata", "host": host,
                            "error_type": "MetadataUnavailable",
                            "configuration_error": "JuiceFS metadata status failed: " + _safe_message(detail)})
    try:
        document = json.loads(completed.stdout)
        setting = document["Setting"]
        name = setting["Name"]
        uuid = setting["UUID"]
        storage = setting["Storage"]
        bucket = setting["Bucket"]
        if not all(isinstance(item, str) for item in (name, uuid, storage, bucket)):
            raise ValueError("Invalid status fields")
    except (ValueError, KeyError, TypeError):
        raise CheckFailure({"stage": "metadata", "host": host,
                            "configuration_error": "JuiceFS returned an invalid volume status"})
    sessions = []
    for session in document.get("Sessions") or []:
        if not isinstance(session, dict):
            continue
        entry = {}
        for source, target in (("HostName", "host"), ("MountPoint", "mount_point"),
                               ("Version", "version"), ("ProcessID", "process_id")):
            if isinstance(session.get(source), (str, int)):
                entry[target] = session[source]
        sessions.append(entry)
    _remember(runtime.get("metadata_password"), runtime.get("access_key"), runtime.get("secret_key"))
    return {"name": name, "uuid": uuid, "storage": storage, "bucket": bucket,
            "tag": _volume_tag_text(setting), "sessions": sessions}


def _bucket_equal(storage, left, right):
    return _bucket_identity(storage, left) == _bucket_identity(storage, right)


def check_volume_identity(status, runtime):
    if status["name"] != runtime["volume_name"]:
        raise CheckFailure({"stage": "volume", "configuration_error":
                            "Metadata engine holds volume " + status["name"]
                            + ", not the configured volume " + runtime["volume_name"]})
    if status["storage"] != runtime["storage"]:
        raise CheckFailure({"stage": "volume", "configuration_error":
                            "Metadata engine volume storage differs from the configured storage"})
    if not _bucket_equal(runtime["storage"], status["bucket"], runtime["bucket"]):
        raise CheckFailure({"stage": "volume", "configuration_error":
                            "Metadata engine volume bucket differs from the configured bucket"})


def volume_record():
    if not VOLUME_RECORD.exists():
        return None
    no_links(VOLUME_RECORD)
    try:
        record = json.loads(VOLUME_RECORD.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise CheckFailure({"stage": "volume", "configuration_error":
                            "Protected JuiceFS volume record is invalid"})
    if (not isinstance(record, dict) or type(record.get("schema_version")) is not int
            or record.get("schema_version") != 1
            or not all(isinstance(record.get(key), str) for key in ("name", "uuid", "storage", "bucket"))
            or not re.fullmatch(r"[0-9a-fA-F-]{36}", record["uuid"])):
        raise CheckFailure({"stage": "volume", "configuration_error":
                            "Protected JuiceFS volume record is invalid"})
    return record


def write_volume_record(runtime, status):
    record = {"schema_version": 1, "name": status["name"], "uuid": status["uuid"],
              "storage": status["storage"], "bucket": status["bucket"]}
    owned_file(VOLUME_RECORD, json.dumps(record, sort_keys=True), "juicefs", 0o600)


def _owner_tag_value(status):
    tag = status.get("tag")
    if not isinstance(tag, str):
        return None
    for item in tag.split(","):
        key, separator, value = item.strip().partition("=")
        if separator and key == OWNER_TAG_KEY:
            return value
    return None


def _owner_tag_matches(status):
    return _owner_tag_value(status) == status.get("uuid")


def ensure_owner_tag(runtime, status):
    if _owner_tag_matches(status):
        return status
    value = OWNER_TAG_KEY + "=" + status["uuid"]
    arguments = [_binary_path(), "config", runtime["metadata_url"], "--tag", value, "--yes"]
    try:
        completed = _run_as_juicefs(arguments, full_environment(runtime), 180)
    except subprocess.TimeoutExpired:
        raise CheckFailure({"stage": "tag", "configuration_error":
                            "JuiceFS ownership tag update timed out"})
    if completed.returncode != 0:
        detail = _detail_line((completed.stderr or "") + "\n" + (completed.stdout or ""))
        raise CheckFailure({"stage": "tag", "error_type": "TagFailed",
                            "configuration_error":
                            "JuiceFS ownership tag update failed: " + _safe_message(detail)})
    updated = dict(status)
    updated["tag"] = value
    return updated


def _wait_for_owner_tag(runtime, host):
    deadline = time.monotonic() + OWNER_TAG_WAIT_SECONDS
    last = None
    while time.monotonic() < deadline:
        time.sleep(2)
        last = _volume_status(runtime, allow_absent=True, host=host)
        if last is None:
            continue
        check_volume_identity(last, runtime)
        if _owner_tag_matches(last):
            return last
    if last is None:
        raise CheckFailure({"stage": "metadata", "host": host, "configuration_error":
                            "JuiceFS volume did not appear while waiting for ownership metadata"})
    return last


def validate_record(status, runtime, adopt):
    owner = _owner_tag_value(status)
    if owner is not None and owner != status["uuid"]:
        raise CheckFailure({"stage": "volume", "configuration_error":
                            "JuiceFS ownership tag does not match the metadata volume UUID"})
    record = volume_record()
    if record is None:
        if owner == status["uuid"]:
            return False
        if not adopt:
            raise CheckFailure({"stage": "volume", "configuration_error":
                                "Pre-existing JuiceFS volume has no owned volume record or matching "
                                "Ambari ownership tag; set adopt_existing_volume=true only after "
                                "confirming it is the intended volume"})
        return False
    if record["name"] != status["name"] or record["uuid"] != status["uuid"]:
        raise CheckFailure({"stage": "volume", "configuration_error":
                            "Metadata engine holds a different volume than the recorded JuiceFS volume"})
    return True


def ensure_volume(runtime, adopt, host=None, shared=False):
    status = _volume_status(runtime, allow_absent=True, host=host)
    if status is None:
        arguments = [_binary_path(), "format", runtime["metadata_url"], runtime["volume_name"],
                     "--storage", runtime["storage"], "--bucket", runtime["bucket"], "--no-update"]
        try:
            completed = _run_as_juicefs(arguments, full_environment(runtime), 600)
        except subprocess.TimeoutExpired:
            raise CheckFailure({"stage": "format", "configuration_error": "JuiceFS format timed out"})
        if completed.returncode != 0:
            status = _volume_status(runtime, allow_absent=True, host=host)
            if status is None:
                detail = _detail_line(completed.stderr)
                raise CheckFailure({"stage": "format", "error_type": "FormatFailed",
                                    "configuration_error": "JuiceFS format failed: " + _safe_message(detail)})
        else:
            status = _volume_status(runtime, allow_absent=False, host=host)
        if status is None:
            raise CheckFailure({"stage": "format", "configuration_error":
                                "JuiceFS format did not create a readable volume"})
        check_volume_identity(status, runtime)
        if shared:
            status = ensure_owner_tag(runtime, status)
        return status, True
    check_volume_identity(status, runtime)
    record = volume_record()
    if (record is None and not _owner_tag_matches(status) and not adopt and shared):
        # Another assigned host may be formatting or claiming the same shared
        # volume concurrently. Wait for its shared ownership tag before
        # refusing a volume whose record exists only on that host.
        status = _wait_for_owner_tag(runtime, host)
        check_volume_identity(status, runtime)
    validate_record(status, runtime, adopt)
    if shared:
        status = ensure_owner_tag(runtime, status)
    return status, False


def _entry_for_volume(mount_point, volume_name):
    entry = mount_info(mount_point)
    if entry is not None and mount_is_ours(entry, mount_point, volume_name):
        return entry
    return None


def _unmount_ours(mount_point, volume_name):
    entry = _entry_for_volume(mount_point, volume_name)
    if entry is None:
        return False
    if BINARY.is_file() and os.access(str(BINARY), os.X_OK):
        command = [str(BINARY), "umount", str(mount_point)]
    else:
        command = [_umount_path(), str(mount_point)]
    detail = ""
    try:
        completed = _run(command, base_environment(), 60)
        if completed.returncode != 0:
            detail = _detail_line(completed.stderr)
    except subprocess.TimeoutExpired:
        detail = "JuiceFS unmount timed out"
    remaining = _entry_for_volume(mount_point, volume_name)
    if remaining is not None:
        # A stale FUSE mount, or an unmount helper blocked by a dying daemon,
        # can leave the mount table entry behind.  Fall back to a lazy kernel
        # unmount before declaring the stop/start cleanup failed.
        try:
            completed = _run([_umount_path(), "-l", str(mount_point)],
                             base_environment(), 30)
            if completed.returncode != 0:
                lazy_detail = _detail_line(completed.stderr)
                if lazy_detail:
                    detail = (detail + "; " if detail else "") + lazy_detail
        except subprocess.TimeoutExpired:
            detail = (detail + "; " if detail else "") + "umount -l timed out"
        remaining = _entry_for_volume(mount_point, volume_name)
    if remaining is not None:
        raise CheckFailure({"stage": "unmount", "mount_point": str(mount_point),
                            "configuration_error": "JuiceFS unmount failed: "
                            + _safe_message(detail or "mount point is still mounted after unmount")})
    return True


def _umount_path():
    for candidate in ("/usr/bin/umount", "/bin/umount", "/usr/sbin/umount", "/sbin/umount"):
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    raise CheckFailure({"stage": "unmount", "configuration_error": "umount command is not available"})


def unit_state():
    try:
        return unit_observation(UNIT, None)
    except Exception:
        return None


def stop_unit():
    state = unit_state()
    if state and state.get("active_state") in {"active", "activating", "deactivating"}:
        try:
            return unit_observation(UNIT, "stop")
        except Exception:
            # unit_observation gives up after 60 seconds, while the shared
            # unit file allows systemd up to 90 seconds (TimeoutStopSec=90)
            # before it kills a blocking JuiceFS unmount.  Wait for the stop
            # job to settle instead of reporting a premature failure.
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                state = unit_state()
                if state and state.get("active_state") not in {"active", "activating", "deactivating"}:
                    return state
                time.sleep(1)
            raise CheckFailure({"stage": "systemd", "systemd": state,
                                "configuration_error": "Systemd could not stop the JuiceFS unit"})
    return state


def _cleanup_mount_targets(runtime, marker, current_host):
    targets = {}
    targets[(runtime["mount_point"], runtime["volume_name"])] = None
    if marker is not None and marker.get("mount_point") and marker.get("volume_name"):
        targets[(marker["mount_point"], marker["volume_name"])] = None
    foreign = []
    for mount_point, volume_name in list(targets):
        entry = mount_info(mount_point)
        if entry is None:
            continue
        if mount_is_ours(entry, mount_point, volume_name):
            _unmount_ours(mount_point, volume_name)
        else:
            foreign.append(mount_point)
    return foreign


def ensure_mount_point(runtime, host):
    path = Path(runtime["mount_point"])
    no_links(path)
    entry = mount_info(path)
    if entry is not None:
        if mount_is_ours(entry, path, runtime["volume_name"]):
            return {"mounted": True, "ours": True}
        raise CheckFailure({"stage": "mountpoint", "host": host, "mount_point": str(path),
                            "configuration_error": "JuiceFS mount point is occupied by another filesystem"})
    if path.exists():
        if not path.is_dir():
            raise ConfigurationError("JuiceFS mount point is not a directory: " + str(path))
        try:
            if any(path.iterdir()):
                raise ConfigurationError("JuiceFS mount point must be empty: " + str(path))
        except OSError:
            raise ConfigurationError("JuiceFS mount point is not readable: " + str(path))
    directory(path, "juicefs", 0o755)
    return {"mounted": False, "ours": False}


def _ensure_owned_directory(path, mode=0o750):
    path = Path(path)
    no_links(path)
    account = pwd.getpwnam("juicefs")
    if path.exists():
        if not path.is_dir():
            raise ConfigurationError("JuiceFS storage path is not a directory: " + str(path))
        item = path.stat()
        if item.st_uid != account.pw_uid:
            raise ConfigurationError("JuiceFS storage path is not owned by the juicefs service user: " + str(path))
        if item.st_mode & stat.S_IRWXU != stat.S_IRWXU:
            raise ConfigurationError("JuiceFS storage path is not writable by the juicefs service user: " + str(path))
        return path
    directory(path, "juicefs", mode)
    return path


def ensure_storage_paths(selected, runtime):
    if selected["storage"] == "file":
        _ensure_owned_directory(runtime["bucket"], 0o750)
    if selected["storage"] == "hdfs":
        if selected["hadoop_conf_dir"] and not Path(selected["hadoop_conf_dir"]).exists():
            raise ConfigurationError("HADOOP_CONF_DIR does not exist: " + selected["hadoop_conf_dir"])
    if selected["metadata_engine"] == "sqlite3":
        database = Path(selected["metadata_path"])
        parent = database.parent
        _ensure_owned_directory(parent, 0o700)
        if database.exists():
            no_links(database)
            if not database.is_file():
                raise ConfigurationError("SQLite metadata path is not a file: " + str(database))
            if database.stat().st_uid != pwd.getpwnam("juicefs").pw_uid:
                raise ConfigurationError("SQLite metadata file is not owned by the juicefs service user: " + str(database))
    if selected["metadata_engine"] == "badger":
        _ensure_owned_directory(selected["metadata_path"], 0o700)


def install_action(parameters):
    if parameters.get("component") != "client":
        raise ConfigurationError("Only the JuiceFS client component can install the software")
    source_url = _source_url(parameters)
    require_target_platform()
    fuse = fuse_environment()
    require_fuse(fuse, False)
    install_archive("juicefs", VERSION, source_url or SOURCE_URL, SOURCE_SHA256,
                    SOURCE_SHA512, REQUIRED_FILES, BINARY_SHA256)
    return {"software": built(), "fuse": fuse,
            "platform": {"system": platform.system(), "machine": platform.machine(),
                         "release": list(platform_identity())}}


def configure_action(parameters):
    if parameters.get("component") != "client":
        raise ConfigurationError("Only the JuiceFS client component can configure the service")
    selected, runtime, options = runtime_configuration(parameters)
    require_target_platform()
    built()
    allow_other = runtime["allow_other"]
    ensure_fuse_conf(allow_other)
    fuse = fuse_environment()
    require_fuse(fuse, allow_other)
    directory(CONF, "juicefs")
    directory(DATA, "juicefs", 0o750)
    ensure_mount_point(runtime, selected["host"])
    directory(Path(runtime["cache_dir"]), "juicefs", 0o700)
    ensure_storage_paths(selected, runtime)
    owned_file(CONF / "launcher.py",
               Path(__file__).with_name("launcher.py").read_text(encoding="utf-8"),
               "juicefs", 0o500)
    directory(PROBE.parent, "root", 0o755)
    owned_file(PROBE, Path(__file__).with_name("probe.py").read_text(encoding="utf-8"),
               "root", 0o555)
    unit(UNIT, "juicefs", observer_python(), {"PYTHONDONTWRITEBYTECODE": "1"},
         DATA, str(CONF / "launcher.py"))
    reload_units()
    owned_file(RUNTIME, runtime_text(runtime), "juicefs", 0o600)
    return {"configuration": {
        "volume_name": runtime["volume_name"], "storage": runtime["storage"],
        "bucket": runtime["bucket"], "mount_point": runtime["mount_point"],
        "cache_dir": runtime["cache_dir"], "mount_options": runtime["mount_options"],
        "client_hosts": selected["client_hosts_text"],
        "configuration_applied": configuration_applied()},
        "fuse": fuse}


def _start_unit_or_failure():
    try:
        return unit_observation(UNIT, "start")
    except Exception:
        state = unit_state()
        raise CheckFailure({"stage": "start", "systemd": state,
                            "configuration_error": "Systemd could not start the JuiceFS unit; inspect the service journal"})


def wait_ready(selected, runtime, timeout=60):
    deadline = time.monotonic() + timeout
    last = {}
    while time.monotonic() <= deadline:
        state = unit_state()
        if state is not None:
            last["systemd"] = state
            if state.get("active_state") in {"failed", "inactive"}:
                break
        if configuration_applied():
            entry = mount_info(runtime["mount_point"])
            last["mount"] = mount_observation(entry, runtime["mount_point"], runtime["volume_name"])
            if entry is not None and mount_is_ours(entry, runtime["mount_point"], runtime["volume_name"]):
                try:
                    status = _volume_status(runtime, host=selected["host"])
                    check_volume_identity(status, runtime)
                    last["volume"] = {"name": status["name"], "uuid": status["uuid"]}
                    return status, entry, state
                except CheckFailure as error:
                    last["volume_error"] = error.observation
        time.sleep(0.5)
    last["stage"] = "start"
    last["host"] = selected["host"]
    last["mount_point"] = runtime["mount_point"]
    last["configuration_applied"] = configuration_applied()
    last["configuration_error"] = "JuiceFS did not become ready after start; inspect the service journal"
    raise CheckFailure(last)


def _cleanup_after_failure(runtime, marker):
    try:
        stop_unit()
    except Exception:
        pass
    try:
        _cleanup_mount_targets(runtime, marker, runtime.get("host"))
    except Exception:
        pass


def start_action(parameters):
    if parameters.get("component") != "client":
        raise ConfigurationError("Only the JuiceFS client component can start the service")
    selected, runtime, options = runtime_configuration(parameters)
    shared = len(selected["client_hosts"]) > 1
    require_target_platform()
    built()
    try:
        current = RUNTIME.read_bytes()
    except OSError:
        current = None
    if current != runtime_bytes(runtime):
        raise CheckFailure({"stage": "configuration", "host": selected["host"],
                            "configuration_error": "JuiceFS configuration has not been applied; run configure before start"})
    allow_other = runtime["allow_other"]
    ensure_fuse_conf(allow_other)
    fuse = fuse_environment()
    require_fuse(fuse, allow_other)
    marker = marker_observation()
    current_entry = mount_info(runtime["mount_point"])
    if current_entry is not None and not mount_is_ours(current_entry, runtime["mount_point"], runtime["volume_name"]):
        raise CheckFailure({"stage": "mountpoint", "host": selected["host"],
                            "mount_point": runtime["mount_point"],
                            "configuration_error": "JuiceFS mount point is occupied by another filesystem"})
    state = unit_state()
    healthy = (state is not None and state.get("active_state") == "active"
               and configuration_applied()
               and current_entry is not None
               and mount_is_ours(current_entry, runtime["mount_point"], runtime["volume_name"]))
    if healthy:
        status = _volume_status(runtime, host=selected["host"])
        check_volume_identity(status, runtime)
        if validate_record(status, runtime, selected["adopt_existing_volume"]) is False:
            write_volume_record(runtime, status)
        if shared:
            status = ensure_owner_tag(runtime, status)
        return {"volume": {"name": status["name"], "uuid": status["uuid"],
                           "storage": status["storage"], "bucket": status["bucket"]},
                "mount": mount_observation(current_entry, runtime["mount_point"], runtime["volume_name"]),
                "formatted": False, "configuration_applied": True,
                "systemd": state, "fuse": fuse,
                "client_hosts": selected["client_hosts_text"]}
    if state and state.get("active_state") in {"active", "activating", "deactivating"}:
        stop_unit()
    _cleanup_mount_targets(runtime, marker, selected["host"])
    current_entry = mount_info(runtime["mount_point"])
    if current_entry is not None and mount_is_ours(current_entry, runtime["mount_point"], runtime["volume_name"]):
        raise CheckFailure({"stage": "unmount", "host": selected["host"],
                            "mount_point": runtime["mount_point"],
                            "configuration_error": "A stale JuiceFS mount could not be removed"})
    ensure_mount_point(runtime, selected["host"])
    ensure_storage_paths(selected, runtime)
    try:
        status, formatted = ensure_volume(runtime, selected["adopt_existing_volume"],
                                          selected["host"], shared=shared)
        write_volume_record(runtime, status)
        state = _start_unit_or_failure()
        status, entry, state = wait_ready(selected, runtime)
        write_volume_record(runtime, status)
    except CheckFailure as error:
        _cleanup_after_failure(runtime, marker)
        raise
    except Exception as error:
        _cleanup_after_failure(runtime, marker)
        raise
    return {"volume": {"name": status["name"], "uuid": status["uuid"],
                       "storage": status["storage"], "bucket": status["bucket"]},
            "mount": mount_observation(entry, runtime["mount_point"], runtime["volume_name"]),
            "formatted": formatted, "configuration_applied": True,
            "systemd": state, "fuse": fuse,
            "client_hosts": selected["client_hosts_text"]}


def stop_action(parameters):
    selected = None
    try:
        selected = settings(parameters)
    except Exception:
        selected = None
    try:
        runtime = read_runtime()
    except Exception:
        runtime = None
    marker = marker_observation()
    targets = {}
    if runtime is not None:
        targets[(runtime["mount_point"], runtime["volume_name"])] = None
    if marker is not None and marker.get("mount_point") and marker.get("volume_name"):
        targets[(marker["mount_point"], marker["volume_name"])] = None
    if selected is not None:
        targets[(selected["mount_point"], selected["volume_name"])] = None
    state = None
    systemd_error = None
    try:
        state = stop_unit()
    except CheckFailure as error:
        systemd_error = error.observation
        state = unit_state()
    unmounted = []
    foreign = []
    for mount_point, volume_name in list(targets):
        entry = mount_info(mount_point)
        if entry is None:
            continue
        if mount_is_ours(entry, mount_point, volume_name):
            if _unmount_ours(mount_point, volume_name):
                unmounted.append(mount_point)
        else:
            foreign.append(mount_point)
    if systemd_error is not None:
        # Even if systemd reported a problem, the unit may have been killed
        # by its own TimeoutStopSec.  Only fail if it is still running.
        state = unit_state()
        if state and state.get("active_state") in {"active", "activating", "deactivating"}:
            raise CheckFailure({"stage": "systemd", "systemd": state,
                                "configuration_error": "Systemd could not stop the JuiceFS unit",
                                "unmounted": sorted(set(unmounted)),
                                "foreign_mounts": sorted(set(foreign))})
    return {"systemd": state, "unmounted": sorted(set(unmounted)),
            "foreign_mounts": sorted(set(foreign)),
            "systemd_stop_recovered": systemd_error is not None,
            "data_retained": True}


def status_action(parameters):
    try:
        runtime = read_runtime()
    except Exception:
        runtime = None
    marker = marker_observation()
    if runtime is not None and configuration_applied():
        state = unit_state()
        if state is None or state.get("active_state") != "active":
            raise CheckFailure({"stage": "systemd", "configuration_error": "JuiceFS systemd unit is not active"})
        entry = mount_info(runtime["mount_point"])
        if entry is None or not mount_is_ours(entry, runtime["mount_point"], runtime["volume_name"]):
            raise CheckFailure({"stage": "mount", "mount_point": runtime["mount_point"],
                                "configuration_error": "JuiceFS mount point is not a JuiceFS FUSE mount"})
        status = _volume_status(runtime, host=parameters.get("hostname") if isinstance(parameters.get("hostname"), str) else None)
        check_volume_identity(status, runtime)
        return {"systemd": state, "mount": mount_observation(entry, runtime["mount_point"], runtime["volume_name"]),
                "volume": {"name": status["name"], "uuid": status["uuid"]},
                "configuration_applied": True, "metadata_checked": True}
    if marker is not None and marker.get("mount_point") and marker.get("volume_name"):
        state = unit_state()
        if state is None or state.get("active_state") != "active":
            raise CheckFailure({"stage": "systemd", "configuration_error": "JuiceFS systemd unit is not active"})
        entry = mount_info(marker["mount_point"])
        if entry is None or not mount_is_ours(entry, marker["mount_point"], marker["volume_name"]):
            raise CheckFailure({"stage": "mount", "mount_point": marker["mount_point"],
                                "configuration_error": "Applied JuiceFS mount point is not an active JuiceFS FUSE mount"})
        return {"systemd": state, "mount": mount_observation(entry, marker["mount_point"], marker["volume_name"]),
                "configuration_applied": False, "metadata_checked": False}
    raise CheckFailure({"stage": "configuration", "configuration_error":
                        "JuiceFS runtime configuration is not installed"})


def _session_hosts(status, mount_point):
    hosts = set()
    mount_point = str(Path(mount_point))
    for session in status.get("sessions") or []:
        session_mount = session.get("mount_point")
        host = session.get("host")
        if not isinstance(session_mount, str) or not isinstance(host, str):
            continue
        if str(Path(session_mount)) == mount_point:
            hosts.add(host)
    return hosts


def _run_probe(selected, runtime, execution_id):
    probe = Path(str(PROBE))
    if not probe.is_file():
        raise CheckFailure({"stage": "probe", "host": selected["host"],
                            "configuration_error": "JuiceFS probe helper is not installed"})
    arguments = [observer_python(), str(probe), runtime["mount_point"], execution_id]
    try:
        completed = _run_as_juicefs(arguments, base_environment(), 120)
    except subprocess.TimeoutExpired:
        raise CheckFailure({"stage": "probe", "host": selected["host"],
                            "configuration_error": "JuiceFS probe timed out"})
    try:
        observed = json.loads(completed.stdout)
    except ValueError:
        raise CheckFailure({"stage": "probe", "host": selected["host"],
                            "configuration_error": "JuiceFS probe returned no bounded JSON result"})
    if not isinstance(observed, dict):
        raise CheckFailure({"stage": "probe", "host": selected["host"],
                            "configuration_error": "JuiceFS probe returned an invalid result"})
    expected = hashlib.sha256(("ambari-mpack-juicefs:" + execution_id + "\n").encode("utf-8")).hexdigest()
    directory_path = str(Path(runtime["mount_point"]) / ("ambari-mpack-juicefs-check-" + execution_id))
    file_path = str(Path(directory_path) / "probe")
    valid = (type(observed.get("schema_version")) is int and observed.get("schema_version") == 1
             and observed.get("execution_id") == execution_id
             and observed.get("mount_point") == runtime["mount_point"]
             and observed.get("directory") == directory_path
             and observed.get("file") == file_path)
    if not valid:
        raise CheckFailure({"stage": "probe", "host": selected["host"],
                            "configuration_error": "JuiceFS probe result belongs to another request"})
    if (completed.returncode != 0 or observed.get("outcome") != "APPLIED"
            or observed.get("stage") != "verified" or observed.get("cleanup") is not True
            or observed.get("sha256") != expected):
        raise CheckFailure({"stage": "probe", "host": selected["host"],
                            "probe_stage": observed.get("stage"),
                            "probe_error_type": observed.get("error_type"),
                            "cleanup": observed.get("cleanup"),
                            "configuration_error": "JuiceFS mount read/write probe failed at stage "
                            + str(observed.get("stage"))})
    return {"stage": "verified", "cleanup": True, "sha256": expected}


def check_action(request):
    parameters = request["parameters"]
    if parameters.get("component") != "check":
        raise ConfigurationError("Only the JuiceFS service check can perform a check")
    selected, runtime, options = runtime_configuration(parameters)
    require_target_platform()
    built()
    try:
        current = RUNTIME.read_bytes()
    except OSError:
        current = None
    if current != runtime_bytes(runtime):
        raise CheckFailure({"stage": "configuration", "host": selected["host"],
                            "configuration_error": "JuiceFS has saved configuration that has not been applied"})
    if not configuration_applied():
        raise CheckFailure({"stage": "configuration", "host": selected["host"],
                            "configuration_error": "JuiceFS has not loaded the saved configuration; restart the service"})
    allow_other = runtime["allow_other"]
    fuse = fuse_environment()
    require_fuse(fuse, allow_other)
    state = unit_state()
    if state is None or state.get("active_state") != "active":
        raise CheckFailure({"stage": "systemd", "host": selected["host"],
                            "configuration_error": "JuiceFS systemd unit is not active"})
    entry = mount_info(runtime["mount_point"])
    if entry is None:
        raise CheckFailure({"stage": "mount", "host": selected["host"],
                            "mount_point": runtime["mount_point"],
                            "configuration_error": "JuiceFS mount point is not mounted"})
    if not mount_is_ours(entry, runtime["mount_point"], runtime["volume_name"]):
        raise CheckFailure({"stage": "mount", "host": selected["host"],
                            "mount_point": runtime["mount_point"],
                            "configuration_error": "JuiceFS mount point is occupied by another filesystem"})
    mount = mount_observation(entry, runtime["mount_point"], runtime["volume_name"])
    if allow_other and not mount["allow_other"]:
        raise CheckFailure({"stage": "mount", "host": selected["host"],
                            "mount_point": runtime["mount_point"],
                            "configuration_error": "Configured allow_other is not active on the FUSE mount"})
    status = _volume_status(runtime, host=selected["host"])
    check_volume_identity(status, runtime)
    validate_record(status, runtime, selected["adopt_existing_volume"])
    present = _session_hosts(status, runtime["mount_point"])
    missing = [host for host in selected["client_hosts"]
               if not any(_same_host(host, present_host) for present_host in present)]
    if missing:
        raise CheckFailure({"stage": "sessions", "host": selected["host"],
                            "missing_hosts": missing,
                            "configuration_error": "JuiceFS metadata has no active mount session for: "
                            + ", ".join(missing)})
    probe = _run_probe(selected, runtime, request["execution_id"])
    return {"host": selected["host"], "volume": {"name": status["name"], "uuid": status["uuid"]},
            "mount": mount, "sessions": {"assigned_hosts": selected["client_hosts"],
                                          "present_hosts": sorted(present)},
            "probe": probe, "configuration_applied": True,
            "allow_other": allow_other, "systemd": state, "fuse": fuse}


def execute(request):
    parameters, action = request["parameters"], request["action"]
    if action == "install":
        return install_action(parameters)
    if action == "version":
        if parameters.get("component") not in {"client", "check"}:
            raise ConfigurationError("Unknown JuiceFS component")
        return {"software": built()}
    if action == "configure":
        return configure_action(parameters)
    if action == "start":
        return start_action(parameters)
    if action == "stop":
        return stop_action(parameters)
    if action == "status":
        return status_action(parameters)
    if action == "check":
        return check_action(request)
    raise ConfigurationError("Unsupported JuiceFS action: " + str(action))


def describe(error):
    if isinstance(error, CheckFailure):
        observation = _scrub(dict(error.observation))
    else:
        observation = {"error_type": type(error).__name__}
        message = _safe_message(str(error), 512)
        if message:
            observation["configuration_error"] = message
        elif isinstance(error, ConfigurationError):
            observation["configuration_error"] = "Invalid JuiceFS configuration"
        else:
            observation["configuration_error"] = "JuiceFS operation failed"
    if "configuration_error" not in observation:
        text = _safe_message(str(error), 512)
        if text:
            observation["configuration_error"] = text
        elif observation.get("stage"):
            observation["configuration_error"] = "JuiceFS operation failed at stage " + str(observation["stage"])
        else:
            observation["configuration_error"] = "JuiceFS operation failed"
    return observation


def main():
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

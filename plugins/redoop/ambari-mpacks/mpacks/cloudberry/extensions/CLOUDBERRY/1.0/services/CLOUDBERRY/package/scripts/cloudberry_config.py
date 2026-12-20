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
import shlex
from collections import OrderedDict
from pathlib import Path
from types import SimpleNamespace

from native_config import ConfigurationError, section

SERVICE = "cloudberry"
VERSION = "2.2.0"
SERVICE_USER = "gpadmin"
HOME = Path("/usr/local/cloudberry-db")
INSTALL_DIR = Path("/usr/local/cloudberry-db-" + VERSION)
STATE_DIR = Path("/var/lib/cloudberry")
CONF_DIR = Path("/etc/cloudberry")
LOG_DIR = STATE_DIR / "logs"
INSTALL_RECEIPT = STATE_DIR / "install.json"
INIT_MARKER = STATE_DIR / "init.json"
APPLIED_MARKER = STATE_DIR / "applied.json"
INIT_CONFIG = CONF_DIR / "gpinitsystem_config"
GUC_FILE = CONF_DIR / "gucs.conf"
HOSTFILE_GPI = CONF_DIR / "hostfile_gpinitsystem"
HOSTFILE_EXKEYS = CONF_DIR / "hostfile_exkeys"
GPADMIN_ENV = CONF_DIR / "gpadmin-env.sh"
SSH_ASKPASS = STATE_DIR / "ssh-askpass.sh"
MAX_CONTENT = 256 * 1024
MAX_GUCS = 200
MAX_GUC_VALUE = 1024

ROLES = {"coordinator", "standby", "segment", "check", "pxf"}
PXF_HOME = Path("/usr/local/cloudberry-pxf")
MIRROR_KEYS = ("MIRROR_PORT_BASE", "MIRROR_DATA_DIRECTORY",
               "REPLICATION_PORT_BASE", "MIRROR_REPLICATION_PORT_BASE")
DENIED_GUCS = {
    "port", "data_directory", "hba_file", "ident_file", "config_file",
    "external_pid_file", "unix_socket_directories", "listen_addresses",
    "gp_role", "gp_contentid", "gp_content_id", "gp_content", "gp_dbid",
    "gp_segment_id", "gp_identity", "log_directory", "include",
    "include_dir", "include_if_exists",
}


def _configuration_error(message):
    return ConfigurationError(message)


def _host(value, name):
    if (not isinstance(value, str) or len(value) > 255
            or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", value) is None):
        raise _configuration_error("Invalid hostname for " + name)
    return value.lower()


def short_host(value):
    return _host(value, "cloudberry host").split(".", 1)[0]


def _hosts(value, name):
    if not isinstance(value, str) or not value.strip():
        raise _configuration_error("At least one host is required for " + name)
    items = [item.strip() for item in value.split(",")]
    if any(not item for item in items):
        raise _configuration_error("Invalid comma-separated host list for " + name)
    hosts = [_host(item, name) for item in items]
    if len(set(item.split(".", 1)[0] for item in hosts)) != len(hosts):
        raise _configuration_error("Duplicate short hostnames in " + name)
    short = [item.split(".", 1)[0] for item in hosts]
    if len(set(short)) != len(short):
        raise _configuration_error("Ambiguous short hostnames in " + name)
    return short


def _port(value, name):
    if (not isinstance(value, str) or re.fullmatch(r"[1-9][0-9]{0,4}", value) is None
            or int(value) > 65535):
        raise _configuration_error("Invalid port for " + name)
    return int(value)


def _integer(value, name, minimum, maximum):
    if not isinstance(value, str) or re.fullmatch(r"[0-9]+", value) is None:
        raise _configuration_error("Invalid integer for " + name)
    number = int(value)
    if number < minimum or number > maximum:
        raise _configuration_error("Integer out of range for " + name)
    return number


def _directory(value, name):
    if (not isinstance(value, str) or not value.startswith("/data/")
            or re.fullmatch(r"/[A-Za-z0-9_./-]+", value) is None
            or ".." in value.split("/")):
        raise _configuration_error(
            "CloudBerry data directory must be an absolute path below /data/: " + name)
    normalized = os.path.normpath(value)
    if normalized != value or normalized == "/data":
        raise _configuration_error("Non-canonical data directory for " + name)
    return normalized


def _absolute_path(value, name):
    if (not isinstance(value, str) or not value.startswith("/")
            or re.fullmatch(r"/[A-Za-z0-9_./-]+", value) is None
            or ".." in value.split("/")):
        raise _configuration_error("Invalid absolute path for " + name)
    normalized = os.path.normpath(value)
    if normalized != value or normalized == "/":
        raise _configuration_error("Non-canonical absolute path for " + name)
    return normalized


def _boolean(value, name):
    if value in ("true", "True"):
        return True
    if value in ("false", "False"):
        return False
    raise _configuration_error("Invalid boolean for " + name)


def _endpoint(value, name):
    if (not isinstance(value, str)
            or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*:[0-9]{1,5}", value) is None):
        raise _configuration_error("Invalid host:port endpoint for " + name)
    port = int(value.rsplit(":", 1)[1])
    if not 1 <= port <= 65535:
        raise _configuration_error("Invalid port in " + name)
    return value


def _identifier(value, name, maximum=32):
    if (not isinstance(value, str)
            or re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,30}", value) is None
            or len(value) > maximum):
        raise _configuration_error("Invalid identifier for " + name)
    return value


def _secret(value, name):
    if (not isinstance(value, str) or not 8 <= len(value) <= 256
            or not all(32 <= ord(char) <= 126 for char in value)):
        raise _configuration_error(name + " must be 8-256 printable ASCII characters")
    return value


def _password(value):
    if (not isinstance(value, str) or not 12 <= len(value) <= 128
            or not all(32 <= ord(char) <= 126 for char in value)):
        raise _configuration_error(
            "gpadmin_password must be 12-128 printable ASCII characters")
    return value


def _optional_https(value):
    if value in (None, ""):
        return ""
    if not isinstance(value, str) or not value.startswith("https://"):
        raise _configuration_error("binary_url must be an HTTPS URL")
    if "@" in value.split("/", 3)[2] or "#" in value or any(
            ord(char) < 32 for char in value):
        raise _configuration_error("binary_url must not contain credentials or fragments")
    return value


def _content(parameters, kind, required=True):
    types = (parameters.get("native_configs") or {}).get("types", {})
    if not isinstance(types, dict):
        raise _configuration_error("Invalid native configuration envelope")
    if kind not in types:
        if required:
            raise _configuration_error("Missing required configuration type: " + kind)
        return ""
    values = section(parameters, kind)
    if set(values) != {"content"} or not isinstance(values.get("content"), str):
        raise _configuration_error("A complete content property is required: " + kind)
    content = values["content"]
    if not content.strip():
        raise _configuration_error("A nonempty content property is required: " + kind)
    if len(content.encode("utf-8")) > MAX_CONTENT:
        raise _configuration_error("Configuration content is too large: " + kind)
    return content


def effective_lines(content):
    """Return non-comment lines in a stable form for configuration identity."""
    result = []
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        result.append(line.rstrip())
    return result


def _parse_assignments(content):
    scalars = OrderedDict()
    arrays = OrderedDict()
    for raw in effective_lines(content):
        line = raw.strip()
        if line.startswith("declare "):
            match = re.fullmatch(
                r"declare\s+-a\s+([A-Za-z_][A-Za-z0-9_]*)=\((.*)\)", line)
            if match is None:
                raise _configuration_error("Invalid gpinitsystem array assignment")
            name = match.group(1)
            if name in arrays or name in scalars:
                raise _configuration_error("Duplicate gpinitsystem assignment: " + name)
            try:
                arrays[name] = tuple(shlex.split(match.group(2)))
            except ValueError:
                raise _configuration_error("Invalid quoting in gpinitsystem array: " + name)
        else:
            match = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)=(.*)", line)
            if match is None:
                raise _configuration_error("Unsupported gpinitsystem configuration line")
            name = match.group(1)
            if name in scalars or name in arrays:
                raise _configuration_error("Duplicate gpinitsystem assignment: " + name)
            try:
                tokens = shlex.split(match.group(2).strip())
            except ValueError:
                raise _configuration_error("Invalid quoting in gpinitsystem assignment: " + name)
            if len(tokens) == 1:
                value = tokens[0]
            elif not tokens:
                value = ""
            else:
                value = " ".join(tokens)
            scalars[name] = value
    return scalars, arrays


def _mirror_block(values):
    if values.mirror_mode == "none":
        return ""
    return "\n".join([
        "MIRROR_PORT_BASE=" + str(values.mirror_port_base),
        "declare -a MIRROR_DATA_DIRECTORY=(" + " ".join(
            [values.segment_mirror_dir] * values.segments_per_host) + ")",
        "REPLICATION_PORT_BASE=" + str(values.replication_port_base),
        "MIRROR_REPLICATION_PORT_BASE=" + str(values.mirror_replication_port_base),
    ])


def mirror_configuration(values):
    return _mirror_block(values)


def _validate_init(content, values):
    scalars, arrays = _parse_assignments(content)
    expected = {
        "SEG_PREFIX": values.segment_prefix,
        "PORT_BASE": str(values.segment_port_base),
        "COORDINATOR_HOSTNAME": values.coordinator_host,
        "COORDINATOR_DIRECTORY": values.coordinator_data_dir,
        "COORDINATOR_PORT": str(values.coordinator_port),
        "TRUSTED_SHELL": "ssh",
        "DATABASE_NAME": values.database_name,
    }
    for key, wanted in expected.items():
        if key not in scalars:
            raise _configuration_error("gpinitsystem_config is missing " + key)
        if scalars[key] != wanted:
            raise _configuration_error(
                "gpinitsystem_config " + key + " differs from cloudberry-env")
    primary = tuple([values.segment_primary_dir] * values.segments_per_host)
    if "DATA_DIRECTORY" not in arrays:
        raise _configuration_error("gpinitsystem_config is missing DATA_DIRECTORY")
    if tuple(os.path.normpath(item) for item in arrays["DATA_DIRECTORY"]) != primary:
        raise _configuration_error(
            "gpinitsystem_config DATA_DIRECTORY differs from cloudberry-env")
    if values.mirror_mode == "none":
        for key in MIRROR_KEYS:
            if key in scalars or key in arrays:
                raise _configuration_error(
                    "gpinitsystem_config defines " + key + " while mirror_mode=none")
        return
    mirror = tuple([values.segment_mirror_dir] * values.segments_per_host)
    if "MIRROR_DATA_DIRECTORY" not in arrays:
        raise _configuration_error("gpinitsystem_config is missing MIRROR_DATA_DIRECTORY")
    if tuple(os.path.normpath(item) for item in arrays["MIRROR_DATA_DIRECTORY"]) != mirror:
        raise _configuration_error(
            "gpinitsystem_config MIRROR_DATA_DIRECTORY differs from cloudberry-env")
    for key, wanted in {
            "MIRROR_PORT_BASE": str(values.mirror_port_base),
            "REPLICATION_PORT_BASE": str(values.replication_port_base),
            "MIRROR_REPLICATION_PORT_BASE": str(values.mirror_replication_port_base)}.items():
        if scalars.get(key) != wanted:
            raise _configuration_error(
                "gpinitsystem_config " + key + " differs from cloudberry-env")


def render_gpinitsystem(parameters, values):
    content = _content(parameters, "cloudberry-gpinitsystem", required=True)
    variables = {
        "segment_prefix": values.segment_prefix,
        "segment_port_base": values.segment_port_base,
        "primary_directories": " ".join(
            [values.segment_primary_dir] * values.segments_per_host),
        "coordinator_host": values.coordinator_host,
        "coordinator_data_dir": values.coordinator_data_dir,
        "coordinator_port": values.coordinator_port,
        "mirror_configuration": _mirror_block(values),
        "database_name": values.database_name,
    }
    for key, replacement in variables.items():
        content = content.replace("{{" + key + "}}", str(replacement))
    for line in effective_lines(content):
        if "{{" in line or "}}" in line:
            raise _configuration_error(
                "gpinitsystem_config contains an unknown or unresolved placeholder")
    _validate_init(content, values)
    return content


def parse_gucs(content):
    result = OrderedDict()
    if not content:
        return result
    lines = effective_lines(content)
    if len(lines) > MAX_GUCS:
        raise _configuration_error("cloudberry-gucs defines too many parameters")
    for raw in lines:
        if len(raw.encode("utf-8")) > MAX_CONTENT:
            raise _configuration_error("cloudberry-gucs line is too large")
        match = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_.]*)\s*=\s*(.*)", raw.strip())
        if match is None:
            raise _configuration_error(
                "cloudberry-gucs supports only one name = value assignment per line")
        name = match.group(1).lower()
        value = match.group(2).strip()
        if "{{" in name or "}}" in name or "{{" in value or "}}" in value:
            raise _configuration_error("cloudberry-gucs contains an unknown placeholder")
        if name in DENIED_GUCS:
            raise _configuration_error(
                "cloudberry-gucs must not manage instance-specific parameter: " + name)
        if not value or len(value) > MAX_GUC_VALUE or any(ord(char) < 32 for char in value):
            raise _configuration_error("Invalid value for cloudberry-gucs parameter: " + name)
        if name in result:
            raise _configuration_error("Duplicate cloudberry-gucs parameter: " + name)
        result[name] = value
    return result


def guc_digest(gucs):
    payload = json.dumps(sorted(gucs.items()), separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def init_digest(content):
    payload = "\n".join(effective_lines(content)) + "\n"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _ports(values):
    ranges = {
        "coordinator": (values.coordinator_port, values.coordinator_port),
        "segment": (values.segment_port_base,
                    values.segment_port_base + values.segments_per_host - 1),
        "mirror": (values.mirror_port_base,
                   values.mirror_port_base + values.segments_per_host - 1),
        "replication": (values.replication_port_base,
                        values.replication_port_base + values.segments_per_host - 1),
        "mirror_replication": (values.mirror_replication_port_base,
                               values.mirror_replication_port_base + values.segments_per_host - 1),
    }
    ranges = {name: item for name, item in ranges.items() if item[1] <= 65535}
    if len(ranges) != 5:
        raise _configuration_error("CloudBerry port range exceeds 65535")
    ordered = sorted(ranges.items(), key=lambda item: item[1][0])
    active = []
    for name, current in ordered:
        if values.mirror_mode == "none" and name in {"mirror", "mirror_replication"}:
            continue
        active.append((name, current))
    for index, (name, current) in enumerate(active):
        for other, candidate in active[index + 1:]:
            if candidate[0] <= current[1]:
                raise _configuration_error(
                    "CloudBerry port ranges overlap: " + name + " and " + other)


def settings(parameters, include_content=True, require_password=True):
    role = parameters.get("component")
    if role not in ROLES:
        raise _configuration_error("Unknown CloudBerry component")
    coordinator = short_host(parameters.get("coordinator_host"))
    raw_standby = parameters.get("standby_host")
    standby = []
    if raw_standby:
        standby = _hosts(raw_standby, "standby_host")
        if len(standby) != 1:
            raise _configuration_error("CloudBerry accepts at most one standby coordinator")
    segments = _hosts(parameters.get("segment_hosts"), "segment_hosts")
    if standby and standby[0] == coordinator:
        raise _configuration_error("Coordinator and standby coordinator must be different hosts")
    all_hosts = set([coordinator] + standby + segments)
    hostname = short_host(parameters.get("hostname"))
    if hostname not in all_hosts:
        raise _configuration_error("This host is not assigned to the CloudBerry service")
    if role == "coordinator" and hostname != coordinator:
        raise _configuration_error("Coordinator component is assigned to another host")
    if role == "standby" and (not standby or hostname != standby[0]):
        raise _configuration_error("Standby component is assigned to another host")
    if role == "segment" and hostname not in segments:
        raise _configuration_error("Segment component is assigned to another host")
    if role == "pxf" and hostname not in segments:
        raise _configuration_error("PXF component must be assigned to a CloudBerry segment host")

    values = SimpleNamespace(
        role=role,
        coordinator_host=coordinator,
        standby_host=standby[0] if standby else "",
        segment_hosts=list(segments),
        hostname=hostname,
        all_hosts=sorted(all_hosts),
        gpadmin_password=_password(parameters.get("gpadmin_password"))
        if require_password else parameters.get("gpadmin_password"),
        gpadmin_uid=_integer(parameters.get("gpadmin_uid"), "gpadmin_uid", 1000, 60000),
        gpadmin_gid=_integer(parameters.get("gpadmin_gid"), "gpadmin_gid", 1000, 60000),
        coordinator_port=_port(parameters.get("coordinator_port"), "coordinator_port"),
        segment_port_base=_port(parameters.get("segment_port_base"), "segment_port_base"),
        mirror_port_base=_port(parameters.get("mirror_port_base"), "mirror_port_base"),
        replication_port_base=_port(parameters.get("replication_port_base"),
                                   "replication_port_base"),
        mirror_replication_port_base=_port(
            parameters.get("mirror_replication_port_base"),
            "mirror_replication_port_base"),
        coordinator_data_dir=_directory(parameters.get("coordinator_data_dir"),
                                        "coordinator_data_dir"),
        segment_primary_dir=_directory(parameters.get("segment_primary_dir"),
                                       "segment_primary_dir"),
        segment_mirror_dir=_directory(parameters.get("segment_mirror_dir"),
                                      "segment_mirror_dir"),
        segments_per_host=_integer(parameters.get("segments_per_host"),
                                   "segments_per_host", 1, 8),
        mirror_mode=str(parameters.get("mirror_mode", "")).lower(),
        database_name=parameters.get("database_name"),
        segment_prefix=parameters.get("segment_prefix"),
        binary_url=_optional_https(parameters.get("binary_url")),
    )
    if role == "pxf":
        pxf = section(parameters, "pxf-env")
        s3 = section(parameters, "pxf-s3")
        values.pxf_base_dir = _absolute_path(pxf.get("pxf_base_dir"), "pxf_base_dir")
        values.pxf_port = _port(pxf.get("pxf_port"), "pxf_port")
        values.pxf_java_home = _absolute_path(pxf.get("pxf_java_home"), "pxf_java_home")
        jvm = pxf.get("pxf_jvm_opts")
        if (not isinstance(jvm, str) or not jvm.strip() or len(jvm) > 512
                or any(ord(char) < 32 for char in jvm)):
            raise _configuration_error("Invalid pxf_jvm_opts")
        values.pxf_jvm_opts = jvm.strip()
        rpm_url = pxf.get("pxf_rpm_url")
        if (not isinstance(rpm_url, str)
                or not (rpm_url.startswith("http://") or rpm_url.startswith("https://"))
                or len(rpm_url) > 1024):
            raise _configuration_error("pxf_rpm_url must be an HTTP(S) URL")
        values.pxf_rpm_url = rpm_url
        values.pxf_s3_server = _identifier(
            pxf.get("pxf_s3_server_name"), "pxf_s3_server_name")
        values.s3_endpoint = _endpoint(s3.get("s3_endpoint"), "s3_endpoint")
        values.s3_access_key = _secret(s3.get("s3_access_key"), "s3_access_key")
        values.s3_secret_key = _secret(s3.get("s3_secret_key"), "s3_secret_key")
        values.s3_region = _identifier(s3.get("s3_region"), "s3_region", maximum=64)
        values.s3_use_ssl = _boolean(s3.get("s3_use_ssl"), "s3_use_ssl")
        values.s3_path_style = _boolean(s3.get("s3_path_style"), "s3_path_style")
        values.s3_verify_ssl = _boolean(s3.get("s3_verify_ssl"), "s3_verify_ssl")
    if values.mirror_mode not in {"spread", "none"}:
        raise _configuration_error("mirror_mode must be spread or none")
    if (not isinstance(values.database_name, str)
            or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", values.database_name) is None):
        raise _configuration_error("Invalid CloudBerry database name")
    if (not isinstance(values.segment_prefix, str)
            or re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,15}", values.segment_prefix) is None):
        raise _configuration_error("Invalid CloudBerry segment prefix")
    if len(segments) * values.segments_per_host < 2:
        raise _configuration_error(
            "CloudBerry needs at least two primary segment instances")
    if values.mirror_mode == "spread" and len(segments) <= values.segments_per_host:
        raise _configuration_error(
            "Spread mirroring needs more segment hosts than primary instances per host")
    directories = [values.coordinator_data_dir, values.segment_primary_dir,
                   values.segment_mirror_dir]
    if len(set(directories)) != len(directories):
        raise _configuration_error("CloudBerry data directories must be distinct")
    for directory in directories:
        for other in directories:
            if directory != other and Path(other) in Path(directory).parents:
                raise _configuration_error("CloudBerry data directories must not be nested")
    _ports(values)
    if include_content:
        values.init_content = render_gpinitsystem(parameters, values)
        values.init_sha256 = init_digest(values.init_content)
        values.gucs_content = _content(parameters, "cloudberry-gucs", required=False)
        values.guc_map = parse_gucs(values.gucs_content)
        values.gucs_sha256 = guc_digest(values.guc_map)
    return values


def coordinator_data_directory(values):
    return Path(values.coordinator_data_dir) / (values.segment_prefix + "-1")


def hostfile_gpinitsystem_text(values):
    return "".join(host + "\n" for host in values.segment_hosts)


def hostfile_exkeys_text(values):
    order = [values.coordinator_host]
    if values.standby_host:
        order.append(values.standby_host)
    order.extend(host for host in values.segment_hosts if host not in order)
    return "".join(host + "\n" for host in order)


def host_counts(values):
    return {host: values.segments_per_host for host in values.segment_hosts}

"""Configuration and native-file rendering for the Ambari HAI Platform service.

HAI Platform is normally deployed through ``one/hai-up.sh``.  This module
renders the equivalent docker-compose provider inputs directly from Ambari
properties: the ``override.toml`` platform configuration, the first-run
``init.sql`` seed and the docker-compose file used by the private Docker
daemon.  Secrets are accepted only from Ambari PASSWORD properties and are
never included in observations or error messages.
"""

import hashlib
import ipaddress
import json
import re
from urllib.parse import urlsplit

from native_config import ConfigurationError
from managed_runtime import host_value, port_value

SERVICE = "haiplatform"
SERVICE_NAME = "HAIPLATFORM"
PACKAGE_VERSION = "1.0.0.4"
SERVICE_VERSION = "1.0.0"
EXTENSION = "HAIPLATFORM/1.0"
COMPONENT = "HAIPLATFORM_SERVER"

SOFTWARE = "HAI Platform"
SOFTWARE_VERSION = "1.0.0"
SOFTWARE_LICENSE = "LGPL-3.0-only"
SOURCE_REPOSITORY = "https://github.com/opendeepinfra/hai-platform"
SOURCE_COMMIT = "7589fb175ff6858e6a9ba66837e2f8cff647ce51"
SOURCE_URL = "https://www.haiplatform.org/start/install.html"

IMAGE_REPOSITORY = "192.168.100.103:8083/opendeepinfra/hai-platform"
IMAGE_TAG = "7589fb1"
IMAGE_DIGEST = "sha256:cd68706dd9718d432f2f27c38f01faf2b8d9623bd13b577af4bd4dfad84e102c"
IMAGE_REF = IMAGE_REPOSITORY + "@" + IMAGE_DIGEST

DOCKER_VERSION = "29.7.2"
DOCKER_FILE = "docker-29.7.2.tgz"
DOCKER_URL = (
    "http://192.168.100.103:8081/repository/raw/ambari-env/"
    "jumpserver/1.1.0.0/docker-29.7.2.tgz"
)
DOCKER_SHA256 = "803d433f226db4776e1768fd319fc6c6e4935a456acf84fcc0080818b854bc8f"
DOCKER_SIZE = 85700518

COMPOSE_VERSION = "v2.40.3"
COMPOSE_FILE = "docker-compose-linux-x86_64"
COMPOSE_URL = (
    "http://192.168.100.103:8081/repository/raw/ambari-env/"
    "jumpserver/1.1.0.0/docker-compose-linux-x86_64"
)
COMPOSE_SHA256 = "dba9d98e1ba5bfe11d88c99b9bd32fc4a0624a30fafe68eea34d61a3e42fd372"
COMPOSE_SIZE = 76593282

# Paths owned by this management pack.
ROOT = "/opt/ambari-haiplatform"
DOCKER_BIN_DIR = ROOT + "/docker/bin"
CACHE_DIR = "/var/cache/ambari-haiplatform"
STATE_DIR = "/var/lib/ambari-haiplatform"
LOG_DIR = "/var/log/ambari-haiplatform"
CONFIG_ROOT = "/etc/ambari-haiplatform"
DOCKER_CONFIG_DIR = CONFIG_ROOT + "/docker"
DOCKER_DAEMON_CONFIG = DOCKER_CONFIG_DIR + "/daemon.json"
DOCKER_SOCKET = "/var/run/ambari-haiplatform-docker.sock"
DOCKER_HOST = "unix://" + DOCKER_SOCKET
DOCKER_EXEC_ROOT = "/var/run/ambari-haiplatform-docker"
DOCKER_PIDFILE = "/var/run/ambari-haiplatform-docker.pid"
DOCKER_UNIT = "/etc/systemd/system/ambari-haiplatform-docker.service"
DOCKER_UNIT_NAME = "ambari-haiplatform-docker.service"
DOCKER_OWNERSHIP_MARKER = STATE_DIR + "/docker-owner.json"
DOCKER_APPLIED_HASH = STATE_DIR + "/docker-applied.sha256"
DOCKER_BIN_MARKER = DOCKER_BIN_DIR + "/.ambari-haiplatform-docker.json"
CONTAINERD_ROOT = STATE_DIR + "/containerd"
CONTAINERD_STATE_DIR = "/run/ambari-haiplatform-containerd"
CONTAINERD_SOCKET = CONTAINERD_STATE_DIR + "/containerd.sock"
CONTAINERD_CONFIG = CONFIG_ROOT + "/containerd.toml"
CONTAINERD_UNIT = "/etc/systemd/system/ambari-haiplatform-containerd.service"
CONTAINERD_UNIT_NAME = "ambari-haiplatform-containerd.service"
CONTAINERD_OWNERSHIP_MARKER = STATE_DIR + "/containerd-owner.json"
CONTAINERD_APPLIED_HASH = STATE_DIR + "/containerd-applied.sha256"
DOCKER_CONFIG_MARKER = DOCKER_CONFIG_DIR + "/.ambari-haiplatform-compose.json"
COMPOSE_FILE_PATH = CONFIG_ROOT + "/docker-compose.yaml"
OVERRIDE_FILE = CONFIG_ROOT + "/override.toml"
INIT_SQL_FILE = CONFIG_ROOT + "/init.sql"
INSTALL_RECEIPT = STATE_DIR + "/install.json"
START_MARKER = STATE_DIR + "/started.json"
KUBE_MANIFEST = CONFIG_ROOT + "/kube-apply.yaml"
COMPOSE_PROJECT = "ambari-haiplatform"
CONTAINER_NAME = "ambari-haiplatform"
DOCKER_IMAGE_LABEL = "ambari.haiplatform.image_ref"
DOCKER_CONFIG_LABEL = "ambari.haiplatform.config_sha256"

DEFAULT_HTTP_PORT = 28190
DEFAULT_STUDIO_PORT = 28191
DEFAULT_POSTGRES_PORT = 35432
DEFAULT_REDIS_PORT = 36379
DEFAULT_TASK_NAMESPACE = "hai-platform"
DEFAULT_TRAINING_GROUP = "training"
DEFAULT_JUPYTER_GROUP = "jupyter_cpu"
DEFAULT_INGRESS_HOST = "haiplatform.local"
DEFAULT_SHARED_FS_ROOT = "/mnt/juicefs"
DEFAULT_INSECURE_REGISTRIES = "192.168.100.103:8083"
DEFAULT_KUBECONFIG_PATH = "/etc/kubernetes/admin.conf"
DEFAULT_POSTGRES_USER = "root"
DEFAULT_ADMIN_USER = "haiadmin"
DEFAULT_ADMIN_UID = 10020
BFF_ADMIN_UID = 10000
DEFAULT_MARS_PREFIX = "hai"
DEFAULT_NODE_GPUS = 0
MAX_CONFIG_BYTES = 256 * 1024
SECRET_MIN = 12
SECRET_MAX = 128

SAFE_HOST = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]*$")
SAFE_SECRET = re.compile(r"^[A-Za-z0-9_.-]+$")
SAFE_PATH = re.compile(r"^/[A-Za-z0-9_./-]+$")
SAFE_USER = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,31}$")
SAFE_SQL_USER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,31}$")
SAFE_GROUP = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,62}$")
SAFE_NAMESPACE = re.compile(r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$")
SAFE_LABEL_PREFIX = re.compile(r"^[a-z0-9]([-a-z0-9]{0,30}[a-z0-9])?$")
SAFE_IMAGE_REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]*@sha256:[0-9a-f]{64}$")
SAFE_SQL = re.compile(r"^[A-Za-z0-9_./:@{}<>=-]*$")


def _string(value, label, default=None):
    if value is None:
        if default is None:
            raise ConfigurationError("Missing configuration property: " + label)
        return default
    if not isinstance(value, str):
        raise ConfigurationError("Invalid configuration value: " + label)
    return value


def _integer(value, label, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ConfigurationError("Invalid integer configuration: " + label)
    if isinstance(value, str):
        value = value.strip()
        if not re.fullmatch(r"[0-9]{1,6}", value):
            raise ConfigurationError("Invalid integer configuration: " + label)
        value = int(value)
    if value < low or value > high:
        raise ConfigurationError("Out-of-range configuration: " + label)
    return value


def _boolean(value, label):
    if isinstance(value, bool):
        return value
    if not isinstance(value, str) or value.strip().lower() not in ("true", "false", "0", "1"):
        raise ConfigurationError("Invalid boolean configuration: " + label)
    return value.strip().lower() in ("true", "1")


def _port(value, label):
    if value is None or isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ConfigurationError("Invalid port configuration: " + label)
    text = str(value).strip()
    try:
        return port_value(text)
    except ValueError:
        raise ConfigurationError("Invalid port configuration: " + label)


def _host(value, label):
    value = _string(value, label).strip()
    try:
        return host_value(value)
    except ValueError:
        raise ConfigurationError("Invalid host configuration: " + label)


def _host_list(value, label):
    value = _string(value, label, "").strip()
    if not value:
        return []
    hosts = []
    for raw in value.split(","):
        host = raw.strip()
        if not host:
            raise ConfigurationError("Empty host entry in " + label)
        try:
            host = host_value(host)
        except ValueError:
            raise ConfigurationError("Invalid host entry in " + label)
        if host in hosts:
            raise ConfigurationError("Duplicate host entry in " + label)
        hosts.append(host)
    return sorted(hosts)


def _path(value, label, roots):
    value = _string(value, label).strip()
    if (not SAFE_PATH.fullmatch(value) or len(value) > 255
            or ".." in value.split("/") or "//" in value):
        raise ConfigurationError("Invalid path configuration: " + label)
    path = value.rstrip("/") or "/"
    if path in roots:
        raise ConfigurationError(label + " must not be a filesystem root")
    if not any(path == root or path.startswith(root + "/") for root in roots):
        raise ConfigurationError(label + " must be below " + ", ".join(roots))
    return path


def _absolute_path(value, label):
    value = _string(value, label).strip()
    if (not SAFE_PATH.fullmatch(value) or len(value) > 255
            or ".." in value.split("/") or "//" in value):
        raise ConfigurationError("Invalid path configuration: " + label)
    if value == "/":
        raise ConfigurationError(label + " must not be the filesystem root")
    return value.rstrip("/")


def _secret(value, label):
    value = _string(value, label, "")
    if (len(value) < SECRET_MIN or len(value) > SECRET_MAX
            or not SAFE_SECRET.fullmatch(value)):
        raise ConfigurationError(
            label + " must be %d-%d characters using A-Z, a-z, 0-9, underscore, dot or hyphen"
            % (SECRET_MIN, SECRET_MAX))
    return value


def _url(value, label, default):
    value = _string(value, label, "").strip()
    if not value:
        return default
    if len(value) > 2048 or any(ord(char) < 33 for char in value):
        raise ConfigurationError("Invalid URL configuration: " + label)
    try:
        parsed = urlsplit(value)
    except ValueError:
        raise ConfigurationError("Invalid URL configuration: " + label)
    if (parsed.scheme not in ("http", "https") or not parsed.hostname
            or parsed.username or parsed.password or parsed.query or parsed.fragment):
        raise ConfigurationError(
            "URL configuration must be HTTP(S) without credentials, query or fragment: " + label)
    return value


def _image_ref(value, label):
    value = _string(value, label).strip()
    if (len(value) > 400 or not SAFE_IMAGE_REF.fullmatch(value)
            or ".." in value.split("/") or "//" in value):
        raise ConfigurationError(
            label + " must be an image reference pinned by @sha256:<64 hex>")
    return value


def _registry_mirrors(value):
    value = _string(value, "registry_mirrors", "")
    if not value.strip():
        return []
    mirrors = []
    for raw in value.split(","):
        mirror = raw.strip()
        if not mirror:
            raise ConfigurationError("Empty registry_mirrors entry")
        parsed = urlsplit(mirror)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username
                or parsed.password or parsed.query or parsed.fragment
                or parsed.path not in ("", "/")):
            raise ConfigurationError(
                "registry_mirrors entries must be HTTPS origins without credentials or paths")
        normalized = "https://" + parsed.netloc
        if normalized in mirrors:
            raise ConfigurationError("Duplicate registry_mirrors entry")
        mirrors.append(normalized)
    if len(mirrors) > 5:
        raise ConfigurationError("At most five registry_mirrors entries are supported")
    return mirrors


def _registry_list(value, label):
    value = _string(value, label, "").strip()
    if not value:
        return []
    entries = []
    for raw in value.split(","):
        entry = raw.strip()
        if (not entry or len(entry) > 255
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.:-]*", entry)
                or ":://" in entry):
            raise ConfigurationError("Invalid registry entry in " + label)
        if entry in entries:
            raise ConfigurationError("Duplicate registry entry in " + label)
        entries.append(entry)
    if len(entries) > 10:
        raise ConfigurationError("At most ten " + label + " entries are supported")
    return entries


def _address(value, label):
    value = _string(value, label).strip()
    if not value:
        raise ConfigurationError(label + " is required")
    if "." in value and re.fullmatch(r"[0-9.]+", value):
        try:
            address = ipaddress.IPv4Address(value)
        except ValueError:
            raise ConfigurationError("Invalid IPv4 address configuration: " + label)
        if (address.is_loopback or address.is_unspecified or address.is_multicast
                or address.is_link_local):
            raise ConfigurationError("Unsupported IPv4 address configuration: " + label)
        return str(address)
    try:
        host = host_value(value)
    except ValueError:
        raise ConfigurationError("Invalid address configuration: " + label)
    if host.lower() in ("localhost", "0.0.0.0"):
        raise ConfigurationError("Unsupported address configuration: " + label)
    return host


def _ingress(value):
    value = _string(value, "ingress_host", DEFAULT_INGRESS_HOST).strip()
    if (not value or len(value) > 253 or not SAFE_HOST.fullmatch(value)
            or value.endswith(".") or ".." in value
            or re.fullmatch(r"[0-9.]+", value)):
        raise ConfigurationError("ingress_host must be a DNS name, not an IP address")
    return value


def _admin_uid(value):
    uid = _integer(value, "admin_uid", 1000, 2000000000)
    if uid == BFF_ADMIN_UID:
        raise ConfigurationError("admin_uid must differ from the reserved bff_admin uid")
    return uid


def _sql_safe(value, label):
    if not SAFE_SQL.fullmatch(value):
        raise ConfigurationError("Unsupported character in " + label)
    return value


def _derive(values, parameters):
    hosts = _host_list(parameters.get("server_hosts"), "server_hosts")
    if len(hosts) != 1:
        raise ConfigurationError("HAIPLATFORM_SERVER has cardinality 1; server_hosts must name one host")
    server_host = hosts[0]
    hostname = _host(parameters.get("hostname"), "hostname")
    if values["component"] == "server" and hostname != server_host:
        raise ConfigurationError(
            "The server action must run on the assigned HAIPLATFORM_SERVER host")

    training_nodes = _host_list(parameters.get("training_nodes"), "training_nodes")
    if not training_nodes:
        training_nodes = [server_host]
    jupyter_nodes = _host_list(parameters.get("jupyter_nodes"), "jupyter_nodes")
    if set(training_nodes) & set(jupyter_nodes):
        raise ConfigurationError("training_nodes and jupyter_nodes must not overlap")
    manager_nodes = _host_list(parameters.get("manager_nodes"), "manager_nodes")
    if not manager_nodes:
        manager_nodes = [training_nodes[0]]

    training_group = _string(parameters.get("training_group"), "training_group",
                             DEFAULT_TRAINING_GROUP).strip()
    if not training_group or not SAFE_GROUP.fullmatch(training_group):
        raise ConfigurationError("Invalid training_group")
    jupyter_group = _string(parameters.get("jupyter_group"), "jupyter_group",
                            DEFAULT_JUPYTER_GROUP).strip()
    if jupyter_group and not SAFE_GROUP.fullmatch(jupyter_group):
        raise ConfigurationError("Invalid jupyter_group")
    if jupyter_nodes and not jupyter_group:
        raise ConfigurationError("jupyter_group is required when jupyter_nodes is not empty")
    if jupyter_group and jupyter_group == training_group:
        raise ConfigurationError("training_group and jupyter_group must differ")
    if not jupyter_nodes:
        jupyter_group_env = ""
    else:
        jupyter_group_env = jupyter_group

    shared_fs_root = _path(parameters.get("shared_fs_root", DEFAULT_SHARED_FS_ROOT),
                           "shared_fs_root", ("/mnt", "/data", "/var/lib/ambari-haiplatform"))
    platform_path = shared_fs_root + "/hai-platform"
    kubeconfig_path = _absolute_path(parameters.get("kubeconfig_path", DEFAULT_KUBECONFIG_PATH),
                                     "kubeconfig_path")

    values.update({
        "server_hosts": hosts,
        "server_host": server_host,
        "hostname": hostname,
        "training_nodes": training_nodes,
        "jupyter_nodes": jupyter_nodes,
        "manager_nodes": manager_nodes,
        "training_group": training_group,
        "jupyter_group": jupyter_group,
        "jupyter_group_env": jupyter_group_env,
        "shared_fs_root": shared_fs_root,
        "platform_path": platform_path,
        "workspace_path": platform_path + "/workspace",
        "log_path": platform_path + "/log",
        "db_path": platform_path + "/db",
        "redis_path": platform_path + "/redis",
        "kubeconfig_bundle_dir": platform_path + "/kubeconfig",
        "kubeconfig_copy": platform_path + "/kubeconfig/config",
        "kubeconfig_path": kubeconfig_path,
        "http_port": _port(parameters.get("http_port", DEFAULT_HTTP_PORT), "http_port"),
        "studio_port": _port(parameters.get("studio_port", DEFAULT_STUDIO_PORT), "studio_port"),
        "postgres_port": _port(parameters.get("postgres_port", DEFAULT_POSTGRES_PORT), "postgres_port"),
        "redis_port": _port(parameters.get("redis_port", DEFAULT_REDIS_PORT), "redis_port"),
        "postgres_user": _string(parameters.get("postgres_user"), "postgres_user",
                                 DEFAULT_POSTGRES_USER).strip(),
        "admin_user": _string(parameters.get("admin_user"), "admin_user",
                              DEFAULT_ADMIN_USER).strip(),
        "admin_uid": _admin_uid(parameters.get("admin_uid", DEFAULT_ADMIN_UID)),
        "server_address": _address(parameters.get("server_address"), "server_address"),
        "ingress_host": _ingress(parameters.get("ingress_host")),
        "task_namespace": _string(parameters.get("task_namespace"), "task_namespace",
                                  DEFAULT_TASK_NAMESPACE).strip(),
        "mars_prefix": _string(parameters.get("mars_prefix"), "mars_prefix",
                               DEFAULT_MARS_PREFIX).strip(),
        "node_gpus": _integer(parameters.get("node_gpus", DEFAULT_NODE_GPUS), "node_gpus", 0, 64),
        "has_rdma_hca_resource": _boolean(
            parameters.get("has_rdma_hca_resource", "0"), "has_rdma_hca_resource"),
        "image_ref": _image_ref(parameters.get("image_ref", IMAGE_REF), "image_ref"),
        "train_image": _image_ref(parameters.get("train_image") or parameters.get("image_ref", IMAGE_REF),
                                  "train_image"),
        "docker_url": _url(parameters.get("docker_url"), "docker_url", DOCKER_URL),
        "compose_url": _url(parameters.get("compose_url"), "compose_url", COMPOSE_URL),
        "registry_mirrors": _registry_mirrors(parameters.get("registry_mirrors")),
        "insecure_registries": _registry_list(
            parameters.get("insecure_registries", DEFAULT_INSECURE_REGISTRIES),
            "insecure_registries"),
    })
    values["platform_path"] = _sql_safe(values["platform_path"], "platform_path")
    values["workspace_path"] = _sql_safe(values["workspace_path"], "workspace_path")
    values["log_path"] = _sql_safe(values["log_path"], "log_path")
    if not SAFE_SQL_USER.fullmatch(values["postgres_user"]):
        raise ConfigurationError("postgres_user must be a simple SQL identifier")
    if (not SAFE_USER.fullmatch(values["admin_user"])
            or values["admin_user"].lower() == "bff_admin"):
        raise ConfigurationError("Invalid admin_user")
    if not SAFE_NAMESPACE.fullmatch(values["task_namespace"]):
        raise ConfigurationError("task_namespace must be a DNS-1123 label")
    if not SAFE_LABEL_PREFIX.fullmatch(values["mars_prefix"]):
        raise ConfigurationError("mars_prefix must be a lowercase Kubernetes label prefix")
    ports = [values["http_port"], values["studio_port"],
             values["postgres_port"], values["redis_port"]]
    if len(set(ports)) != len(ports):
        raise ConfigurationError(
            "http_port, studio_port, postgres_port and redis_port must be distinct")
    return values


def parse_parameters(parameters):
    if not isinstance(parameters, dict):
        raise ConfigurationError("HAI Platform parameters must be an object")
    component = parameters.get("component")
    if component not in (None, "server", "check"):
        raise ConfigurationError("Unknown HAI Platform component role")
    values = {"component": component or "server"}
    secrets = {}
    for key in ("postgres_password", "redis_password", "admin_token", "bff_admin_token"):
        value = _secret(parameters.get(key), key)
        secrets[key] = value
        values[key] = value
    if len(set(secrets.values())) != 4:
        raise ConfigurationError(
            "postgres_password, redis_password, admin_token and bff_admin_token must be distinct")
    return _derive(values, parameters)


def _toml_string(value, label):
    if "'" in value or "\n" in value or "\r" in value:
        raise ConfigurationError("Unsupported character in " + label)
    return "'" + value + "'"


def render_override_toml(values):
    platform_path = values["platform_path"]
    lines = [
        "# Managed by the Ambari HAIPLATFORM management pack.",
        "# Generated from haiplatform-env; save and restart the service to apply.",
        "# Do not edit this file directly: it is replaced by configure.",
        "",
        "[[experiment.log.dist]]",
        "role = 'internal'",
        "dir = " + _toml_string(platform_path + "/workspace/log/{user_name}", "log path"),
        "",
        "[database.postgres.primary]",
        "host = " + _toml_string(values["server_address"], "server_address"),
        "port = %d" % values["postgres_port"],
        "user = " + _toml_string(values["postgres_user"], "postgres_user"),
        "password = " + _toml_string(values["postgres_password"], "postgres_password"),
        "",
        "[database.postgres.secondary]",
        "host = " + _toml_string(values["server_address"], "server_address"),
        "port = %d" % values["postgres_port"],
        "user = " + _toml_string(values["postgres_user"], "postgres_user"),
        "password = " + _toml_string(values["postgres_password"], "postgres_password"),
        "",
        "[database.redis]",
        "host = " + _toml_string(values["server_address"], "server_address"),
        "port = %d" % values["redis_port"],
        "db = 0",
        "password = " + _toml_string(values["redis_password"], "redis_password"),
        "",
        "[scheduler]",
        "default_group = " + _toml_string(values["training_group"], "training_group"),
        "",
        "[launcher]",
        "api_server = " + _toml_string(
            values["server_address"] + ":" + str(values["http_port"]), "api_server"),
        "manager_nodes = [" + ", ".join(
            _toml_string(node, "manager_nodes") for node in values["manager_nodes"]) + "]",
        "manager_image = " + _toml_string(values["image_ref"], "image_ref"),
        "",
        "[launcher.task_namespaces_by_role]",
        "internal = " + _toml_string(values["task_namespace"], "task_namespace"),
        "external = " + _toml_string(values["task_namespace"] + "-external", "task_namespace"),
        "",
        "[launcher.manager_envs]",
        "KUBECONFIG = '/root/.kube/config'",
        "HAS_RDMA_HCA_RESOURCE = '%s'" % ("1" if values["has_rdma_hca_resource"] else "0"),
        "",
        "[launcher.manager_mounts]",
        "kubeconfig = " + _toml_string(
            values["kubeconfig_bundle_dir"] + ":/root/.kube", "kubeconfig_bundle_dir"),
        "",
        "[jupyter]",
        "shared_node_group_prefix = " + _toml_string(
            values["jupyter_group"] if values["jupyter_nodes"] else "", "jupyter_group"),
        "",
        "[jupyter.builtin_services.jupyter.environ.internal]",
        "JUPYTER_DIR = " + _toml_string(
            platform_path + "/workspace/{user_name}/jupyter", "jupyter path"),
        "",
        "[jupyter.builtin_services.jupyter.environ.external]",
        "JUPYTER_DIR = " + _toml_string(
            platform_path + "/workspace/{user_name}/jupyter", "jupyter path"),
        "",
        "[jupyter.ingress_host]",
        "internal = " + _toml_string(values["ingress_host"], "ingress_host"),
        "external = " + _toml_string(values["ingress_host"], "ingress_host"),
        "studio = " + _toml_string(values["ingress_host"], "ingress_host"),
        "",
    ]
    return "\n".join(lines)


def _json_sql(value):
    return value.replace("'", "''")


def render_init_sql(values):
    platform_path = values["platform_path"]
    workspace = values["workspace_path"]
    server_http = "http://%s:%d" % (values["server_address"], values["http_port"])
    studio_http = "http://%s:%d" % (values["server_address"], values["studio_port"])
    studio_ws = "ws://%s:%d" % (values["server_address"], values["studio_port"])
    environments = {
        "BFF_URL": studio_http,
        "WS_URL": studio_ws,
        "CLUSTER_SERVER_URL": server_http,
    }
    environment_json = _json_sql(json.dumps({"environments": environments, "python": "/usr/bin/python3.8"},
                                             sort_keys=True))
    user_rows = [
        "('10000', 'bff_admin', '%s', 'internal', true, 'hfai')" % values["bff_admin_token"],
        "('%d', '%s', '%s', 'internal', true, 'hfai')" % (
            values["admin_uid"], values["admin_user"], values["admin_token"]),
    ]
    host_rows = []
    for node in values["training_nodes"]:
        host_rows.append("('%s', %d, 'gpu', 'training', '%s', 'A')" % (
            node, values["node_gpus"], values["training_group"]))
    for node in values["jupyter_nodes"]:
        host_rows.append("('%s', %d, 'gpu', 'training', '%s', 'A')" % (
            node, values["node_gpus"], values["jupyter_group"]))
    quota_rows = [
        "('public', 'node-%s-HIGH', 10)" % values["training_group"],
        "('public', 'node', 1)",
        "('public', 'port', 1)",
        "('public', 'train_environment:hai_base', 1)",
        "('public', 'cap:IPC_LOCK', 1)",
    ]
    if values["jupyter_nodes"]:
        quota_rows.append("('public', 'jupyter:%s', 100012810)" % values["jupyter_group"])
    sql = """-- First-run seed for HAI Platform. Generated by the Ambari HAIPLATFORM pack.
-- This file contains the initial user tokens and is mode 0600. It is applied only
-- when the database is empty; later edits do not rotate existing credentials.

INSERT INTO "storage" ("host_path", "mount_path", "owners", "conditions", "mount_type", "read_only", "action", "active")
VALUES
      ('marsv2-scripts-{task.id}:suspend_helper.py', '/marsv2/scripts/suspend_helper.py', '{public}', '{}'::varchar[], 'configmap', true, 'add', true),
      ('marsv2-scripts-{task.id}:task_log_helper.py', '/marsv2/scripts/task_log_helper.py', '{public}', '{}'::varchar[], 'configmap', true, 'add', true),
      ('marsv2-scripts-{task.id}:stop_helper.py', '/marsv2/scripts/stop_helper.py', '{public}', '{}'::varchar[], 'configmap', true, 'add', true),
      ('marsv2-scripts-{task.id}:validate_image.sh', '/marsv2/scripts/validate_image.sh', '{public}', '{}'::varchar[], 'configmap', true, 'add', true),
      ('marsv2-scripts-{task.id}:waiting_for_master.sh', '/marsv2/scripts/waiting_for_master.sh', '{public}', '{}'::varchar[], 'configmap', true, 'add', true),
      ('marsv2-scripts-{task.id}:waiting_pods_done.py', '/marsv2/scripts/waiting_pods_done.py', '{public}', '{}'::varchar[], 'configmap', true, 'add', true),
      ('marsv2-scripts-{task.id}:start_jupyter_with_ext.sh', '/marsv2/scripts/start_jupyter_with_ext.sh', '{public}', '{}'::varchar[], 'configmap', true, 'add', true),
      ('marsv2-scripts-{task.id}:hf_login_handler.py', '/marsv2/scripts/hf_login_handler.py', '{public}', '{}'::varchar[], 'configmap', true, 'add', true),
      ('marsv2-scripts-{task.id}:hf_kernel_spec_manager.py', '/marsv2/scripts/hf_kernel_spec_manager.py', '{public}', '{}'::varchar[], 'configmap', true, 'add', true),
      ('marsv2-entrypoints-{task.id}', '/marsv2/entrypoints', '{public}', '{}'::varchar[], 'configmap', true, 'add', true)
ON CONFLICT DO NOTHING;

INSERT INTO "storage" ("host_path", "mount_path", "owners", "conditions", "mount_type", "read_only", "action", "active")
VALUES
      ('__WORKSPACE__/{user.user_name}', '__WORKSPACE__/{user.user_name}', '{public}', '{}'::varchar[], 'Directory', false, 'add', true)
ON CONFLICT DO NOTHING;

INSERT INTO "quota" ("user_name", "resource", "quota")
VALUES
      __QUOTAS__
ON CONFLICT DO NOTHING;

INSERT INTO "user" ("user_id", "user_name", "token", "role", "active", "shared_group")
VALUES
      __USERS__
ON CONFLICT DO NOTHING;

INSERT INTO "user_group" ("user_name", "group")
VALUES
      ('__ADMIN_USER__', 'root')
ON CONFLICT DO NOTHING;

INSERT INTO "train_environment" ("env_name", "image", "schema_template", "config")
VALUES
      ('hai_base', '__TRAIN_IMAGE__', '', '__CONFIG__')
ON CONFLICT DO NOTHING;

INSERT INTO "host" ("node", "gpu_num", "type", "use", "origin_group", "room")
VALUES
      __HOSTS__
ON CONFLICT DO NOTHING;
"""
    sql = (sql.replace("__WORKSPACE__", workspace)
              .replace("__QUOTAS__", ",\n      ".join(quota_rows))
              .replace("__USERS__", ",\n      ".join(user_rows))
              .replace("__ADMIN_USER__", values["admin_user"])
              .replace("__TRAIN_IMAGE__", values["train_image"])
              .replace("__CONFIG__", environment_json)
              .replace("__HOSTS__", ",\n      ".join(host_rows)))
    return sql


def render_docker_compose(values, config_digest):
    env = [
        ("KUBECONFIG", "/root/.kube/config"),
        ("PG_DATA_DIR", "/var/lib/postgresql/12/main"),
        ("MARS_PREFIX", values["mars_prefix"]),
        ("TRAINING_GROUP", values["training_group"]),
        ("JUPYTER_GROUP", values["jupyter_group_env"]),
        ("TRAINING_NODES", " ".join(values["training_nodes"])),
        ("JUPYTER_NODES", " ".join(values["jupyter_nodes"])),
        ("HAI_SERVER_ADDR", values["server_address"] + ":" + str(values["http_port"])),
        ("INGRESS_HOST", values["ingress_host"]),
        ("POSTGRES_USER", values["postgres_user"]),
        ("POSTGRES_PASSWORD", values["postgres_password"]),
        ("REDIS_PASSWORD", values["redis_password"]),
        ("BFF_ADMIN_TOKEN", values["bff_admin_token"]),
        ("BFF_ADDR", values["server_address"] + ":" + str(values["studio_port"])),
    ]
    environment_lines = []
    for key, value in env:
        environment_lines.append('      %s: "%s"' % (key, value))
    script = """services:
  haiplatform:
    image: "%(image)s"
    container_name: "%(container)s"
    restart: unless-stopped
    labels:
      "%(image_label)s": "%(image)s"
      "%(config_label)s": "%(digest)s"
    ports:
      - "0.0.0.0:%(http)d:80"
      - "0.0.0.0:%(studio)d:8080"
      - "0.0.0.0:%(postgres)d:5432"
      - "0.0.0.0:%(redis)d:6379"
    volumes:
      - "%(kube_dir)s:/root/.kube:ro"
      - "%(log_path)s:/high-flyer/log"
      - "%(db_path)s:/var/lib/postgresql/12/main"
      - "%(redis_path)s:/var/lib/redis"
      - "%(log_path)s/postgresql:/var/log/postgresql"
      - "%(log_path)s/redis:/var/log/redis"
      - "%(workspace)s:%(workspace)s"
      - "%(init_sql)s:/tmp/init.sql:ro"
      - "%(override)s:/etc/hai_one_config/override.toml:ro"
    environment:
%(environment)s
    command: >
      bash -c "cd /high-flyer/code/multi_gpu_runner_server && bash one/entrypoint.sh"
""" % {
        "image": values["image_ref"],
        "container": CONTAINER_NAME,
        "image_label": DOCKER_IMAGE_LABEL,
        "config_label": DOCKER_CONFIG_LABEL,
        "digest": config_digest,
        "http": values["http_port"],
        "studio": values["studio_port"],
        "postgres": values["postgres_port"],
        "redis": values["redis_port"],
        "kube_dir": values["kubeconfig_bundle_dir"],
        "log_path": values["log_path"],
        "db_path": values["db_path"],
        "redis_path": values["redis_path"],
        "workspace": values["workspace_path"],
        "init_sql": INIT_SQL_FILE,
        "override": OVERRIDE_FILE,
        "environment": "\n".join(environment_lines),
    }
    return script


def _sanitized_settings(values):
    keep = [
        "server_host", "server_address", "ingress_host", "shared_fs_root",
        "platform_path", "workspace_path", "log_path", "db_path", "redis_path",
        "kubeconfig_path", "kubeconfig_bundle_dir", "kubeconfig_copy",
        "http_port", "studio_port", "postgres_port", "redis_port",
        "postgres_user", "admin_user", "admin_uid", "training_group",
        "jupyter_group", "jupyter_group_env", "training_nodes", "jupyter_nodes",
        "manager_nodes", "node_gpus", "has_rdma_hca_resource", "task_namespace",
        "mars_prefix", "image_ref", "train_image", "docker_url", "compose_url",
        "registry_mirrors", "insecure_registries",
    ]
    return dict((key, values[key]) for key in keep)


def render_configuration(values, kubeconfig_sha256):
    if not isinstance(kubeconfig_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", kubeconfig_sha256):
        raise ConfigurationError("Invalid kubeconfig digest")
    override_toml = render_override_toml(values)
    init_sql = render_init_sql(values)
    base = {
        "override_sha256": hashlib.sha256(override_toml.encode("utf-8")).hexdigest(),
        "init_sql_sha256": hashlib.sha256(init_sql.encode("utf-8")).hexdigest(),
        "kubeconfig_sha256": kubeconfig_sha256,
        "settings": _sanitized_settings(values),
    }
    digest = hashlib.sha256(
        json.dumps(base, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    compose = render_docker_compose(values, digest)
    files = {
        "override.toml": override_toml,
        "init.sql": init_sql,
        "docker-compose.yaml": compose,
    }
    return files, digest


def secret_file_mode():
    return 0o600

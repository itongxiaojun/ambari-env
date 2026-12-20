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

import base64
import fcntl
import hashlib
import ipaddress
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.parse
import urllib.request
from contextlib import contextmanager
from pathlib import Path

from managed_runtime import host_value, no_links, result as make_result
from native_config import content as native_content, ConfigurationError
from observations import atomic_json, validate_request

SERVICE = "k8s"
SOFTWARE = "Kubernetes"
PACKAGE_VERSION = "1.0.0.25"
KUBERNETES_VERSION = "1.37.4"
KUBERNETES_TAG = "v1.37.4"
CONTAINERD_VERSION = "2.4.3"
RUNC_VERSION = "1.6.0"
CNI_PLUGINS_VERSION = "1.10.0"
FLANNEL_VERSION = "0.28.11"
PAUSE_VERSION = "3.10.2"
ETCD_VERSION = "3.7.0-0"
COREDNS_VERSION = "v1.14.6"
NETWORK_CHECK_IMAGE = "docker.io/library/busybox@sha256:73aaf090f3d85aa34ee199857f03fa3a95c8ede2ffd4cc2cdb5b94e566b11662"
HEADLAMP_VERSION = "0.46.0"
HEADLAMP_IMAGE = "ghcr.io/headlamp-k8s/headlamp:v0.46.0@sha256:8a0ef97527544baa2b35825940ddf4db6e2d09c30cd5aa31fd269ff604cc8b75"
HEADLAMP_NAMESPACE = "headlamp"
HEADLAMP_NODE_PORT_DEFAULT = 30080
DEFAULT_IMAGE_REPOSITORY = "registry.k8s.io"

ETC = Path("/etc/ambari-k8s")
LOG_DIR = Path("/var/log/ambari-k8s")
CACHE = Path("/var/cache/ambari-mpacks/k8s")
STATE_RUNTIME = ETC / "runtime.json"
STATE_INITIALIZING = ETC / "initializing.json"
STATE_INITIALIZED = ETC / "initialized.json"
STATE_APPLIED = ETC / "applied.json"
STATE_OWNED = ETC / "ownership.json"
HEADLAMP_MANIFEST = ETC / "headlamp.yaml"
CNI_FILE = ETC / "kube-flannel.yaml"
LOCK_FILE = Path("/run/lock/ambari-k8s.lock")

KUBEADM = Path("/usr/local/bin/kubeadm")
KUBELET = Path("/usr/local/bin/kubelet")
KUBECTL = Path("/usr/local/bin/kubectl")
CONTAINERD = Path("/usr/local/bin/containerd")
RUNC = Path("/usr/local/sbin/runc")
CTR = Path("/usr/local/bin/ctr")
CONTAINERD_SHIM = Path("/usr/local/bin/containerd-shim-runc-v2")

ETC_KUBERNETES = Path("/etc/kubernetes")
ADMIN_KUBECONFIG = ETC_KUBERNETES / "admin.conf"
KUBELET_KUBECONFIG = ETC_KUBERNETES / "kubelet.conf"
KUBELET_CONFIG = Path("/var/lib/kubelet/config.yaml")
KUBELET_FLAGS = Path("/var/lib/kubelet/kubeadm-flags.env")
KUBELET_UNIT = Path("/etc/systemd/system/kubelet.service")
KUBELET_DROPIN_DIR = Path("/etc/systemd/system/kubelet.service.d")
KUBELET_DROPIN = KUBELET_DROPIN_DIR / "10-kubeadm.conf"
CONTAINERD_CONFIG = Path("/etc/containerd/config.toml")
CONTAINERD_UNIT = Path("/etc/systemd/system/containerd.service")
CNI_BIN = Path("/opt/cni/bin")
CNI_CONF = Path("/etc/cni/net.d")
CRI_SOCKET = "unix:///run/containerd/containerd.sock"

API_PORT = 6443
KUBELET_PORT = 10250
ETCD_DATA_DIR = Path("/var/lib/k8s-etcd")
ETCD_CLIENT_PORT = 12379
ETCD_PEER_PORT = 12380

BASE_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

ARTIFACTS = {
    "kubeadm": {
        "url": "https://dl.k8s.io/release/v1.37.4/bin/linux/amd64/kubeadm",
        "filename": "kubeadm-" + KUBERNETES_TAG,
        "sha256": "f1f1220ac7efed54cae24a273207986317677c086f45c0ef95e4359b20bd7acd",
        "sha512": "9d8dcbe17c744beed5182c89a59967c77b355e40932d30474de6457d982b161b143cd49860e7dd5b979e75df820b1375d8d26fdeea305324f55f5a2def37d952",
        "destination": KUBEADM,
        "maximum": 128 * 1024 ** 2,
    },
    "kubelet": {
        "url": "https://dl.k8s.io/release/v1.37.4/bin/linux/amd64/kubelet",
        "filename": "kubelet-" + KUBERNETES_TAG,
        "sha256": "a5ff029af81e589483737d40bf1e1a755bdee0cc84eebddcb270999cfbe209cf",
        "sha512": "efe488a0313937cb48329692342abcb7896b23b47efded19a213cdae108acfd5e5bb886ed0ccf3c7487d9651b11e225623c0fa8b1726ea35696675ebb3f09dd7",
        "destination": KUBELET,
        "maximum": 128 * 1024 ** 2,
    },
    "kubectl": {
        "url": "https://dl.k8s.io/release/v1.37.4/bin/linux/amd64/kubectl",
        "filename": "kubectl-" + KUBERNETES_TAG,
        "sha256": "dbb78632a3ce9f64c5dbe98bf4200d3063ef67f806745cdf95caf0e1497f4ca8",
        "sha512": "86debc1289cac40f7f9297f6250e71e8140d2acb4f2c0fc3a0464cbee637adb125497b3eeb0f8afbdbc828282ad8b2e44632aa998e85c392865743a82ebfd992",
        "destination": KUBECTL,
        "maximum": 128 * 1024 ** 2,
    },
    "runc": {
        "url": "https://github.com/opencontainers/runc/releases/download/v1.6.0/runc.amd64",
        "filename": "runc-" + RUNC_VERSION + ".amd64",
        "sha256": "84da88622bbfa6dcccf52262ef52e81847ff5831190be71fdc7db1358bd199a4",
        "sha512": "a6051ce0af9a4563331fe10a2d4798bfff66fa2cd1eec726e7251cef3b7a9a2c536ebe95dc475cc509a56152dc70b9287787f65c938f0faaa977dd632bc42de8",
        "destination": RUNC,
        "maximum": 64 * 1024 ** 2,
    },
    "containerd": {
        "url": "https://github.com/containerd/containerd/releases/download/v2.4.3/containerd-static-2.4.3-linux-amd64.tar.gz",
        "filename": "containerd-static-2.4.3-linux-amd64.tar.gz",
        "sha256": "3c04696609939393e9943924009ce39177bdf0718d742b35796cb2b42adcbf05",
        "sha512": "fd9507b458ab0607d2d2d257561b4b62a8af551e666ec9cc4068876171ec1ac08d420afcef8b953aad22f9f7f6518553c6b55a95ba808119cc96daea6b6c91a5",
        "maximum": 128 * 1024 ** 2,
        "members": {
            "bin/containerd": CONTAINERD,
            "bin/containerd-shim-runc-v2": CONTAINERD_SHIM,
            "bin/ctr": CTR,
        },
    },
    "cni_plugins": {
        "url": "https://github.com/containernetworking/plugins/releases/download/v1.10.0/cni-plugins-linux-amd64-v1.10.0.tgz",
        "filename": "cni-plugins-linux-amd64-v" + CNI_PLUGINS_VERSION + ".tgz",
        "sha256": "ce8603d6a1bd448efba5bd6dc44f38dce349f821aa57e1bb354b52628ebf1853",
        "sha512": "daa4db7a2af83e1d5256843244f328d49327ff12574ad78e4444209b96eb69fa76501da8eb182206d96e411c7a51606971d100fb098ed5cf24fb3d57218c1a16",
        "maximum": 128 * 1024 ** 2,
        "plugin_members": (
            "bridge", "macvlan", "ipvlan", "vrf", "tap", "loopback", "tuning",
            "host-local", "ptp", "static", "dhcp", "sbr", "firewall", "dummy",
            "portmap", "bandwidth", "vlan", "host-device",
        ),
    },
}

IMAGES = {
    "kube-apiserver": DEFAULT_IMAGE_REPOSITORY + "/kube-apiserver:" + KUBERNETES_TAG,
    "kube-controller-manager": DEFAULT_IMAGE_REPOSITORY + "/kube-controller-manager:" + KUBERNETES_TAG,
    "kube-scheduler": DEFAULT_IMAGE_REPOSITORY + "/kube-scheduler:" + KUBERNETES_TAG,
    "kube-proxy": DEFAULT_IMAGE_REPOSITORY + "/kube-proxy:" + KUBERNETES_TAG,
    "etcd": DEFAULT_IMAGE_REPOSITORY + "/etcd:" + ETCD_VERSION,
    "pause": DEFAULT_IMAGE_REPOSITORY + "/pause:" + PAUSE_VERSION,
    "coredns": DEFAULT_IMAGE_REPOSITORY + "/coredns/coredns:" + COREDNS_VERSION,
}

KUBELET_UNIT_TEXT = """[Unit]
Description=kubelet: The Kubernetes Node Agent
Documentation=https://kubernetes.io/docs/
Wants=network-online.target
After=network-online.target containerd.service
Wants=containerd.service

[Service]
ExecStart=/usr/local/bin/kubelet
Restart=always
StartLimitInterval=0
RestartSec=10

[Install]
WantedBy=multi-user.target
"""

KUBELET_DROPIN_TEXT = """[Service]
Environment="KUBELET_KUBECONFIG_ARGS=--bootstrap-kubeconfig=/etc/kubernetes/bootstrap-kubelet.conf --kubeconfig=/etc/kubernetes/kubelet.conf"
Environment="KUBELET_CONFIG_ARGS=--config=/var/lib/kubelet/config.yaml"
EnvironmentFile=-/var/lib/kubelet/kubeadm-flags.env
EnvironmentFile=-/etc/default/kubelet
Environment="KUBELET_EXTRA_ARGS="
ExecStart=
ExecStart=/usr/local/bin/kubelet $KUBELET_KUBECONFIG_ARGS $KUBELET_CONFIG_ARGS $KUBELET_KUBEADM_ARGS $KUBELET_EXTRA_ARGS
"""

CONTAINERD_UNIT_TEXT = """[Unit]
Description=containerd container runtime
Documentation=https://containerd.io
After=network.target dbus.service

[Service]
ExecStartPre=-/sbin/modprobe overlay
ExecStart=/usr/local/bin/containerd
Type=notify
Delegate=yes
KillMode=process
Restart=always
RestartSec=5
LimitNPROC=infinity
LimitCORE=infinity
TasksMax=infinity
OOMScoreAdjust=-999

[Install]
WantedBy=multi-user.target
"""


class ServiceError(RuntimeError):
    def __init__(self, stage, message, **details):
        super().__init__(message)
        self.stage = stage
        self.message = message
        self.details = {key: value for key, value in details.items() if value is not None}

    def observation(self):
        value = {"stage": self.stage, "configuration_error": self.message}
        value.update(self.details)
        return value


def redact(text):
    if not isinstance(text, str):
        return text
    # Never emit a kubeadm bootstrap token or a PEM private key in an error.
    text = re.sub(r"(?<![a-z0-9])[a-z0-9]{6}\.[a-z0-9]{16}(?![a-z0-9])", "<redacted-token>", text)
    text = re.sub(r"-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----", "<redacted-private-key>", text, flags=re.S)
    return text[:4096]


def describe(error):
    if isinstance(error, ServiceError):
        return error.observation()
    message = redact(str(error).strip())
    value = {"error_type": type(error).__name__}
    if message:
        value["configuration_error"] = message
    return value


def file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        while True:
            block = stream.read(1024 * 1024)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def ensure_dir(path, mode=0o750):
    path = Path(path)
    no_links(path)
    path.mkdir(parents=True, exist_ok=True, mode=mode)
    os.chmod(str(path), mode)
    return path


def write_file(path, value, mode=0o644):
    path = Path(path)
    no_links(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = value.encode("utf-8") if isinstance(value, str) else value
    descriptor, temporary = tempfile.mkstemp(prefix=".ambari-k8s-", dir=str(path.parent))
    try:
        with os.fdopen(descriptor, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, str(path))
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return path


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def command_environment():
    environment = dict(os.environ)
    environment["PATH"] = BASE_PATH
    environment.pop("KUBECONFIG", None)
    environment.pop("PYTHONPATH", None)
    environment.pop("PYTHONHOME", None)
    return environment


def run_command(command, timeout=60, env=None, capture=False, log_name=None, token=None):
    arguments = [str(part) for part in command]
    try:
        completed = subprocess.run(arguments, stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                                   stderr=subprocess.PIPE, timeout=timeout, check=False,
                                   env=env or command_environment(), universal_newlines=True)
    except subprocess.TimeoutExpired:
        raise ServiceError("command", "A required command timed out; inspect the service journal")
    except OSError:
        raise ServiceError("command", "A required command could not be started")
    if completed.returncode != 0:
        if log_name:
            try:
                ensure_dir(LOG_DIR, 0o700)
                text = redact((completed.stderr or "") + (completed.stdout if capture and completed.stdout else ""))
                write_file(LOG_DIR / log_name, text, 0o600)
            except Exception:
                pass
        raise ServiceError("command", "A required command failed; inspect the service journal")
    return completed.stdout if capture else ""


@contextmanager
def cluster_lock():
    ensure_dir(Path("/run/lock"), 0o755)
    no_links(LOCK_FILE)
    with LOCK_FILE.open("a") as guard:
        fcntl.flock(guard.fileno(), fcntl.LOCK_EX)
        yield


def check_platform():
    if os.geteuid() != 0:
        raise ServiceError("preflight", "The K8S service must run as root")
    if platform.system() != "Linux" or platform.machine() not in {"x86_64", "amd64"}:
        raise ServiceError("preflight", "This release supports Linux x86_64 only")
    if not Path("/run/systemd/system").is_dir():
        raise ServiceError("preflight", "systemd is required on the node")
    if not Path("/sys/fs/cgroup/cgroup.controllers").is_file():
        raise ServiceError("preflight", "cgroup v2 is required by this Kubernetes release")
    try:
        swaps = [line for line in Path("/proc/swaps").read_text(encoding="utf-8").splitlines()[1:] if line.strip()]
    except OSError:
        swaps = ["unreadable"]
    if swaps:
        raise ServiceError("preflight", "Swap is enabled; disable it before installing Kubernetes")


def require_commands(names):
    for name in names:
        if shutil.which(name, path=BASE_PATH) is None:
            raise ServiceError("preflight", "Required OS command is missing: " + name)


def prepare_host():
    require_commands(("modprobe", "sysctl", "iptables", "ip6tables", "ip", "socat", "conntrack", "ethtool", "ebtables", "systemctl"))
    ensure_dir(Path("/etc/modules-load.d"), 0o755)
    ensure_dir(Path("/etc/sysctl.d"), 0o755)
    write_file(Path("/etc/modules-load.d/ambari-k8s.conf"),
               "overlay\nbr_netfilter\nvxlan\n", 0o644)
    for module in ("overlay", "br_netfilter", "vxlan"):
        # In a privileged container the loaded module is visible under
        # /sys/module even when /lib/modules has no files for the host kernel,
        # so modprobe would fail after the module was already loaded.
        if Path("/sys/module", module).is_dir():
            continue
        run_command(["/usr/sbin/modprobe", module], timeout=60, capture=True, log_name="modprobe-" + module + ".log")
    settings = [
        ("net.ipv4.ip_forward", "1"),
        ("net.bridge.bridge-nf-call-iptables", "1"),
    ]
    if Path("/proc/sys/net/bridge/bridge-nf-call-ip6tables").exists():
        settings.append(("net.bridge.bridge-nf-call-ip6tables", "1"))
    write_file(Path("/etc/sysctl.d/99-ambari-k8s.conf"),
               "".join(key + " = " + value + "\n" for key, value in settings), 0o644)
    run_command(["/usr/sbin/sysctl", "-p", "/etc/sysctl.d/99-ambari-k8s.conf"], timeout=60,
                capture=True, log_name="sysctl.log")


def local_ipv4_networks():
    completed = subprocess.run(["/usr/sbin/ip", "-o", "-4", "addr", "show"], stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, timeout=30, check=False, universal_newlines=True)
    if completed.returncode != 0:
        raise ServiceError("preflight", "Could not inspect the node interface addresses")
    networks = []
    for line in completed.stdout.splitlines():
        match = re.search(r"\binet\s+([0-9]+\.[0-9]+\.[0-9]+\.[0-9]+/[0-9]+)\b", line)
        if match:
            networks.append(match.group(1))
    return networks


def assert_no_cidr_overlap(pod_cidr, service_cidr):
    for local in local_ipv4_networks():
        localnet = ipaddress.ip_network(local, strict=False)
        for name, net in (("pod_network_cidr", pod_cidr), ("service_network_cidr", service_cidr)):
            if net.overlaps(localnet):
                raise ServiceError("preflight", name + " overlaps a node interface network: " + local)


def port_free(port):
    family = socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("0.0.0.0", int(port)))
        except OSError:
            return False
    return True


def check_api_reachable(endpoint, timeout=5):
    try:
        with socket.create_connection((endpoint, API_PORT), timeout=timeout):
            pass
    except OSError:
        raise ServiceError("preflight", "The control-plane endpoint is not reachable: " + endpoint + ":" + str(API_PORT))


def host_name(value):
    name = host_value(value)
    if len(name) > 253 or not re.fullmatch(r"[a-z0-9]([-a-z0-9]*[a-z0-9])?(\.[a-z0-9]([-a-z0-9]*[a-z0-9])?)*", name):
        raise ConfigurationError("Service hostname is not a valid Kubernetes node name")
    return name


def split_hosts(value):
    if not isinstance(value, str) or not value:
        return []
    hosts = [host_name(item) for item in value.split(",")]
    if len(hosts) != len(set(hosts)):
        raise ConfigurationError("A host may only be assigned once per component")
    return sorted(hosts)


def endpoint_value(value, master):
    chosen = value.strip() if isinstance(value, str) and value.strip() else master
    if ":" in chosen or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", chosen):
        raise ConfigurationError("control_plane_endpoint must be a hostname or IPv4 address without a port")
    try:
        socket.getaddrinfo(chosen, API_PORT, type=socket.SOCK_STREAM)
    except OSError:
        raise ConfigurationError("control_plane_endpoint does not resolve")
    return chosen


def cluster_domain(value):
    domain = value.strip() if isinstance(value, str) else ""
    if not domain:
        domain = "cluster.local"
    if len(domain) > 253 or not re.fullmatch(r"[a-z0-9]([-a-z0-9]*[a-z0-9])?(\.[a-z0-9]([-a-z0-9]*[a-z0-9])?)*", domain):
        raise ConfigurationError("cluster_dns_domain must be a valid DNS domain")
    return domain


def network_value(value, name, default):
    text = value.strip() if isinstance(value, str) and value.strip() else default
    try:
        network = ipaddress.ip_network(text, strict=False)
    except ValueError:
        raise ConfigurationError(name + " must be a valid CIDR")
    if network.version != 4:
        raise ConfigurationError(name + " must be an IPv4 CIDR in this release")
    return network


def port_value(value, name, default, reserved=()):
    text = str(value).strip() if value is not None and str(value).strip() else str(default)
    if not re.fullmatch(r"[0-9]{1,5}", text):
        raise ConfigurationError(name + " must be a TCP port number")
    port = int(text)
    if port < 1024 or port > 65535:
        raise ConfigurationError(name + " must be between 1024 and 65535")
    if port in reserved:
        raise ConfigurationError(name + " conflicts with a reserved Kubernetes port")
    return port


def snapshotter_value(value):
    text = value.strip().lower() if isinstance(value, str) and value.strip() else "auto"
    if text not in ("auto", "overlayfs", "native"):
        raise ConfigurationError("containerd_snapshotter must be auto, overlayfs or native")
    return text


def image_repository(value):
    repository = value.strip().rstrip("/") if isinstance(value, str) else ""
    if not repository:
        return DEFAULT_IMAGE_REPOSITORY
    if (len(repository) > 512 or "://" in repository or "@" in repository or
            not re.fullmatch(r"[a-z0-9]([a-z0-9.-]*[a-z0-9])?(:[0-9]{1,5})?(/[a-z0-9][a-z0-9._-]*)*", repository)):
        raise ConfigurationError("image_repository must be a registry repository without a scheme or tag")
    return repository


def validate_token(value):
    token = value.strip() if isinstance(value, str) else ""
    if token and not re.fullmatch(r"[a-z0-9]{6}\.[a-z0-9]{16}", token):
        raise ConfigurationError("bootstrap_token must be a kubeadm token of the form abcdef.0123456789abcdef")
    return token


def validate_ca_hash(value):
    ca_hash = value.strip() if isinstance(value, str) else ""
    if ca_hash and not re.fullmatch(r"sha256:[a-f0-9]{64}", ca_hash):
        raise ConfigurationError("bootstrap_ca_cert_hash must have the form sha256:<64 lowercase hex>")
    return ca_hash


def headlamp_node_port(value):
    text = str(value).strip() if value is not None and str(value).strip() else str(HEADLAMP_NODE_PORT_DEFAULT)
    if not re.fullmatch(r"[0-9]{5}", text):
        raise ConfigurationError("headlamp_node_port must be a five-digit TCP port")
    port = int(text)
    if port < 30000 or port > 32767:
        raise ConfigurationError("headlamp_node_port must be between 30000 and 32767")
    return port


def headlamp_auto_login(value):
    text = str(value).strip().lower() if value is not None and str(value).strip() else "true"
    if text not in ("true", "false"):
        raise ConfigurationError("headlamp_auto_login must be true or false")
    return text == "true"


def topology(parameters, role):
    host = host_name(parameters.get("hostname", ""))
    master = host_name(parameters.get("master_host", ""))
    node_hosts = split_hosts(parameters.get("node_hosts", ""))
    node_host = split_hosts(parameters.get("node_host", ""))
    if role == "master" and master != host:
        raise ConfigurationError("KUBE_MASTER placement differs from the assigned host")
    if role == "node":
        if host not in node_host:
            raise ConfigurationError("KUBE_NODE placement differs from the assigned hosts")
        if not master:
            raise ConfigurationError("The control-plane host is not assigned")
    if role == "client" and host != master:
        raise ConfigurationError("KUBE_CLIENT must be co-located with KUBE_MASTER in this release")
    return {
        "host": host,
        "master_host": master,
        "endpoint": endpoint_value(parameters.get("control_plane_endpoint", ""), master),
        "node_hosts": sorted(set(node_hosts + ([master] if role == "master" else []))),
        "pod_network_cidr": network_value(parameters.get("pod_network_cidr", ""), "pod_network_cidr", "10.245.0.0/16"),
        "service_network_cidr": network_value(parameters.get("service_network_cidr", ""), "service_network_cidr", "10.254.0.0/16"),
        "cluster_dns_domain": cluster_domain(parameters.get("cluster_dns_domain", "")),
        "image_repository": image_repository(parameters.get("image_repository", "")),
        "etcd_client_port": port_value(parameters.get("etcd_client_port", ""), "etcd_client_port",
                                       ETCD_CLIENT_PORT, (API_PORT, KUBELET_PORT)),
        "etcd_peer_port": port_value(parameters.get("etcd_peer_port", ""), "etcd_peer_port",
                                     ETCD_PEER_PORT, (API_PORT, KUBELET_PORT)),
        "containerd_snapshotter": snapshotter_value(parameters.get("containerd_snapshotter", "")),
        "bootstrap_token": validate_token(parameters.get("bootstrap_token", "")),
        "ca_hash": validate_ca_hash(parameters.get("bootstrap_ca_cert_hash", "")),
        "headlamp_node_port": headlamp_node_port(parameters.get("headlamp_node_port", "")),
        "headlamp_auto_login": headlamp_auto_login(parameters.get("headlamp_auto_login", "")),
    }


def validation(parameters, role):
    values = topology(parameters, role)
    if values["pod_network_cidr"].overlaps(values["service_network_cidr"]):
        raise ConfigurationError("pod_network_cidr and service_network_cidr must not overlap")
    if values["etcd_client_port"] == values["etcd_peer_port"]:
        raise ConfigurationError("etcd_client_port and etcd_peer_port must differ")
    return values


def image_names(repository):
    coredns = (DEFAULT_IMAGE_REPOSITORY + "/coredns/coredns:" + COREDNS_VERSION
               if repository == DEFAULT_IMAGE_REPOSITORY else repository + "/coredns:" + COREDNS_VERSION)
    return {
        "kube-apiserver": repository + "/kube-apiserver:" + KUBERNETES_TAG,
        "kube-controller-manager": repository + "/kube-controller-manager:" + KUBERNETES_TAG,
        "kube-scheduler": repository + "/kube-scheduler:" + KUBERNETES_TAG,
        "kube-proxy": repository + "/kube-proxy:" + KUBERNETES_TAG,
        "etcd": repository + "/etcd:" + ETCD_VERSION,
        "pause": repository + "/pause:" + PAUSE_VERSION,
        "coredns": coredns,
    }


def render_cni(parameters):
    text = native_content(parameters, "k8s-flannel", "")
    if not isinstance(text, str) or not text.strip():
        raise ConfigurationError("The k8s-flannel content configuration is empty")
    pod_cidr = str(topology(parameters, "master")["pod_network_cidr"])
    if "{{POD_NETWORK_CIDR}}" in text:
        text = text.replace("{{POD_NETWORK_CIDR}}", pod_cidr)
    leftover = set(re.findall(r"\{\{[^{}]+\}\}", text))
    if leftover:
        raise ConfigurationError("Unknown configuration placeholders remain in k8s-flannel")
    network_lines = re.findall(r'(?m)^\s*"Network"\s*:\s*"([^"]+)"\s*,?\s*$', text)
    if network_lines and pod_cidr not in network_lines:
        raise ConfigurationError("The flannel Network value must equal pod_network_cidr")
    image_lines = re.findall(r"(?m)^\s*image:\s*(\S+)\s*$", text)
    if not image_lines or any("@sha256:" not in image for image in image_lines):
        raise ConfigurationError("Every image in the k8s-flannel manifest must be pinned by sha256 digest")
    return text if text.endswith("\n") else text + "\n"


def core_values(parameters, role):
    values = validation(parameters, role)
    return {
        "schema_version": 1,
        "kubernetes_version": KUBERNETES_VERSION,
        "containerd_version": CONTAINERD_VERSION,
        "runc_version": RUNC_VERSION,
        "cni_plugins_version": CNI_PLUGINS_VERSION,
        "flannel_version": FLANNEL_VERSION,
        "endpoint": values["endpoint"],
        "master_host": values["master_host"],
        "pod_network_cidr": str(values["pod_network_cidr"]),
        "service_network_cidr": str(values["service_network_cidr"]),
        "cluster_dns_domain": values["cluster_dns_domain"],
        "image_repository": values["image_repository"],
        "etcd_client_port": values["etcd_client_port"],
        "etcd_peer_port": values["etcd_peer_port"],
        "containerd_snapshotter": values["containerd_snapshotter"],
    }


def core_sha(parameters, role):
    payload = json.dumps(core_values(parameters, role), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def cni_sha(parameters, role="master"):
    return hashlib.sha256(render_cni(parameters).encode("utf-8")).hexdigest()


def artifact_path(artifact):
    return CACHE / artifact["filename"]


def cached_artifact(name):
    artifact = ARTIFACTS[name]
    target = artifact_path(artifact)
    no_links(target)
    if target.exists():
        if not target.is_file() or file_sha256(target) != artifact["sha256"]:
            raise ServiceError("artifact", "Cached artifact digest mismatch for " + name)
        return target
    return None


def download_artifact(name):
    artifact = ARTIFACTS[name]
    target = artifact_path(artifact)
    existing = cached_artifact(name)
    if existing is not None:
        return existing
    ensure_dir(CACHE, 0o700)
    if urllib.parse.urlsplit(artifact["url"]).scheme != "https":
        raise ServiceError("artifact", "Artifact downloads require HTTPS")
    temporary = None
    try:
        descriptor, temporary_name = tempfile.mkstemp(prefix=".download-", dir=str(CACHE))
        temporary = Path(temporary_name)
        with os.fdopen(descriptor, "wb") as stream:
            with urllib.request.urlopen(artifact["url"], timeout=60) as response:
                if urllib.parse.urlsplit(response.url).scheme != "https":
                    raise ServiceError("artifact", "Artifact download redirected outside HTTPS")
                total = 0
                while True:
                    block = response.read(1024 * 1024)
                    if not block:
                        break
                    total += len(block)
                    if total > artifact["maximum"]:
                        raise ServiceError("artifact", "Artifact download exceeds its size limit")
                    stream.write(block)
            stream.flush()
            os.fsync(stream.fileno())
        if file_sha256(temporary) != artifact["sha256"]:
            raise ServiceError("artifact", "Downloaded artifact digest mismatch for " + name)
        os.chmod(str(temporary), 0o600)
        os.replace(str(temporary), str(target))
        temporary = None
    except ServiceError:
        raise
    except Exception:
        raise ServiceError("artifact", "Could not download and verify " + name)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
    return target


def install_binary(source, destination, replace=False):
    destination = Path(destination)
    no_links(destination)
    expected = file_sha256(source)
    if destination.exists():
        if not destination.is_file():
            raise ServiceError("artifact", "An existing path is not a file: " + str(destination))
        if file_sha256(destination) == expected:
            return
        if not replace:
            raise ServiceError("artifact", "An existing binary differs from the verified artifact: " + str(destination))
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
    descriptor, temporary = tempfile.mkstemp(prefix=".install-", dir=str(destination.parent))
    try:
        with os.fdopen(descriptor, "wb") as output, Path(source).open("rb") as stream:
            while True:
                block = stream.read(1024 * 1024)
                if not block:
                    break
                output.write(block)
            os.fchmod(output.fileno(), 0o755)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, str(destination))
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def install_archive_members(source, members, replace=False):
    with tarfile.open(str(source), "r:gz") as archive:
        available = {item.name.lstrip("./"): item for item in archive.getmembers()}
        for member_name, destination in sorted(members.items()):
            member = available.get(member_name.lstrip("./"))
            if member is None:
                raise ServiceError("artifact", "Verified archive is missing " + member_name)
            if not member.isfile():
                raise ServiceError("artifact", "Archive member is not a regular file: " + member_name)
            destination = Path(destination)
            no_links(destination)
            stream = archive.extractfile(member)
            if stream is None:
                raise ServiceError("artifact", "Archive member could not be read: " + member_name)
            if destination.exists():
                with stream:
                    matches = file_sha256(destination) == hashlib.sha256(stream.read()).hexdigest()
                if matches:
                    continue
                if not replace:
                    raise ServiceError("artifact", "An existing file differs from the verified archive: " + str(destination))
                stream = archive.extractfile(member)
                if stream is None:
                    raise ServiceError("artifact", "Archive member could not be read: " + member_name)
            destination.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
            descriptor, temporary = tempfile.mkstemp(prefix=".install-", dir=str(destination.parent))
            try:
                with stream, os.fdopen(descriptor, "wb") as output:
                    while True:
                        block = stream.read(1024 * 1024)
                        if not block:
                            break
                        output.write(block)
                    os.fchmod(output.fileno(), 0o755)
                    output.flush()
                    os.fsync(output.fileno())
                os.replace(temporary, str(destination))
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)


def install_artifacts(replace=False):
    for name in ("kubeadm", "kubelet", "kubectl", "runc"):
        source = download_artifact(name)
        install_binary(source, ARTIFACTS[name]["destination"], replace=replace)
    source = download_artifact("containerd")
    install_archive_members(source, ARTIFACTS["containerd"]["members"], replace=replace)
    source = download_artifact("cni_plugins")
    ensure_dir(CNI_BIN, 0o755)
    install_archive_members(source, {name: CNI_BIN / name for name in ARTIFACTS["cni_plugins"]["plugin_members"]},
                            replace=replace)


def foreign_installation():
    owned = STATE_OWNED.exists()
    if owned:
        marker = read_json(STATE_OWNED)
        if not isinstance(marker, dict) or marker.get("software_version") != KUBERNETES_VERSION:
            raise ServiceError("preflight", "A different K8S installation is already owned by this pack")
        return True
    paths = [ADMIN_KUBECONFIG, KUBELET_KUBECONFIG, Path("/etc/kubernetes/pki"),
             Path("/etc/kubernetes/manifests"), Path("/var/lib/kubelet"), ETCD_DATA_DIR,
             Path("/etc/cni/net.d"), CNI_BIN, Path("/etc/containerd"), CONTAINERD_CONFIG,
             KUBELET_UNIT, KUBELET_DROPIN, CONTAINERD_UNIT, KUBEADM, KUBELET, KUBECTL,
             CONTAINERD, RUNC, CTR]
    for path in paths:
        if path.exists():
            if path.is_dir():
                try:
                    if any(path.iterdir()):
                        raise ServiceError("preflight", "An unmanaged Kubernetes-related directory is not empty: " + str(path))
                except OSError:
                    raise ServiceError("preflight", "Could not inspect " + str(path))
            else:
                raise ServiceError("preflight", "An unmanaged Kubernetes-related file exists: " + str(path))
    return False


def overlay_mount_supported():
    root = Path(tempfile.mkdtemp(prefix="ambari-k8s-overlay-probe-"))
    try:
        lower, upper, work, target = (root / name for name in ("lower", "upper", "work", "target"))
        for path in (lower, upper, work, target):
            path.mkdir()
        completed = subprocess.run(
            ["mount", "-t", "overlay", "overlay", "-o",
             "lowerdir={},upperdir={},workdir={}".format(lower, upper, work), str(target)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30, check=False,
            env=command_environment())
        if completed.returncode != 0:
            return False
        subprocess.run(["umount", str(target)], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=30, check=False, env=command_environment())
        return True
    except (OSError, subprocess.SubprocessError):
        return False
    finally:
        shutil.rmtree(str(root), ignore_errors=True)


def resolved_snapshotter(values):
    choice = values["containerd_snapshotter"]
    if choice == "auto":
        return "overlayfs" if overlay_mount_supported() else "native"
    return choice


def containerd_configuration(repository, snapshotter):
    raw = run_command([str(CONTAINERD), "config", "default"], timeout=60, capture=True,
                      log_name="containerd-default.log")
    if raw.count("SystemdCgroup = false") != 1:
        raise ServiceError("configuration", "The containerd default configuration has an unexpected cgroup driver")
    raw = raw.replace("SystemdCgroup = false", "SystemdCgroup = true")
    sandbox = repository + "/pause:" + PAUSE_VERSION
    if not re.search(r"^\s*sandbox\s*=\s*'[^']+'\s*$", raw, flags=re.M):
        raise ServiceError("configuration", "The containerd default configuration has no sandbox image")
    raw = re.sub(r"^(\s*sandbox\s*=\s*)'[^']+'\s*$", r"\1'" + sandbox + "'", raw, count=1, flags=re.M)
    if raw.count("snapshotter = 'overlayfs'") != 1:
        raise ServiceError("configuration", "The containerd default configuration has an unexpected snapshotter")
    raw = raw.replace("snapshotter = 'overlayfs'", "snapshotter = '" + snapshotter + "'")
    if snapshotter != "overlayfs":
        entry = ("unpack_config = [{ platform = 'linux/amd64', snapshotter = '%s', differ = 'walking' }]"
                 % snapshotter)
        pattern = r"(?m)^([ \t]*\[plugins\.'io\.containerd\.transfer\.v1\.local'\][ \t]*)$"
        if not re.search(pattern, raw):
            raise ServiceError("configuration", "The containerd default configuration has no transfer plugin section")
        raw = re.sub(pattern, lambda match: match.group(1) + "\n  " + entry, raw, count=1)
    if "['/opt/cni/bin']" not in raw or "conf_dir = '/etc/cni/net.d'" not in raw:
        raise ServiceError("configuration", "The containerd CRI config does not use the expected CNI paths")
    return raw


def refresh_containerd_configuration(values, snapshotter=None):
    if not CONTAINERD.is_file():
        return
    snapshotter = snapshotter or resolved_snapshotter(values)
    content = containerd_configuration(values["image_repository"], snapshotter)
    current = None
    try:
        current = CONTAINERD_CONFIG.read_text(encoding="utf-8")
    except OSError:
        pass
    if current == content:
        return
    write_file(CONTAINERD_CONFIG, content, 0o644)
    if unit_active("containerd.service"):
        systemctl("restart", "containerd.service", 300)
        if not unit_active("containerd.service"):
            raise ServiceError("configure", "containerd did not become active after updating its snapshotter")


def write_units():
    ensure_dir(KUBELET_DROPIN_DIR, 0o755)
    write_file(KUBELET_UNIT, KUBELET_UNIT_TEXT, 0o644)
    write_file(KUBELET_DROPIN, KUBELET_DROPIN_TEXT, 0o644)
    write_file(CONTAINERD_UNIT, CONTAINERD_UNIT_TEXT, 0o644)


def systemctl(action, unit_name, timeout=120):
    return run_command(["systemctl", action, unit_name], timeout=timeout, capture=True,
                       log_name="systemctl-" + action + "-" + unit_name.replace(".", "-") + ".log")


def unit_active(unit_name):
    completed = subprocess.run(["systemctl", "is-active", unit_name], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=30, check=False,
                               env=command_environment())
    return completed.returncode == 0


def daemon_reload():
    run_command(["systemctl", "daemon-reload"], timeout=60, capture=True, log_name="daemon-reload.log")


def start_containerd():
    if not unit_active("containerd.service"):
        systemctl("start", "containerd.service", 300)
    if not unit_active("containerd.service"):
        raise ServiceError("start", "containerd did not become active")


def start_kubelet():
    if not unit_active("kubelet.service"):
        systemctl("start", "kubelet.service", 300)
    if not unit_active("kubelet.service"):
        raise ServiceError("start", "kubelet did not become active")


def stop_kubelet():
    if unit_active("kubelet.service"):
        systemctl("stop", "kubelet.service", 300)


def kubeconfig_mode():
    path = ADMIN_KUBECONFIG
    if not path.is_file():
        raise ServiceError("preflight", "The kubeadm admin kubeconfig is missing")
    try:
        os.chmod(str(path), 0o600)
    except OSError:
        raise ServiceError("preflight", "Could not protect the admin kubeconfig")


def wait_api(seconds=240):
    if not ADMIN_KUBECONFIG.is_file():
        raise ServiceError("start", "The kubeadm admin kubeconfig is missing")
    kubeconfig_mode()
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        completed = subprocess.run([str(KUBECTL), "--kubeconfig", str(ADMIN_KUBECONFIG),
                                    "--request-timeout=8s", "get", "--raw=/readyz"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   timeout=15, check=False, env=command_environment())
        if completed.returncode == 0:
            return True
        time.sleep(2)
    raise ServiceError("start", "The Kubernetes API did not become ready")


def kubeadm(args, timeout, log_name, token=None):
    completed = subprocess.run([str(KUBEADM)] + list(args), stdout=subprocess.DEVNULL,
                               stderr=subprocess.PIPE, timeout=timeout, check=False,
                               env=command_environment(), universal_newlines=True)
    if completed.returncode != 0:
        try:
            ensure_dir(LOG_DIR, 0o700)
            write_file(LOG_DIR / log_name, redact(completed.stderr or ""), 0o600)
        except Exception:
            pass
        raise ServiceError("command", "kubeadm failed; inspect " + str(LOG_DIR / log_name))
    return ""


def master_ipv4(values):
    try:
        infos = socket.getaddrinfo(values["master_host"], API_PORT, socket.AF_INET, socket.SOCK_STREAM)
    except OSError:
        raise ServiceError("preflight", "Could not resolve the control-plane host")
    target = infos[0][4][0]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect((target, API_PORT))
        except OSError:
            raise ServiceError("preflight", "Could not determine the control-plane node address")
        return sock.getsockname()[0]


def init_configuration(values):
    master_ip = master_ipv4(values)
    client_port = values["etcd_client_port"]
    peer_port = values["etcd_peer_port"]
    etcd_arguments = [
        ("listen-client-urls", "https://127.0.0.1:%d,https://%s:%d" % (client_port, master_ip, client_port)),
        ("advertise-client-urls", "https://%s:%d" % (master_ip, client_port)),
        ("listen-peer-urls", "https://%s:%d" % (master_ip, peer_port)),
        ("initial-advertise-peer-urls", "https://%s:%d" % (master_ip, peer_port)),
        ("initial-cluster", "%s=https://%s:%d" % (values["master_host"], master_ip, peer_port)),
    ]
    lines = [
        "apiVersion: kubeadm.k8s.io/v1beta4",
        "kind: InitConfiguration",
        "timeouts:",
        "  controlPlaneComponentHealthCheck: 15m0s",
        "  kubeletHealthCheck: 10m0s",
        "  kubernetesAPICall: 5m0s",
        "  etcdAPICall: 5m0s",
        "  tlsBootstrap: 10m0s",
        "  discovery: 10m0s",
        "localAPIEndpoint:",
        "  advertiseAddress: " + json.dumps(master_ip),
        "  bindPort: " + str(API_PORT),
        "nodeRegistration:",
        "  criSocket: " + json.dumps(CRI_SOCKET),
        "  name: " + json.dumps(values["master_host"]),
        "  imagePullPolicy: IfNotPresent",
        "---",
        "apiVersion: kubeadm.k8s.io/v1beta4",
        "kind: ClusterConfiguration",
        "kubernetesVersion: " + json.dumps(KUBERNETES_TAG),
        "controlPlaneEndpoint: " + json.dumps(values["endpoint"] + ":" + str(API_PORT)),
        "imageRepository: " + json.dumps(values["image_repository"]),
        "etcd:",
        "  local:",
        "    dataDir: " + json.dumps(str(ETCD_DATA_DIR)),
        "    extraArgs:",
    ]
    if values["bootstrap_token"]:
        lines[2:2] = [
            "bootstrapTokens:",
            "- groups:",
            "  - system:bootstrappers:kubeadm:default-node-token",
            "  token: " + json.dumps(values["bootstrap_token"]),
            "  ttl: 0s",
            "  usages:",
            "  - signing",
            "  - authentication",
        ]
    lines.extend("      - name: %s\n        value: %s" % (name, json.dumps(value))
                 for name, value in etcd_arguments)
    lines.extend([
        "networking:",
        "  podSubnet: " + json.dumps(str(values["pod_network_cidr"])),
        "  serviceSubnet: " + json.dumps(str(values["service_network_cidr"])),
        "  dnsDomain: " + json.dumps(values["cluster_dns_domain"]),
        "apiServer:",
        "  extraArgs:",
        "    - name: etcd-servers",
        "      value: " + json.dumps("https://127.0.0.1:%d" % client_port),
        "  certSANs:",
    ])
    lines.extend("    - " + json.dumps(san) for san in dict.fromkeys([values["endpoint"], values["master_host"]]))
    return "\n".join(lines) + "\n"


def join_arguments(values, endpoint, node_name):
    return ["join", "--config", str(ETC / "join.yaml"),
            "--ignore-preflight-errors=SystemVerification"]


def join_configuration(values, endpoint, node_name, token, ca_hash):
    if not token:
        raise ServiceError("configuration", "KUBE_NODE requires bootstrap_token before it can join")
    config = (
        "apiVersion: kubeadm.k8s.io/v1beta4\n"
        "kind: JoinConfiguration\n"
        "timeouts:\n"
        "  discovery: 10m0s\n"
        "  tlsBootstrap: 10m0s\n"
        "  kubeletHealthCheck: 10m0s\n"
        "  controlPlaneComponentHealthCheck: 15m0s\n"
        "discovery:\n"
        "  bootstrapToken:\n"
        "    apiServerEndpoint: " + json.dumps(endpoint + ":" + str(API_PORT)) + "\n"
        "    token: " + json.dumps(token) + "\n"
    )
    if ca_hash:
        config += "    caCertHashes:\n      - " + json.dumps(ca_hash) + "\n"
    else:
        # The bootstrap token authenticates the JWS-signed cluster-info; this
        # only skips the optional public-key pin and cannot be passed together
        # with --config on the command line.
        config += "    unsafeSkipCAVerification: true\n"
    config += (
        "nodeRegistration:\n"
        "  criSocket: " + json.dumps(CRI_SOCKET) + "\n"
        "  name: " + json.dumps(node_name) + "\n"
        "  imagePullPolicy: IfNotPresent\n"
    )
    return config


def wait_for_pod(name, namespace, phase, seconds, ready=False, require_ip=False):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        completed = subprocess.run([str(KUBECTL), "--kubeconfig", str(ADMIN_KUBECONFIG),
                                    "--request-timeout=15s", "-n", namespace, "get", "pod", name, "-o", "json"],
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20,
                                   check=False, env=command_environment(), universal_newlines=True)
        if completed.returncode == 0:
            try:
                pod = json.loads(completed.stdout)
                status = pod.get("status", {})
                is_ready = any(condition.get("type") == "Ready" and condition.get("status") == "True"
                               for condition in status.get("conditions", []))
                if (status.get("phase") == phase and (not ready or is_ready) and
                        (not require_ip or status.get("podIP"))):
                    return pod
            except ValueError:
                pass
        time.sleep(2)
    raise ServiceError("check", "The Kubernetes network probe did not reach " + phase)


def daemon_nodes(pods, label, image):
    ready = set()
    for pod in pods.get("items", []):
        labels = pod.get("metadata", {}).get("labels", {}) or {}
        if labels.get("k8s-app") != label:
            continue
        if pod.get("status", {}).get("phase") != "Running":
            continue
        if not any(condition.get("type") == "Ready" and condition.get("status") == "True"
                   for condition in pod.get("status", {}).get("conditions", [])):
            continue
        if image is not None:
            images = [container.get("image") for container in pod.get("spec", {}).get("containers", [])]
            if image not in images:
                raise ServiceError("check", "A pod uses an unexpected image: " + label)
        node = pod.get("spec", {}).get("nodeName")
        if node:
            ready.add(node)
    return sorted(ready)


def verify_configuration(parameters, role):
    current = core_sha(parameters, role)
    initialized = read_json(STATE_INITIALIZED)
    applied = read_json(STATE_APPLIED)
    if not isinstance(initialized, dict) or not isinstance(applied, dict):
        raise ServiceError("check", "The Kubernetes cluster has not been installed by this pack")
    if initialized.get("core_sha256") != current:
        raise ServiceError("check", "The saved control-plane configuration differs from the initialized configuration; rebuild or revert it")
    if applied.get("core_sha256") != current:
        raise ServiceError("check", "The control-plane configuration has been saved but not applied; restart KUBE_MASTER")
    if applied.get("cni_sha256") != cni_sha(parameters, "master"):
        raise ServiceError("check", "The saved k8s-flannel configuration has not been applied; restart KUBE_MASTER")


def cluster_check(parameters, role="client", execution_id=None):
    values = validation(parameters, role)
    if not values["node_hosts"] or len(values["node_hosts"]) < 1:
        raise ServiceError("check", "At least one KUBE_NODE must be assigned for a usable cluster")
    if not ADMIN_KUBECONFIG.is_file():
        raise ServiceError("check", "The kubeadm admin kubeconfig is missing")
    kubeconfig_mode()
    verify_configuration(parameters, role)

    raw = kubectl_raw("/livez")
    if raw.strip() != "ok":
        raise ServiceError("check", "The Kubernetes API liveness check did not pass")
    raw = kubectl_raw("/healthz/etcd")
    if raw.strip() != "ok" and "etcd healthz check passed" not in raw:
        raise ServiceError("check", "The Kubernetes etcd health check did not pass")
    version = kubectl_json("version")
    git_version = version.get("serverVersion", {}).get("gitVersion")
    if git_version != KUBERNETES_TAG:
        raise ServiceError("check", "The Kubernetes API server version does not match the packaged release")

    nodes = kubectl_json("get", "nodes")
    expected_nodes = sorted(set(values["node_hosts"] + [values["master_host"]]))
    observed_nodes = {}
    for node in nodes.get("items", []):
        name = node.get("metadata", {}).get("name")
        status = node.get("status", {})
        ready = any(condition.get("type") == "Ready" and condition.get("status") == "True"
                    for condition in status.get("conditions", []))
        observed_nodes[name] = {
            "ready": ready,
            "version": status.get("nodeInfo", {}).get("kubeletVersion"),
        }
    missing = sorted(set(expected_nodes) - set(observed_nodes))
    if missing:
        raise ServiceError("check", "Expected KUBE_NODE hosts are not registered: " + ", ".join(missing))
    for name in expected_nodes:
        if not observed_nodes[name]["ready"]:
            raise ServiceError("check", "Kubernetes node is not Ready: " + name)
        if observed_nodes[name]["version"] != KUBERNETES_TAG:
            raise ServiceError("check", "Kubernetes node kubelet version does not match: " + name)

    pods = kubectl_json("-n", "kube-system", "get", "pods")
    names = image_names(values["image_repository"])
    required = {
        "component=kube-apiserver": names["kube-apiserver"],
        "component=kube-controller-manager": names["kube-controller-manager"],
        "component=kube-scheduler": names["kube-scheduler"],
        "component=etcd": names["etcd"],
    }
    for selector, image in required.items():
        matches = []
        for pod in pods.get("items", []):
            labels = pod.get("metadata", {}).get("labels", {}) or {}
            if (labels.get("component") == selector.split("=", 1)[1] and
                    pod.get("status", {}).get("phase") == "Running" and
                    any(condition.get("type") == "Ready" and condition.get("status") == "True"
                        for condition in pod.get("status", {}).get("conditions", []))):
                matches.append(pod)
        if not matches:
            raise ServiceError("check", "A required control-plane pod is not Ready: " + selector)
        for pod in matches:
            images = [container.get("image") for container in pod.get("spec", {}).get("containers", [])]
            if image not in images:
                raise ServiceError("check", "A control-plane pod uses an unexpected image: " + selector)

    proxy_ready = daemon_nodes(pods, "kube-proxy", names["kube-proxy"])
    missing_proxy = sorted(set(expected_nodes) - set(proxy_ready))
    if missing_proxy:
        raise ServiceError("check", "kube-proxy is not Ready on every expected node: " + ", ".join(missing_proxy))

    deployments = kubectl_json("-n", "kube-system", "get", "deployment", "coredns")
    if deployments.get("status", {}).get("readyReplicas", 0) < 1:
        raise ServiceError("check", "CoreDNS has no ready replica")
    if deployments.get("status", {}).get("readyReplicas", 0) != deployments.get("spec", {}).get("replicas", 1):
        raise ServiceError("check", "CoreDNS is not fully ready")
    coredns_images = [container.get("image") for container in
                      deployments.get("spec", {}).get("template", {}).get("spec", {}).get("containers", [])]
    if names["coredns"] not in coredns_images:
        raise ServiceError("check", "The CoreDNS deployment uses an unexpected image")

    flannel = kubectl_json("-n", "kube-flannel", "get", "pods")
    flannel_ready = daemon_nodes(flannel, "flannel", None)
    missing_flannel = sorted(set(expected_nodes) - set(flannel_ready))
    if missing_flannel:
        raise ServiceError("check", "The Flannel CNI pods are not Ready on every expected node: " + ", ".join(missing_flannel))

    namespace = "ambari-k8s-check-" + "".join(str(execution_id or "x").split("-"))[:12]
    server_name, client_name = "netcheck-server", "netcheck-client"
    work = Path(tempfile.mkdtemp(prefix="ambari-k8s-probe-"))
    server_path, client_path = work / "server.yaml", work / "client.yaml"
    def cleanup():
        completed = subprocess.run([str(KUBECTL), "--kubeconfig", str(ADMIN_KUBECONFIG),
                                    "--request-timeout=30s", "delete", "namespace", namespace,
                                    "--ignore-not-found=true", "--wait=true"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   timeout=120, check=False, env=command_environment())
        try:
            shutil.rmtree(str(work))
        except OSError:
            pass
        if completed.returncode != 0:
            raise ServiceError("check", "The Kubernetes network probe namespace could not be removed")

    try:
        server_path.write_text(network_server_manifest(namespace, server_name), encoding="utf-8")
        run_command([str(KUBECTL), "--kubeconfig", str(ADMIN_KUBECONFIG), "--request-timeout=30s",
                     "apply", "-f", str(server_path)], timeout=120, capture=True,
                    log_name="kubectl-apply-network-server.log")
        server = wait_for_pod(server_name, namespace, "Running", 240, ready=True, require_ip=True)
        server_ip = server.get("status", {}).get("podIP")
        try:
            address = ipaddress.ip_address(server_ip)
        except ValueError:
            raise ServiceError("check", "The Kubernetes network server Pod has no valid IP")
        if address not in values["pod_network_cidr"]:
            raise ServiceError("check", "The Kubernetes network server Pod IP is outside the Pod CIDR")
        client_path.write_text(network_client_manifest(namespace, client_name, server_ip), encoding="utf-8")
        run_command([str(KUBECTL), "--kubeconfig", str(ADMIN_KUBECONFIG), "--request-timeout=30s",
                     "apply", "-f", str(client_path)], timeout=120, capture=True,
                    log_name="kubectl-apply-network-client.log")
        wait_for_pod(client_name, namespace, "Succeeded", 240)
        logs = kubectl_text("-n", namespace, "logs", client_name)
        if "kubernetes.default.svc" not in logs or "ambari-k8s-ok" not in logs:
            raise ServiceError("check", "The Kubernetes network probe produced an unexpected result")
    except Exception:
        try:
            cleanup()
        except Exception:
            pass
        raise
    cleanup()
    return {
        "api": {"version": git_version, "livez": True, "etcd": True},
        "nodes": {name: observed_nodes[name] for name in sorted(expected_nodes)},
        "cni": {"flannel_ready": len(flannel_ready), "network_probe": "pod-to-pod/service/dns"},
        "configuration": {"initialized": True, "applied": True},
    }


def network_server_manifest(namespace, pod_name):
    return (
        "apiVersion: v1\n"
        "kind: Namespace\n"
        "metadata:\n"
        "  name: " + namespace + "\n"
        "  labels:\n"
        "    app.kubernetes.io/managed-by: ambari-k8s\n"
        "---\n"
        "apiVersion: v1\n"
        "kind: Pod\n"
        "metadata:\n"
        "  name: " + pod_name + "\n"
        "  namespace: " + namespace + "\n"
        "  labels:\n"
        "    app.kubernetes.io/managed-by: ambari-k8s\n"
        "spec:\n"
        "  automountServiceAccountToken: false\n"
        "  restartPolicy: Never\n"
        "  tolerations:\n"
        "  - key: node-role.kubernetes.io/control-plane\n"
        "    operator: Exists\n"
        "    effect: NoSchedule\n"
        "  - key: node-role.kubernetes.io/master\n"
        "    operator: Exists\n"
        "    effect: NoSchedule\n"
        "  containers:\n"
        "  - name: netcheck-server\n"
        "    image: " + NETWORK_CHECK_IMAGE + "\n"
        "    imagePullPolicy: IfNotPresent\n"
        "    command:\n"
        "    - /bin/sh\n"
        "    - -c\n"
        "    - |\n"
        "      set -e\n"
        "      mkdir -p /www\n"
        "      printf 'ambari-k8s-ok\\n' > /www/index.html\n"
        "      exec httpd -f -p 8080 -h /www\n"
    )


def network_client_manifest(namespace, pod_name, server_ip):
    return (
        "apiVersion: v1\n"
        "kind: Pod\n"
        "metadata:\n"
        "  name: " + pod_name + "\n"
        "  namespace: " + namespace + "\n"
        "  labels:\n"
        "    app.kubernetes.io/managed-by: ambari-k8s\n"
        "spec:\n"
        "  automountServiceAccountToken: false\n"
        "  restartPolicy: Never\n"
        "  tolerations:\n"
        "  - key: node-role.kubernetes.io/control-plane\n"
        "    operator: Exists\n"
        "    effect: NoSchedule\n"
        "  - key: node-role.kubernetes.io/master\n"
        "    operator: Exists\n"
        "    effect: NoSchedule\n"
        "  containers:\n"
        "  - name: netcheck-client\n"
        "    image: " + NETWORK_CHECK_IMAGE + "\n"
        "    imagePullPolicy: IfNotPresent\n"
        "    command:\n"
        "    - /bin/sh\n"
        "    - -c\n"
        "    - |\n"
        "      set -e\n"
        "      ok=0\n"
        "      for i in 1 2 3 4 5; do\n"
        "        if wget -qO- -T 5 http://" + server_ip + ":8080/ | grep -q 'ambari-k8s-ok'; then echo ambari-k8s-ok; ok=1; break; fi\n"
        "        sleep 2\n"
        "      done\n"
        '      test "$ok" = 1\n'
        "      nslookup kubernetes.default.svc.cluster.local\n"
        "      nc -w 5 kubernetes.default.svc 443 < /dev/null\n"
    )


def kubectl_command(args):
    return [str(KUBECTL), "--kubeconfig", str(ADMIN_KUBECONFIG), "--request-timeout=30s"] + list(args)


def kubectl_json(*args):
    completed = subprocess.run(kubectl_command(args) + ["-o", "json"], stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, timeout=60, check=False,
                               env=command_environment(), universal_newlines=True)
    if completed.returncode != 0:
        raise ServiceError("check", "kubectl could not read the Kubernetes API")
    try:
        return json.loads(completed.stdout)
    except ValueError:
        raise ServiceError("check", "kubectl returned an invalid API object")


def kubectl_raw(path):
    completed = subprocess.run([str(KUBECTL), "--kubeconfig", str(ADMIN_KUBECONFIG),
                                "--request-timeout=20s", "get", "--raw", path],
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30,
                               check=False, env=command_environment(), universal_newlines=True)
    if completed.returncode != 0:
        raise ServiceError("check", "The Kubernetes API endpoint failed: " + path)
    return completed.stdout


def kubectl_text(*args):
    completed = subprocess.run(kubectl_command(args), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               timeout=60, check=False, env=command_environment(), universal_newlines=True)
    if completed.returncode != 0:
        raise ServiceError("check", "kubectl could not read the network probe logs")
    return completed.stdout


def reset_partial_initialization():
    if unit_active("kubelet.service"):
        try:
            systemctl("stop", "kubelet.service", 300)
        except ServiceError:
            pass
    for path in (ADMIN_KUBECONFIG, KUBELET_KUBECONFIG,
                 ETC_KUBERNETES / "bootstrap-kubelet.conf",
                 ETC_KUBERNETES / "controller-manager.conf",
                 ETC_KUBERNETES / "scheduler.conf",
                 ETC_KUBERNETES / "super-admin.conf"):
        try:
            path.unlink()
        except OSError:
            pass
    for directory in (ETC_KUBERNETES / "pki", ETC_KUBERNETES / "manifests",
                      Path("/var/lib/kubelet"), ETCD_DATA_DIR):
        if directory.exists():
            shutil.rmtree(str(directory), ignore_errors=True)
    reset_k8s_containerd_workloads()
    reset_k8s_containerd_images()
    ensure_dir(ETC_KUBERNETES, 0o755)
    ensure_dir(Path("/var/lib/kubelet"), 0o750)
    ensure_dir(ETCD_DATA_DIR, 0o700)


def reset_k8s_containerd_workloads():
    if not CTR.is_file():
        return
    try:
        tasks = run_command([str(CTR), "-n", "k8s.io", "tasks", "ls"], timeout=120, capture=True)
    except ServiceError:
        tasks = ""
    for line in tasks.splitlines():
        parts = line.split()
        if len(parts) < 3 or parts[0] == "TASK":
            continue
        task_id = parts[0]
        for args in (("tasks", "kill", "-s", "SIGKILL", task_id),
                     ("tasks", "delete", "-f", task_id)):
            try:
                run_command([str(CTR), "-n", "k8s.io"] + list(args), timeout=120, capture=True)
            except ServiceError:
                pass
    try:
        containers = run_command([str(CTR), "-n", "k8s.io", "containers", "ls", "-q"],
                                 timeout=120, capture=True)
    except ServiceError:
        containers = ""
    for container_id in containers.splitlines():
        container_id = container_id.strip()
        if not container_id:
            continue
        try:
            run_command([str(CTR), "-n", "k8s.io", "containers", "delete", container_id],
                        timeout=120, capture=True)
        except ServiceError:
            pass


def reset_k8s_containerd_images():
    if not CTR.is_file():
        return
    try:
        images = run_command([str(CTR), "-n", "k8s.io", "images", "ls", "-q"], timeout=120, capture=True)
    except ServiceError:
        return
    refs = [line.strip() for line in images.splitlines() if line.strip()]
    if not refs:
        return
    try:
        run_command([str(CTR), "-n", "k8s.io", "images", "rm", "--sync"] + refs, timeout=600, capture=True)
    except ServiceError:
        pass


def ensure_initialized(parameters):
    values = validation(parameters, "master")
    current = core_sha(parameters, "master")
    initialized = read_json(STATE_INITIALIZED)
    if ADMIN_KUBECONFIG.is_file() and isinstance(initialized, dict) and initialized.get("core_sha256") == current:
        return values
    if isinstance(initialized, dict):
        raise ServiceError("start", "A Kubernetes cluster exists on this host but it is not owned by this configuration")
    # No completed initialization exists. Clean any partial state from an
    # interrupted or failed attempt (including incomplete containerd images)
    # before running kubeadm init again.
    reset_partial_initialization()
    for port, label in ((API_PORT, "API"), (values["etcd_client_port"], "etcd client"),
                        (values["etcd_peer_port"], "etcd peer")):
        if not port_free(port):
            raise ServiceError("preflight", "TCP port " + str(port) + " is already in use")
    write_file(STATE_INITIALIZING, json.dumps({"schema_version": 1, "core_sha256": current}, sort_keys=True), 0o600)
    config_path = ETC / "init.yaml"
    write_file(config_path, init_configuration(values), 0o600)
    try:
        # Pull the control-plane images before init starts its own wait clock.
        # On slow node storage (for example the native snapshotter) consuming
        # that wait budget for image pulls makes init time out.
        kubeadm(["config", "images", "pull", "--config", str(config_path)],
                1800, "kubeadm-images-pull.log")
        kubeadm(["init", "--config", str(config_path), "--skip-token-print",
                 "--ignore-preflight-errors=SystemVerification,Port-2379,Port-2380"],
                1800, "kubeadm-init.log")
    except ServiceError:
        reset_partial_initialization()
        try:
            STATE_INITIALIZING.unlink()
        except OSError:
            pass
        raise
    finally:
        try:
            config_path.unlink()
        except OSError:
            pass
    if not ADMIN_KUBECONFIG.is_file():
        raise ServiceError("start", "kubeadm init did not produce the admin kubeconfig")
    kubeconfig_mode()
    start_kubelet()
    wait_api()
    write_file(STATE_INITIALIZED, json.dumps({"schema_version": 1, "core_sha256": current}, sort_keys=True), 0o600)
    return values


def ensure_applied(parameters):
    values = validation(parameters, "master")
    current = core_sha(parameters, "master")
    initialized = read_json(STATE_INITIALIZED)
    applied = read_json(STATE_APPLIED)
    if not isinstance(initialized, dict) or initialized.get("core_sha256") != current:
        raise ServiceError("start", "The control-plane configuration is not the initialized configuration")
    cni = cni_sha(parameters, "master")
    if (isinstance(applied, dict) and applied.get("core_sha256") == current and
            applied.get("cni_sha256") == cni and CNI_FILE.is_file() and
            hashlib.sha256(CNI_FILE.read_bytes()).hexdigest() == cni):
        return
    write_file(CNI_FILE, render_cni(parameters), 0o600)
    run_command([str(KUBECTL), "--kubeconfig", str(ADMIN_KUBECONFIG), "--request-timeout=30s",
                 "apply", "-f", str(CNI_FILE)], timeout=180, capture=True, log_name="kubectl-apply-cni.log")
    write_file(STATE_APPLIED, json.dumps({"schema_version": 1, "core_sha256": current, "cni_sha256": cni}, sort_keys=True), 0o600)


def headlamp_manifest(values):
    arguments = [
        '        - "-in-cluster"',
        '        - "-in-cluster-context-name=main"',
        '        - "-plugins-dir=/headlamp/plugins"',
    ]
    if values["headlamp_auto_login"]:
        arguments.append('        - "-unsafe-use-service-account-token"')
    lines = [
        "apiVersion: v1",
        "kind: Namespace",
        "metadata:",
        "  name: " + HEADLAMP_NAMESPACE,
        "  labels:",
        "    app.kubernetes.io/name: headlamp",
        "    app.kubernetes.io/managed-by: ambari-k8s",
        "---",
        "apiVersion: v1",
        "kind: ServiceAccount",
        "metadata:",
        "  name: headlamp-admin",
        "  namespace: " + HEADLAMP_NAMESPACE,
        "  labels:",
        "    app.kubernetes.io/name: headlamp",
        "    app.kubernetes.io/managed-by: ambari-k8s",
        "---",
        "apiVersion: rbac.authorization.k8s.io/v1",
        "kind: ClusterRoleBinding",
        "metadata:",
        "  name: headlamp-admin",
        "  labels:",
        "    app.kubernetes.io/name: headlamp",
        "    app.kubernetes.io/managed-by: ambari-k8s",
        "roleRef:",
        "  apiGroup: rbac.authorization.k8s.io",
        "  kind: ClusterRole",
        "  name: cluster-admin",
        "subjects:",
        "- kind: ServiceAccount",
        "  name: headlamp-admin",
        "  namespace: " + HEADLAMP_NAMESPACE,
        "---",
        "apiVersion: v1",
        "kind: Secret",
        "metadata:",
        "  name: headlamp-admin-token",
        "  namespace: " + HEADLAMP_NAMESPACE,
        "  annotations:",
        "    kubernetes.io/service-account.name: headlamp-admin",
        "  labels:",
        "    app.kubernetes.io/name: headlamp",
        "    app.kubernetes.io/managed-by: ambari-k8s",
        "type: kubernetes.io/service-account-token",
        "---",
        "apiVersion: apps/v1",
        "kind: Deployment",
        "metadata:",
        "  name: headlamp",
        "  namespace: " + HEADLAMP_NAMESPACE,
        "  labels:",
        "    app.kubernetes.io/name: headlamp",
        "    app.kubernetes.io/managed-by: ambari-k8s",
        "spec:",
        "  replicas: 1",
        "  selector:",
        "    matchLabels:",
        "      app.kubernetes.io/name: headlamp",
        "  template:",
        "    metadata:",
        "      labels:",
        "        app.kubernetes.io/name: headlamp",
        "        app.kubernetes.io/managed-by: ambari-k8s",
        "    spec:",
        "      serviceAccountName: headlamp-admin",
        "      nodeSelector:",
        "        node-role.kubernetes.io/control-plane: \"\"",
        "      tolerations:",
        "      - key: node-role.kubernetes.io/control-plane",
        "        operator: Exists",
        "        effect: NoSchedule",
        "      - key: node-role.kubernetes.io/master",
        "        operator: Exists",
        "        effect: NoSchedule",
        "      containers:",
        "      - name: headlamp",
        "        image: " + HEADLAMP_IMAGE,
        "        imagePullPolicy: IfNotPresent",
        "        args:",
    ]
    lines.extend(arguments)
    lines.extend([
        "        ports:",
        "        - name: http",
        "          containerPort: 4466",
        "          protocol: TCP",
        "        readinessProbe:",
        "          httpGet:",
        "            scheme: HTTP",
        "            path: /",
        "            port: 4466",
        "          initialDelaySeconds: 30",
        "          timeoutSeconds: 30",
        "        livenessProbe:",
        "          httpGet:",
        "            scheme: HTTP",
        "            path: /",
        "            port: 4466",
        "          initialDelaySeconds: 30",
        "          timeoutSeconds: 30",
        "---",
        "apiVersion: v1",
        "kind: Service",
        "metadata:",
        "  name: headlamp",
        "  namespace: " + HEADLAMP_NAMESPACE,
        "  labels:",
        "    app.kubernetes.io/name: headlamp",
        "    app.kubernetes.io/managed-by: ambari-k8s",
        "spec:",
        "  type: NodePort",
        "  selector:",
        "    app.kubernetes.io/name: headlamp",
        "  ports:",
        "  - name: http",
        "    port: 80",
        "    targetPort: http",
        "    protocol: TCP",
        "    nodePort: " + str(values["headlamp_node_port"]),
    ])
    return "\n".join(lines) + "\n"


def headlamp_apply(values):
    write_file(HEADLAMP_MANIFEST, headlamp_manifest(values), 0o600)
    run_command(kubectl_command(["apply", "-f", str(HEADLAMP_MANIFEST)]), timeout=180,
                capture=True, log_name="kubectl-apply-headlamp.log")


def headlamp_wait(values):
    run_command(kubectl_command(["rollout", "status", "deployment/headlamp",
                                 "-n", HEADLAMP_NAMESPACE, "--timeout=600s"]),
                timeout=660, capture=True, log_name="kubectl-headlamp-rollout.log")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + 120
    last_error = None
    while time.monotonic() < deadline:
        for host in ("127.0.0.1", values["master_host"]):
            try:
                with opener.open("http://%s:%d/" % (host, values["headlamp_node_port"]), timeout=5) as response:
                    if response.status == 200:
                        return True
            except Exception as error:
                last_error = error
        time.sleep(2)
    raise ServiceError("start", "Headlamp did not become reachable on its NodePort: " + str(last_error))


def headlamp_delete():
    if not HEADLAMP_MANIFEST.is_file():
        return False
    run_command(kubectl_command(["delete", "-f", str(HEADLAMP_MANIFEST), "--ignore-not-found=true"]),
                timeout=180, capture=True, log_name="kubectl-delete-headlamp.log")
    return True


def install_action(parameters):
    check_platform()
    values = validation(parameters, parameters["component"])
    owned = foreign_installation()
    ensure_dir(ETC, 0o700)
    write_file(STATE_OWNED, json.dumps({"schema_version": 1, "service": SERVICE,
                                        "package_version": PACKAGE_VERSION,
                                        "software_version": KUBERNETES_VERSION}, sort_keys=True), 0o600)
    ensure_dir(ETC_KUBERNETES, 0o755)
    ensure_dir(Path("/var/lib/kubelet"), 0o750)
    ensure_dir(ETCD_DATA_DIR, 0o700)
    ensure_dir(CNI_CONF, 0o755)
    ensure_dir(CNI_BIN, 0o755)
    ensure_dir(Path("/etc/containerd"), 0o755)
    install_artifacts(owned)
    prepare_host()
    snapshotter = resolved_snapshotter(values)
    refresh_containerd_configuration(values, snapshotter)
    write_units()
    daemon_reload()
    systemctl("enable", "containerd.service")
    systemctl("enable", "kubelet.service")
    write_file(ETC / "artifacts.json", json.dumps(
        {name: {"sha256": artifact["sha256"], "version": name} for name, artifact in ARTIFACTS.items()},
        sort_keys=True), 0o600)
    return {"installed": {"kubernetes": KUBERNETES_VERSION, "containerd": CONTAINERD_VERSION,
                          "runc": RUNC_VERSION, "cni_plugins": CNI_PLUGINS_VERSION,
                          "flannel": FLANNEL_VERSION, "containerd_snapshotter": snapshotter},
            "role": parameters["component"], "ready_for_configure": True}


def ensure_bootstrap_token(values):
    """Register the configured persistent join token with a non-expiring TTL."""
    token = values["bootstrap_token"]
    if not token:
        return False
    token_id, token_secret = token.split(".", 1)
    secret_name = "bootstrap-token-" + token_id
    completed = subprocess.run(kubectl_command(["get", "secret", "-n", "kube-system", secret_name]) + ["-o", "json"],
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60,
                               check=False, env=command_environment(), universal_newlines=True)
    valid = False
    if completed.returncode == 0:
        try:
            secret = json.loads(completed.stdout)
            data = secret.get("data", {}) or {}
            stored = base64.b64decode(data.get("token-secret", "") or "").decode("utf-8")
            valid = stored == token_secret and "expiration" not in data
        except (TypeError, ValueError, UnicodeDecodeError):
            valid = False
        if not valid:
            subprocess.run(kubectl_command(["delete", "secret", "-n", "kube-system", secret_name,
                                            "--ignore-not-found=true"]),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60,
                           check=False, env=command_environment())
    if not valid:
        kubeadm(["token", "create", token, "--ttl", "0"], 120, "kubeadm-join-token.log", token=token)
    return True


def configure_action(parameters, role):
    values = validation(parameters, role)
    if role == "master":
        current = core_sha(parameters, role)
        initialized = read_json(STATE_INITIALIZED)
        initializing = read_json(STATE_INITIALIZING)
        if isinstance(initialized, dict) and initialized.get("core_sha256") != current:
            raise ConfigurationError("Control-plane settings are immutable after initialization; revert them or rebuild the cluster")
        write_file(STATE_RUNTIME, json.dumps(core_values(parameters, role), sort_keys=True), 0o600)
        write_file(CNI_FILE, render_cni(parameters), 0o600)
    elif role == "node":
        if not KUBELET_KUBECONFIG.is_file():
            if not values["bootstrap_token"]:
                raise ConfigurationError("KUBE_NODE requires a bootstrap_token before joining; it is generated when K8S is added and retained in k8s-env")
    elif role == "client":
        pass
    refresh_containerd_configuration(values)
    return {"configured": True, "role": role,
            "bootstrap_ready": bool(values["bootstrap_token"])}


def start_action(parameters, role):
    values = validation(parameters, role)
    if role == "master":
        start_containerd()
        check_api = ADMIN_KUBECONFIG.is_file()
        if not check_api:
            ensure_dir(ETC_KUBERNETES, 0o755)
            prepare_host()
            assert_no_cidr_overlap(values["pod_network_cidr"], values["service_network_cidr"])
        ensure_initialized(parameters)
        start_kubelet()
        wait_api()
        ensure_bootstrap_token(values)
        ensure_applied(parameters)
        return {"master": {"host": values["master_host"], "endpoint": values["endpoint"],
                           "version": KUBERNETES_VERSION},
                "configuration_applied": True}
    if role == "node":
        start_containerd()
        if not KUBELET_KUBECONFIG.is_file():
            if not values["bootstrap_token"]:
                raise ConfigurationError("KUBE_NODE requires a bootstrap_token before joining; it is generated when K8S is added and retained in k8s-env")
            check_api_reachable(values["endpoint"])
            config_path = ETC / "join.yaml"
            write_file(config_path, join_configuration(values, values["endpoint"], values["host"],
                                                       values["bootstrap_token"], values["ca_hash"]), 0o600)
            try:
                kubeadm(join_arguments(values, values["endpoint"], values["host"]), 1200, "kubeadm-join.log",
                        token=values["bootstrap_token"])
            finally:
                try:
                    config_path.unlink()
                except OSError:
                    pass
            start_kubelet()
        else:
            start_kubelet()
        return {"node": {"host": values["host"], "master": values["master_host"]},
                "joined": True}
    if role == "client":
        return {"client": {"host": values["host"], "cluster_endpoint": values["endpoint"]}, "ready": True}
    raise ServiceError("start", "Unknown KUBE component")


def stop_action(parameters, role):
    validation(parameters, role)
    if role in {"master", "node"}:
        stop_kubelet()
        return {"stopped": True, "role": role}
    if role == "client":
        return {"stopped": True, "role": role}
    raise ServiceError("stop", "Unknown KUBE component")


def status_action(parameters, role):
    validation(parameters, role)
    if role == "master":
        if not unit_active("kubelet.service"):
            raise ServiceError("status", "kubelet is not active on the control-plane host")
        if not ADMIN_KUBECONFIG.is_file():
            raise ServiceError("status", "The Kubernetes admin kubeconfig is missing")
        wait_api(60)
        return {"kubelet": "active", "api": "ready"}
    if role == "node":
        if not unit_active("kubelet.service"):
            raise ServiceError("status", "kubelet is not active on the worker host")
        if not KUBELET_KUBECONFIG.is_file():
            raise ServiceError("status", "the worker has not joined a Kubernetes cluster")
        return {"kubelet": "active", "node": "joined"}
    if role == "client":
        if not ADMIN_KUBECONFIG.is_file():
            raise ServiceError("status", "The kubeadm admin kubeconfig is missing")
        return {"kubeconfig": "present"}
    raise ServiceError("status", "Unknown KUBE component")


def version_action(parameters, role):
    validation(parameters, role)
    values = {}
    for name, path, args in (("kubeadm", KUBEADM, ["version", "-o", "short"]),
                             ("kubelet", KUBELET, ["--version"]),
                             ("kubectl", KUBECTL, ["version", "--client", "-o", "json"])):
        if not path.is_file():
            raise ServiceError("version", "Missing Kubernetes binary: " + name)
        completed = subprocess.run([str(path)] + args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   timeout=30, check=False, env=command_environment(), universal_newlines=True)
        if completed.returncode != 0:
            raise ServiceError("version", "Could not read the installed version of " + name)
        if name == "kubectl":
            try:
                values[name] = json.loads(completed.stdout).get("clientVersion", {}).get("gitVersion")
            except ValueError:
                values[name] = None
        elif name == "kubelet":
            match = re.search(r"v[0-9]+\.[0-9]+\.[0-9]+[^\s]*", completed.stdout or "")
            values[name] = match.group(0) if match else None
        else:
            values[name] = (completed.stdout or "").strip()
    if not all(value == KUBERNETES_TAG for value in values.values()):
        raise ServiceError("version", "Installed Kubernetes binaries do not match the packaged release")
    return {"version": KUBERNETES_VERSION, "binaries": values}


def headlamp_deploy_action(parameters):
    values = validation(parameters, "master")
    if not ADMIN_KUBECONFIG.is_file():
        raise ServiceError("headlamp_deploy", "The kubeadm admin kubeconfig is missing")
    wait_api(120)
    headlamp_apply(values)
    headlamp_wait(values)
    return {"headlamp": {"namespace": HEADLAMP_NAMESPACE, "service": "headlamp",
                         "version": HEADLAMP_VERSION,
                         "node_port": values["headlamp_node_port"],
                         "auto_login": values["headlamp_auto_login"]},
            "url": "http://%s:%d/" % (values["master_host"], values["headlamp_node_port"])}


def headlamp_undeploy_action(parameters):
    values = validation(parameters, "master")
    if not ADMIN_KUBECONFIG.is_file():
        raise ServiceError("headlamp_undeploy", "The kubeadm admin kubeconfig is missing")
    headlamp_delete()
    return {"headlamp": {"namespace": HEADLAMP_NAMESPACE, "service": "headlamp", "stopped": True},
            "node_port": values["headlamp_node_port"]}


def execute(request):
    parameters = request["parameters"]
    action = request["action"]
    role = parameters.get("component")
    if role not in {"master", "node", "client"}:
        raise ServiceError("action", "Unknown KUBE service component")
    if action == "install":
        with cluster_lock():
            return install_action(parameters)
    if action == "configure":
        with cluster_lock():
            return configure_action(parameters, role)
    if action == "start":
        with cluster_lock():
            return start_action(parameters, role)
    if action == "stop":
        with cluster_lock():
            return stop_action(parameters, role)
    if action == "status":
        return status_action(parameters, role)
    if action == "version":
        return version_action(parameters, role)
    if action == "check":
        return cluster_check(parameters, role, request.get("execution_id"))
    if action == "headlamp_deploy":
        if role != "master":
            raise ServiceError("action", "HEADLAMP_DEPLOY must run on KUBE_MASTER")
        with cluster_lock():
            return headlamp_deploy_action(parameters)
    if action == "headlamp_undeploy":
        if role != "master":
            raise ServiceError("action", "HEADLAMP_UNDEPLOY must run on KUBE_MASTER")
        with cluster_lock():
            return headlamp_undeploy_action(parameters)
    raise ServiceError("action", "Unsupported KUBE service action: " + str(action))


def main():
    request = validate_request(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    try:
        observation = execute(request)
        if not isinstance(observation, dict) or not observation:
            raise ServiceError("action", "The service action produced no observation")
        value = make_result(request, "APPLIED", observation)
    except Exception as error:
        value = make_result(request, "UNRESOLVED", describe(error))
        atomic_json(sys.argv[2], value)
        raise SystemExit(1)
    atomic_json(sys.argv[2], value)


if __name__ == "__main__":
    main()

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
import re

from native_config import ConfigurationError

SERVICE = "RANCHER"
SERVICE_DEFINITION_VERSION = "1.0"
SOFTWARE_VERSION = "2.16.0"
RANCHER_VERSION = "v2.16.0"
RANCHER_CHART_VERSION = "2.16.0"
RANCHER_CHART_URL = "https://releases.rancher.com/server-charts/stable/rancher-2.16.0.tgz"
RANCHER_CHART_SHA256 = "d4d2f0cb4e6bdf1a797dfa416a375830594fa31eea04283a764a9a9ce3c849b7"
RANCHER_CHART_FILE = "rancher-2.16.0.tgz"
RANCHER_IMAGE_REPOSITORY = "rancher/rancher-server"
RANCHER_IMAGE_TAG = "v2.16.0"
RELEASE_NAMESPACE = "cattle-system"
RELEASE_NAME = "rancher"
STATE_CONFIGMAP = "ambari-rancher-state"


TRAEFIK_VERSION = "v3.8.2"
TRAEFIK_CHART_VERSION = "43.3.0"
TRAEFIK_CHART_URL = "https://traefik.github.io/charts/traefik/traefik-43.3.0.tgz"
TRAEFIK_CHART_SHA256 = "a63ec2d7ab0668a5b1b40271e7e9cf33ff873ab67f3f32f708ccf1165cf84ef0"
TRAEFIK_CHART_FILE = "traefik-43.3.0.tgz"
INGRESS_NAMESPACE = "rancher-ingress"
INGRESS_RELEASE = "rancher-ingress"
INGRESS_SERVICE = "rancher-ingress"
INGRESS_CLASS = "rancher-traefik"
INGRESS_DEPLOYMENT = "rancher-ingress"
INGRESS_CLASS_CONTROLLER = "traefik.io/ingress-controller"
TLS_SECRET = "tls-rancher-ingress"
CA_SECRET = "tls-ca"


HELM_VERSION = "3.22.1"
HELM_ARCHIVE_URL = "https://get.helm.sh/helm-v3.22.1-linux-amd64.tar.gz"
HELM_ARCHIVE_SHA256 = "896cf63684a42a723d61c980369d6e588330927deb13676ca0d85006dd6da0ea"
HELM_BINARY_SHA256 = "46aeab5e043f62d01f7c168823b392cabc1cea3807b67906296290483791be43"
HELM_ARCHIVE_FILE = "helm-v3.22.1-linux-amd64.tar.gz"
HELM_BINARY_MEMBER = "linux-amd64/helm"

KUBECONFIG = "/etc/kubernetes/admin.conf"
KUBERNETES_SERVICE = "K8S"
K8S_MIN_VERSION = (1, 30, 0)
K8S_MAX_VERSION_EXCLUSIVE = (1, 38, 0)

OWNER_LABEL = "ambari.apache.org/managed-by"
OWNER_LABEL_VALUE = "rancher"
PART_OF_LABEL = "app.kubernetes.io/part-of"
PART_OF_LABEL_VALUE = "ambari-rancher"

DEFAULT_HOSTNAME = "rancher.ambari-cluster.local"
DEFAULT_HTTPS_NODE_PORT = 30443
RANCHER_REPLICAS = (1, 3)
DEFAULT_RANCHER_REPLICAS = 3
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128
MAX_HOST_LENGTH = 253
_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_IPV4 = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")


def hostname(value, field):
    if not isinstance(value, str):
        raise ConfigurationError(field + " must be a DNS name")
    name = value.strip().lower()
    if name.endswith("."):
        raise ConfigurationError(field + " must not end with a dot")
    if len(name) > MAX_HOST_LENGTH or "." not in name:
        raise ConfigurationError(field + " must be a fully qualified DNS name")
    if _IPV4.fullmatch(name):
        raise ConfigurationError(field + " must be a DNS name, not an IPv4 address")
    if any(not _LABEL.fullmatch(label) for label in name.split(".")):
        raise ConfigurationError(field + " contains an invalid DNS label")
    return name


def host(value):
    return hostname(value, "rancher-env/rancher_hostname")


def server_host(value):
    return hostname(value, "rancher-server topology")


def password(value):
    if not isinstance(value, str):
        raise ConfigurationError("rancher-env/bootstrap_password must be supplied as a PASSWORD")
    if len(value) < MIN_PASSWORD_LENGTH or len(value) > MAX_PASSWORD_LENGTH:
        raise ConfigurationError(
            "rancher-env/bootstrap_password must contain %d to %d characters" %
            (MIN_PASSWORD_LENGTH, MAX_PASSWORD_LENGTH))
    if any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise ConfigurationError("rancher-env/bootstrap_password must not contain control characters")
    if not value.strip():
        raise ConfigurationError("rancher-env/bootstrap_password must not be empty")
    return value


def node_port(value):
    if type(value) is bool:
        raise ConfigurationError("rancher-env/https_node_port must be an integer")
    if isinstance(value, str):
        if not re.fullmatch(r"[0-9]+", value):
            raise ConfigurationError("rancher-env/https_node_port must be an integer")
        value = int(value)
    if not isinstance(value, int):
        raise ConfigurationError("rancher-env/https_node_port must be an integer")
    if value < 30000 or value > 32767:
        raise ConfigurationError("rancher-env/https_node_port must be in the NodePort range 30000-32767")
    return value


def bootstrap_fingerprint(value):
    return hashlib.sha256(("ambari-rancher-bootstrap:" + value).encode("utf-8")).hexdigest()


def replica_count(value):
    if type(value) is bool:
        raise ConfigurationError("rancher-env/rancher_replicas must be 1 or 3")
    if isinstance(value, str):
        if not re.fullmatch(r"[0-9]+", value):
            raise ConfigurationError("rancher-env/rancher_replicas must be 1 or 3")
        value = int(value)
    if not isinstance(value, int) or value not in RANCHER_REPLICAS:
        raise ConfigurationError(
            "rancher-env/rancher_replicas must be 1 (single server) or 3 "
            "(multi-node Rancher server with required node anti-affinity)")
    return value


def configuration_digest(values):
    """Digest of runtime-affecting settings. The bootstrap password is excluded."""
    payload = {
        "schema_version": 1,
        "service": SERVICE,
        "service_definition_version": SERVICE_DEFINITION_VERSION,
        "software_version": SOFTWARE_VERSION,
        "rancher_chart_version": RANCHER_CHART_VERSION,
        "traefik_chart_version": TRAEFIK_CHART_VERSION,
        "traefik_version": TRAEFIK_VERSION,
        "helm_version": HELM_VERSION,
        "rancher_hostname": values["rancher_hostname"],
        "https_node_port": values["https_node_port"],
        "rancher_replicas": values["rancher_replicas"],
        "namespace": RELEASE_NAMESPACE,
        "release": RELEASE_NAME,
        "ingress_namespace": INGRESS_NAMESPACE,
        "ingress_release": INGRESS_RELEASE,
        "ingress_class": INGRESS_CLASS,
        "tls_secret": TLS_SECRET,
        "ca_secret": CA_SECRET,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def values(parameters):
    """Validate the environment and return a canonical, private-free settings map."""
    if not isinstance(parameters, dict):
        raise ConfigurationError("Missing Rancher service parameters")
    assigned = server_host(parameters.get("server_host", ""))
    name = host(parameters.get("rancher_hostname", ""))
    secret = password(parameters.get("bootstrap_password", ""))
    port = node_port(parameters.get("https_node_port", ""))
    replica_value = replica_count(parameters.get("rancher_replicas", ""))
    return {
        "server_host": assigned,
        "rancher_hostname": name,
        "bootstrap_password": secret,
        "bootstrap_password_fingerprint": bootstrap_fingerprint(secret),
        "https_node_port": port,
        "rancher_replicas": replica_value,
        "configuration_sha256": None,
    }


def finalize(items):
    items["configuration_sha256"] = configuration_digest(items)
    return items


def applied(values, state):
    """Reject changes that cannot be safely applied to an existing server."""
    if not state:
        return
    if state.get("service") != SERVICE:
        raise ConfigurationError("The applied Rancher marker belongs to another service")
    if state.get("service_definition_version") != SERVICE_DEFINITION_VERSION:
        raise ConfigurationError("The applied Rancher service definition version differs")
    if state.get("rancher_hostname") != values["rancher_hostname"]:
        raise ConfigurationError(
            "rancher-env/rancher_hostname is immutable after the Rancher service is applied; "
            "changing it requires an explicitly planned Rancher migration")
    if state.get("bootstrap_password_fingerprint") != values["bootstrap_password_fingerprint"]:
        raise ConfigurationError(
            "rancher-env/bootstrap_password is a one-time bootstrap credential and cannot be "
            "changed after the applied marker is written; change the Rancher administrator "
            "password in the Rancher UI instead")


def application_state(values, k8s_version, applied_at):
    return {
        "schema_version": 1,
        "service": SERVICE,
        "service_definition_version": SERVICE_DEFINITION_VERSION,
        "software_version": SOFTWARE_VERSION,
        "rancher_chart_version": RANCHER_CHART_VERSION,
        "traefik_chart_version": TRAEFIK_CHART_VERSION,
        "helm_version": HELM_VERSION,
        "rancher_hostname": values["rancher_hostname"],
        "https_node_port": str(values["https_node_port"]),
        "rancher_replicas": str(values["rancher_replicas"]),
        "bootstrap_password_fingerprint": values["bootstrap_password_fingerprint"],
        "configuration_sha256": values["configuration_sha256"],
        "kubernetes_version": k8s_version,
        "applied_at": applied_at,
    }

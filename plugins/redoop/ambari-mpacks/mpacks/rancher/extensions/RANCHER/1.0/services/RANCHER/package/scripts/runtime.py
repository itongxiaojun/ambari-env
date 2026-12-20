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
import contextlib
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

import rancher_config as cfg
from managed_runtime import download
from native_config import ConfigurationError
from observations import atomic_json, platform_identity, validate_request

HOME = Path("/opt/ambari-mpacks/rancher")
BIN = HOME / "bin"
CHARTS = HOME / "charts"
VAR = Path("/var/lib/ambari-rancher")
CACHE = Path("/var/cache/ambari-rancher")
RECEIPT = VAR / "install.json"
HELM_BIN = BIN / "helm"
HELM_HOME = VAR / "helm"
KUBECTL_DEFAULT = "/usr/local/bin/kubectl"
HELM_ARCHIVE = CACHE / cfg.HELM_ARCHIVE_FILE
TLS_CHALLENGE_DAYS = 30
RANCHER_WAIT_SECONDS = 600
POLL_INTERVAL = 5


class RancherFailure(RuntimeError):
    """A bounded failure message that never includes the bootstrap password."""


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _no_links(path):
    path = Path(path)
    for candidate in (path,) + tuple(path.parents):
        if candidate.is_symlink():
            raise RancherFailure("Managed path must not traverse a symbolic link: " + str(path))


def _directory(path, mode=0o700):
    path = Path(path)
    _no_links(path)
    path.mkdir(parents=True, exist_ok=True, mode=mode)
    os.chmod(str(path), mode)
    return path


def _atomic_bytes(path, content, mode=0o600, check_links=True):
    path = Path(path)
    if check_links:
        _no_links(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".ambari-rancher-", dir=str(path.parent))
    try:
        os.fchmod(descriptor, mode)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, str(path))
        os.chmod(str(path), mode)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _atomic_json(path, value):
    _atomic_bytes(path, json.dumps(value, sort_keys=True, indent=2, ensure_ascii=True).encode("utf-8") + b"\n")


def _read_json(path, required=False):
    path = Path(path)
    if path.is_symlink():
        raise RancherFailure("Managed state must not be a symbolic link: " + str(path))
    if not path.is_file():
        if required:
            raise RancherFailure("Required state file is missing: " + str(path))
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        raise RancherFailure("Invalid JSON state file: " + str(path))
    if not isinstance(value, dict):
        raise RancherFailure("Invalid state file object: " + str(path))
    return value


def _sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _redact(message, secrets):
    text = str(message)
    for secret in secrets or ():
        if secret:
            text = text.replace(secret, "[redacted]")
    return text[:1200]


def _run(command, timeout=300, stdin=None, env=None):
    try:
        completed = subprocess.run(
            command, input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            universal_newlines=True, timeout=timeout, env=env, check=False)
    except FileNotFoundError:
        raise RancherFailure("Required executable is missing: " + os.path.basename(command[0]))
    except subprocess.TimeoutExpired:
        raise RancherFailure("Command timed out: " + os.path.basename(command[0]))
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        detail = detail[-800:] if detail else ""
        message = "Command failed: " + os.path.basename(command[0]) + " (exit %d)" % completed.returncode
        if detail:
            message += ": " + detail
        raise RancherFailure(message)
    return completed.stdout


def _require_platform():
    if platform.system() != "Linux" or platform.machine() not in ("x86_64", "amd64"):
        raise RancherFailure("This Rancher definition supports only Linux x86_64")
    try:
        identity = platform_identity()
    except Exception:
        raise RancherFailure("Cannot determine the managed host operating system")
    if identity != ("rocky", "8"):
        raise RancherFailure("This Rancher definition supports only Rocky Linux 8")


def _require_assigned_local(parameters, server):
    current = parameters.get("hostname")
    if not isinstance(current, str):
        raise ConfigurationError("The Ambari agent hostname is missing")
    if current.strip().lower().rstrip(".") != server:
        raise ConfigurationError("RANCHER_SERVER must run on the assigned host " + server)


def _kubeconfig():
    path = Path(cfg.KUBECONFIG)
    if not path.is_file():
        raise RancherFailure("The K8S admin kubeconfig is missing: " + cfg.KUBECONFIG)
    return path


def _kubectl_path():
    candidate = shutil.which("kubectl") or KUBECTL_DEFAULT
    if not Path(candidate).is_file():
        raise RancherFailure("kubectl is missing; the K8S service must be installed first")
    return candidate


def _kube_env():
    environment = os.environ.copy()
    environment["KUBECONFIG"] = cfg.KUBECONFIG
    return environment


def _helm_env():
    environment = _kube_env()
    environment["HELM_CACHE_HOME"] = str(HELM_HOME / "cache")
    environment["HELM_CONFIG_HOME"] = str(HELM_HOME / "config")
    environment["HELM_DATA_HOME"] = str(HELM_HOME / "data")
    return environment


def _kubectl(arguments, timeout=120, stdin=None):
    return _run([_kubectl_path()] + list(arguments), timeout=timeout, stdin=stdin,
                env=_kube_env())


def _kubectl_json(arguments, timeout=120):
    output = _kubectl(list(arguments) + ["-o", "json"], timeout=timeout)
    if not output.strip():
        return None
    try:
        value = json.loads(output)
    except ValueError:
        raise RancherFailure("kubectl returned an invalid JSON object")
    if not isinstance(value, dict):
        raise RancherFailure("kubectl returned an invalid JSON object")
    return value


def _get(kind, name, namespace=None, timeout=120):
    arguments = ["get", kind, name, "--ignore-not-found"]
    if namespace:
        arguments += ["--namespace", namespace]
    return _kubectl_json(arguments, timeout=timeout)


def _list(resources, namespace=None, timeout=120):
    arguments = ["get", resources, "--ignore-not-found"]
    if namespace:
        arguments += ["--namespace", namespace]
    value = _kubectl_json(arguments, timeout=timeout)
    if not isinstance(value, dict):
        return []
    items = value.get("items", [])
    return items if isinstance(items, list) else []


def _apply(document, timeout=120):
    _kubectl(["apply", "-f", "-"], timeout=timeout,
             stdin=json.dumps(document, sort_keys=True) + "\n")


def _labels(resource):
    metadata = resource.get("metadata", {}) if isinstance(resource, dict) else {}
    labels = metadata.get("labels", {})
    return labels if isinstance(labels, dict) else {}


def _owned(resource):
    return _labels(resource).get(cfg.OWNER_LABEL) == cfg.OWNER_LABEL_VALUE


def _secret_bytes(resource, key):
    data = resource.get("data", {}) if isinstance(resource, dict) else {}
    if not isinstance(data, dict) or key not in data:
        raise RancherFailure("Managed Kubernetes Secret lacks the expected key")
    try:
        return base64.b64decode(data[key], validate=True)
    except (TypeError, ValueError):
        raise RancherFailure("Managed Kubernetes Secret contains invalid base64")


def _owned_secret(name):
    resource = _get("secret", name, namespace=cfg.RELEASE_NAMESPACE)
    if resource is None:
        return None, None
    if not _owned(resource):
        raise RancherFailure("Refusing to replace an unmanaged Secret: " + name)
    return resource, _secret_bytes


def _server_git_version():
    payload = _kubectl_json(["version"], timeout=60)
    server = payload.get("serverVersion", {}) if payload else {}
    git_version = server.get("gitVersion", "") if isinstance(server, dict) else ""
    if not git_version:
        raise RancherFailure("The Kubernetes API did not report its server version")
    return git_version


def _parse_version(value):
    match = re.search(r"v?(\d+)\.(\d+)\.(\d+)", value or "")
    if not match:
        raise RancherFailure("The Kubernetes API reported an unparseable version")
    return tuple(int(part) for part in match.groups())


def _supported_version(version):
    return cfg.K8S_MIN_VERSION <= version < cfg.K8S_MAX_VERSION_EXCLUSIVE


def _require_supported_kubernetes():
    git_version = _server_git_version()
    if not _supported_version(_parse_version(git_version)):
        raise ConfigurationError(
            "This Rancher release supports Kubernetes 1.30 through 1.37; "
            "the K8S service reports " + git_version)
    return git_version


def _node_addresses(node):
    status = node.get("status", {}) if isinstance(node, dict) else {}
    return status.get("addresses", []) if isinstance(status, dict) else []


def _node_ready(node):
    conditions = node.get("status", {}).get("conditions", []) if isinstance(node, dict) else []
    for condition in conditions:
        if condition.get("type") == "Ready":
            return condition.get("status") == "True"
    return False


def _find_node(server_host):
    node = _get("node", server_host)
    if node is not None:
        return node
    matches = []
    for item in _list("nodes"):
        name = item.get("metadata", {}).get("name", "")
        short_name = name.split(".")[0]
        if name == server_host or short_name == server_host.split(".")[0]:
            matches.append(item)
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise RancherFailure("Ambiguous Kubernetes node for the assigned Rancher host")
    raise RancherFailure("The assigned Rancher host is not a Kubernetes node: " + server_host)


def _node_ip(server_host):
    node = _find_node(server_host)
    if not _node_ready(node):
        raise RancherFailure("The Kubernetes node for " + server_host + " is not Ready")
    for address in _node_addresses(node):
        if address.get("type") == "InternalIP" and address.get("address"):
            return address["address"]
    raise RancherFailure("The Kubernetes node has no InternalIP address: " + server_host)


def _require_managed_namespace():
    namespace = _get("namespace", cfg.RELEASE_NAMESPACE)
    if namespace is None:
        return None
    if not _owned(namespace):
        raise RancherFailure("Refusing to operate in an unmanaged namespace: " + cfg.RELEASE_NAMESPACE)
    return namespace


def _replace_with_curl_host(hostname, node_ip):
    if ":" in node_ip and not node_ip.startswith("["):
        return "[" + node_ip + "]"
    return node_ip


def _curl(hostname, node_ip, port, path, ca_file, timeout=20):
    url = "https://%s:%d%s" % (hostname, port, path)
    return _run([
        "curl", "--silent", "--show-error", "--fail", "--noproxy", "*",
        "--connect-timeout", "5", "--max-time", str(timeout),
        "--cacert", str(ca_file),
        "--resolve", "%s:%d:%s" % (hostname, port, _replace_with_curl_host(hostname, node_ip)),
        "--header", "Accept: application/json", url,
    ], timeout=timeout + 10, env=os.environ.copy())


@contextlib.contextmanager
def _ca_certificate(settings):
    ca_secret, read = _owned_secret(cfg.CA_SECRET)
    if ca_secret is None:
        raise RancherFailure("The managed Rancher private CA Secret is missing")
    data = read(ca_secret, "cacerts.pem")
    with tempfile.TemporaryDirectory(prefix="ambari-rancher-ca-") as temporary:
        path = Path(temporary) / "ca.crt"
        _atomic_bytes(path, data, 0o600)
        yield path


def _ping(settings, node_ip, ca_file):
    body = _curl(settings["rancher_hostname"], node_ip, settings["https_node_port"],
                 "/ping", ca_file)
    if body.strip().lower() != "pong":
        raise RancherFailure("Rancher /ping did not return pong")


def _rancher_version(settings, node_ip, ca_file):
    body = _curl(settings["rancher_hostname"], node_ip, settings["https_node_port"],
                 "/rancherversion", ca_file)
    try:
        value = json.loads(body)
    except ValueError:
        raise RancherFailure("Rancher /rancherversion returned invalid JSON")
    if not isinstance(value, dict) or not value.get("Version"):
        raise RancherFailure("Rancher /rancherversion has no Version field")
    return str(value["Version"])


def _deployment_values(deployment):
    observed = deployment.get("status", {}) if isinstance(deployment, dict) else {}
    return {
        "desired": deployment.get("spec", {}).get("replicas", 1) if isinstance(deployment, dict) else 0,
        "available": observed.get("availableReplicas", 0) if isinstance(observed, dict) else 0,
        "updated": observed.get("updatedReplicas", 0) if isinstance(observed, dict) else 0,
        "generation": deployment.get("metadata", {}).get("generation", 0) if isinstance(deployment, dict) else 0,
        "observed_generation": observed.get("observedGeneration", 0) if isinstance(observed, dict) else 0,
    }


def _deployment_running(deployment, replicas=1):
    values = _deployment_values(deployment)
    if values["desired"] != replicas or values["available"] != replicas or values["updated"] != replicas:
        return False
    if values["observed_generation"] and values["generation"] and values["observed_generation"] < values["generation"]:
        return False
    return True


def _deployment_stopped(deployment):
    values = _deployment_values(deployment)
    return values["desired"] == 0 and values["available"] == 0


def _helm(arguments, timeout=120, stdin=None):
    return _run([str(HELM_BIN)] + list(arguments), timeout=timeout, stdin=stdin,
                env=_helm_env())


def _helm_list(namespace):
    output = _helm(["list", "--namespace", namespace, "--all", "--output", "json"], timeout=120)
    if not output.strip():
        return []
    try:
        value = json.loads(output)
    except ValueError:
        raise RancherFailure("Helm returned an invalid release list")
    return value if isinstance(value, list) else []


def _release(namespace, name):
    for release in _helm_list(namespace):
        if release.get("name") == name:
            return release
    return None


def _helm_version():
    output = _helm(["version", "--short"], timeout=60).strip()
    match = re.search(r"v([0-9]+\.[0-9]+\.[0-9]+)", output)
    if not match or match.group(1) != cfg.HELM_VERSION:
        raise RancherFailure("The managed Helm binary has an unexpected version")
    return "v" + match.group(1)


def _ensure_chart(name, filename, url, expected_sha, maximum):
    target = CHARTS / filename
    _no_links(target)
    if target.is_file() and not target.is_symlink() and _sha256_file(target) == expected_sha:
        return target
    with tempfile.TemporaryDirectory(prefix="ambari-rancher-download-", dir=str(CHARTS)) as temporary:
        downloaded = Path(temporary) / filename
        download(url, downloaded, expected_sha, algorithm="sha256", maximum=maximum)
        os.replace(str(downloaded), str(target))
        os.chmod(str(target), 0o644)
    return target


def _extract_helm(archive):
    try:
        with tarfile.open(str(archive), "r:gz") as package:
            members = [member for member in package.getmembers()
                       if member.name == cfg.HELM_BINARY_MEMBER]
            if len(members) != 1 or not members[0].isfile() or members[0].size > 128 * 1024 * 1024:
                raise RancherFailure("The Helm archive has no safe expected binary member")
            stream = package.extractfile(members[0])
            data = stream.read() if stream is not None else b""
    except (tarfile.TarError, OSError):
        raise RancherFailure("The Helm archive cannot be read")
    if hashlib.sha256(data).hexdigest() != cfg.HELM_BINARY_SHA256:
        raise RancherFailure("The extracted Helm binary differs from the pinned digest")
    return data


def _ensure_tooling(download_missing=True):
    _require_platform()
    for path in (HOME, BIN, CHARTS, VAR, CACHE, HELM_HOME, HELM_HOME / "cache",
                 HELM_HOME / "config", HELM_HOME / "data"):
        _directory(path)
    receipt = _read_json(RECEIPT) or {}
    helm_ok = False
    if HELM_BIN.is_file() and not HELM_BIN.is_symlink() and _sha256_file(HELM_BIN) == cfg.HELM_BINARY_SHA256:
        helm_ok = True
    if not helm_ok:
        if not download_missing:
            raise RancherFailure("The managed Helm binary is missing or altered; run INSTALL")
        if not HELM_ARCHIVE.is_file() or _sha256_file(HELM_ARCHIVE) != cfg.HELM_ARCHIVE_SHA256:
            with tempfile.TemporaryDirectory(prefix="ambari-rancher-download-", dir=str(CACHE)) as temporary:
                downloaded = Path(temporary) / cfg.HELM_ARCHIVE_FILE
                download(cfg.HELM_ARCHIVE_URL, downloaded, cfg.HELM_ARCHIVE_SHA256,
                         algorithm="sha256", maximum=128 * 1024 * 1024)
                os.replace(str(downloaded), str(HELM_ARCHIVE))
                os.chmod(str(HELM_ARCHIVE), 0o644)
        _atomic_bytes(HELM_BIN, _extract_helm(HELM_ARCHIVE), 0o755)
    version = _helm_version()
    if version != "v" + cfg.HELM_VERSION:
        raise RancherFailure("The managed Helm binary has an unexpected version")
    charts = {
        "rancher": _ensure_chart("rancher", cfg.RANCHER_CHART_FILE, cfg.RANCHER_CHART_URL,
                                 cfg.RANCHER_CHART_SHA256, 64 * 1024 * 1024) if download_missing
        else CHARTS / cfg.RANCHER_CHART_FILE,
        "traefik": _ensure_chart("traefik", cfg.TRAEFIK_CHART_FILE, cfg.TRAEFIK_CHART_URL,
                                 cfg.TRAEFIK_CHART_SHA256, 64 * 1024 * 1024) if download_missing
        else CHARTS / cfg.TRAEFIK_CHART_FILE,
    }
    if not download_missing:
        for item in charts.values():
            if not item.is_file() or _sha256_file(item) != (cfg.RANCHER_CHART_SHA256 if item.name == cfg.RANCHER_CHART_FILE else cfg.TRAEFIK_CHART_SHA256):
                raise RancherFailure("A managed Helm chart is missing or altered; run INSTALL")
    expected = {
        "schema_version": 1,
        "service": cfg.SERVICE,
        "service_definition_version": cfg.SERVICE_DEFINITION_VERSION,
        "helm": {"version": cfg.HELM_VERSION, "archive_sha256": cfg.HELM_ARCHIVE_SHA256,
                 "binary_sha256": cfg.HELM_BINARY_SHA256},
        "charts": {
            "rancher": {"version": cfg.RANCHER_CHART_VERSION, "sha256": cfg.RANCHER_CHART_SHA256},
            "traefik": {"version": cfg.TRAEFIK_CHART_VERSION, "sha256": cfg.TRAEFIK_CHART_SHA256},
        },
        "installed_at": receipt.get("installed_at", now()),
    }
    if receipt != expected:
        _atomic_json(RECEIPT, expected)
    return {
        "helm_version": cfg.HELM_VERSION,
        "rancher_chart_version": cfg.RANCHER_CHART_VERSION,
        "traefik_chart_version": cfg.TRAEFIK_CHART_VERSION,
        "helm_binary_sha256": cfg.HELM_BINARY_SHA256,
        "rancher_chart_sha256": cfg.RANCHER_CHART_SHA256,
        "traefik_chart_sha256": cfg.TRAEFIK_CHART_SHA256,
    }


def _helm_upgrade(release, namespace, chart, values, timeout, skip_crds=False):
    with tempfile.TemporaryDirectory(prefix="ambari-rancher-values-", dir=str(VAR)) as temporary:
        os.chmod(temporary, 0o700)
        values_path = Path(temporary) / "values.json"
        _atomic_bytes(values_path, json.dumps(values, ensure_ascii=True, sort_keys=True).encode("utf-8"), 0o600)
        arguments = [
            "upgrade", "--install", release, str(chart), "--namespace", namespace,
            "--values", str(values_path), "--wait", "--history-max", "10", "--timeout", timeout,
        ]
        if skip_crds:
            arguments.append("--skip-crds")
        if timeout.endswith("m"):
            process_timeout = 300 + 60 * int(timeout[:-1])
        else:
            process_timeout = 1500
        _helm(arguments, timeout=process_timeout)


def traefik_values(settings):
    return {
        "fullnameOverride": cfg.INGRESS_SERVICE,
        "ingressClass": {"enabled": True, "isDefaultClass": False, "name": cfg.INGRESS_CLASS},
        "api": {"dashboard": False, "insecure": False},
        "providers": {
            "kubernetesCRD": {"enabled": False},
            "kubernetesIngress": {"enabled": True, "ingressClass": cfg.INGRESS_CLASS},
            "kubernetesGateway": {"enabled": False},
        },
        "gateway": {"enabled": False},
        "service": {"spec": {"type": "NodePort"}},
        "ports": {"web": {"enabled": False},
                  "websecure": {"nodePort": int(settings["https_node_port"])}},
    }


def rancher_values(settings):
    replicas = int(settings["rancher_replicas"])
    return {
        "hostname": settings["rancher_hostname"],
        "replicas": replicas,
        "antiAffinity": "required" if replicas > 1 else "preferred",
        "ingress": {
            "enabled": True,
            "ingressClassName": cfg.INGRESS_CLASS,
            "includeDefaultExtraAnnotations": False,
            "tls": {"source": "secret", "secretName": cfg.TLS_SECRET},
        },
        "privateCA": True,
        "bootstrapPassword": settings["bootstrap_password"],
        "image": {"repository": cfg.RANCHER_IMAGE_REPOSITORY, "tag": cfg.RANCHER_IMAGE_TAG},
    }


def _namespace_document(name):
    return {
        "apiVersion": "v1",
        "kind": "Namespace",
        "metadata": {
            "name": name,
            "labels": {cfg.OWNER_LABEL: cfg.OWNER_LABEL_VALUE,
                       cfg.PART_OF_LABEL: cfg.PART_OF_LABEL_VALUE},
        },
    }


def _secret_document(name, namespace, kind, data, labels=None):
    metadata = {"name": name, "namespace": namespace,
                "labels": {cfg.OWNER_LABEL: cfg.OWNER_LABEL_VALUE,
                           cfg.PART_OF_LABEL: cfg.PART_OF_LABEL_VALUE}}
    if labels:
        metadata["labels"].update(labels)
    return {"apiVersion": "v1", "kind": "Secret", "metadata": metadata,
            "type": kind, "data": data}


def _foreign_resources(resources):
    ignored = 0
    for item in resources:
        kind = item.get("kind")
        metadata = item.get("metadata", {})
        name = metadata.get("name", "")
        if kind == "ConfigMap" and name == "kube-root-ca.crt":
            ignored += 1
            continue
        if kind == "Secret" and item.get("type") == "kubernetes.io/service-account-token":
            ignored += 1
            continue
        return str(kind) + "/" + str(name)
    return None


def _preflight_adoption():
    for namespace in (cfg.RELEASE_NAMESPACE, cfg.INGRESS_NAMESPACE):
        existing = _get("namespace", namespace)
        if existing is not None and _owned(existing):
            continue
        if namespace == cfg.INGRESS_NAMESPACE and _get("ingressclass", cfg.INGRESS_CLASS) is not None:
            raise RancherFailure("Refusing to adopt the existing IngressClass " + cfg.INGRESS_CLASS)
        if existing is not None:
            releases = _helm_list(namespace)
            if releases:
                raise RancherFailure("Refusing to adopt Helm releases in an unmanaged namespace: " + namespace)
            resources = _list("deployments,statefulsets,daemonsets,pods,services,ingresses,configmaps,secrets", namespace)
            foreign = _foreign_resources(resources)
            if foreign:
                raise RancherFailure("Refusing to adopt existing " + foreign + " in namespace " + namespace)


def _mark_namespaces():
    for namespace in (cfg.RELEASE_NAMESPACE, cfg.INGRESS_NAMESPACE):
        _apply(_namespace_document(namespace))


def _nodeport_conflict(services, port):
    for service in services:
        metadata = service.get("metadata", {})
        if metadata.get("namespace") == cfg.INGRESS_NAMESPACE and metadata.get("name") == cfg.INGRESS_SERVICE:
            continue
        for item in service.get("spec", {}).get("ports", []):
            if item.get("nodePort") == port:
                return metadata.get("namespace", "") + "/" + metadata.get("name", "")
    return None


def _ports_ready(services, settings):
    conflict = _nodeport_conflict(services, settings["https_node_port"])
    if conflict:
        raise ConfigurationError("rancher-env/https_node_port is already used by " + conflict)


def _openssl_text(arguments):
    try:
        completed = subprocess.run(
            ["openssl"] + list(arguments), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            universal_newlines=True, timeout=60, check=False)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        raise RancherFailure("The openssl command is unavailable")
    return completed.returncode, completed.stdout, completed.stderr


def _certificate_matches(ca_bytes, cert_bytes, hostname):
    with tempfile.TemporaryDirectory(prefix="ambari-rancher-cert-") as temporary:
        ca_path = Path(temporary) / "ca.crt"
        cert_path = Path(temporary) / "server.crt"
        _atomic_bytes(ca_path, ca_bytes, 0o600, check_links=False)
        _atomic_bytes(cert_path, cert_bytes, 0o600, check_links=False)
        if _openssl_text(["x509", "-checkend", str(TLS_CHALLENGE_DAYS * 86400), "-noout", "-in", str(cert_path)])[0] != 0:
            return False
        code, output, error = _openssl_text(["x509", "-noout", "-ext", "subjectAltName", "-in", str(cert_path)])
        if code != 0:
            return False
        names = re.findall(r"DNS:([^,\s]+)", output or "")
        if hostname not in [name.lower() for name in names]:
            return False
        code, output, error = _openssl_text(["verify", "-CAfile", str(ca_path), "-purpose", "sslserver", str(cert_path)])
        if code != 0 or "OK" not in (output or ""):
            return False
    return True


def _generate_certificates(hostname):
    with tempfile.TemporaryDirectory(prefix="ambari-rancher-cert-") as temporary:
        root = Path(temporary)
        ca_key, ca_crt = root / "ca.key", root / "ca.crt"
        server_key, server_csr, server_crt = root / "server.key", root / "server.csr", root / "server.crt"
        ca_config, ext = root / "ca.cnf", root / "server.ext"
        # Supplying a complete OpenSSL config avoids duplicate default
        # extensions on OpenSSL 1.1.1 (Rocky 8), which break chain verification.
        ca_config.write_text(
            "[req]\n"
            "distinguished_name = dn\n"
            "x509_extensions = ca_ext\n"
            "prompt = no\n"
            "\n[dn]\n"
            "CN = Ambari Rancher CA\n"
            "\n[ca_ext]\n"
            "basicConstraints = critical,CA:TRUE\n"
            "keyUsage = critical,keyCertSign,cRLSign\n"
            "subjectKeyIdentifier = hash\n", encoding="utf-8")
        ext.write_text(
            "[server_ext]\n"
            "basicConstraints = CA:FALSE\n"
            "keyUsage = digitalSignature,keyEncipherment\n"
            "extendedKeyUsage = serverAuth\n"
            "subjectAltName = DNS:" + hostname + "\n"
            "authorityKeyIdentifier = keyid,issuer\n", encoding="utf-8")
        _run(["openssl", "req", "-x509", "-newkey", "rsa:3072", "-sha256", "-days", "3650", "-nodes",
              "-config", str(ca_config), "-keyout", str(ca_key), "-out", str(ca_crt)], timeout=120)
        _run(["openssl", "req", "-newkey", "rsa:3072", "-nodes", "-sha256",
              "-keyout", str(server_key), "-out", str(server_csr),
              "-subj", "/CN=Rancher Server"], timeout=120)
        _run(["openssl", "x509", "-req", "-in", str(server_csr), "-CA", str(ca_crt),
              "-CAkey", str(ca_key), "-CAcreateserial", "-out", str(server_crt),
              "-days", "730", "-sha256", "-extfile", str(ext), "-extensions", "server_ext"], timeout=120)
        ca = ca_crt.read_bytes()
        cert = server_crt.read_bytes()
        key = server_key.read_bytes()
        if not _certificate_matches(ca, cert, hostname):
            raise RancherFailure("Generated Rancher TLS certificate did not validate")
        return ca, cert + b"\n" + ca, key


def _ensure_tls(settings):
    ca_secret, read_ca = _owned_secret(cfg.CA_SECRET)
    tls_secret, read_tls = _owned_secret(cfg.TLS_SECRET)
    ca_bytes = cert_bytes = None
    if ca_secret is not None and tls_secret is not None:
        try:
            existing_ca = read_ca(ca_secret, "cacerts.pem")
            existing_cert = read_tls(tls_secret, "tls.crt")
            if _certificate_matches(existing_ca, existing_cert, settings["rancher_hostname"]):
                ca_bytes, cert_bytes = existing_ca, existing_cert
        except RancherFailure:
            pass
    if ca_bytes is None:
        ca_bytes, cert_bytes, key_bytes = _generate_certificates(settings["rancher_hostname"])
    else:
        key_bytes = read_tls(tls_secret, "tls.key")
    _apply(_secret_document(cfg.CA_SECRET, cfg.RELEASE_NAMESPACE, "Opaque",
                            {"cacerts.pem": base64.b64encode(ca_bytes).decode("ascii")}))
    _apply(_secret_document(cfg.TLS_SECRET, cfg.RELEASE_NAMESPACE, "kubernetes.io/tls",
                            {"tls.crt": base64.b64encode(cert_bytes).decode("ascii"),
                             "tls.key": base64.b64encode(key_bytes).decode("ascii")}))
    return {"ca_secret": cfg.CA_SECRET, "tls_secret": cfg.TLS_SECRET,
            "hostname": settings["rancher_hostname"]}


def _bootstrap_value():
    secret = _get("secret", "bootstrap-secret", namespace=cfg.RELEASE_NAMESPACE)
    if secret is None:
        return None
    return _secret_bytes(secret, "bootstrapPassword").decode("utf-8", "strict")


def _ingress_contract(settings):
    ingress_class = _get("ingressclass", cfg.INGRESS_CLASS)
    if ingress_class is None or ingress_class.get("spec", {}).get("controller") != cfg.INGRESS_CLASS_CONTROLLER:
        raise RancherFailure("The dedicated Traefik IngressClass is missing or altered")
    service = _get("service", cfg.INGRESS_SERVICE, namespace=cfg.INGRESS_NAMESPACE)
    if service is None or service.get("spec", {}).get("type") != "NodePort":
        raise RancherFailure("The Traefik NodePort Service is missing")
    ports = service.get("spec", {}).get("ports", [])
    websecure = [item for item in ports if item.get("name") == "websecure"]
    if len(websecure) != 1 or websecure[0].get("nodePort") != int(settings["https_node_port"]):
        raise RancherFailure("Traefik is not exposing the configured HTTPS NodePort")
    if any(item.get("name") == "web" for item in ports):
        raise RancherFailure("This Rancher release must not expose a Traefik HTTP NodePort")
    ingress = _get("ingress", cfg.RELEASE_NAME, namespace=cfg.RELEASE_NAMESPACE)
    if ingress is None:
        raise RancherFailure("The Rancher Ingress is missing")
    if ingress.get("spec", {}).get("ingressClassName") != cfg.INGRESS_CLASS:
        raise RancherFailure("The Rancher Ingress does not use the dedicated Traefik class")
    rules = ingress.get("spec", {}).get("rules", [])
    hosts = [rule.get("host") for rule in rules]
    if settings["rancher_hostname"] not in hosts:
        raise RancherFailure("The Rancher Ingress host differs from rancher-env/rancher_hostname")
    tls = ingress.get("spec", {}).get("tls", [])
    if not any(settings["rancher_hostname"] in item.get("hosts", []) and
               item.get("secretName") == cfg.TLS_SECRET for item in tls):
        raise RancherFailure("The Rancher Ingress TLS secret is missing or altered")
    return {"ingress_class": cfg.INGRESS_CLASS, "ingress_host": settings["rancher_hostname"],
            "https_node_port": settings["https_node_port"]}


def _helm_contract(settings):
    rancher = _release(cfg.RELEASE_NAMESPACE, cfg.RELEASE_NAME)
    if not rancher or rancher.get("status") != "deployed":
        raise RancherFailure("The Rancher Helm release is not deployed")
    if rancher.get("chart") != "rancher-" + cfg.RANCHER_CHART_VERSION:
        raise RancherFailure("The Rancher Helm chart version differs")
    ingress = _release(cfg.INGRESS_NAMESPACE, cfg.INGRESS_RELEASE)
    if not ingress or ingress.get("status") != "deployed":
        raise RancherFailure("The Traefik Helm release is not deployed")
    if ingress.get("chart") != "traefik-" + cfg.TRAEFIK_CHART_VERSION:
        raise RancherFailure("The Traefik Helm chart version differs")
    return {"rancher_chart": rancher.get("chart"), "ingress_chart": ingress.get("chart")}


def _pod_ready(pod):
    if pod.get("metadata", {}).get("deletionTimestamp"):
        return False
    status = pod.get("status", {})
    if status.get("phase") != "Running":
        return False
    for condition in status.get("conditions", []):
        if condition.get("type") == "Ready" and condition.get("status") == "True":
            return True
    return False


def _replica_nodes(replicas):
    payload = _kubectl_json([
        "get", "pods", "--namespace", cfg.RELEASE_NAMESPACE,
        "--selector", "app=rancher",
    ])
    pods = payload.get("items", []) if isinstance(payload, dict) else []
    if not isinstance(pods, list):
        pods = []
    ready = [pod for pod in pods if _pod_ready(pod)]
    nodes = sorted({pod.get("spec", {}).get("nodeName", "") for pod in ready})
    if len(ready) != replicas or len(nodes) != replicas or "" in nodes:
        raise RancherFailure(
            "Rancher requires %d Ready replicas on %d distinct nodes; observed %d Ready on %d nodes" %
            (replicas, replicas, len(ready), len(nodes)))
    return nodes


def _deployment_contract(replicas):
    deployment = _get("deployment", cfg.RELEASE_NAME, namespace=cfg.RELEASE_NAMESPACE)
    if deployment is None:
        raise RancherFailure("The Rancher Deployment is missing")
    if replicas and not _deployment_running(deployment, replicas):
        raise RancherFailure("The Rancher Deployment is not fully available at the configured replica count")
    if replicas == 0 and not _deployment_stopped(deployment):
        raise RancherFailure("The Rancher Deployment is still running")
    return _deployment_values(deployment)


def _verify_running(settings):
    _require_supported_kubernetes()
    replicas = int(settings["rancher_replicas"])
    contract = {"ingress": _ingress_contract(settings), "helm": _helm_contract(settings),
                "deployment": _deployment_contract(replicas)}
    node_ip = _node_ip(settings["server_host"])
    with _ca_certificate(settings) as ca_file:
        _ping(settings, node_ip, ca_file)
        version = _rancher_version(settings, node_ip, ca_file)
    if version != cfg.RANCHER_VERSION:
        raise RancherFailure("Rancher reports " + version + ", expected " + cfg.RANCHER_VERSION)
    contract.update({"node_ip": node_ip, "rancher_version": version,
                     "replicas": replicas, "replica_nodes": _replica_nodes(replicas),
                     "tls_verified": True, "api_ping": "pong"})
    return contract


def _wait_verify(settings, timeout=RANCHER_WAIT_SECONDS):
    deadline = time.monotonic() + timeout
    last_error = None
    while True:
        try:
            return _verify_running(settings)
        except ConfigurationError:
            raise
        except RancherFailure as error:
            last_error = error
            if time.monotonic() >= deadline:
                raise RancherFailure("Rancher did not become ready within %d seconds: %s" %
                                     (timeout, last_error))
            time.sleep(POLL_INTERVAL)


def _state_configmap():
    if _get("namespace", cfg.RELEASE_NAMESPACE) is None:
        return None
    return _get("configmap", cfg.STATE_CONFIGMAP, namespace=cfg.RELEASE_NAMESPACE)


def read_state():
    configmap = _state_configmap()
    if configmap is None:
        return None
    data = configmap.get("data", {})
    if not isinstance(data, dict):
        raise RancherFailure("The Rancher applied marker is invalid")
    state = {}
    for key, value in data.items():
        if isinstance(value, str):
            state[key] = value
    return state


def _write_state(state):
    document = {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {
            "name": cfg.STATE_CONFIGMAP,
            "namespace": cfg.RELEASE_NAMESPACE,
            "labels": {cfg.OWNER_LABEL: cfg.OWNER_LABEL_VALUE,
                       cfg.PART_OF_LABEL: cfg.PART_OF_LABEL_VALUE},
        },
        "data": {key: str(value) for key, value in state.items()},
    }
    _apply(document)


def install(parameters):
    _require_platform()
    server = cfg.server_host(parameters.get("server_host", ""))
    _require_assigned_local(parameters, server)
    _kubeconfig()
    _kubectl_path()
    kubernetes_version = _require_supported_kubernetes()
    _node_ip(server)
    tooling = _ensure_tooling(download_missing=True)
    tooling.update({"kubernetes_version": kubernetes_version,
                    "kubeconfig": cfg.KUBECONFIG, "host": server})
    return tooling


def configure(parameters):
    items = cfg.values(parameters)
    cfg.finalize(items)
    _require_platform()
    _require_assigned_local(parameters, items["server_host"])
    _kubeconfig()
    _require_supported_kubernetes()
    state = read_state()
    if state is not None:
        cfg.applied(items, state)
    applied_digest = state.get("configuration_sha256") if state else None
    return {"configuration_saved": True,
            "configuration_sha256": items["configuration_sha256"],
            "applied_configuration_sha256": applied_digest,
            "configuration_applied": bool(state and applied_digest == items["configuration_sha256"]),
            "hostname": items["rancher_hostname"],
            "rancher_replicas": items["rancher_replicas"],
            "https_node_port": items["https_node_port"]}


def start(parameters):
    items = cfg.values(parameters)
    cfg.finalize(items)
    _require_platform()
    _require_assigned_local(parameters, items["server_host"])
    _kubeconfig()
    _kubectl_path()
    kubernetes_version = _require_supported_kubernetes()
    _node_ip(items["server_host"])
    state = read_state()
    cfg.applied(items, state)
    if state is None:
        _preflight_adoption()
    _mark_namespaces()
    services = _list("services")
    _ports_ready(services, items)
    _ensure_tls(items)
    _ensure_tooling(download_missing=True)
    existing_bootstrap = _bootstrap_value()
    if existing_bootstrap is not None and existing_bootstrap != items["bootstrap_password"]:
        raise RancherFailure("The existing Rancher bootstrap Secret differs from bootstrap_password")
    _helm_upgrade(cfg.INGRESS_RELEASE, cfg.INGRESS_NAMESPACE, CHARTS / cfg.TRAEFIK_CHART_FILE,
                  traefik_values(items), "10m", skip_crds=True)
    _helm_upgrade(cfg.RELEASE_NAME, cfg.RELEASE_NAMESPACE, CHARTS / cfg.RANCHER_CHART_FILE,
                  rancher_values(items), "20m")
    runtime = _wait_verify(items)
    bootstrap = _bootstrap_value()
    if bootstrap is None:
        raise RancherFailure("The Rancher bootstrap Secret was not created")
    if bootstrap != items["bootstrap_password"]:
        raise RancherFailure("The existing Rancher bootstrap Secret differs from bootstrap_password")
    state = cfg.application_state(items, kubernetes_version, now())
    _write_state(state)
    observed = {
        "software_version": runtime["rancher_version"],
        "hostname": items["rancher_hostname"],
        "https_node_port": items["https_node_port"],
        "configuration_sha256": items["configuration_sha256"],
        "configuration_applied": True,
        "deployment": runtime["deployment"],
        "helm": runtime["helm"],
        "ingress": runtime["ingress"],
        "node_ip": runtime["node_ip"],
        "replicas": runtime["replicas"],
        "replica_nodes": runtime["replica_nodes"],
        "tls_verified": True,
        "api_ping": runtime["api_ping"],
        "kubernetes_version": kubernetes_version,
        "applied_at": state["applied_at"],
    }
    return observed


def stop(parameters):
    server = cfg.server_host(parameters.get("server_host", ""))
    _require_assigned_local(parameters, server)
    _kubeconfig()
    if _require_managed_namespace() is None:
        return {"stopped": True, "deployment_exists": False}
    deployment = _get("deployment", cfg.RELEASE_NAME, namespace=cfg.RELEASE_NAMESPACE)
    if deployment is None:
        return {"stopped": True, "deployment_exists": False}
    _kubectl(["scale", "deployment", cfg.RELEASE_NAME, "--namespace", cfg.RELEASE_NAMESPACE,
              "--replicas=0"], timeout=120)
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        deployment = _get("deployment", cfg.RELEASE_NAME, namespace=cfg.RELEASE_NAMESPACE)
        if deployment is not None and _deployment_stopped(deployment):
            return {"stopped": True, "deployment_exists": True}
        time.sleep(2)
    raise RancherFailure("The Rancher Deployment did not stop within 180 seconds")


def status(parameters):
    server = cfg.server_host(parameters.get("server_host", ""))
    replicas = cfg.replica_count(parameters.get("rancher_replicas", ""))
    _require_assigned_local(parameters, server)
    _kubeconfig()
    if _require_managed_namespace() is None:
        raise RancherFailure("The Rancher Deployment is not installed")
    deployment = _get("deployment", cfg.RELEASE_NAME, namespace=cfg.RELEASE_NAMESPACE)
    if deployment is None:
        raise RancherFailure("The Rancher Deployment is not installed")
    if not _deployment_running(deployment, replicas):
        raise RancherFailure("The Rancher Deployment is not running at the configured replica count")
    return {"running": True, "replicas": replicas, "deployment": _deployment_values(deployment)}


def version(parameters):
    items = cfg.values(parameters)
    cfg.finalize(items)
    _require_assigned_local(parameters, items["server_host"])
    _kubeconfig()
    state = read_state()
    if state is None:
        raise RancherFailure("The Rancher service has not been applied")
    cfg.applied(items, state)
    _require_supported_kubernetes()
    node_ip = _node_ip(items["server_host"])
    with _ca_certificate(items) as ca_file:
        version_value = _rancher_version(items, node_ip, ca_file)
    if version_value != cfg.RANCHER_VERSION:
        raise RancherFailure("Rancher reports " + version_value + ", expected " + cfg.RANCHER_VERSION)
    return {"software": "Rancher", "software_version": version_value,
            "expected_version": cfg.RANCHER_VERSION, "hostname": items["rancher_hostname"]}


def check(parameters):
    items = cfg.values(parameters)
    cfg.finalize(items)
    _require_platform()
    _require_assigned_local(parameters, items["server_host"])
    _kubeconfig()
    _kubectl_path()
    _ensure_tooling(download_missing=False)
    state = read_state()
    if state is None:
        raise RancherFailure("The Rancher service has no applied marker")
    cfg.applied(items, state)
    if state.get("configuration_sha256") != items["configuration_sha256"]:
        raise RancherFailure("Rancher configuration is saved but not applied; restart the service to apply it")
    kubernetes_version = _require_supported_kubernetes()
    runtime = _verify_running(items)
    return {
        "software": "Rancher",
        "software_version": runtime["rancher_version"],
        "expected_version": cfg.RANCHER_VERSION,
        "hostname": items["rancher_hostname"],
        "https_node_port": items["https_node_port"],
        "configuration_sha256": items["configuration_sha256"],
        "configuration_applied": True,
        "deployment": runtime["deployment"],
        "helm": runtime["helm"],
        "ingress": runtime["ingress"],
        "node_ip": runtime["node_ip"],
        "replicas": runtime["replicas"],
        "replica_nodes": runtime["replica_nodes"],
        "tls_verified": True,
        "api_ping": runtime["api_ping"],
        "kubernetes_version": kubernetes_version,
    }


def execute(request):
    parameters = request["parameters"]
    action = request["action"]
    if action == "install":
        return install(parameters)
    if action == "configure":
        return configure(parameters)
    if action == "start":
        return start(parameters)
    if action == "stop":
        return stop(parameters)
    if action == "status":
        return status(parameters)
    if action == "version":
        return version(parameters)
    if action == "check":
        return check(parameters)
    raise ConfigurationError("Unsupported Rancher service action: " + str(action))


def main():
    request = validate_request(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    try:
        observed = execute(request)
        value = {"schema_version": request["schema_version"],
                 "definition_snapshot": request["definition_snapshot"],
                 "execution_id": request["execution_id"], "task_id": request["task_id"],
                 "action": request["action"], "outcome": "APPLIED", "observations": observed}
    except Exception as error:
        secret = request.get("parameters", {}).get("bootstrap_password", "") if isinstance(request.get("parameters"), dict) else ""
        message = _redact(str(error).strip(), [secret])
        value = {"schema_version": request["schema_version"],
                 "definition_snapshot": request["definition_snapshot"],
                 "execution_id": request["execution_id"], "task_id": request["task_id"],
                 "action": request["action"], "outcome": "UNRESOLVED",
                 "observations": {"error_type": type(error).__name__,
                                  "configuration_error": message or "Rancher service action failed"}}
        atomic_json(sys.argv[2], value)
        raise SystemExit(1)
    atomic_json(sys.argv[2], value)


if __name__ == "__main__":
    main()

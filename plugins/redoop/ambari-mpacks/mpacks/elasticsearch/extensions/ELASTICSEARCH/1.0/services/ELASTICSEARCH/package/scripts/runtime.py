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
import hashlib
import ipaddress
import json
import os
import pwd
import re
import shutil
import ssl
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from managed_runtime import (directory, host_value, no_links, owned_file, path_value,
                             port_value, reload_units, result)
from observations import atomic_json, unit_observation, validate_request
from verified_archive import digest_file, verify_install
from elasticsearch_archive import install_archive

VERSION = "8.19.5"
SHA512 = "221ced5de9c8dc872db088d6dfeed47773e7bd071cbf8ec19a24de85094ac3395379c7285a1eaca6d4ff96e51e88199a34f43836e57c0a81f0b601734b6008c1"
URL = "https://artifacts.elastic.co/downloads/elasticsearch/elasticsearch-8.19.5-linux-x86_64.tar.gz"
REQUIRED = ["bin/elasticsearch", "bin/elasticsearch-keystore", "config/jvm.options",
            "config/log4j2.properties", "jdk/bin/java", "lib/elasticsearch-8.19.5.jar",
            "LICENSE.txt", "NOTICE.txt"]
HOME = Path("/opt/ambari-mpacks/elasticsearch") / VERSION
CONF = Path("/etc/elasticsearch/ambari")
DATA = Path("/var/lib/elasticsearch/ambari")
LOGS = Path("/var/log/elasticsearch/ambari")
UNIT = "ambari-elasticsearch.service"
SERVICE_USER = "elasticsearch"
MANAGED_FILES = ("elasticsearch.yml", "jvm.options.d/99-ambari.options", "log4j2.properties")
MIN_MULTI_NODE_HOSTS = 3
MAX_HOSTS = 64
BOOTSTRAP_OPTIONS = CONF / "bootstrap.options"
LAUNCHER = CONF / "elasticsearch-launcher.sh"
CA_CERT = CONF / "ca.crt"
TRANSPORT_KEY = CONF / "transport.key"
TRANSPORT_CERT = CONF / "transport.crt"
HTTP_TRUST = CONF / "http-trust.crt"
MANAGED_ROLES = ["master", "data", "ingest"]


class CheckFailure(Exception):
    def __init__(self, observation):
        self.observation = observation


def _host_list(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("An explicit Elasticsearch hostname list is required")
    parts = [part.strip() for part in value.split(",")]
    if not parts or any(not part for part in parts) or len(parts) > MAX_HOSTS:
        raise ValueError("Invalid Elasticsearch hostname list")
    hosts = []
    for part in parts:
        host = host_value(part)
        if host in hosts:
            raise ValueError("Duplicate Elasticsearch node host")
        hosts.append(host)
    hosts.sort()
    if len(hosts) == 2:
        raise ValueError("Elasticsearch multi-node deployment requires at least three ELASTICSEARCH_NODE hosts")
    return tuple(hosts)


def _pem(value, label):
    if not isinstance(value, str) or len(value) > 1024 * 1024:
        raise ValueError("Invalid Elasticsearch " + label + " PEM content")
    value = value.strip()
    if label == "private key":
        if ("PRIVATE KEY" not in value or "CERTIFICATE" in value
                or not re.search(r"-----END (RSA |EC |)PRIVATE KEY-----", value)):
            raise ValueError("Invalid Elasticsearch " + label + " PEM content")
    elif ("BEGIN CERTIFICATE" not in value or "PRIVATE KEY" in value
          or "-----END CERTIFICATE-----" not in value):
        raise ValueError("Invalid Elasticsearch " + label + " PEM content")
    return value + "\n"


def _decode_bundle(value):
    if value is None or value == "":
        return None
    if not isinstance(value, str) or len(value) > 4 * 1024 * 1024:
        raise ValueError("Invalid Elasticsearch TLS bundle")
    try:
        decoded = base64.b64decode(value, validate=True).decode("utf-8")
        bundle = json.loads(decoded)
    except (ValueError, UnicodeDecodeError):
        raise ValueError("Elasticsearch TLS bundle is not valid base64 JSON")
    if (not isinstance(bundle, dict) or type(bundle.get("schema_version")) is not int
            or bundle["schema_version"] != 1 or not isinstance(bundle.get("nodes"), dict)
            or not bundle["nodes"] or len(bundle["nodes"]) > MAX_HOSTS):
        raise ValueError("Unsupported Elasticsearch TLS bundle")
    if set(bundle) - {"schema_version", "ca_certificate", "nodes"}:
        raise ValueError("Unsupported Elasticsearch TLS bundle member")
    bundle["ca_certificate"] = _pem(bundle.get("ca_certificate"), "CA certificate")
    for host, entry in bundle["nodes"].items():
        host_value(host)
        if not isinstance(entry, dict) or set(entry) - {
                "certificate", "key", "http_certificate", "http_key"}:
            raise ValueError("Invalid Elasticsearch TLS bundle node entry")
        entry["certificate"] = _pem(entry.get("certificate"), "node certificate")
        entry["key"] = _pem(entry.get("key"), "private key")
        if ("http_certificate" in entry) != ("http_key" in entry):
            raise ValueError("Elasticsearch HTTP certificate and key must be provided together")
        if "http_certificate" in entry:
            entry["http_certificate"] = _pem(entry["http_certificate"], "HTTP certificate")
            entry["http_key"] = _pem(entry["http_key"], "private key")
    return bundle


def settings(parameters):
    role = parameters["component"]
    if role not in {"node", "check"}:
        raise ValueError("Unknown Elasticsearch component")
    hosts = _host_list(parameters["node_host"])
    local = host_value(parameters["hostname"])
    if local not in hosts:
        raise ValueError("Elasticsearch placement differs from the assigned hosts")
    http, transport = port_value(parameters["http_port"]), port_value(parameters["transport_port"])
    if http == transport:
        raise ValueError("Elasticsearch HTTP and transport ports must differ")
    cluster = parameters["cluster_name"]
    if not isinstance(cluster, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,62}", cluster):
        raise ValueError("Invalid Elasticsearch cluster identity")
    storage = path_value(parameters["data_directory"], ("/var/lib/elasticsearch/",))
    heap = parameters["heap_size"]
    if not isinstance(heap, str) or not re.fullmatch(r"[1-9][0-9]*[gG]", heap):
        raise ValueError("Invalid Elasticsearch heap size")
    password = parameters["admin_password"]
    if not isinstance(password, str) or not 12 <= len(password) <= 1024 or any(
            character in password for character in "\x00\r\n"):
        raise ValueError("An explicit Elasticsearch administrator password is required")
    mode = "single" if len(hosts) == 1 else "multi"
    bundle = _decode_bundle(parameters.get("tls_bundle"))
    if mode == "multi" and bundle is None:
        raise ValueError("Multi-node Elasticsearch requires an explicit TLS bundle with a shared CA")
    if bundle is not None and any(host not in bundle["nodes"] for host in hosts):
        raise ValueError("Elasticsearch TLS bundle does not cover every assigned node")
    bootstrap = parameters.get("bootstrap_host") or ""
    if not isinstance(bootstrap, str) or not bootstrap.strip():
        bootstrap = hosts[0]
    bootstrap = host_value(bootstrap.strip())
    if bootstrap not in hosts:
        raise ValueError("Elasticsearch bootstrap host is not an assigned node")
    return {"role": role, "host": local, "hosts": hosts, "node_count": len(hosts),
            "mode": mode, "bootstrap_host": bootstrap, "http": http, "transport": transport,
            "cluster": cluster, "storage": storage, "heap": heap.upper(),
            "password": password, "tls_bundle": bundle}


def installed():
    return verify_install(HOME, "elasticsearch", VERSION, SHA512, REQUIRED)


def _run(command, timeout=120, environment=None, input_value=None):
    process = subprocess.run(command, input=input_value, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, timeout=timeout, env=environment, check=False)
    if process.returncode:
        raise RuntimeError("Elasticsearch setup command failed")


def installed_version():
    installed()
    executable = HOME / "bin" / "elasticsearch"
    no_links(executable)
    configuration = CONF if CONF.is_dir() else HOME / "config"
    environment = dict(os.environ, ES_JAVA_HOME=str(HOME / "jdk"), ES_PATH_CONF=str(configuration),
                       ES_TMPDIR=str(DATA / "tmp"))
    completed = subprocess.run(["/usr/sbin/runuser", "-m", "-u", SERVICE_USER, "--",
                                str(executable), "--version"],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180,
                               check=False, universal_newlines=True, env=environment)
    text = completed.stdout or ""
    if completed.returncode != 0 or ("Version: " + VERSION) not in text:
        raise ValueError("Elasticsearch binary does not report the pinned version " + VERSION)
    match = re.search(r"Version: " + re.escape(VERSION) + r", Build: ([^,\s]+)", text)
    return {"version": VERSION, "build": match.group(1) if match else None}


def certificate_identity(host):
    key, cert, marker = CONF / "node.key", CONF / "node.crt", CONF / "certificate.json"
    for path in (key, cert, marker):
        no_links(path)
    if not all(path.is_file() for path in (key, cert, marker)):
        raise ValueError("Elasticsearch TLS identity is missing")
    try:
        receipt = json.loads(marker.read_text())
    except ValueError:
        raise ValueError("Elasticsearch TLS identity receipt is invalid")
    expected = {"schema_version": 1, "hostname": host,
                "certificate_sha256": digest_file(cert, "sha256")}
    if receipt != expected:
        raise ValueError("Elasticsearch TLS identity differs from the assigned host")
    return expected["certificate_sha256"]


def certificate(host):
    key, cert, marker = CONF / "node.key", CONF / "node.crt", CONF / "certificate.json"
    for path in (key, cert, marker):
        no_links(path)
    if any(path.exists() for path in (key, cert, marker)):
        return certificate_identity(host)
    try:
        ipaddress.ip_address(host)
        subject = "IP:" + host
    except ValueError:
        subject = "DNS:" + host
    with tempfile.TemporaryDirectory(prefix=".certificate-", dir=str(CONF)) as work:
        temporary_key, temporary_cert = Path(work) / "node.key", Path(work) / "node.crt"
        config = Path(work) / "openssl.cnf"
        config.write_text("[req]\nprompt=no\ndistinguished_name=identity\nx509_extensions=node_extensions\n"
                          "[identity]\nCN=" + host + "\n[node_extensions]\nsubjectAltName=" + subject + "\n"
                          "basicConstraints=critical,CA:TRUE\nkeyUsage=critical,digitalSignature,keyEncipherment,keyCertSign\n"
                          "extendedKeyUsage=serverAuth,clientAuth\n")
        _run(["/usr/bin/openssl", "req", "-x509", "-nodes", "-sha256", "-days", "3650",
              "-config", str(config), "-newkey", "rsa:3072", "-keyout", str(temporary_key),
              "-out", str(temporary_cert)])
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_cert_chain(str(temporary_cert), str(temporary_key))
        account = pwd.getpwnam(SERVICE_USER)
        for source, destination, mode in ((temporary_key, key, 0o600),
                                          (temporary_cert, cert, 0o640)):
            source.chmod(mode)
            os.chown(str(source), account.pw_uid, account.pw_gid)
            os.replace(str(source), str(destination))
    fingerprint = digest_file(cert, "sha256")
    atomic_json(marker, {"schema_version": 1, "hostname": host,
                         "certificate_sha256": fingerprint})
    return fingerprint


def _pem_digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _bundle_http(entry):
    return (entry.get("http_certificate", entry["certificate"]),
            entry.get("http_key", entry["key"]))


def _bundle_identity(bundle, host):
    entry = bundle["nodes"][host]
    http_certificate, _http_key = _bundle_http(entry)
    return {"mode": "bundle",
            "certificate_sha256": _pem_digest(http_certificate),
            "transport_certificate_sha256": _pem_digest(entry["certificate"]),
            "ca_certificate_sha256": _pem_digest(bundle["ca_certificate"]),
            "bundle_sha256": hashlib.sha256(
                json.dumps(bundle, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()}


def _certificate_hosts(certificate_file):
    try:
        decoded = ssl._ssl._test_decode_cert(certificate_file)
    except (AttributeError, ValueError):
        return set()
    result = set()
    for kind, value in decoded.get("subjectAltName", ()):
        if kind == "DNS":
            result.add(("DNS", value))
        elif kind == "IP Address":
            result.add(("IP", value))
    return result


def _certificate_matches_host(certificate_file, host):
    matches = _certificate_hosts(certificate_file)
    if ("DNS", host) in matches:
        return True
    try:
        return ("IP", str(ipaddress.ip_address(host))) in matches
    except ValueError:
        return False


def _validate_bundle_certificates(bundle, hosts):
    with tempfile.TemporaryDirectory(prefix=".tls-bundle-") as work:
        root = Path(work)

        def materialize(name, content):
            path = root / name
            path.write_text(content)
            path.chmod(0o600)
            return str(path)

        ca_file = materialize("ca.crt", bundle["ca_certificate"])
        for host in hosts:
            entry = bundle["nodes"][host]
            certificate_file = materialize(host + ".crt", entry["certificate"])
            key_file = materialize(host + ".key", entry["key"])
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(certificate_file, key_file)
            _run(["/usr/bin/openssl", "verify", "-CAfile", ca_file, certificate_file])
            if not _certificate_matches_host(certificate_file, host):
                raise ValueError("Elasticsearch node certificate does not match its host")
            if "http_certificate" in entry:
                http_file = materialize(host + ".http.crt", entry["http_certificate"])
                http_key = materialize(host + ".http.key", entry["http_key"])
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                context.load_cert_chain(http_file, http_key)
                if not _certificate_matches_host(http_file, host):
                    raise ValueError("Elasticsearch HTTP certificate does not match its host")


def _http_trust(bundle, hosts):
    values = [bundle["ca_certificate"]]
    seen = set(values)
    for host in hosts:
        entry = bundle["nodes"][host]
        http_certificate, _http_key = _bundle_http(entry)
        if http_certificate not in seen:
            seen.add(http_certificate)
            values.append(http_certificate)
    return "".join(value if value.endswith("\n") else value + "\n" for value in values)


def prepare_tls(s):
    host, hosts, bundle = s["host"], s["hosts"], s["tls_bundle"]
    if bundle is None:
        if s["mode"] != "single":
            raise ValueError("Multi-node Elasticsearch requires an explicit TLS bundle with a shared CA")
        fingerprint = certificate(host)
        owned_file(HTTP_TRUST, (CONF / "node.crt").read_text(), "root", 0o644)
        return {"mode": "legacy", "certificate_sha256": fingerprint}
    _validate_bundle_certificates(bundle, hosts)
    identity = _bundle_identity(bundle, host)
    entry = bundle["nodes"][host]
    certificate_text, key_text, http_certificate, http_key = (
        entry["certificate"], entry["key"], *_bundle_http(entry))
    marker = CONF / "certificate.json"
    no_links(marker)
    recorded = None
    if marker.exists():
        try:
            recorded = json.loads(marker.read_text())
        except ValueError:
            recorded = None
    expected = dict(identity, schema_version=2, hostname=host)
    current = None
    if recorded == expected:
        try:
            if (digest_file(CA_CERT, "sha256") == identity["ca_certificate_sha256"]
                    and digest_file(TRANSPORT_CERT, "sha256") == identity["transport_certificate_sha256"]
                    and digest_file(CONF / "node.crt", "sha256") == identity["certificate_sha256"]
                    and HTTP_TRUST.is_file()):
                current = True
        except (OSError, ValueError):
            current = None
    if current is not True:
        for path, content, mode in (
                (CA_CERT, bundle["ca_certificate"], 0o644),
                (TRANSPORT_KEY, key_text, 0o600), (TRANSPORT_CERT, certificate_text, 0o640),
                (CONF / "node.key", http_key, 0o600), (CONF / "node.crt", http_certificate, 0o640),
                (HTTP_TRUST, _http_trust(bundle, hosts), 0o644)):
            owned_file(path, content, SERVICE_USER, mode)
        atomic_json(marker, expected)
    return identity


def tls_identity(s):
    bundle = s["tls_bundle"]
    if bundle is None:
        if s["mode"] != "single":
            raise ValueError("Multi-node Elasticsearch requires an explicit TLS bundle with a shared CA")
        return {"mode": "legacy", "certificate_sha256": certificate_identity(s["host"])}
    identity = _bundle_identity(bundle, s["host"])
    marker = CONF / "certificate.json"
    no_links(marker)
    try:
        recorded = json.loads(marker.read_text())
    except (OSError, ValueError):
        raise ValueError("Elasticsearch TLS identity receipt is missing or invalid")
    if recorded != dict(identity, schema_version=2, hostname=s["host"]):
        raise ValueError("Elasticsearch TLS identity differs from the assigned host and bundle")
    for path, key in ((CA_CERT, "ca_certificate_sha256"),
                      (TRANSPORT_CERT, "transport_certificate_sha256"),
                      (CONF / "node.crt", "certificate_sha256")):
        no_links(path)
        if not path.is_file() or digest_file(path, "sha256") != identity[key]:
            raise ValueError("Elasticsearch TLS material differs from its recorded identity")
    if not HTTP_TRUST.is_file():
        raise ValueError("Elasticsearch HTTP trust file is missing")
    return identity


def configure_keystore(password):
    marker = CONF / "bootstrap.json"
    path = CONF / "elasticsearch.keystore"
    no_links(marker)
    no_links(path)
    identity = {"schema_version": 1, "password_sha256": hashlib.sha256(password.encode()).hexdigest()}
    if marker.exists():
        try:
            recorded = json.loads(marker.read_text())
        except ValueError:
            raise ValueError("Elasticsearch bootstrap credential receipt is invalid")
        if recorded != identity or not path.is_file():
            raise ValueError("Elasticsearch bootstrap credential differs")
        return
    if path.exists():
        raise ValueError("Unowned Elasticsearch keystore exists")
    environment = dict(os.environ, ES_PATH_CONF=str(CONF), ES_JAVA_HOME=str(HOME / "jdk"))
    command = ["/usr/sbin/runuser", "-m", "-u", SERVICE_USER, "--",
               str(HOME / "bin/elasticsearch-keystore")]
    _run(command + ["create"], environment=environment)
    _run(command + ["add", "-x", "bootstrap.password"], environment=environment,
         input_value=(password + "\n").encode())
    if not path.is_file():
        raise RuntimeError("Elasticsearch keystore was not created")
    atomic_json(marker, identity)


def configuration_files(parameters, tls):
    from native_config import ConfigurationError, content, jvm_options, properties, yaml_properties
    s = settings(parameters)
    host, hosts, http, transport, cluster = s["host"], s["hosts"], s["http"], s["transport"], s["cluster"]
    storage, heap, mode, bundled = s["storage"], s["heap"], s["mode"], s["tls_bundle"] is not None
    if isinstance(tls, str):
        tls = {"mode": "legacy", "certificate_sha256": tls}
    if not isinstance(tls, dict) or tls.get("mode") not in {"legacy", "bundle"}:
        raise ValueError("Invalid Elasticsearch TLS identity")
    if tls["mode"] == "bundle" and tls.get("transport_certificate_sha256") is None:
        raise ValueError("Incomplete Elasticsearch TLS identity")
    if mode == "multi" and tls["mode"] != "bundle":
        raise ValueError("Multi-node Elasticsearch requires an explicit TLS bundle with a shared CA")
    lines = ["cluster.name: " + cluster, "node.name: " + host,
             "network.host: " + host, "http.port: " + str(http),
             "transport.port: " + str(transport),
             "path.data: " + str(storage), "path.logs: " + str(LOGS),
             "xpack.security.enabled: true", "xpack.security.autoconfiguration.enabled: false",
             "xpack.security.enrollment.enabled: false", "xpack.security.http.ssl.enabled: true",
             "xpack.security.http.ssl.key: " + str(CONF / "node.key"),
             "xpack.security.http.ssl.certificate: " + str(CONF / "node.crt")]
    if mode == "single":
        lines.append("discovery.type: single-node")
    else:
        seeds = [item if transport == 9300 else item + ":" + str(transport) for item in hosts]
        lines.append("discovery.seed_hosts: " + json.dumps(seeds))
        lines.append("node.roles: " + json.dumps(MANAGED_ROLES))
    if bundled:
        lines.extend([
            "xpack.security.http.ssl.certificate_authorities: [" + str(CA_CERT) + "]",
            "xpack.security.transport.ssl.enabled: true",
            "xpack.security.transport.ssl.verification_mode: full",
            "xpack.security.transport.ssl.client_authentication: required",
            "xpack.security.transport.ssl.key: " + str(TRANSPORT_KEY),
            "xpack.security.transport.ssl.certificate: " + str(TRANSPORT_CERT),
            "xpack.security.transport.ssl.certificate_authorities: [" + str(CA_CERT) + "]"])
    else:
        lines.extend([
            "xpack.security.http.ssl.certificate_authorities: [" + str(CONF / "node.crt") + "]",
            "xpack.security.transport.ssl.enabled: true",
            "xpack.security.transport.ssl.verification_mode: certificate",
            "xpack.security.transport.ssl.key: " + str(CONF / "node.key"),
            "xpack.security.transport.ssl.certificate: " + str(CONF / "node.crt"),
            "xpack.security.transport.ssl.certificate_authorities: [" + str(CONF / "node.crt") + "]"])
    managed = dict(line.split(": ", 1) for line in lines)
    for key in ("xpack.security.http.ssl.certificate_authorities",
                "xpack.security.transport.ssl.certificate_authorities"):
        managed[key] = json.dumps([str(CA_CERT if bundled else CONF / "node.crt")])
    if mode != "single":
        managed["discovery.seed_hosts"] = json.dumps(
            [item if transport == 9300 else item + ":" + str(transport) for item in hosts])
        managed["node.roles"] = json.dumps(MANAGED_ROLES)
    values = properties(parameters, "elasticsearch-settings", managed,
                        reserved=("xpack.security.", "discovery.", "cluster.initial_master_nodes",
                                  "node.roles"))
    options = jvm_options(parameters, "elasticsearch-jvm", "# Additional JVM options, one per line.\n")
    logging = content(parameters, "elasticsearch-log4j2", None)
    if logging is None:
        logging = (HOME / "config/log4j2.properties").read_text()
    if not logging.strip():
        raise ConfigurationError("log4j2.properties content must not be empty")
    files = {
        "elasticsearch.yml": yaml_properties(values),
        "jvm.options.d/99-ambari.options": "\n".join(options) + "\n",
        "log4j2.properties": logging,
    }
    for name, text in files.items():
        if re.search(r"\{\{[^}\r\n]+\}\}", text):
            raise ConfigurationError("Unresolved configuration placeholder in " + name)
    identity = {"schema_version": 1, "cluster": cluster, "node": host, "hosts": list(hosts),
                "mode": mode, "bootstrap_host": s["bootstrap_host"],
                "http_port": http, "transport_port": transport,
                "data_directory": str(storage), "log_directory": str(LOGS), "heap_size": heap}
    identity["tls_mode"] = tls["mode"]
    identity.update({key: value for key, value in tls.items() if key != "mode"})
    return files, identity


def configuration_digest(files, identity):
    if set(files) != set(MANAGED_FILES):
        raise ValueError("Incomplete Elasticsearch managed configuration")
    digest = hashlib.sha256()
    for name in sorted(files):
        digest.update(name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(files[name].encode("utf-8"))
        digest.update(b"\0")
    digest.update(json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    return digest.hexdigest()


def _receipt():
    path = CONF / "configuration.json"
    no_links(path)
    try:
        value = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if (not isinstance(value, dict) or type(value.get("schema_version")) is not int
            or value["schema_version"] != 1
            or not isinstance(value.get("configuration_sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", value["configuration_sha256"])
            or not isinstance(value.get("identity"), dict)):
        return None
    return value


def _read_receipt(host):
    receipt = _receipt()
    if receipt is None:
        raise CheckFailure({"stage": "configuration", "host": host,
                            "configuration_error": "Elasticsearch configuration receipt is missing or invalid"})
    return receipt


def _read_applied():
    path = CONF / "applied.json"
    no_links(path)
    try:
        value = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if (not isinstance(value, dict) or type(value.get("schema_version")) is not int
            or value["schema_version"] != 1
            or not isinstance(value.get("configuration_sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", value["configuration_sha256"])):
        return None
    return value


def _disk_files():
    files = {}
    for name in MANAGED_FILES:
        path = CONF / name
        no_links(path)
        files[name] = path.read_text(encoding="utf-8")
    return files


def _disk_digest(identity):
    return configuration_digest(_disk_files(), identity)


def write_configuration(parameters, tls):
    files, identity = configuration_files(parameters, tls)
    digest = configuration_digest(files, identity)
    for name, text in files.items():
        target = CONF / name
        if target.parent != CONF:
            directory(target.parent, SERVICE_USER)
        owned_file(target, text, SERVICE_USER)
    atomic_json(CONF / "configuration.json",
                {"schema_version": 1, "configuration_sha256": digest, "identity": identity})
    return digest


def configuration_applied():
    receipt = _receipt()
    if receipt is None:
        return False
    try:
        if _disk_digest(receipt["identity"]) != receipt["configuration_sha256"]:
            return False
    except Exception:
        return False
    applied = _read_applied()
    return applied is not None and applied["configuration_sha256"] == receipt["configuration_sha256"]


def mark_configuration_applied(host):
    receipt = _read_receipt(host)
    if _disk_digest(receipt["identity"]) != receipt["configuration_sha256"]:
        raise CheckFailure({"stage": "configuration", "host": host,
                            "configuration_error": "Elasticsearch configuration files differ from the verified receipt"})
    atomic_json(CONF / "applied.json", {"schema_version": 1,
                                        "configuration_sha256": receipt["configuration_sha256"]})
    return receipt["configuration_sha256"]


def verify_configured_files(parameters):
    s = settings(parameters)
    host = s["host"]
    receipt = _read_receipt(host)
    try:
        tls = tls_identity(s)
    except Exception as error:
        raise CheckFailure({"stage": "certificate", "host": host, "error_type": type(error).__name__,
                            "configuration_error": "Elasticsearch TLS identity is missing or differs from the assigned host"})
    try:
        files, identity = configuration_files(parameters, tls)
    except Exception as error:
        raise CheckFailure({"stage": "configuration", "host": host, "error_type": type(error).__name__,
                            "configuration_error": str(error)[:512] or "Invalid Elasticsearch configuration"})
    expected = configuration_digest(files, identity)
    if receipt["identity"] != identity or receipt["configuration_sha256"] != expected:
        raise CheckFailure({"stage": "configuration", "host": host,
                            "configuration_error": "Elasticsearch has saved configuration that has not been applied; restart the service"})
    if _disk_digest(receipt["identity"]) != expected:
        raise CheckFailure({"stage": "configuration", "host": host,
                            "configuration_error": "Elasticsearch configuration files differ from the verified receipt"})
    return receipt


def verify_configuration(parameters):
    s = settings(parameters)
    host, http = s["host"], s["http"]
    receipt = verify_configured_files(parameters)
    applied = _read_applied()
    if applied is None or applied["configuration_sha256"] != receipt["configuration_sha256"]:
        raise CheckFailure({"stage": "configuration", "host": host, "port": http,
                            "configuration_error": "Elasticsearch has not loaded the saved configuration; restart the service"})
    return receipt["configuration_sha256"]


def preflight(storage):
    maximum = Path("/proc/sys/vm/max_map_count")
    if not maximum.is_file() or int(maximum.read_text().strip()) < 262144:
        raise ValueError("Elasticsearch requires vm.max_map_count >= 262144")
    free = shutil.disk_usage(str(storage)).free
    if free < 1024 ** 3:
        raise ValueError("Elasticsearch requires at least 1 GiB free on the data filesystem")
    return {"max_map_count": int(maximum.read_text().strip()), "free_bytes": free}


def _data_bootstrapped(storage):
    return (Path(storage) / "_state").is_dir() or (Path(storage) / "nodes").is_dir()


def _launcher_content():
    options = str(BOOTSTRAP_OPTIONS)
    executable = str(HOME / "bin" / "elasticsearch")
    for value in (options, executable):
        if not re.fullmatch(r"/[A-Za-z0-9_./-]+", value):
            raise ValueError("Invalid Elasticsearch launcher path")
    return ("#!/bin/sh\nset --\n"
            'if [ -f "' + options + '" ]; then\n'
            '  while IFS= read -r line; do\n'
            '    [ -n "$line" ] && set -- "$@" "$line"\n'
            '  done < "' + options + '"\n'
            "fi\n"
            'exec "' + executable + '" "$@"\n')


def _prepare_bootstrap_options(s):
    if (s["mode"] == "multi" and s["host"] == s["bootstrap_host"]
            and not _data_bootstrapped(s["storage"])):
        return "-Ecluster.initial_master_nodes=" + s["bootstrap_host"] + "\n"
    return None


def _clear_bootstrap_options(storage):
    if BOOTSTRAP_OPTIONS.exists() and _data_bootstrapped(storage):
        no_links(BOOTSTRAP_OPTIONS)
        BOOTSTRAP_OPTIONS.unlink()


def service_unit(heap):
    lines = ["[Unit]", "Description=Ambari managed Elasticsearch " + VERSION + " node",
             "After=network-online.target", "Wants=network-online.target",
             "[Service]", "Type=simple", "User=" + SERVICE_USER, "Group=" + SERVICE_USER,
             "WorkingDirectory=" + str(DATA)]
    environment = {"ES_PATH_CONF": str(CONF), "ES_JAVA_HOME": str(HOME / "jdk"),
                   "ES_TMPDIR": str(DATA / "tmp"),
                   "ES_JAVA_OPTS": "-Xms" + heap + " -Xmx" + heap}
    for key, value in sorted(environment.items()):
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*", key) or any(c in str(value) for c in '\r\n\x00"\\%'):
            raise ValueError("Invalid systemd environment")
        lines.append('Environment="' + key + '=' + str(value) + '"')
    launcher = str(LAUNCHER)
    if not re.fullmatch(r"/[A-Za-z0-9_./-]+", launcher):
        raise ValueError("Invalid service command")
    owned_file(LAUNCHER, _launcher_content(), "root", 0o755)
    lines.extend(["ExecStart=/bin/sh " + launcher, "Restart=no", "TimeoutStopSec=120",
                  "KillMode=control-group", "SuccessExitStatus=143",
                  "LimitNOFILE=65535", "LimitNPROC=4096", "LimitMEMLOCK=infinity",
                  "LimitFSIZE=infinity", "UMask=0027", ""])
    target = Path("/etc/systemd/system") / UNIT
    no_links(target)
    owned_file(target, "\n".join(lines))


def configure(parameters):
    s = settings(parameters)
    host, storage, heap, password = s["host"], s["storage"], s["heap"], s["password"]
    if s["role"] != "node":
        raise ValueError("A service check cannot configure Elasticsearch")
    installed()
    for path in (CONF, DATA, LOGS, storage, DATA / "tmp"):
        directory(path, SERVICE_USER)
    for source in (HOME / "config").iterdir():
        if source.name in {"elasticsearch.yml", "elasticsearch.keystore"} or source.is_dir():
            continue
        if source.is_symlink() or not source.is_file():
            raise ValueError("Unexpected Elasticsearch configuration member")
        owned_file(CONF / source.name, source.read_text(), SERVICE_USER)
    tls = prepare_tls(s)
    digest = write_configuration(parameters, tls)
    configure_keystore(password)
    limits = preflight(storage)
    service_unit(heap)
    options = _prepare_bootstrap_options(s)
    if options is not None:
        owned_file(BOOTSTRAP_OPTIONS, options, SERVICE_USER, 0o640)
    elif BOOTSTRAP_OPTIONS.exists():
        no_links(BOOTSTRAP_OPTIONS)
        BOOTSTRAP_OPTIONS.unlink()
    reload_units()
    return {"cluster": s["cluster"], "node": host, "hosts": list(s["hosts"]),
            "mode": s["mode"], "bootstrap_host": s["bootstrap_host"],
            "http_port": s["http"], "transport_port": s["transport"],
            "tls_mode": tls["mode"], "certificate_sha256": tls["certificate_sha256"],
            "configuration_sha256": digest,
            "vm_max_map_count": limits["max_map_count"], "free_bytes": limits["free_bytes"]}


def api(host, port, password, path, method="GET", body=None):
    base = "https://" + host + ":" + str(port)
    context = ssl.create_default_context(cafile=str(HTTP_TRUST))
    secret = base64.b64encode(("elastic:" + password).encode()).decode()
    headers = {"Authorization": "Basic " + secret, "Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect(),
                                         urllib.request.HTTPSHandler(context=context))
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    with opener.open(request, timeout=15) as response:
        payload = response.read(1024 * 1024 + 1)
        if response.status not in {200, 201} or len(payload) > 1024 * 1024:
            raise ValueError("Invalid bounded Elasticsearch API response")
    value = json.loads(payload)
    if not isinstance(value, dict):
        raise ValueError("Missing Elasticsearch API object")
    return value


def authenticate(host, port, password):
    value = api(host, port, password, "/_security/_authenticate")
    if value.get("username") != "elastic" or not isinstance(value.get("roles"), list) or "superuser" not in value["roles"]:
        raise ValueError("Elasticsearch administrator identity differs")
    return {"username": "elastic", "role": "superuser"}


def bootstrap(parameters):
    s = settings(parameters)
    host, http, cluster, storage, password = s["host"], s["http"], s["cluster"], s["storage"], s["password"]
    marker = DATA / "administrator.json"
    no_links(marker)
    identity = {"schema_version": 1, "cluster": cluster,
                "password_sha256": hashlib.sha256(password.encode()).hexdigest()}
    if marker.exists():
        try:
            recorded = json.loads(marker.read_text())
        except ValueError:
            raise ValueError("Elasticsearch administrator credential receipt is invalid")
        if recorded != identity:
            raise ValueError("Elasticsearch administrator credential differs from its retained identity")
    deadline = time.monotonic() + 300
    while True:
        try:
            authenticate(host, http, password)
            break
        except (OSError, ValueError):
            if time.monotonic() >= deadline:
                raise RuntimeError("Elasticsearch authentication did not become ready")
            time.sleep(3)
    if not marker.exists():
        if host == s["bootstrap_host"]:
            value = api(host, http, password, "/_security/user/elastic/_password", "POST",
                        {"password": password})
            if value:
                raise ValueError("Unexpected Elasticsearch password update response")
            authenticate(host, http, password)
        atomic_json(marker, identity)
    _clear_bootstrap_options(storage)
    return {"administrator": "elastic", "cluster": cluster, "hosts": list(s["hosts"]),
            "mode": s["mode"], "bootstrap_host": s["bootstrap_host"]}


def check(request):
    parameters = request["parameters"]
    s = settings(parameters)
    host, hosts, http, cluster = s["host"], s["hosts"], s["http"], s["cluster"]
    password, mode = s["password"], s["mode"]
    digest = verify_configuration(parameters)
    expected = len(hosts)

    def call(target, path, method="GET", body=None, stage="identity"):
        try:
            return api(target, http, password, path, method, body)
        except Exception as error:
            raise CheckFailure({"stage": stage, "host": target, "port": http,
                                "error_type": type(error).__name__,
                                "configuration_error": "Elasticsearch HTTPS endpoint %s:%d failed at stage %s"
                                                       % (target, http, stage)})

    uuids, node_ids, roles = {}, {}, {}
    for target in hosts:
        root = call(target, "/", stage="identity")
        if (root.get("cluster_name") != cluster or root.get("name") != target
                or not isinstance(root.get("cluster_uuid"), str) or not root["cluster_uuid"]
                or not isinstance(root.get("version"), dict)
                or root["version"].get("number") != VERSION):
            raise CheckFailure({"stage": "identity", "host": target, "port": http,
                                "configuration_error": "Elasticsearch cluster, node name, UUID or version identity differs"})
        uuids[target] = root["cluster_uuid"]
        try:
            authenticate(target, http, password)
        except Exception as error:
            raise CheckFailure({"stage": "authentication", "host": target, "port": http,
                                "error_type": type(error).__name__,
                                "configuration_error": "Elasticsearch administrator authentication failed on %s:%d"
                                                       % (target, http)})
        local = call(target, "/_nodes/_local", stage="node")
        reported = local.get("nodes")
        if (not isinstance(reported, dict) or len(reported) != 1
                or not isinstance(local.get("_nodes"), dict)
                or local["_nodes"].get("total") != 1 or local["_nodes"].get("successful") != 1
                or local["_nodes"].get("failed") != 0):
            raise CheckFailure({"stage": "node", "host": target, "port": http,
                                "configuration_error": "Elasticsearch local node report differs"})
        node_id, node = next(iter(reported.items()))
        node_roles = node.get("roles") if isinstance(node, dict) else None
        required = {"master", "data"} if mode == "single" else {"master", "data", "ingest"}
        if (not isinstance(node, dict) or node.get("name") != target
                or node.get("version") != VERSION or not isinstance(node_roles, list)
                or not required.issubset(set(node_roles))):
            raise CheckFailure({"stage": "node", "host": target, "port": http,
                                "configuration_error": "Elasticsearch node name, version or roles differ"})
        node_ids[target], roles[target] = node_id, sorted(node_roles)
    if len(set(uuids.values())) != 1:
        raise CheckFailure({"stage": "cluster_uuid", "host": host, "port": http,
                            "configuration_error": "Elasticsearch nodes do not report one cluster UUID"})
    state = call(host, "/_cluster/state/master_node", stage="master")
    if (state.get("cluster_name") != cluster or state.get("cluster_uuid") != uuids[host]
            or state.get("master_node") not in node_ids.values()):
        raise CheckFailure({"stage": "master", "host": host, "port": http,
                            "configuration_error": "Elasticsearch has no elected master among the assigned nodes"})
    master_host = next(target for target, node_id in node_ids.items()
                       if node_id == state["master_node"])
    report = call(host, "/_nodes", stage="nodes")
    if (not isinstance(report.get("_nodes"), dict)
            or report["_nodes"].get("total") != expected
            or report["_nodes"].get("successful") != expected
            or report["_nodes"].get("failed") != 0
            or not isinstance(report.get("nodes"), dict)
            or {node.get("name") for node in report["nodes"].values()} != set(hosts)
            or any(not isinstance(node, dict) or node.get("version") != VERSION
                   for node in report["nodes"].values())):
        raise CheckFailure({"stage": "nodes", "host": host, "port": http,
                            "configuration_error": "Elasticsearch cluster membership or versions differ"})
    health = call(host, "/_cluster/health", stage="health")
    if (health.get("cluster_name") != cluster or health.get("timed_out") is not False
            or type(health.get("number_of_nodes")) is not int
            or health["number_of_nodes"] != expected
            or type(health.get("number_of_data_nodes")) is not int
            or health["number_of_data_nodes"] != expected):
        raise CheckFailure({"stage": "health", "host": host, "port": http,
                            "configuration_error": "Elasticsearch cluster health identity differs"})
    if (mode == "single" and health.get("status") not in {"green", "yellow"}) or (
            mode == "multi" and (health.get("status") != "green"
                                 or health.get("unassigned_shards") != 0)):
        raise CheckFailure({"stage": "health", "host": host, "port": http,
                            "configuration_error": "Elasticsearch cluster health is not in the expected state"})
    index = "ambari-mpack-" + request["execution_id"].replace("-", "")
    stage, created, cleanup, failure = "create", False, True, None
    writer = host
    reader = next((target for target in hosts if target != host), host) if mode == "multi" else host
    try:
        opened = call(writer, "/" + index, "PUT",
                      {} if mode == "single" else {"settings": {"number_of_replicas": 1}},
                      stage="create")
        if opened.get("acknowledged") is not True or opened.get("index") != index:
            raise ValueError("Elasticsearch index creation identity differs")
        created = True
        if mode == "multi":
            stage = "replica"
            index_health = call(writer, "/_cluster/health/" + index
                                + "?wait_for_status=green&timeout=60s", stage="replica")
            if (index_health.get("status") != "green"
                    or type(index_health.get("active_shards")) is not int
                    or index_health["active_shards"] < 2
                    or index_health.get("unassigned_shards") != 0):
                raise ValueError("Elasticsearch replica shard allocation differs")
        stage = "write"
        document = call(writer, "/" + index + "/_doc/" + request["execution_id"] + "?refresh=wait_for",
                        "PUT", {"execution_id": request["execution_id"]}, stage="write")
        if (document.get("_index") != index or document.get("_id") != request["execution_id"]
                or document.get("result") != "created"):
            raise ValueError("Elasticsearch document write identity differs")
        stage = "read"
        read = call(reader, "/" + index + "/_doc/" + request["execution_id"], stage="read")
        if (read.get("_index") != index or read.get("_id") != request["execution_id"]
                or read.get("found") is not True
                or read.get("_source") != {"execution_id": request["execution_id"]}):
            raise ValueError("Elasticsearch document readback differs")
    except Exception as error:
        failure = error
    finally:
        if created:
            try:
                removed = api(writer, http, password, "/" + index, "DELETE")
                cleanup = removed.get("acknowledged") is True
            except Exception:
                cleanup = False
    if failure is not None or not cleanup:
        observation = {"stage": stage if cleanup else "cleanup", "host": writer, "port": http,
                       "index": index, "cleanup": cleanup, "hosts": list(hosts)}
        if isinstance(failure, CheckFailure):
            observation["cause_stage"] = failure.observation.get("stage")
            if failure.observation.get("error_type"):
                observation["error_type"] = failure.observation["error_type"]
        elif failure is not None:
            observation["error_type"] = type(failure).__name__
        raise CheckFailure(observation)
    return {"host": host, "hosts": list(hosts), "port": http, "cluster": cluster,
            "mode": mode, "status": health["status"], "number_of_nodes": expected,
            "node_count": expected, "cluster_uuid": uuids[host], "master_node": master_host,
            "roles": roles, "reader": reader, "node": host, "version": VERSION,
            "index": index, "document_id": request["execution_id"], "cleanup": True,
            "configuration_sha256": digest}


def execute(request):
    parameters, action = request["parameters"], request["action"]
    state = settings(parameters)
    role, host, http = state["role"], state["host"], state["http"]
    cluster, password = state["cluster"], state["password"]
    if action == "install":
        if role != "node":
            raise ValueError("Only the Elasticsearch node can install the software")
        return {"software": install_archive("elasticsearch", VERSION, parameters.get("binary_url") or URL,
                                            SHA512, "elasticsearch-" + VERSION, REQUIRED,
                                            maximum_archive=1024 ** 3)}
    if action == "version":
        return {"software": installed_version()}
    if action == "configure":
        return {"configuration": configure(parameters)}
    if action == "check":
        return {"index": check(request)}
    if role != "node" or action not in {"start", "stop", "status"}:
        raise ValueError("Unsupported Elasticsearch action")
    if action == "status":
        observed = unit_observation(UNIT, None)
        if observed["active_state"] != "active":
            raise RuntimeError("Elasticsearch node is not active")
        marker = DATA / "administrator.json"
        no_links(marker)
        expected = {"schema_version": 1, "cluster": cluster,
                    "password_sha256": hashlib.sha256(password.encode()).hexdigest()}
        try:
            recorded = json.loads(marker.read_text()) if marker.is_file() else None
        except ValueError:
            recorded = None
        if recorded != expected:
            raise RuntimeError("Elasticsearch administrator initialization is unresolved")
        return {"systemd": observed, "hosts": list(state["hosts"]), "mode": state["mode"]}
    if action == "stop":
        return {"systemd": unit_observation(UNIT, "stop")}
    verify_configured_files(parameters)
    current = unit_observation(UNIT, None)
    if current["active_state"] == "active" and configuration_applied():
        try:
            authenticate(host, http, password)
            return {"systemd": current,
                    "bootstrap": {"administrator": "elastic", "cluster": cluster},
                    "hosts": list(state["hosts"]), "mode": state["mode"],
                    "configuration_applied": True}
        except Exception:
            pass
    if current["active_state"] == "active":
        unit_observation(UNIT, "stop")
    observed = unit_observation(UNIT, "start")
    try:
        boot = bootstrap(parameters)
        digest = mark_configuration_applied(host)
    except CheckFailure:
        raise
    except Exception as error:
        details = {"stage": "start", "host": host, "port": http, "error_type": type(error).__name__,
                   "configuration_error": "Elasticsearch did not become ready after start on %s:%d" % (host, http)}
        try:
            service_state = unit_observation(UNIT, None)
            details["systemd"] = service_state
            if service_state.get("active_state") != "active":
                details["configuration_error"] = "Elasticsearch unit is not active after start; inspect the service journal"
        except Exception:
            pass
        raise CheckFailure(details)
    return {"systemd": observed, "bootstrap": boot,
            "hosts": list(state["hosts"]), "mode": state["mode"],
            "configuration_applied": True, "configuration_sha256": digest}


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
            observation["configuration_error"] = "Elasticsearch operation failed at stage " + str(observation["stage"])
        else:
            observation["configuration_error"] = "Elasticsearch operation failed"
    return observation


def main():
    import sys
    request = validate_request(json.loads(Path(sys.argv[1]).read_text()))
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

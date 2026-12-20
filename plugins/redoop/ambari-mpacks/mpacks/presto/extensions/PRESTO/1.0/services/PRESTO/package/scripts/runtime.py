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
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from managed_runtime import directory, host_value, json_http, main, no_links, owned_file, port_value, reload_units, unit
from observations import unit_observation
from presto_archive import install_archive, required_files, verify_install
from presto_config import DEFAULT_JVM, VERSION, catalogs, jdk_info
from native_config import ConfigurationError, jvm_options, properties, render_properties

REPORTED_VERSION = "0.300-01f660f"
SHA512 = "b440ad7e47875402ff8e6e86b9e0943abd0a0a4e1baf3b7c5631fbeb8f57ec2521ee964417c2230325c1c719454ebcf92c84f77b07f12db79766a52c7c692195"
URL = "https://repo1.maven.org/maven2/com/facebook/presto/presto-server/0.300/presto-server-0.300.tar.gz"
HOME = Path("/opt/ambari-mpacks/presto/0.300")
CONF = Path("/etc/presto/ambari")
DATA = Path("/var/lib/presto")
LOGS = Path("/var/log/presto")
UNIT = "ambari-presto.service"
PLACEHOLDER_NODE_ID = "00000000-0000-4000-8000-000000000000"
NODE_MANAGED = ("node.environment", "node.id", "node.data-dir")


def settings(parameters):
    role = parameters["component"]
    if role not in {"coordinator", "worker", "check"}:
        raise ValueError("Unknown Presto component")
    coordinator = host_value(parameters["coordinator_host"])
    raw_workers = parameters.get("worker_hosts") or ""
    if not isinstance(raw_workers, str):
        raise ValueError("Invalid Presto worker assignment")
    workers = [host_value(item) for item in raw_workers.split(",") if item]
    if len(workers) != len(set(workers)) or coordinator in workers:
        raise ValueError("Presto coordinator and worker assignments overlap")
    hostname = host_value(parameters["hostname"])
    if role == "coordinator" and hostname != coordinator or role == "worker" and hostname not in workers:
        raise ValueError("Presto component placement differs from the assigned hosts")
    port = port_value(parameters["http_port"])
    jdk = jdk_info(parameters.get("java_home"))
    heap = parameters["heap_size"]
    if not isinstance(heap, str) or not re.fullmatch(r"[2-9][0-9]*G", heap):
        raise ValueError("Presto heap must be at least 2G")
    environment = parameters["node_environment"]
    if not isinstance(environment, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_]*", environment):
        raise ValueError("Invalid Presto node environment")
    return role, coordinator, workers, hostname, port, jdk, heap, environment


def installed():
    return verify_install(HOME, "presto", VERSION, SHA512, required_files())


def _role_configuration(parameters, role, coordinator, workers, port, heap, environment):
    if role not in {"coordinator", "worker"}:
        raise ValueError("A service check cannot configure a node")
    managed = {
        "coordinator": "true" if role == "coordinator" else "false",
        "http-server.http.port": port, "discovery.uri": "http://" + coordinator + ":" + str(port)}
    if role == "coordinator":
        # Presto binds EmbeddedDiscoveryConfig only on the coordinator; a
        # worker that receives this key fails startup with an unused property.
        managed["discovery-server.enabled"] = "true"
    options = properties(parameters, "presto-config", managed,
        {"node-scheduler.include-coordinator": "true"} if role == "coordinator" else {},
        reserved=("discovery-server.enabled", "http-server.authentication.", "http-server.https.", "internal-communication."))
    if role == "worker":
        options.pop("node-scheduler.include-coordinator", None)
        if hasattr(options, "source"):
            from content_formats import without_properties
            options.source = without_properties(options.source, {"node-scheduler.include-coordinator"})
    user_jvm = jvm_options(parameters, "presto-jvm", DEFAULT_JVM)
    if any(option.startswith("-Djava.io.tmpdir=") for option in user_jvm):
        raise ConfigurationError("JVM option is managed by the basic settings: presto-jvm/-Djava.io.tmpdir")
    jvm = ["-Xmx" + heap, "-Djava.io.tmpdir=" + str(DATA / "tmp")] + user_jvm
    catalog_files = catalogs(parameters)
    logging = render_properties(properties(parameters, "presto-log",
                                           defaults={"com.facebook.presto": "INFO"}))
    base_node = properties(parameters, "presto-node", defaults={"node.internal-address-source": "IP"})
    for key in NODE_MANAGED:
        if key in base_node:
            raise ConfigurationError("Property is managed by the basic settings: presto-node/" + key)
    files = {
        "config.properties": render_properties(options),
        "jvm.config": "\n".join(jvm) + "\n",
        "log.properties": logging,
        "node.properties": render_properties(base_node),
    }
    for name, value in catalog_files.items():
        files["catalog/" + name] = value
    return files, base_node


def configuration(parameters, role, coordinator, workers, port, heap, environment, node_id):
    if role not in {"coordinator", "worker"}:
        raise ValueError("A service check cannot configure a node")
    coordinator_files, coordinator_node = _role_configuration(
        parameters, "coordinator", coordinator, workers, port, heap, environment)
    worker_files, worker_node = _role_configuration(
        parameters, "worker", coordinator, workers, port, heap, environment)
    # Presto discovery requires every node in a cluster to share the same
    # node.environment, so the applied-configuration digest is cluster-wide and
    # role-independent. The topology is inside the material, so switching a
    # node between coordinator and worker still changes the digest.
    material = {
        "service": "presto",
        "software_version": VERSION,
        "schema_version": 1,
        "coordinator": coordinator,
        "workers": sorted(workers),
        "http_port": port,
        "environment": environment,
        "java_home": parameters.get("java_home") or "",
        "heap_size": heap,
        "files": {"coordinator": coordinator_files, "worker": worker_files},
    }
    encoded = json.dumps(material, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    applied_environment = environment + "_" + digest[:16]
    role_files, base_node = ((coordinator_files, coordinator_node) if role == "coordinator"
                             else (worker_files, worker_node))
    final_node = dict(base_node)
    final_node.update({
        "node.environment": applied_environment,
        "node.id": node_id,
        "node.data-dir": str(DATA),
    })
    files = dict(role_files)
    files["node.properties"] = render_properties(final_node)
    return files, digest, applied_environment


def configure(parameters):
    role, coordinator, workers, hostname, port, jdk, heap, environment = settings(parameters)
    # Validate every native document and generated file before touching managed paths.
    configuration(parameters, role, coordinator, workers, port, heap, environment, PLACEHOLDER_NODE_ID)
    installed()
    for path in (CONF, CONF / "catalog", DATA, DATA / "tmp", LOGS):
        directory(path, "presto")
    identity = DATA / "node-id"
    no_links(identity)
    if not identity.exists():
        owned_file(identity, str(uuid.uuid4()) + "\n", "presto", 0o600)
    node_id = identity.read_text().strip()
    if str(uuid.UUID(node_id)) != node_id:
        raise ConfigurationError("Retained Presto node identity is invalid")
    files, digest, applied_environment = configuration(
        parameters, role, coordinator, workers, port, heap, environment, node_id)
    catalog_files = {key[len("catalog/"):]: value for key, value in files.items() if key.startswith("catalog/")}
    inventory = CONF / "catalogs.json"
    no_links(inventory)
    previous = json.loads(inventory.read_text()) if inventory.exists() else ["tpch.properties"]
    if (not isinstance(previous, list)
            or any(not isinstance(name, str)
                   or not re.fullmatch(r"[a-z][a-z0-9_-]*\.properties", name)
                   for name in previous)):
        raise ConfigurationError("Invalid managed catalog inventory")
    for name in catalog_files:
        target = CONF / "catalog" / name
        no_links(target)
        if target.exists() and name not in previous:
            raise ConfigurationError("An unmanaged catalog exists; reconcile it before configuration")
    # Reserve validated catalog names before writes so a partial write remains retryable.
    owned_file(inventory, json.dumps(sorted(set(previous) | set(catalog_files))), "presto", 0o600)
    for name in ("config.properties", "jvm.config", "log.properties", "node.properties"):
        owned_file(CONF / name, files[name], "presto", 0o640)
    for name, value in catalog_files.items():
        owned_file(CONF / "catalog" / name, value, "presto", 0o600)
    for name in set(previous) - set(catalog_files):
        target = CONF / "catalog" / name
        no_links(target)
        if target.exists():
            target.unlink()
    owned_file(inventory, json.dumps(sorted(catalog_files)), "presto", 0o600)
    java_home = jdk["java_home"]
    unit(UNIT, "presto", HOME / "bin/launcher",
         {"JAVA_HOME": java_home,
          "PATH": java_home + "/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"},
         DATA, "--etc-dir " + str(CONF) + " --data-dir " + str(DATA) + " run")
    reload_units()
    return {
        "role": role, "node_id": node_id, "coordinator": coordinator,
        "http_port": port, "environment": applied_environment,
        "configuration_sha256": digest,
        "java_tmp": str(DATA / "tmp"),
    }


def validate_info(value, environment, coordinator):
    if (not isinstance(value, dict)
            or not isinstance(value.get("nodeVersion"), dict)
            or value["nodeVersion"].get("version") != REPORTED_VERSION
            or value.get("environment") != environment
            or type(value.get("coordinator")) is not bool
            or value.get("coordinator") is not coordinator
            or type(value.get("starting")) is not bool):
        raise ConfigurationError("Presto node info does not match the assigned role, environment and version")
    return {"version": value["nodeVersion"]["version"], "environment": value["environment"],
            "coordinator": value["coordinator"], "starting": value["starting"]}


def validate_status(value, environment, coordinator):
    if (not isinstance(value, dict)
            or not isinstance(value.get("nodeId"), str) or not value["nodeId"]
            or not isinstance(value.get("nodeVersion"), dict)
            or value["nodeVersion"].get("version") != REPORTED_VERSION
            or value.get("environment") != environment
            or type(value.get("coordinator")) is not bool
            or value.get("coordinator") is not coordinator
            or type(value.get("heapAvailable")) is not int
            or value["heapAvailable"] <= 0
            or not isinstance(value.get("externalAddress"), str)
            or not isinstance(value.get("internalAddress"), str)):
        raise ConfigurationError("Presto node status does not match its identity or applied configuration")
    return {
        "node_id": value["nodeId"],
        "version": value["nodeVersion"]["version"],
        "environment": value["environment"],
        "coordinator": value["coordinator"],
        "heap_available": value["heapAvailable"],
        "external_address": value["externalAddress"],
        "internal_address": value["internalAddress"],
    }


def ready_node(host, port, environment, coordinator):
    base = "http://" + host + ":" + str(port)
    deadline = time.monotonic() + 120
    while True:
        info = status = None
        try:
            info = json_http(base + "/v1/info")
            status = json_http(base + "/v1/status")
        except urllib.error.HTTPError as error:
            raise ConfigurationError("Presto node at %s rejected its health request (HTTP %s)" % (base, error.code))
        except urllib.error.URLError:
            pass
        except ValueError as error:
            raise ConfigurationError("Presto node at %s returned invalid JSON: %s" % (base, type(error).__name__))
        if info is not None:
            try:
                checked_info = validate_info(info, environment, coordinator)
                checked_status = validate_status(status, environment, coordinator)
            except (TypeError, ValueError) as error:
                raise ConfigurationError("Presto node at %s: %s" % (base, error))
            if checked_info["starting"] is False:
                result = dict(checked_status)
                result.update({"host": host, "port": port, "role": "coordinator" if coordinator else "worker"})
                return result
        if time.monotonic() >= deadline:
            raise ConfigurationError("Presto node at %s did not become ready" % base)
        time.sleep(2)


def statement(url, query):
    origin = urllib.parse.urlsplit(url)
    headers = {"X-Presto-User": "ambari_mpack", "X-Presto-Source": "ambari-mpack",
               "Accept": "application/json", "Content-Type": "text/plain"}

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None

    opener = urllib.request.build_opener(NoRedirect())
    current = url + "/v1/statement"
    data = query.encode("utf-8")
    query_id = None
    rows = []
    deadline = time.monotonic() + 90
    for _ in range(100):
        request = urllib.request.Request(current, data=data, headers=headers)
        with opener.open(request, timeout=15) as response:
            payload = response.read(1024 * 1024 + 1)
            if response.status != 200 or len(payload) > 1024 * 1024:
                raise ValueError("Invalid bounded Presto query response")
        value = json.loads(payload)
        if not isinstance(value, dict) or not isinstance(value.get("id"), str) or not value["id"]:
            raise ValueError("Missing Presto query identity")
        if query_id is None:
            query_id = value["id"]
        if value["id"] != query_id or value.get("error"):
            raise ValueError("Failed or foreign Presto query result")
        if "data" in value:
            if not isinstance(value["data"], list):
                raise ValueError("Invalid Presto query rows")
            rows.extend(value["data"])
        next_uri = value.get("nextUri")
        if next_uri is None:
            if not isinstance(value.get("stats"), dict) or value["stats"].get("state") != "FINISHED":
                raise ValueError("Presto query is not finished")
            return query_id, rows
        next_url = urllib.parse.urlsplit(next_uri)
        if (next_url.scheme != origin.scheme or next_url.netloc != origin.netloc
                or not next_url.path.startswith("/v1/statement/")):
            raise ValueError("Presto query continuation left its origin")
        if time.monotonic() >= deadline:
            raise RuntimeError("Presto query remains unresolved")
        current, data = next_uri, None
    raise RuntimeError("Presto query exceeded its page limit")


def check(parameters):
    role, coordinator, workers, hostname, port, jdk, heap, environment = settings(parameters)
    ignored_files, coordinator_digest, coordinator_environment = configuration(
        parameters, "coordinator", coordinator, workers, port, heap, environment, PLACEHOLDER_NODE_ID)
    worker_digest = worker_environment = None
    if workers:
        ignored_files, worker_digest, worker_environment = configuration(
            parameters, "worker", coordinator, workers, port, heap, environment, PLACEHOLDER_NODE_ID)
    expected = [(coordinator, coordinator_environment, True)]
    expected.extend((worker, worker_environment, False) for worker in workers)
    nodes, seen = [], set()
    for host, expected_environment, is_coordinator in expected:
        node = ready_node(host, port, expected_environment, is_coordinator)
        if node["node_id"] in seen:
            raise ConfigurationError("Presto nodes share a node identity on " + host)
        seen.add(node["node_id"])
        nodes.append(node)
    base = "http://" + coordinator + ":" + str(port)
    try:
        nodes_query_id, node_rows = statement(
            base, "SELECT node_id, coordinator, state FROM system.runtime.nodes ORDER BY node_id")
    except ConfigurationError:
        raise
    except Exception as error:
        raise ConfigurationError("Presto runtime node registry query failed on coordinator %s:%s: %s"
                                 % (coordinator, port, str(error) or type(error).__name__))
    expected_nodes = {node["node_id"]: node["coordinator"] for node in nodes}
    observed_nodes = {}
    if not isinstance(node_rows, list):
        raise ConfigurationError("Presto runtime node registry returned invalid rows")
    for row in node_rows:
        if (not isinstance(row, list) or len(row) != 3 or not isinstance(row[0], str)
                or type(row[1]) is not bool or row[2] != "active" or row[0] in observed_nodes):
            raise ConfigurationError("Presto runtime node registry has an invalid, inactive or duplicate row")
        observed_nodes[row[0]] = row[1]
    if observed_nodes != expected_nodes:
        raise ConfigurationError(
            "Presto runtime node registry mismatch on coordinator %s:%s: expected %d assigned active nodes, observed %d"
            % (coordinator, port, len(expected_nodes), len(observed_nodes)))
    try:
        query_id, rows = statement(base, "SELECT count(*) AS nation_count FROM tpch.tiny.nation")
    except ConfigurationError:
        raise
    except Exception as error:
        raise ConfigurationError("Presto TPCH query failed on coordinator %s:%s: %s"
                                 % (coordinator, port, str(error) or type(error).__name__))
    if (len(rows) != 1 or not isinstance(rows[0], list) or len(rows[0]) != 1
            or type(rows[0][0]) is not int or rows[0][0] != 25):
        raise ConfigurationError("Presto TPCH query returned an unexpected result on coordinator %s:%s: %s"
                                 % (coordinator, port, rows))
    return {
        "coordinator": coordinator,
        "workers": workers,
        "nodes": nodes,
        "runtime_nodes_query_id": nodes_query_id,
        "query_id": query_id,
        "nation_count": rows[0][0],
        "version": REPORTED_VERSION,
        "coordinator_environment": coordinator_environment,
        "worker_environment": worker_environment,
        "configuration_sha256": {"coordinator": coordinator_digest, "worker": worker_digest},
    }


def execute(request):
    parameters, action = request["parameters"], request["action"]
    role, coordinator, workers, hostname, port, jdk, heap, environment = settings(parameters)
    if action == "install":
        return {"software": install_archive("presto", VERSION, parameters.get("binary_url") or URL,
                SHA512, "presto-server-" + VERSION, required_files(), maximum_archive=1024 ** 3)}
    if action == "version":
        return {"software": installed(),
                "jdk": {"java_home": jdk["java_home"], "version": jdk["version"], "major": jdk["major"]}}
    if action == "configure":
        return {"configuration": configure(parameters)}
    if action == "check":
        return {"query": check(parameters)}
    if role not in {"coordinator", "worker"} or action not in {"start", "stop", "status"}:
        raise ValueError("Unsupported Presto action")
    observed = unit_observation(UNIT, None if action == "status" else action)
    if action == "status" and observed["active_state"] != "active":
        raise ConfigurationError("Presto component is not active on this host")
    return {"systemd": observed}


if __name__ == "__main__":
    main(execute)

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
import importlib.util
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
SERVICE = ROOT / "mpacks/presto/extensions/PRESTO/1.0/services/PRESTO"
SCRIPTS = SERVICE / "package/scripts"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("presto_runtime_test", str(SCRIPTS / "runtime.py"))
presto = importlib.util.module_from_spec(spec)
spec.loader.exec_module(presto)
import presto_archive  # noqa: E402
import verified_archive  # noqa: E402


class Response:
    status = 200

    def __init__(self, value):
        self.value = value

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, maximum):
        return json.dumps(self.value).encode()


class Opener:
    def __init__(self, values):
        self.values = iter(values)

    def open(self, request, timeout):
        return Response(next(self.values))


class PrestoMetadataTests(unittest.TestCase):
    def test_source_manifest_metadata_and_release_registry_agree(self):
        home = ROOT / "mpacks/presto"
        manifest = json.loads((home / "mpack.json").read_text())
        source = json.loads((home / "source.json").read_text())
        release = json.loads((ROOT / "release.json").read_text())["packs"]["presto"]
        self.assertEqual(release, {"path": "mpacks/presto", "version": "1.0.0.3"})
        self.assertEqual(manifest["name"], "presto")
        self.assertEqual(manifest["version"], "1.0.0.3")
        self.assertEqual(source["binary"]["url"], presto.URL)
        self.assertEqual(source["binary"]["sha512"], presto.SHA512)
        self.assertEqual(source["binary"]["size_bytes"], 686448511)
        self.assertEqual(source["software_version"], "0.300")
        self.assertEqual(source["reported_node_version"], presto.REPORTED_VERSION)
        self.assertEqual(source["validation_status"], "IMPLEMENTED_PENDING_ACCEPTANCE")
        self.assertEqual(source["platforms"], [{"os": "rocky", "major": 8, "architecture": "x86_64"}])
        shared = json.loads((home / "shared-files.json").read_text())
        self.assertEqual(shared["schema_version"], 1)
        self.assertEqual(len(shared["files"]), 8)
        for item in shared["files"]:
            self.assertEqual(hashlib.sha256((ROOT / item["source"]).read_bytes()).hexdigest(), item["digest"])
            self.assertTrue(item["target"].startswith("extensions/PRESTO/1.0/services/PRESTO/package/scripts/"))

    def test_service_definition_declares_topology_configurations_and_theme(self):
        metadata = ElementTree.parse(SERVICE / "metainfo.xml").getroot()
        service = metadata.find("services/service")
        self.assertEqual(service.findtext("name"), "PRESTO")
        self.assertEqual(service.findtext("displayName"), "Presto")
        self.assertEqual(service.findtext("version"), "0.300")
        self.assertEqual(service.findall("requiredServices/service"), [])
        components = {item.findtext("name"): item for item in service.findall("components/component")}
        self.assertEqual(set(components), {"PRESTO_COORDINATOR", "PRESTO_WORKER"})
        self.assertEqual(components["PRESTO_COORDINATOR"].findtext("cardinality"), "1")
        self.assertEqual(components["PRESTO_WORKER"].findtext("cardinality"), "0+")
        for component in components.values():
            self.assertEqual(component.findtext("commandScript/scriptType"), "PYTHON")
            self.assertTrue(component.findtext("commandScript/script").startswith("scripts/"))
            commands = {entry.findtext("name") for entry in component.findall("customCommands/customCommand")}
            self.assertIn("VERSION_CHECK", commands)
        types = {path.stem: ElementTree.parse(path).getroot()
                 for path in (SERVICE / "configuration").glob("*.xml")}
        declared = {entry.text for entry in service.findall("configuration-dependencies/config-type")}
        self.assertEqual(set(types), declared)
        self.assertEqual(service.findtext("themes/theme/fileName"), "theme.json")
        props = {kind + "/" + item.findtext("name") for kind, root in types.items() for item in root.findall("property")}
        theme = json.loads((SERVICE / "themes/theme.json").read_text())["configuration"]
        placed = [entry["config"] for entry in theme["placement"]["configs"]]
        self.assertEqual(set(placed), props)
        self.assertEqual(len(placed), len(set(placed)))
        widgets = {entry["config"] for entry in theme["widgets"]}
        self.assertEqual(widgets, props)
        links = json.loads((SERVICE / "quicklinks/quicklinks.json").read_text())["configuration"]["links"]
        self.assertEqual(len(links), 1)
        self.assertIn(links[0]["component_name"], components)
        self.assertEqual(links[0]["port"]["site"], "presto-env")
        self.assertEqual(links[0]["port"]["http_property"], "http_port")
        self.assertEqual(links[0]["url"], "%@://%@:%@/ui/")
        self.assertIn("node-scheduler.include-coordinator=true",
                      types["presto-config"].findtext("property/value"))


class PrestoArchiveTests(unittest.TestCase):
    def test_required_files_match_the_pinned_presto_distribution(self):
        required = presto_archive.required_files("x86_64")
        for name in ("bin/launcher", "bin/launcher.py", "bin/launcher.properties",
                     "lib/presto-main-0.300.jar", "lib/presto-main-base-0.300.jar",
                     "plugin/tpch/presto-tpch-0.300.jar",
                     "bin/procname/Linux-x86_64/libprocname.so", "NOTICE", "README.txt"):
            self.assertIn(name, required)
        with self.assertRaises(ValueError):
            presto_archive.required_files("aarch64")

    def test_platform_gate_accepts_only_linux_x86_64_and_restores_shared_guard(self):
        original = verified_archive.require_platform
        with patch.object(presto_archive.platform, "system", return_value="Linux"), \
                patch.object(presto_archive.platform, "machine", return_value="x86_64"), \
                patch.object(verified_archive, "install_archive", return_value="installed") as install:
            self.assertEqual(presto_archive.install_archive("presto", "1"), "installed")
            install.assert_called_once_with("presto", "1")
        self.assertIs(verified_archive.require_platform, original)
        for system, machine in (("Darwin", "x86_64"), ("Linux", "aarch64"), ("Linux", "ppc64le")):
            with self.subTest(system=system, machine=machine), \
                    patch.object(presto_archive.platform, "system", return_value=system), \
                    patch.object(presto_archive.platform, "machine", return_value=machine), \
                    self.assertRaises(ValueError):
                presto_archive.install_archive("presto", "1")
        self.assertIs(verified_archive.require_platform, original)

    def test_verify_install_uses_the_same_platform_gate(self):
        with patch.object(presto_archive.platform, "system", return_value="Linux"), \
                patch.object(presto_archive.platform, "machine", return_value="x86_64"), \
                patch.object(verified_archive, "verify_install", return_value="verified") as verify:
            self.assertEqual(presto_archive.verify_install("argument"), "verified")
            verify.assert_called_once_with("argument")
        with patch.object(presto_archive.platform, "system", return_value="Darwin"), self.assertRaises(ValueError):
            presto_archive.verify_install("argument")


class PrestoRuntimeTests(unittest.TestCase):
    def test_info_and_status_require_exact_version_environment_role_and_identity(self):
        info = {"nodeVersion": {"version": "0.300-01f660f"}, "environment": "production_abc",
                "coordinator": True, "starting": False, "uptime": "1.0s"}
        self.assertEqual(presto.validate_info(info, "production_abc", True)["version"], "0.300-01f660f")
        for key, bad in (("nodeVersion", {"version": "0.299"}), ("environment", "other"),
                         ("coordinator", False), ("starting", "no")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                presto.validate_info(dict(info, **{key: bad}), "production_abc", True)
        status = {"nodeId": "node-1", "nodeVersion": {"version": "0.300-01f660f"},
                  "environment": "production_abc", "coordinator": True, "uptime": "1.0s",
                  "externalAddress": "192.168.48.3", "internalAddress": "192.168.48.3",
                  "heapAvailable": 2147483648, "processors": 8}
        self.assertEqual(presto.validate_status(status, "production_abc", True)["node_id"], "node-1")
        for key, bad in (("nodeId", ""), ("nodeVersion", {"version": "0.300"}),
                         ("environment", "production_other"), ("coordinator", False),
                         ("heapAvailable", 0), ("internalAddress", None)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                presto.validate_status(dict(status, **{key: bad}), "production_abc", True)

    def test_ready_node_waits_for_startup_and_reports_host_errors(self):
        info = {"nodeVersion": {"version": "0.300-01f660f"}, "environment": "production_abc",
                "coordinator": True, "starting": True}
        ready = dict(info, starting=False)
        status = {"nodeId": "node-1", "nodeVersion": {"version": "0.300-01f660f"},
                  "environment": "production_abc", "coordinator": True, "uptime": "1.0s",
                  "externalAddress": "192.168.48.3", "internalAddress": "192.168.48.3",
                  "heapAvailable": 2147483648, "processors": 8}
        with patch.object(presto, "json_http", side_effect=[info, status, ready, status]), \
                patch.object(presto.time, "sleep") as sleep:
            self.assertEqual(presto.ready_node("node1.test", 8089, "production_abc", True)["node_id"], "node-1")
            sleep.assert_called_once()
        with patch.object(presto, "json_http", side_effect=[dict(ready, nodeVersion={"version": "other"}), status]), \
                patch.object(presto.time, "sleep") as sleep, self.assertRaisesRegex(ValueError, "node1.test"):
            presto.ready_node("node1.test", 8089, "production_abc", True)
        sleep.assert_not_called()

    def test_statement_follows_only_exact_query_lineage_and_origin(self):
        first = {"id": "query-1", "nextUri": "http://presto.test:8089/v1/statement/query-1/1",
                 "stats": {"state": "RUNNING"}}
        final = {"id": "query-1", "data": [[25]], "stats": {"state": "FINISHED"}}
        with patch.object(presto.urllib.request, "build_opener", return_value=Opener([first, final])):
            self.assertEqual(presto.statement("http://presto.test:8089", "SELECT 1"), ("query-1", [[25]]))
        for terminal in (dict(final, id="query-2"), dict(final, stats={"state": "FAILED"}),
                         dict(final, error={"message": "failed"})):
            with self.subTest(terminal=terminal), patch.object(
                    presto.urllib.request, "build_opener", return_value=Opener([first, terminal])), self.assertRaises(ValueError):
                presto.statement("http://presto.test:8089", "SELECT 1")
        foreign = dict(first, nextUri="http://foreign.test:8089/v1/statement/query-1/1")
        with patch.object(presto.urllib.request, "build_opener", return_value=Opener([foreign])), self.assertRaises(ValueError):
            presto.statement("http://presto.test:8089", "SELECT 1")

    def test_check_validates_every_assigned_node_and_executes_a_real_query(self):
        jdk = {"java_home": "/usr/lib/jvm/java-17", "java_binary": "/usr/lib/jvm/java-17/bin/java",
               "version": "17.0.21", "major": 17}
        settings = ("check", "coordinator.test", ["worker.test"], "check.test", 8089, jdk, "2G", "production")
        coordinator = {"host": "coordinator.test", "port": 8089, "role": "coordinator",
                       "node_id": "coordinator-id", "version": "0.300-01f660f",
                       "environment": "production_shared", "coordinator": True,
                       "heap_available": 2147483648, "external_address": "192.168.48.3",
                       "internal_address": "192.168.48.3"}
        worker = dict(coordinator, host="worker.test", role="worker", node_id="worker-id",
                      environment="production_shared", coordinator=False)
        membership = [["coordinator-id", True, "active"], ["worker-id", False, "active"]]
        def configuration(parameters, role, coordinator_host, workers, port, heap, environment, node_id):
            return {}, "shared-digest", "production_shared"
        with patch.object(presto, "settings", return_value=settings), patch.object(
                presto, "configuration", side_effect=configuration), patch.object(
                presto, "ready_node", side_effect=[coordinator, worker]) as ready, patch.object(
                presto, "statement", side_effect=[("nodes-query", membership), ("query-1", [[25]])]):
            result = presto.check({})
            self.assertEqual(result["query_id"], "query-1")
            self.assertEqual(result["runtime_nodes_query_id"], "nodes-query")
            self.assertEqual(result["nation_count"], 25)
            self.assertEqual(ready.call_args_list[0][0], ("coordinator.test", 8089, "production_shared", True))
            self.assertEqual(ready.call_args_list[1][0], ("worker.test", 8089, "production_shared", False))
        for rows in ([[True]], [[24]], [], [[25], [25]]):
            with self.subTest(rows=rows), patch.object(presto, "settings", return_value=settings), patch.object(
                    presto, "configuration", side_effect=configuration), patch.object(
                    presto, "ready_node", side_effect=[coordinator, worker]), patch.object(
                    presto, "statement", side_effect=[("nodes-query", membership), ("query-1", rows)]), self.assertRaises(ValueError):
                presto.check({})
        for members in ([["coordinator-id", True, "active"]],
                        [["coordinator-id", True, "active"], ["coordinator-id", True, "active"]],
                        [["coordinator-id", True, "active"], ["worker-id", False, "inactive"]],
                        [["coordinator-id", False, "active"], ["worker-id", False, "active"]],
                        [["coordinator-id", True, "active"], ["worker-id", False, "active"], ["extra-id", False, "active"]]):
            with self.subTest(members=members), patch.object(presto, "settings", return_value=settings), patch.object(
                    presto, "configuration", side_effect=configuration), patch.object(
                    presto, "ready_node", side_effect=[coordinator, worker]), patch.object(
                    presto, "statement", side_effect=[("nodes-query", members), ("query-1", [[25]])]), self.assertRaises(ValueError):
                presto.check({})
        with patch.object(presto, "settings", return_value=settings), patch.object(
                presto, "configuration", side_effect=configuration), patch.object(
                presto, "ready_node", side_effect=[coordinator, dict(worker, node_id="coordinator-id")]), self.assertRaises(ValueError):
            presto.check({})


if __name__ == "__main__":
    unittest.main()

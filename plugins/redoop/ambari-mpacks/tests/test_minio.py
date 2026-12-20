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
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "mpacks/minio/extensions/MINIO/1.0/services/MINIO/package/scripts"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))

spec = importlib.util.spec_from_file_location("minio_multinode_runtime_test", str(SCRIPTS / "runtime.py"))
minio = importlib.util.module_from_spec(spec)
spec.loader.exec_module(minio)
launcher_spec = importlib.util.spec_from_file_location("minio_multinode_launcher_test", str(SCRIPTS / "launcher.py"))
launcher = importlib.util.module_from_spec(launcher_spec)
launcher_spec.loader.exec_module(launcher)
import minio_archive  # noqa: E402
import verified_archive  # noqa: E402

HOSTS = ("node1.ambari-cluster.local", "node2.ambari-cluster.local",
         "node3.ambari-cluster.local", "node4.ambari-cluster.local")


def request(hosts=HOSTS, directories="/var/lib/minio/mnmd/data", component="check",
            hostname="node1.ambari-cluster.local", action="check"):
    return {"schema_version": 1, "definition_snapshot": "a" * 64,
            "execution_id": "12345678-1234-4234-8234-123456789abc", "task_id": 5,
            "action": action,
            "parameters": {"component": component, "hostname": hostname,
                           "server_host": ",".join(hosts), "api_port": "9000",
                           "data_directory": directories, "root_user": "admin_test",
                           "root_password": "private-test-secret",
                           "native_configs": {"schema_version": 1, "types": {
                               "minio-environment": {"content": "MINIO_BROWSER='on'\nMINIO_UPDATE='off'\n"}}}}}


def observed_s3():
    value = request()
    suffix = "a" * 32
    expected = hashlib.sha256(("ambari-mpack:" + value["execution_id"] + ":" + suffix).encode()).hexdigest()
    endpoints = [host + ":9000" for host in HOSTS]
    return value, {
        "schema_version": 2, "execution_id": value["execution_id"], "operation": "s3",
        "outcome": "APPLIED", "stage": "verified", "bucket": "ambari-mpack-" + suffix,
        "object": "probe", "sha256": expected, "cleanup": True, "writer": endpoints[0],
        "readers": [{"endpoint": endpoint, "status": "ok", "sha256": expected}
                    for endpoint in endpoints[1:]],
        "nodes": [{"endpoint": endpoint, "state": "online", "version": "2021-04-22T15:44:28Z",
                   "commit": minio.COMMIT, "pool": 1, "drives": 1} for endpoint in endpoints],
        "backend": {"backendType": "Erasure", "onlineDisks": 4, "offlineDisks": 0,
                    "standardSCParity": 2, "rrSCParity": 2},
    }


class MinioMultinodeTests(unittest.TestCase):
    def test_start_does_not_restart_an_active_healthy_service(self):
        value = request(component="server", action="start")
        with patch.object(minio, "unit_observation",
                          return_value={"active_state": "active"}) as unit_observation, \
                patch.object(minio, "configuration_applied", return_value=True), \
                patch.object(minio, "health", return_value=True), \
                patch.object(minio, "_write_manifest_if_initialized"):
            observed = minio.execute(value)
        self.assertTrue(observed["health"])
        unit_observation.assert_called_once_with(minio.UNIT, None)

    def test_start_requires_health_and_reports_an_inactive_unit(self):
        value = request(component="server", action="start")
        states = [{"active_state": "inactive"}, {"active_state": "active"},
                  {"active_state": "inactive"}]

        def unit(name, action=None):
            self.assertEqual(name, minio.UNIT)
            return states.pop(0)

        with patch.object(minio, "unit_observation", side_effect=unit), \
                patch.object(minio, "configuration_applied", return_value=True), \
                patch.object(minio, "health",
                             side_effect=minio.CheckFailure({"stage": "health",
                                                             "configuration_error": "unreachable"})):
            with self.assertRaises(minio.CheckFailure) as failure:
                minio.execute(value)
        self.assertEqual(failure.exception.observation["stage"], "start")
        self.assertIn("not active", failure.exception.observation["configuration_error"])

    def test_runtime_constants_match_source_metadata(self):
        source = json.loads((ROOT / "mpacks/minio/source.json").read_text())
        self.assertEqual(minio.VERSION, source["software_version"])
        self.assertEqual(minio.COMMIT, source["source_commit"])
        self.assertEqual(minio.SOURCE_SHA512, source["source"]["sha512"])
        self.assertEqual(minio.MINIO_SHA256, source["build"]["minio_sha256"])
        self.assertEqual(minio.CHECK_SHA256, source["build"]["check_s3_sha256"])
        self.assertEqual(minio.GO_VERSION, source["build"]["go_version"])
        self.assertEqual(minio.GO_SHA512, source["build"]["go_source"]["sha512"])
        self.assertEqual(minio.GO_BIN_SHA256, source["build"]["go_bin_sha256"])

    def test_build_environment_is_isolated_and_x86_64(self):
        with patch.dict(os.environ, {"PYTHONPATH": "/agent", "GOROOT": "/usr/local/go",
                                     "GOFLAGS": "-mod=mod"}, clear=True):
            environment = minio.go_environment()
        self.assertNotIn("PYTHONPATH", environment)
        self.assertNotIn("GOROOT", environment)
        self.assertNotIn("GOTOOLCHAIN", environment)
        self.assertEqual(environment["GOARCH"], "amd64")
        self.assertEqual(environment["GOOS"], "linux")
        self.assertEqual(environment["GOENV"], "off")
        self.assertEqual(environment["CGO_ENABLED"], "0")
        for key in ("GOCACHE", "GOMODCACHE", "GOPATH"):
            self.assertTrue(environment[key].startswith("/var/cache/ambari-mpacks/minio-go/"))

    def test_x86_64_archive_install_keeps_shared_platform_guard(self):
        original = verified_archive.require_platform
        with patch.object(minio_archive.platform, "system", return_value="Linux"), \
                patch.object(minio_archive.platform, "machine", return_value="aarch64"):
            with self.assertRaises(ValueError):
                minio_archive.install_archive("name")
        with patch.object(minio_archive.platform, "system", return_value="Linux"), \
                patch.object(minio_archive.platform, "machine", return_value="x86_64"), \
                patch.object(verified_archive, "install_archive", return_value="installed") as install:
            self.assertEqual(minio_archive.install_archive("name", "1"), "installed")
            install.assert_called_once_with("name", "1")
        self.assertIs(verified_archive.require_platform, original)

    def test_multi_host_topology_and_credentials_are_explicit(self):
        value = request()["parameters"]
        selected = minio.settings(value)
        self.assertEqual(selected["hosts"], tuple(sorted(HOSTS)))
        self.assertEqual(selected["layout"], {"mode": "xl", "set_size": 4, "sets": 1})
        self.assertEqual(len(selected["volumes"]), 4)
        self.assertEqual(selected["volumes"][0],
                         "http://node1.ambari-cluster.local:9000/var/lib/minio/mnmd/data")
        for change in ({"root_password": "short"}, {"root_user": ""},
                       {"component": "server", "hostname": "foreign.test"},
                       {"api_port": "0"}, {"data_directory": "/tmp/minio"},
                       {"data_directory": "/var/lib/minio/data,/var/lib/minio/data/nested"},
                       {"server_host": "node1.test,node2.test"},
                       {"server_host": "node1.test,node1.test,node3.test,node4.test"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                minio.settings(dict(value, **change))
        single = minio.settings(dict(value, server_host="node1.test", hostname="node1.test"))
        self.assertEqual(single["layout"], {"mode": "fs", "set_size": 0, "sets": 0})
        self.assertEqual(single["volumes"], ("/var/lib/minio/mnmd/data",))
        double = minio.settings(dict(value, server_host=",".join(HOSTS),
                                     data_directory="/var/lib/minio/a,/var/lib/minio/b"))
        self.assertEqual(double["layout"], {"mode": "xl", "set_size": 8, "sets": 1})
        self.assertEqual(len(double["volumes"]), 8)

    def test_erasure_layouts_and_saved_environment_identity(self):
        self.assertEqual(minio._erasure_layout(4, 4), {"mode": "xl", "set_size": 16, "sets": 1})
        self.assertEqual(minio._erasure_layout(4, 5), {"mode": "xl", "set_size": 4, "sets": 5})
        self.assertEqual(minio._erasure_layout(4, 3), {"mode": "xl", "set_size": 12, "sets": 1})
        with self.assertRaises(ValueError):
            minio._erasure_layout(3, 1)
        base = request()["parameters"]
        for key in ("MINIO_ROOT_USER", "MINIO_ROOT_PASSWORD", "MINIO_ADDRESS",
                    "MINIO_ROOT_PASSWORD_FILE", "MINIO_VOLUMES"):
            parameters = dict(base)
            parameters["native_configs"] = {"schema_version": 1, "types": {
                "minio-environment": {"content": key + "='managed'\n"}}}
            with self.subTest(key=key), self.assertRaises(ValueError):
                minio.runtime_configuration(parameters)
        selected, runtime, extra = minio.runtime_configuration(base)
        self.assertEqual(runtime["schema_version"], 2)
        self.assertEqual(runtime["hosts"], list(sorted(HOSTS)))
        self.assertEqual(runtime["volumes"], list(selected["volumes"]))
        self.assertEqual(runtime["environment"]["MINIO_BROWSER"], "on")
        self.assertNotIn("MINIO_ROOT_USER", runtime["environment"])

    def test_configuration_marker_detects_missing_or_stale_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = root / "runtime.json"
            marker = root / "started.json"
            data = b'{"schema_version":1}'
            runtime.write_bytes(data)
            with patch.object(minio, "RUNTIME", runtime), patch.object(minio, "MARKER", marker):
                self.assertFalse(minio.configuration_applied())
                marker.write_text(json.dumps({"schema_version": 1,
                                              "runtime_sha256": hashlib.sha256(data).hexdigest()}))
                self.assertTrue(minio.configuration_applied())
                runtime.write_bytes(b'{"schema_version":1,"changed":true}')
                self.assertFalse(minio.configuration_applied())
                marker.write_text(json.dumps({"schema_version": 1, "runtime_sha256": "not-a-digest"}))
                self.assertFalse(minio.configuration_applied())
                marker.write_text("not json")
                self.assertFalse(minio.configuration_applied())

    def test_launcher_marker_and_arguments(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            marker = root / "started.json"
            data = b'{"root_password":"do-not-reveal"}'
            launcher.MARKER = marker
            launcher.write_marker(data)
            self.assertNotIn("do-not-reveal", marker.read_text())
            self.assertEqual(json.loads(marker.read_text()),
                             {"schema_version": 1, "runtime_sha256": hashlib.sha256(data).hexdigest()})
        configured = minio.runtime_configuration(request()["parameters"])[1]
        arguments = launcher.arguments(configured)
        self.assertEqual(arguments[:4], [configured["binary"], "server", "--address", ":9000"])
        self.assertEqual(arguments[4:], list(configured["volumes"]))
        with self.assertRaises(ValueError):
            launcher.arguments(dict(configured, schema_version=1))

    def test_legacy_fs_and_xl_layout_guards(self):
        with tempfile.TemporaryDirectory(prefix=".test-", dir=str(ROOT)) as directory:
            root = Path(directory)
            data = root / "data"
            (data / ".minio.sys").mkdir(parents=True)
            (data / ".minio.sys" / "format.json").write_text(
                json.dumps({"version": "1", "format": "fs", "id": "one", "fs": {"version": "2"}}))
            selected = {"hosts": tuple(HOSTS), "directories": (data,), "api_port": 9000,
                        "layout": {"mode": "xl", "set_size": 4, "sets": 1}}
            with patch.object(minio, "MANIFEST", root / "layout.json"):
                with self.assertRaises(ValueError):
                    minio._validate_layout(selected)
            empty = root / "empty"
            empty.mkdir()
            (empty / "stray").write_text("data")
            selected = {"hosts": ("node1.test",), "directories": (empty,), "api_port": 9000,
                        "layout": {"mode": "fs", "set_size": 0, "sets": 0}}
            with patch.object(minio, "MANIFEST", root / "layout2.json"):
                with self.assertRaises(ValueError):
                    minio._validate_layout(selected)

    def test_xl_layout_and_manifest_match(self):
        with tempfile.TemporaryDirectory(prefix=".test-", dir=str(ROOT)) as directory:
            root = Path(directory)
            directories = []
            for index in range(4):
                path = root / ("d%d" % index)
                (path / ".minio.sys").mkdir(parents=True)
                (path / ".minio.sys" / "format.json").write_text(json.dumps({
                    "version": "1", "format": "xl", "id": "deployment",
                    "xl": {"version": "3", "this": "disk-%d" % index,
                           "sets": [["u1", "u2", "u3", "u4"]],
                           "distributionAlgo": "SIPMOD+PARITY"}}))
                directories.append(path)
            selected = {"hosts": tuple(HOSTS), "directories": tuple(directories), "api_port": 9000,
                        "layout": {"mode": "xl", "set_size": 4, "sets": 1}}
            manifest = root / "layout.json"
            with patch.object(minio, "MANIFEST", manifest), \
                    patch.object(minio, "owned_file",
                                 side_effect=lambda path, content, *_: Path(path).write_text(content)):
                minio._validate_layout(selected)
                self.assertTrue(manifest.is_file())
                changed = dict(selected, hosts=("node1.test", "node2.test", "node3.test", "node5.test"))
                with self.assertRaises(ValueError):
                    minio._validate_layout(changed)

    def _invoke_check(self, observed, exit_code=0):
        value = request()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            runtime_file = root / "runtime.json"
            selected, runtime, unused = minio.runtime_configuration(value["parameters"])
            runtime_file.write_text(json.dumps(runtime, sort_keys=True), encoding="utf-8")
            with patch.object(minio, "RUNTIME", runtime_file), \
                    patch.object(minio, "built", return_value={}), \
                    patch.object(minio, "configuration_applied", return_value=True), \
                    patch.object(minio, "health", return_value=True), \
                    patch.object(minio, "_run_check_binary",
                                 return_value=(observed, exit_code)):
                return minio.check(value)

    def test_service_check_covers_all_nodes_and_cross_node_readers(self):
        value, observed = observed_s3()
        result = self._invoke_check(observed)
        self.assertEqual(result["node_count"], 4)
        self.assertEqual(len(result["nodes"]), 4)
        self.assertEqual(result["writer"], "node1.ambari-cluster.local:9000")
        self.assertEqual(result["readers"], ["node2.ambari-cluster.local:9000",
                                             "node3.ambari-cluster.local:9000",
                                             "node4.ambari-cluster.local:9000"])
        self.assertEqual(result["backend"]["standardSCParity"], 2)
        self.assertTrue(result["cleanup"])
        self.assertEqual(result["sha256"], observed["sha256"])
        self.assertNotIn(value["parameters"]["root_password"], json.dumps(result))

    def test_service_check_rejects_bad_nodes_backend_readers_and_cleanup(self):
        value, base = observed_s3()
        cases = [
            {"nodes": base["nodes"][:-1]},
            {"nodes": [dict(base["nodes"][0], state="offline")] + base["nodes"][1:]},
            {"nodes": [dict(base["nodes"][0], version="2020-01-01T00:00:00Z")] + base["nodes"][1:]},
            {"nodes": [dict(base["nodes"][0], commit="0" * 40)] + base["nodes"][1:]},
            {"nodes": [dict(base["nodes"][0], drives=2)] + base["nodes"][1:]},
            {"backend": dict(base["backend"], onlineDisks=3)},
            {"backend": dict(base["backend"], backendType="FS")},
            {"backend": dict(base["backend"], standardSCParity=3)},
            {"readers": base["readers"][:-1]},
            {"readers": [dict(base["readers"][0], sha256="0" * 64)] + base["readers"][1:]},
            {"readers": [dict(base["readers"][0], status="failed")] + base["readers"][1:]},
            {"writer": "node9.test:9000"},
            {"cleanup": False},
            {"outcome": "UNRESOLVED", "stage": "cleanup"},
        ]
        for change in cases:
            with self.subTest(change=change):
                with self.assertRaises(Exception) as failure:
                    self._invoke_check(dict(base, **change))
                self.assertNotIn(value["parameters"]["root_password"],
                                 json.dumps(failure.exception.observation
                                            if isinstance(failure.exception, minio.CheckFailure)
                                            else str(failure.exception)))
        with self.assertRaises(minio.CheckFailure) as failure:
            self._invoke_check(dict(base, outcome="UNRESOLVED", stage="cleanup", cleanup=False), 1)
        self.assertFalse(failure.exception.observation["cleanup"])
        self.assertNotIn(value["parameters"]["root_password"],
                         json.dumps(failure.exception.observation))

    def test_version_check_requires_every_node_on_the_pinned_release_and_commit(self):
        value = request(component="server", action="version")
        base = observed_s3()[1]
        info = {key: base[key] for key in ("schema_version", "execution_id", "nodes", "backend")}
        info.update({"operation": "info", "outcome": "APPLIED", "stage": "info", "cleanup": True})
        with patch.object(minio, "built", return_value={"version": minio.VERSION}), \
                patch.object(minio, "_run_check_binary", return_value=(info, 0)):
            result = minio.version_check(value)
        self.assertTrue(result["version_consistent"])
        self.assertEqual(len(result["nodes"]), 4)
        for change in ({"nodes": info["nodes"][:-1]},
                       {"nodes": [dict(info["nodes"][0], version="2020-01-01T00:00:00Z")] + info["nodes"][1:]},
                       {"outcome": "UNRESOLVED", "stage": "info"}):
            with self.subTest(change=change):
                with patch.object(minio, "built", return_value={"version": minio.VERSION}), \
                        patch.object(minio, "_run_check_binary",
                                     return_value=(dict(info, **change), 0)):
                    with self.assertRaises(minio.CheckFailure):
                        minio.version_check(value)

    def test_shared_files_match_repository_sources(self):
        manifest = json.loads((ROOT / "mpacks/minio/shared-files.json").read_text())
        self.assertEqual(manifest["schema_version"], 1)
        for item in manifest["files"]:
            self.assertEqual(hashlib.sha256((ROOT / item["source"]).read_bytes()).hexdigest(), item["digest"])
            self.assertIn("extensions/MINIO/1.0/services/MINIO/", item["target"])

    def test_metadata_configuration_theme_and_quicklinks(self):
        base = ROOT / "mpacks/minio/extensions/MINIO/1.0/services/MINIO"
        metadata = ElementTree.parse(str(base / "metainfo.xml"))
        self.assertEqual(metadata.findtext("services/service/name"), "MINIO")
        self.assertEqual(metadata.findtext("services/service/version"), minio.VERSION)
        self.assertEqual(metadata.findtext("services/service/components/component/name"), "MINIO_SERVER")
        self.assertEqual(metadata.findtext("services/service/components/component/cardinality"), "1+")
        extension = ElementTree.parse(str(base.parent.parent / "metainfo.xml"))
        self.assertEqual(extension.findtext("prerequisites/min-stack-versions/stack/name"), "REDOOP")
        self.assertEqual(extension.findtext("prerequisites/min-stack-versions/stack/version"), "9.2.0")
        types = {path.stem: ElementTree.parse(str(path)).getroot() for path in (base / "configuration").glob("*.xml")}
        properties = {item.findtext("name"): item for root in types.values() for item in root.findall("property")}
        self.assertEqual(properties["root_password"].findtext("property-type"), "PASSWORD")
        self.assertFalse(properties["root_password"].findtext("value"))
        self.assertNotIn("console_port", properties)
        self.assertIn("four", properties["server_host"].findtext("description"))
        theme = json.loads((base / "themes/theme.json").read_text())["configuration"]
        placed = {item["config"] for item in theme["placement"]["configs"]}
        self.assertEqual(placed, {"minio-environment/content"} |
                         {"minio-env/" + name for name in properties if name != "content"})
        links = json.loads((base / "quicklinks/quicklinks.json").read_text())["configuration"]["links"]
        for link in links:
            self.assertEqual(link["component_name"], "MINIO_SERVER")
            self.assertEqual(link["port"]["site"], "minio-env")
            self.assertIn(link["port"]["http_property"], properties)
        source = json.loads((ROOT / "mpacks/minio/source.json").read_text())
        self.assertEqual(source["extension"], "MINIO/1.0")
        self.assertEqual(source["topology"], "SINGLE_OR_MULTI_SERVER")


if __name__ == "__main__":
    unittest.main()

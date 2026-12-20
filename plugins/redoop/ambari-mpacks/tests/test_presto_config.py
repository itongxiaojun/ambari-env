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

import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "mpacks/presto/extensions/PRESTO/1.0/services/PRESTO/package/scripts"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))
import presto_config  # noqa: E402
spec = importlib.util.spec_from_file_location("presto_native_runtime_test", str(SCRIPTS / "runtime.py"))
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)
from native_config import ConfigurationError  # noqa: E402

JDK = {"java_home": "/usr/lib/jvm/java-17", "java_binary": "/usr/lib/jvm/java-17/bin/java",
       "version": "17.0.21", "major": 17}


def parameters(types):
    return {"native_configs": {"schema_version": 1, "types": types}}


class PrestoNativeConfigurationTests(unittest.TestCase):
    def test_configuration_renders_native_files_changes_digest_and_keeps_node_id_out(self):
        request = parameters({
            "presto-config": {"query.max-history": "37"},
            "presto-node": {"node.internal-address-source": "HOSTNAME"},
            "presto-catalogs": {"content": '{"tpch":{"connector.name":"tpch"},"memory":{"connector.name":"memory"}}'},
        })
        coordinator, digest, environment = runtime.configuration(
            request, "coordinator", "coordinator.test", ["worker.test"], 8089, "2G", "production", "node-1")
        again, repeated, repeated_environment = runtime.configuration(
            request, "coordinator", "coordinator.test", ["worker.test"], 8089, "2G", "production", "node-2")
        self.assertEqual(digest, repeated)
        self.assertEqual(environment, repeated_environment)
        self.assertTrue(environment.startswith("production_"))
        self.assertEqual(len(environment), len("production_") + 16)
        self.assertIn("query.max-history=37\n", coordinator["config.properties"])
        self.assertIn("coordinator=true\n", coordinator["config.properties"])
        self.assertIn("discovery-server.enabled=true\n", coordinator["config.properties"])
        self.assertIn("http-server.http.port=8089\n", coordinator["config.properties"])
        self.assertIn("discovery.uri=http://coordinator.test:8089\n", coordinator["config.properties"])
        self.assertIn("discovery-server.enabled=true\n", coordinator["config.properties"])
        self.assertIn("-Xmx2G\n", coordinator["jvm.config"])
        self.assertIn("-Djava.io.tmpdir=/var/lib/presto/tmp\n", coordinator["jvm.config"])
        self.assertIn("-Djdk.attach.allowAttachSelf=true\n", coordinator["jvm.config"])
        self.assertIn("com.facebook.presto=INFO\n", coordinator["log.properties"])
        self.assertIn("node.id=node-1\n", coordinator["node.properties"])
        self.assertIn("node.environment=" + environment + "\n", coordinator["node.properties"])
        self.assertIn("node.internal-address-source=HOSTNAME\n", coordinator["node.properties"])
        self.assertEqual(coordinator["node.properties"].replace("node-1", "node-2"), again["node.properties"])
        self.assertTrue(coordinator["catalog/memory.properties"].endswith("connector.name=memory\n"))

        worker, worker_digest, worker_environment = runtime.configuration(
            request, "worker", "coordinator.test", ["worker.test"], 8089, "2G", "production", "worker-1")
        self.assertEqual(digest, worker_digest)
        self.assertEqual(environment, worker_environment)
        self.assertIn("node.environment=" + environment + "\n", worker["node.properties"])
        self.assertNotIn("node-scheduler.include-coordinator", worker["config.properties"])
        self.assertIn("coordinator=false\n", worker["config.properties"])
        self.assertNotIn("discovery-server.enabled", worker["config.properties"])
        self.assertIn("coordinator=true\n", coordinator["config.properties"])

        request["native_configs"]["types"]["presto-config"]["query.max-history"] = "38"
        changed, changed_digest, changed_environment = runtime.configuration(
            request, "coordinator", "coordinator.test", ["worker.test"], 8089, "2G", "production", "node-1")
        self.assertNotEqual(digest, changed_digest)
        self.assertNotEqual(environment, changed_environment)
        self.assertIn("query.max-history=38\n", changed["config.properties"])
        # A topology change must change the common cluster digest for both roles.
        topology, topology_digest, topology_environment = runtime.configuration(
            request, "worker", "coordinator.test", ["worker.test", "worker2.test"], 8089, "2G", "production", "worker-1")
        self.assertNotEqual(changed_digest, topology_digest)
        self.assertNotEqual(changed_environment, topology_environment)
        self.assertIn("discovery.uri=http://coordinator.test:8089\n", topology["config.properties"])

    def test_managed_settings_and_node_identity_cannot_be_overridden(self):
        for key in ("coordinator", "discovery-server.enabled"):
            request = parameters({"presto-config": {key: "false"}, "presto-catalogs": {}})
            with self.subTest(key=key), self.assertRaises(ConfigurationError):
                runtime.configuration(request, "coordinator", "coordinator.test", [], 8089, "2G", "production", "node-1")
        request = parameters({"presto-config": {"discovery-server.enabled": "false"}, "presto-catalogs": {}})
        with self.assertRaises(ConfigurationError):
            runtime.configuration(request, "worker", "coordinator.test", [], 8089, "2G", "production", "worker-1")
        for key in ("node.environment", "node.id", "node.data-dir"):
            request = parameters({"presto-node": {key: "foreign"}, "presto-catalogs": {}})
            with self.subTest(key=key), self.assertRaises(ConfigurationError):
                runtime.configuration(request, "coordinator", "coordinator.test", [], 8089, "2G", "production", "node-1")
        for key in ("http-server.authentication.type", "http-server.https.enabled", "internal-communication.shared-secret"):
            request = parameters({"presto-config": {key: "value"}, "presto-catalogs": {}})
            with self.subTest(key=key), self.assertRaises(ConfigurationError):
                runtime.configuration(request, "coordinator", "coordinator.test", [], 8089, "2G", "production", "node-1")
        request = parameters({"presto-jvm": {"content": "-Djava.io.tmpdir=/tmp\n"}, "presto-catalogs": {}})
        with self.assertRaises(ConfigurationError):
            runtime.configuration(request, "coordinator", "coordinator.test", [], 8089, "2G", "production", "node-1")

    def test_configure_writes_removes_catalogs_and_recovers_after_conflict(self):
        account = SimpleNamespace(pw_uid=os.getuid(), pw_gid=os.getgid())
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            request = parameters({"presto-config": {"query.max-history": "37"},
                                  "presto-node": {"node.internal-address-source": "HOSTNAME"},
                                  "presto-catalogs": {"content": '{"tpch":{"connector.name":"tpch"},"memory":{"connector.name":"memory"}}'}})
            settings = ("coordinator", "node.test", [], "node.test", 8089, JDK, "2G", "test")
            with patch.object(runtime, "settings", return_value=settings), patch.object(
                    runtime, "installed"), patch.object(runtime, "CONF", root / "conf"), patch.object(
                    runtime, "DATA", root / "data"), patch.object(runtime, "LOGS", root / "logs"), patch.object(
                    runtime, "unit") as unit, patch.object(runtime, "reload_units"), patch(
                    "pwd.getpwnam", return_value=account):
                result = runtime.configure(request)
                conf = root / "conf"
                self.assertEqual(result["role"], "coordinator")
                self.assertIn("query.max-history=37\n", (conf / "config.properties").read_text())
                self.assertEqual((conf / "catalog/memory.properties").stat().st_mode & 0o777, 0o600)
                self.assertEqual((conf / "config.properties").stat().st_mode & 0o777, 0o640)
                self.assertTrue(unit.called)
                identity = (root / "data/node-id").read_text()
                before = (conf / "config.properties").read_bytes()

                request["native_configs"]["types"]["presto-config"]["coordinator"] = "false"
                with self.assertRaises(ConfigurationError):
                    runtime.configure(request)
                self.assertEqual((conf / "config.properties").read_bytes(), before)
                del request["native_configs"]["types"]["presto-config"]["coordinator"]

                del request["native_configs"]["types"]["presto-catalogs"]
                runtime.configure(request)
                self.assertFalse((conf / "catalog/memory.properties").exists())
                self.assertEqual((root / "data/node-id").read_text(), identity)
                self.assertIn("tpch", (conf / "catalogs.json").read_text())

                request["native_configs"]["types"]["presto-catalogs"] = {
                    "content": '{"tpch":{"connector.name":"tpch"},"memory":{"connector.name":"memory"}}'}
                original_write = runtime.owned_file

                def interrupted(path, *args, **kwargs):
                    if Path(path).name == "memory.properties":
                        raise OSError("Interrupted configuration write")
                    return original_write(path, *args, **kwargs)

                with patch.object(runtime, "owned_file", side_effect=interrupted), self.assertRaises(OSError):
                    runtime.configure(request)
                runtime.configure(request)
                self.assertTrue((conf / "catalog/memory.properties").is_file())
                self.assertEqual((root / "data/node-id").read_text(), identity)


class PrestoCatalogAndJdkTests(unittest.TestCase):
    def catalogs(self, content):
        return parameters({"presto-catalogs": {"content": content}})

    def test_catalogs_requires_unique_named_properties_and_tpch(self):
        values = presto_config.catalogs(self.catalogs('{"tpch":{"connector.name":"tpch"},"hive":{"connector.name":"hive-hadoop2"}}'))
        self.assertEqual(set(values), {"tpch.properties", "hive.properties"})
        bad = ("", "[]", '{"tpch":', '{"tpch":{"connector.name":"tpch"},"tpch":{"connector.name":"tpch"}}',
               '{"tpch":{"connector.name":"memory"}}', '{"tpch":{}}',
               '{"TPCH":{"connector.name":"tpch"}}', '{"tpch":{"connector.name":1}}',
               '{"tpch":{"connector.name":"tpch"},"bad key":{"connector.name":"tpch"}}',
               '{"tpch":{"connector.name":"tpch","bad key":"value"}}')
        for content in bad:
            with self.subTest(content=content), self.assertRaises(ConfigurationError):
                presto_config.catalogs(self.catalogs(content))

    def test_jdk_discovery_selects_only_major_17_and_explains_explicit_mismatch(self):
        self.assertEqual(presto_config.java_version_parts('openjdk version "17.0.21" 2026-04-21\n')[1], 17)
        self.assertEqual(presto_config.java_version_parts('java version "1.8.0_514"\n')[1], 8)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            for name in ("java-1.8.0-openjdk", "java-17-openjdk", "java-21-openjdk"):
                (root / name / "bin").mkdir(parents=True)
                (root / name / "bin/java").write_text("placeholder")
            versions = {
                "java-1.8.0-openjdk": ("1.8.0_514", 8),
                "java-17-openjdk": ("17.0.21", 17),
                "java-21-openjdk": ("21.0.13", 21),
            }
            def version(binary):
                return versions[Path(binary).parent.parent.name]
            with patch.object(presto_config, "JVM_ROOT", root), patch.object(
                    presto_config, "java_version", side_effect=version):
                info = presto_config.jdk_info()
                self.assertEqual(info["major"], 17)
                self.assertEqual(info["java_home"], str(root / "java-17-openjdk"))
                with self.assertRaises(ValueError):
                    presto_config.jdk_info("/usr/lib/jvm/java-21-openjdk")
                with self.assertRaises(ValueError):
                    presto_config.jdk_info("/tmp/foreign-jdk")
        with self.assertRaises(ValueError):
            presto_config.java_home_path("/usr/lib/jvm/../etc")
        with patch.object(presto_config, "JVM_ROOT", Path("/nonexistent-jvm-root")), self.assertRaises(ValueError):
            presto_config.jdk_info()


if __name__ == "__main__":
    unittest.main()

"""
Licensed to the Apache Software Foundation (ASF) under one
or more contributor license agreements. See the NOTICE file
distributed with this work for additional information
regarding copyright ownership. The ASF licenses this file
to you under the Apache License, Version 2.0 (the
"License"); you may not use this file except in compliance
with the License. You may obtain a copy of the License at
http://www.apache.org/licenses/LICENSE-2.0
Unless required by applicable law or agreed to in writing,
software distributed under the License is distributed on an
"AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
KIND, either express or implied. See the License for the
specific language governing permissions and limitations
under the License.
"""

import hashlib
import importlib.util
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "mpacks/rustfs/extensions/RUSTFS/1.0/services/RUSTFS/package/scripts"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))

spec = importlib.util.spec_from_file_location("rustfs_bigtop_runtime_test", str(SCRIPTS / "runtime.py"))
rustfs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rustfs)
launcher_spec = importlib.util.spec_from_file_location("rustfs_bigtop_launcher_test", str(SCRIPTS / "launcher.py"))
launcher = importlib.util.module_from_spec(launcher_spec)
launcher_spec.loader.exec_module(launcher)
import rustfs_archive  # noqa: E402
from managed_topology import assigned_hosts  # noqa: E402

DATA = "/var/lib/rustfs/test-data"
MULTI_HOSTS = ["node1.test", "node2.test", "node3.test", "node4.test"]
RPC_SECRET = "rpc-secret-0123456789"
EXECUTION_ID = "12345678-1234-4234-8234-123456789abc"


def base_parameters():
    return {"component": "check", "hostname": "rustfs.test", "server_host": "rustfs.test",
            "api_port": "9000", "console_port": "9001", "console_enabled": "true",
            "data_directory": DATA, "access_key": "TESTADMIN",
            "secret_key": "private-test-secret", "rpc_secret": "",
            "native_configs": {"schema_version": 1, "types": {
                "rustfs-environment": {"content":
                    "RUSTFS_REGION='us-east-1'\nRUSTFS_CHECK_UPDATE='false'\n"}}}}


def multi_parameters():
    value = base_parameters()
    value.update({"hostname": "node2.test", "server_host": ",".join(reversed(MULTI_HOSTS)),
                  "data_directory": DATA + "0," + DATA + "1",
                  "rpc_secret": RPC_SECRET})
    return value


def request(parameters=None):
    return {"schema_version": 1, "definition_snapshot": "a" * 64,
            "execution_id": EXECUTION_ID, "task_id": None, "action": "check",
            "parameters": parameters or base_parameters()}


def probe(parameters=None):
    value = request(parameters)
    suffix = hashlib.sha256(EXECUTION_ID.encode()).hexdigest()[:32]
    content = ("ambari-mpack:" + EXECUTION_ID + ":" + suffix).encode()
    bucket = "ambari-mpack-" + suffix
    return value, suffix, content, bucket


def multi_request():
    return request(multi_parameters())


class RustfsBigtopTests(unittest.TestCase):
    def test_runtime_constants_match_source_metadata(self):
        source = json.loads((ROOT / "mpacks/rustfs/source.json").read_text())
        self.assertEqual(rustfs.VERSION, source["software_version"])
        self.assertEqual(rustfs.COMMIT, source["source_commit"])
        self.assertEqual(rustfs.SOURCE_URL, source["source"]["url"])
        self.assertEqual(rustfs.ARCHIVE_SHA256, source["source"]["sha256"])
        self.assertEqual(rustfs.BINARY_SHA256, source["binary"]["sha256"])
        self.assertEqual(rustfs.BINARY_SIZE, source["binary"]["size"])
        self.assertEqual(source["binary"]["libc"], "musl")
        self.assertEqual(source["topology"], "SINGLE_OR_MULTI_SERVER")

    def test_single_node_settings_and_validation(self):
        value = base_parameters()
        result = rustfs.settings(value)
        self.assertEqual(result["role"], "check")
        self.assertEqual(result["hosts"], ["rustfs.test"])
        self.assertEqual(result["node_count"], 1)
        self.assertEqual(result["hostname"], "rustfs.test")
        self.assertEqual((result["api_port"], result["console_port"], result["console_enabled"]),
                         (9000, 9001, "true"))
        self.assertEqual(result["data_directories"], (Path(DATA),))
        self.assertEqual(result["volumes"], DATA)
        self.assertEqual(result["rpc_secret"], "")
        for change in ({"secret_key": "short"}, {"access_key": ""}, {"access_key": "lowercase"},
                       {"access_key": "rustfsadmin"}, {"secret_key": "rustfsadmin"},
                       {"component": "server", "hostname": "foreign.test"},
                       {"console_port": "9000"}, {"console_enabled": "maybe"},
                       {"data_directory": "/tmp/rustfs"},
                       {"server_host": "node1.test,node2.test", "hostname": "node1.test",
                        "rpc_secret": RPC_SECRET}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                rustfs.settings(dict(value, **change))
        snmd = dict(value, data_directory=DATA + "0," + DATA + "1")
        settings = rustfs.settings(snmd)
        self.assertEqual(settings["volumes"], DATA + "0 " + DATA + "1")

    def test_multi_node_requires_four_hosts_and_rpc_secret(self):
        base = base_parameters()
        for count in (2, 3):
            hosts = ",".join("node%d.test" % i for i in range(1, count + 1))
            with self.subTest(count=count), self.assertRaises(ValueError):
                rustfs.settings(dict(base, server_host=hosts, hostname="node1.test",
                                     rpc_secret=RPC_SECRET))
        without_secret = dict(base, server_host=",".join(MULTI_HOSTS), hostname="node2.test")
        with self.assertRaises(ValueError):
            rustfs.settings(without_secret)
        result = rustfs.settings(multi_parameters())
        self.assertEqual(result["hosts"], MULTI_HOSTS)
        self.assertEqual(result["node_count"], 4)
        self.assertEqual(result["data_directories"], (Path(DATA + "0"), Path(DATA + "1")))
        expected = " ".join("http://%s:9000%s" % (host, path)
                            for host in MULTI_HOSTS for path in (DATA + "0", DATA + "1"))
        self.assertEqual(result["volumes"], expected)
        with self.assertRaises(ValueError):
            rustfs.settings(dict(multi_parameters(), component="server", hostname="foreign.test"))
        check_only = rustfs.settings(dict(multi_parameters(), component="check", hostname="ambari.test"))
        self.assertEqual(check_only["hosts"], MULTI_HOSTS)
        self.assertEqual(assigned_hosts({}, {"rustfs_server_hosts": list(reversed(MULTI_HOSTS))},
                                        {"server_host": ("rustfs_server_hosts", False, False)})["server_host"],
                         ",".join(MULTI_HOSTS))

    def test_data_directories_are_restricted_and_not_nested(self):
        base = base_parameters()
        for value in ("/tmp/rustfs", "/var/lib/rustfs/", "/data/",
                      DATA + "," + DATA, DATA + "," + DATA + "/child"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                rustfs.settings(dict(base, data_directory=value))
        settings = rustfs.settings(dict(base, data_directory="/data/rustfs0,/data/rustfs1"))
        self.assertEqual(settings["volumes"], "/data/rustfs0 /data/rustfs1")

    def test_saved_environment_cannot_override_managed_identity(self):
        base = base_parameters()
        for key in ("RUSTFS_ACCESS_KEY", "RUSTFS_SECRET_KEY", "RUSTFS_ADDRESS",
                    "RUSTFS_CONSOLE_ADDRESS", "RUSTFS_VOLUMES", "RUSTFS_RPC_SECRET",
                    "RUSTFS_LOCAL_ENDPOINT_HOST", "RUSTFS_STARTUP_TOPOLOGY_WAIT_MODE",
                    "RUSTFS_HEALTH_ENDPOINT_ENABLE", "RUSTFS_TLS_PATH",
                    "RUSTFS_SECRET_KEY_FILE", "MINIO_ROOT_USER"):
            parameters = dict(base)
            parameters["native_configs"] = {"schema_version": 1, "types": {
                "rustfs-environment": {"content": key + "='managed'\n"}}}
            with self.subTest(key=key), self.assertRaises(ValueError):
                rustfs.runtime_configuration(parameters)
        configuration, runtime, extra = rustfs.runtime_configuration(base)
        self.assertEqual(configuration["role"], "check")
        self.assertEqual(configuration["hostname"], "rustfs.test")
        self.assertIsNone(configuration["local_endpoint_host"])
        self.assertIsNone(runtime["local_endpoint_host"])
        self.assertEqual(runtime["region"], "us-east-1")
        self.assertEqual(runtime["environment"]["RUSTFS_CHECK_UPDATE"], "false")
        self.assertNotIn("TESTADMIN", json.dumps(runtime["environment"]))
        self.assertNotIn("private-test-secret", json.dumps(runtime["environment"]))

    def test_runtime_configuration_multi_includes_topology_and_secret(self):
        configuration, runtime, extra = rustfs.runtime_configuration(multi_parameters())
        self.assertEqual(configuration["node_count"], 4)
        self.assertEqual(runtime["hosts"], MULTI_HOSTS)
        self.assertEqual(runtime["volumes"], configuration["volumes"])
        self.assertEqual(runtime["data_directories"], [DATA + "0", DATA + "1"])
        self.assertEqual(configuration["local_endpoint_host"], "node2.test")
        self.assertEqual(runtime["local_endpoint_host"], "node2.test")
        self.assertEqual(runtime["rpc_secret"], RPC_SECRET)
        self.assertEqual(runtime["environment"]["RUSTFS_REGION"], "us-east-1")
        self.assertEqual(extra["RUSTFS_CHECK_UPDATE"], "false")

    def test_invalid_environment_content_is_rejected(self):
        parameters = base_parameters()
        parameters["native_configs"] = {"schema_version": 1, "types": {
            "rustfs-environment": {"content": "not an assignment\n"}}}
        with self.assertRaises(ValueError):
            rustfs.runtime_configuration(parameters)

    def test_configuration_marker_detects_missing_or_stale_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = root / "runtime.json"
            marker = root / "started.json"
            data = b'{"schema_version":1}'
            runtime.write_bytes(data)
            with patch.object(rustfs, "RUNTIME", runtime), patch.object(rustfs, "MARKER", marker):
                self.assertFalse(rustfs.configuration_applied())
                marker.write_text(json.dumps({"schema_version": 1,
                                              "runtime_sha256": hashlib.sha256(data).hexdigest()}))
                self.assertTrue(rustfs.configuration_applied())
                runtime.write_bytes(b'{"schema_version":1,"changed":true}')
                self.assertFalse(rustfs.configuration_applied())
                marker.write_text(json.dumps({"schema_version": 1, "runtime_sha256": "not-a-digest"}))
                self.assertFalse(rustfs.configuration_applied())

    def test_launcher_uses_multi_node_volumes_and_rpc_secret(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = root / "runtime.json"
            marker = root / "started.json"
            data = json.dumps({"binary": "/opt/rustfs", "hosts": MULTI_HOSTS,
                               "local_endpoint_host": "node2.test",
                               "volumes": "http://node1.test:9000/data/v0 http://node2.test:9000/data/v0",
                               "data_directories": [DATA],
                               "api_port": 9000, "console_port": 9001,
                               "console_enabled": "true", "region": "us-east-1",
                               "access_key": "TESTADMIN", "secret_key": "do-not-reveal",
                               "rpc_secret": "rpc-do-not-reveal",
                               "environment": {"RUSTFS_CHECK_UPDATE": "true"}}).encode()
            runtime.write_bytes(data)
            launcher.RUNTIME, launcher.MARKER = runtime, marker
            captured = {}

            def execute(binary, arguments, environment):
                captured["arguments"] = arguments
                captured["environment"] = environment
                raise SystemExit(0)

            with patch.object(launcher.os, "execve", side_effect=execute):
                with self.assertRaises(SystemExit):
                    launcher.main()
            self.assertNotIn("do-not-reveal", marker.read_text())
            self.assertEqual(json.loads(marker.read_text()),
                             {"schema_version": 1, "runtime_sha256": hashlib.sha256(data).hexdigest()})
            self.assertEqual(captured["arguments"], ["/opt/rustfs", "server"])
            self.assertEqual(captured["environment"]["RUSTFS_VOLUMES"], json.loads(data)["volumes"])
            self.assertEqual(captured["environment"]["RUSTFS_RPC_SECRET"], "rpc-do-not-reveal")
            self.assertEqual(captured["environment"]["RUSTFS_ADDRESS"], ":9000")
            self.assertEqual(captured["environment"]["RUSTFS_CONSOLE_ADDRESS"], ":9001")
            self.assertEqual(captured["environment"]["RUSTFS_HEALTH_ENDPOINT_ENABLE"], "true")
            self.assertEqual(captured["environment"]["RUSTFS_CHECK_UPDATE"], "true")
            self.assertEqual(captured["environment"]["RUSTFS_SECRET_KEY"], "do-not-reveal")
            self.assertEqual(captured["environment"]["RUSTFS_LOCAL_ENDPOINT_HOST"], "node2.test")
            self.assertEqual(captured["environment"]["RUSTFS_STARTUP_TOPOLOGY_WAIT_MODE"], "orchestrated")

    def test_launcher_omits_empty_rpc_secret_for_single_node(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = root / "runtime.json"
            marker = root / "started.json"
            data = json.dumps({"binary": "/opt/rustfs", "hosts": ["rustfs.test"],
                               "local_endpoint_host": None,
                               "volumes": DATA, "data_directories": [DATA],
                               "api_port": 9000, "console_port": 9001,
                               "console_enabled": "true", "region": "us-east-1",
                               "access_key": "TESTADMIN", "secret_key": "private-test-secret",
                               "rpc_secret": "", "environment": {}}).encode()
            runtime.write_bytes(data)
            launcher.RUNTIME, launcher.MARKER = runtime, marker
            captured = {}

            def execute(binary, arguments, environment):
                captured["environment"] = environment
                raise SystemExit(0)

            with patch.object(launcher.os, "execve", side_effect=execute):
                with self.assertRaises(SystemExit):
                    launcher.main()
            self.assertEqual(captured["environment"]["RUSTFS_VOLUMES"], DATA)
            self.assertNotIn("RUSTFS_RPC_SECRET", captured["environment"])
            self.assertNotIn("RUSTFS_LOCAL_ENDPOINT_HOST", captured["environment"])
            self.assertNotIn("RUSTFS_STARTUP_TOPOLOGY_WAIT_MODE", captured["environment"])

    def test_start_does_not_restart_an_active_healthy_service(self):
        value = request()
        value["action"] = "start"
        value["parameters"]["component"] = "server"
        with patch.object(rustfs, "unit_observation",
                          return_value={"active_state": "active"}) as unit_observation, \
                patch.object(rustfs, "configuration_applied", return_value=True), \
                patch.object(rustfs, "health", return_value="1.0.7"):
            observed = rustfs.execute(value)
        self.assertTrue(observed["health"])
        self.assertEqual(observed["version"], "1.0.7")
        self.assertEqual(observed["node_count"], 1)
        self.assertFalse(observed["readiness_pending"])
        unit_observation.assert_called_once_with(rustfs.UNIT, None)

    def test_start_single_node_requires_readiness(self):
        value = request()
        value["action"] = "start"
        value["parameters"]["component"] = "server"
        states = [{"active_state": "inactive"}, {"active_state": "active"},
                  {"active_state": "inactive"}]

        def unit(name, action=None):
            self.assertEqual(name, rustfs.UNIT)
            return states.pop(0)

        with patch.object(rustfs, "unit_observation", side_effect=unit), \
                patch.object(rustfs, "configuration_applied", return_value=True), \
                patch.object(rustfs, "health",
                             side_effect=rustfs.CheckFailure({"stage": "health",
                                                             "configuration_error": "unreachable"})), \
                patch.object(rustfs.time, "monotonic", side_effect=[0, 0, 61]), \
                patch.object(rustfs.time, "sleep"):
            with self.assertRaises(rustfs.CheckFailure) as failure:
                rustfs.execute(value)
        self.assertEqual(failure.exception.observation["stage"], "start")
        self.assertIn("not active", failure.exception.observation["configuration_error"])

    def test_start_multi_node_waits_for_local_liveness_not_cluster_readiness(self):
        value = multi_request()
        value["action"] = "start"
        value["parameters"]["component"] = "server"
        with patch.object(rustfs, "unit_observation",
                          side_effect=[{"active_state": "inactive"}, {"active_state": "active"}]), \
                patch.object(rustfs, "wait_live", return_value=True) as wait_live, \
                patch.object(rustfs, "wait_ready") as wait_ready:
            observed = rustfs.execute(value)
        wait_live.assert_called_once_with("node2.test", 9000)
        wait_ready.assert_not_called()
        self.assertTrue(observed["liveness"])
        self.assertTrue(observed["readiness_pending"])
        self.assertEqual(observed["node_count"], 4)

    def test_multi_node_version_check_checks_all_hosts(self):
        value = multi_request()
        value["action"] = "version"
        value["parameters"]["component"] = "server"
        with patch.object(rustfs, "built", return_value={"version": "1.0.7"}), \
                patch.object(rustfs, "cluster_versions",
                             return_value={host: "1.0.7" for host in MULTI_HOSTS}) as versions:
            observed = rustfs.execute(value)
        versions.assert_called_once_with(MULTI_HOSTS, 9000)
        self.assertEqual(observed["versions"], {host: "1.0.7" for host in MULTI_HOSTS})

    def test_health_requires_ready_true_and_the_pinned_version(self):
        with patch.object(rustfs, "_http", side_effect=[
                (200, b'{"status":"ok"}'),
                (200, b'{"ready":true,"version":"1.0.7"}')]):
            self.assertEqual(rustfs.health("rustfs.test", 9000), "1.0.7")
        with patch.object(rustfs, "_http", side_effect=[
                (200, b'{"status":"ok"}'),
                (200, b'{"ready":true,"version":"9.9.9"}')]):
            with self.assertRaises(rustfs.CheckFailure):
                rustfs.health("rustfs.test", 9000)

    def test_liveness_requires_the_pinned_version(self):
        with patch.object(rustfs, "_http", return_value=(200, b'{"version":"1.0.7"}')):
            self.assertEqual(rustfs.live("rustfs.test", 9000), "1.0.7")
        with patch.object(rustfs, "_http", return_value=(200, b'{"version":"9.9.9"}')):
            with self.assertRaises(rustfs.CheckFailure):
                rustfs.live("rustfs.test", 9000)

    def test_cluster_health_requires_write_and_read_quorum(self):
        with patch.object(rustfs, "_http", side_effect=[
                (200, b'{"ready":true}'), (200, b'{"ready":true}')]):
            self.assertTrue(rustfs.cluster_health("rustfs.test", 9000))
        with patch.object(rustfs, "_http", side_effect=[
                (200, b'{"ready":true}'), (503, b'{"ready":false}')]):
            with self.assertRaises(rustfs.CheckFailure):
                rustfs.cluster_health("rustfs.test", 9000)

    def test_s3_probe_reads_through_every_host(self):
        value, suffix, content, bucket = probe()
        calls = []
        replies = {
            ("PUT", "/" + bucket): (200, b""),
            ("PUT", "/" + bucket + "/probe"): (200, b""),
            ("GET", "/" + bucket + "/probe"): (200, content),
            ("DELETE", "/" + bucket + "/probe"): (204, b""),
            ("DELETE", "/" + bucket): (204, b""),
        }

        def call(method, host, port, path, payload, *unused):
            calls.append((method, host))
            return replies[(method, path)]

        hosts = ["node1.test", "node2.test"]
        with patch.object(rustfs, "_s3_call", side_effect=call):
            observed = rustfs.s3_probe(hosts, 9000, "us-east-1", "TESTADMIN",
                                       "private-test-secret", EXECUTION_ID)
        self.assertEqual(observed["bucket"], bucket)
        self.assertEqual(observed["writer"], "node1.test")
        self.assertEqual(observed["readers"], hosts)
        self.assertEqual([host for method, host in calls if method == "GET"], hosts)
        self.assertTrue(observed["cleanup"])

    def test_s3_probe_reports_a_failed_reader_and_cleans_up(self):
        value, suffix, content, bucket = probe()
        replies = {
            ("PUT", "/" + bucket): (200, b""),
            ("PUT", "/" + bucket + "/probe"): (200, b""),
            ("GET", "/" + bucket + "/probe"): (200, content),
            ("DELETE", "/" + bucket + "/probe"): (204, b""),
            ("DELETE", "/" + bucket): (204, b""),
        }

        def call(method, host, port, path, payload, *unused):
            if method == "GET" and host == "node2.test":
                return 500, b""
            return replies[(method, path)]

        with patch.object(rustfs, "_s3_call", side_effect=call):
            with self.assertRaises(rustfs.CheckFailure) as failure:
                rustfs.s3_probe(["node1.test", "node2.test"], 9000, "us-east-1",
                                "TESTADMIN", "private-test-secret", EXECUTION_ID)
        self.assertEqual(failure.exception.observation["stage"], "read")
        self.assertEqual(failure.exception.observation["host"], "node2.test")
        self.assertTrue(failure.exception.observation["cleanup"])
        self.assertNotIn("private-test-secret", json.dumps(failure.exception.observation))

    def test_check_multi_node_verifies_all_hosts_and_probes_across_nodes(self):
        value = multi_request()
        suffix = hashlib.sha256(EXECUTION_ID.encode()).hexdigest()[:32]
        expected = hashlib.sha256(("ambari-mpack:" + EXECUTION_ID + ":" + suffix).encode()).hexdigest()
        observed = {"schema_version": 1, "execution_id": EXECUTION_ID, "outcome": "APPLIED",
                    "stage": "verified", "bucket": "ambari-mpack-" + suffix,
                    "object": "probe", "sha256": expected, "cleanup": True,
                    "writer": MULTI_HOSTS[0], "readers": MULTI_HOSTS}
        with tempfile.TemporaryDirectory() as directory:
            runtime_file = Path(directory) / "runtime.json"
            configuration, expected_runtime, unused = rustfs.runtime_configuration(value["parameters"])
            runtime_file.write_text(json.dumps(expected_runtime, sort_keys=True))
            with patch.object(rustfs, "RUNTIME", runtime_file), \
                    patch.object(rustfs, "built", return_value={}), \
                    patch.object(rustfs, "configuration_applied", return_value=True), \
                    patch.object(rustfs, "health", return_value="1.0.7") as health, \
                    patch.object(rustfs, "cluster_health", return_value=True) as cluster_health, \
                    patch.object(rustfs, "s3_probe", return_value=observed) as s3_probe:
                result = rustfs.execute(value)
        self.assertEqual(result["s3"]["hosts"], MULTI_HOSTS)
        self.assertEqual(result["s3"]["versions"], {host: "1.0.7" for host in MULTI_HOSTS})
        self.assertTrue(result["s3"]["local_host_verified"])
        self.assertEqual(health.call_count, 4)
        self.assertEqual(cluster_health.call_count, 4)
        self.assertEqual(s3_probe.call_args[0][0], MULTI_HOSTS)

    def test_check_can_run_from_a_host_without_a_rustfs_component(self):
        value = multi_request()
        value["parameters"].update({"component": "check", "hostname": "ambari.test"})
        suffix = hashlib.sha256(EXECUTION_ID.encode()).hexdigest()[:32]
        expected = hashlib.sha256(("ambari-mpack:" + EXECUTION_ID + ":" + suffix).encode()).hexdigest()
        observed = {"schema_version": 1, "execution_id": EXECUTION_ID, "outcome": "APPLIED",
                    "stage": "verified", "bucket": "ambari-mpack-" + suffix,
                    "object": "probe", "sha256": expected, "cleanup": True,
                    "writer": MULTI_HOSTS[0], "readers": MULTI_HOSTS}
        with patch.object(rustfs, "built") as built, \
                patch.object(rustfs, "health", return_value="1.0.7"), \
                patch.object(rustfs, "cluster_health", return_value=True), \
                patch.object(rustfs, "s3_probe", return_value=observed):
            result = rustfs.execute(value)
        built.assert_not_called()
        self.assertFalse(result["s3"]["local_host_verified"])
        self.assertIsNone(result["s3"]["configuration_applied"])

    def test_check_rejects_foreign_probe_hosts(self):
        value = multi_request()
        suffix = hashlib.sha256(EXECUTION_ID.encode()).hexdigest()[:32]
        expected = hashlib.sha256(("ambari-mpack:" + EXECUTION_ID + ":" + suffix).encode()).hexdigest()
        observed = {"schema_version": 1, "execution_id": EXECUTION_ID, "outcome": "APPLIED",
                    "stage": "verified", "bucket": "ambari-mpack-" + suffix,
                    "object": "probe", "sha256": expected, "cleanup": True,
                    "writer": "foreign.test", "readers": MULTI_HOSTS}
        with tempfile.TemporaryDirectory() as directory:
            runtime_file = Path(directory) / "runtime.json"
            configuration, expected_runtime, unused = rustfs.runtime_configuration(value["parameters"])
            runtime_file.write_text(json.dumps(expected_runtime, sort_keys=True))
            with patch.object(rustfs, "RUNTIME", runtime_file), \
                    patch.object(rustfs, "built", return_value={}), \
                    patch.object(rustfs, "configuration_applied", return_value=True), \
                    patch.object(rustfs, "health", return_value="1.0.7"), \
                    patch.object(rustfs, "cluster_health", return_value=True), \
                    patch.object(rustfs, "s3_probe", return_value=observed):
                with self.assertRaises(ValueError):
                    rustfs.execute(value)

    def test_layout_guard_blocks_changed_initialized_topology(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = root / "data"
            (data / ".rustfs.sys").mkdir(parents=True)
            (data / ".rustfs.sys" / "format.json").write_text("{}")
            layout_file = root / "layout.json"
            configuration = {"hosts": ["node1.test"], "data_directories": (data,),
                             "volumes": str(data), "api_port": 9000}
            extra = {"RUSTFS_REGION": "us-east-1"}
            with patch.object(rustfs, "LAYOUT", layout_file):
                with self.assertRaises(ValueError):
                    rustfs._validate_layout(configuration, extra)
                layout_file.write_text(json.dumps(rustfs._layout_document(configuration, extra)))
                initialized, desired = rustfs._validate_layout(configuration, extra)
                self.assertTrue(initialized)
                with self.assertRaises(ValueError):
                    rustfs._validate_layout(dict(configuration, volumes=str(data) + " " + str(data)), extra)
                with self.assertRaises(ValueError):
                    changed = {"RUSTFS_REGION": "us-east-1", "RUSTFS_ERASURE_SET_DRIVE_COUNT": "4"}
                    rustfs._validate_layout(configuration, changed)

    def test_layout_guard_allows_an_empty_cluster(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = root / "data"
            data.mkdir()
            configuration = {"hosts": ["node1.test"], "data_directories": (data,),
                             "volumes": str(data), "api_port": 9000}
            with patch.object(rustfs, "LAYOUT", root / "layout.json"):
                initialized, desired = rustfs._validate_layout(configuration, {"RUSTFS_REGION": "us-east-1"})
        self.assertFalse(initialized)
        self.assertEqual(desired["volumes"], str(data))

    def test_multi_node_host_sync_adds_missing_peer_names(self):
        with tempfile.TemporaryDirectory() as directory:
            hosts = Path(directory).resolve() / "hosts"
            hosts.write_text("127.0.0.1 localhost\n", encoding="utf-8")
            cluster = {"all_hosts": ["node1.test", "node2.test", "node3.test", "node4.test"],
                       "all_ipv4_ips": ["192.0.2.1", "192.0.2.2", "192.0.2.3", "192.0.2.4"]}
            with patch.object(rustfs, "HOSTS", hosts):
                summary = rustfs._sync_hosts(cluster, MULTI_HOSTS)
                self.assertEqual(summary["added"], 4)
                content = hosts.read_text(encoding="utf-8")
                for host, address in zip(MULTI_HOSTS, cluster["all_ipv4_ips"]):
                    self.assertIn(address + " " + host, content)
                self.assertEqual(rustfs._sync_hosts(cluster, MULTI_HOSTS)["added"], 0)
                self.assertEqual(hosts.read_text(encoding="utf-8"), content)

    def test_multi_node_host_sync_rejects_conflicting_entries(self):
        with tempfile.TemporaryDirectory() as directory:
            hosts = Path(directory).resolve() / "hosts"
            hosts.write_text("10.0.0.9 node1.test\n", encoding="utf-8")
            cluster = {"all_hosts": ["node1.test", "node2.test", "node3.test", "node4.test"],
                       "all_ipv4_ips": ["192.0.2.1:0", "192.0.2.2", "192.0.2.3", "192.0.2.4"]}
            with patch.object(rustfs, "HOSTS", hosts):
                self.assertEqual(rustfs._ambari_host_addresses(cluster, MULTI_HOSTS)["node1.test"],
                                 "192.0.2.1")
                with self.assertRaises(ValueError):
                    rustfs._sync_hosts(cluster, MULTI_HOSTS)

    def test_multi_node_host_sync_requires_aligned_topology(self):
        with tempfile.TemporaryDirectory() as directory:
            hosts = Path(directory).resolve() / "hosts"
            hosts.write_text("", encoding="utf-8")
            with patch.object(rustfs, "HOSTS", hosts):
                with self.assertRaises(ValueError):
                    rustfs._sync_hosts({"all_hosts": ["node1.test"], "all_ipv4_ips": []},
                                       MULTI_HOSTS)

    def test_archive_extraction_rejects_tampering_and_foreign_members(self):
        content = b"not-a-real-binary"
        digest = hashlib.sha256(content).hexdigest()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "distribution.zip"
            with zipfile.ZipFile(str(archive), "w") as output:
                output.writestr("rustfs", content)
            target = root / "extracted"
            rustfs_archive._extract(archive, target, len(content), digest)
            self.assertEqual((target / "rustfs").read_bytes(), content)
            bad = root / "bad.zip"
            with zipfile.ZipFile(str(bad), "w") as output:
                output.writestr("rustfs", content)
                output.writestr("../outside", b"bad")
            with self.assertRaises(ValueError):
                rustfs_archive._extract(bad, root / "other", len(content), digest)
            with self.assertRaises(ValueError):
                rustfs_archive._extract(archive, root / "digest", len(content), "0" * 64)

    def test_shared_files_match_repository_sources(self):
        manifest = json.loads((ROOT / "mpacks/rustfs/shared-files.json").read_text())
        self.assertEqual(manifest["schema_version"], 1)
        for item in manifest["files"]:
            self.assertEqual(hashlib.sha256((ROOT / item["source"]).read_bytes()).hexdigest(), item["digest"])

    def test_metadata_configuration_theme_and_quicklinks(self):
        base = ROOT / "mpacks/rustfs/extensions/RUSTFS/1.0/services/RUSTFS"
        metadata = ElementTree.parse(str(base / "metainfo.xml"))
        self.assertEqual(metadata.findtext("services/service/name"), "RUSTFS")
        self.assertEqual(metadata.findtext("services/service/version"), rustfs.VERSION)
        self.assertEqual(metadata.findtext("services/service/components/component/name"), "RUSTFS_SERVER")
        self.assertEqual(metadata.findtext("services/service/components/component/cardinality"), "1+")
        extension = ElementTree.parse(str(base.parent.parent / "metainfo.xml"))
        self.assertEqual(extension.findtext("prerequisites/min-stack-versions/stack/name"), "REDOOP")
        self.assertEqual(extension.findtext("prerequisites/min-stack-versions/stack/version"), "9.2.0")
        types = {path.stem: ElementTree.parse(str(path)).getroot() for path in (base / "configuration").glob("*.xml")}
        properties = {item.findtext("name"): item for root in types.values() for item in root.findall("property")}
        self.assertEqual(properties["secret_key"].findtext("property-type"), "PASSWORD")
        self.assertEqual(properties["rpc_secret"].findtext("property-type"), "PASSWORD")
        self.assertFalse(properties["secret_key"].findtext("value"))
        self.assertEqual(properties["console_port"].findtext("value"), "9001")
        declared = {item.text for item in metadata.findall(".//configuration-dependencies/config-type")}
        self.assertTrue(set(types) <= declared)
        theme = json.loads((base / "themes/theme.json").read_text())["configuration"]
        placed = {item["config"] for item in theme["placement"]["configs"]}
        self.assertEqual(placed, {"rustfs-environment/content"} |
                         {"rustfs-env/" + name for name in properties if name != "content"})
        links = json.loads((base / "quicklinks/quicklinks.json").read_text())["configuration"]["links"]
        for link in links:
            self.assertEqual(link["component_name"], "RUSTFS_SERVER")
            self.assertEqual(link["port"]["site"], "rustfs-env")
            self.assertIn(link["port"]["http_property"], properties)
        by_name = {link["name"]: link for link in links}
        self.assertEqual(by_name["rustfs_console"]["url"], "%@://%@:%@/rustfs/console/")
        pack = json.loads((ROOT / "mpacks/rustfs/mpack.json").read_text())
        self.assertEqual(pack["name"], "rustfs")
        self.assertEqual(pack["version"], "1.2.0.3")
        self.assertEqual(pack["artifacts"][0]["name"], "rustfs-definitions")


if __name__ == "__main__":
    unittest.main()

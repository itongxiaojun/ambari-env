"""
Licensed to the Apache Software Foundation (ASF) under one
or more contributor license agreements. See the NOTICE file
distributed with this work for additional information
regarding copyright ownership. The ASF licenses this file
to you under the Apache License, Version 2.0 (the
"License"); you may not use this file except in compliance
with the License. You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
"""

import base64
import copy
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import call, patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "mpacks/elasticsearch/extensions/ELASTICSEARCH/1.0/services/ELASTICSEARCH/package/scripts"
PACK = ROOT / "mpacks/elasticsearch"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))

spec = importlib.util.spec_from_file_location("elasticsearch_runtime_test", str(SCRIPTS / "runtime.py"))
es = importlib.util.module_from_spec(spec)
spec.loader.exec_module(es)
import elasticsearch_archive  # noqa: E402
import verified_archive  # noqa: E402

EXECUTION_ID = "12345678-1234-4234-8234-123456789abc"


def base_parameters():
    return {
        "component": "check", "hostname": "search.test", "node_host": "search.test",
        "http_port": "9200", "transport_port": "9300", "cluster_name": "ambari_search",
        "data_directory": "/var/lib/elasticsearch/ambari/data", "heap_size": "1G",
        "admin_password": "private-test-secret", "bootstrap_host": "", "tls_bundle": "",
        "native_configs": {"schema_version": 1, "types": {
            "elasticsearch-jvm": {"content": "-XX:+UseG1GC\n"},
            "elasticsearch-log4j2": {"content": "rootLogger.level = info\n"},
            "elasticsearch-settings": {"content": '"action.destructive_requires_name": "true"\n'}}},
    }


CERT = "-----BEGIN CERTIFICATE-----\nZmFrZS1jZXJ0aWZpY2F0ZQ==\n-----END CERTIFICATE-----\n"
KEY = "-----BEGIN PRIVATE KEY-----\nZmFrZS1wcml2YXRlLWtleQ==\n-----END PRIVATE KEY-----\n"


def tls_bundle(hosts):
    """Structural test bundle; certificate cryptography is tested separately."""
    payload = {"schema_version": 1, "ca_certificate": CERT,
               "nodes": {host: {"certificate": CERT, "key": KEY} for host in hosts}}
    return base64.b64encode(json.dumps(payload).encode()).decode()


def multi_parameters(hosts, local=None):
    parameters = base_parameters()
    parameters["node_host"] = ",".join(hosts)
    parameters["hostname"] = local or hosts[0]
    parameters["bootstrap_host"] = hosts[0]
    parameters["tls_bundle"] = tls_bundle(hosts)
    return parameters


def request(action="check", component="check", parameters=None):
    return {"schema_version": 1, "definition_snapshot": "a" * 64, "execution_id": EXECUTION_ID,
            "task_id": 5, "action": action,
            "parameters": dict(parameters or base_parameters(), component=component)}


class FakeElasticsearch:
    def __init__(self, hosts=("search.test",), local="search.test", mode="single",
                 uuid="test-cluster-uuid"):
        self.hosts = tuple(hosts)
        self.local = local
        self.mode = mode
        self.uuid = uuid
        self.master = self.hosts[0]
        self.health_status = "yellow" if mode == "single" else "green"
        self.health_nodes = len(self.hosts)
        self.health_data_nodes = len(self.hosts)
        self.unassigned = 0
        self.index_status = "green"
        self.active_shards = 2
        self.roles = {host: ["master", "data", "ingest"] for host in self.hosts}
        self.cleanup_ack = True
        self.fail_host = None
        self.fail_path = None
        self.read_source = None
        self.calls = []
        self.index = "ambari-mpack-" + EXECUTION_ID.replace("-", "")

    def __call__(self, host, port, password, path, method="GET", body=None):
        self.calls.append((host, path, method))
        query = ""
        if "?" in path:
            path, query = path.split("?", 1)
        if host not in self.hosts:
            raise OSError("unexpected host")
        if host == self.fail_host or (self.fail_path and path == self.fail_path):
            raise OSError("endpoint down")
        if path == "/":
            return {"cluster_name": "ambari_search", "cluster_uuid": self.uuid,
                    "name": host, "version": {"number": "8.19.5"}}
        if path == "/_security/_authenticate":
            return {"username": "elastic", "roles": ["superuser"]}
        if path == "/_nodes/_local":
            return {"_nodes": {"total": 1, "successful": 1, "failed": 0},
                    "nodes": {"id-" + host: {"name": host, "version": "8.19.5",
                                             "roles": self.roles[host]}}}
        if path == "/_cluster/state/master_node":
            return {"cluster_name": "ambari_search", "cluster_uuid": self.uuid,
                    "master_node": "id-" + self.master}
        if path == "/_nodes":
            return {"_nodes": {"total": len(self.hosts), "successful": len(self.hosts),
                               "failed": 0},
                    "nodes": {"id-" + node: {"name": node, "version": "8.19.5",
                                            "roles": self.roles[node]}
                              for node in self.hosts}}
        if path == "/_cluster/health":
            return {"cluster_name": "ambari_search", "timed_out": False,
                    "status": self.health_status, "number_of_nodes": self.health_nodes,
                    "number_of_data_nodes": self.health_data_nodes,
                    "unassigned_shards": self.unassigned}
        if path.startswith("/_cluster/health/"):
            return {"cluster_name": "ambari_search", "status": self.index_status,
                    "active_shards": self.active_shards, "unassigned_shards": 0}
        if path == "/" + self.index:
            if method == "DELETE":
                return {"acknowledged": self.cleanup_ack}
            if method == "PUT":
                return {"acknowledged": True, "index": self.index}
        if path.startswith("/" + self.index + "/_doc/"):
            document_id = path.rsplit("/", 1)[-1]
            if method == "PUT":
                return {"_index": self.index, "_id": document_id, "result": "created"}
            if method == "GET":
                return {"_index": self.index, "_id": document_id, "found": True,
                        "_source": self.read_source or {"execution_id": document_id}}
        raise AssertionError("Unexpected Elasticsearch API call: " + host + " " + path)


class ElasticsearchBigtopTests(unittest.TestCase):
    def test_runtime_constants_match_source_metadata(self):
        source = json.loads((PACK / "source.json").read_text())
        self.assertEqual(es.VERSION, source["software_version"])
        self.assertEqual(es.VERSION, "8.19.5")
        self.assertEqual(es.URL, source["binary"]["url"])
        self.assertEqual(es.SHA512, source["binary"]["sha512"])
        self.assertEqual(source["binary"]["size"], 665920387)
        self.assertFalse(source["binary"]["redistributed"])
        self.assertIn("LICENSE.txt", es.REQUIRED)
        self.assertIn("NOTICE.txt", es.REQUIRED)
        self.assertIn("Elastic License 2.0", source["software_license"])
        self.assertIn("Not Apache-2.0", source["software_license"])
        self.assertEqual(source["platforms"], [{"os": "rocky", "major": 8, "architecture": "x86_64"}])
        notice = (PACK / "NOTICE").read_text()
        self.assertIn("does not bundle", notice)
        self.assertIn("Elastic License 2.0", notice)
        self.assertIn("not Apache-2.0", notice)

    def test_settings_reject_unsafe_identity_and_credentials(self):
        state = es.settings(base_parameters())
        self.assertEqual(state["cluster"], "ambari_search")
        self.assertEqual(state["mode"], "single")
        self.assertEqual(state["hosts"], ("search.test",))
        for change in ({"admin_password": "short"}, {"admin_password": "a-valid-password\n"},
                       {"cluster_name": "other;rm"}, {"http_port": "9300"},
                       {"heap_size": "0G"}, {"data_directory": "/tmp/search"},
                       {"component": "node", "hostname": "foreign.test"},
                       {"component": "unknown"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                es.settings(dict(base_parameters(), **change))

    def test_configuration_renders_managed_security_and_rejects_reserved_settings(self):
        files, identity = es.configuration_files(base_parameters(), "c" * 64)
        self.assertEqual(set(files), set(es.MANAGED_FILES))
        yaml = files["elasticsearch.yml"]
        for expected in (
                '"cluster.name": "ambari_search"', '"node.name": "search.test"',
                '"network.host": "search.test"', '"http.port": 9200',
                '"transport.port": 9300', '"discovery.type": "single-node"',
                '"path.data": "/var/lib/elasticsearch/ambari/data"',
                '"xpack.security.enabled": true',
                '"xpack.security.autoconfiguration.enabled": false',
                '"xpack.security.enrollment.enabled": false',
                '"xpack.security.http.ssl.enabled": true',
                '"xpack.security.http.ssl.key": "/etc/elasticsearch/ambari/node.key"',
                '"xpack.security.transport.ssl.verification_mode": "certificate"',
                '"action.destructive_requires_name": "true"'):
            self.assertIn(expected, yaml)
        self.assertEqual(identity["certificate_sha256"], "c" * 64)
        self.assertEqual(identity["data_directory"], "/var/lib/elasticsearch/ambari/data")
        self.assertNotIn("private-test-secret", json.dumps(identity))
        self.assertNotIn("private-test-secret", "".join(files.values()))
        self.assertNotIn('"node.roles"', yaml)
        for line, value in (("cluster.name", '"other"'), ("discovery.seed_hosts", '["10.0.0.1"]'),
                            ("xpack.security.http.ssl.enabled", "false"),
                            ("node.roles", '["data"]'),
                            ("cluster.initial_master_nodes", '["other"]')):
            parameters = base_parameters()
            parameters["native_configs"]["types"]["elasticsearch-settings"]["content"] = \
                '"' + line + '": ' + value + "\n"
            with self.subTest(line=line), self.assertRaises(ValueError):
                es.configuration_files(parameters, "c" * 64)

    def test_configuration_rejects_empty_placeholder_and_invalid_native_content(self):
        cases = (
            {"elasticsearch-log4j2": {"content": "\n"}},
            {"elasticsearch-log4j2": {"content": "{{MISSING}}\n"}},
            {"elasticsearch-settings": {"content": '"custom.setting": "{{HOST}}"\n'}},
            {"elasticsearch-settings": {"content": '"broken": [\n'}},
            {"elasticsearch-jvm": {"content": "-Xmx2g\n"}},
            {"elasticsearch-jvm": {"content": "not-an-option\n"}},
        )
        for change in cases:
            parameters = base_parameters()
            parameters["native_configs"]["types"].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                es.configuration_files(parameters, "c" * 64)

    def test_saved_but_unapplied_and_unloaded_configuration_is_detected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()

            def owned(path, content, *args, **kwargs):
                path = Path(path)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content)

            with patch.object(es, "CONF", root), \
                    patch.object(es, "tls_identity", return_value={"mode": "legacy", "certificate_sha256": "c" * 64}), \
                    patch.object(es, "owned_file", side_effect=owned), \
                    patch.object(es, "directory", side_effect=lambda path, *a, **k: Path(path).mkdir(
                        parents=True, exist_ok=True)):
                parameters = base_parameters()
                digest = es.write_configuration(parameters, "c" * 64)
                self.assertFalse(es.configuration_applied())
                with self.assertRaises(es.CheckFailure) as failure:
                    es.verify_configuration(parameters)
                self.assertEqual(failure.exception.observation["stage"], "configuration")
                self.assertIn("not loaded", failure.exception.observation["configuration_error"])
                es.mark_configuration_applied("search.test")
                self.assertTrue(es.configuration_applied())
                self.assertEqual(es.verify_configuration(parameters), digest)
                changed = copy.deepcopy(parameters)
                changed["native_configs"]["types"]["elasticsearch-settings"]["content"] = \
                    '"action.destructive_requires_name": "false"\n'
                with self.assertRaises(es.CheckFailure) as failure:
                    es.verify_configuration(changed)
                self.assertIn("saved configuration",
                              failure.exception.observation["configuration_error"])
                before = (root / "elasticsearch.yml").read_text()
                broken = copy.deepcopy(parameters)
                broken["native_configs"]["types"]["elasticsearch-settings"]["content"] = '"broken": [\n'
                with self.assertRaises(ValueError):
                    es.write_configuration(broken, "c" * 64)
                self.assertEqual((root / "elasticsearch.yml").read_text(), before)
                (root / "applied.json").unlink()
                with self.assertRaises(es.CheckFailure) as failure:
                    es.verify_configuration(parameters)
                self.assertIn("not loaded", failure.exception.observation["configuration_error"])
                es.mark_configuration_applied("search.test")
                configuration = root / "elasticsearch.yml"
                configuration.write_text(configuration.read_text() + "# out of band\n")
                with self.assertRaises(es.CheckFailure) as failure:
                    es.verify_configuration(parameters)
                self.assertIn("differ", failure.exception.observation["configuration_error"])

    def test_certificate_is_host_bound_and_not_regenerated(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            original = es._run

            def openssl(command, **kwargs):
                executable = shutil.which("openssl") or "/usr/bin/openssl"
                original([executable] + command[1:], **kwargs)

            with patch.object(es, "CONF", root), \
                    patch.object(es.pwd, "getpwnam", return_value=type(
                        "Account", (), {"pw_uid": os.getuid(), "pw_gid": os.getgid()})()), \
                    patch.object(es, "_run", side_effect=openssl) as run:
                fingerprint = es.certificate("search.test")
                self.assertEqual(es.certificate("search.test"), fingerprint)
                self.assertIn("-config", run.call_args.args[0])
                self.assertIn("-newkey", run.call_args.args[0])
                key_alias = (root / "node.key").read_bytes()
                es.certificate("search.test")
                self.assertEqual((root / "node.key").read_bytes(), key_alias)
                self.assertEqual(json.loads((root / "certificate.json").read_text())["schema_version"], 1)
                with self.assertRaises(ValueError):
                    es.certificate("foreign.test")

    def test_service_check_uses_assigned_host_owned_index_and_cleanup(self):
        index = "ambari-mpack-" + EXECUTION_ID.replace("-", "")
        fake = FakeElasticsearch()
        with patch.object(es, "verify_configuration", return_value="d" * 64), \
                patch.object(es, "authenticate"), \
                patch.object(es, "api", side_effect=fake):
            observed = es.check(request())
        self.assertEqual(observed["host"], "search.test")
        self.assertEqual(observed["index"], index)
        self.assertEqual(observed["configuration_sha256"], "d" * 64)
        self.assertEqual(observed["mode"], "single")
        self.assertTrue(observed["cleanup"])
        foreign = FakeElasticsearch()
        foreign.read_source = {"execution_id": "foreign"}
        with patch.object(es, "verify_configuration", return_value="d" * 64), \
                patch.object(es, "authenticate"), \
                patch.object(es, "api", side_effect=foreign), self.assertRaises(
                    es.CheckFailure) as failure:
            es.check(request())
        self.assertEqual(failure.exception.observation["stage"], "read")
        self.assertTrue(failure.exception.observation["cleanup"])
        self.assertNotIn("private-test-secret", json.dumps(failure.exception.observation))
        failed_cleanup = FakeElasticsearch()
        failed_cleanup.cleanup_ack = False
        with patch.object(es, "verify_configuration", return_value="d" * 64), \
                patch.object(es, "authenticate"), \
                patch.object(es, "api", side_effect=failed_cleanup), self.assertRaises(
                    es.CheckFailure) as failure:
            es.check(request())
        self.assertFalse(failure.exception.observation["cleanup"])
        wrong_health = FakeElasticsearch()
        wrong_health.health_nodes = 2
        with patch.object(es, "verify_configuration", return_value="d" * 64), \
                patch.object(es, "authenticate"), \
                patch.object(es, "api", side_effect=wrong_health), self.assertRaises(
                    es.CheckFailure) as failure:
            es.check(request())
        self.assertEqual(failure.exception.observation["stage"], "health")
        wrong_node = FakeElasticsearch()
        wrong_node.roles["search.test"] = ["master"]
        with patch.object(es, "verify_configuration", return_value="d" * 64), \
                patch.object(es, "authenticate"), \
                patch.object(es, "api", side_effect=wrong_node), self.assertRaises(
                    es.CheckFailure) as failure:
            es.check(request())
        self.assertEqual(failure.exception.observation["stage"], "node")
        down = FakeElasticsearch()
        down.fail_host = "search.test"
        with patch.object(es, "verify_configuration", return_value="d" * 64), \
                patch.object(es, "authenticate"), \
                patch.object(es, "api", side_effect=down), self.assertRaises(
                    es.CheckFailure) as failure:
            es.check(request())
        self.assertEqual(failure.exception.observation["stage"], "identity")
        self.assertEqual(failure.exception.observation["host"], "search.test")
        self.assertEqual(failure.exception.observation["port"], 9200)

    def test_start_does_not_restart_an_active_healthy_service(self):
        with patch.object(es, "verify_configured_files", return_value={}), \
                patch.object(es, "configuration_applied", return_value=True), \
                patch.object(es, "authenticate", return_value={}), \
                patch.object(es, "unit_observation", return_value={"active_state": "active"}) as unit:
            observed = es.execute(request("start", "node"))
        self.assertTrue(observed["configuration_applied"])
        unit.assert_called_once_with(es.UNIT, None)

    def test_start_restarts_an_active_service_with_unapplied_configuration(self):
        with patch.object(es, "verify_configured_files", return_value={}), \
                patch.object(es, "configuration_applied", return_value=False), \
                patch.object(es, "bootstrap", return_value={"administrator": "elastic"}), \
                patch.object(es, "mark_configuration_applied", return_value="d" * 64), \
                patch.object(es, "unit_observation", side_effect=[
                    {"active_state": "active"}, {"active_state": "inactive"},
                    {"active_state": "active"}]) as unit:
            observed = es.execute(request("start", "node"))
        self.assertTrue(observed["configuration_applied"])
        self.assertEqual(unit.call_args_list,
                         [call(es.UNIT, None), call(es.UNIT, "stop"), call(es.UNIT, "start")])

    def test_start_reports_an_inactive_unit(self):
        with patch.object(es, "verify_configured_files", return_value={}), \
                patch.object(es, "configuration_applied", return_value=False), \
                patch.object(es, "bootstrap", side_effect=RuntimeError("authentication timeout")), \
                patch.object(es, "unit_observation", side_effect=[
                    {"active_state": "inactive"}, {"active_state": "active"},
                    {"active_state": "inactive"}]):
            with self.assertRaises(es.CheckFailure) as failure:
                es.execute(request("start", "node"))
        self.assertEqual(failure.exception.observation["stage"], "start")
        self.assertIn("not active", failure.exception.observation["configuration_error"])

    def test_status_requires_resolved_administrator_bootstrap(self):
        value = request("status", "node")
        with tempfile.TemporaryDirectory() as temporary:
            data = Path(temporary).resolve()
            with patch.object(es, "DATA", data), \
                    patch.object(es, "unit_observation", return_value={"active_state": "active"}):
                with self.assertRaises(RuntimeError):
                    es.execute(value)
                (data / "administrator.json").write_text(json.dumps({
                    "schema_version": 1, "cluster": "ambari_search",
                    "password_sha256": hashlib.sha256(b"private-test-secret").hexdigest()}))
                self.assertEqual(es.execute(value)["systemd"]["active_state"], "active")

    def test_preflight_requires_vm_max_map_count_and_disk_space(self):
        class FakePath:
            def __init__(self, value):
                self.value = value

            def is_file(self):
                return self.value == "/proc/sys/vm/max_map_count"

            def read_text(self):
                return "100\n"

        with patch.object(es, "Path", FakePath), \
                patch.object(es.shutil, "disk_usage",
                             return_value=SimpleNamespace(free=2 * 1024 ** 3)):
            with self.assertRaises(ValueError):
                es.preflight("/var/lib/elasticsearch/ambari/data")

        class GoodPath(FakePath):
            def read_text(self):
                return "262144\n"

        with patch.object(es, "Path", GoodPath), \
                patch.object(es.shutil, "disk_usage",
                             return_value=SimpleNamespace(free=2 * 1024 ** 3)):
            self.assertEqual(es.preflight("/var/lib/elasticsearch/ambari/data")["max_map_count"],
                             262144)
        with patch.object(es, "Path", GoodPath), \
                patch.object(es.shutil, "disk_usage", return_value=SimpleNamespace(free=1024)):
            with self.assertRaises(ValueError):
                es.preflight("/var/lib/elasticsearch/ambari/data")

    def test_installed_version_parses_the_pinned_binary_version(self):
        with patch.object(es, "installed", return_value={}), \
                patch.object(es.subprocess, "run", return_value=SimpleNamespace(
                    returncode=0, stdout="Version: 8.19.5, Build: tar/d6dd/2025-10-03, JVM: 25\n")):
            self.assertEqual(es.installed_version(), {"version": "8.19.5", "build": "tar/d6dd/2025-10-03"})
        with patch.object(es, "installed", return_value={}), \
                patch.object(es.subprocess, "run", return_value=SimpleNamespace(
                    returncode=0, stdout="Version: 9.5.4\n")):
            with self.assertRaises(ValueError):
                es.installed_version()

    def test_x86_64_archive_install_keeps_shared_platform_guard(self):
        original = verified_archive.require_platform
        with patch.object(elasticsearch_archive.platform, "system", return_value="Linux"), \
                patch.object(elasticsearch_archive.platform, "machine", return_value="aarch64"):
            with self.assertRaises(ValueError):
                elasticsearch_archive.install_archive("name")
        with patch.object(elasticsearch_archive.platform, "system", return_value="Linux"), \
                patch.object(elasticsearch_archive.platform, "machine", return_value="x86_64"), \
                patch.object(verified_archive, "install_archive", return_value="installed") as install:
            self.assertEqual(elasticsearch_archive.install_archive("name", "1"), "installed")
            install.assert_called_once_with("name", "1")
        self.assertIs(verified_archive.require_platform, original)

    def test_multi_node_topology_validation(self):
        hosts = ("search-a.test", "search-b.test", "search-c.test")
        state = es.settings(multi_parameters(hosts))
        self.assertEqual(state["mode"], "multi")
        self.assertEqual(state["hosts"], hosts)
        self.assertEqual(state["bootstrap_host"], hosts[0])
        with self.assertRaises(ValueError):
            es.settings(multi_parameters(("search-a.test", "search-b.test")))
        parameters = multi_parameters(hosts)
        parameters["tls_bundle"] = ""
        with self.assertRaises(ValueError):
            es.settings(parameters)
        parameters = multi_parameters(hosts)
        parameters["bootstrap_host"] = "foreign.test"
        with self.assertRaises(ValueError):
            es.settings(parameters)
        parameters = multi_parameters(hosts)
        bundle = json.loads(base64.b64decode(parameters["tls_bundle"]))
        del bundle["nodes"][hosts[2]]
        parameters["tls_bundle"] = base64.b64encode(json.dumps(bundle).encode()).decode()
        with self.assertRaises(ValueError):
            es.settings(parameters)

    def test_tls_bundle_validation(self):
        hosts = ("search-a.test", "search-b.test")
        bundle = json.loads(base64.b64decode(tls_bundle(hosts)))
        self.assertEqual(set(es._decode_bundle(tls_bundle(hosts))["nodes"]), set(hosts))
        for change in (
                {"schema_version": 2},
                {"ca_certificate": "not-a-certificate"},
                {"nodes": {}},
                {"nodes": {hosts[0]: {"certificate": CERT, "key": KEY, "http_certificate": CERT}}}):
            changed = copy.deepcopy(bundle)
            changed.update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                es._decode_bundle(base64.b64encode(json.dumps(changed).encode()).decode())
        with self.assertRaises(ValueError):
            es._decode_bundle("not-base64")

    def test_multi_node_configuration_renders_discovery_roles_and_shared_ca(self):
        hosts = ("search-a.test", "search-b.test", "search-c.test")
        tls = {"mode": "bundle", "certificate_sha256": "c" * 64,
               "transport_certificate_sha256": "t" * 64,
               "ca_certificate_sha256": "a" * 64, "bundle_sha256": "b" * 64}
        files, identity = es.configuration_files(multi_parameters(hosts), tls)
        yaml = files["elasticsearch.yml"]
        for expected in (
                '"node.name": "search-a.test"',
                '"transport.port": 9300',
                '"discovery.seed_hosts": ["search-a.test", "search-b.test", "search-c.test"]',
                '"node.roles": ["master", "data", "ingest"]',
                '"xpack.security.transport.ssl.verification_mode": "full"',
                '"xpack.security.transport.ssl.client_authentication": "required"',
                '"xpack.security.transport.ssl.key": "/etc/elasticsearch/ambari/transport.key"',
                '"xpack.security.transport.ssl.certificate": "/etc/elasticsearch/ambari/transport.crt"',
                '"xpack.security.transport.ssl.certificate_authorities": ["/etc/elasticsearch/ambari/ca.crt"]',
                '"xpack.security.http.ssl.certificate_authorities": ["/etc/elasticsearch/ambari/ca.crt"]'):
            self.assertIn(expected, yaml)
        self.assertNotIn('"discovery.type"', yaml)
        self.assertNotIn('"cluster.initial_master_nodes"', yaml)
        self.assertEqual(identity["hosts"], list(hosts))
        self.assertEqual(identity["mode"], "multi")
        self.assertEqual(identity["bootstrap_host"], hosts[0])
        self.assertEqual(identity["transport_certificate_sha256"], "t" * 64)

    def test_generated_certificate_bundle_is_validated_and_preserves_http_identity(self):
        hosts = ("search-a.test", "search-b.test", "search-c.test")
        openssl = shutil.which("openssl") or "/usr/bin/openssl"
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                            "-keyout", str(root / "ca.key"), "-out", str(root / "ca.crt"),
                            "-days", "2", "-subj", "/CN=ambari-es-test-ca"],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            entries = {}
            for host in hosts:
                subprocess.run([openssl, "req", "-new", "-newkey", "rsa:2048", "-nodes",
                                "-keyout", str(root / (host + ".key")),
                                "-out", str(root / (host + ".csr")),
                                "-subj", "/CN=" + host],
                               check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                extensions = root / (host + ".ext")
                extensions.write_text("subjectAltName=DNS:" + host + "\n"
                                      "extendedKeyUsage=serverAuth,clientAuth\n")
                subprocess.run([openssl, "x509", "-req", "-in", str(root / (host + ".csr")),
                                "-CA", str(root / "ca.crt"), "-CAkey", str(root / "ca.key"),
                                "-CAcreateserial", "-out", str(root / (host + ".crt")),
                                "-days", "2", "-sha256", "-extfile", str(extensions)],
                               check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                entries[host] = {"certificate": (root / (host + ".crt")).read_text(),
                                 "key": (root / (host + ".key")).read_text()}
            # Give the first host an independent HTTP-only identity, as node3 does today.
            subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                            "-keyout", str(root / "legacy.key"), "-out", str(root / "legacy.crt"),
                            "-days", "2", "-subj", "/CN=" + hosts[0],
                            "-addext", "subjectAltName=DNS:" + hosts[0]],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            entries[hosts[0]]["http_certificate"] = (root / "legacy.crt").read_text()
            entries[hosts[0]]["http_key"] = (root / "legacy.key").read_text()
            bundle = {"schema_version": 1,
                      "ca_certificate": (root / "ca.crt").read_text(), "nodes": entries}
            es._validate_bundle_certificates(bundle, hosts)
            encoded = base64.b64encode(json.dumps(bundle).encode()).decode()
            parameters = multi_parameters(hosts)
            parameters["tls_bundle"] = encoded
            state = es.settings(parameters)
            with tempfile.TemporaryDirectory() as configuration:
                conf = Path(configuration).resolve() / "conf"
                conf.mkdir()
                patched = {
                    "CONF": conf, "CA_CERT": conf / "ca.crt",
                    "TRANSPORT_KEY": conf / "transport.key",
                    "TRANSPORT_CERT": conf / "transport.crt",
                    "HTTP_TRUST": conf / "http-trust.crt",
                }
                with patch.multiple(es, **patched), \
                        patch.object(es.pwd, "getpwnam", return_value=SimpleNamespace(
                            pw_uid=os.getuid(), pw_gid=os.getgid())):
                    identity = es.prepare_tls(state)
                    self.assertEqual(identity["mode"], "bundle")
                    self.assertEqual((conf / "node.crt").read_text(),
                                     entries[hosts[0]]["http_certificate"])
                    self.assertNotEqual((conf / "node.crt").read_text(),
                                        (conf / "transport.crt").read_text())
                    self.assertIn(entries[hosts[0]]["http_certificate"],
                                  (conf / "http-trust.crt").read_text())
                    marker = json.loads((conf / "certificate.json").read_text())
                    self.assertEqual(marker["schema_version"], 2)
                    self.assertEqual(marker["bundle_sha256"], identity["bundle_sha256"])
                    self.assertEqual(es.tls_identity(state), identity)

    def test_multi_node_service_check_covers_every_node_and_peer_read(self):
        hosts = ("search-a.test", "search-b.test", "search-c.test")
        parameters = multi_parameters(hosts)
        fake = FakeElasticsearch(hosts, local=hosts[0], mode="multi")
        with patch.object(es, "verify_configuration", return_value="d" * 64), \
                patch.object(es, "authenticate"), \
                patch.object(es, "api", side_effect=fake):
            observed = es.check(request("check", "check", parameters))
        self.assertEqual(observed["mode"], "multi")
        self.assertEqual(observed["hosts"], list(hosts))
        self.assertEqual(observed["node_count"], 3)
        self.assertEqual(observed["master_node"], hosts[0])
        self.assertEqual(observed["reader"], hosts[1])
        for host in hosts:
            self.assertIn((host, "/", "GET"), fake.calls)
        down = FakeElasticsearch(hosts, local=hosts[0], mode="multi")
        down.fail_host = hosts[2]
        with patch.object(es, "verify_configuration", return_value="d" * 64), \
                patch.object(es, "authenticate"), \
                patch.object(es, "api", side_effect=down), self.assertRaises(
                    es.CheckFailure) as failure:
            es.check(request("check", "check", parameters))
        self.assertEqual(failure.exception.observation["stage"], "identity")
        self.assertEqual(failure.exception.observation["host"], hosts[2])
        yellow = FakeElasticsearch(hosts, local=hosts[0], mode="multi")
        yellow.health_status = "yellow"
        with patch.object(es, "verify_configuration", return_value="d" * 64), \
                patch.object(es, "authenticate"), \
                patch.object(es, "api", side_effect=yellow), self.assertRaises(
                    es.CheckFailure) as failure:
            es.check(request("check", "check", parameters))
        self.assertEqual(failure.exception.observation["stage"], "health")

    def test_bootstrap_options_follow_fresh_bootstrap_host_and_existing_data(self):
        hosts = ("search-a.test", "search-b.test", "search-c.test")
        state = es.settings(multi_parameters(hosts))
        with patch.object(es, "_data_bootstrapped", return_value=False):
            self.assertEqual(es._prepare_bootstrap_options(state),
                             "-Ecluster.initial_master_nodes=" + hosts[0] + "\n")
            join = es.settings(multi_parameters(hosts, local=hosts[1]))
            self.assertIsNone(es._prepare_bootstrap_options(join))
        with patch.object(es, "_data_bootstrapped", return_value=True):
            self.assertIsNone(es._prepare_bootstrap_options(state))
        single = es.settings(base_parameters())
        with patch.object(es, "_data_bootstrapped", return_value=False):
            self.assertIsNone(es._prepare_bootstrap_options(single))

    def test_bootstrap_only_changes_password_on_the_bootstrap_host(self):
        hosts = ("search-a.test", "search-b.test", "search-c.test")
        for local, expect_call in ((hosts[0], True), (hosts[1], False)):
            parameters = multi_parameters(hosts, local=local)
            with tempfile.TemporaryDirectory() as temporary:
                data = Path(temporary).resolve() / "data"
                data.mkdir()
                options = Path(temporary).resolve() / "bootstrap.options"
                options.write_text("-Ecluster.initial_master_nodes=" + hosts[0] + "\n")
                with patch.object(es, "DATA", data), patch.object(es, "BOOTSTRAP_OPTIONS", options), \
                        patch.object(es, "_data_bootstrapped", return_value=True), \
                        patch.object(es, "authenticate", return_value={}), \
                        patch.object(es, "api", return_value={}) as api_call:
                    observed = es.bootstrap(parameters)
                    self.assertEqual(observed["hosts"], list(hosts))
                    if expect_call:
                        api_call.assert_called_once_with(
                            local, 9200, "private-test-secret",
                            "/_security/user/elastic/_password", "POST",
                            {"password": "private-test-secret"})
                    else:
                        api_call.assert_not_called()
                    self.assertTrue((data / "administrator.json").is_file())
                    self.assertFalse(options.exists())
                    es.bootstrap(parameters)
                    if expect_call:
                        self.assertEqual(api_call.call_count, 1)

    def test_shared_files_match_repository_sources(self):
        manifest = json.loads((PACK / "shared-files.json").read_text())
        self.assertEqual(manifest["schema_version"], 1)
        for item in manifest["files"]:
            self.assertEqual(hashlib.sha256((ROOT / item["source"]).read_bytes()).hexdigest(),
                             item["digest"])
            self.assertTrue(item["target"].startswith(
                "extensions/ELASTICSEARCH/1.0/services/ELASTICSEARCH/package/scripts/"))

    def test_metadata_configuration_theme_and_quicklinks(self):
        base = PACK / "extensions/ELASTICSEARCH/1.0/services/ELASTICSEARCH"
        metadata = ElementTree.parse(str(base / "metainfo.xml"))
        self.assertEqual(metadata.findtext("services/service/name"), "ELASTICSEARCH")
        self.assertEqual(metadata.findtext("services/service/version"), "8.19.5")
        self.assertEqual(metadata.findtext("services/service/components/component/name"),
                         "ELASTICSEARCH_NODE")
        self.assertEqual(metadata.findtext("services/service/components/component/cardinality"), "1+")
        self.assertEqual(metadata.findtext("services/service/restartRequiredAfterChange"), "true")
        extension = ElementTree.parse(str(base.parent.parent / "metainfo.xml"))
        self.assertEqual(extension.findtext("prerequisites/min-stack-versions/stack/name"), "REDOOP")
        self.assertEqual(extension.findtext("prerequisites/min-stack-versions/stack/version"), "9.2.0")
        types = {path.stem: ElementTree.parse(str(path)).getroot()
                 for path in (base / "configuration").glob("*.xml")}
        self.assertEqual(set(types), {"elasticsearch-env", "elasticsearch-jvm",
                                      "elasticsearch-log4j2", "elasticsearch-settings"})
        declared = {item.text for item in metadata.findall(".//configuration-dependencies/config-type")}
        self.assertEqual(declared, set(types))
        properties = {item.findtext("name"): item for root in types.values()
                      for item in root.findall("property")}
        self.assertEqual(properties["admin_password"].findtext("property-type"), "PASSWORD")
        self.assertFalse(properties["admin_password"].findtext("value"))
        logging = types["elasticsearch-log4j2"].findtext("property/value")
        self.assertIn("rootLogger.level", logging)
        self.assertIn("appender.rolling.type", logging)
        self.assertIn("8.19.5", types["elasticsearch-settings"].findtext(
            "property/description") or "")
        self.assertIn("REDOOP", (PACK / "README.md").read_text())
        theme = json.loads((base / "themes/theme.json").read_text())["configuration"]
        placed = {item["config"] for item in theme["placement"]["configs"]}
        expected = {"elasticsearch-jvm/content", "elasticsearch-log4j2/content",
                    "elasticsearch-settings/content"} | {
                        "elasticsearch-env/" + name for name in
                        ("node_host", "cluster_name", "http_port", "transport_port",
                         "data_directory", "heap_size", "admin_password", "bootstrap_host",
                         "tls_bundle", "binary_url")}
        self.assertEqual(placed, expected)
        links = json.loads((base / "quicklinks/quicklinks.json").read_text())["configuration"]["links"]
        for link in links:
            self.assertEqual(link["component_name"], "ELASTICSEARCH_NODE")
            self.assertEqual(link["port"]["site"], "elasticsearch-env")
            self.assertIn(link["port"]["http_property"], properties)


if __name__ == "__main__":
    unittest.main()

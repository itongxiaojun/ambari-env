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
import io
import json
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "mpacks/skywalking"
SCRIPTS = PACK / "extensions/SKYWALKING/1.0/services/SKYWALKING/package/scripts"
METADATA = PACK / "extensions/SKYWALKING/1.0/services/SKYWALKING"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))

spec = importlib.util.spec_from_file_location("skywalking_runtime_test", str(SCRIPTS / "runtime.py"))
skywalking = importlib.util.module_from_spec(spec)
spec.loader.exec_module(skywalking)
ui_runtime = sys.modules["ui_runtime"]
import skywalking_ui_archive  # noqa: E402
from native_config import ConfigurationError  # noqa: E402

JDK = {"java_home": "/usr/lib/jvm/java-17-openjdk", "java_binary": "/usr/lib/jvm/java-17-openjdk/bin/java",
       "version": "17.0.21", "major": 17}
ADMIN_HASH = "$argon2id$v=19$m=19456,t=2,p=1$c2FsdHNhbHQ$c29tZWhhc2g"


def request(action="check", component=None):
    return {
        "schema_version": 1,
        "definition_snapshot": "a" * 64,
        "execution_id": "12345678-1234-4234-8234-123456789abc",
        "task_id": 5,
        "action": action,
        "parameters": {
            "component": component or ("check" if action == "check" else "server"),
            "hostname": "node1.ambari-cluster.local",
            "server_host": "node1.ambari-cluster.local",
            "rest_port": "12800",
            "grpc_port": "11800",
            "storage_host": "node2.ambari-cluster.local",
            "storage_port": "9200",
            "storage_protocol": "http",
            "storage_namespace": "skywalking",
            "storage_user": "",
            "storage_password": "",
            "storage_truststore_path": "",
            "storage_truststore_password": "",
            "java_home": "",
            "heap_size": "2g",
            "metaspace_size": "512m",
            "data_directory": "/var/lib/skywalking",
            "log_directory": "/var/log/skywalking",
            "source_url": "",
            "native_configs": {"schema_version": 1, "types": {
                "skywalking-oap-env": {"content": "SW_CORE_RECORD_DATA_TTL=3\n"},
                "skywalking-jvm": {"content": "-XX:+UseG1GC\n"},
            }},
        },
    }


def parameters(**overrides):
    value = request()["parameters"]
    value.update(overrides)
    return value


def ui_parameters(**overrides):
    value = parameters()
    value.update({
        "component": "ui",
        "ui_host": "node1.ambari-cluster.local",
        "ui_port": "8081",
        "ui_oap_query_url": "",
        "ui_oap_admin_url": "",
        "ui_admin_username": "admin",
        "ui_admin_password_hash": ADMIN_HASH,
        "ui_templates_mode": "live",
        "ui_session_ttl_minutes": "60",
        "ui_cookie_secure": "false",
        "ui_source_url": "",
        "ui_node_source_url": "",
    })
    value.update(overrides)
    return value


def service_parameters(hostname="node1.ambari-cluster.local",
                       ui_host="node1.ambari-cluster.local", **overrides):
    value = ui_parameters(component="check", hostname=hostname, **overrides)
    if ui_host is None:
        value.pop("ui_host", None)
    else:
        value["ui_host"] = ui_host
    return value


class SkyWalkingTests(unittest.TestCase):
    def test_runtime_constants_match_source_metadata(self):
        source = json.loads((PACK / "source.json").read_text())
        self.assertEqual(skywalking.VERSION, source["software_version"])
        self.assertEqual(skywalking.SOURCE_URL, source["source"]["url"])
        self.assertEqual(skywalking.SOURCE_SHA512, source["source"]["sha512"])
        self.assertEqual(skywalking.ARCHIVE_PREFIX, source["source"]["archive_prefix"])
        self.assertEqual(source["extension"], "SKYWALKING/1.0")
        self.assertEqual(source["service"], "SKYWALKING")
        self.assertEqual(source["component"], "SKYWALKING_SERVER")
        self.assertEqual(source["components"], ["SKYWALKING_SERVER", "SKYWALKING_UI"])
        self.assertEqual(source["jdk"]["selected_major"], 17)
        self.assertEqual(source["topology"], "SINGLE_OAP")
        self.assertEqual(source["validation_status"], "IMPLEMENTED_PENDING_ACCEPTANCE")
        self.assertIn("SkyWalking UI", source["quicklinks"])

    def test_mpack_manifest_is_registered_in_release_index(self):
        manifest = json.loads((PACK / "mpack.json").read_text())
        release = json.loads((ROOT / "release.json").read_text())
        self.assertEqual(manifest["name"], "skywalking")
        self.assertEqual(manifest["version"], "1.1.0.1")
        self.assertEqual(release["packs"]["skywalking"],
                         {"path": "mpacks/skywalking", "version": "1.1.0.1"})

    def test_shared_files_match_their_digests(self):
        manifest = json.loads((PACK / "shared-files.json").read_text())
        self.assertTrue(manifest["files"])
        for entry in manifest["files"]:
            data = (ROOT / entry["source"]).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), entry["digest"], entry["source"])
            self.assertTrue(entry["target"].startswith(
                "extensions/SKYWALKING/1.0/services/SKYWALKING/package/scripts/"))

    def test_service_metadata_config_types_and_component(self):
        document = ElementTree.parse(str(METADATA / "metainfo.xml")).getroot()
        service = document.find("./services/service")
        self.assertEqual(service.findtext("name"), "SKYWALKING")
        components = service.findall("./components/component")
        self.assertEqual([item.findtext("name") for item in components],
                         ["SKYWALKING_SERVER", "SKYWALKING_UI"])
        self.assertEqual([item.findtext("cardinality") for item in components], ["1", "1"])
        dependencies = {item.text for item in service.findall("./configuration-dependencies/config-type")}
        self.assertEqual(dependencies, {"skywalking-env", "skywalking-oap-env", "skywalking-jvm"})
        self.assertIsNotNone(components[0].find("./commandScript/script"))
        self.assertIsNotNone(components[0].find("./customCommands/customCommand"))
        quicklinks = service.findall("./quickLinksConfigurations/quickLinksConfiguration")
        self.assertEqual([item.findtext("fileName") for item in quicklinks], ["quicklinks.json"])

    def test_quicklinks_expose_ui(self):
        document = json.loads((METADATA / "quicklinks/quicklinks.json").read_text())
        configuration = document["configuration"]
        self.assertEqual(configuration["protocol"]["type"], "http")
        self.assertEqual(len(configuration["links"]), 1)
        link = configuration["links"][0]
        self.assertEqual(link["name"], "skywalking-ui")
        self.assertEqual(link["label"], "SkyWalking UI")
        self.assertEqual(link["component_name"], "SKYWALKING_UI")
        self.assertEqual(link["url"], "%@://%@:%@/")
        self.assertEqual(link["port"], {
            "http_property": "ui_port",
            "http_default_port": "8081",
            "regex": r"^(\d+)$",
            "site": "skywalking-env",
        })
        self.assertEqual(link["requires_user_name"], "false")

    def test_configuration_xml_is_well_formed_and_has_no_default_secret(self):
        env = ElementTree.parse(str(METADATA / "configuration/skywalking-env.xml")).getroot()
        names = {item.findtext("name") for item in env.findall("property")}
        self.assertIn("rest_port", names)
        self.assertIn("storage_password", names)
        for name in ("ui_port", "ui_admin_username", "ui_admin_password_hash",
                     "ui_templates_mode", "ui_session_ttl_minutes", "ui_cookie_secure",
                     "ui_source_url", "ui_node_source_url"):
            self.assertIn(name, names)
        password = [item for item in env.findall("property")
                    if item.findtext("name") == "storage_password"][0]
        self.assertEqual(password.findtext("property-type"), "PASSWORD")
        self.assertEqual(password.findtext("value"), "")
        admin_hash = [item for item in env.findall("property")
                      if item.findtext("name") == "ui_admin_password_hash"][0]
        self.assertEqual(admin_hash.findtext("property-type"), "PASSWORD")
        self.assertEqual(admin_hash.findtext("value"), "")
        for name in ("skywalking-oap-env.xml", "skywalking-jvm.xml"):
            document = ElementTree.parse(str(METADATA / "configuration" / name)).getroot()
            self.assertEqual(document.find("./property/name").text, "content")

    def test_settings_rejects_bad_ports_hosts_paths_heaps_and_storage(self):
        base = request()["parameters"]
        changes = [
            {"component": "other"},
            {"component": "server", "hostname": "foreign.host"},
            {"rest_port": "0"},
            {"rest_port": "65536"},
            {"grpc_port": "abc"},
            {"grpc_port": "12800"},
            {"storage_host": ""},
            {"storage_port": "0"},
            {"storage_protocol": "ftp"},
            {"storage_namespace": "bad namespace"},
            {"storage_user": "elastic"},
            {"storage_truststore_path": "/etc/skywalking/ambari/es-truststore.jks"},
            {"storage_truststore_path": "/tmp/es-truststore.jks",
             "storage_truststore_password": "changeit"},
            {"heap_size": "2gb"},
            {"metaspace_size": "0m"},
            {"java_home": "/tmp/jdk"},
            {"data_directory": "/tmp/skywalking"},
            {"log_directory": "/tmp/skywalking"},
        ]
        for change in changes:
            with self.subTest(change=change), self.assertRaises(ValueError):
                skywalking.settings(dict(base, **change))
        self.assertEqual(skywalking.settings(parameters(java_home="/usr/lib/jvm/java-17-openjdk"))["java_home"],
                         Path("/usr/lib/jvm/java-17-openjdk"))

    def test_check_role_may_run_on_another_host(self):
        base = request()["parameters"]
        value = dict(base, component="check", hostname="node3.ambari-cluster.local")
        self.assertEqual(skywalking.settings(value)["role"], "check")
        with self.assertRaises(ValueError):
            skywalking.settings(dict(base, component="server", hostname="node3.ambari-cluster.local"))

    def test_extra_environment_parses_content_and_rejects_reserved(self):
        self.assertEqual(skywalking.extra_environment(parameters()),
                         {"SW_CORE_RECORD_DATA_TTL": "3"})
        with self.assertRaises(ConfigurationError):
            skywalking.extra_environment(parameters(native_configs={
                "schema_version": 1, "types": {"skywalking-oap-env": {"content": "SW_STORAGE=mysql\n"}}}))
        with self.assertRaises(ConfigurationError):
            skywalking.extra_environment(parameters(native_configs={
                "schema_version": 1, "types": {"skywalking-oap-env": {"content": "not an assignment\n"}}}))

    def test_environment_map_contains_managed_storage_and_listener(self):
        current = skywalking.settings(parameters(storage_user="elastic", storage_password="s3cr3t-value"))
        environment = skywalking.environment_map(parameters(
            storage_user="elastic", storage_password="s3cr3t-value"), current, JDK)
        self.assertEqual(environment["SW_STORAGE"], "elasticsearch")
        self.assertEqual(environment["SW_STORAGE_ES_CLUSTER_NODES"],
                         "node2.ambari-cluster.local:9200")
        self.assertEqual(environment["SW_CORE_REST_PORT"], "12800")
        self.assertEqual(environment["SW_CORE_GRPC_PORT"], "11800")
        self.assertEqual(environment["SW_ES_SECRETS_MANAGEMENT_FILE"], str(skywalking.SECRETS))
        self.assertIn("-Xmx2g", environment["JAVA_OPTS"])
        self.assertIn("-XX:+UseG1GC", environment["JAVA_OPTS"])
        self.assertNotIn("s3cr3t-value", json.dumps(environment))

    def test_truststore_is_passed_by_path_and_password_stays_in_secrets(self):
        base = parameters(storage_truststore_path="/etc/skywalking/ambari/es-truststore.jks",
                          storage_truststore_password="trust-secret")
        current = skywalking.settings(base)
        environment = skywalking.environment_map(base, current, JDK)
        self.assertEqual(environment["SW_STORAGE_ES_SSL_JKS_PATH"],
                         "/etc/skywalking/ambari/es-truststore.jks")
        self.assertNotIn("trust-secret", json.dumps(environment))
        secrets = skywalking.storage_secrets(current)
        self.assertIn("trustStorePass=trust-secret", secrets)
        with patch.object(skywalking, "jdk_info", return_value=JDK):
            runtime = skywalking.runtime_configuration(base)[2]
        self.assertNotIn("trust-secret", json.dumps(runtime))
        self.assertEqual(runtime["storage_truststore"], "/etc/skywalking/ambari/es-truststore.jks")

    def test_runtime_configuration_digest_tracks_storage_and_hides_password(self):
        with patch.object(skywalking, "jdk_info", return_value=JDK):
            first = skywalking.runtime_configuration(parameters(storage_user="elastic",
                                                                storage_password="s3cr3t-value"))
            second = skywalking.runtime_configuration(parameters(storage_user="elastic",
                                                                 storage_password="s3cr3t-value",
                                                                 storage_namespace="other"))
        self.assertNotEqual(first[2]["configuration_sha256"], second[2]["configuration_sha256"])
        self.assertNotIn("s3cr3t-value", json.dumps(first[2]))
        self.assertIn("password=s3cr3t-value", first[4])
        self.assertTrue(first[2]["storage_authenticated"])

    def test_configuration_marker_detects_saved_but_unapplied_configuration(self):
        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary) / "runtime.json"
            marker = Path(temporary) / "started.json"
            runtime.write_text('{"a": 1}')
            with patch.object(skywalking, "RUNTIME", runtime), patch.object(skywalking, "MARKER", marker):
                self.assertFalse(skywalking.configuration_applied())
                marker.write_text(json.dumps({"schema_version": 1, "runtime_sha256": hashlib.sha256(
                    runtime.read_bytes()).hexdigest()}))
                self.assertTrue(skywalking.configuration_applied())
                runtime.write_text('{"a": 2}')
                self.assertFalse(skywalking.configuration_applied())

    def test_java_version_parsing(self):
        self.assertEqual(skywalking.java_version_parts('java version "1.8.0_402"'), ("1.8.0_402", 8))
        self.assertEqual(skywalking.java_version_parts('openjdk version "17.0.21" 2026-01-20'),
                         ("17.0.21", 17))
        with self.assertRaises(ValueError):
            skywalking.java_version_parts("not java")

    def test_archive_required_files_are_relative_and_pinned(self):
        for name in skywalking.REQUIRED:
            self.assertFalse(Path(name).is_absolute())
            self.assertNotIn("..", Path(name).parts)
        self.assertIn("bin/oapService.sh", skywalking.REQUIRED)
        self.assertIn("config/application.yml", skywalking.REQUIRED)

    def test_ui_runtime_constants_match_source_metadata(self):
        source = json.loads((PACK / "source.json").read_text())
        ui = source["ui"]
        self.assertTrue(ui["included"])
        self.assertEqual(ui["component"], "SKYWALKING_UI")
        self.assertEqual(ui_runtime.VERSION, ui["software_version"])
        self.assertEqual(ui_runtime.SOURCE_URL, ui["source"]["url"])
        self.assertEqual(ui_runtime.SOURCE_SHA512, ui["source"]["sha512"])
        self.assertEqual(ui_runtime.ARCHIVE_PREFIX, ui["source"]["archive_prefix"])
        self.assertEqual(ui_runtime.NODE_VERSION, ui["node"]["version"])
        self.assertEqual(ui_runtime.NODE_SOURCE_URL, ui["node"]["source"]["url"])
        self.assertEqual(ui_runtime.NODE_SHA512, ui["node"]["source"]["sha512"])
        self.assertEqual(ui_runtime.NODE_SHA256, ui["node"]["source"]["sha256"])
        self.assertEqual(ui_runtime.NODE_ARCHIVE_PREFIX, ui["node"]["source"]["archive_prefix"])
        self.assertIn(skywalking_ui_archive.SKIPPED_SYMLINK, ui["archive_notes"])
        self.assertIn(skywalking_ui_archive.SKIPPED_TARGET, ui["archive_notes"])

    def test_ui_settings_derive_oap_urls_and_validate_overrides(self):
        current = ui_runtime.settings(ui_parameters())
        self.assertEqual(current["ui_host"], "node1.ambari-cluster.local")
        self.assertEqual(current["ui_port"], 8081)
        self.assertEqual(current["oap_query_url"], "http://node1.ambari-cluster.local:12800")
        self.assertEqual(current["oap_admin_url"], "http://node1.ambari-cluster.local:17128")
        self.assertEqual(current["templates_mode"], "live")
        self.assertEqual(current["session_ttl_minutes"], 60)
        self.assertFalse(current["cookie_secure"])
        self.assertEqual(current["admin_username"], "admin")
        override = ui_runtime.settings(ui_parameters(
            ui_oap_query_url="https://oap.example:19200/",
            ui_oap_admin_url="http://oap.example:27128/",
            ui_cookie_secure="true",
            ui_templates_mode="readonly",
            ui_session_ttl_minutes="240",
        ))
        self.assertEqual(override["oap_query_url"], "https://oap.example:19200")
        self.assertEqual(override["oap_admin_url"], "http://oap.example:27128")
        self.assertTrue(override["cookie_secure"])
        self.assertEqual(override["templates_mode"], "readonly")
        self.assertEqual(override["session_ttl_minutes"], 240)
        remote = ui_runtime.settings(ui_parameters(
            hostname="node2.ambari-cluster.local",
            ui_host="node2.ambari-cluster.local",
            server_host="node1.ambari-cluster.local",
        ), local=False)
        self.assertEqual(remote["hostname"], "node2.ambari-cluster.local")
        with self.assertRaises(ValueError):
            ui_runtime.settings(ui_parameters(hostname="node2.ambari-cluster.local"))

    def test_ui_settings_rejects_bad_values(self):
        base = ui_parameters()
        changes = [
            {"hostname": "node2.ambari-cluster.local"},
            {"ui_port": "0"},
            {"ui_port": "12800"},
            {"ui_port": "11800"},
            {"ui_port": "17128"},
            {"ui_port": "17129"},
            {"ui_oap_query_url": "ftp://oap.example:12800"},
            {"ui_oap_query_url": "http://oap.example:12800/path"},
            {"ui_oap_query_url": "http://user:pass@oap.example:12800"},
            {"ui_oap_admin_url": "http://oap.example:17128?x=1"},
            {"ui_admin_username": "bad user"},
            {"ui_admin_password_hash": "plaintext"},
            {"ui_templates_mode": "other"},
            {"ui_session_ttl_minutes": "0"},
            {"ui_session_ttl_minutes": "10081"},
            {"ui_session_ttl_minutes": "abc"},
            {"ui_cookie_secure": "maybe"},
            {"ui_source_url": "http://mirror.example/horizon-ui.tar.gz"},
            {"ui_node_source_url": "http://mirror.example/node.tar.gz"},
        ]
        for change in changes:
            with self.subTest(change=change), self.assertRaises(ValueError):
                ui_runtime.settings(dict(base, **change))
        with self.assertRaises(ValueError):
            ui_runtime.settings(ui_parameters(ui_admin_password_hash=""))
        empty = ui_runtime.settings(ui_parameters(ui_admin_password_hash=""), require_auth=False)
        self.assertEqual(empty["admin_password_hash"], "")
        with self.assertRaises(ValueError):
            ui_runtime.build_configuration(empty)

    def test_ui_configuration_is_deterministic_and_hides_admin_hash(self):
        _current, config_text, runtime = ui_runtime.runtime_configuration(ui_parameters())
        document = json.loads(config_text)
        self.assertEqual(document["server"], {"host": "0.0.0.0", "port": 8081})
        self.assertEqual(document["templates"]["mode"], "live")
        self.assertEqual(document["oap"]["queryUrl"], "http://node1.ambari-cluster.local:12800")
        self.assertEqual(document["oap"]["adminUrl"], "http://node1.ambari-cluster.local:17128")
        users = document["auth"]["local"]["users"]
        self.assertEqual(users[0]["username"], "admin")
        self.assertEqual(users[0]["passwordHash"], ADMIN_HASH)
        self.assertEqual(users[0]["roles"], ["admin"])
        self.assertEqual(document["session"], {"ttlMinutes": 60, "cookieSecure": False})
        self.assertEqual(runtime["config_sha256"],
                         hashlib.sha256(config_text.encode("utf-8")).hexdigest())
        self.assertNotIn(ADMIN_HASH, json.dumps(runtime, sort_keys=True))
        _current_again, config_again, runtime_again = ui_runtime.runtime_configuration(ui_parameters())
        self.assertEqual(config_text, config_again)
        self.assertEqual(runtime, runtime_again)
        _current_changed, config_changed, runtime_changed = ui_runtime.runtime_configuration(
            ui_parameters(ui_session_ttl_minutes="120"))
        self.assertNotEqual(config_text, config_changed)
        self.assertNotEqual(runtime["config_sha256"], runtime_changed["config_sha256"])

    def test_ui_configuration_marker_detects_unapplied_configuration(self):
        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary) / "runtime.json"
            marker = Path(temporary) / "started.json"
            runtime.write_text('{"a": 1}')
            with patch.object(ui_runtime, "RUNTIME", runtime), patch.object(ui_runtime, "MARKER", marker):
                self.assertFalse(ui_runtime.configuration_applied())
                marker.write_text(json.dumps({"schema_version": 1, "runtime_sha256": hashlib.sha256(
                    runtime.read_bytes()).hexdigest()}))
                self.assertTrue(ui_runtime.configuration_applied())
                runtime.write_text('{"a": 2}')
                self.assertFalse(ui_runtime.configuration_applied())

    def test_ui_archive_manifest_is_relative_and_pinned(self):
        for name in ui_runtime.REQUIRED + ui_runtime.NODE_REQUIRED:
            self.assertFalse(Path(name).is_absolute())
            self.assertNotIn("..", Path(name).parts)
        self.assertIn("server.js", ui_runtime.REQUIRED)
        self.assertIn("bin/node", ui_runtime.NODE_REQUIRED)
        self.assertEqual(len(ui_runtime.SOURCE_SHA512), 128)
        self.assertEqual(len(ui_runtime.NODE_SHA512), 128)
        self.assertEqual(len(ui_runtime.NODE_SHA256), 64)

    def test_oap_admin_health_accepts_large_live_template_response(self):
        class FakeResponse:
            status = 200

            def __init__(self, body):
                self.body = body

            def read(self, size=-1):
                if size is None or size < 0:
                    return self.body
                return self.body[:size]

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        class FakeOpener:
            def __init__(self, response):
                self.response = response

            def open(self, request, timeout=None):
                return self.response

        payload = b"x" * (ui_runtime.MAX_RESPONSE + 1024)
        with patch.object(ui_runtime.urllib.request, "build_opener",
                          return_value=FakeOpener(FakeResponse(payload))):
            result = ui_runtime.oap_admin_health({"oap_admin_url": "http://oap.example:17128"}, timeout=3)
        self.assertEqual(result["status"], 200)
        with patch.object(ui_runtime.urllib.request, "build_opener",
                          return_value=FakeOpener(FakeResponse(payload))),                     self.assertRaises(ConfigurationError):
            ui_runtime._http_get("http://oap.example:17128/healthcheck", 3, "large health probe")

    def test_service_check_orchestrates_oap_and_ui_across_hosts(self):
        with patch.object(skywalking, "check_oap_local", return_value={"marker": "oap-local"}) as local_check,                 patch.object(skywalking, "check_oap_remote") as remote_check,                 patch.object(ui_runtime, "check_oap_endpoints", return_value={"marker": "oap-for-ui"}) as endpoints,                 patch.object(ui_runtime, "check_local", return_value={"marker": "ui-local"}) as ui_local,                 patch.object(ui_runtime, "check_remote", return_value={"marker": "ui-remote"}) as ui_remote:
            result = skywalking.service_check(service_parameters())
            self.assertEqual(result["oap"], {"marker": "oap-local"})
            self.assertEqual(result["ui"], {"marker": "ui-local"})
            self.assertEqual(result["oap_for_ui"], {"marker": "oap-for-ui"})
            local_check.assert_called_once()
            remote_check.assert_not_called()
            endpoints.assert_called_once()
            ui_local.assert_called_once()
            ui_remote.assert_not_called()
        with patch.object(skywalking, "check_oap_local", return_value={"marker": "oap-local"}) as local_check,                 patch.object(skywalking, "check_oap_remote") as remote_check,                 patch.object(ui_runtime, "check_oap_endpoints", return_value={"marker": "oap-for-ui"}) as endpoints,                 patch.object(ui_runtime, "check_local") as ui_local,                 patch.object(ui_runtime, "check_remote", return_value={"marker": "ui-remote"}) as ui_remote:
            result = skywalking.service_check(service_parameters(ui_host="node2.ambari-cluster.local"))
            self.assertEqual(result["oap"], {"marker": "oap-local"})
            self.assertEqual(result["ui"], {"marker": "ui-remote"})
            local_check.assert_called_once()
            remote_check.assert_not_called()
            endpoints.assert_called_once()
            ui_local.assert_not_called()
            ui_remote.assert_called_once()
        with patch.object(skywalking, "check_oap_local") as local_check,                 patch.object(skywalking, "check_oap_remote", return_value={"marker": "oap-remote"}) as remote_check,                 patch.object(ui_runtime, "check_oap_endpoints", return_value={"marker": "oap-for-ui"}) as endpoints,                 patch.object(ui_runtime, "check_local", return_value={"marker": "ui-local"}) as ui_local,                 patch.object(ui_runtime, "check_remote") as ui_remote:
            result = skywalking.service_check(service_parameters(
                hostname="node2.ambari-cluster.local", ui_host="node2.ambari-cluster.local"))
            self.assertEqual(result["oap"], {"marker": "oap-remote"})
            self.assertEqual(result["ui"], {"marker": "ui-local"})
            local_check.assert_not_called()
            remote_check.assert_called_once()
            endpoints.assert_called_once()
            ui_local.assert_called_once()
            ui_remote.assert_not_called()
        with patch.object(skywalking, "check_oap_local", return_value={"marker": "oap-local"}) as local_check,                 patch.object(skywalking, "check_oap_remote") as remote_check,                 patch.object(ui_runtime, "check_oap_endpoints") as endpoints,                 patch.object(ui_runtime, "check_local") as ui_local,                 patch.object(ui_runtime, "check_remote") as ui_remote:
            result = skywalking.service_check(service_parameters(ui_host=None))
            self.assertEqual(result["oap"], {"marker": "oap-local"})
            self.assertIsNone(result["ui_host"])
            local_check.assert_called_once()
            remote_check.assert_not_called()
            endpoints.assert_not_called()
            ui_local.assert_not_called()
            ui_remote.assert_not_called()

    def test_oap_runtime_dispatches_ui_component_actions(self):
        with patch.object(ui_runtime, "execute", return_value={"dispatched": True}) as execute:
            self.assertEqual(skywalking.execute(request("status", component="ui")),
                             {"dispatched": True})
            execute.assert_called_once()

    def test_ui_archive_extractor_skips_only_the_known_dangling_symlink(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            archive = root / "horizon-ui.tar.gz"
            with tarfile.open(str(archive), "w:gz") as source:
                data = tarfile.TarInfo("pkg/server.js")
                payload = b"server"
                data.size = len(payload)
                data.mode = 0o644
                source.addfile(data, io.BytesIO(payload))
                link = tarfile.TarInfo("pkg/server-link")
                link.type = tarfile.SYMTYPE
                link.linkname = "server.js"
                source.addfile(link)
                skipped = tarfile.TarInfo("pkg/" + skywalking_ui_archive.SKIPPED_SYMLINK)
                skipped.type = tarfile.SYMTYPE
                skipped.linkname = skywalking_ui_archive.SKIPPED_TARGET
                source.addfile(skipped)
            target = root / "installed"
            skywalking_ui_archive.extract(archive, target, "pkg")
            self.assertTrue((target / "server.js").is_file())
            self.assertTrue((target / "server-link").is_symlink())
            self.assertFalse((target / skywalking_ui_archive.SKIPPED_SYMLINK).exists())
            self.assertFalse((target / skywalking_ui_archive.SKIPPED_SYMLINK).is_symlink())
            for index, link_target in enumerate(("../../../../outside", "etc/passwd")):
                bad = root / ("bad-%d.tar.gz" % index)
                with tarfile.open(str(bad), "w:gz") as source:
                    name = "pkg/" + skywalking_ui_archive.SKIPPED_SYMLINK
                    if index:
                        name = "pkg/escaped-link"
                    entry = tarfile.TarInfo(name)
                    entry.type = tarfile.SYMTYPE
                    entry.linkname = link_target
                    source.addfile(entry)
                with self.subTest(link=name, target=link_target), self.assertRaises(ValueError):
                    skywalking_ui_archive.extract(bad, root / ("out-%d" % index), "pkg")


if __name__ == "__main__":
    unittest.main()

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

import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "mpacks/seatunnel"
BASE = PACK / "extensions/SEATUNNEL/1.0/services/SEATUNNEL"
SCRIPTS = BASE / "package/scripts"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))
import seatunnel_config as cfg  # noqa: E402


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runtime = load("seatunnel_runtime_test", SCRIPTS / "runtime.py")
archive = load("seatunnel_archive_test", SCRIPTS / "seatunnel_archive.py")
JDK = {
    "java_home": "/usr/lib/jvm/java-17-openjdk",
    "java_binary": "/usr/lib/jvm/java-17-openjdk/bin/java",
    "version": "17.0.21",
    "major": 17,
}
EXECUTION = "12345678-1234-4234-8234-123456789abc"
API_PASSWORD = "LabSeatunnel-2026"
HOSTS = "node1.ambari-cluster.local,node2.ambari-cluster.local"


def property_content(name):
    root = ElementTree.parse(BASE / "configuration" / (name + ".xml")).getroot()
    return root.findtext("property/value")


def parameters(**overrides):
    values = {
        "component": "server",
        "hostname": "node1.ambari-cluster.local",
        "server_hosts": HOSTS,
        "http_port": "18081",
        "hazelcast_port": "5801",
        "data_directory": "/var/lib/ambari-seatunnel",
        "checkpoint_directory": "",
        "jvm_min_mb": "1024",
        "jvm_max_mb": "2048",
        "java_home": "",
        "source_url": "",
        "api_enable_basic_auth": "true",
        "api_username": "admin",
        "api_password": API_PASSWORD,
        "cluster_name": "seatunnel",
        "backup_count": "",
        "job_history_expire_minutes": "1440",
    }
    values.update(overrides)
    return values


def values(**overrides):
    return cfg.settings(parameters(**overrides))


def rendered(**overrides):
    current = values(**overrides)
    files, digest = cfg.render_configuration(current, JDK)
    return current, files, digest


def workers_for(current, digest):
    return [
        {"address": host + ":5801",
         "tags": {"ambari_host": host, "ambari_config_sha256": digest}}
        for host in current["server_hosts"]
    ]


class SeaTunnelMetadataTests(unittest.TestCase):
    def test_manifest_source_release_and_metadata(self):
        manifest = json.loads((PACK / "mpack.json").read_text())
        source = json.loads((PACK / "source.json").read_text())
        release = json.loads((ROOT / "release.json").read_text())["packs"]["seatunnel"]
        self.assertEqual(release, {"path": "mpacks/seatunnel", "version": "1.0.0.1"})
        self.assertEqual(manifest["name"], "seatunnel")
        self.assertEqual(manifest["version"], "1.0.0.1")
        self.assertEqual(manifest["artifacts"][0]["type"], "extension-definitions")
        self.assertEqual(source["service"], "SEATUNNEL")
        self.assertEqual(source["component"], "SEATUNNEL_SERVER")
        self.assertEqual(source["extension"], "SEATUNNEL/1.0")
        self.assertEqual(source["software_version"], cfg.VERSION)
        self.assertEqual(source["source"]["sha512"], cfg.SOURCE_SHA512)
        self.assertEqual(source["source"]["sha256"], cfg.SOURCE_SHA256)
        self.assertEqual(source["source"]["size_bytes"], cfg.ARCHIVE_SIZE)
        self.assertEqual(source["source"]["archive_prefix"], cfg.ARCHIVE_PREFIX)
        self.assertEqual(sorted(source["source"]["required_files"]),
                         sorted(cfg.REQUIRED_FILES))
        self.assertEqual(source["validation_status"], "IMPLEMENTED_PENDING_ACCEPTANCE")

        metadata = ElementTree.parse(BASE / "metainfo.xml").getroot()
        service = metadata.find("services/service")
        self.assertEqual(service.findtext("name"), "SEATUNNEL")
        self.assertEqual(service.findtext("version"), "3.1.0")
        components = {part.findtext("name"): part for part in service.findall("components/component")}
        self.assertEqual(set(components), {"SEATUNNEL_SERVER"})
        self.assertEqual(components["SEATUNNEL_SERVER"].findtext("cardinality"), "1+")
        self.assertEqual(components["SEATUNNEL_SERVER"].findtext("category"), "MASTER")
        scripts = [part.findtext("name") for part in components["SEATUNNEL_SERVER"].findall("customCommands/customCommand")]
        self.assertIn("VERSION_CHECK", scripts)
        self.assertIn("SMOKE_TEST", scripts)
        self.assertEqual(service.findtext("configuration-dependencies/config-type"), "seatunnel-env")

        config = ElementTree.parse(BASE / "configuration/seatunnel-env.xml").getroot()
        properties = {item.findtext("name"): item for item in config.findall("property")}
        self.assertEqual(properties["http_port"].findtext("value"), "18081")
        self.assertEqual(properties["api_enable_basic_auth"].findtext("value"), "true")
        self.assertEqual(properties["api_password"].findtext("property-type"), "PASSWORD")
        self.assertFalse(properties["api_password"].findtext("value"))
        theme = json.loads((BASE / "themes/theme.json").read_text())["configuration"]
        self.assertEqual({item["config"] for item in theme["placement"]["configs"]},
                         {"seatunnel-env/" + name for name in properties})
        self.assertIn({"config": "seatunnel-env/api_password",
                       "widget": {"type": "password"}}, theme["widgets"])
        links = json.loads((BASE / "quicklinks/quicklinks.json").read_text())["configuration"]["links"]
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["component_name"], "SEATUNNEL_SERVER")
        self.assertEqual(links[0]["port"]["site"], "seatunnel-env")
        self.assertEqual(links[0]["port"]["http_property"], "http_port")

    def test_shared_file_digests_match_the_repository(self):
        manifest = json.loads((PACK / "shared-files.json").read_text())
        self.assertEqual(manifest["schema_version"], 1)
        for item in manifest["files"]:
            with self.subTest(source=item["source"]):
                self.assertEqual(
                    hashlib.sha256((ROOT / item["source"]).read_bytes()).hexdigest(),
                    item["digest"],
                )


class SeaTunnelConfigurationTests(unittest.TestCase):
    def test_settings_defaults_and_derived_values(self):
        current = values()
        self.assertEqual(current["server_hosts"], ["node1.ambari-cluster.local",
                                                    "node2.ambari-cluster.local"])
        self.assertEqual(current["http_port"], 18081)
        self.assertEqual(current["hazelcast_port"], 5801)
        self.assertEqual(current["checkpoint_directory"],
                         "/var/lib/ambari-seatunnel/checkpoint")
        self.assertEqual(current["backup_count"], 1)
        self.assertEqual(current["source_url"], cfg.SOURCE_URL)
        single = values(server_hosts="node1.ambari-cluster.local")
        self.assertEqual(single["backup_count"], 0)
        check = values(component="check", hostname="node3.ambari-cluster.local")
        self.assertEqual(check["server_hosts"], current["server_hosts"])
        no_auth = values(api_enable_basic_auth="false", api_password="")
        self.assertFalse(no_auth["api_enable_basic_auth"])
        mirror = values(source_url="http://192.168.100.103:8081/repository/raw/seatunnel.tar.gz")
        self.assertEqual(mirror["source_url"],
                         "http://192.168.100.103:8081/repository/raw/seatunnel.tar.gz")

    def test_settings_reject_invalid_parameters(self):
        rejected = [
            {"server_hosts": ""}, {"server_hosts": "bad host"},
            {"server_hosts": "node1.ambari-cluster.local,node1.ambari-cluster.local"},
            {"hostname": "node3.ambari-cluster.local"},
            {"http_port": "0"}, {"http_port": "65536"}, {"http_port": "abc"},
            {"http_port": "5801"},
            {"jvm_min_mb": "128"}, {"jvm_max_mb": "512"},
            {"java_home": "/tmp/jdk"}, {"java_home": "/usr/lib/jvm"},
            {"data_directory": "/tmp/seatunnel"},
            {"checkpoint_directory": "/var/lib"},
            {"source_url": "ftp://mirror.example.test/seatunnel.tar.gz"},
            {"source_url": "https://mirror.example.test/seatunnel.zip"},
            {"source_url": "https://user:pass@mirror.example.test/seatunnel.tar.gz"},
            {"source_url": "https://mirror.example.test/seatunnel.tar.gz?x=1"},
            {"api_enable_basic_auth": "maybe"},
            {"api_password": ""}, {"api_password": "short"},
            {"api_password": "admin"}, {"api_password": "line\nbreak"},
            {"api_username": "bad user"},
            {"cluster_name": "bad name"},
            {"backup_count": "2"}, {"backup_count": "-1"},
            {"job_history_expire_minutes": "0"},
            {"component": "unexpected"},
        ]
        for change in rejected:
            with self.subTest(change=change), self.assertRaises(Exception):
                cfg.settings(parameters(**change))

    def test_render_native_yaml_membership_tags_and_secret_placement(self):
        current, files, digest = rendered()
        self.assertRegex(digest, r"^[0-9a-f]{64}$")
        self.assertEqual(current["api_password"], API_PASSWORD)
        self.assertIn(API_PASSWORD, files["seatunnel.yaml"])
        for name in ("hazelcast.yaml", "jvm_options", "seatunnel-env.sh"):
            self.assertNotIn(API_PASSWORD, files[name])
        self.assertNotIn(API_PASSWORD, digest)
        self.assertIn("enable-basic-auth: true", files["seatunnel.yaml"])
        self.assertIn('basic-auth-username: "admin"', files["seatunnel.yaml"])
        self.assertIn("port: 18081", files["seatunnel.yaml"])
        self.assertIn('namespace: "/var/lib/ambari-seatunnel/checkpoint/"', files["seatunnel.yaml"])
        self.assertIn("backup-count: 1", files["seatunnel.yaml"])
        self.assertIn('cluster-name: "seatunnel"', files["hazelcast.yaml"])
        self.assertIn('"node1.ambari-cluster.local:5801"', files["hazelcast.yaml"])
        self.assertIn('"node2.ambari-cluster.local:5801"', files["hazelcast.yaml"])
        self.assertIn("ambari_host:", files["hazelcast.yaml"])
        self.assertIn('value: "node1.ambari-cluster.local"', files["hazelcast.yaml"])
        self.assertIn('value: "%s"' % digest, files["hazelcast.yaml"])
        self.assertIn("-Xms1024m", files["jvm_options"])
        self.assertIn("-Xmx2048m", files["jvm_options"])
        self.assertIn('export JAVA_HOME="/usr/lib/jvm/java-17-openjdk"',
                      files["seatunnel-env.sh"])
        cfg.validate_configuration(files, current, digest)

    def test_digest_changes_with_runtime_settings_but_not_password(self):
        _, _, digest = rendered()
        other, _, other_digest = rendered(http_port="18082")
        self.assertNotEqual(digest, other_digest)
        _, _, changed_hosts = rendered(server_hosts="node1.ambari-cluster.local")
        self.assertNotEqual(digest, changed_hosts)
        _, _, changed_jvm = rendered(jvm_max_mb="3072")
        self.assertNotEqual(digest, changed_jvm)
        _, _, changed_auth = rendered(api_enable_basic_auth="false", api_password="")
        self.assertNotEqual(digest, changed_auth)
        _, _, changed_password = rendered(api_password="AnotherSeatunnel-2026")
        self.assertEqual(digest, changed_password)
        other_values = dict(other)
        other_values["hostname"] = "node2.ambari-cluster.local"
        files, changed_digest = cfg.render_configuration(other_values, JDK)
        self.assertEqual(changed_digest, other_digest)
        self.assertIn('value: "node2.ambari-cluster.local"', files["hazelcast.yaml"])

    def test_jdk_discovery_canonicalizes_a_symlink(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            real = root / "java-17-real"
            (real / "bin").mkdir(parents=True)
            (real / "bin" / "java").write_text("")
            (root / "java-17").symlink_to("java-17-real")
            with patch.object(cfg, "JVM_ROOT", root), \
                    patch.object(cfg, "java_version", return_value=("17.0.21", 17)):
                info = cfg.jdk_info()
            self.assertEqual(Path(info["java_home"]), real.resolve())
            self.assertEqual(Path(info["java_binary"]), real.resolve() / "bin" / "java")

    def test_single_node_has_zero_backups(self):
        current, files, _ = rendered(server_hosts="node1.ambari-cluster.local")
        self.assertEqual(current["backup_count"], 0)
        self.assertIn("backup-count: 0", files["seatunnel.yaml"])

    @unittest.skipUnless(__import__("importlib").util.find_spec("yaml"), "PyYAML unavailable")
    def test_generated_yaml_parses_with_unique_keys(self):
        import yaml
        current, files, _ = rendered()
        seatunnel = yaml.safe_load(files["seatunnel.yaml"])["seatunnel"]["engine"]
        hazelcast = yaml.safe_load(files["hazelcast.yaml"])["hazelcast"]
        self.assertEqual(seatunnel["http"]["port"], 18081)
        self.assertEqual(seatunnel["http"]["basic-auth-password"], API_PASSWORD)
        self.assertEqual(hazelcast["cluster-name"], "seatunnel")
        self.assertEqual(len(hazelcast["network"]["join"]["tcp-ip"]["member-list"]), 2)


class SeaTunnelRuntimeTests(unittest.TestCase):
    def local_state(self, temporary):
        root = Path(temporary)
        current = values()
        files, digest = cfg.render_configuration(current, JDK)
        config_dir = root / "config"
        config_dir.mkdir()
        for name in runtime.CONFIG_FILES:
            (config_dir / name).write_text(files[name])
        runtime_file = root / "runtime.json"
        marker = root / "started.json"
        runtime_file.write_text(json.dumps(runtime.runtime_document(current, JDK, files, digest)))
        marker.write_text(json.dumps({
            "schema_version": 1, "service": "seatunnel", "version": "3.1.0",
            "configuration_sha256": digest,
            "runtime_sha256": runtime.sha256(runtime_file.read_bytes()),
        }))
        return current, files, digest, config_dir, runtime_file, marker

    def test_local_configuration_digest_detects_saved_not_applied(self):
        with tempfile.TemporaryDirectory() as temporary:
            current, files, digest, config_dir, runtime_file, marker = self.local_state(temporary)
            with patch.object(runtime, "CONFIG_DIR", config_dir), \
                    patch.object(runtime, "RUNTIME", runtime_file), \
                    patch.object(runtime, "MARKER", marker):
                self.assertIsNone(runtime._configuration_error(files, digest))
                self.assertIn("not been applied",
                              runtime._configuration_error(files, "0" * 64))
                current_files = dict(files)
                current_files["seatunnel.yaml"] = files["seatunnel.yaml"] + "\n# edited\n"
                self.assertIn("differ from the saved Ambari configuration",
                              runtime._configuration_error(current_files, digest))
                self.assertExists = True

    def test_local_configuration_digest_detects_missing_loaded_marker(self):
        with tempfile.TemporaryDirectory() as temporary:
            current, files, digest, config_dir, runtime_file, marker = self.local_state(temporary)
            marker.write_text(json.dumps({
                "schema_version": 1, "service": "seatunnel", "version": "3.1.0",
                "runtime_sha256": "0" * 64,
            }))
            with patch.object(runtime, "CONFIG_DIR", config_dir), \
                    patch.object(runtime, "RUNTIME", runtime_file), \
                    patch.object(runtime, "MARKER", marker):
                self.assertIn("not loaded", runtime._configuration_error(files, digest))

    def test_check_host_verifies_every_worker_tag(self):
        current = values()
        _files, digest = cfg.render_configuration(current, JDK)
        good = workers_for(current, digest)
        with patch.object(runtime, "_overview", return_value={"projectVersion": "3.1.0"}), \
                patch.object(runtime, "_workers", return_value=good):
            result = runtime.check_host(current["hostname"], current, digest, 2)
            self.assertEqual(result["workers"], 2)
        stale = workers_for(current, digest)
        stale[0]["tags"]["ambari_config_sha256"] = "0" * 64
        with patch.object(runtime, "_overview", return_value={"projectVersion": "3.1.0"}), \
                patch.object(runtime, "_workers", return_value=stale):
            with self.assertRaises(Exception):
                runtime.check_host(current["hostname"], current, digest, 2)
        missing = good[:1]
        with patch.object(runtime, "_overview", return_value={"projectVersion": "3.1.0"}), \
                patch.object(runtime, "_workers", return_value=missing):
            with self.assertRaises(Exception):
                runtime.check_host(current["hostname"], current, digest, 2)
        foreign = workers_for(current, digest)
        foreign[0]["tags"]["ambari_host"] = "node9.ambari-cluster.local"
        with patch.object(runtime, "_overview", return_value={"projectVersion": "3.1.0"}), \
                patch.object(runtime, "_workers", return_value=foreign):
            with self.assertRaises(Exception):
                runtime.check_host(current["hostname"], current, digest, 2)
        with patch.object(runtime, "api_json", return_value={"projectVersion": "9.9.9"}):
            with self.assertRaises(Exception):
                runtime._overview(current["hostname"], current)

    def test_check_local_worker_rejects_stale_or_duplicate_local_worker(self):
        current = values()
        _files, digest = cfg.render_configuration(current, JDK)
        good = workers_for(current, digest)
        with patch.object(runtime, "_workers", return_value=good):
            runtime.check_local_worker(current["hostname"], current, digest)
        stale = workers_for(current, digest)
        stale[0]["tags"]["ambari_config_sha256"] = "0" * 64
        with patch.object(runtime, "_workers", return_value=stale):
            with self.assertRaises(Exception):
                runtime.check_local_worker(current["hostname"], current, digest)
        duplicate = good + [dict(good[0])]
        with patch.object(runtime, "_workers", return_value=duplicate):
            with self.assertRaises(Exception):
                runtime.check_local_worker(current["hostname"], current, digest)

    def test_service_check_covers_every_assigned_host(self):
        current = values()
        with patch.object(runtime, "check_local", return_value={"ok": True}) as local, \
                patch.object(runtime, "check_host", return_value={"host": "h"}) as host:
            result = runtime.service_check(current, JDK)
            self.assertEqual(local.call_count, 1)
            self.assertEqual(host.call_count, 2)
            self.assertEqual(result["assigned_hosts"], current["server_hosts"])
            self.assertTrue(result["local_verification"])

    def test_start_skips_restart_when_active_and_healthy(self):
        current = values()
        active = {"active_state": "active"}
        with patch.object(runtime, "write_configuration",
                          return_value=({"seatunnel.yaml": "x"}, "d", {}, {})) as write, \
                patch.object(runtime, "write_unit") as unit, \
                patch.object(runtime, "unit_observation", return_value=active) as observed, \
                patch.object(runtime, "check_local_worker") as worker, \
                patch.object(runtime, "configuration_applied", return_value=True), \
                patch.object(runtime, "write_marker") as marker:
            result = runtime.start_service(current, JDK)
            self.assertFalse(result["restarted"])
            self.assertEqual(unit.call_count, 1)
            self.assertEqual(observed.call_count, 1)
            self.assertEqual(worker.call_count, 1)
            self.assertEqual(marker.call_count, 0)

    def test_start_restarts_active_node_with_stale_config(self):
        current = values()
        states = [{"active_state": "active"}, {"active_state": "inactive"},
                  {"active_state": "active"}]
        with patch.object(runtime, "write_configuration",
                          return_value=({"seatunnel.yaml": "x"}, "d", {}, {})), \
                patch.object(runtime, "write_unit"), \
                patch.object(runtime, "unit_observation", side_effect=states) as observed, \
                patch.object(runtime, "check_local_worker", side_effect=RuntimeError("stale")), \
                patch.object(runtime, "configuration_applied", return_value=True), \
                patch.object(runtime, "write_marker") as marker, \
                patch.object(runtime, "port_available", return_value=True), \
                patch.object(runtime, "wait_ready", return_value={"projectVersion": "3.1.0"}):
            result = runtime.start_service(current, JDK)
            self.assertTrue(result["restarted"])
            self.assertEqual(marker.call_count, 1)
            calls = [call.args[1] for call in observed.call_args_list if len(call.args) > 1]
            self.assertIn("stop", calls)
            self.assertIn("start", calls)

    def test_start_refuses_an_occupied_port_when_inactive(self):
        current = values()
        with patch.object(runtime, "write_configuration",
                          return_value=({"seatunnel.yaml": "x"}, "d", {}, {})), \
                patch.object(runtime, "write_unit"), \
                patch.object(runtime, "unit_observation",
                             return_value={"active_state": "inactive"}), \
                patch.object(runtime, "port_available", return_value=False):
            with self.assertRaises(Exception):
                runtime.start_service(current, JDK)

    def test_stop_is_idempotent(self):
        with patch.object(runtime, "unit_observation",
                          return_value={"active_state": "inactive"}):
            self.assertEqual(runtime.stop_service()["active_state"], "inactive")
        with patch.object(runtime, "unit_observation",
                          return_value={"active_state": "active"}) as observed:
            runtime.stop_service()
            self.assertEqual(observed.call_args[0][1], "stop")

    def test_smoke_submits_polls_and_verifies_row_metrics(self):
        current = values()
        fixed = type("Fixed", (), {"hex": "0123456789abcdef0123"})()
        expected_token = "ambari-seatunnel-smoke-0123456789abcdef0123"

        def api_json(host, path, values, data=None, method=None, limit=None):
            if path == "/submit-job":
                self.assertEqual(method, "POST")
                self.assertEqual(data["source"][0]["string.template"], [expected_token])
                return {"jobId": "42", "jobName": "ambari-seatunnel-smoke"}
            raise AssertionError("Unexpected api_json path: " + path)

        with patch.object(runtime.uuid, "uuid4", return_value=fixed), \
                patch.object(runtime, "api_json", side_effect=api_json), \
                patch.object(runtime, "_job_state",
                             return_value=("FINISHED",
                                           {"metrics": {"SourceReceivedCount": "4",
                                                        "SinkWriteCount": "4"}})):
            result = runtime.smoke_test(current, JDK)
            self.assertEqual(result["job_id"], "42")
            self.assertEqual(result["status"], "FINISHED")
            self.assertEqual(result["source_rows"], 4)
            self.assertEqual(result["sink_rows"], 4)
            self.assertTrue(result["metrics_verified"])

    def test_smoke_rejects_failed_job(self):
        current = values()
        with patch.object(runtime, "api_json", return_value={"jobId": "42"}), \
                patch.object(runtime, "_job_state", return_value=("FAILED", {})):
            with self.assertRaises(Exception):
                runtime.smoke_test(current, JDK)

    def test_smoke_rejects_missing_row_metrics(self):
        current = values()
        with patch.object(runtime, "api_json", return_value={"jobId": "42"}), \
                patch.object(runtime, "_job_state", return_value=("FINISHED", {})):
            with self.assertRaises(Exception):
                runtime.smoke_test(current, JDK)

    def test_require_platform_rejects_wrong_platform(self):
        with patch.object(runtime.platform, "system", return_value="Darwin"), \
                patch.object(runtime.platform, "machine", return_value="arm64"):
            with self.assertRaises(Exception):
                runtime.require_platform()


class SeaTunnelArchiveTests(unittest.TestCase):
    def test_install_archive_uses_pinned_identity_and_restores_download(self):
        original_download = archive.verified_archive.download
        original_platform = archive.verified_archive.require_platform
        with patch.object(archive, "require_x86_64"), \
                patch.object(archive.verified_archive, "install_archive",
                             return_value={"ok": True}) as install:
            result = archive.install_archive("https://archive.apache.org/dist/seatunnel/3.1.0/apache-seatunnel-3.1.0-bin.tar.gz")
            self.assertEqual(result, {"ok": True})
            args, kwargs = install.call_args
            self.assertEqual(args[0:2], ("seatunnel", "3.1.0"))
            self.assertEqual(args[2], "https://archive.apache.org/dist/seatunnel/3.1.0/apache-seatunnel-3.1.0-bin.tar.gz")
            self.assertEqual(args[3], cfg.SOURCE_SHA512)
            self.assertEqual(args[4], cfg.ARCHIVE_PREFIX)
            self.assertEqual(args[5], cfg.REQUIRED_FILES)
            self.assertEqual(kwargs["maximum_archive"], 1024 ** 3)
            self.assertEqual(kwargs["maximum_expanded"], 8 * 1024 ** 3)
        self.assertIs(archive.verified_archive.download, original_download)
        self.assertIs(archive.verified_archive.require_platform, original_platform)


if __name__ == "__main__":
    unittest.main()

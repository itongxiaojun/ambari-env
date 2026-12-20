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
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "mpacks/cloudberry"
SCRIPTS = PACK / "extensions/CLOUDBERRY/1.0/services/CLOUDBERRY/package/scripts"
CONFIG = PACK / "extensions/CLOUDBERRY/1.0/services/CLOUDBERRY/configuration"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))

import cloudberry_archive as archive  # noqa: E402
import cloudberry_config as cfg  # noqa: E402

spec = importlib.util.spec_from_file_location("cloudberry_runtime", str(SCRIPTS / "runtime.py"))
runtime = importlib.util.module_from_spec(spec)
sys.modules["cloudberry_runtime"] = runtime
spec.loader.exec_module(runtime)


def xml_content(name):
    root = ElementTree.parse(str(CONFIG / name)).getroot()
    return root.find("property/value").text


def xml_properties(name):
    root = ElementTree.parse(str(CONFIG / name)).getroot()
    return {item.findtext("name"): (item.findtext("value") or "")
            for item in root.findall("property")}


def native_configs(gucs=None):
    return {
        "schema_version": 1,
        "types": {
            "cloudberry-gpinitsystem": {"content": xml_content("cloudberry-gpinitsystem.xml")},
            "cloudberry-gucs": {"content": gucs if gucs is not None
                                else xml_content("cloudberry-gucs.xml")},
            "pxf-env": xml_properties("pxf-env.xml"),
            "pxf-s3": dict(xml_properties("pxf-s3.xml"),
                           s3_access_key="test-access-key",
                           s3_secret_key="test-secret-key"),
        },
    }


def parameters(component="coordinator", hostname=None, gucs=None, **overrides):
    value = {
        "component": component,
        "hostname": hostname or {
            "coordinator": "node1.example",
            "standby": "node2.example",
            "segment": "node3.example",
            "check": "node1.example",
            "pxf": "node3.example",
        }[component],
        "coordinator_host": "node1.example",
        "standby_host": "node2.example",
        "segment_hosts": "node1.example,node2.example,node3.example,node4.example",
        "gpadmin_password": "private-test-secret",
        "gpadmin_uid": "2000",
        "gpadmin_gid": "2000",
        "coordinator_port": "15432",
        "segment_port_base": "20000",
        "mirror_port_base": "21000",
        "replication_port_base": "22000",
        "mirror_replication_port_base": "23000",
        "coordinator_data_dir": "/data/cloudberry/coordinator",
        "segment_primary_dir": "/data/cloudberry/primary",
        "segment_mirror_dir": "/data/cloudberry/mirror",
        "segments_per_host": "1",
        "mirror_mode": "spread",
        "database_name": "cloudberry",
        "segment_prefix": "gpseg",
        "binary_url": "",
        "native_configs": native_configs(gucs),
    }
    value.update(overrides)
    return value


def request(action="check", component="check", hostname=None, gucs=None, **overrides):
    value = parameters(component=component, hostname=hostname, gucs=gucs, **overrides)
    return {
        "schema_version": 1,
        "definition_snapshot": "c" * 64,
        "execution_id": "12345678-1234-4234-8234-123456789abc",
        "task_id": 7,
        "action": action,
        "parameters": value,
    }


def settings(**overrides):
    return cfg.settings(parameters(**overrides))


class MetadataTests(unittest.TestCase):
    def test_source_constants_match_source_json(self):
        source = json.loads((PACK / "source.json").read_text())
        self.assertEqual(cfg.VERSION, source["software_version"])
        self.assertEqual(archive.URL, source["binary"]["url"])
        self.assertEqual(archive.SHA512, source["binary"]["sha512"])
        self.assertEqual(archive.COMPRESSED_BYTES, source["binary"]["compressed_bytes"])
        self.assertEqual(archive.RPM_NAME, source["rpm"]["name"])
        self.assertEqual(archive.RPM_SHA512, source["rpm"]["sha512"])
        self.assertEqual(archive.RPM_FILENAME, source["rpm"]["filename"])
        self.assertEqual(archive.SOURCE_TAG, source["source_tag"])
        self.assertEqual(archive.SOURCE_COMMIT, source["source_commit"])
        self.assertEqual(archive.VERSION, source["software_version"])

    def test_mpack_release_and_index_versions_agree(self):
        manifest = json.loads((PACK / "mpack.json").read_text())
        release = json.loads((ROOT / "release.json").read_text())
        self.assertEqual(manifest["name"], "cloudberry")
        self.assertEqual(manifest["version"], release["packs"]["cloudberry"]["version"])
        self.assertEqual(release["packs"]["cloudberry"]["path"], "mpacks/cloudberry")
        self.assertEqual(manifest["version"], "1.0.0.3")

    def test_service_components_and_configuration_dependencies(self):
        root = ElementTree.parse(
            str(PACK / "extensions/CLOUDBERRY/1.0/services/CLOUDBERRY/metainfo.xml")).getroot()
        service = root.find("services/service")
        self.assertEqual(service.findtext("name"), "CLOUDBERRY")
        self.assertEqual(service.findtext("version"), cfg.VERSION)
        components = {item.findtext("name"): item for item in service.findall("components/component")}
        self.assertEqual(set(components), {"CLOUDBERRY_COORDINATOR",
                                          "CLOUDBERRY_STANDBY_COORDINATOR",
                                          "CLOUDBERRY_SEGMENT",
                                          "CLOUDBERRY_PXF"})
        self.assertEqual(components["CLOUDBERRY_COORDINATOR"].findtext("cardinality"), "1")
        self.assertEqual(
            components["CLOUDBERRY_STANDBY_COORDINATOR"].findtext("cardinality"), "0-1")
        self.assertEqual(components["CLOUDBERRY_SEGMENT"].findtext("cardinality"), "1+")
        self.assertEqual(components["CLOUDBERRY_PXF"].findtext("cardinality"), "0+")
        self.assertEqual(components["CLOUDBERRY_PXF"].findtext("commandScript/script"),
                         "scripts/pxf.py")
        for name in components:
            commands = {item.findtext("name")
                        for item in components[name].findall("customCommands/customCommand")}
            self.assertIn("VERSION_CHECK", commands)
        dependencies = {item.text for item in service.findall(
            "configuration-dependencies/config-type")}
        self.assertEqual(dependencies, {"cloudberry-env", "cloudberry-gpinitsystem",
                                        "cloudberry-gucs", "pxf-env", "pxf-s3"})
        packages = {item.text for item in service.findall(
            "osSpecifics/osSpecific/packages/package/name")}
        self.assertIn("openssh-server", packages)
        self.assertIn("openssh-clients", packages)
        self.assertEqual(service.findtext("commandScript/script"), "scripts/service_check.py")

    def test_extension_and_metadata_files_are_valid(self):
        extension = ElementTree.parse(
            str(PACK / "extensions/CLOUDBERRY/1.0/metainfo.xml")).getroot()
        self.assertEqual(extension.findtext("prerequisites/min-stack-versions/stack/name"), "BIGTOP")
        self.assertEqual(
            extension.findtext("prerequisites/min-stack-versions/stack/version"), "3.3.0")
        json.loads((PACK / "extensions/CLOUDBERRY/1.0/services/CLOUDBERRY/"
                    "role_command_order.json").read_text())
        json.loads((PACK / "extensions/CLOUDBERRY/1.0/services/CLOUDBERRY/"
                    "themes/theme.json").read_text())

    def test_stop_order_stops_coordinator_before_noop_components(self):
        order = json.loads((PACK / "extensions/CLOUDBERRY/1.0/services/CLOUDBERRY/"
                            "role_command_order.json").read_text())["general_deps"]
        self.assertNotIn("CLOUDBERRY_COORDINATOR-STOP", order)
        self.assertEqual(order["CLOUDBERRY_SEGMENT-STOP"],
                         ["CLOUDBERRY_COORDINATOR-STOP"])
        self.assertEqual(order["CLOUDBERRY_STANDBY_COORDINATOR-STOP"],
                         ["CLOUDBERRY_COORDINATOR-STOP"])

    def test_shared_files_manifest_matches_sources(self):
        manifest = json.loads((PACK / "shared-files.json").read_text())
        self.assertEqual(manifest["schema_version"], 1)
        targets = set()
        for item in manifest["files"]:
            source = ROOT / item["source"]
            self.assertTrue(source.is_file(), item["source"])
            self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), item["digest"])
            self.assertTrue(item["target"].startswith(
                "extensions/CLOUDBERRY/1.0/services/CLOUDBERRY/package/scripts/"))
            targets.add(item["target"])
        self.assertEqual(len(targets), len(manifest["files"]))
        for name in ("observations.py", "managed_runtime.py", "managed_service.py",
                     "managed_service_v2.py", "managed_topology.py", "native_config.py",
                     "content_files.py"):
            self.assertIn("extensions/CLOUDBERRY/1.0/services/CLOUDBERRY/package/scripts/" + name,
                          targets)


class ConfigurationTests(unittest.TestCase):
    def test_default_rendering_uses_short_hosts_and_mirrors(self):
        value = settings()
        self.assertEqual(value.coordinator_host, "node1")
        self.assertEqual(value.standby_host, "node2")
        self.assertEqual(value.segment_hosts, ["node1", "node2", "node3", "node4"])
        self.assertIn("declare -a DATA_DIRECTORY=(/data/cloudberry/primary)",
                      value.init_content)
        self.assertIn("MIRROR_PORT_BASE=21000", value.init_content)
        self.assertIn("declare -a MIRROR_DATA_DIRECTORY=(/data/cloudberry/mirror)",
                      value.init_content)
        self.assertNotIn("{{", value.init_content)
        self.assertNotIn("}}", value.init_content)
        self.assertEqual(len(value.init_sha256), 64)
        self.assertEqual(value.guc_map, {})
        self.assertEqual(len(value.gucs_sha256), 64)

    def test_mirror_none_renders_no_mirror_block(self):
        spread = settings()
        value = settings(mirror_mode="none")
        self.assertNotIn("MIRROR_PORT_BASE", value.init_content)
        self.assertNotIn("MIRROR_DATA_DIRECTORY", value.init_content)
        self.assertNotIn("REPLICATION_PORT_BASE", value.init_content)
        self.assertNotEqual(spread.init_sha256, value.init_sha256)

    def test_comments_with_placeholders_are_ignored(self):
        content = "# example {{unknown}}\n" + xml_content("cloudberry-gpinitsystem.xml")
        params = parameters()
        params["native_configs"]["types"]["cloudberry-gpinitsystem"]["content"] = content
        value = cfg.settings(params)
        self.assertIn("COORDINATOR_PORT=15432", value.init_content)

    def test_unknown_active_placeholder_is_rejected(self):
        params = parameters()
        content = xml_content("cloudberry-gpinitsystem.xml") + "\nUNKNOWN={{unknown}}\n"
        params["native_configs"]["types"]["cloudberry-gpinitsystem"]["content"] = content
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(params)

    def test_empty_content_is_rejected(self):
        params = parameters()
        params["native_configs"]["types"]["cloudberry-gpinitsystem"]["content"] = "  "
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(params)

    def test_mismatched_port_in_content_is_rejected(self):
        params = parameters()
        content = xml_content("cloudberry-gpinitsystem.xml").replace(
            "{{segment_port_base}}", "12345")
        params["native_configs"]["types"]["cloudberry-gpinitsystem"]["content"] = content
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(params)

    def test_mismatched_data_directory_is_rejected(self):
        params = parameters()
        content = xml_content("cloudberry-gpinitsystem.xml").replace(
            "{{primary_directories}}", "/data/other/primary")
        params["native_configs"]["types"]["cloudberry-gpinitsystem"]["content"] = content
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(params)

    def test_mirror_keys_with_mirror_none_are_rejected(self):
        params = parameters(mirror_mode="none")
        params["native_configs"]["types"]["cloudberry-gpinitsystem"]["content"] = (
            xml_content("cloudberry-gpinitsystem.xml").replace(
                "{{mirror_configuration}}",
                "MIRROR_PORT_BASE=21000\n"
                "declare -a MIRROR_DATA_DIRECTORY=(/data/cloudberry/mirror)"))
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(params)

    def test_port_overlap_is_rejected(self):
        with self.assertRaises(cfg.ConfigurationError):
            settings(coordinator_port="20000")
        with self.assertRaises(cfg.ConfigurationError):
            settings(mirror_port_base="20000")

    def test_spread_requires_more_hosts_than_instances_per_host(self):
        with self.assertRaises(cfg.ConfigurationError):
            settings(segment_hosts="node1.example", segments_per_host="2", mirror_mode="spread")
        value = settings(segment_hosts="node1.example", segments_per_host="2",
                         mirror_mode="none")
        self.assertEqual(len(value.segment_hosts), 1)

    def test_topology_and_standby_validation(self):
        with self.assertRaises(cfg.ConfigurationError):
            settings(standby_host="node1.example")
        with self.assertRaises(cfg.ConfigurationError):
            settings(segment_hosts="node1.example,node1.other")
        with self.assertRaises(cfg.ConfigurationError):
            settings(component="standby", hostname="node3.example")
        with self.assertRaises(cfg.ConfigurationError):
            settings(component="coordinator", hostname="node2.example")

    def test_directory_password_and_identifier_validation(self):
        with self.assertRaises(cfg.ConfigurationError):
            settings(coordinator_data_dir="/etc/cloudberry")
        with self.assertRaises(cfg.ConfigurationError):
            settings(coordinator_data_dir="/data/cloudberry/../other")
        with self.assertRaises(cfg.ConfigurationError):
            settings(gpadmin_password="short")
        with self.assertRaises(cfg.ConfigurationError):
            settings(gpadmin_password="line\nbreak-password")
        with self.assertRaises(cfg.ConfigurationError):
            settings(database_name="bad-name")
        with self.assertRaises(cfg.ConfigurationError):
            settings(segment_prefix="bad-prefix")
        with self.assertRaises(cfg.ConfigurationError):
            settings(gpadmin_uid="999")

    def test_guc_content_parsing_and_digest(self):
        content = ("# comment\nwork_mem = 64MB\nstatement_mem = 256MB\n"
                   "log_statement = 'ddl'\n")
        value = settings(gucs=content)
        self.assertEqual(list(value.guc_map), ["work_mem", "statement_mem", "log_statement"])
        self.assertEqual(value.guc_map["work_mem"], "64MB")
        reordered = settings(gucs="log_statement = 'ddl'\nwork_mem = 64MB\n"
                                   "statement_mem = 256MB\n")
        self.assertEqual(value.gucs_sha256, reordered.gucs_sha256)

    def test_guc_rejects_unsafe_duplicate_empty_and_instance_values(self):
        for content in ("port = 6000\n", "gp_role = execute\n",
                        "work_mem = 64MB\nwork_mem = 32MB\n",
                        "work_mem = \n", "work_mem = {{x}}\n"):
            with self.subTest(content=content), self.assertRaises(cfg.ConfigurationError):
                settings(gucs=content)

    def test_host_files(self):
        value = settings()
        self.assertEqual(cfg.hostfile_gpinitsystem_text(value),
                         "node1\nnode2\nnode3\nnode4\n")
        self.assertEqual(cfg.hostfile_exkeys_text(value),
                         "node1\nnode2\nnode3\nnode4\n")
        self.assertEqual(cfg.host_counts(value),
                         {"node1": 1, "node2": 1, "node3": 1, "node4": 1})

    def test_binary_url_validation(self):
        with self.assertRaises(cfg.ConfigurationError):
            settings(binary_url="http://example.invalid/cloudberry.tar.gz")
        with self.assertRaises(cfg.ConfigurationError):
            settings(binary_url="https://user:pass@example.invalid/cloudberry.tar.gz")
        value = settings(binary_url="https://example.invalid/cloudberry.tar.gz")
        self.assertEqual(value.binary_url, "https://example.invalid/cloudberry.tar.gz")


class PxfConfigurationTests(unittest.TestCase):
    def pxf(self, env=None, s3=None):
        params = parameters(component="pxf")
        params["native_configs"]["types"]["pxf-env"] = dict(
            xml_properties("pxf-env.xml"), **(env or {}))
        s3_values = dict(xml_properties("pxf-s3.xml"),
                         s3_access_key="test-access-key",
                         s3_secret_key="test-secret-key")
        s3_values.update(s3 or {})
        params["native_configs"]["types"]["pxf-s3"] = s3_values
        return cfg.settings(params)

    def test_pxf_settings_defaults(self):
        value = self.pxf()
        self.assertEqual(value.role, "pxf")
        self.assertEqual(value.pxf_base_dir, "/var/lib/cloudberry/pxf")
        self.assertEqual(value.pxf_port, 5888)
        self.assertEqual(value.pxf_s3_server, "rustfs")
        self.assertEqual(value.s3_endpoint, "192.168.100.103:18116")
        self.assertFalse(value.s3_use_ssl)
        self.assertTrue(value.s3_path_style)

    def test_pxf_host_must_be_a_segment_host(self):
        params = parameters(component="pxf", hostname="node5.example")
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(params)

    def test_pxf_rejects_invalid_values(self):
        for env, s3 in (
                ({"pxf_java_home": "relative/path"}, {}),
                ({"pxf_port": "70000"}, {}),
                ({"pxf_rpm_url": "ftp://example.invalid/pxf.rpm"}, {}),
                ({"pxf_s3_server_name": "bad name"}, {}),
                ({}, {"s3_endpoint": "http://host:9000"}),
                ({}, {"s3_access_key": "short"}),
                ({}, {"s3_secret_key": ""}),
                ({}, {"s3_path_style": "maybe"})):
            with self.subTest(env=env, s3=s3), self.assertRaises(cfg.ConfigurationError):
                self.pxf(env, s3)


class PxfRuntimeTests(unittest.TestCase):
    def pxf_request(self, action):
        return request(action=action, component="pxf")

    def test_install_registers_extension(self):
        account = SimpleNamespace(pw_uid=2000, pw_gid=2000, pw_dir="/home/gpadmin")
        software = {"name": archive.PXF_RPM_NAME, "version": "2.2.0"}
        with patch.object(runtime, "_gpadmin_identity", return_value=account), patch.object(
                runtime.archive, "install_pxf", return_value=software), patch.object(
                runtime, "_ensure_directory"), patch.object(
                runtime, "_pxf_prepare", return_value=True), patch.object(
                runtime, "_pxf_register_extension", return_value=["pxf.control"]):
            result = runtime.install_action(self.pxf_request("install")["parameters"])
        self.assertEqual(result["software"], software)
        self.assertTrue(result["prepared"])
        self.assertEqual(result["registered_extension_files"], ["pxf.control"])

    def test_configure_writes_secret_file_with_restricted_mode(self):
        account = SimpleNamespace(pw_uid=2000, pw_gid=2000, pw_dir="/home/gpadmin")
        written = []
        with patch.object(runtime, "_gpadmin_identity", return_value=account), patch.object(
                runtime, "_ensure_directory"), patch.object(
                runtime, "_pxf_prepare", return_value=False), patch.object(
                runtime, "_write_owned",
                side_effect=lambda path, content, uid, gid, mode: written.append(
                    (str(path), content, mode))):
            result = runtime.configure_action(self.pxf_request("configure")["parameters"])
        modes = {item[0]: item[2] for item in written}
        self.assertEqual(modes["/var/lib/cloudberry/pxf/servers/rustfs/s3-site.xml"], 0o600)
        self.assertEqual(modes["/var/lib/cloudberry/pxf/conf/pxf-env.sh"], 0o640)
        self.assertIn("test-secret-key", written[1][1])
        self.assertNotIn("test-secret-key", json.dumps(result))

    def test_start_and_stop_are_idempotent(self):
        with patch.object(runtime, "_pxf_state", side_effect=[(True, "listening")]):
            started = runtime.start_action(self.pxf_request("start")["parameters"])
        self.assertTrue(started["already_running"])
        with patch.object(runtime, "_pxf_state", side_effect=[(False, "")]):
            stopped = runtime.stop_action(self.pxf_request("stop")["parameters"])
        self.assertTrue(stopped["already_stopped"])

    def test_start_times_out_when_not_listening(self):
        with patch.object(runtime, "_pxf_state", return_value=(False, "")), patch.object(
                runtime, "_pxf_command", return_value=(0, "", "", None)), patch.object(
                runtime.time, "monotonic", side_effect=[0, 0, 121]), patch.object(
                runtime.time, "sleep"):
            with self.assertRaises(runtime.CheckFailure):
                runtime.start_action(self.pxf_request("start")["parameters"])

    def test_status_reports_failure(self):
        with patch.object(runtime, "_pxf_state", return_value=(False, "not running")):
            with self.assertRaises(RuntimeError):
                runtime.status_action(self.pxf_request("status")["parameters"])

    def test_pxf_has_no_check_action(self):
        with self.assertRaises(RuntimeError):
            runtime.check_action(self.pxf_request("check"))


class ArchiveTests(unittest.TestCase):
    def _tar_with_members(self, members):
        directory = tempfile.TemporaryDirectory()
        path = Path(directory.name) / "fixture.tar.gz"
        with tarfile.open(str(path), "w:gz") as tar:
            for name, data in members:
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        self.addCleanup(directory.cleanup)
        return path

    def _fixture(self, rpm_data=b"fake-rpm", include_checksum=True):
        digest = hashlib.sha512(rpm_data).hexdigest()
        members = [(archive.RPM_FILENAME, rpm_data)]
        if include_checksum:
            members.append((archive.RPM_FILENAME + ".sha512",
                            (digest + "  " + archive.RPM_FILENAME + "\n").encode()))
        path = self._tar_with_members(members)
        return path, digest

    def test_verified_extraction(self):
        path, digest = self._fixture()
        with tempfile.TemporaryDirectory() as temporary, patch.object(
                archive, "RPM_SHA512", digest):
            result = archive._extract(path, Path(temporary) / "contents")
            self.assertEqual(result.name, archive.RPM_FILENAME)

    def test_digest_mismatch_and_missing_checksum_are_rejected(self):
        path, digest = self._fixture()
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaises(ValueError):
                archive._extract(path, Path(temporary) / "contents")
        path, digest = self._fixture(include_checksum=False)
        with tempfile.TemporaryDirectory() as temporary, patch.object(
                archive, "RPM_SHA512", digest):
            with self.assertRaises(ValueError):
                archive._extract(path, Path(temporary) / "contents")

    def test_unexpected_member_is_rejected(self):
        path = self._tar_with_members([("../escape", b"data")])
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaises(ValueError):
                archive._extract(path, Path(temporary) / "contents")


class RuntimeTests(unittest.TestCase):
    def test_init_marker_identity_and_configuration_change(self):
        value = settings()
        marker = {"schema_version": 1, "service": "cloudberry", "version": cfg.VERSION,
                  "init_sha256": value.init_sha256}
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "init.json"
            path.write_text(json.dumps(marker))
            with patch.object(runtime, "INIT_MARKER", path):
                self.assertEqual(runtime._read_init_marker(value)["init_sha256"],
                                 value.init_sha256)
                changed = json.loads(json.dumps(marker))
                changed["init_sha256"] = "0" * 64
                path.write_text(json.dumps(changed))
                with self.assertRaises(runtime.CheckFailure):
                    runtime._read_init_marker(value)

    def test_applied_marker_strict_guc_compare(self):
        value = settings()
        marker = {"schema_version": 1, "service": "cloudberry", "version": cfg.VERSION,
                  "init_sha256": value.init_sha256, "gucs_sha256": "0" * 64}
        with patch.object(runtime, "_coordinator_exec",
                          return_value=(0, json.dumps(marker), "", None)):
            self.assertEqual(runtime._read_applied_marker(value, strict_gucs=False),
                             marker)
            with self.assertRaises(runtime.CheckFailure):
                runtime._read_applied_marker(value)

    def test_guc_runtime_value_parsing(self):
        correct = ("Values on all segments are consistent\n"
                   "GUC              : work_mem\n"
                   "Coordinator value: 64MB\n"
                   "Segment     value: 64MB\n")
        wrong = correct.replace("64MB", "32MB")
        out_of_sync = "WARNING: GUCS ARE OUT OF SYNC:\nCoordinator value: 64MB\n"
        with patch.object(runtime, "_coordinator_exec",
                          return_value=(0, correct, "", None)):
            self.assertTrue(runtime._guc_runtime_ok(settings(), "work_mem", "64MB"))
            self.assertTrue(runtime._guc_runtime_ok(settings(), "work_mem", "65536kB"))
        with patch.object(runtime, "_coordinator_exec",
                          return_value=(0, wrong, "", None)):
            self.assertFalse(runtime._guc_runtime_ok(settings(), "work_mem", "64MB"))
        with patch.object(runtime, "_coordinator_exec",
                          return_value=(0, out_of_sync, "", None)):
            self.assertFalse(runtime._guc_runtime_ok(settings(), "work_mem", "64MB"))

    def test_guc_value_normalization(self):
        self.assertEqual(runtime._normalized_guc_value("64MB"),
                         runtime._normalized_guc_value("65536kB"))
        self.assertEqual(runtime._normalized_guc_value("on"),
                         runtime._normalized_guc_value("true"))
        self.assertNotEqual(runtime._normalized_guc_value("64MB"),
                            runtime._normalized_guc_value("32MB"))

    def test_secure_ssh_password_bootstrap_uses_environment_not_argv(self):
        account = SimpleNamespace(pw_dir="/home/gpadmin", pw_uid=2000, pw_gid=2000)
        with patch.object(runtime, "_gpadmin_identity", return_value=account), patch.object(
                runtime, "_run_as_gpadmin", return_value=(0, "", "", None)) as run:
            runtime._ssh("node2.example", "true", batch=False, password="private-test-secret")
        command = run.call_args[0][0]
        self.assertEqual(command[0], "/usr/bin/setsid" if command[0].endswith("setsid")
                         else command[0])
        self.assertIn("setsid", command[0])
        self.assertNotIn("private-test-secret", " ".join(command))
        self.assertEqual(run.call_args[1]["env_extra"]["AMBARI_GPADMIN_PASSWORD"],
                         "private-test-secret")
        self.assertEqual(run.call_args[1]["env_extra"]["SSH_ASKPASS"],
                         str(runtime.SSH_ASKPASS))

    def test_missing_ssh_host_keys_are_generated_before_sshd_validation(self):
        def exists(path):
            return path == "/usr/bin/ssh-keygen"

        with patch.object(runtime, "SSH_HOST_KEYS", ("/etc/ssh/ssh_host_rsa_key",)), \
                patch.object(runtime.shutil, "which", return_value="/usr/bin/ssh-keygen"), \
                patch.object(runtime.os.path, "isfile", side_effect=exists), \
                patch.object(runtime, "_run_root_or_fail") as run:
            runtime._ensure_ssh_host_keys()
        command = run.call_args[0][0]
        self.assertEqual(command[0], "/usr/bin/ssh-keygen")
        self.assertIn("-A", command)
        self.assertIn("host keys", run.call_args[1]["message"])

    def test_existing_ssh_host_keys_are_not_regenerated(self):
        with patch.object(runtime, "SSH_HOST_KEYS", ("/etc/ssh/ssh_host_rsa_key",)), \
                patch.object(runtime.os.path, "isfile", return_value=True), \
                patch.object(runtime, "_run_root_or_fail") as run:
            runtime._ensure_ssh_host_keys()
        run.assert_not_called()

    def _topology_rows(self):
        rows = [{"role": "p", "status": "u", "mode": "s", "content": -1,
                 "hostname": "node1", "port": 15432},
                {"role": "m", "status": "u", "mode": "s", "content": -1,
                 "hostname": "node2", "port": 15432}]
        for index in range(4):
            host = "node%d" % (index + 1)
            rows.append({"role": "p", "status": "u", "mode": "s", "content": index,
                         "hostname": host, "port": 20000})
            rows.append({"role": "m", "status": "u", "mode": "s", "content": index,
                         "hostname": "node%d" % ((index + 2) % 4 + 1), "port": 21000})
        return rows

    def test_topology_validation_checks_counts_placement_and_mirrors(self):
        value = settings()
        rows = self._topology_rows()
        result = runtime._verify_topology(value, rows)
        self.assertEqual(result, {"primary": 4, "mirror": 4,
                                  "standby": 1, "coordinator": 1})
        broken = [row for row in rows if not (row["content"] == 2 and row["role"] == "m")]
        with self.assertRaises(runtime.CheckFailure):
            runtime._verify_topology(value, broken)
        broken = [dict(row) for row in rows]
        broken[0]["status"] = "d"
        with self.assertRaises(runtime.CheckFailure):
            runtime._verify_topology(value, broken)
        broken = [dict(row) for row in rows]
        for row in broken:
            if row["role"] == "m" and row["content"] >= 0:
                row["mode"] = "n"
        with self.assertRaises(runtime.CheckFailure):
            runtime._verify_topology(value, broken)

    def test_sql_round_trip_uses_execution_identity(self):
        value = settings()
        execution = "12345678-1234-4234-8234-123456789abc"
        with patch.object(runtime, "_coordinator_psql",
                          return_value=(0, "1\n" + execution + "\n", "")) as query:
            result = runtime._sql_round_trip(value, execution)
        sql = query.call_args[0][1]
        self.assertIn("cb_check_12345678123442348234123456789abc", sql)
        self.assertIn("BEGIN;", sql)
        self.assertIn("COMMIT;", sql)
        self.assertEqual(result["cleanup"], True)

    def test_stop_action_does_not_remove_data(self):
        value = settings()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "postgresql.conf").write_text("")
            (root / "bin").mkdir()
            (root / "bin/gpstop").write_text("")
            with patch.object(runtime, "HOME", root), patch.object(
                    runtime, "_coordinator_data_dir", return_value=root), patch.object(
                    runtime, "_coordinator_running", side_effect=[True, False]), patch.object(
                    runtime, "_run_gpstop", return_value=(0, root / "stop.log", "", None)):
                result = runtime.stop_action(parameters(component="coordinator"))
        self.assertTrue(result["stopped"])
        self.assertFalse(result["data_removed"])

    def test_describe_adds_readable_summary(self):
        observed = runtime.describe(runtime.CheckFailure(
            {"stage": "topology", "error_summary": "A CloudBerry segment is down"}))
        self.assertEqual(observed["error_type"], "CheckFailure")
        self.assertEqual(observed["configuration_error"], "A CloudBerry segment is down")


if __name__ == "__main__":
    unittest.main()

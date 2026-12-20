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
import hashlib
import json
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "mpacks/doris/extensions/DORIS/1.0/services/DORIS/package/scripts"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))
PATH = SCRIPTS / "runtime.py"
spec = importlib.util.spec_from_file_location("doris_runtime_test", str(PATH))
doris = importlib.util.module_from_spec(spec)
spec.loader.exec_module(doris)
import doris_archive  # noqa: E402
import verified_archive  # noqa: E402


def parameters():
    return {"component": "check", "hostname": "fe.test", "fe_host": "fe.test", "be_host": "be.test",
            "fe_http_port": "8030", "fe_rpc_port": "9020", "fe_query_port": "9030",
            "fe_edit_log_port": "9010", "be_port": "9060", "be_http_port": "8040",
            "be_heartbeat_port": "9050", "be_brpc_port": "8060", "java_home": "/usr/lib/jvm/java-17-openjdk",
            "fe_heap_size": "2G", "be_memory_limit": "2G", "root_password": "private-test-secret"}


def settings():
    return ("check", "fe.test", "be.test", "fe.test", {"fe_http_port": 8030,
            "fe_rpc_port": 9020, "fe_query_port": 9030, "fe_edit_log_port": 9010,
            "be_port": 9060, "be_http_port": 8040, "be_heartbeat_port": 9050,
            "be_brpc_port": 8060}, Path("/usr/lib/jvm/java-17-openjdk"), "2G", "2G", "private-test-secret")


def fe_configuration():
    return [{"Key": "http_port", "Value": "8030"}, {"Key": "rpc_port", "Value": "9020"},
            {"Key": "query_port", "Value": "9030"}, {"Key": "edit_log_port", "Value": "9010"},
            {"Key": "meta_dir", "Value": str(doris.DATA / "fe/meta")}]


def be_configuration():
    return [{"Host": "be.test", "Key": "be_port", "Value": "9060"},
            {"Host": "be.test", "Key": "webserver_port", "Value": "8040"},
            {"Host": "be.test", "Key": "heartbeat_service_port", "Value": "9050"},
            {"Host": "be.test", "Key": "brpc_port", "Value": "8060"},
            {"Host": "be.test", "Key": "storage_root_path", "Value": str(doris.DATA / "be/storage")}]


def fe_inventory():
    return {"Host": "fe.test", "Alive": "true", "IsMaster": "true", "EditLogPort": "9010",
            "HttpPort": "8030", "QueryPort": "9030", "RpcPort": "9020", "Version": "doris-4.1.5-test"}


def be_inventory():
    return {"Host": "be.test", "Alive": "true", "HeartbeatPort": "9050", "HttpPort": "8040",
            "BePort": "9060", "BrpcPort": "8060", "Version": "doris-4.1.5-test"}


class DorisTests(unittest.TestCase):
    def test_active_fe_is_not_started_until_owned_bootstrap_completes(self):
        with tempfile.TemporaryDirectory() as temporary:
            data = Path(temporary).resolve()
            (data / "fe").mkdir()
            identity = {"phase": "PENDING", "fe_host": "fe.test",
                        "root_password_sha256": hashlib.sha256(b"private-test-secret").hexdigest()}
            marker = data / "fe/identity.json"
            marker.write_text(json.dumps(identity))
            with patch.object(doris, "DATA", data), patch.object(doris, "settings", return_value=("fe",)+settings()[1:]), patch.object(
                    doris, "unit_observation", return_value={"active_state": "active"}), patch.object(
                    doris, "configuration_applied", return_value=True):
                with self.assertRaises(RuntimeError):
                    doris.execute({"parameters": {}, "action": "status"})
                marker.write_text(json.dumps(dict(identity, phase="COMPLETE")))
                self.assertTrue(doris.execute({"parameters": {}, "action": "status"})["configuration_applied"])

    def test_configure_preserves_data_directories_and_nested_configuration(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            home, data = root / "software", root / "data"
            for relative in ("fe/bin", "fe/conf/ssl", "fe/lib", "fe/meta"):
                (home / relative).mkdir(parents=True)
            (home / "fe/bin/start_fe.sh").write_text("#!/bin/bash\n")
            (home / "fe/conf/fe.conf").write_text("# upstream\n")
            (home / "fe/conf/ssl/example.conf").write_text("trusted=true\n")
            def directory(path, *_):
                Path(path).mkdir(parents=True, exist_ok=True)
                return Path(path)
            values = ("fe",) + settings()[1:]
            with patch.object(doris, "HOME", home), patch.object(doris, "DATA", data), patch.object(
                    doris, "settings", return_value=values), patch.object(doris, "installed"), patch.object(
                    doris, "host_address", return_value="192.0.2.10"), patch.object(
                    doris, "directory", side_effect=directory), patch.object(
                    doris, "owned_file", side_effect=lambda path, content, *_: Path(path).write_text(content)), patch.object(
                    doris, "unit"), patch.object(doris, "reload_units"):
                doris.configure(parameters())
            self.assertFalse((data / "fe/meta").is_symlink())
            self.assertTrue((data / "fe/lib").is_symlink())
            self.assertEqual((data / "fe/conf/ssl/example.conf").read_text(), "trusted=true\n")
            self.assertIn("priority_networks = 192.0.2.10/32", (data / "fe/conf/fe.conf").read_text())

    def test_full_native_content_is_kept_and_fe_heap_is_applied(self):
        content = ElementTree.parse(
            ROOT / "mpacks/doris/extensions/DORIS/1.0/services/DORIS/configuration/doris-fe.xml"
        ).getroot().find("property/value").text
        value = dict(parameters(), native_configs={"schema_version": 1,
                     "types": {"doris-fe": {"content": content}}})
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            home, data = root / "software", root / "data"
            for relative in ("fe/bin", "fe/conf", "fe/lib"):
                (home / relative).mkdir(parents=True)
            (home / "fe/bin/start_fe.sh").write_text("#!/bin/bash\n")
            (home / "fe/conf/fe.conf").write_text("# upstream\n")
            with patch.object(doris, "HOME", home), patch.object(doris, "DATA", data), patch.object(
                    doris, "settings", return_value=("fe",)+settings()[1:]), patch.object(doris, "installed"), patch.object(
                    doris, "host_address", return_value="192.0.2.10"), patch.object(
                    doris, "directory", side_effect=lambda path, *_: Path(path).mkdir(parents=True, exist_ok=True)), patch.object(
                    doris, "owned_file", side_effect=lambda path, text, *_: Path(path).write_text(text)), patch.object(
                    doris, "unit"), patch.object(doris, "reload_units"):
                doris.configure(value)
            written = (data / "fe/conf/fe.conf").read_text()
            self.assertIn("qe_max_connection=1024", written)
            self.assertIn("-Xmx2G -Xms2G", written)
            self.assertNotIn("8192m", written)

    def test_configure_rejects_empty_or_placeholder_content(self):
        for content in ("", "# comment\nfoo = {{fe_host}}\n"):
            value = dict(parameters(), native_configs={"schema_version": 1,
                         "types": {"doris-fe": {"content": content}}})
            with tempfile.TemporaryDirectory() as temporary, self.subTest(content=content):
                root = Path(temporary).resolve()
                home, data = root / "software", root / "data"
                for relative in ("fe/bin", "fe/conf", "fe/lib"):
                    (home / relative).mkdir(parents=True)
                (home / "fe/bin/start_fe.sh").write_text("#!/bin/bash\n")
                (home / "fe/conf/fe.conf").write_text("# upstream\n")
                with patch.object(doris, "HOME", home), patch.object(doris, "DATA", data), patch.object(
                        doris, "settings", return_value=("fe",)+settings()[1:]), patch.object(doris, "installed"), patch.object(
                        doris, "host_address", return_value="192.0.2.10"), patch.object(
                        doris, "directory", side_effect=lambda path, *_: Path(path).mkdir(parents=True, exist_ok=True)), patch.object(
                        doris, "owned_file", side_effect=lambda path, text, *_: Path(path).write_text(text)), patch.object(
                        doris, "unit"), patch.object(doris, "reload_units"):
                    with self.assertRaises(ValueError):
                        doris.configure(value)

    def test_ports_placement_and_password_are_validated(self):
        with tempfile.TemporaryDirectory() as temporary:
            java = Path(temporary).resolve()
            (java / "bin").mkdir()
            (java / "bin/java").touch()
            (java / "release").write_text('JAVA_VERSION="17.0.16"\n')
            with patch.object(doris, "path_value", return_value=java):
                self.assertEqual(doris.settings(parameters())[1:3], ("fe.test", "be.test"))
                for change in ({"root_password": "short"}, {"fe_host": "foreign.test", "component": "fe"},
                               {"fe_query_port": "0"}, {"be_memory_limit": "1G"},
                               {"fe_host": "same.test", "be_host": "same.test", "fe_http_port": "8040"}):
                    with self.subTest(change=change), self.assertRaises(ValueError):
                        doris.settings(dict(parameters(), **change))

    def test_system_java_alias_resolves_before_no_link_validation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            real = root / "java-17-runtime"
            (real / "bin").mkdir(parents=True)
            (real / "bin/java").touch()
            (real / "release").write_text('JAVA_VERSION="17.0.16"\n')
            alias = root / "java-17-openjdk"
            alias.symlink_to(real)
            with patch.object(doris, "path_value", side_effect=lambda value, *_: Path(value)):
                self.assertEqual(doris.settings(dict(parameters(), java_home=str(alias)))[5], real)

    def test_source_metadata_matches_runtime_for_both_architectures(self):
        source = json.loads((ROOT / "mpacks/doris/source.json").read_text())
        manifest = json.loads((ROOT / "mpacks/doris/mpack.json").read_text())
        release = json.loads((ROOT / "release.json").read_text())["packs"]["doris"]
        self.assertEqual(source["software_version"], doris.VERSION)
        self.assertEqual(doris.VERSION, "4.1.5")
        self.assertEqual(source["source_commit"], "d1cbb760d2680b17f8971c3bf396e94f1adbf32b")
        self.assertEqual(source["binary"]["url"], doris.URL)
        self.assertEqual(source["binary"]["sha512"], doris.SHA512)
        self.assertEqual(source["binary"]["architecture"], "x86_64")
        self.assertEqual(source["binary"]["archive_prefix"], doris.ARCHIVES["x86_64"]["prefix"])
        self.assertEqual(manifest["version"], "1.0.2.1")
        self.assertEqual(release, {"path": "mpacks/doris", "version": manifest["version"]})
        self.assertEqual(set(source["binaries"]), set(doris.ARCHIVES))
        for architecture, item in source["binaries"].items():
            with self.subTest(architecture=architecture):
                self.assertEqual(item["architecture"], architecture)
                self.assertEqual(item["url"], doris.ARCHIVES[architecture]["url"])
                self.assertEqual(item["sha512"], doris.ARCHIVES[architecture]["sha512"])
                self.assertEqual(item["compressed_bytes"], doris.ARCHIVES[architecture]["compressed_bytes"])
                self.assertEqual(item["archive_prefix"], doris.ARCHIVES[architecture]["prefix"])
                self.assertTrue(item["url"].startswith("https://"))
                self.assertEqual(len(item["sha512"]), 128)
        self.assertNotEqual(source["binaries"]["x86_64"]["url"], source["binaries"]["aarch64"]["url"])
        self.assertNotEqual(source["binaries"]["x86_64"]["sha512"], source["binaries"]["aarch64"]["sha512"])
        metadata = ElementTree.parse(
            ROOT / "mpacks/doris/extensions/DORIS/1.0/services/DORIS/metainfo.xml").getroot()
        self.assertEqual(metadata.findtext("services/service/version"), doris.VERSION)
        environment = ElementTree.parse(
            ROOT / "mpacks/doris/extensions/DORIS/1.0/services/DORIS/configuration/doris-env.xml"
        ).getroot()
        defaults = {item.findtext("name"): item.findtext("value") for item in environment.findall("property")}
        self.assertEqual(defaults["java_home"], "/usr/lib/jvm/jre-17-openjdk")
        self.assertEqual(defaults["fe_heap_size"], "2G")

    def test_architecture_selection_uses_matching_archive(self):
        with patch.object(doris.platform, "system", return_value="Linux"):
            for machine, architecture in (("x86_64", "x86_64"), ("amd64", "x86_64"),
                                          ("aarch64", "aarch64"), ("arm64", "aarch64")):
                with self.subTest(machine=machine), patch.object(doris.platform, "machine", return_value=machine):
                    self.assertEqual(doris.architecture(), architecture)
                    self.assertEqual(doris.distribution(), doris.ARCHIVES[architecture])
            with patch.object(doris.platform, "machine", return_value="riscv64"), self.assertRaises(ValueError):
                doris.architecture()
        with patch.object(doris.platform, "system", return_value="Darwin"), self.assertRaises(ValueError):
            doris.architecture()

    def test_install_uses_architecture_specific_url_digest_and_prefix(self):
        for machine, architecture in (("x86_64", "x86_64"), ("aarch64", "aarch64")):
            expected = doris.ARCHIVES[architecture]
            with self.subTest(architecture=architecture), patch.object(doris.platform, "system", return_value="Linux"), \
                    patch.object(doris.platform, "machine", return_value=machine), \
                    patch.object(doris, "settings"), patch.object(doris, "require_space"), \
                    patch.object(doris, "install_archive", return_value="installed") as install:
                self.assertEqual(doris.install(parameters()), "installed")
                arguments = install.call_args[0]
                self.assertEqual(arguments[0:6], ("doris", "4.1.5", expected["url"],
                                                   expected["sha512"], expected["prefix"], doris.REQUIRED))
                mirror = dict(parameters(), binary_url="https://mirror.example/doris.tar.gz")
                self.assertEqual(doris.install(mirror), "installed")
                self.assertEqual(install.call_args[0][2], "https://mirror.example/doris.tar.gz")
                self.assertEqual(install.call_args[0][3], expected["sha512"])

    def test_archive_installer_lifts_shared_platform_guard_and_restores(self):
        original = verified_archive.require_platform
        with patch.object(doris_archive.platform, "system", return_value="Linux"), \
                patch.object(doris_archive.platform, "machine", return_value="aarch64"), \
                patch.object(verified_archive, "install_archive", return_value="installed") as install:
            self.assertEqual(doris_archive.install_archive("name"), "installed")
            install.assert_called_once_with("name")
        self.assertIs(verified_archive.require_platform, original)
        with patch.object(doris_archive.platform, "system", return_value="Linux"), \
                patch.object(doris_archive.platform, "machine", return_value="riscv64"), \
                patch.object(verified_archive, "install_archive") as install:
            with self.assertRaises(ValueError):
                doris_archive.install_archive("name")
            install.assert_not_called()
        self.assertIs(verified_archive.require_platform, original)

    def test_inventory_uses_exact_fe_be_versions_ports_and_registration(self):
        frontend, backend = fe_inventory(), be_inventory()
        with patch.object(doris, "_addresses", side_effect=lambda host: {host}):
            self.assertEqual(doris.validate_nodes([frontend], [backend], "fe.test", "be.test",
                                                   settings()[4])["be"], "be.test")
            for wrong_fe, wrong_be in ((dict(frontend, Host="foreign.test"), backend),
                                       (frontend, dict(backend, Alive="false")),
                                       (frontend, dict(backend, HeartbeatPort="9051")),
                                       (dict(frontend, HttpPort="8031"), backend),
                                       (frontend, dict(backend, BePort="9061")),
                                       (dict(frontend, Version="doris-4.1.4"), backend),
                                       (frontend, dict(backend, Version="doris-4.1.4"))):
                with self.subTest(fe=wrong_fe, be=wrong_be), self.assertRaises(ValueError):
                    doris.validate_nodes([wrong_fe], [wrong_be], "fe.test", "be.test", settings()[4])

    def test_configuration_verification_uses_native_show_config(self):
        with patch.object(doris, "query", side_effect=[fe_configuration(), be_configuration()]), \
                patch.object(doris, "_addresses", side_effect=lambda host: {host}):
            self.assertEqual(doris.validate_configuration(MagicMock(), "be.test", settings()[4]),
                             {"fe": ["edit_log_port", "http_port", "meta_dir", "query_port", "rpc_port"],
                              "be": ["be_port", "brpc_port", "heartbeat_service_port",
                                     "storage_root_path", "webserver_port"]})
        with patch.object(doris, "query", side_effect=[
                [dict(item, Value="8031") if item["Key"] == "http_port" else item for item in fe_configuration()],
                be_configuration()]), patch.object(doris, "_addresses", side_effect=lambda host: {host}):
            with self.assertRaises(ValueError):
                doris.validate_configuration(MagicMock(), "be.test", settings()[4])

    def test_owned_sql_roundtrip_rejects_wrong_result_or_failed_cleanup(self):
        value = {"execution_id": "12345678-1234-4234-8234-123456789abc", "parameters": parameters()}
        rows = [[{"Host": "fe.test"}], [{"Host": "be.test"}], fe_configuration(), be_configuration(),
                [], [], [], [{"row_count": 1, "value_sum": 42}], [], []]
        def run(observed):
            client = MagicMock()
            with patch.object(doris, "settings", return_value=settings()), patch.object(
                    doris, "connection", return_value=client), patch.object(doris, "query", side_effect=observed), patch.object(
                    doris, "validate_nodes", return_value={"fe": "fe.test", "be": "be.test"}), patch.object(
                    doris, "configuration_applied", return_value=True), patch.object(
                    doris, "_addresses", side_effect=lambda host: {host}):
                return doris.check(value)
        self.assertEqual(run(rows)["value_sum"], 42)
        wrong = list(rows)
        wrong[7] = [{"row_count": 2, "value_sum": 42}]
        with self.assertRaises(doris.CheckFailure) as failure:
            run(wrong)
        self.assertEqual(failure.exception.observation["stage"], "read")
        self.assertEqual(failure.exception.observation["cleanup"], True)
        failed_cleanup = list(rows)
        failed_cleanup[-1] = [{"Database": "ambari_mpack_12345678123442348234123456789abc"}]
        with self.assertRaises(doris.CheckFailure) as failure:
            run(failed_cleanup)
        self.assertEqual(failure.exception.observation["cleanup"], False)

    def test_initial_root_password_recovery_uses_exact_auth_error_code(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            (root / "fe").mkdir()
            identity = {"schema_version": 1, "version": doris.VERSION, "fe_host": "fe.test",
                        "root_password_sha256": hashlib.sha256(b"private-test-secret").hexdigest(), "phase": "PENDING"}
            (root / "fe/identity.json").write_text(json.dumps(identity))
            access_denied = type("OperationalError", (Exception,), {})
            empty = MagicMock()
            authenticated = MagicMock()
            with patch.object(doris, "DATA", root), patch.object(doris, "settings", return_value=settings()), patch.dict(
                    sys.modules, {"pymysql": SimpleNamespace(err=SimpleNamespace(OperationalError=access_denied))}), patch.object(
                    doris, "connection", side_effect=[access_denied(1045, "diagnostic noise"), empty, authenticated]):
                self.assertEqual(doris.bootstrap_fe(parameters())["phase"], "COMPLETE")
            self.assertEqual(json.loads((root / "fe/identity.json").read_text())["phase"], "COMPLETE")
            cursor = empty.cursor.return_value.__enter__.return_value
            cursor.execute.assert_called_once_with("SET PASSWORD = PASSWORD(%s)", ("private-test-secret",))

    def test_configuration_marker_tracks_saved_content_and_identity(self):
        with tempfile.TemporaryDirectory() as temporary:
            data = Path(temporary).resolve()
            (data / "fe/conf").mkdir(parents=True)
            configuration = data / "fe/conf/fe.conf"
            configuration.write_text("http_port = 8030\n")
            with patch.object(doris, "DATA", data):
                self.assertFalse(doris.configuration_applied("fe", "fe.test"))
                doris.mark_applied("fe", "fe.test")
                self.assertTrue(doris.configuration_applied("fe", "fe.test"))
                self.assertFalse(doris.configuration_applied("fe", "foreign.test"))
                self.assertFalse(doris.configuration_applied("be", "be.test"))
                configuration.write_text("http_port = 8031\n")
                self.assertFalse(doris.configuration_applied("fe", "fe.test"))

    def test_start_marks_applied_configuration_and_restarts_a_stale_unit(self):
        value = {"parameters": dict(parameters(), component="be", hostname="be.test"), "action": "start"}
        for initial, expected_calls in ((["inactive", "active"], 2), (["active", "inactive", "active"], 3)):
            with self.subTest(initial=initial), tempfile.TemporaryDirectory() as temporary:
                data = Path(temporary).resolve()
                (data / "be/conf").mkdir(parents=True)
                (data / "be/conf/be.conf").write_text("be_port = 9060\n")
                observed = [{"active_state": state} for state in initial]
                with patch.object(doris, "DATA", data), patch.object(
                        doris, "settings", return_value=("be",)+settings()[1:]), patch.object(
                        doris, "unit_observation", side_effect=observed) as unit, patch.object(
                        doris, "require_be_host", return_value={}), patch.object(
                        doris, "assert_ports_free") as ports, patch.object(
                        doris, "register_be", return_value={"alive": True}):
                    result = doris.execute(value)
                    marked = doris.configuration_applied("be", "be.test")
                self.assertTrue(result["configuration_applied"])
                self.assertTrue(marked)
                self.assertEqual(unit.call_count, expected_calls)
                self.assertEqual(unit.call_args_list[0], call("ambari-doris-be.service", None))
                self.assertEqual(unit.call_args_list[-1], call("ambari-doris-be.service", "start"))
                if expected_calls == 3:
                    self.assertEqual(unit.call_args_list[1], call("ambari-doris-be.service", "stop"))
                ports.assert_called_once()

    def test_status_reports_unapplied_configuration(self):
        with tempfile.TemporaryDirectory() as temporary:
            data = Path(temporary).resolve()
            (data / "fe/conf").mkdir(parents=True)
            (data / "fe/conf/fe.conf").write_text("http_port = 8030\n")
            (data / "fe").mkdir(exist_ok=True)
            (data / "fe/identity.json").write_text(json.dumps({
                "phase": "COMPLETE", "fe_host": "fe.test",
                "root_password_sha256": hashlib.sha256(b"private-test-secret").hexdigest()}))
            with patch.object(doris, "DATA", data), patch.object(
                    doris, "settings", return_value=("fe",)+settings()[1:]), patch.object(
                    doris, "unit_observation", return_value={"active_state": "active"}):
                self.assertFalse(doris.execute({"parameters": {}, "action": "status"})["configuration_applied"])
                doris.mark_applied("fe", "fe.test")
                self.assertTrue(doris.execute({"parameters": {}, "action": "status"})["configuration_applied"])

    def test_authentication_failure_is_reported_without_secrets(self):
        with patch.object(doris, "settings", return_value=settings()), patch.object(
                doris, "connection", side_effect=RuntimeError("diagnostic with no credentials")):
            with self.assertRaises(doris.CheckFailure) as failure:
                doris.check({"execution_id": "12345678-1234-4234-8234-123456789abc",
                             "parameters": parameters()})
        self.assertEqual(failure.exception.observation["stage"], "authentication")
        self.assertNotIn("private-test-secret", json.dumps(failure.exception.observation))
        self.assertIn("Doris root authentication failed", failure.exception.observation["configuration_error"])

    def test_install_requires_space_for_selected_archive_and_data(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            selected = doris.ARCHIVES["x86_64"]
            with patch.object(doris, "HOME", root / "missing"), patch.object(
                    doris, "CACHE", root / "cache"), patch.object(
                    doris, "free_bytes", side_effect=[0, 10 ** 15]):
                with self.assertRaises(ValueError):
                    doris.require_space(selected)
            with patch.object(doris, "HOME", root / "missing"), patch.object(
                    doris, "CACHE", root / "cache"), patch.object(
                    doris, "free_bytes", side_effect=[10 ** 15, 0]):
                with self.assertRaises(ValueError):
                    doris.require_space(selected)
            with patch.object(doris, "HOME", root / "missing"), patch.object(
                    doris, "CACHE", root / "cache"), patch.object(
                    doris, "free_bytes", side_effect=[10 ** 15, 10 ** 15]):
                self.assertIsNone(doris.require_space(selected))

    def test_be_host_requires_map_count_and_no_swap(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            maximum, swaps = root / "max_map_count", root / "swaps"
            maximum.write_text("2000000\n")
            swaps.write_text("Filename\tType\tSize\tUsed\tPriority\n")
            with patch.object(doris, "MAX_MAP_COUNT", maximum), patch.object(doris, "SWAPS", swaps):
                self.assertEqual(doris.require_be_host()["max_map_count"], 2000000)
                maximum.write_text("65530\n")
                with self.assertRaises(ValueError):
                    doris.require_be_host()
                maximum.write_text("2000000\n")
                swaps.write_text("Filename\tType\tSize\tUsed\tPriority\n/dev/sda2\tpartition\t1\t0\t-2\n")
                with self.assertRaises(ValueError):
                    doris.require_be_host()

    def test_occupied_port_and_systemd_file_limits(self):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("0.0.0.0", 0))
            listener.listen(1)
            port = listener.getsockname()[1]
            with self.assertRaises(ValueError):
                doris.assert_ports_free([port])
        finally:
            listener.close()
        with patch.object(doris, "owned_file") as owned:
            doris.unit("ambari-doris-fe.service", "doris", "/bin/bash",
                       {"JAVA_HOME": "/usr/lib/jvm/java-17-openjdk"}, Path("/var/lib/doris/fe"),
                       "/var/lib/doris/fe/bin/start_fe.sh")
        content = owned.call_args[0][1]
        self.assertIn("LimitNOFILE=655350", content)
        self.assertIn("LimitNPROC=65536", content)
        self.assertIn("ExecStart=/bin/bash /var/lib/doris/fe/bin/start_fe.sh", content)

    def test_fe_heap_rewrites_java_17_options(self):
        text = ('# comment\nJAVA_OPTS_FOR_JDK_17="-Dfile.encoding=UTF-8 -Xmx8192m -Xms8192m '
                '--add-opens=java.base/java.lang=ALL-UNNAMED"\n')
        result = doris.apply_fe_heap(text, "4G")
        self.assertIn("-Xmx4G -Xms4G", result)
        self.assertNotIn("8192m", result)
        self.assertIn("--add-opens=java.base/java.lang=ALL-UNNAMED", result)
        appended = doris.apply_fe_heap("# no java opts\n", "3G")
        self.assertIn('JAVA_OPTS_FOR_JDK_17="-Xmx3G -Xms3G"', appended)


if __name__ == "__main__":
    unittest.main()

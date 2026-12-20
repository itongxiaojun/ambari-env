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
import os
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "mpacks/tidb/extensions/TIDB/1.0/services/TIDB/package/scripts"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))

import tidb_archive  # noqa: E402
import tidb_config  # noqa: E402

# Load the package runtime under a unique module name. Several service packs
# ship their own scripts/runtime.py; importing it as the bare name "runtime"
# makes `unittest discover` share one module object across packages.
_runtime_spec = importlib.util.spec_from_file_location(
    "tidb_runtime", str(SCRIPTS / "runtime.py"))
runtime = importlib.util.module_from_spec(_runtime_spec)
sys.modules["tidb_runtime"] = runtime
_runtime_spec.loader.exec_module(runtime)

launcher_spec = importlib.util.spec_from_file_location(
    "tidb_launcher_test", str(SCRIPTS / "launcher.py"))
launcher = importlib.util.module_from_spec(launcher_spec)
launcher_spec.loader.exec_module(launcher)


def default_contents():
    base = ROOT / "mpacks/tidb/extensions/TIDB/1.0/services/TIDB/configuration"
    contents = {}
    for role in ("pd", "tikv", "tidb"):
        document = ElementTree.parse(str(base / ("tidb-%s-conf.xml" % role))).getroot()
        contents["tidb-%s-conf" % role] = {"content": document.findtext("property/value")}
    return contents


def parameters(**overrides):
    value = {
        "component": "check",
        "hostname": "node1",
        "pd_hosts": "node1",
        "tikv_hosts": "node2",
        "tidb_hosts": "node3",
        "service_user": "tidb",
        "pd_data_dir": "/var/lib/tidb/pd",
        "tikv_data_dir": "/var/lib/tidb/tikv",
        "log_dir": "/var/lib/tidb/log",
        "pd_client_port": "2379",
        "pd_peer_port": "2380",
        "tikv_client_port": "20160",
        "tikv_status_port": "20180",
        "tidb_mysql_port": "4000",
        "tidb_status_port": "10080",
        "root_password": "private-test-root-password",
        "native_configs": {"schema_version": 1, "types": default_contents()},
    }
    value.update(overrides)
    return value


def request(action="check", **overrides):
    return {
        "schema_version": 1,
        "definition_snapshot": "a" * 64,
        "execution_id": "12345678-1234-4234-8234-123456789abc",
        "task_id": 5,
        "action": action,
        "parameters": parameters(**overrides),
    }


class TidbMetadataTests(unittest.TestCase):
    def test_source_constants_match_source_json(self):
        source = json.loads((ROOT / "mpacks/tidb/source.json").read_text())
        self.assertEqual(tidb_config.VERSION, source["software_version"])
        self.assertEqual(source["software_license"], "Apache-2.0")
        self.assertEqual(source["validation_status"], "IMPLEMENTED_PENDING_ACCEPTANCE")
        self.assertEqual(source["platforms"],
                         [{"os": "rocky", "major": 8, "architecture": "x86_64"}])
        for role, spec in tidb_config.PACKAGES.items():
            recorded = source["packages"][role]
            with self.subTest(role=role):
                for key in ("url", "file", "sha256", "sha512", "member", "binary_sha256"):
                    self.assertEqual(spec[key], recorded[key])
                self.assertEqual(spec["size"], recorded["size"])
                self.assertTrue(spec["url"].startswith("https://tiup-mirrors.pingcap.com/"))
                self.assertEqual(len(spec["sha256"]), 64)
                self.assertEqual(len(spec["sha512"]), 128)
        self.assertEqual(source["source"]["url"], tidb_config.PACKAGES["tidb"]["url"])
        self.assertEqual(source["source"]["sha256"], tidb_config.PACKAGES["tidb"]["sha256"])
        self.assertEqual(source["source"]["sha512"], tidb_config.PACKAGES["tidb"]["sha512"])

    def test_metadata_components_configuration_theme_and_quicklinks(self):
        base = ROOT / "mpacks/tidb/extensions/TIDB/1.0/services/TIDB"
        metadata = ElementTree.parse(str(base / "metainfo.xml"))
        self.assertEqual(metadata.findtext("services/service/name"), "TIDB")
        self.assertEqual(metadata.findtext("services/service/version"), "8.5.0")
        components = {part.findtext("name") for part in
                      metadata.findall("services/service/components/component")}
        self.assertEqual(components, {"TIDB", "TIKV", "TIDB_PD"})
        self.assertEqual(len(metadata.findall(
            "services/service/components/component/customCommands/customCommand")), 3)
        dependencies = {item.text for item in
                        metadata.findall("services/service/configuration-dependencies/config-type")}
        self.assertEqual(dependencies, {"tidb-env", "tidb-pd-conf", "tidb-tikv-conf",
                                        "tidb-tidb-conf"})
        extension = ElementTree.parse(str(base.parent.parent / "metainfo.xml"))
        self.assertEqual(extension.findtext("prerequisites/min-stack-versions/stack/name"), "REDOOP")
        self.assertEqual(extension.findtext("prerequisites/min-stack-versions/stack/version"), "9.2.0")
        env = ElementTree.parse(str(base / "configuration/tidb-env.xml")).getroot()
        properties = {item.findtext("name"): item for item in env.findall("property")}
        self.assertEqual(properties["root_password"].findtext("property-type"), "PASSWORD")
        self.assertFalse(properties["root_password"].findtext("value"))
        for name in ("pd_hosts", "tikv_hosts", "tidb_hosts"):
            self.assertTrue(properties[name].findtext("value-attributes/empty-value-valid"))
        for name in ("pd_data_dir", "tikv_data_dir", "log_dir"):
            self.assertIn(name, properties)
        contents = {}
        for role in ("pd", "tikv", "tidb"):
            config = ElementTree.parse(str(base / ("configuration/tidb-%s-conf.xml" % role))).getroot()
            item = config.find("property")
            self.assertEqual(item.findtext("name"), "content")
            contents[role] = item.findtext("value")
            self.assertIn("{{", contents[role])
        for placeholder in ("{{member_name}}", "{{initial_cluster}}", "{{log_file}}"):
            self.assertIn(placeholder, contents["pd"])
        for placeholder in ("{{tikv_addr}}", "{{pd_endpoints}}", "{{tikv_data_dir}}"):
            self.assertIn(placeholder, contents["tikv"])
        for placeholder in ("{{tidb_mysql_port}}", "{{tidb_status_port}}", "{{listen_host}}"):
            self.assertIn(placeholder, contents["tidb"])
        theme = json.loads((base / "themes/theme.json").read_text())["configuration"]
        placed = {item["config"] for item in theme["placement"]["configs"]}
        self.assertEqual(placed, {
            "tidb-pd-conf/content", "tidb-tikv-conf/content", "tidb-tidb-conf/content",
            "tidb-env/pd_hosts", "tidb-env/tikv_hosts", "tidb-env/tidb_hosts",
            "tidb-env/service_user", "tidb-env/pd_data_dir", "tidb-env/tikv_data_dir",
            "tidb-env/log_dir", "tidb-env/pd_client_port", "tidb-env/pd_peer_port",
            "tidb-env/tikv_client_port", "tidb-env/tikv_status_port",
            "tidb-env/tidb_mysql_port", "tidb-env/tidb_status_port",
            "tidb-env/root_password"})
        links = json.loads((base / "quicklinks/quicklinks.json").read_text())["configuration"]["links"]
        self.assertEqual({link["component_name"] for link in links},
                         {"TIDB", "TIKV", "TIDB_PD"})
        for link in links:
            self.assertEqual(link["port"]["site"], "tidb-env")

    def test_shared_files_match_repository_sources(self):
        manifest = json.loads((ROOT / "mpacks/tidb/shared-files.json").read_text())
        self.assertEqual(manifest["schema_version"], 1)
        self.assertEqual({item["source"] for item in manifest["files"]}, {
            "shared/observations.py", "shared/managed_runtime.py",
            "shared/managed_service.py", "shared/managed_service_v2.py",
            "shared/managed_topology.py", "shared/verified_archive.py",
            "shared/native_config.py", "shared/content_formats.py",
            "shared/content_files.py"})
        for item in manifest["files"]:
            self.assertEqual(hashlib.sha256((ROOT / item["source"]).read_bytes()).hexdigest(),
                             item["digest"])


class TidbConfigurationTests(unittest.TestCase):
    def test_settings_defaults_and_rejections(self):
        value = tidb_config.settings(parameters())
        self.assertEqual(value["pd_hosts"], ["node1"])
        self.assertEqual(value["service_user"], "tidb")
        self.assertEqual(value["pd_client_port"], 2379)
        self.assertEqual(value["tidb_status_port"], 10080)
        for change in (
                {"pd_hosts": "node1,node2"},
                {"pd_hosts": "node1,node1"},
                {"pd_hosts": "bad host"},
                {"pd_client_port": "2379", "pd_peer_port": "2379"},
                {"root_password": "short"},
                {"root_password": ""},
                {"pd_data_dir": "/tmp/pd"},
                {"pd_data_dir": "/var/lib/tidb/tikv"},
                {"log_dir": "/var/lib/tidb/pd"},
                {"service_user": "root"}):
            with self.subTest(change=change):
                with self.assertRaises(ValueError):
                    tidb_config.settings(parameters(**change))

    def test_pd_member_names_and_initial_cluster_are_sorted_and_unique(self):
        hosts = ["node3", "node1", "node2"]
        self.assertEqual([tidb_config.member_name(host) for host in hosts],
                         ["pd-node3", "pd-node1", "pd-node2"])
        self.assertEqual(tidb_config.initial_cluster(hosts, 2380),
                         "pd-node1=http://node1:2380,pd-node2=http://node2:2380,"
                         "pd-node3=http://node3:2380")
        self.assertEqual(tidb_config.initial_cluster(hosts, 2380),
                         tidb_config.initial_cluster(list(reversed(hosts)), 2380))
        self.assertEqual(tidb_config.cluster_token(hosts, 2379, 2380),
                         tidb_config.cluster_token(sorted(hosts), 2379, 2380))
        self.assertEqual(len({tidb_config.member_name(host) for host in hosts}), 3)

    def test_placeholders_render_per_role_and_host(self):
        base = parameters(pd_hosts="node3,node1,node2", hostname="node1")
        pd_text = tidb_config.render_configuration(base, "pd", "node1", "new")
        self.assertIn('name = "pd-node1"', pd_text)
        self.assertIn('initial-cluster = "pd-node1=http://node1:2380,'
                      'pd-node2=http://node2:2380,pd-node3=http://node3:2380"', pd_text)
        self.assertIn('initial-cluster-state = "new"', pd_text)
        self.assertIn('filename = "/var/lib/tidb/log/pd.log"', pd_text)
        existing = tidb_config.render_configuration(base, "pd", "node1", "existing")
        self.assertIn('initial-cluster-state = "existing"', existing)
        tikv_text = tidb_config.render_configuration(base, "tikv", "node2", "new")
        self.assertIn('advertise-addr = "node2:20160"', tikv_text)
        self.assertIn('endpoints = ["node1:2379", "node2:2379", "node3:2379"]', tikv_text)
        self.assertIn('data-dir = "/var/lib/tidb/tikv"', tikv_text)
        tidb_text = tidb_config.render_configuration(base, "tidb", "node3", "new")
        self.assertIn("host = \"0.0.0.0\"", tidb_text)
        self.assertIn("port = 4000", tidb_text)
        self.assertIn("status.status-port = 10080", tidb_text)
        self.assertNotIn("[pd]", tidb_text)
        self.assertNotIn("{{", tidb_text)
        with self.assertRaises(ValueError):
            tidb_config.render_configuration(base, "tikv", "node1", "new")

    def test_unknown_placeholder_and_managed_or_invalid_toml_are_rejected(self):
        base = parameters()
        types = base["native_configs"]["types"]
        cases = [
            ("pd", "pd", "{{unknown_placeholder}}"),
            ("pd", "pd", 'name = "pd-node1"\n'),
        ]
        for role, config_role, replacement in cases:
            bad = parameters()
            bad["native_configs"] = {"schema_version": 1, "types": {
                **default_contents(),
                "tidb-%s-conf" % config_role: {"content": replacement},
            }}
            with self.subTest(role=role, replacement=replacement[:20]):
                with self.assertRaises(ValueError):
                    tidb_config.render_configuration(bad, role, "node1", "new")
        # Hard-coded member identity that differs from the assigned host.
        bad = parameters()
        content = default_contents()["tidb-pd-conf"]["content"].replace(
            'name = "{{member_name}}"', 'name = "pd-foreign"')
        bad["native_configs"]["types"]["tidb-pd-conf"] = {"content": content}
        with self.assertRaises(ValueError):
            tidb_config.render_configuration(bad, "pd", "node1", "new")
        # The legacy status = port spelling must fail.
        bad = parameters()
        content = default_contents()["tidb-tidb-conf"]["content"].replace(
            "status.status-port = {{tidb_status_port}}", "status = {{tidb_status_port}}")
        bad["native_configs"]["types"]["tidb-tidb-conf"] = {"content": content}
        with self.assertRaises(ValueError):
            tidb_config.render_configuration(bad, "tidb", "node3", "new")
        # TiDB 8.5.0 rejects a [pd] table at startup; the package rejects it first.
        bad = parameters()
        content = default_contents()["tidb-tidb-conf"]["content"] + "\n[pd]\nendpoints = [\"node1:2379\"]\n"
        bad["native_configs"]["types"]["tidb-tidb-conf"] = {"content": content}
        with self.assertRaises(ValueError):
            tidb_config.render_configuration(bad, "tidb", "node3", "new")
        # Duplicate keys, missing managed keys and invalid TOML fail.
        for role, host, content in (
                ("pd", "node1", "name = 'pd-node1'\nname = 'pd-node1'\n"),
                ("tikv", "node2", "[server]\naddr = '0.0.0.0:20160'\n"),
                ("tidb", "node3", "not toml at all\n")):
            bad = parameters()
            bad["native_configs"]["types"]["tidb-%s-conf" % role] = {"content": content}
            with self.subTest(role=role), self.assertRaises(ValueError):
                tidb_config.render_configuration(bad, role, host, "new")
        with self.assertRaises(ValueError):
            tidb_config.parse_toml("a = 1\na = 2\n")

    def test_configuration_digest_is_deterministic_and_content_sensitive(self):
        base = parameters()
        first = tidb_config.configuration_sha256(base, "node1", "pd")
        second = tidb_config.configuration_sha256(parameters(), "node1", "pd")
        self.assertEqual(first, second)
        changed = parameters()
        changed["native_configs"]["types"]["tidb-pd-conf"] = {
            "content": default_contents()["tidb-pd-conf"]["content"] + "\n# changed\n"}
        self.assertNotEqual(first, tidb_config.configuration_sha256(changed, "node1", "pd"))

    def test_pd_bootstrap_state_distinguishes_new_and_existing_data(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertEqual(tidb_config.state_for_data_dir(root / "missing"), "new")
            data_dir = root / "pd"
            data_dir.mkdir()
            (data_dir / tidb_config.OWNERSHIP_MARKER).write_text("{}")
            self.assertEqual(tidb_config.state_for_data_dir(data_dir), "new")
            (data_dir / "member").mkdir()
            self.assertEqual(tidb_config.state_for_data_dir(data_dir), "existing")

    def test_tikv_unit_requires_large_file_limit_and_no_password(self):
        tikv = runtime.unit_text("tikv", "tidb", "/var/lib/tidb/tikv")
        self.assertIn("LimitNOFILE=131072", tikv)
        self.assertIn("ExecStart=", tikv)
        self.assertIn("launcher.py tikv", tikv)
        self.assertNotIn("private-test-root-password", tikv)
        for role in ("pd", "tidb"):
            self.assertIn("LimitNOFILE=65536", runtime.unit_text(role, "tidb", "/var/lib/tidb/pd"))

    def test_platform_guard_requires_rocky_linux_x86_64(self):
        with patch.object(runtime.platform, "system", return_value="Linux"), \
                patch.object(runtime.platform, "machine", return_value="aarch64"):
            with self.assertRaises(ValueError):
                runtime.require_platform()
        with patch.object(runtime.platform, "system", return_value="Linux"), \
                patch.object(runtime.platform, "machine", return_value="x86_64"), \
                patch.object(runtime, "platform_identity", return_value=("ubuntu", "22")):
            with self.assertRaises(ValueError):
                runtime.require_platform()
        with patch.object(runtime.platform, "system", return_value="Linux"), \
                patch.object(runtime.platform, "machine", return_value="x86_64"), \
                patch.object(runtime, "platform_identity", return_value=("rocky", "8")):
            self.assertIsNone(runtime.require_platform())


class TidbArchiveTests(unittest.TestCase):
    def _archive(self, directory, members):
        path = Path(directory) / "archive.tar.gz"
        with tarfile.open(str(path), "w:gz") as archive:
            for name, kind, data in members:
                info = tarfile.TarInfo(name)
                if kind == "file":
                    info.size = len(data)
                    archive.addfile(info, io.BytesIO(data))
                else:
                    info.type = tarfile.SYMTYPE
                    info.linkname = "elsewhere"
                    archive.addfile(info)
        return path

    def test_archive_extracts_only_the_pinned_regular_member(self):
        with tempfile.TemporaryDirectory() as directory:
            data = b"\x7fELF-tidb-server"
            expected = hashlib.sha256(data).hexdigest()
            archive = self._archive(directory, [("tidb-server", "file", data)])
            destination = Path(directory) / "tidb-server"
            tidb_archive._extract_member(archive, "tidb-server", destination, expected)
            self.assertEqual(destination.read_bytes(), data)
            destination.unlink()
            with self.assertRaises(ValueError):
                tidb_archive._extract_member(archive, "tidb-server", destination, "0" * 64)
            self.assertFalse(destination.exists())
            extra = self._archive(directory, [("tidb-server", "file", data),
                                              ("other", "file", b"x")])
            with self.assertRaises(ValueError):
                tidb_archive._extract_member(extra, "tidb-server",
                                             Path(directory) / "out", expected)
            link = self._archive(directory, [("tidb-server", "link", b"")])
            with self.assertRaises(ValueError):
                tidb_archive._extract_member(link, "tidb-server",
                                             Path(directory) / "out", expected)

    def test_cache_digest_and_size_are_verified(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "archive.tar.gz"
            data = b"cached-distribution"
            path.write_bytes(data)
            spec = {
                "file": path.name,
                "sha256": hashlib.sha256(data).hexdigest(),
                "sha512": hashlib.sha512(data).hexdigest(),
                "size": len(data),
            }
            tidb_archive._verify_cache(path, spec)
            for change in ({"sha256": "0" * 64}, {"sha512": "0" * 128}, {"size": len(data) + 1}):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    tidb_archive._verify_cache(path, dict(spec, **change))
            with self.assertRaises(ValueError):
                tidb_archive._verify_cache(path, dict(spec, sha256=spec["sha256"] + "x"))


class TidbRuntimeTests(unittest.TestCase):
    def test_configuration_marker_detects_stale_or_foreign_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(runtime, "CONF_DIR", root):
                config = root / "pd.toml"
                config.write_text("name = 'pd-node1'\n")
                runtime_data = {
                    "schema_version": 1, "service": "TIDB", "role": "pd",
                    "host": "node1", "config_sha256": "a" * 64,
                    "config_file_sha256": hashlib.sha256(config.read_bytes()).hexdigest(),
                }
                runtime_file = root / runtime.RUNTIME_FILES["pd"]
                runtime_file.write_text(json.dumps(runtime_data, sort_keys=True))
                marker = root / runtime.MARKER_FILES["pd"]
                marker.write_text(json.dumps({
                    "schema_version": 1, "service": "TIDB", "role": "pd",
                    "host": "node1", "config_sha256": "a" * 64,
                    "config_file_sha256": runtime_data["config_file_sha256"],
                    "runtime_sha256": hashlib.sha256(runtime_file.read_bytes()).hexdigest(),
                }, sort_keys=True))
                self.assertTrue(runtime.configuration_applied("pd"))
                config.write_text("name = 'pd-node2'\n")
                self.assertFalse(runtime.configuration_applied("pd"))
                config.write_text("name = 'pd-node1'\n")
                marker.write_text("not json")
                self.assertFalse(runtime.configuration_applied("pd"))

    def test_runtime_document_never_contains_the_root_password(self):
        values = tidb_config.settings(parameters())
        document = runtime.runtime_document(
            values, "pd", "node1", "a" * 64, "b" * 64, "new")
        encoded = json.dumps(document, sort_keys=True)
        self.assertNotIn(values["root_password"], encoded)
        self.assertNotIn("root_password", document)
        self.assertEqual(document["role"], "pd")
        self.assertEqual(document["initial_cluster_state"], "new")
        self.assertEqual(document["pd_hosts"], ["node1"])

    def test_root_password_is_initialized_from_an_empty_root(self):
        observed = []
        state = {"initialized": False}

        def run(host, port, password, statement, timeout=30):
            observed.append((password, statement))
            if statement == "SELECT 1":
                if password == "new-secret" and state["initialized"]:
                    return 0, "1\n", ""
                if not password and not state["initialized"]:
                    return 0, "1\n", ""
                return 1, "", "access denied"
            if statement.startswith("ALTER USER"):
                state["initialized"] = True
                return 0, "", ""
            return 1, "", ""

        with patch.object(runtime, "run_mysql", side_effect=run):
            self.assertTrue(runtime.ensure_root_password("node3", 4000, "new-secret"))
        self.assertIn(("", "ALTER USER 'root'@'%' IDENTIFIED BY 'new-secret'"), observed)
        self.assertIn(("new-secret", "SELECT 1"), observed)

    def test_root_password_failure_is_clear_and_never_leaks_secret(self):
        with patch.object(runtime, "run_mysql", return_value=(1, "", "denied")), \
                patch.object(runtime.time, "monotonic", side_effect=[0, 100]), \
                patch.object(runtime.time, "sleep"):
            with self.assertRaises(runtime.CheckFailure) as failure:
                runtime.ensure_root_password("node3", 4000, "private-secret")
        self.assertEqual(failure.exception.observation["stage"], "root_auth")
        self.assertNotIn("private-secret",
                         json.dumps(failure.exception.observation, sort_keys=True))

    def test_mysql_client_receives_password_only_in_environment(self):
        captured = {}

        def run(command, **kwargs):
            captured["command"] = command
            captured["env"] = kwargs["env"]
            return SimpleNamespace(returncode=0, stdout="1\n", stderr="")

        with patch.object(runtime, "_mysql_client", return_value="/usr/bin/mysql"), \
                patch.object(runtime.subprocess, "run", side_effect=run):
            code, stdout, unused = runtime.run_mysql("node3", 4000, "top-secret", "SELECT 1")
        self.assertEqual(code, 0)
        self.assertEqual(stdout.strip(), "1")
        self.assertNotIn("top-secret", " ".join(captured["command"]))
        self.assertEqual(captured["env"]["MYSQL_PWD"], "top-secret")
        self.assertTrue(all("top-secret" not in str(arg) for arg in captured["command"]))

    def test_start_does_not_restart_an_active_configured_component(self):
        value = request("start", component="tikv", hostname="node2")
        with patch.object(runtime, "installed", return_value={}), \
                patch.object(runtime, "runtime_matches", return_value=True), \
                patch.object(runtime, "unit_observation",
                             return_value={"active_state": "active"}) as unit, \
                patch.object(runtime, "configuration_applied", return_value=True), \
                patch.object(runtime, "wait_local_ready", return_value=True):
            observed = runtime.start(value["parameters"])
        self.assertTrue(observed["local_ready"])
        self.assertFalse(observed["restarted"])
        unit.assert_called_once_with(runtime.UNITS["tikv"], None)

    def test_start_restarts_when_configuration_marker_is_stale(self):
        value = request("start", component="tikv", hostname="node2")

        def unit(name, action=None):
            self.assertEqual(name, runtime.UNITS["tikv"])
            if action is None:
                return {"active_state": "active"}
            return {"active_state": "active" if action == "start" else "inactive"}

        with patch.object(runtime, "installed", return_value={}), \
                patch.object(runtime, "runtime_matches", return_value=True), \
                patch.object(runtime, "unit_observation", side_effect=unit), \
                patch.object(runtime, "configuration_applied", side_effect=[False, True]), \
                patch.object(runtime, "wait_local_ready", return_value=True), \
                patch.object(runtime, "wait_ports_free", return_value=None):
            observed = runtime.start(value["parameters"])
        self.assertTrue(observed["restarted"])

    def test_stop_keeps_data_and_status_requires_an_active_unit(self):
        value = request("stop", component="pd", hostname="node1")
        with patch.object(runtime, "unit_observation",
                          return_value={"active_state": "inactive"}) as unit:
            observed = runtime.stop(value["parameters"])
        self.assertFalse(observed["data_removed"])
        unit.assert_called_once_with(runtime.UNITS["pd"], "stop")
        with patch.object(runtime, "unit_observation",
                          return_value={"active_state": "inactive"}):
            with self.assertRaises(RuntimeError):
                runtime.status(value["parameters"])

    def test_launcher_databases_use_pd_endpoints_from_protected_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "tidb.toml"
            config.write_text("host = '0.0.0.0'\n")
            runtime_file = root / "tidb-runtime.json"
            runtime_data = {
                "schema_version": 1, "service": "TIDB", "software_version": "8.5.0",
                "role": "tidb", "host": "node3", "config_file": str(config),
                "binary": "/opt/ambari-mpacks/tidb/8.5.0/tidb-server",
                "config_sha256": "a" * 64,
                "config_file_sha256": hashlib.sha256(config.read_bytes()).hexdigest(),
                "pd_endpoints": ["node1:2379", "node2:2379"],
            }
            runtime_file.write_text(json.dumps(runtime_data, sort_keys=True))
            marker = root / "tidb-started.json"
            with patch.dict(launcher.RUNTIME, {"tidb": str(runtime_file)}), \
                    patch.dict(launcher.MARKER, {"tidb": str(marker)}), \
                    patch.object(launcher.os, "execve") as execve, \
                    patch.object(sys, "argv", ["launcher.py", "tidb"]):
                launcher.main()
            arguments = execve.call_args[0][1]
            self.assertEqual(execve.call_args[0][0],
                             "/opt/ambari-mpacks/tidb/8.5.0/tidb-server")
            self.assertIn("--store=tikv", arguments)
            self.assertIn("--path=node1:2379,node2:2379", arguments)
            marker_data = json.loads(marker.read_text())
            self.assertEqual(marker_data["role"], "tidb")
            self.assertNotIn("password", json.dumps(marker_data))

    def test_runtime_main_writes_structured_result_for_failures(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "request.json"
            destination = root / "result.json"
            value = request("version", component="tikv", hostname="node2")
            source.write_text(json.dumps(value))
            with patch.object(runtime, "execute", side_effect=RuntimeError("boom")), \
                    patch.object(sys, "argv", ["runtime.py", str(source), str(destination)]):
                with self.assertRaises(SystemExit) as exit_error:
                    runtime.main()
            self.assertEqual(exit_error.exception.code, 1)
            result = json.loads(destination.read_text())
            self.assertEqual(result["outcome"], "UNRESOLVED")
            self.assertEqual(result["execution_id"], value["execution_id"])
            self.assertEqual(result["action"], "version")

    def test_version_action_reports_software_observation(self):
        value = request("version", component="tikv", hostname="node2")
        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "installed", return_value={"version": "8.5.0"}):
            observed = runtime.execute(value)
        self.assertEqual(observed["software"]["version"], "8.5.0")


class TidbServiceCheckTests(unittest.TestCase):
    def test_pd_check_requires_assigned_members_leader_version_and_config(self):
        values = tidb_config.settings(parameters(), include_content=False)
        members = [{
            "name": "pd-node1", "member_id": 1,
            "client_urls": ["http://node1:2379"],
            "peer_urls": ["http://node1:2380"],
            "binary_version": "v8.5.0",
        }]
        with patch.object(runtime, "_pd_members",
                          return_value=(members, "pd-node1")), \
                patch.object(runtime, "_pd_config",
                             return_value={"name": "pd-node1",
                                           "data-dir": "/var/lib/tidb/pd"}):
            observed = runtime._check_pd(values)
        self.assertEqual(observed["leader"], "pd-node1")
        self.assertEqual(observed["quorum"]["available"], True)
        with patch.object(runtime, "_pd_members",
                          return_value=([dict(members[0], name="pd-foreign")], "pd-foreign")), \
                patch.object(runtime, "_pd_config", return_value={"name": "pd-foreign"}):
            with self.assertRaises(runtime.CheckFailure) as failure:
                runtime._check_pd(values)
        self.assertEqual(failure.exception.observation["stage"], "pd_membership")
        with patch.object(runtime, "_pd_members", return_value=(members, None)), \
                patch.object(runtime, "_pd_config",
                             return_value={"name": "pd-node1",
                                           "data-dir": "/var/lib/tidb/pd"}):
            with self.assertRaises(runtime.CheckFailure) as failure:
                runtime._check_pd(values)
        self.assertEqual(failure.exception.observation["stage"], "pd_leader")
        with patch.object(runtime, "_pd_members",
                          return_value=([dict(members[0], binary_version="v8.4.0")],
                                        "pd-node1")), \
                patch.object(runtime, "_pd_config",
                             return_value={"name": "pd-node1",
                                           "data-dir": "/var/lib/tidb/pd"}):
            with self.assertRaises(runtime.CheckFailure) as failure:
                runtime._check_pd(values)
        self.assertEqual(failure.exception.observation["stage"], "pd_version")

    def test_tikv_check_requires_assigned_up_stores_and_running_config(self):
        values = tidb_config.settings(parameters(), include_content=False)
        config = {
            "storage": {"data-dir": "/var/lib/tidb/tikv"},
            "server": {"addr": "0.0.0.0:20160", "status-addr": "0.0.0.0:20180"},
        }
        with patch.object(runtime, "_tikv_status", return_value=""), \
                patch.object(runtime, "_tikv_config", return_value=config), \
                patch.object(runtime, "_pd_stores", return_value={"stores": [
                    {"store": {"address": "node2:20160", "state_name": "Up",
                               "version": "8.5.0"}}]}):
            observed = runtime._check_tikv(values)
        self.assertTrue(observed["all_up"])
        with patch.object(runtime, "_tikv_status", return_value=""), \
                patch.object(runtime, "_tikv_config", return_value=config), \
                patch.object(runtime, "_pd_stores", return_value={"stores": [
                    {"store": {"address": "node2:20160", "state_name": "Down"}}]}):
            with self.assertRaises(runtime.CheckFailure) as failure:
                runtime._check_tikv(values)
        self.assertEqual(failure.exception.observation["stage"], "tikv_store_state")
        with patch.object(runtime, "_tikv_status", return_value=""), \
                patch.object(runtime, "_tikv_config", return_value=config), \
                patch.object(runtime, "_pd_stores", return_value={"stores": []}):
            with self.assertRaises(runtime.CheckFailure) as failure:
                runtime._check_tikv(values)
        self.assertEqual(failure.exception.observation["stage"], "tikv_stores")

    def test_tidb_check_requires_version_config_and_sql(self):
        values = tidb_config.settings(parameters(), include_content=False)
        config = {"port": 4000, "status": {"status-port": 10080},
                  "store": "tikv", "path": "node1:2379"}
        probe = {"host": "node3", "database": "ambari_mpack_tidb_x_0",
                 "version": "8.0.11-TiDB-v8.5.0", "cleanup": True}
        with patch.object(runtime, "_tidb_status",
                          return_value="8.0.11-TiDB-v8.5.0"), \
                patch.object(runtime, "_tidb_config", return_value=config), \
                patch.object(runtime, "_sql_probe", return_value=probe):
            observed = runtime._check_tidb(values, "12345678-1234-4234-8234-123456789abc")
        self.assertEqual(observed["versions"]["node3"], "8.0.11-TiDB-v8.5.0")
        with patch.object(runtime, "_tidb_status", return_value="8.0.11-TiDB-v8.4.0"), \
                patch.object(runtime, "_tidb_config", return_value=config):
            with self.assertRaises(runtime.CheckFailure) as failure:
                runtime._check_tidb(values, "12345678-1234-4234-8234-123456789abc")
        self.assertEqual(failure.exception.observation["stage"], "tidb_version")

    def test_sql_probe_creates_reads_and_cleans_only_its_own_database(self):
        values = tidb_config.settings(parameters(), include_content=False)
        statements = []
        state = {}

        def run(host, port, password, statement, timeout=30):
            statements.append(statement)
            if statement == "SELECT VERSION()":
                return 0, "8.0.11-TiDB-v8.5.0\n", ""
            if statement.startswith("CREATE DATABASE"):
                state["database"] = statement.split("`")[1]
                return 0, "", ""
            if statement.startswith("CREATE TABLE") or statement.startswith("INSERT"):
                return 0, "", ""
            if statement.startswith("SELECT v FROM"):
                return 0, state["token"] + "\n", ""
            if statement.startswith("INSERT INTO"):
                return 0, "", ""
            if statement.startswith("DROP DATABASE"):
                return 0, "", ""
            if statement.startswith("SELECT COUNT"):
                return 0, "0\n", ""
            return 1, "", ""

        def insert(host, port, password, statement, timeout=30):
            if statement.startswith("INSERT"):
                state["token"] = statement.split("'")[1]
            return run(host, port, password, statement, timeout=timeout)

        with patch.object(runtime, "run_mysql", side_effect=insert):
            probe = runtime._sql_probe("node3", values, "execution-1", 0)
        self.assertTrue(probe["cleanup"])
        self.assertTrue(probe["database"].startswith("ambari_mpack_tidb_"))
        self.assertTrue(any(statement.startswith("CREATE DATABASE") for statement in statements))
        self.assertTrue(any(statement.startswith("DROP DATABASE") for statement in statements))
        self.assertFalse(any("root_password" in statement for statement in statements))

    def test_sql_probe_failure_still_attempts_cleanup_and_hides_secret(self):
        values = tidb_config.settings(parameters(), include_content=False)

        def run(host, port, password, statement, timeout=30):
            if statement == "SELECT VERSION()":
                return 0, "8.0.11-TiDB-v8.5.0\n", ""
            if statement.startswith("SELECT v FROM"):
                return 1, "", "denied"
            return 0, "0\n" if statement.startswith("SELECT COUNT") else "", ""

        with patch.object(runtime, "run_mysql", side_effect=run) as run_mysql:
            with self.assertRaises(runtime.CheckFailure) as failure:
                runtime._sql_probe("node3", values, "execution-1", 0)
        self.assertEqual(failure.exception.observation["stage"], "sql_read")
        self.assertNotIn(values["root_password"],
                         json.dumps(failure.exception.observation, sort_keys=True))
        self.assertTrue(any("DROP DATABASE IF EXISTS" in str(call.args[3])
                            for call in run_mysql.call_args_list))

    def test_full_service_check_aggregates_all_three_replicas_without_secret(self):
        value = request("check", component="check")
        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "installed", return_value={}), \
                patch.object(runtime, "_check_pd", return_value={"hosts": ["node1"]}), \
                patch.object(runtime, "_check_tikv", return_value={"hosts": ["node2"]}), \
                patch.object(runtime, "_check_tidb", return_value={"hosts": ["node3"]}):
            observed = runtime.check(value)
        self.assertEqual(observed["service"], "TIDB")
        self.assertEqual(observed["version"], "8.5.0")
        self.assertNotIn(value["parameters"]["root_password"],
                         json.dumps(observed, sort_keys=True))
        with patch.object(runtime, "require_platform"):
            with self.assertRaises(ValueError):
                runtime.check(request("check", component="TIDB"))


if __name__ == "__main__":
    unittest.main()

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
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "mpacks/streampark"
SCRIPTS = PACK / "extensions/STREAMPARK/1.0/services/STREAMPARK/package/scripts"
BASE = PACK / "extensions/STREAMPARK/1.0/services/STREAMPARK"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))
import streampark_config as cfg  # noqa: E402
from content_formats import parse_yaml  # noqa: E402


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runtime = load("streampark_runtime_test", SCRIPTS / "runtime.py")
launcher = load("streampark_launcher_test", SCRIPTS / "launcher.py")
JDK = {
    "java_home": "/usr/lib/jvm/java-17-openjdk",
    "java_binary": "/usr/lib/jvm/java-17-openjdk/bin/java",
    "version": "17.0.21",
    "major": 17,
}
EXECUTION = "12345678-1234-4234-8234-123456789abc"
PASSWORD = "LabPassword-2026"
DB_PASSWORD = "LabDatabase-2026"
HOSTS = "node1.ambari-cluster.local,node2.ambari-cluster.local"


def parameters(**overrides):
    values = {
        "component": "server",
        "hostname": "node1.ambari-cluster.local",
        "server_hosts": HOSTS,
        "server_port": "10010",
        "data_directory": "/var/lib/ambari-streampark",
        "workspace_directory": "/mnt/juicefs/streampark/workspace",
        "db_mode": "mysql",
        "db_host": "node3.ambari-cluster.local",
        "db_port": "4000",
        "db_name": "streampark",
        "db_user": "streampark",
        "db_password": DB_PASSWORD,
        "jvm_min_mb": "512",
        "jvm_max_mb": "1024",
        "java_home": "",
        "source_url": "",
        "mysql_driver_url": "",
        "admin_password": PASSWORD,
        "native_configs": {"schema_version": 1, "types": {}},
    }
    values.update(overrides)
    return values


def single(**overrides):
    values = parameters(component="server", hostname="node1.ambari-cluster.local",
                        server_hosts="node1.ambari-cluster.local",
                        workspace_directory="/var/lib/ambari-streampark/workspace",
                        db_mode="h2", db_host="", db_port="3306", db_name="",
                        db_user="", db_password="")
    values.update(overrides)
    return values


def request(action="check", **overrides):
    return {
        "schema_version": 1,
        "definition_snapshot": "a" * 64,
        "execution_id": EXECUTION,
        "task_id": 5,
        "action": action,
        "parameters": parameters(**overrides),
    }


class Headers:
    def __init__(self, content_type="text/html"):
        self.content_type = content_type

    def get_content_type(self):
        return self.content_type


class StreamParkMetadataTests(unittest.TestCase):
    def test_manifest_source_release_metadata_config_theme_and_quicklinks(self):
        manifest = json.loads((PACK / "mpack.json").read_text())
        source = json.loads((PACK / "source.json").read_text())
        release = json.loads((ROOT / "release.json").read_text())["packs"]["streampark"]
        self.assertEqual(release, {"path": "mpacks/streampark", "version": "1.1.0.1"})
        self.assertEqual(manifest["name"], "streampark")
        self.assertEqual(manifest["version"], "1.1.0.1")
        self.assertEqual(manifest["artifacts"][0]["type"], "extension-definitions")
        self.assertEqual(source["service"], "STREAMPARK")
        self.assertEqual(source["component"], "STREAMPARK_SERVER")
        self.assertEqual(source["extension"], "STREAMPARK/1.0")
        self.assertEqual(source["software_version"], cfg.VERSION)
        self.assertEqual(source["source"]["url"], cfg.SOURCE_URL)
        self.assertEqual(source["source"]["sha512"], cfg.SOURCE_SHA512)
        self.assertEqual(source["topology"], "SINGLE_OR_MULTI_SERVER")
        self.assertEqual(source["mysql_driver"]["sha256"], cfg.MYSQL_DRIVER_SHA256)
        self.assertEqual(source["validation_status"], "IMPLEMENTED_PENDING_ACCEPTANCE")

        metadata = ElementTree.parse(BASE / "metainfo.xml").getroot()
        self.assertEqual(metadata.findtext("services/service/name"), "STREAMPARK")
        self.assertEqual(metadata.findtext("services/service/version"), cfg.VERSION)
        self.assertEqual(metadata.findtext(
            "services/service/components/component/name"), "STREAMPARK_SERVER")
        self.assertEqual(metadata.findtext(
            "services/service/components/component/cardinality"), "1+")
        self.assertEqual(metadata.findtext(
            "services/service/components/component/commandScript/script"), "scripts/server.py")
        packages = {
            package.findtext("name") for package in metadata.findall(
                "services/service/osSpecifics/osSpecific/packages/package")
        }
        self.assertIn("java-17-openjdk-headless", packages)
        self.assertIn("mariadb", packages)
        extension = ElementTree.parse(PACK / "extensions/STREAMPARK/1.0/metainfo.xml").getroot()
        self.assertEqual(extension.findtext(
            "prerequisites/min-stack-versions/stack/name"), "REDOOP")
        self.assertEqual(extension.findtext(
            "prerequisites/min-stack-versions/stack/version"), "9.2.0")

        config = ElementTree.parse(BASE / "configuration/streampark-env.xml").getroot()
        properties = {item.findtext("name"): item for item in config.findall("property")}
        self.assertEqual(properties["admin_password"].findtext("property-type"), "PASSWORD")
        self.assertEqual(properties["db_password"].findtext("property-type"), "PASSWORD")
        self.assertFalse(properties["admin_password"].findtext("value"))
        self.assertEqual(properties["admin_password"].findtext(
            "value-attributes/empty-value-valid"), "false")
        self.assertEqual(properties["server_port"].findtext("value"), "10010")
        self.assertEqual(properties["db_name"].findtext("value"), "streampark")
        theme = json.loads((BASE / "themes/theme.json").read_text())["configuration"]
        placed = {item["config"] for item in theme["placement"]["configs"]}
        self.assertEqual(placed, {"streampark-env/" + name for name in properties})
        self.assertIn({"config": "streampark-env/admin_password",
                       "widget": {"type": "password"}}, theme["widgets"])
        self.assertIn({"config": "streampark-env/db_password",
                       "widget": {"type": "password"}}, theme["widgets"])
        links = json.loads((BASE / "quicklinks/quicklinks.json").read_text())[
            "configuration"]["links"]
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["component_name"], "STREAMPARK_SERVER")
        self.assertEqual(links[0]["port"]["site"], "streampark-env")
        self.assertIn(links[0]["port"]["http_property"], properties)

    def test_shared_file_digests_match_the_repository(self):
        manifest = json.loads((PACK / "shared-files.json").read_text())
        self.assertEqual(manifest["schema_version"], 1)
        for item in manifest["files"]:
            with self.subTest(source=item["source"]):
                self.assertEqual(
                    hashlib.sha256((ROOT / item["source"]).read_bytes()).hexdigest(),
                    item["digest"],
                )


class StreamParkConfigurationTests(unittest.TestCase):
    def test_settings_defaults_digest_and_secret_exclusion(self):
        values = cfg.settings(parameters())
        self.assertEqual(values["server_port"], 10010)
        self.assertEqual(values["server_hosts"],
                         ["node1.ambari-cluster.local", "node2.ambari-cluster.local"])
        self.assertEqual(values["db_mode"], "mysql")
        self.assertEqual(values["db_port"], 4000)
        self.assertEqual(values["workspace_directory"], "/mnt/juicefs/streampark/workspace")
        self.assertEqual(values["source_url"], cfg.SOURCE_URL)
        self.assertEqual(values["mysql_driver_url"], cfg.MYSQL_DRIVER_URL)
        self.assertEqual(len(cfg.configuration_digest(values)), 64)
        changed = cfg.settings(parameters(server_port="10011"))
        self.assertNotEqual(cfg.configuration_digest(values), cfg.configuration_digest(changed))
        changed_hosts = cfg.settings(parameters(
            server_hosts="node1.ambari-cluster.local,node3.ambari-cluster.local"))
        self.assertNotEqual(cfg.configuration_digest(values),
                            cfg.configuration_digest(changed_hosts))
        db_password_changed = cfg.settings(parameters(db_password="AnotherDatabase-2026"))
        self.assertNotEqual(cfg.configuration_digest(values),
                            cfg.configuration_digest(db_password_changed))
        secret_changed = cfg.settings(parameters(admin_password="AnotherPassword-2026"))
        self.assertEqual(cfg.configuration_digest(values),
                         cfg.configuration_digest(secret_changed))
        mirror_changed = cfg.settings(parameters(
            source_url="https://mirror.example.test/streampark.tar.gz",
            mysql_driver_url="https://mirror.example.test/mysql-connector-j-8.0.33.jar"))
        self.assertEqual(cfg.configuration_digest(values),
                         cfg.configuration_digest(mirror_changed))
        checked = cfg.settings(parameters(component="check",
                                          hostname="other.ambari-cluster.local"))
        self.assertEqual(checked["server_hosts"][0], "node1.ambari-cluster.local")

    def test_single_node_h2_and_multi_node_rules(self):
        values = cfg.settings(single())
        self.assertEqual(values["db_mode"], "h2")
        self.assertEqual(values["server_hosts"], ["node1.ambari-cluster.local"])
        self.assertEqual(cfg.settings(single(db_mode="mysql", db_host="node3.example",
                                             db_name="streampark", db_user="streampark",
                                             db_password=DB_PASSWORD))["db_mode"], "mysql")
        with self.assertRaises(Exception):
            cfg.settings(single(server_hosts=HOSTS))
        with self.assertRaises(Exception):
            cfg.settings(single(workspace_directory="/var/lib/ambari-streampark"))

    def test_settings_reject_bad_ports_paths_heaps_mirrors_hosts_and_passwords(self):
        changes = [
            {"server_port": "0"}, {"server_port": "65536"}, {"server_port": "abc"},
            {"data_directory": "/tmp/streampark"},
            {"workspace_directory": "/tmp/streampark"},
            {"jvm_min_mb": "127"}, {"jvm_min_mb": "2048", "jvm_max_mb": "1024"},
            {"jvm_max_mb": "65537"}, {"java_home": "/tmp/jdk"},
            {"source_url": "http://mirror.example.test/streampark.tar.gz"},
            {"mysql_driver_url": "http://mirror.example.test/mysql.jar"},
            {"source_url": "https://mirror.example.test/streampark.zip"},
            {"server_hosts": ""}, {"server_hosts": HOSTS + ",node1.ambari-cluster.local"},
            {"hostname": "node4.ambari-cluster.local"},
            {"db_mode": "pgsql"}, {"db_host": ""}, {"db_name": "other"},
            {"db_user": ""}, {"db_password": ""}, {"db_password": "short"},
            {"admin_password": ""}, {"admin_password": "short"},
            {"admin_password": "streampark"}, {"admin_password": "line\nbreak"},
        ]
        for change in changes:
            with self.subTest(change=change), self.assertRaises(Exception):
                cfg.settings(dict(parameters(), **change))
        with self.assertRaises(Exception):
            cfg.settings(parameters(admin_password=None))

    def test_config_is_native_yaml_and_keeps_passwords_out_of_h2_but_in_mysql_config(self):
        mysql = cfg.settings(parameters())
        content = cfg.render_config(mysql)
        parsed = parse_yaml(content)
        self.assertEqual(parsed["server.port"], "10010")
        self.assertEqual(parsed["datasource.dialect"], "mysql")
        self.assertEqual(parsed["datasource.username"], "streampark")
        self.assertEqual(parsed["datasource.password"], DB_PASSWORD)
        self.assertIn("jdbc:mysql://node3.ambari-cluster.local:4000/streampark?", content)
        self.assertEqual(parsed["streampark.workspace.local"],
                         "/mnt/juicefs/streampark/workspace")
        self.assertNotIn(PASSWORD, content)
        h2 = cfg.settings(single())
        h2_content = cfg.render_config(h2)
        h2_parsed = parse_yaml(h2_content)
        self.assertEqual(h2_parsed["datasource.dialect"], "h2")
        self.assertEqual(h2_parsed["datasource.h2-data-dir"],
                         "/var/lib/ambari-streampark/h2-data")
        self.assertNotIn(DB_PASSWORD, h2_content)

    def test_jdk17_discovery_and_version_parser(self):
        self.assertEqual(cfg.java_version_parts('openjdk version "1.8.0_514"')[1], 8)
        self.assertEqual(cfg.java_version_parts('openjdk version "17.0.21"')[1], 17)
        with self.assertRaises(ValueError):
            cfg.java_version_parts("not a Java version")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("jdk8", "jdk17"):
                (root / name / "bin").mkdir(parents=True)
                (root / name / "bin" / "java").write_text("")
            with patch.object(cfg, "JVM_ROOT", root), patch.object(
                cfg, "java_version",
                side_effect=lambda path: ("1.8.0", 8) if "jdk8" in str(path) else ("17.0.21", 17),
            ):
                found = cfg.jdk_info()
                self.assertEqual(Path(found["java_home"]).name, "jdk17")
                self.assertEqual(found["major"], 17)
                with self.assertRaises(ValueError):
                    cfg.jdk_info(str(root / "jdk8"))


class StreamParkRuntimeTests(unittest.TestCase):
    def test_runtime_document_has_managed_command_environment_and_no_secret(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "lib").mkdir()
            (root / "lib" / cfg.CONSOLE_JAR).write_text("console")
            (root / "lib" / "streampark-flink-shims_flink-1.19_2.12-2.1.7.jar").write_text("shim")
            (root / "conf").mkdir()
            values = cfg.settings(parameters())
            config_content = cfg.render_config(values)
            with patch.object(runtime, "HOME", root), patch.object(
                runtime, "LOGBACK", root / "conf" / "logback-spring.xml"
            ):
                document = runtime.runtime_document(values, JDK, config_content)
        encoded = json.dumps(document, sort_keys=True)
        self.assertEqual(document["service"], "streampark")
        self.assertEqual(document["server_hosts"], values["server_hosts"])
        self.assertEqual(document["db_mode"], "mysql")
        self.assertEqual(document["config_sha256"],
                         hashlib.sha256(config_content.encode("utf-8")).hexdigest())
        self.assertEqual(document["command"][0], JDK["java_binary"])
        self.assertIn("-Xms512M", document["command"])
        self.assertIn("-Xmx1024M", document["command"])
        self.assertIn("-Dapp.home=" + str(root), document["command"])
        self.assertEqual(document["command"][-1], runtime.MAIN)
        classpath = document["command"][document["command"].index("-classpath") + 1]
        self.assertIn(cfg.CONSOLE_JAR, classpath)
        self.assertNotIn("streampark-flink-shims_", classpath)
        self.assertEqual(document["environment"]["SPRING_APPLICATION_JSON"],
                         '{"spring.h2.console.enabled":false}')
        self.assertNotIn(PASSWORD, encoded)
        self.assertNotIn(DB_PASSWORD, encoded)
        self.assertNotIn("source_url", encoded)
        self.assertNotIn("admin_password", encoded)
        self.assertNotIn("db_password", encoded)

    def test_mysql_driver_install_and_license(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "lib").mkdir()
            (root / "lib" / cfg.MYSQL_DRIVER_NAME).write_bytes(b"fake-driver")
            fake_sha = hashlib.sha256(b"fake-driver").hexdigest()
            def fake_directory(path, user, mode=0o750):
                Path(path).mkdir(parents=True, exist_ok=True)
                return Path(path)

            def fake_owned_file(path, content, user="root", mode=0o640):
                Path(path).write_text(content, encoding="utf-8")

            with patch.object(runtime, "HOME", root), patch.object(
                runtime, "MYSQL_DRIVER_LICENSE", root / "licenses" / "mysql-connector-j-LICENSE.txt"
            ), patch.object(cfg, "MYSQL_DRIVER_SHA256", fake_sha), \
                    patch.object(runtime, "no_links"), \
                    patch.object(runtime, "directory", fake_directory), \
                    patch.object(runtime, "owned_file", fake_owned_file):
                observed = runtime.ensure_mysql_driver(cfg.settings(parameters()))
            self.assertEqual(observed["sha256"], fake_sha)
            self.assertTrue((root / "licenses" / "mysql-connector-j-LICENSE.txt").is_file())
        self.assertIsNone(runtime.ensure_mysql_driver(cfg.settings(single())))

    def test_database_initialization_runs_schema_and_seed_once(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "script" / "schema").mkdir(parents=True)
            (root / "script" / "data").mkdir(parents=True)
            (root / "script" / "schema" / "mysql-schema.sql").write_text("schema")
            (root / "script" / "data" / "mysql-data.sql").write_text("data")
            values = cfg.settings(parameters())
            with patch.object(runtime, "HOME", root), \
                    patch.object(runtime, "mysql_has_tables", side_effect=[False, True]), \
                    patch.object(runtime, "mysql_execute") as execute:
                observed = runtime.initialize_database(values)
            self.assertTrue(observed["initialized"])
            self.assertEqual(execute.call_count, 2)
            with patch.object(runtime, "HOME", root), \
                    patch.object(runtime, "mysql_has_tables", return_value=True), \
                    patch.object(runtime, "mysql_execute") as execute:
                observed = runtime.initialize_database(values)
            self.assertFalse(observed["initialized"])
            execute.assert_not_called()

    def test_shared_workspace_markers_and_start_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workspace = root / "workspace"
            workspace.mkdir()
            config_file = root / "config.yaml"
            config_file.write_text("server:\n  port: 10010\n")
            node1 = cfg.settings(parameters(hostname="node1.ambari-cluster.local"))
            node2 = cfg.settings(parameters(hostname="node2.ambari-cluster.local"))
            node1["workspace_directory"] = str(workspace)
            node2["workspace_directory"] = str(workspace)
            identity = {"uid": 1019, "gid": 1011}
            with patch.object(runtime, "CONFIG", config_file), patch.object(
                runtime, "service_identity", return_value=identity
            ):
                runtime.write_shared_marker(node1)
                runtime.write_shared_marker(node2)
                runtime.check_shared_markers(node1)
                marker = json.loads(runtime.node_marker_path(workspace, node1["hostname"]).read_text())
                self.assertEqual((marker["uid"], marker["gid"]), (1019, 1011))
                config_file.write_text("server:\n  port: 10011\n")
                with self.assertRaises(RuntimeError):
                    runtime.check_shared_markers(node1)
            with runtime.shared_start_lock(workspace, timeout=2, stale=60):
                self.assertTrue((workspace / runtime.START_LOCK).is_dir())
            self.assertFalse((workspace / runtime.START_LOCK).exists())

    def test_shared_workspace_rejects_service_uid_mismatch(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workspace = root / "workspace"
            workspace.mkdir()
            config_file = root / "config.yaml"
            config_file.write_text("server:\n  port: 10010\n")
            node1 = cfg.settings(parameters(hostname="node1.ambari-cluster.local"))
            node2 = cfg.settings(parameters(hostname="node2.ambari-cluster.local"))
            node1["workspace_directory"] = str(workspace)
            node2["workspace_directory"] = str(workspace)
            with patch.object(runtime, "CONFIG", config_file), patch.object(
                runtime, "service_identity", return_value={"uid": 1019, "gid": 1011}
            ):
                runtime.write_shared_marker(node1)
                with patch.object(runtime, "service_identity",
                                    return_value={"uid": 1016, "gid": 1008}):
                    with self.assertRaises(RuntimeError) as raised:
                        runtime.check_shared_identity(node2)
                    self.assertIn("requires the same UID and GID", str(raised.exception))
                    with self.assertRaises(RuntimeError):
                        runtime.check_shared_markers(node2)

    def test_configuration_marker_detects_stale_runtime_and_config(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime_file = root / "runtime.json"
            config_file = root / "config.yaml"
            marker = root / "started.json"
            config_file.write_text("server:\n  port: 10010\n")
            runtime_value = {"config_sha256": hashlib.sha256(config_file.read_bytes()).hexdigest()}
            runtime_file.write_text(json.dumps(runtime_value))
            marker.write_text(json.dumps({
                "schema_version": 1,
                "runtime_sha256": hashlib.sha256(runtime_file.read_bytes()).hexdigest(),
            }))
            with patch.object(runtime, "RUNTIME", runtime_file), \
                    patch.object(runtime, "CONFIG", config_file), \
                    patch.object(runtime, "MARKER", marker):
                self.assertTrue(runtime.configuration_applied())
                config_file.write_text("server:\n  port: 10011\n")
                self.assertFalse(runtime.configuration_applied())
                config_file.write_text("server:\n  port: 10010\n")
                runtime_file.write_text(json.dumps({"config_sha256": "0" * 64}))
                self.assertFalse(runtime.configuration_applied())

    def test_start_is_idempotent_for_active_healthy_applied_service(self):
        values = cfg.settings(parameters())
        with patch.object(runtime, "unit_observation",
                          return_value={"active_state": "active", "unit": cfg.UNIT}) as observed, \
                patch.object(runtime, "configuration_applied", return_value=True), \
                patch.object(runtime, "health", return_value=cfg.VERSION + "-1"), \
                patch.object(runtime, "ensure_admin_password",
                             return_value={"admin_password_applied": True}), \
                patch.object(runtime, "port_available", return_value=True):
            result = runtime.start_service(values)
        self.assertTrue(result["health"])
        self.assertTrue(result["configuration_applied"])
        observed.assert_called_once_with(cfg.UNIT, None)

    def test_start_restarts_stale_active_service_and_checks_port(self):
        values = cfg.settings(parameters())
        active = {"active_state": "active", "unit": cfg.UNIT}
        inactive = {"active_state": "inactive", "unit": cfg.UNIT}
        started = {"active_state": "active", "unit": cfg.UNIT}
        with patch.object(runtime, "unit_observation",
                          side_effect=[active, inactive, started]) as observed, \
                patch.object(runtime, "configuration_applied", side_effect=[False, True]), \
                patch.object(runtime, "port_available", return_value=True), \
                patch.object(runtime, "wait_ready", return_value=cfg.VERSION), \
                patch.object(runtime, "ensure_admin_password",
                             return_value={"admin_password_applied": True}):
            runtime.start_service(values)
        self.assertEqual([item.args for item in observed.call_args_list],
                         [(cfg.UNIT, None), (cfg.UNIT, "stop"), (cfg.UNIT, "start")])
        with patch.object(runtime, "unit_observation", return_value=inactive), \
                patch.object(runtime, "port_available", return_value=False):
            with self.assertRaises(RuntimeError):
                runtime.start_service(values)

    def test_admin_password_bootstrap_is_race_safe(self):
        with patch.object(runtime, "login",
                          side_effect=[runtime.AuthenticationError("bad"),
                                       ("token", "100000"),
                                       ("token", "100000")]) as login, \
                patch.object(runtime, "change_password") as changed:
            observed = runtime.ensure_admin_password("node2", 10000, PASSWORD)
        self.assertTrue(observed["credentials_bootstrapped"])
        self.assertEqual(login.call_count, 3)
        changed.assert_called_once_with(
            "node2", 10000, "token", "100000", cfg.UPSTREAM_DEFAULT_PASSWORD, PASSWORD
        )
        with patch.object(runtime, "login", side_effect=[
            runtime.AuthenticationError("bad"), ("token", "100000"),
            ("token", "100000")]), \
                patch.object(runtime, "change_password",
                             side_effect=RuntimeError("race")) as changed:
            observed = runtime.ensure_admin_password("node2", 10000, PASSWORD)
        self.assertFalse(observed["credentials_bootstrapped"])
        changed.assert_called_once()
        with patch.object(runtime, "login", side_effect=runtime.AuthenticationError("bad")):
            with self.assertRaises(runtime.AuthenticationError) as raised:
                runtime.ensure_admin_password("node2", 10000, PASSWORD)
        self.assertNotIn(PASSWORD, str(raised.exception))

    def test_ui_health_and_login_payload_validation(self):
        html = ('<html><title>Apache StreamPark</title>'
                '<script src="/_app.config.js?v=2.1.7-1761879061010"></script></html>').encode()
        with patch.object(runtime, "request", return_value=(200, Headers(), html)):
            self.assertEqual(runtime.health("node2", 10000), "2.1.7-1761879061010")
        wrong_version = html.replace(b"2.1.7-", b"2.1.6-")
        with patch.object(runtime, "request", return_value=(200, Headers(), wrong_version)):
            with self.assertRaises(RuntimeError):
                runtime.health("node2", 10000)
        payload = json.dumps({"data": {"token": "token",
                                       "user": {"userId": 100000}}}).encode()
        with patch.object(runtime, "request", return_value=(200, Headers("application/json"),
                                                            payload)):
            self.assertEqual(runtime.login("node2", 10000, PASSWORD),
                             ("token", "100000"))
        with patch.object(runtime, "request", return_value=(
            200, Headers("application/json"), b'{"code":"0","data":null}')):
            with self.assertRaises(runtime.AuthenticationError):
                runtime.login("node2", 10000, PASSWORD)

    def test_service_check_loops_all_hosts_and_verifies_locally_when_possible(self):
        values = cfg.settings(parameters(component="check", hostname="other.host"))
        with patch.object(runtime, "health", return_value="2.1.7-1") as health, \
                patch.object(runtime, "login") as login, \
                patch.object(runtime, "check_local") as local:
            observed = runtime.service_check(values)
        self.assertEqual(health.call_count, 2)
        self.assertEqual(login.call_count, 2)
        local.assert_not_called()
        self.assertFalse(observed["local_verification"])
        self.assertEqual([node["host"] for node in observed["nodes"]],
                         values["server_hosts"])
        local_values = cfg.settings(parameters(component="check"))
        with patch.object(runtime, "health", return_value="2.1.7-1"), \
                patch.object(runtime, "login"), \
                patch.object(runtime, "check_local") as local:
            observed = runtime.service_check(local_values)
        local.assert_called_once_with("node1.ambari-cluster.local", local_values)
        self.assertTrue(observed["local_verification"])

    def test_check_local_reports_saved_but_unapplied_configuration(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime_file = root / "runtime.json"
            config_file = root / "config.yaml"
            marker = root / "started.json"
            config_file.write_text("server:\n  port: 10010\n")
            runtime_file.write_text(json.dumps({
                "configuration_sha256": "0" * 64,
                "config_sha256": hashlib.sha256(config_file.read_bytes()).hexdigest(),
            }))
            marker.write_text(json.dumps({
                "schema_version": 1,
                "runtime_sha256": hashlib.sha256(runtime_file.read_bytes()).hexdigest(),
            }))
            values = cfg.settings(single())
            with patch.object(runtime, "RUNTIME", runtime_file), \
                    patch.object(runtime, "CONFIG", config_file), \
                    patch.object(runtime, "MARKER", marker), \
                    patch.object(runtime, "installed_identity", return_value={}), \
                    patch.object(runtime, "verify_mysql_driver"), \
                    patch.object(runtime.cfg, "configuration_digest",
                                 return_value="1" * 64):
                with self.assertRaises(RuntimeError) as raised:
                    runtime.check_local("node1.ambari-cluster.local", values)
        self.assertIn("has not been applied", str(raised.exception))

    def test_launcher_marker_contains_only_the_runtime_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "started.json"
            launcher.write_marker(b'{"schema_version":1}', marker)
            content = json.loads(marker.read_text())
        self.assertEqual(set(content), {"schema_version", "runtime_sha256"})
        self.assertEqual(content["schema_version"], 1)
        self.assertEqual(len(content["runtime_sha256"]), 64)


if __name__ == "__main__":
    unittest.main()

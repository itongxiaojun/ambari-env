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

import ast
import copy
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
SCRIPTS = ROOT / "mpacks/onlyoffice/extensions/ONLYOFFICE/1.0/services/ONLYOFFICE/package/scripts"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))

spec = importlib.util.spec_from_file_location("onlyoffice_runtime_test", str(SCRIPTS / "runtime.py"))
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)

PINNED = {"package": runtime.RPM_NAME, "version": "9.0.2", "release": "9.el7",
          "architecture": "x86_64", "epoch": 0, "manager": "rpm"}


def request():
    return {"schema_version": 1, "definition_snapshot": "a" * 64,
            "execution_id": "12345678-1234-4234-8234-123456789abc", "task_id": 5,
            "action": "check",
            "parameters": {
                "component": "check", "hostname": "onlyoffice.test",
                "server_host": "onlyoffice.test", "scheme": "http", "port": "80",
                "jwt_secret": "OnlyOffice-Jwt-0123456789-abcdef",
                "db_host": "localhost", "db_port": "5432", "db_name": "onlyoffice",
                "db_user": "onlyoffice", "db_password": "OnlyOffice-Db-0123456789",
                "rabbitmq_host": "localhost", "rabbitmq_port": "5672",
                "rabbitmq_vhost": "/", "rabbitmq_user": "onlyoffice",
                "rabbitmq_password": "OnlyOffice-Mq-0123456789",
                "redis_host": "localhost", "redis_port": "6379",
                "redis_password": "OnlyOffice-Redis-0123456789",
                "native_configs": {"schema_version": 1, "types": {}}}}


def server_parameters():
    parameters = request()["parameters"]
    parameters["component"] = "server"
    return parameters


def with_content(body):
    parameters = request()["parameters"]
    parameters["native_configs"] = {"schema_version": 1, "types": {
        "onlyoffice-settings": {"content": body}}}
    return parameters


class OnlyofficeRuntimeTests(unittest.TestCase):
    def test_source_constants_match_pinned_metadata(self):
        source = json.loads((ROOT / "mpacks/onlyoffice/source.json").read_text())
        self.assertEqual(runtime.VERSION, source["software_version"])
        self.assertEqual(runtime.RPM_SHA256, source["source"]["sha256"])
        self.assertEqual(runtime.RPM_SIZE, source["source"]["size"])
        self.assertEqual(runtime.RPM_URL, source["source"]["url"])
        self.assertIn("/v9.0.2/", runtime.RPM_URL)
        self.assertEqual(runtime.RPM_NAME, source["source"]["package"])
        self.assertEqual(source["validation_status"], "IMPLEMENTED_PENDING_ACCEPTANCE")
        self.assertEqual(source["extension"], "ONLYOFFICE/1.0")
        self.assertEqual(source["service"], "ONLYOFFICE")
        self.assertEqual(source["component"], "ONLYOFFICE_DOCUMENTSERVER")
        self.assertEqual(source["software_license"], "AGPL-3.0")
        self.assertEqual(source["platforms"], [{"os": "rocky", "major": 8, "architecture": "x86_64"}])

    def test_settings_require_explicit_secure_values_and_pinned_host(self):
        values = runtime.settings(request()["parameters"])
        self.assertEqual((values["host"], values["port"], values["scheme"]), ("onlyoffice.test", 80, "http"))
        changes = (
            {"component": "unknown"}, {"component": "server", "hostname": "foreign.test"},
            {"scheme": "ftp"}, {"port": "0"}, {"port": "70000"}, {"db_port": "5432;id"},
            {"jwt_secret": "short"}, {"jwt_secret": "A" * 40},
            {"db_password": "short"}, {"redis_password": "short"}, {"rabbitmq_password": "short"},
            {"db_host": "bad host"}, {"db_name": "bad name"}, {"db_user": "bad user!"},
            {"rabbitmq_vhost": "bad vhost"}, {"source_url": "http://example.test/rpm"},
            {"source_url": "https://user:pass@example.test/rpm"},
        )
        for change in changes:
            with self.subTest(change=change):
                parameters = with_content(runtime.DEFAULT_LOCAL_JSON)
                parameters.update(change)
                with self.assertRaises(ValueError):
                    runtime.settings(parameters)

    def test_default_local_json_renders_enabled_jwt_and_managed_backends(self):
        rendered = runtime.render_local_json(request()["parameters"])
        document = json.loads(rendered)
        self.assertNotIn("${", rendered)
        coauthoring = document["services"]["CoAuthoring"]
        self.assertIs(coauthoring["token"]["enable"]["browser"], True)
        self.assertIs(coauthoring["token"]["enable"]["request"]["inbox"], True)
        self.assertIs(coauthoring["token"]["enable"]["request"]["outbox"], True)
        for name in ("browser", "inbox", "outbox", "session"):
            self.assertEqual(coauthoring["secret"][name]["string"],
                             request()["parameters"]["jwt_secret"])
        self.assertEqual(coauthoring["sql"]["dbPass"], request()["parameters"]["db_password"])
        self.assertEqual(document["rabbitmq"]["url"],
                         "amqp://onlyoffice:OnlyOffice-Mq-0123456789@localhost:5672/%2F")
        self.assertEqual(coauthoring["redis"]["password"], request()["parameters"]["redis_password"])

    def test_rendering_rejects_unknown_hardcoded_disabled_or_malformed_content(self):
        secrets = [request()["parameters"][key] for key in
                   ("jwt_secret", "db_password", "rabbitmq_password", "redis_password")]
        base = runtime.DEFAULT_LOCAL_JSON
        cases = {
            "unknown": base.replace('"type": "postgres"', '"type": "${UNKNOWN_VALUE}"'),
            "hardcoded-jwt": base.replace(runtime.JWT_PLACEHOLDER,
                                          "hard-coded-jwt-secret-0123456789", 1),
            "disabled": base.replace('"browser": true', '"browser": false'),
            "empty-request-outbox": base.replace('"outbox": true', '"outbox": false'),
            "invalid-json": base + "!",
            "duplicate": '{"a": 1, "a": 2}',
            "unterminated-placeholder": base.replace('"${ONLYOFFICE_REDIS_HOST}"',
                                                     '"${ONLYOFFICE_REDIS_HOST"'),
            "hardcoded-db": base.replace("${ONLYOFFICE_DB_PASSWORD}",
                                         "onlyoffice-side-secret-value-01"),
        }
        for name, body in cases.items():
            with self.subTest(name=name), self.assertRaises(Exception) as failure:
                runtime.render_local_json(with_content(body))
            message = str(failure.exception)
            self.assertNotIn("OnlyOffice-Jwt", message)
            for secret in secrets:
                self.assertNotIn(secret, message)

    def test_configuration_marker_detects_missing_and_stale_state(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            local_json = root / "local.json"
            marker = root / "started.json"
            data = b'{"schema_version":1}'
            local_json.write_bytes(data)
            with patch.object(runtime, "LOCAL_JSON", local_json), patch.object(runtime, "MARKER", marker):
                self.assertFalse(runtime.configuration_applied())
                marker.write_text(json.dumps({"schema_version": 1,
                                              "runtime_sha256": hashlib.sha256(data).hexdigest()}))
                self.assertTrue(runtime.configuration_applied())
                local_json.write_bytes(data + b" ")
                self.assertFalse(runtime.configuration_applied())
                marker.write_text(json.dumps({"schema_version": 1, "runtime_sha256": "bad"}))
                self.assertFalse(runtime.configuration_applied())
                marker.write_text("not json")
                self.assertFalse(runtime.configuration_applied())

    def test_atomic_write_does_not_change_an_existing_parent_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            parent = root / "documentserver"
            parent.mkdir()
            parent.chmod(0o755)
            target = parent / "local.json"
            with patch.object(runtime, "protected_dir", return_value=parent) as protected:
                runtime.atomic_write(target, b"data\n", 0o640, 0, 0)
            protected.assert_not_called()
            self.assertEqual(parent.stat().st_mode & 0o777, 0o755)
            self.assertEqual(target.read_bytes(), b"data\n")

    def test_server_install_does_not_create_a_conflicting_os_user(self):
        source = (SCRIPTS / "server.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        server = next(node for node in tree.body
                      if isinstance(node, ast.ClassDef) and node.name == "Server")
        methods = {node.name: node for node in server.body
                   if isinstance(node, ast.FunctionDef)}
        self.assertIn("install", methods)
        install_source = ast.get_source_segment(source, methods["install"])
        self.assertNotIn("Group(", install_source)
        self.assertNotIn("User(", install_source)
        self.assertIn('self.observe("install")', install_source)

    def test_write_local_json_is_atomic_backs_up_and_failure_preserves_old_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            local_json = root / "documentserver" / "local.json"
            local_json.parent.mkdir()
            backup = root / "ambari" / "local.json.original"
            local_json.write_text("original\n")
            with patch.object(runtime, "LOCAL_JSON", local_json), patch.object(runtime, "BACKUP", backup):
                self.assertTrue(runtime.write_local_json("first\n"))
                self.assertFalse(runtime.write_local_json("first\n"))
                self.assertTrue(runtime.write_local_json("second\n"))
                self.assertEqual(local_json.read_text(), "second\n")
                self.assertEqual(backup.read_text(), "original\n")
                self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
            parameters = server_parameters()
            parameters["native_configs"] = {"schema_version": 1, "types": {
                "onlyoffice-settings": {"content": runtime.DEFAULT_LOCAL_JSON.replace(
                    '"browser": true', '"browser": false')}}}
            with patch.object(runtime, "LOCAL_JSON", local_json), \
                    patch.object(runtime, "BACKUP", backup), \
                    patch.object(runtime, "require_platform"), \
                    patch.object(runtime, "installed_version", return_value=PINNED):
                before = local_json.read_text()
                with self.assertRaises(runtime.ConfigurationError):
                    runtime.configure(parameters)
                self.assertEqual(local_json.read_text(), before)

    def test_configure_writes_rendered_local_json_and_reports_pending_restart(self):
        with tempfile.TemporaryDirectory() as temporary:
            local_json = Path(temporary) / "local.json"
            backup = Path(temporary) / "ambari" / "local.json.original"
            parameters = server_parameters()
            with patch.object(runtime, "LOCAL_JSON", local_json), patch.object(runtime, "BACKUP", backup), \
                    patch.object(runtime, "require_platform"), \
                    patch.object(runtime, "installed_version", return_value=PINNED), \
                    patch.object(runtime, "configuration_applied", return_value=False):
                observed = runtime.configure(parameters)
            self.assertTrue(observed["configuration_changed"])
            self.assertFalse(observed["configuration_applied"])
            self.assertEqual(json.loads(local_json.read_text())["services"]["CoAuthoring"]["sql"]["dbName"],
                             "onlyoffice")

    def test_rpm_cache_verification_rejects_wrong_size_or_digest(self):
        with tempfile.TemporaryDirectory() as temporary:
            rpm = Path(temporary) / runtime.RPM_FILE
            data = b"pinned-rpm-placeholder"
            rpm.write_bytes(data)
            digest = hashlib.sha256(data).hexdigest()
            with patch.object(runtime, "RPM_SIZE", len(data)), \
                    patch.object(runtime, "RPM_SHA256", digest):
                self.assertEqual(runtime.verify_cached_rpm(rpm), digest)
            with patch.object(runtime, "RPM_SIZE", len(data)), \
                    patch.object(runtime, "RPM_SHA256", "0" * 64):
                with self.assertRaises(ValueError):
                    runtime.verify_cached_rpm(rpm)
            with patch.object(runtime, "RPM_SIZE", len(data) + 1), \
                    patch.object(runtime, "RPM_SHA256", digest):
                with self.assertRaises(ValueError):
                    runtime.verify_cached_rpm(rpm)

    def test_install_is_idempotent_and_refuses_another_version(self):
        with patch.object(runtime, "require_platform"), patch.object(runtime, "require_systemd"), \
                patch.object(runtime, "installed_package", return_value=PINNED), \
                patch.object(runtime, "ensure_rpm") as ensure:
            observed = runtime.install(server_parameters(), "server")
        self.assertTrue(observed["already_installed"])
        self.assertEqual(observed["rpm_sha256"], runtime.RPM_SHA256)
        ensure.assert_not_called()
        with patch.object(runtime, "require_platform"), patch.object(runtime, "require_systemd"), \
                patch.object(runtime, "installed_package",
                             return_value=dict(PINNED, version="8.2.0")):
            with self.assertRaises(ValueError):
                runtime.install(server_parameters(), "server")

    def test_install_checks_rpm_dependencies_before_touching_configuration(self):
        failure = runtime.CheckFailure({"stage": "dependencies", "host": "onlyoffice.test",
                                        "configuration_error": "missing RPM requirements: rabbitmq-server"})
        with patch.object(runtime, "require_platform"), patch.object(runtime, "require_systemd"), \
                patch.object(runtime, "installed_package", return_value=None), \
                patch.object(runtime, "ensure_rpm", return_value=(Path("/tmp/x.rpm"), False)), \
                patch.object(runtime, "run_rpm", side_effect=failure) as rpm, \
                patch.object(runtime, "backup_original") as backup:
            with self.assertRaises(runtime.CheckFailure) as error:
                runtime.install(server_parameters(), "server")
        self.assertEqual(error.exception.observation["stage"], "dependencies")
        self.assertEqual(rpm.call_args.args[2], "dependencies")
        backup.assert_not_called()
        with patch.object(runtime, "require_platform"), patch.object(runtime, "require_systemd"), \
                patch.object(runtime, "installed_package", return_value=None), \
                patch.object(runtime, "ensure_rpm", return_value=(Path("/tmp/x.rpm"), False)), \
                patch.object(runtime, "run_rpm", return_value="") as rpm, \
                patch.object(runtime, "backup_original") as backup, \
                patch.object(runtime, "installed_version", return_value=PINNED), \
                patch.object(runtime, "DATA", Path("/tmp/onlyoffice-data-missing")):
            observed = runtime.install(server_parameters(), "server")
        self.assertFalse(observed["already_installed"])
        self.assertEqual(rpm.call_count, 2)
        self.assertEqual(rpm.call_args_list[0].args[0][:3], ["-Uvh", "--test", "/tmp/x.rpm"])
        self.assertEqual(rpm.call_args_list[1].args[0][:2], ["-Uvh", "/tmp/x.rpm"])
        self.assertEqual(rpm.call_args_list[1].args[2], "rpm")
        backup.assert_called_once()

    def test_preflight_requires_dependency_units_and_tcp_endpoints(self):
        parameters = server_parameters()
        with patch.object(runtime, "unit_observation", return_value={"active_state": "active"}), \
                patch.object(runtime, "socket") as socket_module:
            socket_module.create_connection.return_value = unittest.mock.MagicMock()
            observed = runtime.preflight_dependencies(runtime.settings(parameters))
        self.assertEqual([item["name"] for item in observed], ["postgresql", "rabbitmq", "redis"])

        def inactive_nginx(name, action=None):
            return {"active_state": "inactive" if name == runtime.DEPENDENCY_UNITS["nginx"] else "active"}

        with patch.object(runtime, "unit_observation", side_effect=inactive_nginx), \
                patch.object(runtime, "socket") as socket_module:
            socket_module.create_connection.return_value = unittest.mock.MagicMock()
            with self.assertRaises(runtime.CheckFailure) as error:
                runtime.preflight_dependencies(runtime.settings(parameters))
        self.assertEqual(error.exception.observation["unit"], "nginx.service")
        self.assertEqual(error.exception.observation["stage"], "dependencies")
        with patch.object(runtime, "unit_observation", return_value={"active_state": "active"}), \
                patch.object(runtime, "socket") as socket_module:
            socket_module.create_connection.side_effect = OSError("refused")
            with self.assertRaises(runtime.CheckFailure) as error:
                runtime.preflight_dependencies(runtime.settings(parameters))
        self.assertEqual(error.exception.observation["endpoint"], "localhost:5432")
        self.assertEqual(error.exception.observation["stage"], "dependencies")
        self.assertNotIn(parameters["db_password"], json.dumps(error.exception.observation))

    def test_start_does_not_restart_active_healthy_service_and_restarts_when_config_pending(self):
        parameters = server_parameters()
        rendered = runtime.render_local_json(parameters)
        with tempfile.TemporaryDirectory() as temporary:
            local_json = Path(temporary) / "local.json"
            local_json.write_text(rendered)
            actions = []

            def unit(name, action=None):
                actions.append((name, action))
                return {"active_state": "active"}

            with patch.object(runtime, "LOCAL_JSON", local_json), \
                    patch.object(runtime, "require_platform"), \
                    patch.object(runtime, "installed_version", return_value=PINNED), \
                    patch.object(runtime, "preflight_dependencies", return_value=[]), \
                    patch.object(runtime, "render_local_json", return_value=rendered), \
                    patch.object(runtime, "configuration_applied", return_value=True), \
                    patch.object(runtime, "health", return_value=True), \
                    patch.object(runtime, "unit_observation", side_effect=unit):
                observed = runtime.start(parameters)
            self.assertFalse(observed["restarted"])
            self.assertTrue(all(action is None for _, action in actions))
            actions.clear()
            with patch.object(runtime, "LOCAL_JSON", local_json), \
                    patch.object(runtime, "require_platform"), \
                    patch.object(runtime, "installed_version", return_value=PINNED), \
                    patch.object(runtime, "preflight_dependencies", return_value=[]), \
                    patch.object(runtime, "render_local_json", return_value=rendered), \
                    patch.object(runtime, "configuration_applied", return_value=False), \
                    patch.object(runtime, "wait_ready"), \
                    patch.object(runtime, "write_marker") as marker, \
                    patch.object(runtime, "unit_observation", side_effect=unit):
                observed = runtime.start(parameters)
            self.assertTrue(observed["restarted"])
            marker.assert_called_once()
            self.assertIn(("ds-docservice.service", "stop"), actions)
            self.assertIn(("ds-docservice.service", "start"), actions)
            self.assertIn(("ds-metrics.service", "start"), actions)

    def test_stop_only_stops_onlyoffice_units_and_preserves_data(self):
        actions = []

        def unit(name, action=None):
            actions.append((name, action))
            return {"active_state": "active"}

        with patch.object(runtime, "unit_observation", side_effect=unit):
            observed = runtime.stop(server_parameters())
        self.assertTrue(observed["data_preserved"])
        self.assertEqual(set(observed["dependencies_untouched"]),
                         {"postgresql.service", "rabbitmq-server.service", "redis.service", "nginx.service"})
        self.assertTrue(actions)
        self.assertTrue(all(name in runtime.SERVICE_UNITS for name, _ in actions))
        self.assertTrue(all(action in {None, "stop"} for _, action in actions))

    def test_check_requires_applied_configuration_and_reports_success(self):
        value = request()
        parameters = value["parameters"]
        rendered = runtime.render_local_json(parameters)
        with tempfile.TemporaryDirectory() as temporary:
            local_json = Path(temporary) / "local.json"
            local_json.write_text(rendered)
            common = (patch.object(runtime, "LOCAL_JSON", local_json),
                      patch.object(runtime, "require_platform"),
                      patch.object(runtime, "installed_version", return_value=PINNED))
            with common[0], common[1], common[2], \
                    patch.object(runtime, "configuration_applied", return_value=True), \
                    patch.object(runtime, "preflight_dependencies", return_value=[]), \
                    patch.object(runtime, "unit_observation", return_value={"active_state": "active"}), \
                    patch.object(runtime, "health", return_value=True), \
                    patch.object(runtime, "editor_asset", return_value=True):
                observed = runtime.check(value)
            self.assertEqual(observed["host"], "onlyoffice.test")
            self.assertEqual(observed["endpoint"], "http://onlyoffice.test:80")
            self.assertEqual(observed["version"], "9.0.2")
            self.assertTrue(observed["jwt_enabled"])
            self.assertTrue(observed["health"])
            local_json.write_text("different\n")
            with common[0], common[1], common[2]:
                with self.assertRaises(runtime.CheckFailure) as error:
                    runtime.check(value)
            self.assertEqual(error.exception.observation["stage"], "configuration")
            self.assertIn("not been applied", error.exception.observation["configuration_error"])

    def test_check_reports_host_endpoint_stage_and_never_leaks_secrets(self):
        value = request()
        rendered = runtime.render_local_json(value["parameters"])
        with tempfile.TemporaryDirectory() as temporary:
            local_json = Path(temporary) / "local.json"
            local_json.write_text(rendered)
            with patch.object(runtime, "LOCAL_JSON", local_json), \
                    patch.object(runtime, "require_platform"), \
                    patch.object(runtime, "installed_version", return_value=PINNED), \
                    patch.object(runtime, "configuration_applied", return_value=True), \
                    patch.object(runtime, "preflight_dependencies", return_value=[]), \
                    patch.object(runtime, "unit_observation", return_value={"active_state": "active"}), \
                    patch.object(runtime, "health",
                                 side_effect=runtime.CheckFailure({
                                     "stage": "health", "host": "onlyoffice.test",
                                     "endpoint": "http://onlyoffice.test:80",
                                     "configuration_error": "unreachable"})), \
                    patch.object(runtime, "editor_asset", return_value=True):
                with self.assertRaises(runtime.CheckFailure) as error:
                    runtime.check(value)
        observation = error.exception.observation
        self.assertEqual(observation["stage"], "health")
        self.assertEqual(observation["host"], "onlyoffice.test")
        self.assertEqual(observation["endpoint"], "http://onlyoffice.test:80")
        text = json.dumps(observation)
        for key in ("jwt_secret", "db_password", "rabbitmq_password", "redis_password"):
            self.assertNotIn(value["parameters"][key], text)

    def test_healthcheck_failure_reports_stage_host_endpoint_and_path(self):
        values = runtime.settings(request()["parameters"])
        with patch.object(runtime, "no_redirect_opener", side_effect=OSError("connection refused")):
            with self.assertRaises(runtime.CheckFailure) as error:
                runtime.health(values)
        observation = error.exception.observation
        self.assertEqual(observation["stage"], "health")
        self.assertEqual(observation["host"], "onlyoffice.test")
        self.assertEqual(observation["endpoint"], "http://onlyoffice.test:80")
        self.assertEqual(observation["path"], "/healthcheck")
        self.assertIn("http://onlyoffice.test:80/healthcheck", observation["configuration_error"])
        self.assertEqual(observation["error_type"], "OSError")

    def test_generic_errors_are_described_without_request_parameters(self):
        observed = runtime.describe(runtime.CheckFailure({"stage": "dependencies",
                                                          "host": "onlyoffice.test"}))
        self.assertIn("configuration_error", observed)
        self.assertEqual(observed["stage"], "dependencies")
        observed = runtime.describe(ValueError("invalid metadata"))
        self.assertEqual(observed["error_type"], "ValueError")
        self.assertEqual(observed["configuration_error"], "invalid metadata")

    def test_topology_fields_use_the_documentserver_cluster_host_info_key(self):
        import ast
        expected = {"server_host": ("onlyoffice_documentserver_hosts", True, False)}
        for name in ("server.py", "service_check.py"):
            tree = ast.parse((SCRIPTS / name).read_text(encoding="utf-8"))
            observed = []
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef):
                    for statement in node.body:
                        if (isinstance(statement, ast.Assign)
                                and any(isinstance(target, ast.Name)
                                        and target.id == "topology_fields"
                                        for target in statement.targets)):
                            observed.append(ast.literal_eval(statement.value))
            self.assertEqual(observed, [expected], name)

    def test_assigned_hosts_resolves_the_documentserver_topology_key(self):
        from managed_topology import assigned_hosts
        values = assigned_hosts(
            {"server_host": ""},
            {"onlyoffice_documentserver_hosts": ["onlyoffice.test"]},
            {"server_host": ("onlyoffice_documentserver_hosts", True, False)})
        self.assertEqual(values["server_host"], "onlyoffice.test")

    def test_metadata_configuration_theme_quicklinks_and_shared_files(self):
        home = ROOT / "mpacks/onlyoffice"
        service = home / "extensions/ONLYOFFICE/1.0/services/ONLYOFFICE"
        metadata = ElementTree.parse(str(service / "metainfo.xml"))
        self.assertEqual(metadata.findtext("services/service/name"), "ONLYOFFICE")
        self.assertEqual(metadata.findtext("services/service/displayName"), "OnlyOffice")
        self.assertEqual(metadata.findtext("services/service/version"), runtime.VERSION)
        component = metadata.find("services/service/components/component")
        self.assertEqual(component.findtext("name"), "ONLYOFFICE_DOCUMENTSERVER")
        self.assertEqual(component.findtext("displayName"), "OnlyOffice")
        self.assertEqual(component.findtext("cardinality"), "1")
        self.assertEqual(component.findtext("category"), "MASTER")
        declared = {item.text for item in metadata.findall(".//configuration-dependencies/config-type")}
        self.assertEqual(declared, {"onlyoffice-env", "onlyoffice-settings"})
        extension = ElementTree.parse(str(home / "extensions/ONLYOFFICE/1.0/metainfo.xml"))
        self.assertEqual(extension.findtext("prerequisites/min-stack-versions/stack/name"), "REDOOP")
        self.assertEqual(extension.findtext("prerequisites/min-stack-versions/stack/version"), "9.2.0")
        self.assertNotIn("3.6.0", (home / "extensions/ONLYOFFICE/1.0/metainfo.xml").read_text())
        manifest = json.loads((home / "mpack.json").read_text())
        self.assertEqual(manifest["version"], "1.0.0.4")
        self.assertEqual(manifest["name"], "onlyoffice")
        types = {path.stem: ElementTree.parse(str(path)).getroot()
                 for path in (service / "configuration").glob("*.xml")}
        self.assertEqual(set(types), {"onlyoffice-env", "onlyoffice-settings"})
        properties = {}
        for kind, root in types.items():
            for item in root.findall("property"):
                properties[kind + "/" + item.findtext("name")] = item
        self.assertTrue(any(item.findtext("property-type") == "PASSWORD" for item in properties.values()))
        for name in ("jwt_secret", "db_password", "rabbitmq_password", "redis_password"):
            item = properties["onlyoffice-env/" + name]
            self.assertEqual(item.findtext("property-type"), "PASSWORD")
            self.assertFalse(item.findtext("value"))
        self.assertEqual(properties["onlyoffice-settings/content"].findtext("value-attributes/type"), "content")
        theme = json.loads((service / "themes/theme.json").read_text())["configuration"]
        placed = [placement["config"] for placement in theme["placement"]["configs"]]
        self.assertEqual(set(placed), set(properties))
        self.assertEqual(len(placed), len(set(placed)))
        links = json.loads((service / "quicklinks/quicklinks.json").read_text())["configuration"]["links"]
        self.assertTrue(links)
        self.assertEqual({link["label"] for link in links}, {"OnlyOffice", "OnlyOffice Editor"})
        for link in links:
            self.assertEqual(link["component_name"], "ONLYOFFICE_DOCUMENTSERVER")
            self.assertEqual(link["port"]["site"], "onlyoffice-env")
            self.assertEqual(link["port"]["http_property"], "port")
        manifest = json.loads((home / "shared-files.json").read_text())
        self.assertEqual(manifest["schema_version"], 1)
        for item in manifest["files"]:
            self.assertEqual(hashlib.sha256((ROOT / item["source"]).read_bytes()).hexdigest(),
                             item["digest"])
        release = json.loads((ROOT / "release.json").read_text())["packs"]
        self.assertEqual(release["onlyoffice"], {"path": "mpacks/onlyoffice", "version": "1.0.0.4"})
        self.assertIn("mpacks/onlyoffice/README.md", (ROOT / "README.md").read_text())
        self.assertIn("mpacks/onlyoffice/README.md", (ROOT / "README.zh-CN.md").read_text())
        acceptance = (ROOT / "docs/onlyoffice-acceptance.md").read_text()
        self.assertIn("live acceptance completed", acceptance)
        self.assertIn("OnlyOffice", acceptance)
        self.assertIn("SERVICE_CHECK", acceptance)
        self.assertIn("VERSION_CHECK", acceptance)
        self.assertIn("RabbitMQ", acceptance)


if __name__ == "__main__":
    unittest.main()

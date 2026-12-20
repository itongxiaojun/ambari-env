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
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "mpacks/gravitino"
SCRIPTS = PACK / "extensions/GRAVITINO/1.0/services/GRAVITINO/package/scripts"
METADATA = PACK / "extensions/GRAVITINO/1.0/services/GRAVITINO"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))

spec = importlib.util.spec_from_file_location("gravitino_runtime_test", str(SCRIPTS / "runtime.py"))
gravitino = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gravitino)
launcher_spec = importlib.util.spec_from_file_location("gravitino_launcher_test", str(SCRIPTS / "launcher.py"))
launcher = importlib.util.module_from_spec(launcher_spec)
launcher_spec.loader.exec_module(launcher)
from content_formats import parse_properties  # noqa: E402
from native_config import ConfigurationError  # noqa: E402

EXECUTION = "12345678-1234-4234-8234-123456789abc"
JDK = {"java_home": "/usr/lib/jvm/java-17-openjdk", "java_binary": "/usr/lib/jvm/java-17-openjdk/bin/java",
       "version": "17.0.21", "major": 17}
CONF_CONTENT = """# Native Apache Gravitino 1.3.0 server configuration.
gravitino.server.shutdown.timeout = 3000
gravitino.cache.enabled = true
"""
AGENT_FIELDS = [
    "pinpoint_enabled", "pinpoint_agent_jar", "pinpoint_service_name",
    "pinpoint_application_name", "pinpoint_agent_id", "pinpoint_collector_host",
    "pinpoint_agent_port", "pinpoint_metadata_port", "pinpoint_stat_port",
    "pinpoint_span_port", "pinpoint_profile", "skywalking_enabled",
    "skywalking_agent_jar", "skywalking_service_name",
    "skywalking_collector_backend_services", "skywalking_instance_name",
    "skywalking_namespace",
]


def request(action="check"):
    return {
        "schema_version": 1,
        "definition_snapshot": "a" * 64,
        "execution_id": EXECUTION,
        "task_id": 5,
        "action": action,
        "parameters": {
            "component": "check" if action == "check" else "server",
            "hostname": "node1.ambari-cluster.local",
            "server_host": "node1.ambari-cluster.local",
            "server_port": "8090",
            "data_directory": "/var/lib/gravitino",
            "log_directory": "/var/log/gravitino",
            "heap_size": "2048m",
            "metaspace_size": "512m",
            "java_home": "",
            "jdbc_url": "",
            "jdbc_driver": "",
            "jdbc_user": "",
            "jdbc_password": "",
            "jdbc_driver_url": "",
            "jdbc_driver_sha512": "",
            "source_url": "",
            "native_configs": {"schema_version": 1, "types": {
                "gravitino-conf": {"content": CONF_CONTENT}}},
        },
    }


def parameters(content=None, **overrides):
    value = request()["parameters"]
    if content is not None:
        value["native_configs"]["types"]["gravitino-conf"]["content"] = content
    value.update(overrides)
    return value


def exported(environment, name):
    prefix = "export " + name + "="
    for line in environment.splitlines():
        if line.startswith(prefix):
            values = shlex.split(line[len(prefix):])
            if len(values) == 1:
                return values[0]
            raise AssertionError("Unexpected shell export for " + name)
    return None


def configured_environment(**overrides):
    with patch.object(gravitino, "jdk_info", return_value=JDK):
        with patch.object(gravitino.Path, "read_text", return_value="rootLogger.level=info\n"):
            return gravitino.runtime_configuration(parameters(**overrides))[4]


class GravitinoTests(unittest.TestCase):
    def test_runtime_constants_match_source_metadata(self):
        source = json.loads((PACK / "source.json").read_text())
        self.assertEqual(gravitino.VERSION, source["software_version"])
        self.assertEqual(gravitino.SOURCE_URL, source["source"]["url"])
        self.assertEqual(gravitino.SOURCE_SHA512, source["source"]["sha512"])
        self.assertEqual(gravitino.ARCHIVE_PREFIX, source["source"]["archive_prefix"])
        self.assertEqual(source["extension"], "GRAVITINO/1.0")
        self.assertEqual(source["service"], "GRAVITINO")
        self.assertEqual(source["component"], "GRAVITINO_SERVER")
        self.assertEqual(source["jdk"]["selected_major"], 17)
        self.assertEqual(source["topology"], "SINGLE_SERVER")
        self.assertEqual(source["validation_status"], "IMPLEMENTED_PENDING_ACCEPTANCE")

    def test_mpack_manifest_is_registered_in_release_index(self):
        manifest = json.loads((PACK / "mpack.json").read_text())
        release = json.loads((ROOT / "release.json").read_text())
        self.assertEqual(manifest["name"], "gravitino")
        self.assertEqual(manifest["version"], "1.0.0.5")
        self.assertEqual(release["packs"]["gravitino"], {"path": "mpacks/gravitino", "version": "1.0.0.5"})

    def test_shared_files_match_their_digests(self):
        manifest = json.loads((PACK / "shared-files.json").read_text())
        self.assertTrue(manifest["files"])
        for entry in manifest["files"]:
            data = (ROOT / entry["source"]).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), entry["digest"], entry["source"])
            self.assertTrue(entry["target"].startswith("extensions/GRAVITINO/1.0/services/GRAVITINO/package/scripts/"))

    def test_service_metadata_config_types_and_component(self):
        document = ElementTree.parse(str(METADATA / "metainfo.xml")).getroot()
        service = document.find("./services/service")
        self.assertEqual(service.findtext("name"), "GRAVITINO")
        component = service.find("./components/component")
        self.assertEqual(component.findtext("name"), "GRAVITINO_SERVER")
        self.assertEqual(component.findtext("cardinality"), "1")
        dependencies = {item.text for item in service.findall("./configuration-dependencies/config-type")}
        self.assertEqual(dependencies, {"gravitino-env", "gravitino-conf"})
        self.assertIsNotNone(component.find("./commandScript/script"))
        quicklink = service.find("./quickLinksConfigurations/quickLinksConfiguration")
        self.assertIsNotNone(quicklink)
        self.assertEqual(quicklink.findtext("fileName"), "quicklinks.json")
        self.assertEqual(quicklink.findtext("default"), "true")

    def test_configuration_xml_is_well_formed_and_has_no_default_secret(self):
        env = ElementTree.parse(str(METADATA / "configuration/gravitino-env.xml")).getroot()
        names = {item.findtext("name") for item in env.findall("property")}
        self.assertIn("server_port", names)
        self.assertIn("jdbc_password", names)
        password = [item for item in env.findall("property") if item.findtext("name") == "jdbc_password"][0]
        self.assertEqual(password.findtext("property-type"), "PASSWORD")
        self.assertEqual(password.findtext("value"), "")
        conf = ElementTree.parse(str(METADATA / "configuration/gravitino-conf.xml")).getroot()
        content = conf.find("./property/value").text
        self.assertIn("gravitino.server.shutdown.timeout", content)
        self.assertNotIn("jdbcPassword", content)

    def test_settings_rejects_bad_ports_paths_hosts_heaps_and_jdk(self):
        base = request()["parameters"]
        changes = [
            {"component": "other"}, {"hostname": "foreign.host"}, {"server_port": "0"},
            {"server_port": "65536"}, {"server_port": "abc"}, {"data_directory": "/tmp/gravitino"},
            {"log_directory": "/tmp/gravitino"}, {"heap_size": "2gb"}, {"metaspace_size": "0m"},
            {"java_home": "/tmp/jdk"},
        ]
        for change in changes:
            with self.subTest(change=change), self.assertRaises(ValueError):
                gravitino.settings(dict(base, **change))
        self.assertEqual(gravitino.settings(parameters(java_home="/usr/lib/jvm/java-17-openjdk"))["java_home"],
                         Path("/usr/lib/jvm/java-17-openjdk"))

    def test_external_store_requires_pinned_driver_and_rejects_partial_settings(self):
        base = request()["parameters"]
        self.assertFalse(gravitino.settings(base)["store"]["external"])
        with self.assertRaises(ValueError):
            gravitino.settings(dict(base, jdbc_url="jdbc:mysql://db:3306/gravitino"))
        with self.assertRaises(ValueError):
            gravitino.settings(dict(base, jdbc_url="jdbc:sqlite:/tmp/x"))
        with self.assertRaises(ValueError):
            gravitino.settings(dict(base, jdbc_url="jdbc:mysql://db/gravitino", jdbc_driver="com.mysql.cj.jdbc.Driver",
                                    jdbc_user="gravitino", jdbc_password="secret"))
        pinned = dict(base, jdbc_url="jdbc:mysql://db/gravitino", jdbc_driver="com.mysql.cj.jdbc.Driver",
                      jdbc_user="gravitino", jdbc_password="secret",
                      jdbc_driver_url="https://repo.example/mysql-connector-j.jar",
                      jdbc_driver_sha512="b" * 128)
        store = gravitino.settings(pinned)["store"]
        self.assertTrue(store["external"])
        self.assertEqual(store["driver_filename"], "mysql-connector-j.jar")

    def test_conf_rendering_injects_managed_settings_and_preserves_comments(self):
        rendered = gravitino.render_conf(
            parameters(), "node1.ambari-cluster.local", 8090,
            Path("/var/lib/gravitino/data/jdbc"), {"external": False})
        parsed = parse_properties(rendered)
        self.assertEqual(parsed["gravitino.server.webserver.host"], "node1.ambari-cluster.local")
        self.assertEqual(parsed["gravitino.server.webserver.httpPort"], "8090")
        self.assertEqual(parsed["gravitino.entity.store"], "relational")
        self.assertEqual(parsed["gravitino.entity.store.relational"], "JDBCBackend")
        self.assertEqual(parsed["gravitino.entity.store.relational.jdbcUrl"], "jdbc:h2")
        self.assertEqual(parsed["gravitino.entity.store.relational.jdbcDriver"], "org.h2.Driver")
        self.assertEqual(parsed["gravitino.entity.store.relational.storagePath"], "/var/lib/gravitino/data/jdbc")
        self.assertEqual(parsed["gravitino.auxService.names"], "")
        self.assertEqual(parsed["gravitino.authorization.enable"], "false")
        self.assertIn("# Native Apache Gravitino 1.3.0 server configuration.", rendered)
        self.assertEqual(parsed["gravitino.server.shutdown.timeout"], "3000")

    def test_conf_rendering_uses_external_jdbc_without_leaking_it(self):
        store = {"external": True, "url": "jdbc:mysql://db/gravitino",
                 "driver": "com.mysql.cj.jdbc.Driver", "user": "gravitino",
                 "password": "do-not-reveal"}
        rendered = gravitino.render_conf(parameters(), "node1", 8090,
                                         Path("/var/lib/gravitino/data/jdbc"), store)
        parsed = parse_properties(rendered)
        self.assertEqual(parsed["gravitino.entity.store.relational.jdbcUrl"], "jdbc:mysql://db/gravitino")
        self.assertEqual(parsed["gravitino.entity.store.relational.jdbcPassword"], "do-not-reveal")

    def test_conf_rejects_conflicts_placeholders_and_security_settings(self):
        bad = [
            "gravitino.server.webserver.httpPort = 8091\n",
            "gravitino.entity.store.relational.jdbcUrl = jdbc:mysql://db/x\n",
            "gravitino.auxService.names = iceberg-rest\n",
            "gravitino.authenticators = oauth\n",
            "gravitino.authorization.enable = true\n",
            "{{gravitino_port}}\n",
            "",
            "key=\\uZZZZ\n",
        ]
        for content in bad:
            with self.subTest(content=content), self.assertRaises(ConfigurationError):
                gravitino.render_conf(parameters(content=content), "node1", 8090,
                                      Path("/var/lib/gravitino/data/jdbc"), {"external": False})

    def test_runtime_configuration_has_protected_paths_and_environment(self):
        with patch.object(gravitino, "jdk_info", return_value=JDK):
            with patch.object(gravitino.Path, "read_text", return_value="rootLogger.level=info\n"):
                current, jdk, runtime, conf, environment, log_config = gravitino.runtime_configuration(parameters())
        self.assertEqual(current["host"], "node1.ambari-cluster.local")
        self.assertEqual(runtime["port"], 8090)
        self.assertEqual(runtime["storage_path"], "/var/lib/gravitino/data/jdbc")
        self.assertEqual(runtime["conf_file"], "/etc/gravitino/ambari/gravitino.conf")
        self.assertEqual(jdk, JDK)
        self.assertIn("export JAVA_HOME=/usr/lib/jvm/java-17-openjdk", environment)
        self.assertIn("-Xmx2048m", environment)
        self.assertIn("-XX:MaxMetaspaceSize=512m", environment)
        self.assertIn("export GRAVITINO_VERSION=1.3.0", environment)
        self.assertEqual(parse_properties(conf)["gravitino.server.webserver.httpPort"], "8090")
        self.assertEqual(log_config, "rootLogger.level=info\n")

    def test_configuration_marker_detects_missing_and_stale_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = root / "runtime.json"
            conf = root / "gravitino.conf"
            environment = root / "gravitino-env.sh"
            log_config = root / "log4j2.properties"
            marker = root / "started.json"
            runtime.write_text('{"schema_version":1}')
            conf.write_text("a=1\n")
            environment.write_text("export A=1\n")
            log_config.write_text("rootLogger.level=info\n")
            marker.write_text(json.dumps({
                "schema_version": 1,
                "runtime_sha256": hashlib.sha256(runtime.read_bytes()).hexdigest(),
                "conf_sha256": hashlib.sha256(conf.read_bytes()).hexdigest(),
                "env_sha256": hashlib.sha256(environment.read_bytes()).hexdigest(),
                "log_sha256": hashlib.sha256(log_config.read_bytes()).hexdigest(),
            }))
            with patch.object(gravitino, "RUNTIME", runtime), \
                    patch.object(gravitino, "GRAVITINO_CONF", conf), \
                    patch.object(gravitino, "ENVIRONMENT", environment), \
                    patch.object(gravitino, "LOG_CONFIG", log_config), \
                    patch.object(gravitino, "MARKER", marker):
                self.assertTrue(gravitino.configuration_applied())
                conf.write_text("a=2\n")
                self.assertFalse(gravitino.configuration_applied())
                marker.write_text(json.dumps({"schema_version": 1, "runtime_sha256": "bad"}))
                self.assertFalse(gravitino.configuration_applied())
                marker.write_text("not json")
                self.assertFalse(gravitino.configuration_applied())

    def test_launcher_marker_contains_only_digests(self):
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "started.json"
            runtime = b'{"jdbc_password":"do-not-reveal"}'
            conf = b"gravitino.entity.store.relational.jdbcPassword = do-not-reveal\n"
            environment = b"export SECRET=do-not-reveal\n"
            log_config = b"rootLogger.level=info\n"
            with patch.object(launcher, "MARKER", marker):
                launcher.write_marker(runtime, conf, environment, log_config)
            text = marker.read_text()
            self.assertNotIn("do-not-reveal", text)
            self.assertEqual(json.loads(text), {
                "schema_version": 1,
                "runtime_sha256": hashlib.sha256(runtime).hexdigest(),
                "conf_sha256": hashlib.sha256(conf).hexdigest(),
                "env_sha256": hashlib.sha256(environment).hexdigest(),
                "log_sha256": hashlib.sha256(log_config).hexdigest(),
            })

    def test_launcher_rejects_foreign_runtime_paths(self):
        base = {"schema_version": 1, "version": "1.3.0",
                "java_home": "/usr/lib/jvm/java-17-openjdk",
                "java_binary": "/usr/lib/jvm/java-17-openjdk/bin/java",
                "server_home": "/opt/ambari-mpacks/gravitino/1.3.0", "port": 8090,
                "heap_size": "2048m", "metaspace_size": "512m",
                "data_directory": "/var/lib/gravitino", "storage_path": "/var/lib/gravitino/data/jdbc",
                "log_directory": "/var/log/gravitino",
                "conf_file": "/etc/gravitino/ambari/gravitino.conf",
                "env_file": "/etc/gravitino/ambari/gravitino-env.sh",
                "log_config": "/etc/gravitino/ambari/log4j2.properties"}
        with patch("pathlib.Path.is_file", return_value=True), \
                patch("pathlib.Path.is_dir", return_value=True), \
                patch.object(launcher.os, "access", return_value=True):
            self.assertEqual(launcher.validate_runtime(base), Path("/opt/ambari-mpacks/gravitino/1.3.0"))
            for key, value in (("server_home", "/tmp/gravitino"), ("java_home", "/tmp/jdk"),
                               ("storage_path", "/tmp/jdbc"), ("conf_file", "/tmp/gravitino.conf")):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    launcher.validate_runtime(dict(base, **{key: value}))
            with self.assertRaises(ValueError):
                launcher.validate_runtime(dict(base, version="1.2.0"))

    def test_monitoring_configuration_properties_are_declared(self):
        env = ElementTree.parse(str(METADATA / "configuration/gravitino-env.xml")).getroot()
        properties = {item.findtext("name"): item for item in env.findall("property")}
        for name in AGENT_FIELDS:
            self.assertIn(name, properties)
            self.assertEqual(properties[name].find("./on-ambari-upgrade").get("add"), "true")
        for name in ("pinpoint_enabled", "skywalking_enabled"):
            self.assertEqual(properties[name].findtext("value"), "true")
            self.assertEqual(properties[name].findtext("./value-attributes/type"), "boolean")
        self.assertEqual(properties["pinpoint_agent_jar"].findtext("value"),
                         "/opt/pinpoint-agent/4.0.1/pinpoint-bootstrap-4.0.1.jar")
        self.assertEqual(properties["skywalking_agent_jar"].findtext("value"),
                         "/opt/skywalking-agent/9.8.0/skywalking-agent.jar")
        self.assertEqual(properties["pinpoint_collector_host"].findtext("value"),
                         "node1.ambari-cluster.local")
        self.assertEqual(properties["skywalking_collector_backend_services"].findtext("value"),
                         "node1.ambari-cluster.local:11800")

    def test_theme_exposes_monitoring_fields(self):
        theme = json.loads((METADATA / "themes" / "theme.json").read_text())
        placement = {entry["config"] for entry in theme["configuration"]["placement"]["configs"]}
        widgets = {entry["config"]: entry["widget"]["type"]
                   for entry in theme["configuration"]["widgets"]}
        for name in AGENT_FIELDS:
            key = "gravitino-env/" + name
            self.assertIn(key, placement)
            self.assertIn(key, widgets)
        self.assertEqual(widgets["gravitino-env/pinpoint_enabled"], "checkbox")
        self.assertEqual(widgets["gravitino-env/skywalking_enabled"], "checkbox")

    def test_monitoring_defaults_enable_both_agents_in_environment(self):
        current = gravitino.settings(parameters())
        environment = configured_environment()
        monitoring = current["monitoring"]
        self.assertTrue(monitoring["pinpoint"]["enabled"])
        self.assertTrue(monitoring["skywalking"]["enabled"])
        self.assertEqual(monitoring["pinpoint"]["agent_id"], "node1-gravitino")
        self.assertEqual(monitoring["skywalking"]["instance_name"], "node1-gravitino")
        options = exported(environment, "GRAVITINO_DEBUG_OPTS").split()
        for option in ("-javaagent:/opt/pinpoint-agent/4.0.1/pinpoint-bootstrap-4.0.1.jar",
                       "-Dpinpoint.serviceName=GRAVITINO",
                       "-Dpinpoint.applicationName=GRAVITINO",
                       "-Dpinpoint.agentId=node1-gravitino",
                       "-Dpinpoint.profiler.profiles.active=release",
                       "-Dprofiler.transport.grpc.collector.ip=node1.ambari-cluster.local",
                       "-Dprofiler.transport.grpc.agent.collector.port=9991",
                       "-Dprofiler.transport.grpc.metadata.collector.port=9991",
                       "-Dprofiler.transport.grpc.stat.collector.port=9992",
                       "-Dprofiler.transport.grpc.span.collector.port=9993",
                       "-javaagent:/opt/skywalking-agent/9.8.0/skywalking-agent.jar"):
            self.assertIn(option, options)
        self.assertLess(options.index("-javaagent:/opt/pinpoint-agent/4.0.1/pinpoint-bootstrap-4.0.1.jar"),
                        options.index("-javaagent:/opt/skywalking-agent/9.8.0/skywalking-agent.jar"))
        self.assertEqual(exported(environment, "SW_AGENT_NAME"), "GRAVITINO")
        self.assertEqual(exported(environment, "SW_AGENT_INSTANCE_NAME"), "node1-gravitino")
        self.assertEqual(exported(environment, "SW_AGENT_COLLECTOR_BACKEND_SERVICES"),
                         "node1.ambari-cluster.local:11800")
        self.assertEqual(exported(environment, "SW_AGENT_NAMESPACE"), "")
        self.assertEqual(exported(environment, "SW_LOGGING_DIR"),
                         "/var/log/gravitino/skywalking-agent")

    def test_monitoring_accepts_custom_settings_and_normalizes_backends(self):
        current = gravitino.settings(parameters(
            pinpoint_agent_id="custom-agent",
            pinpoint_agent_port=9994,
            pinpoint_service_name="custom-service",
            pinpoint_application_name="custom-app",
            pinpoint_profile="dev",
            skywalking_service_name="custom-skywalking",
            skywalking_instance_name="custom-instance",
            skywalking_namespace="custom-namespace",
            skywalking_collector_backend_services="oap-1:11800, oap-2:11801"))
        pinpoint = current["monitoring"]["pinpoint"]
        skywalking = current["monitoring"]["skywalking"]
        self.assertEqual(pinpoint["agent_id"], "custom-agent")
        self.assertEqual(pinpoint["agent_port"], 9994)
        self.assertEqual(pinpoint["service_name"], "custom-service")
        self.assertEqual(pinpoint["application_name"], "custom-app")
        self.assertEqual(pinpoint["profile"], "dev")
        self.assertEqual(skywalking["service_name"], "custom-skywalking")
        self.assertEqual(skywalking["instance_name"], "custom-instance")
        self.assertEqual(skywalking["namespace"], "custom-namespace")
        self.assertEqual(skywalking["collector_backend_services"], "oap-1:11800,oap-2:11801")

    def test_monitoring_switches_remove_disabled_agent_options(self):
        environment = configured_environment(pinpoint_enabled="false")
        options = exported(environment, "GRAVITINO_DEBUG_OPTS").split()
        self.assertNotIn("-javaagent:/opt/pinpoint-agent/4.0.1/pinpoint-bootstrap-4.0.1.jar",
                         options)
        self.assertFalse(any(option.startswith("-Dpinpoint.") for option in options))
        self.assertFalse(any(option.startswith("-Dprofiler.") for option in options))
        self.assertEqual([option for option in options if option.startswith("-javaagent:")],
                         ["-javaagent:/opt/skywalking-agent/9.8.0/skywalking-agent.jar"])
        self.assertEqual(exported(environment, "SW_AGENT_NAME"), "GRAVITINO")
        environment = configured_environment(pinpoint_enabled="false", skywalking_enabled="false")
        self.assertEqual(exported(environment, "GRAVITINO_DEBUG_OPTS"), "")
        self.assertIsNone(exported(environment, "SW_AGENT_NAME"))
        self.assertNotIn("-javaagent", environment)

    def test_monitoring_rejects_invalid_values(self):
        changes = [
            {"pinpoint_enabled": "yes"}, {"skywalking_enabled": "1"},
            {"pinpoint_enabled": []}, {"pinpoint_agent_port": "0"},
            {"pinpoint_agent_port": "65536"}, {"pinpoint_span_port": "abc"},
            {"pinpoint_agent_port": "9991 "}, {"pinpoint_collector_host": "host:9991"},
            {"pinpoint_collector_host": "bad host"}, {"pinpoint_service_name": "bad;name"},
            {"pinpoint_service_name": ""}, {"pinpoint_profile": "dev mode"},
            {"pinpoint_agent_jar": "relative.jar"}, {"skywalking_agent_jar": "/opt/../x.jar"},
            {"skywalking_agent_jar": "/opt/bad agent.jar"},
            {"skywalking_service_name": ""}, {"skywalking_namespace": "bad namespace"},
            {"skywalking_collector_backend_services": ""},
            {"skywalking_collector_backend_services": "oap"},
            {"skywalking_collector_backend_services": "oap:11800,"},
            {"skywalking_collector_backend_services": "oap-1:11800, oap-2"},
            {"skywalking_collector_backend_services": "oap:99999"},
        ]
        for change in changes:
            with self.subTest(change=change), self.assertRaises(ValueError):
                gravitino.settings(parameters(**change))

    def test_enabled_agent_jars_must_exist(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pinpoint = root / "pinpoint.jar"
            skywalking = root / "skywalking-agent.jar"
            pinpoint.write_text("")
            skywalking.write_text("")
            current = gravitino.settings(parameters(pinpoint_agent_jar=str(pinpoint),
                                                    skywalking_agent_jar=str(skywalking)))
            gravitino.verify_agent_files(current["monitoring"])
            skywalking.unlink()
            with self.assertRaisesRegex(ValueError, "SkyWalking agent jar is missing"):
                gravitino.verify_agent_files(current["monitoring"])
            current = gravitino.settings(parameters(
                pinpoint_agent_jar=str(pinpoint), skywalking_agent_jar=str(skywalking),
                skywalking_enabled="false"))
            gravitino.verify_agent_files(current["monitoring"])


if __name__ == "__main__":
    unittest.main()

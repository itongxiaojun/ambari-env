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
import os
import sys
import tempfile
import unittest
import zipfile
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "mpacks/seata"
SCRIPTS = PACK / "extensions/SEATA/1.0/services/SEATA/package/scripts"
METADATA = PACK / "extensions/SEATA/1.0/services/SEATA"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))

spec = importlib.util.spec_from_file_location("seata_runtime_test", str(SCRIPTS / "runtime.py"))
seata = importlib.util.module_from_spec(spec)
spec.loader.exec_module(seata)
launcher_spec = importlib.util.spec_from_file_location("seata_launcher_test", str(SCRIPTS / "launcher.py"))
launcher = importlib.util.module_from_spec(launcher_spec)
launcher_spec.loader.exec_module(launcher)
import seata_archive  # noqa: E402
import verified_archive  # noqa: E402
from content_formats import parse_yaml  # noqa: E402
from native_config import ConfigurationError  # noqa: E402

EXECUTION = "12345678-1234-4234-8234-123456789abc"
JDK = {"java_home": "/usr/lib/jvm/java-17-openjdk", "java_binary": "/usr/lib/jvm/java-17-openjdk/bin/java",
       "version": "17.0.21", "major": 17}
APPLICATION_CONTENT = """# Native Apache Seata 2.5.0 seata-server application.yml.
spring:
  application:
    name: seata-server
seata:
  metrics:
    enabled: false
  server:
    enable-check-auth: true
"""


def request():
    return {
        "schema_version": 1,
        "definition_snapshot": "a" * 64,
        "execution_id": EXECUTION,
        "task_id": 5,
        "action": "check",
        "parameters": {
            "component": "check",
            "hostname": "node1.ambari-cluster.local",
            "server_host": "node1.ambari-cluster.local",
            "server_port": "8091",
            "data_directory": "/var/lib/seata/data",
            "log_directory": "/var/log/seata",
            "server_node": "1",
            "heap_size": "2048m",
            "java_home": "",
            "source_url": "",
            "check_source_url": "",
            "native_configs": {"schema_version": 1, "types": {
                "seata-application": {"content": APPLICATION_CONTENT}}},
        },
    }


def parameters(content=None, **overrides):
    value = request()["parameters"]
    if content is not None:
        value["native_configs"]["types"]["seata-application"]["content"] = content
    value.update(overrides)
    return value


def account():
    return SimpleNamespace(pw_uid=os.getuid(), pw_gid=os.getgid())


class FakeTransaction:
    def __init__(self, root, contents, validate, user):
        self.root = root
        self.contents = contents
        self.validate = validate
        self.user = user

    def __enter__(self):
        return {"application.yml": "a" * 64, "runtime.json": "b" * 64}

    def __exit__(self, *args):
        return False


class SeataTests(unittest.TestCase):
    def test_runtime_constants_match_source_metadata(self):
        source = json.loads((PACK / "source.json").read_text())
        self.assertEqual(seata.VERSION, source["software_version"])
        self.assertEqual(seata.SOURCE_URL, source["source"]["url"])
        self.assertEqual(seata.SOURCE_SHA512, source["source"]["sha512"])
        self.assertEqual(seata.CHECK_URL, source["check_client"]["url"])
        self.assertEqual(seata.CHECK_SHA512, source["check_client"]["sha512"])
        self.assertEqual(source["extension"], "SEATA/1.0")
        self.assertEqual(source["service"], "SEATA")
        self.assertEqual(source["component"], "SEATA_SERVER")
        self.assertEqual(source["jdk"]["selected_major"], 17)
        self.assertNotIn(25, source["jdk"]["upstream_supported"])
        self.assertEqual(source["topology"], "SINGLE_SERVER")
        self.assertEqual(source["platforms"], [{"os": "rocky", "major": 8, "architecture": "x86_64"}])
        self.assertEqual(source["validation_status"], "IMPLEMENTED_PENDING_ACCEPTANCE")

    def test_java_version_parser_accepts_8_17_and_21(self):
        self.assertEqual(seata.java_version_parts('openjdk version "1.8.0_514" 2025-07-15')[1], 8)
        self.assertEqual(seata.java_version_parts('openjdk version "17.0.21" 2025-10-01')[1], 17)
        self.assertEqual(seata.java_version_parts('openjdk version "21.0.1" 2024-01-01')[1], 21)
        with self.assertRaises(ValueError):
            seata.java_version_parts("not a Java version")

    def test_jdk_info_requires_jdk17_with_compiler(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("jdk8", "jdk17"):
                (root / name / "bin").mkdir(parents=True)
                (root / name / "bin" / "java").write_text("")
            with patch.object(seata, "JVM_ROOT", root), \
                    patch.object(seata, "java_version", side_effect=lambda path: ("1.8.0", 8) if "jdk8" in str(path) else ("17.0.21", 17)), \
                    patch.object(seata, "jdk_has_compiler", return_value=True):
                found = seata.jdk_info()
            self.assertEqual(Path(found["java_home"]).name, "jdk17")
            with patch.object(seata, "JVM_ROOT", root), \
                    patch.object(seata, "java_version", return_value=("17.0.21", 17)), \
                    patch.object(seata, "jdk_has_compiler", return_value=False):
                with self.assertRaises(ValueError):
                    seata.jdk_info()

    def test_settings_rejects_bad_ports_paths_hosts_nodes_heaps(self):
        base = request()["parameters"]
        changes = [
            {"component": "other"}, {"hostname": "foreign.host"}, {"server_port": "0"},
            {"server_port": "65536"}, {"server_port": "abc"}, {"data_directory": "/tmp/seata"},
            {"log_directory": "/tmp/seata"}, {"server_node": "0"}, {"server_node": "abc"},
            {"heap_size": "2gb"}, {"heap_size": "0m"}, {"java_home": "/tmp/jdk"},
        ]
        for change in changes:
            with self.subTest(change=change), self.assertRaises(ValueError):
                seata.settings(dict(base, **change))
        self.assertEqual(seata.settings(parameters(java_home="/usr/lib/jvm/java-17-openjdk"))[7],
                         Path("/usr/lib/jvm/java-17-openjdk"))

    def test_application_rendering_injects_managed_settings_and_is_native_yaml(self):
        with patch.object(seata, "jdk_info", return_value=JDK):
            role, host, runtime, application, jdk = seata.runtime_configuration(parameters())
        self.assertEqual((role, host), ("check", "node1.ambari-cluster.local"))
        self.assertEqual(runtime["port"], 8091)
        self.assertEqual(runtime["node"], 1)
        self.assertEqual(runtime["store_directory"], "/var/lib/seata/data/sessionStore")
        self.assertEqual(jdk, JDK)
        parsed = parse_yaml(application)
        self.assertEqual(parsed["server.port"], "8091")
        self.assertEqual(parsed["spring.main.web-application-type"], "none")
        self.assertEqual(parsed["seata.config.type"], "file")
        self.assertEqual(parsed["seata.registry.type"], "file")
        self.assertEqual(parsed["seata.store.mode"], "file")
        self.assertEqual(parsed["seata.store.session.mode"], "file")
        self.assertEqual(parsed["seata.store.lock.mode"], "file")
        self.assertEqual(parsed["seata.store.file.dir"], "/var/lib/seata/data/sessionStore")
        self.assertEqual(parsed["seata.server.service-port"], "8091")
        self.assertEqual(parsed["logging.file.path"], "/var/log/seata")
        self.assertEqual(parsed["logging.config"], "classpath:logback-spring.xml")
        self.assertEqual(parsed["seata.metrics.enabled"], "false")
        self.assertIn("# Native Apache Seata 2.5.0 seata-server application.yml.", application)

    def test_managed_conflicts_placeholders_and_unsupported_modes_fail(self):
        bad = [
            "server.port: 8092\n",
            "seata.registry.type: nacos\n",
            "seata.store.mode: db\n",
            "seata.registry.nacos.server-addr: 127.0.0.1:8848\n",
            "seata.store.db.url: jdbc:mysql://127.0.0.1/seata\n",
            "seata.server.raft.server-addr: 127.0.0.1:9091\n",
            "seata.security.secretKey: weak\n",
            "seata.console.user.password: weak\n",
            "{{seata_port}}\n",
            "",
            "x: [\n",
            "server: scalar\n",
            "spring.main.web-application-type: servlet\n",
            "seata.server.service-port: 8092\n",
        ]
        for content in bad:
            with self.subTest(content=content):
                with patch.object(seata, "jdk_info", return_value=JDK), \
                        self.assertRaises(ConfigurationError):
                    seata.runtime_configuration(parameters(content=content))
        matching = "server:\n  port: 8091\nseata:\n  config:\n    type: file\n"
        with patch.object(seata, "jdk_info", return_value=JDK):
            rendered = seata.runtime_configuration(parameters(content=matching))[3]
        parsed = parse_yaml(rendered)
        self.assertEqual(parsed["server.port"], "8091")
        self.assertEqual(parsed["seata.config.type"], "file")
        self.assertEqual(rendered.count("8091"), 2)

    def test_configuration_marker_detects_missing_and_stale_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = root / "runtime.json"
            application = root / "application.yml"
            marker = root / "started.json"
            runtime_text = '{"schema_version":1}'
            application_text = "server:\n  port: 8091\n"
            runtime.write_text(runtime_text)
            application.write_text(application_text)
            marker.write_text(json.dumps({
                "schema_version": 1,
                "runtime_sha256": hashlib.sha256(runtime_text.encode()).hexdigest(),
                "application_sha256": hashlib.sha256(application_text.encode()).hexdigest(),
            }))
            with patch.object(seata, "RUNTIME", runtime), patch.object(seata, "APPLICATION", application), \
                    patch.object(seata, "MARKER", marker):
                self.assertTrue(seata.configuration_applied())
                application.write_text("server:\n  port: 8092\n")
                self.assertFalse(seata.configuration_applied())
                marker.write_text(json.dumps({"schema_version": 1,
                                              "runtime_sha256": "not-a-digest"}))
                self.assertFalse(seata.configuration_applied())
                marker.write_text("not json")
                self.assertFalse(seata.configuration_applied())

    def test_launcher_marker_contains_only_digests(self):
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "started.json"
            runtime = b'{"root_password":"do-not-reveal"}'
            application = b"application-secret-do-not-reveal"
            with patch.object(launcher, "MARKER", marker):
                launcher.write_marker(runtime, application)
            text = marker.read_text()
            self.assertNotIn("do-not-reveal", text)
            self.assertEqual(json.loads(text), {
                "schema_version": 1,
                "runtime_sha256": hashlib.sha256(runtime).hexdigest(),
                "application_sha256": hashlib.sha256(application).hexdigest(),
            })

    def test_launcher_command_uses_jdk17_application_and_heap(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            jvm = root / "jvm"
            java_home = jvm / "java-17-openjdk"
            (java_home / "bin").mkdir(parents=True)
            java = java_home / "bin" / "java"
            java.write_text("")
            java.chmod(0o755)
            seata_root = root / "seata"
            server_home = seata_root / "2.5.0/seata-server"
            (server_home / "target").mkdir(parents=True)
            (server_home / "lib").mkdir()
            (server_home / "target" / "seata-server.jar").write_text("")
            conf = root / "conf"
            conf.mkdir()
            application = conf / "application.yml"
            application.write_text("server:\n  port: 8091\n")
            data = root / "data"
            logs = root / "logs"
            (data / "store").mkdir(parents=True)
            logs.mkdir()
            config = {
                "schema_version": 1, "version": "2.5.0",
                "java_home": str(java_home), "java_binary": str(java),
                "server_home": str(server_home), "application": str(application),
                "port": 8091, "node": 1, "heap_size": "2048m",
                "data_directory": str(data / "store"), "store_directory": str(data / "store/sessionStore"),
                "log_directory": str(logs),
            }
            with patch.object(launcher, "JAVA_ROOT", str(jvm) + "/"), \
                    patch.object(launcher, "SEATA_ROOT", str(seata_root) + "/"), \
                    patch.object(launcher, "CONFIG_ROOT", str(conf.parent) + "/"), \
                    patch.object(launcher, "APPLICATION", application), \
                    patch.object(launcher, "DATA_ROOT", str(data.parent) + "/"), \
                    patch.object(launcher, "LOG_ROOT", str(logs) + "/"):
                command = launcher.java_command(config)
            self.assertEqual(command[0], str(java))
            self.assertIn("-Dspring.config.location=" + str(application), command)
            self.assertIn("-Xmx2048m", command)
            self.assertIn("-Xms2048m", command)
            self.assertEqual(command[command.index("-n") + 1], "1")
            self.assertEqual(command[command.index("-jar") + 1], str(server_home / "target/seata-server.jar"))

    def test_installed_version_reads_jar_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            server = Path(directory)
            (server / "target").mkdir()
            jar = server / "target" / "seata-server.jar"
            with zipfile.ZipFile(str(jar), "w") as archive:
                archive.writestr("META-INF/MANIFEST.MF",
                                 "Manifest-Version: 1.0\nImplementation-Title: seata-server 2.5.0\n"
                                 "Implementation-Version: 2.5.0\n")
            with patch.object(seata, "SERVER", server):
                self.assertEqual(seata.installed_version(), "2.5.0")
            with zipfile.ZipFile(str(jar), "w") as archive:
                archive.writestr("META-INF/MANIFEST.MF",
                                 "Manifest-Version: 1.0\nImplementation-Title: seata-server 2.4.0\n"
                                 "Implementation-Version: 2.4.0\n")
            with patch.object(seata, "SERVER", server), self.assertRaises(ValueError):
                seata.installed_version()

    def test_check_client_requires_pinned_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            client = Path(directory) / "seata-all-2.5.0.jar"
            content = b"fake official client"
            client.write_bytes(content)
            digest = hashlib.sha512(content).hexdigest()
            with patch.object(seata, "CHECK_JAR", client), patch.object(seata, "CHECK_SHA512", digest):
                self.assertEqual(seata.verify_check_client()["sha512"], digest)
            with patch.object(seata, "CHECK_JAR", client), patch.object(seata, "CHECK_SHA512", "0" * 128):
                with self.assertRaises(ValueError):
                    seata.verify_check_client()

    def test_x86_64_archive_install_keeps_shared_platform_guard(self):
        original = verified_archive.require_platform
        with patch.object(seata_archive.platform, "system", return_value="Linux"), \
                patch.object(seata_archive.platform, "machine", return_value="aarch64"):
            with self.assertRaises(ValueError):
                seata_archive.install_archive("name")
        with patch.object(seata_archive.platform, "system", return_value="Linux"), \
                patch.object(seata_archive.platform, "machine", return_value="x86_64"), \
                patch.object(verified_archive, "install_archive", return_value="installed") as install:
            self.assertEqual(seata_archive.install_archive("name", "1"), "installed")
            install.assert_called_once_with("name", "1")
        self.assertIs(verified_archive.require_platform, original)

    def test_build_uses_pinned_sources_and_rejects_insecure_mirrors(self):
        value = request()["parameters"]
        value.update(component="server")
        distribution = {"name": "seata", "version": "2.5.0"}
        software = {"name": "Apache Seata (Incubating)", "version": "2.5.0"}
        with patch.object(seata, "require_x86_64") as guard, \
                patch.object(seata, "jdk_info", return_value=JDK), \
                patch.object(seata, "install_archive", return_value=distribution) as install, \
                patch.object(seata, "install_check_client") as install_client, \
                patch.object(seata, "built", return_value=software):
            first = seata.build(value)
            second = seata.build(value)
        self.assertEqual(first, second)
        self.assertEqual(install.call_count, 2)
        self.assertEqual(install.call_args.args, (
            "seata", "2.5.0", seata.SOURCE_URL, seata.SOURCE_SHA512, seata.ARCHIVE_PREFIX, seata.REQUIRED))
        self.assertEqual(install.call_args.kwargs["maximum_archive"], seata.ARCHIVE_LIMIT)
        self.assertEqual(install.call_args.kwargs["maximum_expanded"], seata.EXPANDED_LIMIT)
        self.assertEqual(install_client.call_count, 2)
        guard.assert_called()
        insecure = dict(value, source_url="http://mirror.example/seata.tar.gz")
        with self.assertRaises(ValueError):
            seata.build(insecure)
        insecure = dict(value, check_source_url="http://mirror.example/seata-all.jar")
        with self.assertRaises(ValueError):
            seata.build(insecure)

    def test_configure_uses_atomic_content_transaction_and_unit(self):
        runtime = {
            "schema_version": 1, "version": "2.5.0", "java_home": "/usr/lib/jvm/java-17-openjdk",
            "java_binary": "/usr/lib/jvm/java-17-openjdk/bin/java", "server_home": "/opt/ambari-mpacks/seata/2.5.0/seata-server",
            "application": "/etc/seata/ambari/application.yml", "port": 8091, "node": 1,
            "heap_size": "2048m", "data_directory": "/var/lib/seata/data",
            "store_directory": "/var/lib/seata/data/sessionStore", "log_directory": "/var/log/seata",
        }
        transaction = MagicMock()
        transaction.return_value.__enter__.return_value = {"application.yml": "a" * 64, "runtime.json": "b" * 64}
        value = request()["parameters"]
        value.update(component="server")
        with patch.object(seata, "runtime_configuration", return_value=("server", "node1.ambari-cluster.local", runtime, "server:\n  port: 8091\n", JDK)), \
                patch.object(seata, "built", return_value={"version": "2.5.0"}), \
                patch.object(seata, "directory"), patch.object(seata, "configuration_transaction", transaction), \
                patch.object(seata, "owned_file") as owned, patch.object(seata, "unit") as unit, \
                patch.object(seata, "reload_units") as reload_units, \
                patch.object(seata, "configuration_applied", return_value=False):
            observed = seata.configure(value)
        self.assertEqual(observed["port"], 8091)
        self.assertEqual(observed["application_sha256"], "a" * 64)
        self.assertFalse(observed["configuration_applied"])
        transaction.assert_called_once()
        arguments = transaction.call_args.args
        self.assertEqual(arguments[0], seata.CONF)
        self.assertEqual(arguments[1]["application.yml"], "server:\n  port: 8091\n")
        self.assertIn("runtime.json", arguments[1])
        owned.assert_called_once()
        unit.assert_called_once()
        reload_units.assert_called_once()

    def test_check_requires_matching_config_and_protocol(self):
        value = request()
        parameters = value["parameters"]
        runtime = {
            "schema_version": 1, "version": "2.5.0", "java_home": "/usr/lib/jvm/java-17-openjdk",
            "java_binary": "/usr/lib/jvm/java-17-openjdk/bin/java", "server_home": "/opt/ambari-mpacks/seata/2.5.0/seata-server",
            "application": "/etc/seata/ambari/application.yml", "port": 8091, "node": 1,
            "heap_size": "2048m", "data_directory": "/var/lib/seata/data",
            "store_directory": "/var/lib/seata/data/sessionStore", "log_directory": "/var/log/seata",
        }
        application_text = "server:\n  port: 8091\n"
        address = SimpleNamespace(pw_uid=os.getuid(), pw_gid=os.getgid())
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            store = root / "data" / "sessionStore"
            store.mkdir(parents=True)
            runtime["store_directory"] = str(store)
            runtime["data_directory"] = str(root / "data")
            runtime_path = root / "runtime.json"
            application_path = root / "application.yml"
            runtime_path.write_text(json.dumps(runtime, sort_keys=True))
            application_path.write_text(application_text)
            settings = ("check", "node1.ambari-cluster.local", 8091, root / "data", root / "logs", 1, "2048m", None)
            transaction = {"name": "ambari-mpack-seata-check", "branchless": True,
                           "xid": "10.0.0.1:8091:1", "begin_status": "Begin", "rollback_status": "Finished"}
            with ExitStack() as stack:
                stack.enter_context(patch.object(seata, "settings", return_value=settings))
                stack.enter_context(patch.object(seata, "runtime_configuration", return_value=(settings[0], settings[1], runtime, application_text, JDK)))
                stack.enter_context(patch.object(seata, "built", return_value={"version": "2.5.0"}))
                stack.enter_context(patch.object(seata, "configuration_applied", return_value=True))
                stack.enter_context(patch.object(seata, "unit_observation", return_value={"active_state": "active"}))
                stack.enter_context(patch.object(seata, "port_open", return_value=True))
                stack.enter_context(patch.object(seata, "protocol_probe", return_value=transaction))
                stack.enter_context(patch.object(seata, "no_links"))
                stack.enter_context(patch.object(seata.pwd, "getpwnam", return_value=address))
                stack.enter_context(patch.object(seata, "RUNTIME", runtime_path))
                stack.enter_context(patch.object(seata, "APPLICATION", application_path))
                observed = seata.check(value)
                self.assertEqual(observed["host"], "node1.ambari-cluster.local")
                self.assertEqual(observed["version"], "2.5.0")
                self.assertEqual(observed["transaction"]["xid"], "10.0.0.1:8091:1")
                self.assertTrue(observed["configuration_applied"])
                stack.enter_context(patch.object(seata, "unit_observation", return_value={"active_state": "inactive"}))
                with self.assertRaises(seata.CheckFailure) as failure:
                    seata.check(value)
                self.assertEqual(failure.exception.observation["stage"], "systemd")
                stack.enter_context(patch.object(seata, "unit_observation", return_value={"active_state": "active"}))
                stack.enter_context(patch.object(seata, "configuration_applied", return_value=False))
                with self.assertRaises(seata.CheckFailure) as failure:
                    seata.check(value)
                self.assertEqual(failure.exception.observation["stage"], "configuration")
                stack.enter_context(patch.object(seata, "configuration_applied", return_value=True))
                stack.enter_context(patch.object(seata, "port_open", return_value=False))
                with self.assertRaises(seata.CheckFailure) as failure:
                    seata.check(value)
                self.assertEqual(failure.exception.observation["stage"], "port")

    def test_protocol_probe_runs_official_tm_client_and_validates_identity(self):
        value = request()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            server = root / "server"
            (server / "lib").mkdir(parents=True)
            (server / "lib" / "netty.jar").write_text("")
            (server / "lib" / "seata-core-2.5.0.jar").write_text("")
            runtime = {"server_home": str(server), "java_home": "/usr/lib/jvm/java-17-openjdk",
                       "java_binary": "/usr/lib/jvm/java-17-openjdk/bin/java"}
            check_path = root / "check.jar"

            def run(command, **kwargs):
                self.assertEqual(command[0], "/usr/sbin/runuser")
                self.assertEqual(command[1:4], ["-u", "seata", "--"])
                self.assertEqual(command[4], runtime["java_binary"])
                self.assertEqual(command[5], "-Dseata.config.name=file:" + str(Path(command[-1]).parent / "registry"))
                self.assertIn(str(check_path), command[7])
                self.assertNotIn("seata-core-2.5.0.jar", command[6])
                Path(command[-1]).write_text(json.dumps({
                    "schema_version": 1, "execution_id": value["execution_id"],
                    "host": "node1.ambari-cluster.local", "port": "8091",
                    "xid": "10.0.0.1:8091:1", "begin_status": "Begin", "rollback_status": "Finished"}))
                return SimpleNamespace(returncode=0)

            with patch.object(seata, "DATA_ROOT", root), \
                    patch.object(seata, "CHECK_JAR", check_path), \
                    patch.object(seata.pwd, "getpwnam", return_value=account()), \
                    patch.object(seata, "owned_file", side_effect=lambda path, content, *_: Path(path).write_text(content)), \
                    patch.object(seata.subprocess, "run", side_effect=run) as subprocess:
                observed = seata.protocol_probe(value, "node1.ambari-cluster.local", 8091, runtime, JDK)
            self.assertEqual(observed["xid"], "10.0.0.1:8091:1")
            self.assertEqual(observed["rollback_status"], "Finished")
            subprocess.assert_called_once()

            def foreign(command, **kwargs):
                Path(command[-1]).write_text(json.dumps({
                    "schema_version": 1, "execution_id": "foreign",
                    "host": "node1.ambari-cluster.local", "port": "8091",
                    "xid": "10.0.0.1:8091:1", "begin_status": "Begin", "rollback_status": "Finished"}))
                return SimpleNamespace(returncode=0)

            with patch.object(seata, "DATA_ROOT", root), \
                    patch.object(seata, "CHECK_JAR", check_path), \
                    patch.object(seata.pwd, "getpwnam", return_value=account()), \
                    patch.object(seata, "owned_file", side_effect=lambda path, content, *_: Path(path).write_text(content)), \
                    patch.object(seata.subprocess, "run", side_effect=foreign):
                with self.assertRaises(seata.CheckFailure) as failure:
                    seata.protocol_probe(value, "node1.ambari-cluster.local", 8091, runtime, JDK)
            self.assertEqual(failure.exception.observation["stage"], "protocol")

    def test_start_is_idempotent_and_detects_port_conflict(self):
        value = request()
        value["action"] = "start"
        value["parameters"]["component"] = "server"
        with patch.object(seata, "unit_observation", return_value={"active_state": "active"}) as unit, \
                patch.object(seata, "configuration_applied", return_value=True), \
                patch.object(seata, "port_open", return_value=True):
            observed = seata.execute(value)
        self.assertTrue(observed["port"])
        unit.assert_called_once_with(seata.UNIT, None)
        with patch.object(seata, "unit_observation", return_value={"active_state": "inactive"}), \
                patch.object(seata, "port_open", return_value=True):
            with self.assertRaises(seata.CheckFailure) as failure:
                seata.execute(value)
        self.assertEqual(failure.exception.observation["stage"], "port")

    def test_start_recovers_inactive_unit_and_waits_for_readiness(self):
        value = request()
        value["action"] = "start"
        value["parameters"]["component"] = "server"
        with patch.object(seata, "unit_observation", side_effect=[
                {"active_state": "inactive"}, {"active_state": "active"}]) as unit, \
                patch.object(seata, "port_open", return_value=False), \
                patch.object(seata, "wait_ready") as wait:
            observed = seata.execute(value)
        self.assertTrue(observed["port"])
        self.assertEqual(unit.call_args_list, [call(seata.UNIT, None), call(seata.UNIT, "start")])
        wait.assert_called_once_with("node1.ambari-cluster.local", 8091)

    def test_start_restarts_when_configuration_is_pending(self):
        value = request()
        value["action"] = "start"
        value["parameters"]["component"] = "server"
        with patch.object(seata, "unit_observation", side_effect=[
                {"active_state": "active"}, {"active_state": "inactive"}, {"active_state": "active"}]) as unit, \
                patch.object(seata, "configuration_applied", return_value=False), \
                patch.object(seata, "wait_ready") as wait:
            observed = seata.execute(value)
        self.assertTrue(observed["port"])
        self.assertEqual(unit.call_args_list, [
            call(seata.UNIT, None), call(seata.UNIT, "stop"), call(seata.UNIT, "start")])
        wait.assert_called_once_with("node1.ambari-cluster.local", 8091)

    def test_stop_preserves_file_store_data(self):
        value = request()
        value["action"] = "stop"
        value["parameters"]["component"] = "server"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = root / "data"
            store = data / "sessionStore"
            store.mkdir(parents=True)
            retained = store / "session"
            retained.write_text("keep")
            fake_settings = ("server", "node1.ambari-cluster.local", 8091, data, root / "logs", 1, "2048m", None)
            with patch.object(seata, "settings", return_value=fake_settings), \
                    patch.object(seata, "unit_observation", side_effect=[
                        {"active_state": "active"}, {"active_state": "inactive"}]):
                observed = seata.execute(value)
            self.assertTrue(observed["systemd"]["active_state"] == "inactive")
            self.assertTrue(retained.is_file())
            self.assertEqual(retained.read_text(), "keep")

    def test_metadata_configuration_theme_and_shared_files(self):
        metadata = ElementTree.parse(str(METADATA / "metainfo.xml"))
        self.assertEqual(metadata.findtext("services/service/name"), "SEATA")
        self.assertEqual(metadata.findtext("services/service/version"), seata.VERSION)
        self.assertEqual(metadata.findtext("services/service/components/component/name"), "SEATA_SERVER")
        self.assertEqual(metadata.findtext("services/service/components/component/cardinality"), "1")
        declared = {item.text for item in metadata.findall(".//configuration-dependencies/config-type")}
        self.assertEqual(declared, {"seata-env", "seata-application"})
        packages = {item.findtext("name") for item in metadata.findall(".//osSpecifics/osSpecific/packages/package")}
        self.assertIn("java-17-openjdk-headless", packages)
        self.assertIn("python3-pyyaml", packages)
        self.assertEqual(metadata.findtext("services/service/themes/theme/fileName"), "theme.json")
        self.assertIsNone(metadata.find("services/service/quickLinksConfigurations"))
        configs = {path.stem: ElementTree.parse(str(path)).getroot()
                   for path in (METADATA / "configuration").glob("*.xml")}
        self.assertEqual(set(configs), {"seata-env", "seata-application"})
        env = {item.findtext("name"): item for item in configs["seata-env"].findall("property")}
        self.assertFalse(any(item.findtext("property-type") == "PASSWORD" for item in env.values()))
        self.assertEqual(env["server_port"].findtext("value"), "8091")
        application = configs["seata-application"].find("property")
        self.assertEqual(application.findtext("name"), "content")
        self.assertEqual(application.findtext("value-attributes/property-file-name"), "application.yml")
        self.assertEqual(application.findtext("value-attributes/property-file-type"), "yaml")
        default_application = parse_yaml(application.findtext("value"))
        self.assertEqual(default_application["seata.metrics.enabled"], "false")
        self.assertNotIn("password: seata", application.findtext("value"))
        self.assertNotIn("server.port:", application.findtext("value"))
        theme = json.loads((METADATA / "themes/theme.json").read_text())["configuration"]
        placed = {item["config"] for item in theme["placement"]["configs"]}
        expected = {"seata-application/content"} | {"seata-env/" + name for name in env}
        self.assertEqual(placed, expected)
        manifest = json.loads((PACK / "shared-files.json").read_text())
        self.assertEqual(manifest["schema_version"], 1)
        for item in manifest["files"]:
            self.assertEqual(hashlib.sha256((ROOT / item["source"]).read_bytes()).hexdigest(), item["digest"])


if __name__ == "__main__":
    unittest.main()

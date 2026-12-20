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
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "mpacks/clickhouse"
BASE = PACK / "extensions/CLICKHOUSE/1.0/services/CLICKHOUSE"
SCRIPTS = BASE / "package/scripts"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))
import clickhouse_config as cfg  # noqa: E402


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runtime = load("clickhouse_runtime_test", SCRIPTS / "runtime.py")
launcher = load("clickhouse_launcher_test", SCRIPTS / "launcher.py")
archive = load("clickhouse_archive_test", SCRIPTS / "clickhouse_archive.py")
ADMIN_PASSWORD = "LabAdminPassword-2026"
READONLY_PASSWORD = "LabReadonlyPassword-2026"
CLUSTER_PASSWORD = "LabClusterPassword-2026"
SERVER_HOSTS = (
    "node2.ambari-cluster.local",
    "node3.ambari-cluster.local",
    "node4.ambari-cluster.local",
)
ZOOKEEPER_HOSTS = (
    "node1.ambari-cluster.local",
    "node2.ambari-cluster.local",
    "node3.ambari-cluster.local",
)
EXECUTION = "12345678-1234-4234-8234-123456789abc"


def property_content(name):
    root = ElementTree.parse(BASE / "configuration" / (name + ".xml")).getroot()
    return root.findtext("property/value")


def parameters(**overrides):
    config = overrides.pop("config_content", property_content("clickhouse-conf"))
    users = overrides.pop("users_content", property_content("clickhouse-users"))
    values = {
        "component": "server",
        "hostname": SERVER_HOSTS[0],
        "server_hosts": ",".join(SERVER_HOSTS),
        "zookeeper_hosts": ",".join(ZOOKEEPER_HOSTS),
        "zookeeper_port": "2181",
        "listen_host": "0.0.0.0",
        "tcp_port": "9100",
        "http_port": "8123",
        "interserver_http_port": "9009",
        "data_directory": "/var/lib/ambari-clickhouse",
        "log_directory": "/var/log/ambari-clickhouse",
        "max_server_memory_mb": "4096",
        "max_memory_usage_mb": "2048",
        "source_url": "",
        "clickhouse_admin_password": ADMIN_PASSWORD,
        "clickhouse_readonly_password": READONLY_PASSWORD,
        "clickhouse_cluster_password": CLUSTER_PASSWORD,
        "native_configs": {
            "schema_version": 1,
            "types": {
                "clickhouse-conf": {"content": config},
                "clickhouse-users": {"content": users},
            },
        },
    }
    values.update(overrides)
    return values


def rendered(**overrides):
    params = parameters(**overrides)
    values = cfg.settings(params)
    config_content, users_content, digest = cfg.render_configuration(values, params)
    return params, values, config_content, users_content, digest


def expected_digests(params, values):
    result = {}
    for host in values["server_hosts"]:
        host_values = dict(values)
        host_values["hostname"] = host
        result[host] = cfg.render_configuration(host_values, params)[2]
    return result


class ClickHouseMetadataTests(unittest.TestCase):
    def test_manifest_source_release_metadata_and_configuration(self):
        manifest = json.loads((PACK / "mpack.json").read_text())
        source = json.loads((PACK / "source.json").read_text())
        release = json.loads((ROOT / "release.json").read_text())["packs"]["clickhouse"]
        self.assertEqual(release, {"path": "mpacks/clickhouse", "version": "1.1.0.2"})
        self.assertEqual(manifest["name"], "clickhouse")
        self.assertEqual(manifest["version"], "1.1.0.2")
        self.assertEqual(manifest["artifacts"][0]["type"], "extension-definitions")
        self.assertEqual(source["service"], "CLICKHOUSE")
        self.assertEqual(source["component"], "CLICKHOUSE_SERVER")
        self.assertEqual(source["extension"], "CLICKHOUSE/1.0")
        self.assertEqual(source["topology"], "SHARDED_MULTI_SERVER")
        self.assertEqual(source["software_version"], cfg.VERSION)
        self.assertEqual(source["source"]["url"], cfg.UPSTREAM_SOURCE_URL)
        self.assertEqual(source["source"]["mirror_url"], cfg.MIRROR_SOURCE_URL)
        self.assertEqual(cfg.SOURCE_URL, cfg.MIRROR_SOURCE_URL)
        self.assertEqual(source["source"]["sha512"], cfg.SOURCE_SHA512)
        self.assertEqual(source["source"]["sha256"], cfg.SOURCE_SHA256)
        self.assertEqual(source["source"]["size_bytes"], cfg.ARCHIVE_SIZE)
        self.assertEqual(source["source"]["archive_prefix"], cfg.ARCHIVE_PREFIX)
        self.assertEqual(source["source"]["required_files"], ["usr/bin/clickhouse"])
        self.assertEqual(source["validation_status"], "IMPLEMENTED_PENDING_ACCEPTANCE")

        metadata = ElementTree.parse(BASE / "metainfo.xml").getroot()
        self.assertEqual(metadata.findtext("services/service/name"), "CLICKHOUSE")
        self.assertEqual(metadata.findtext("services/service/version"), cfg.VERSION)
        self.assertEqual(metadata.findtext(
            "services/service/components/component/name"), "CLICKHOUSE_SERVER")
        self.assertEqual(metadata.findtext(
            "services/service/components/component/cardinality"), "1+")
        self.assertEqual(metadata.findtext(
            "services/service/components/component/commandScript/script"), "scripts/server.py")
        self.assertEqual(metadata.findtext(
            "services/service/components/component/customCommands/customCommand/name"),
            "VERSION_CHECK")
        self.assertEqual(metadata.findtext("services/service/requiredServices/service"),
                         "ZOOKEEPER")
        dependencies = {
            item.text for item in metadata.findall(
                "services/service/configuration-dependencies/config-type")
        }
        self.assertEqual(dependencies, {"clickhouse-env", "clickhouse-conf", "clickhouse-users"})
        packages = {
            package.findtext("name") for package in metadata.findall(
                "services/service/osSpecifics/osSpecific/packages/package")
        }
        self.assertIn("python3-dbus", packages)
        extension = ElementTree.parse(PACK / "extensions/CLICKHOUSE/1.0/metainfo.xml").getroot()
        self.assertEqual(extension.findtext(
            "prerequisites/min-stack-versions/stack/name"), "BIGTOP")
        self.assertEqual(extension.findtext(
            "prerequisites/min-stack-versions/stack/version"), "3.3.0")
        order = json.loads((BASE / "role_command_order.json").read_text())["general_deps"]
        self.assertEqual(order["CLICKHOUSE_SERVER-START"], ["ZOOKEEPER_SERVER-START"])
        self.assertEqual(order["ZOOKEEPER_SERVER-STOP"], ["CLICKHOUSE_SERVER-STOP"])

        env = ElementTree.parse(BASE / "configuration/clickhouse-env.xml").getroot()
        properties = {item.findtext("name"): item for item in env.findall("property")}
        self.assertEqual(properties["tcp_port"].findtext("value"), "9100")
        self.assertEqual(properties["http_port"].findtext("value"), "8123")
        self.assertEqual(properties["zookeeper_port"].findtext("value"), "2181")
        self.assertEqual(properties["server_hosts"].findtext("value"), "")
        self.assertEqual(properties["zookeeper_hosts"].findtext("value"), "")
        self.assertEqual(properties["data_directory"].findtext("value"),
                         "/var/lib/ambari-clickhouse")
        for name in ("clickhouse_admin_password", "clickhouse_readonly_password",
                     "clickhouse_cluster_password"):
            self.assertEqual(properties[name].findtext("property-type"), "PASSWORD")
            self.assertFalse(properties[name].findtext("value"))
            self.assertEqual(properties[name].findtext(
                "value-attributes/empty-value-valid"), "false")
        for config_name in ("clickhouse-conf", "clickhouse-users"):
            configuration = ElementTree.parse(
                BASE / "configuration" / (config_name + ".xml")).getroot()
            content = configuration.findtext("property/value")
            self.assertIn("<clickhouse>", content)
            self.assertEqual(configuration.findtext(
                "property/value-attributes/type"), "content")

        theme = json.loads((BASE / "themes/theme.json").read_text())["configuration"]
        placed = {item["config"] for item in theme["placement"]["configs"]}
        self.assertIn("clickhouse-conf/content", placed)
        self.assertIn("clickhouse-users/content", placed)
        for property_name in properties:
            self.assertIn("clickhouse-env/" + property_name, placed)
        self.assertIn(
            {"config": "clickhouse-env/clickhouse_cluster_password",
             "widget": {"type": "password"}},
            theme["widgets"],
        )

    def test_shared_file_digests_match_the_repository(self):
        manifest = json.loads((PACK / "shared-files.json").read_text())
        self.assertEqual(manifest["schema_version"], 1)
        for item in manifest["files"]:
            with self.subTest(source=item["source"]):
                self.assertEqual(
                    hashlib.sha256((ROOT / item["source"]).read_bytes()).hexdigest(),
                    item["digest"],
                )


class ClickHouseConfigurationTests(unittest.TestCase):
    def test_settings_defaults_and_validation(self):
        values = cfg.settings(parameters())
        self.assertEqual(values["server_hosts"], SERVER_HOSTS)
        self.assertEqual(values["zookeeper_hosts"], ZOOKEEPER_HOSTS)
        self.assertEqual(values["zookeeper_port"], 2181)
        self.assertEqual(values["tcp_port"], 9100)
        self.assertEqual(values["http_port"], 8123)
        self.assertEqual(values["interserver_http_port"], 9009)
        self.assertEqual(values["listen_host"], "0.0.0.0")
        self.assertEqual(values["data_directory"], "/var/lib/ambari-clickhouse")
        self.assertEqual(values["max_server_memory_bytes"], 4096 * 1024 * 1024)
        self.assertEqual(values["source_url"], cfg.SOURCE_URL)
        changed = cfg.settings(parameters(tcp_port="9200", max_memory_usage_mb="1024"))
        self.assertEqual(changed["tcp_port"], 9200)
        self.assertEqual(changed["max_memory_usage_bytes"], 1024 * 1024 * 1024)
        self.assertEqual(
            cfg.settings(parameters(source_url="http://192.168.100.103:8081/mirror.tgz"))
            ["source_url"],
            "http://192.168.100.103:8081/mirror.tgz",
        )
        check_values = cfg.settings(parameters(component="check", hostname="node1.ambari-cluster.local"))
        self.assertEqual(check_values["server_hosts"], SERVER_HOSTS)

        rejected = [
            {"tcp_port": "0"}, {"tcp_port": "65536"}, {"http_port": "abc"},
            {"tcp_port": "8123"}, {"http_port": "9100"},
            {"listen_host": "bad host"}, {"data_directory": "/tmp/clickhouse"},
            {"data_directory": "/var/lib"}, {"log_directory": "/var/lib/logs"},
            {"max_server_memory_mb": "128"}, {"max_memory_usage_mb": "4096",
                                              "max_server_memory_mb": "2048"},
            {"source_url": "ftp://mirror.example.test/clickhouse.tgz"},
            {"source_url": "https://mirror.example.test/clickhouse.zip"},
            {"source_url": "https://user:pass@mirror.example.test/clickhouse.tgz"},
            {"source_url": "https://mirror.example.test/clickhouse.tgz?x=1"},
            {"server_hosts": ""}, {"server_hosts": "bad host"},
            {"server_hosts": "node2.ambari-cluster.local,node2.ambari-cluster.local"},
            {"zookeeper_hosts": ""}, {"zookeeper_port": "0"},
            {"hostname": "node1.ambari-cluster.local"},
            {"clickhouse_admin_password": ""},
            {"clickhouse_admin_password": "short"},
            {"clickhouse_admin_password": "admin"},
            {"clickhouse_admin_password": "line\nbreak password"},
            {"clickhouse_readonly_password": ADMIN_PASSWORD},
            {"clickhouse_cluster_password": ADMIN_PASSWORD},
            {"clickhouse_cluster_password": READONLY_PASSWORD},
            {"component": "unexpected"},
        ]
        for change in rejected:
            with self.subTest(change=change), self.assertRaises(Exception):
                cfg.settings(parameters(**change))

    def test_render_builds_multi_node_cluster_users_and_digest(self):
        params, values, config_content, users_content, digest = rendered()
        config = ElementTree.fromstring(config_content)
        users = ElementTree.fromstring(users_content)
        self.assertEqual(config.tag, "clickhouse")
        self.assertEqual(config.findtext("tcp_port"), "9100")
        self.assertEqual(config.findtext("http_port"), "8123")
        self.assertEqual(config.findtext("interserver_http_port"), "9009")
        self.assertEqual(config.findtext("interserver_http_host"), SERVER_HOSTS[0])
        self.assertEqual(config.findtext("path"), "/var/lib/ambari-clickhouse/data/")
        self.assertEqual(config.findtext("max_server_memory_usage"), str(4096 * 1024 * 1024))
        zookeeper_hosts = [
            node.findtext("host") for node in config.findall("zookeeper/node")
        ]
        self.assertEqual(sorted(zookeeper_hosts), sorted(ZOOKEEPER_HOSTS))
        self.assertTrue(all(node.findtext("port") == "2181"
                            for node in config.findall("zookeeper/node")))
        shards = config.findall("remote_servers/ck_cluster/shard")
        self.assertEqual(len(shards), 3)
        shard_hosts = []
        for shard in shards:
            self.assertEqual(shard.findtext("internal_replication"), "false")
            replica = shard.find("replica")
            shard_hosts.append(replica.findtext("host"))
            self.assertEqual(replica.findtext("port"), "9100")
            self.assertEqual(replica.findtext("user"), "cluster")
            self.assertEqual(replica.findtext("password"), CLUSTER_PASSWORD)
        self.assertEqual(sorted(shard_hosts), sorted(SERVER_HOSTS))
        self.assertEqual(config.findtext("distributed_ddl/path"), "/clickhouse/task_queue/ddl")
        self.assertEqual(config.findtext("macros/ambari_config_digest"), digest)
        self.assertRegex(digest, r"^[0-9a-f]{64}$")
        self.assertIn("{{", property_content("clickhouse-conf"))
        self.assertIn("{{", property_content("clickhouse-users"))
        self.assertNotIn(ADMIN_PASSWORD, config_content)
        self.assertNotIn(READONLY_PASSWORD, config_content)
        self.assertNotIn(ADMIN_PASSWORD, users_content)
        self.assertNotIn(READONLY_PASSWORD, users_content)
        self.assertNotIn(CLUSTER_PASSWORD, users_content)
        self.assertEqual(
            users.findtext("users/admin/password_sha256_hex"),
            hashlib.sha256(ADMIN_PASSWORD.encode("utf-8")).hexdigest(),
        )
        self.assertEqual(
            users.findtext("users/ck/password_sha256_hex"),
            hashlib.sha256(READONLY_PASSWORD.encode("utf-8")).hexdigest(),
        )
        self.assertEqual(
            users.findtext("users/cluster/password_sha256_hex"),
            hashlib.sha256(CLUSTER_PASSWORD.encode("utf-8")).hexdigest(),
        )
        self.assertEqual(users.findtext("profiles/readonly/readonly"), "1")
        self.assertEqual(users.findtext("users/admin/profile"), "default")
        self.assertEqual(users.findtext("users/cluster/profile"), "default")
        self.assertIsNone(users.find("users/default"))

    def test_digest_changes_with_topology_password_and_content(self):
        params, values, _, _, digest = rendered()
        other_values = dict(values)
        other_values["hostname"] = SERVER_HOSTS[2]
        self.assertNotEqual(
            digest, cfg.render_configuration(other_values, params)[2]
        )
        _, _, _, _, changed_password = rendered(clickhouse_admin_password="DifferentAdmin-2026")
        self.assertNotEqual(digest, changed_password)
        changed_content = property_content("clickhouse-conf").replace(
            "<max_connections>4096</max_connections>",
            "<max_connections>4095</max_connections>",
        )
        self.assertNotEqual(digest, rendered(config_content=changed_content)[4])

    def test_render_escapes_cluster_password_and_rejects_bad_content(self):
        special = "Cluster&Pass<2026"
        _, _, config_content, _, _ = rendered(clickhouse_cluster_password=special)
        self.assertIn("Cluster&amp;Pass&lt;2026", config_content)
        self.assertEqual(ElementTree.fromstring(config_content).findtext(
            "remote_servers/ck_cluster/shard/replica/password"), special)
        params = parameters()
        config = params["native_configs"]["types"]["clickhouse-conf"]["content"]
        users = params["native_configs"]["types"]["clickhouse-users"]["content"]
        with self.assertRaises(Exception):
            cfg.render_configuration(cfg.settings(parameters(
                config_content=config.replace("{{users_config}}", "{{unknown_value}}")
            )), parameters(
                config_content=config.replace("{{users_config}}", "{{unknown_value}}")
            ))
        with self.assertRaises(Exception):
            cfg.render_configuration(cfg.settings(parameters(
                users_content=users.replace("{{max_memory_usage}}", "1024")
            )), parameters(users_content=users.replace("{{max_memory_usage}}", "1024")))
        with self.assertRaises(Exception):
            cfg.render_configuration(cfg.settings(parameters(
                config_content=config + "</clickhouse>"
            )), parameters(config_content=config + "</clickhouse>"))

    def test_config_validator_rejects_managed_mismatches(self):
        _, values, config_content, _, digest = rendered()
        cases = [
            config_content.replace("<tcp_port>9100</tcp_port>", "<tcp_port>9000</tcp_port>"),
            config_content.replace("/var/lib/ambari-clickhouse/data/", "/etc/clickhouse/data/"),
            config_content.replace(
                "<max_server_memory_usage>4294967296</max_server_memory_usage>",
                "<max_server_memory_usage>1</max_server_memory_usage>"),
            config_content.replace("<path>users.xml</path>", "<path>/tmp/users.xml</path>"),
            config_content.replace(
                "<interserver_http_host>node2.ambari-cluster.local</interserver_http_host>",
                "<interserver_http_host>node1.ambari-cluster.local</interserver_http_host>"),
            config_content.replace(
                '<node index="1"><host>node1.ambari-cluster.local</host><port>2181</port></node>',
                '<node index="1"><host>node4.ambari-cluster.local</host><port>2181</port></node>'),
            config_content.replace(
                "<host>node2.ambari-cluster.local</host><port>9100</port><user>cluster</user>",
                "<host>node1.ambari-cluster.local</host><port>9100</port><user>cluster</user>"),
            config_content.replace("<internal_replication>false</internal_replication>",
                                   "<internal_replication>true</internal_replication>"),
            config_content.replace("<user>cluster</user>", "<user>admin</user>"),
            config_content.replace(CLUSTER_PASSWORD, "WrongClusterPassword-2026"),
            config_content.replace("<path>/clickhouse/task_queue/ddl</path>",
                                   "<path>/wrong/ddl</path>"),
            config_content.replace(
                "<ambari_config_digest>" + digest + "</ambari_config_digest>",
                "<ambari_config_digest>" + "0" * 64 + "</ambari_config_digest>"),
            config_content.replace("<clickhouse>", "<yandex>", 1).replace(
                "</clickhouse>", "</yandex>", 1),
        ]
        for content in cases:
            with self.subTest(content=content[:80]), self.assertRaises(Exception):
                cfg.validate_config(content, values, digest)

    def test_users_validator_rejects_weak_forms_and_managed_mismatch(self):
        _, values, _, users_content, digest = rendered()
        admin_hash = hashlib.sha256(ADMIN_PASSWORD.encode("utf-8")).hexdigest()
        cluster_hash = hashlib.sha256(CLUSTER_PASSWORD.encode("utf-8")).hexdigest()
        cases = [
            users_content.replace(
                "<password_sha256_hex>" + admin_hash + "</password_sha256_hex>",
                "<password>plaintext</password>"),
            users_content.replace(
                "<password_sha256_hex>" + admin_hash + "</password_sha256_hex>",
                "<no_password/>"),
            users_content.replace(
                "<password_sha256_hex>" + cluster_hash + "</password_sha256_hex>",
                "<password_sha256_hex>" + "0" * 64 + "</password_sha256_hex>"),
            users_content.replace(
                """            <networks>
                <ip>127.0.0.1/32</ip>
                <ip>::1/128</ip>
            </networks>
""", ""),
            users_content.replace("<readonly>1</readonly>", "<readonly>0</readonly>"),
            users_content.replace(
                "<profile>default</profile>\n            <quota>default</quota>\n        </cluster>",
                "<profile>readonly</profile>\n            <quota>default</quota>\n        </cluster>"),
            users_content.replace(
                """        <cluster>
            <password_sha256_hex>""" + cluster_hash + """</password_sha256_hex>
            <networks>
                <ip>0.0.0.0/0</ip>
                <ip>::/0</ip>
            </networks>
            <profile>default</profile>
            <quota>default</quota>
        </cluster>
""", ""),
        ]
        for content in cases:
            with self.subTest(content=content[:80]), self.assertRaises(Exception):
                cfg.validate_users(content, values)


class ClickHouseRuntimeTests(unittest.TestCase):
    def test_runtime_document_has_managed_command_and_no_secret(self):
        _, values, config_content, users_content, digest = rendered()
        document = runtime.runtime_document(values, config_content, users_content, digest)
        encoded = json.dumps(document, sort_keys=True)
        self.assertEqual(document["service"], "clickhouse")
        self.assertEqual(document["version"], cfg.VERSION)
        self.assertEqual(document["command"][0], str(cfg.BINARY))
        self.assertEqual(document["command"][1], "server")
        self.assertEqual(document["command"][2], "--config-file=" + str(cfg.CONFIG))
        self.assertEqual(document["config_sha256"],
                         hashlib.sha256(config_content.encode("utf-8")).hexdigest())
        self.assertEqual(document["users_sha256"],
                         hashlib.sha256(users_content.encode("utf-8")).hexdigest())
        self.assertEqual(document["configuration_sha256"], digest)
        for secret in (ADMIN_PASSWORD, READONLY_PASSWORD, CLUSTER_PASSWORD):
            self.assertNotIn(secret, encoded)

    def test_configuration_marker_detects_stale_runtime_config_or_users(self):
        _, values, config_content, users_content, digest = rendered()
        document = runtime.runtime_document(values, config_content, users_content, digest)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime_file = root / "runtime.json"
            config_file = root / "config.xml"
            users_file = root / "users.xml"
            marker = root / "started.json"
            config_file.write_text(config_content)
            users_file.write_text(users_content)
            runtime_file.write_text(json.dumps(document, sort_keys=True))
            marker.write_text(json.dumps({
                "schema_version": 1,
                "runtime_sha256": hashlib.sha256(runtime_file.read_bytes()).hexdigest(),
            }))
            with patch.object(runtime, "RUNTIME", runtime_file), \
                    patch.object(runtime, "CONFIG", config_file), \
                    patch.object(runtime, "USERS", users_file), \
                    patch.object(runtime, "MARKER", marker):
                self.assertTrue(runtime.configuration_applied())
                config_file.write_text(config_content + "<!-- changed -->\n")
                self.assertFalse(runtime.configuration_applied())
                config_file.write_text(config_content)
                users_file.write_text(users_content + "<!-- changed -->\n")
                self.assertFalse(runtime.configuration_applied())
                users_file.write_text(users_content)
                runtime_file.write_text(json.dumps(dict(document, config_sha256="0" * 64)))
                self.assertFalse(runtime.configuration_applied())

    def test_check_local_detects_saved_but_unapplied_configuration(self):
        params, values, config_content, users_content, digest = rendered()
        document = runtime.runtime_document(values, config_content, users_content, digest)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime_file = root / "runtime.json"
            config_file = root / "config.xml"
            users_file = root / "users.xml"
            marker = root / "started.json"
            config_file.write_text(config_content)
            users_file.write_text(users_content)
            runtime_file.write_text(json.dumps(document, sort_keys=True))
            marker.write_text(json.dumps({
                "schema_version": 1,
                "runtime_sha256": hashlib.sha256(runtime_file.read_bytes()).hexdigest(),
            }))
            with patch.object(runtime, "RUNTIME", runtime_file), \
                    patch.object(runtime, "CONFIG", config_file), \
                    patch.object(runtime, "USERS", users_file), \
                    patch.object(runtime, "MARKER", marker), \
                    patch.object(runtime, "installed_identity", return_value={}), \
                    patch.object(runtime, "unit_observation",
                                 return_value={"active_state": "active"}):
                self.assertEqual(runtime.check_local(values, params), {})
                saved = parameters(clickhouse_readonly_password="NewReadonlyPassword-2026")
                saved_values = cfg.settings(saved)
                with self.assertRaises(RuntimeError) as raised:
                    runtime.check_local(saved_values, saved)
        self.assertIn("has not been applied", str(raised.exception))

    def test_macro_digest_reads_the_substitution_column(self):
        values = cfg.settings(parameters())
        digest = "a" * 64
        with patch.object(runtime, "query", return_value=(200, (digest + "\n").encode())) as query:
            self.assertEqual(runtime.macro_digest("node2.ambari-cluster.local", 8123, values), digest)
        self.assertIn("SELECT substitution FROM system.macros", query.call_args[0][2])

    def test_start_is_idempotent_and_restarts_a_stale_active_unit(self):
        values = cfg.settings(parameters())
        active = {"active_state": "active", "unit": cfg.UNIT}
        inactive = {"active_state": "inactive", "unit": cfg.UNIT}
        started = {"active_state": "active", "unit": cfg.UNIT}
        with patch.object(runtime, "unit_observation", return_value=active) as observed, \
                patch.object(runtime, "configuration_applied", return_value=True), \
                patch.object(runtime, "assert_running",
                             return_value=(cfg.VERSION, cfg.READONLY_USER, 4096 * 1024 * 1024)), \
                patch.object(runtime, "port_available", return_value=True):
            result = runtime.start_service(values)
        self.assertTrue(result["health"])
        self.assertTrue(result["configuration_applied"])
        observed.assert_called_once_with(cfg.UNIT, None)
        with patch.object(runtime, "unit_observation",
                          side_effect=[active, inactive, started]) as observed, \
                patch.object(runtime, "configuration_applied", side_effect=[False, True]), \
                patch.object(runtime, "port_available", return_value=True), \
                patch.object(runtime, "wait_ready",
                             return_value=(cfg.VERSION, cfg.READONLY_USER,
                                           4096 * 1024 * 1024)):
            runtime.start_service(values)
        self.assertEqual([item.args for item in observed.call_args_list],
                         [(cfg.UNIT, None), (cfg.UNIT, "stop"), (cfg.UNIT, "start")])
        with patch.object(runtime, "unit_observation", return_value=inactive), \
                patch.object(runtime, "port_available", return_value=False):
            with self.assertRaises(RuntimeError):
                runtime.start_service(values)

    def test_service_check_covers_every_assigned_host(self):
        params, values, _, _, _ = rendered(component="check", hostname=SERVER_HOSTS[0])
        digests = expected_digests(params, values)
        with patch.object(cfg, "render_configuration",
                          side_effect=lambda v, p: ("c", "u", digests[v["hostname"]])), \
                patch.object(runtime, "check_local") as local, \
                patch.object(runtime, "assert_running",
                             return_value=(cfg.VERSION, cfg.READONLY_USER,
                                           4096 * 1024 * 1024)) as asserted, \
                patch.object(runtime, "macro_digest",
                             side_effect=lambda host, port, v: digests[host]) as macro, \
                patch.object(runtime, "cluster_members", return_value=3) as members, \
                patch.object(runtime, "distributed_count", return_value=3) as count:
            observed = runtime.service_check(values, params)
        local.assert_called_once()
        self.assertEqual([call.args[0] for call in asserted.call_args_list], list(SERVER_HOSTS))
        self.assertEqual([call.args[0] for call in macro.call_args_list], list(SERVER_HOSTS))
        self.assertEqual([call.args[0] for call in members.call_args_list], list(SERVER_HOSTS))
        self.assertEqual([call.args[0] for call in count.call_args_list], list(SERVER_HOSTS))
        self.assertTrue(observed["configuration_applied"])
        self.assertTrue(observed["local_verification"])
        self.assertEqual(len(observed["nodes"]), 3)

        remote_params, remote_values, _, _, _ = rendered(
            component="check", hostname="node1.ambari-cluster.local"
        )
        with patch.object(cfg, "render_configuration",
                          side_effect=lambda v, p: ("c", "u", digests[v["hostname"]])), \
                patch.object(runtime, "check_local") as local, \
                patch.object(runtime, "assert_running",
                             return_value=(cfg.VERSION, cfg.READONLY_USER,
                                           4096 * 1024 * 1024)), \
                patch.object(runtime, "macro_digest",
                             side_effect=lambda host, port, v: digests[host]), \
                patch.object(runtime, "cluster_members", return_value=3), \
                patch.object(runtime, "distributed_count", return_value=3):
            observed = runtime.service_check(remote_values, remote_params)
        local.assert_not_called()
        self.assertFalse(observed["local_verification"])
        self.assertTrue(observed["configuration_applied"])

    def test_service_check_rejects_a_stale_macro(self):
        params, values, _, _, _ = rendered(component="check", hostname=SERVER_HOSTS[0])
        with patch.object(runtime, "check_local"), \
                patch.object(cfg, "render_configuration",
                             return_value=("c", "u", "expected")), \
                patch.object(runtime, "assert_running",
                             return_value=(cfg.VERSION, cfg.READONLY_USER, 1)), \
                patch.object(runtime, "macro_digest", return_value="stale"), \
                patch.object(runtime, "cluster_members", return_value=3), \
                patch.object(runtime, "distributed_count", return_value=3):
            with self.assertRaises(RuntimeError) as raised:
                runtime.service_check(values, params)
        self.assertIn("has not applied", str(raised.exception))

    def test_cluster_members_and_distributed_count_queries(self):
        values = cfg.settings(parameters())
        rows = "\n".join(
            "%s\t9100\t%d\t1" % (host, index)
            for index, host in enumerate(values["server_hosts"], 1)
        ) + "\n"
        with patch.object(runtime, "query", return_value=(200, rows.encode())):
            self.assertEqual(runtime.cluster_members(SERVER_HOSTS[0], 8123, values), 3)
        with patch.object(runtime, "query", return_value=(200, b"3\n")):
            self.assertEqual(runtime.distributed_count(SERVER_HOSTS[0], 8123, values), 3)
        with patch.object(runtime, "query", return_value=(
                200, b"node2.ambari-cluster.local\t9100\t1\t1\n")):
            with self.assertRaises(RuntimeError):
                runtime.cluster_members(SERVER_HOSTS[0], 8123, values)
        with patch.object(runtime, "query", return_value=(200, b"2\n")):
            with self.assertRaises(RuntimeError):
                runtime.distributed_count(SERVER_HOSTS[0], 8123, values)

    def test_identity_and_server_setting_queries(self):
        values = cfg.settings(parameters())
        with patch.object(runtime, "query",
                          return_value=(200, b"26.8.66.20\tck\n")):
            self.assertEqual(runtime.health("node1", 8123, values),
                             (cfg.VERSION, cfg.READONLY_USER))
        with patch.object(runtime, "query",
                          return_value=(200, b"26.8.66.19\tck\n")):
            with self.assertRaises(RuntimeError):
                runtime.health("node1", 8123, values)
        with patch.object(runtime, "query",
                          return_value=(200, b"26.8.66.20\tother\n")):
            with self.assertRaises(RuntimeError):
                runtime.health("node1", 8123, values)
        with patch.object(runtime, "query", return_value=(200, b"4294967296\n")):
            self.assertEqual(runtime.server_max_memory("node1", 8123, values),
                             4096 * 1024 * 1024)
        with patch.object(runtime, "query", return_value=(200, b"1\n")):
            with self.assertRaises(RuntimeError):
                runtime.server_max_memory("node1", 8123, values)
        with patch.object(runtime, "query", return_value=(200, b"abc\n")):
            with self.assertRaises(RuntimeError):
                runtime.macro_digest("node1", 8123, values)

    def test_query_authentication_error_never_echoes_the_password(self):
        values = cfg.settings(parameters())
        opener = SimpleNamespace()
        opener.open = lambda *args, **kwargs: (_ for _ in ()).throw(urllib.error.HTTPError(
            "http://node1:8123/", 401, "Unauthorized", {}, io.BytesIO(b"authentication failed")
        ))
        with patch.object(runtime.urllib.request, "build_opener", return_value=opener):
            with self.assertRaises(runtime.AuthenticationError) as raised:
                runtime.query("node1", 8123, "SELECT 1", values)
        self.assertNotIn(READONLY_PASSWORD, str(raised.exception))
        self.assertIn("node1", str(raised.exception))

    def test_ensure_owned_directory_refuses_unmarked_nonempty_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "data"
            root.mkdir()
            (root / "foreign").write_text("keep")
            account = SimpleNamespace(pw_uid=os.getuid(), pw_gid=os.getgid())
            writes = {}

            def write_marker(path, content, user, mode):
                writes[str(path)] = content
                Path(path).write_text(content)

            with patch.object(runtime.pwd, "getpwnam", return_value=account), \
                    patch.object(runtime.os, "chown"), patch.object(runtime.os, "chmod"), \
                    patch.object(runtime, "no_links"), \
                    patch.object(runtime, "owned_file", side_effect=write_marker):
                with self.assertRaises(RuntimeError):
                    runtime.ensure_owned_directory(root, 0o750)
                empty = Path(directory) / "empty"
                empty.mkdir()
                runtime.ensure_owned_directory(empty, 0o750)
                marker = empty / cfg.OWNERSHIP_MARKER
                self.assertTrue(marker.exists())
                self.assertEqual(json.loads(marker.read_text())["service"], "clickhouse")
                runtime.ensure_owned_directory(empty, 0o750)

    def test_archive_download_accepts_http_mirror_and_verifies_digest(self):
        payload = b"clickhouse-archive-test"
        expected = hashlib.sha512(payload).hexdigest()

        class StreamResponse:
            def __init__(self):
                self.offset = 0

            def geturl(self):
                return "http://192.168.100.103:8081/repository/raw/ambari-env/test.tgz"

            def read(self, size=-1):
                if size is None or size < 0:
                    return payload[self.offset:]
                block = payload[self.offset:self.offset + size]
                self.offset += len(block)
                return block

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        class Opener:
            def open(self, request, timeout=60):
                return StreamResponse()

        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "archive.tgz"
            with patch.object(archive.urllib.request, "build_opener", return_value=Opener()):
                count = archive.download(
                    "http://192.168.100.103:8081/repository/raw/ambari-env/test.tgz",
                    target, expected, maximum=1024,
                )
            self.assertEqual(count, len(payload))
            self.assertEqual(target.read_bytes(), payload)
            with patch.object(archive.urllib.request, "build_opener", return_value=Opener()):
                with self.assertRaises(ValueError):
                    archive.download(
                        "http://192.168.100.103:8081/repository/raw/ambari-env/test.tgz",
                        Path(directory) / "bad.tgz", "1" * 128, maximum=1024,
                    )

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

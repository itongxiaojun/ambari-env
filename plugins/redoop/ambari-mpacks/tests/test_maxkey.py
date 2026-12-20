"""
Licensed to the Apache Software Foundation (ASF) under one
or more contributor license agreements.  See the NOTICE file
distributed with this work for additional information
regarding copyright ownership.  The ASF licenses this file
to you under the Apache License, Version 2.0 (the
"License"); you may not use this file except in compliance
with the License.  You may obtain a copy of the License at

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
import stat
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "mpacks/maxkey"
BASE = PACK / "extensions/MAXKEY/1.0/services/MAXKEY"
SCRIPTS = BASE / "package/scripts"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))
import maxkey_config as cfg  # noqa: E402


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runtime = load("maxkey_runtime_test", SCRIPTS / "runtime.py")
archive = load("maxkey_archive_test", SCRIPTS / "maxkey_archive.py")


SERVER_HOST = "node1.ambari-cluster.local"
SECOND_HOST = "node3.ambari-cluster.local"
SERVER_HOSTS = (SERVER_HOST, SECOND_HOST)
OCEANBASE_HOSTS = (
    "node2.ambari-cluster.local",
    "node3.ambari-cluster.local",
    "node4.ambari-cluster.local",
)
DATABASE_PASSWORD = "OceanBaseDb-2026!Lab"
ADMIN_PASSWORD = "MaxKeyAdmin-2026!Lab"
JDK = {
    "java_home": "/usr/lib/jvm/java-21-openjdk-21.0.9.0.10-1.el8.x86_64",
    "version": "21.0.9",
    "java_binary": "/usr/lib/jvm/java-21-openjdk-21.0.9.0.10-1.el8.x86_64/bin/java",
}
JWT_SECRET = ("jwt_secret_" + "a" * 128)[:128]
JWT_REFRESH_SECRET = ("jwt_refresh_" + "b" * 128)[:128]
SECRETS = {
    "jwt_secret": JWT_SECRET,
    "jwt_refresh_secret": JWT_REFRESH_SECRET,
}


def property_content(name):
    root = ElementTree.parse(str(BASE / "configuration" / (name + ".xml"))).getroot()
    return root.findtext("property/value")


def parameters(**overrides):
    params = {
        "component": "server",
        "hostname": SERVER_HOST,
        "maxkey_hosts": ",".join(SERVER_HOSTS),
        "oceanbase_hosts": ",".join(OCEANBASE_HOSTS),
        "gateway_port": "9527",
        "sign_port": "19527",
        "mgt_port": "19526",
        "data_directory": "/var/lib/ambari-maxkey",
        "log_directory": "/var/log/ambari-maxkey",
        "database_host": "",
        "database_port": "2881",
        "database_name": "maxkey",
        "database_user": "maxkey",
        "database_password": DATABASE_PASSWORD,
        "admin_password": ADMIN_PASSWORD,
        "jwt_secret": JWT_SECRET,
        "jwt_refresh_secret": JWT_REFRESH_SECRET,
        "external_url": "",
        "java_home": "",
        "jvm_min_mb": "512",
        "jvm_max_mb": "2048",
        "maxkey_source_url": "",
        "sql_source_url": "",
        "native_configs": {
            "schema_version": 1,
            "types": {
                "maxkey-config": {"content": property_content("maxkey-config")},
                "maxkey-mgt-config": {"content": property_content("maxkey-mgt-config")},
                "maxkey-gateway-config": {"content": property_content("maxkey-gateway-config")},
            },
        },
    }
    params.update(overrides)
    return params


def render(**overrides):
    params = parameters(**overrides)
    values = cfg.settings(params)
    files, digest = cfg.render_configuration(values, params, JDK)
    return params, values, files, digest


class MetadataTests(unittest.TestCase):
    def test_manifest_source_release_and_shared_hashes(self):
        manifest = json.loads((PACK / "mpack.json").read_text())
        source = json.loads((PACK / "source.json").read_text())
        release = json.loads((ROOT / "release.json").read_text())["packs"]["maxkey"]
        self.assertEqual(manifest["name"], "maxkey")
        self.assertEqual(manifest["version"], "1.1.0.2")
        self.assertEqual(manifest["type"], "full-release")
        self.assertEqual(manifest["artifacts"][0]["type"], "extension-definitions")
        self.assertEqual(release, {"path": "mpacks/maxkey", "version": "1.1.0.2"})
        self.assertIn("external OceanBase", manifest["description"])
        self.assertEqual(source["service"], "MAXKEY")
        self.assertEqual(source["component"], "MAXKEY_SERVER")
        self.assertEqual(source["extension"], "MAXKEY/1.0")
        self.assertEqual(source["service_definition_version"], "1.0")
        self.assertEqual(source["software_version"], cfg.VERSION)
        self.assertEqual(source["source"]["url"], cfg.PROGRAM_ARCHIVE_URL)
        self.assertEqual(source["source"]["sha256"], cfg.PROGRAM_ARCHIVE_SHA256)
        self.assertEqual(source["source"]["sha512"], cfg.PROGRAM_ARCHIVE_SHA512)
        self.assertEqual(source["source"]["size_bytes"], cfg.PROGRAM_ARCHIVE_SIZE)
        self.assertEqual(source["source"]["archive_prefix"], cfg.PROGRAM_ARCHIVE_PREFIX)
        self.assertEqual(source["source"]["format"], "tar.gz")
        self.assertEqual(source["source"]["required_files"], list(cfg.APP_REQUIRED_FILES))
        self.assertTrue(source["source"]["sql_separate"])
        upstream = source["source"]["upstream_archive"]
        self.assertEqual(upstream["url"], cfg.UPSTREAM_RELEASE_URL)
        self.assertEqual(upstream["sha256"], cfg.UPSTREAM_RELEASE_SHA256)
        self.assertEqual(upstream["sha512"], cfg.UPSTREAM_RELEASE_SHA512)
        self.assertEqual(upstream["size_bytes"], cfg.UPSTREAM_RELEASE_SIZE)
        self.assertEqual(upstream["archive_prefix"], cfg.UPSTREAM_RELEASE_PREFIX)
        self.assertEqual(source["sql"]["url"], cfg.SQL_SOURCE_URL)
        self.assertEqual(source["sql"]["original_url"],
                         "https://raw.githubusercontent.com/dromara/MaxKey/4.2.0/sql/v4.2.0/maxkey.sql")
        self.assertEqual(source["sql"]["sha256"], cfg.SQL_SHA256)
        self.assertEqual(source["sql"]["sha512"], cfg.SQL_SHA512)
        self.assertEqual(source["sql"]["size_bytes"], cfg.SQL_SIZE)
        self.assertEqual(source["database"]["required_service"], "OCEANBASE")
        self.assertFalse(source["database"]["install_server"])
        self.assertFalse(source["database"]["create_tenant_or_user"])
        self.assertEqual(source["database"]["schema_readiness_table"], "ambari_maxkey_meta")
        self.assertEqual(source["topology"], "MULTI_SERVER")
        self.assertEqual(source["validation_status"], "IMPLEMENTED_PENDING_ACCEPTANCE")

        for item in json.loads((PACK / "shared-files.json").read_text())["files"]:
            latest = hashlib.sha256((ROOT / item["source"]).read_bytes()).hexdigest()
            self.assertEqual(latest, item["digest"])
            self.assertEqual(item["target"].split("/")[-1], Path(item["source"]).name)
            self.assertTrue(item["target"].startswith(
                "extensions/MAXKEY/1.0/services/MAXKEY/package/scripts/"))
            self.assertFalse((PACK / item["target"]).exists(),
                             "shared inputs must be injected from shared/ rather than duplicated in the source package")

    def test_service_metainfo_external_oceanbase_dependency(self):
        root = ElementTree.parse(str(BASE / "metainfo.xml")).getroot()
        self.assertEqual(root.findtext("services/service/name"), "MAXKEY")
        self.assertEqual(root.findtext("services/service/version"), cfg.VERSION)
        component = root.find("services/service/components/component")
        self.assertEqual(component.findtext("name"), "MAXKEY_SERVER")
        self.assertEqual(component.findtext("cardinality"), "1+")
        self.assertEqual(component.findtext("commandScript/script"), "scripts/server.py")
        self.assertEqual(component.findtext("customCommands/customCommand/name"),
                         "VERSION_CHECK")
        self.assertEqual(root.findtext("services/service/requiredServices/service"),
                         "OCEANBASE")
        packages = [
            item.text for item in root.findall(
                "services/service/osSpecifics/osSpecific/packages/package/name")
        ]
        self.assertIn("java-21-openjdk-headless", packages)
        self.assertIn("nginx", packages)
        self.assertIn("mariadb", packages)
        self.assertIn("python3-PyMySQL", packages)
        self.assertIn("shadow-utils", packages)
        self.assertNotIn("mysql-server", packages)
        self.assertEqual(
            {item.text for item in root.findall(
                "services/service/configuration-dependencies/config-type")},
            {"maxkey-env", "maxkey-config", "maxkey-mgt-config", "maxkey-gateway-config"},
        )

    def test_environment_properties_and_theme(self):
        root = ElementTree.parse(str(BASE / "configuration/maxkey-env.xml")).getroot()
        properties = root.findall("property")
        names = [item.findtext("name") for item in properties]
        self.assertEqual(names, [
            "maxkey_hosts", "gateway_port", "sign_port", "mgt_port",
            "data_directory", "log_directory", "database_host", "database_port",
            "database_name", "database_user", "database_password", "admin_password",
            "jwt_secret", "jwt_refresh_secret", "external_url", "java_home",
            "jvm_min_mb", "jvm_max_mb",
            "maxkey_source_url", "sql_source_url",
        ])
        self.assertNotIn("mysql_port", names)
        self.assertNotIn("mysql_source_url", names)
        password_names = {
            item.findtext("name") for item in properties
            if item.findtext("property-type") == "PASSWORD"
        }
        self.assertEqual(password_names, {
            "database_password", "admin_password", "jwt_secret", "jwt_refresh_secret",
        })
        for item in properties:
            self.assertEqual(len(item.findall("property-type")), 1 if item.findtext("name") in password_names else 0)
        self.assertEqual(root.findtext("property[name='database_port']/value"), "2881")
        self.assertEqual(root.findtext("property[name='database_name']/value"), "maxkey")
        self.assertEqual(root.findtext("property[name='sql_source_url']/value"),
                         cfg.SQL_SOURCE_URL)
        self.assertEqual(root.findtext("property[name='maxkey_source_url']/value"),
                         cfg.PROGRAM_ARCHIVE_URL)
        theme = json.loads((BASE / "themes/theme.json").read_text())
        configured = {item["config"] for item in theme["configuration"]["placement"]["configs"]}
        for name in names:
            self.assertIn("maxkey-env/" + name, configured)
        self.assertNotIn("maxkey-env/mysql_port", configured)
        widgets = {item["config"]: item["widget"]["type"] for item in theme["configuration"]["widgets"]}
        self.assertEqual(widgets["maxkey-env/database_password"], "password")
        self.assertEqual(widgets["maxkey-env/admin_password"], "password")
        self.assertEqual(widgets["maxkey-env/jwt_secret"], "password")
        self.assertEqual(widgets["maxkey-env/jwt_refresh_secret"], "password")
        self.assertEqual(widgets["maxkey-env/database_host"], "text-field")

    def test_configuration_templates_parse(self):
        for name in ("maxkey-config", "maxkey-mgt-config", "maxkey-gateway-config"):
            root = ElementTree.parse(str(BASE / "configuration" / (name + ".xml"))).getroot()
            self.assertTrue(root.findtext("property/value"))


class SettingsTests(unittest.TestCase):
    def test_default_database_host_from_oceanbase_topology(self):
        values = cfg.settings(parameters())
        self.assertEqual(values["oceanbase_hosts"], ",".join(sorted(OCEANBASE_HOSTS)))
        self.assertEqual(values["database_host"], "node2.ambari-cluster.local")
        self.assertEqual(values["database_port"], 2881)
        self.assertEqual(values["database_user"], "maxkey")
        self.assertEqual(
            values["datasource_url"],
            "jdbc:mysql://node2.ambari-cluster.local:2881/maxkey"
            "?allowPublicKeyRetrieval=true&useSSL=false&autoReconnect=true"
            "&characterEncoding=UTF-8&serverTimezone=GMT%2B8",
        )
        self.assertEqual(values["maxkey_hosts"],
                         "node1.ambari-cluster.local,node3.ambari-cluster.local")
        self.assertEqual(values["bootstrap_host"], SERVER_HOST)
        self.assertEqual(cfg.assigned_hosts(values), [SERVER_HOST, SECOND_HOST])
        self.assertEqual(values["gateway_url"], "http://node1.ambari-cluster.local:9527")
        self.assertEqual(values["source_url"], cfg.PROGRAM_ARCHIVE_URL)
        self.assertEqual(values["sql_source_url"], cfg.SQL_SOURCE_URL)

    def test_explicit_database_host_wins_and_no_topology_is_allowed(self):
        values = cfg.settings(parameters(
            database_host="ob-proxy.example.org", database_port="2882",
            oceanbase_hosts="",
        ))
        self.assertEqual(values["database_host"], "ob-proxy.example.org")
        self.assertEqual(values["database_port"], 2882)
        self.assertIn("jdbc:mysql://ob-proxy.example.org:2882/maxkey?", values["datasource_url"])

    def test_missing_database_host_and_oceanbase_topology_fails(self):
        with self.assertRaisesRegex(cfg.ConfigurationError, "oceanbase_server_hosts"):
            cfg.settings(parameters(database_host="", oceanbase_hosts=""))

    def test_ports_must_be_distinct_and_database_port_valid(self):
        with self.assertRaisesRegex(cfg.ConfigurationError, "distinct"):
            cfg.settings(parameters(gateway_port="19527"))
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(parameters(database_port="0"))
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(parameters(database_port="not-a-port"))

    def test_database_name_user_and_password_policy(self):
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(parameters(database_name="mysql"))
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(parameters(database_name="1maxkey"))
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(parameters(database_user="bad user"))
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(parameters(database_user="'bad"))
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(parameters(database_password="short"))
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(parameters(admin_password=DATABASE_PASSWORD))
        values = cfg.settings(parameters(database_user="maxkey@tenant#cluster"))
        self.assertEqual(values["database_user"], "maxkey@tenant#cluster")

    def test_managed_paths_jvm_and_external_url(self):
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(parameters(data_directory="/var/lib/../root"))
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(parameters(data_directory="/var/log/ambari-maxkey", log_directory="/var/log/ambari-maxkey"))
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(parameters(jvm_min_mb="2048", jvm_max_mb="512"))
        values = cfg.settings(parameters(external_url="https://sso.example.org:8443"))
        self.assertEqual(values["gateway_url"], "https://sso.example.org:8443")
        self.assertEqual(values["server_host"], "sso.example.org")

    def test_source_urls_are_honoured_and_suffix_checked(self):
        values = cfg.settings(parameters(
            maxkey_source_url="https://mirror.example.org/maxkey-4.2.0-linux-x64.tar.gz",
            sql_source_url="https://mirror.example.org/maxkey.sql",
        ))
        self.assertEqual(values["source_url"],
                         "https://mirror.example.org/maxkey-4.2.0-linux-x64.tar.gz")
        self.assertEqual(values["sql_source_url"], "https://mirror.example.org/maxkey.sql")
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(parameters(maxkey_source_url="https://mirror.example.org/MaxKey-v4.2.0.zip"))
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(parameters(sql_source_url="https://mirror.example.org/maxkey.txt"))
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(parameters(sql_source_url="https://user:pass@mirror.example.org/maxkey.sql"))

    def test_multi_host_topology_bootstrap_and_per_host_gateway_urls(self):
        values = cfg.settings(parameters(
            hostname=SECOND_HOST,
            maxkey_hosts=",".join((SECOND_HOST, SERVER_HOST)),
        ))
        self.assertEqual(values["maxkey_hosts"],
                         "node1.ambari-cluster.local,node3.ambari-cluster.local")
        self.assertEqual(values["bootstrap_host"], SERVER_HOST)
        self.assertEqual(values["hostname"], SECOND_HOST)
        self.assertEqual(values["gateway_url"],
                         "http://node3.ambari-cluster.local:9527")
        self.assertEqual(values["server_host"], "node3.ambari-cluster.local")
        shared = cfg.settings(parameters(
            hostname=SECOND_HOST,
            maxkey_hosts=",".join((SECOND_HOST, SERVER_HOST)),
            external_url="https://sso.example.org",
        ))
        self.assertEqual(shared["gateway_url"], "https://sso.example.org")
        self.assertEqual(shared["server_host"], "sso.example.org")
        # A service check may be dispatched to a host that is not assigned a
        # MaxKey role; settings still needs to resolve so the check can fail or
        # verify remote endpoints without changing topology.
        remote = cfg.settings(parameters(hostname="node4.ambari-cluster.local"))
        self.assertNotIn(remote["hostname"], cfg.assigned_hosts(remote))

    def test_invalid_multi_host_lists_are_refused(self):
        for value in ("", "node1.ambari-cluster.local,node1.ambari-cluster.local",
                      "node1.ambari-cluster.local,", "bad host,node3.ambari-cluster.local"):
            with self.assertRaises(cfg.ConfigurationError):
                cfg.settings(parameters(maxkey_hosts=value))

    def test_shared_jwt_secret_policy(self):
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(parameters(jwt_secret="short"))
        # A 48-character Base64URL value decodes to only 36 bytes and makes
        # MaxKey's HS512 signer support only HS256; captcha signing fails and
        # the browser reloads the login page forever.
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(parameters(jwt_secret="A" * 48))
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(parameters(jwt_secret="A" * 85))
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(parameters(jwt_secret="x" * 128 + "."))
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(parameters(jwt_secret="A" * 128 + "="))
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(parameters(jwt_refresh_secret=JWT_SECRET))
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(parameters(jwt_secret=ADMIN_PASSWORD))
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(parameters(jwt_refresh_secret=DATABASE_PASSWORD))
        values = cfg.settings(parameters())
        self.assertEqual(values["jwt_secret"], JWT_SECRET)
        self.assertEqual(values["jwt_refresh_secret"], JWT_REFRESH_SECRET)
        minimum = cfg.settings(parameters(
            jwt_secret="A" * 86, jwt_refresh_secret="B" * 86))
        self.assertEqual(minimum["jwt_secret"], "A" * 86)

    def test_oceanbase_topology_validation(self):
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(parameters(oceanbase_hosts="node2.ambari-cluster.local,node2.ambari-cluster.local"))
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(parameters(oceanbase_hosts="node2.ambari-cluster.local,"))
        with self.assertRaises(cfg.ConfigurationError):
            cfg.settings(parameters(oceanbase_hosts="bad host"))


class RenderTests(unittest.TestCase):
    def test_render_three_native_files_with_external_database(self):
        params, values, files, digest = render()
        self.assertEqual(set(files), set(cfg.CONFIG_FILES))
        self.assertNotIn("my.cnf", files)
        self.assertEqual(len(digest), 64)
        for name in cfg.CONFIG_FILES:
            self.assertNotIn("{{", files[name])
            self.assertTrue(files[name].endswith("\n"))
        backend = files["application-maxkey.properties"]
        mgt = files["application-maxkey-mgt.properties"]
        for content in (backend, mgt):
            self.assertIn("server.address = 127.0.0.1", content)
            self.assertIn("spring.datasource.url = jdbc:mysql://node2.ambari-cluster.local:2881/maxkey?", content)
            self.assertIn("spring.datasource.username = maxkey", content)
            self.assertIn("spring.datasource.password = " + DATABASE_PASSWORD, content)
            self.assertIn("maxkey.auth.jwt.secret = " + SECRETS["jwt_secret"], content)
            self.assertIn("maxkey.auth.jwt.refresh.secret = " + SECRETS["jwt_refresh_secret"], content)
        self.assertIn("server.port = 19527", backend)
        self.assertIn("server.servlet.context-path = /sign", backend)
        self.assertIn("server.port = 19526", mgt)
        self.assertIn("server.servlet.context-path = /maxkey-mgt-api", mgt)
        self.assertIn("listen      9527;", files["nginx.conf"])
        self.assertIn("proxy_pass http://127.0.0.1:19527", files["nginx.conf"])
        self.assertIn("proxy_pass http://127.0.0.1:19526", files["nginx.conf"])

    def test_digest_is_deterministic_and_sensitive_to_database_and_secrets(self):
        _params, _values, _files, digest = render()
        _params2, _values2, _files2, digest2 = render()
        self.assertEqual(digest, digest2)
        _params3, _values3, _files3, digest3 = render(database_host="node3.ambari-cluster.local")
        self.assertNotEqual(digest, digest3)
        _params4, _values4, _files4, digest4 = render(database_password="OtherOceanBaseDb-2026!Lab")
        self.assertNotEqual(digest, digest4)
        params5 = parameters(
            jwt_secret="c" * 128,
            jwt_refresh_secret="d" * 128,
        )
        values5 = cfg.settings(params5)
        files5, digest5 = cfg.render_configuration(values5, params5, JDK)
        self.assertNotEqual(digest, digest5)
        self.assertIn("maxkey.auth.jwt.secret = " + "c" * 128,
                      files5["application-maxkey.properties"])

    def test_shared_jwt_and_per_host_urls_or_external_url(self):
        _p, _v, files_node1, digest_node1 = render()
        _p2, _v2, files_node3, digest_node3 = render(hostname=SECOND_HOST)
        self.assertIn("http://node1.ambari-cluster.local:9527", files_node1["application-maxkey.properties"])
        self.assertIn("http://node3.ambari-cluster.local:9527", files_node3["application-maxkey.properties"])
        self.assertNotEqual(digest_node1, digest_node3)
        self.assertIn("maxkey.auth.jwt.secret = " + JWT_SECRET,
                      files_node3["application-maxkey.properties"])
        self.assertIn("maxkey.auth.jwt.secret = " + JWT_SECRET,
                      files_node1["application-maxkey.properties"])
        _pa, _va, files_a, digest_a = render(external_url="https://sso.example.org")
        _pb, _vb, files_b, digest_b = render(
            hostname=SECOND_HOST, external_url="https://sso.example.org")
        self.assertEqual(digest_a, digest_b)
        self.assertEqual(files_a, files_b)
        self.assertIn("maxkey.server.name = https://sso.example.org",
                      files_b["application-maxkey.properties"])

    def test_managed_loopback_server_address_cannot_be_changed(self):
        raw = property_content("maxkey-config")
        self.assertIn("server.address = 127.0.0.1", raw)
        bad_backend = raw.replace("server.address = 127.0.0.1", "server.address = 0.0.0.0", 1)
        with self.assertRaisesRegex(cfg.ConfigurationError, "server.address"):
            render(**{"native_configs": {
                "schema_version": 1,
                "types": {
                    "maxkey-config": {"content": bad_backend},
                    "maxkey-mgt-config": {"content": property_content("maxkey-mgt-config")},
                    "maxkey-gateway-config": {"content": property_content("maxkey-gateway-config")},
                },
            }})
        missing_backend = raw.replace("server.address = 127.0.0.1", "# removed", 1)
        with self.assertRaisesRegex(cfg.ConfigurationError, "server.address"):
            render(**{"native_configs": {
                "schema_version": 1,
                "types": {
                    "maxkey-config": {"content": missing_backend},
                    "maxkey-mgt-config": {"content": property_content("maxkey-mgt-config")},
                    "maxkey-gateway-config": {"content": property_content("maxkey-gateway-config")},
                },
            }})

    def test_mysql_only_placeholders_are_not_managed(self):
        self.assertNotIn("mysql_port", cfg.GATEWAY_ALLOWED_PLACEHOLDERS)
        self.assertNotIn("my.cnf", cfg.CONFIG_FILES)
        self.assertNotIn("ambari-maxkey-mysql.service", cfg.UNIT_ORDER)


class FakeCursor:
    def __init__(self, fetchone=None, fetchall=None, fail_on=None):
        self.fetchone_values = list(fetchone or [])
        self.fetchall_values = list(fetchall or [])
        self.fail_on = fail_on or ()
        self.executed = []
        self.closed = False

    def execute(self, sql, params=None):
        self.executed.append((sql, params))
        for fragment in self.fail_on:
            if fragment in sql:
                raise RuntimeError("simulated failure: " + fragment)

    def fetchone(self):
        return self.fetchone_values.pop(0) if self.fetchone_values else None

    def fetchall(self):
        return self.fetchall_values.pop(0) if self.fetchall_values else []

    def close(self):
        self.closed = True


class FakeConnection:
    def __init__(self, cursor):
        self.cursor_object = cursor
        self.closed = False

    def cursor(self):
        return self.cursor_object

    def close(self):
        self.closed = True


class DatabaseRuntimeTests(unittest.TestCase):
    def values(self):
        return {
            "database_host": "node2.ambari-cluster.local",
            "database_port": 2881,
            "database_name": "maxkey",
            "database_user": "maxkey",
            "database_password": DATABASE_PASSWORD,
            "admin_password": ADMIN_PASSWORD,
            "maxkey_hosts": SERVER_HOST + "," + SECOND_HOST,
            "hostname": SERVER_HOST,
            "bootstrap_host": SERVER_HOST,
        }

    def test_schema_import_uses_client_file_not_arguments_or_password(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            schema = root / "maxkey.sql"
            schema.write_bytes(b"SELECT 1;\n")
            paths = {"schema": schema, "run": root}
            observed = {}

            def fake_run(command, **kwargs):
                observed["command"] = list(command)
                cnf = Path(command[1].split("=", 1)[1])
                observed["cnf_mode"] = stat.S_IMODE(cnf.stat().st_mode)
                observed["cnf"] = cnf.read_text()
                observed["stdin"] = kwargs["stdin"].read()
                observed["timeout"] = kwargs["timeout"]
                return type("Completed", (), {"returncode": 0, "stdout": b"", "stderr": b""})()
            with patch.object(runtime, "_mysql_client", return_value="/usr/bin/mysql"), \
                    patch.object(runtime.subprocess, "run", side_effect=fake_run):
                runtime._run_schema_import(self.values(), paths)
            command = observed["command"]
            self.assertTrue(command[0].endswith("/mysql"))
            self.assertTrue(command[1].startswith("--defaults-extra-file="))
            self.assertEqual(command[-1], "maxkey")
            self.assertFalse(any(DATABASE_PASSWORD in item for item in command))
            self.assertNotIn(DATABASE_PASSWORD, " ".join(command))
            self.assertEqual(observed["cnf_mode"], 0o600)
            self.assertIn('password="' + DATABASE_PASSWORD + '"', observed["cnf"])
            self.assertIn('host="node2.ambari-cluster.local"', observed["cnf"])
            self.assertEqual(observed["stdin"], b"SELECT 1;\n")
            self.assertEqual(observed["timeout"], runtime.SCHEMA_IMPORT_TIMEOUT)
            self.assertFalse(Path(command[1].split("=", 1)[1]).exists())

    def test_schema_import_failure_is_reported_without_secret(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            schema = root / "maxkey.sql"
            schema.write_bytes(b"SELECT 1;\n")
            completed = type("Completed", (), {
                "returncode": 1, "stdout": b"",
                "stderr": ("boom " + DATABASE_PASSWORD).encode(),
            })()
            with patch.object(runtime, "_mysql_client", return_value="/usr/bin/mysql"), \
                    patch.object(runtime.subprocess, "run", return_value=completed):
                with self.assertRaises(RuntimeError) as caught:
                    runtime._run_schema_import(self.values(), {"schema": schema, "run": root})
            self.assertIn("schema import failed", str(caught.exception))
            self.assertNotIn(DATABASE_PASSWORD, str(caught.exception))

    def test_ensure_schema_existing_schema_adopts_without_import(self):
        first = FakeConnection(FakeCursor(fetchone=[("maxkey",)]))
        second = FakeConnection(FakeCursor(fetchall=[[("other",), ("mxk_userinfo",)]]))
        with patch.object(runtime, "_database_connect", side_effect=[first, second]), \
                patch.object(runtime, "_run_schema_import") as imported, \
                patch.object(runtime, "_set_admin_password") as set_admin, \
                patch.object(runtime, "_write_schema_ready") as ready:
            result = runtime._ensure_schema(self.values(), {"schema": Path("/tmp/nope")})
        self.assertEqual(result, {
            "database": "maxkey", "created": False, "schema_imported": False,
            "role": "bootstrap", "bootstrap_host": SERVER_HOST,
        })
        imported.assert_not_called()
        set_admin.assert_called_once()
        ready.assert_called_once()
        self.assertTrue(first.closed)
        self.assertTrue(second.closed)
        self.assertTrue(any("information_schema.tables" in sql for sql, _ in second.cursor_object.executed))

    def test_ensure_schema_creates_database_imports_and_bootstraps_admin(self):
        create_conn = FakeConnection(FakeCursor(fetchone=[None]))
        inspect_conn = FakeConnection(FakeCursor(fetchall=[[]]))
        verify_conn = FakeConnection(FakeCursor(fetchone=[(1,)]))
        with patch.object(runtime, "_database_connect", side_effect=[create_conn, inspect_conn, verify_conn]), \
                patch.object(runtime, "_run_schema_import") as imported, \
                patch.object(runtime, "_set_admin_password") as set_admin, \
                patch.object(runtime, "_write_schema_ready") as ready:
            result = runtime._ensure_schema(self.values(), {"schema": Path("/tmp/nope")})
        self.assertEqual(result, {
            "database": "maxkey", "created": True, "schema_imported": True,
            "role": "bootstrap", "bootstrap_host": SERVER_HOST,
        })
        imported.assert_called_once()
        ready.assert_called_once()
        args = imported.call_args[0]
        self.assertEqual(args[0]["database_name"], "maxkey")
        self.assertTrue(any(sql.startswith("CREATE DATABASE") for sql, _ in create_conn.cursor_object.executed))
        set_admin.assert_called_once()
        self.assertTrue(set_admin.call_args[0][2])

    def test_peer_host_waits_for_marker_and_never_imports(self):
        peer = self.values()
        peer.update({"hostname": SECOND_HOST})
        with patch.object(runtime, "_wait_for_schema") as wait, \
                patch.object(runtime, "_set_admin_password") as set_admin, \
                patch.object(runtime, "_database_connect") as connect, \
                patch.object(runtime, "_run_schema_import") as imported:
            result = runtime._ensure_schema(peer, {"schema": Path("/tmp/nope")})
        self.assertEqual(result, {
            "database": "maxkey", "created": False, "schema_imported": False,
            "role": "peer", "bootstrap_host": SERVER_HOST,
        })
        wait.assert_called_once_with(peer)
        set_admin.assert_called_once()
        self.assertFalse(set_admin.call_args[0][2])
        connect.assert_not_called()
        imported.assert_not_called()

    def test_write_schema_ready_creates_meta_table_and_upserts_marker(self):
        connection = FakeConnection(FakeCursor())
        with patch.object(runtime, "_database_connect", return_value=connection):
            runtime._write_schema_ready(self.values())
        executed = connection.cursor_object.executed
        self.assertTrue(any("CREATE TABLE IF NOT EXISTS ambari_maxkey_meta" in sql
                            for sql, _ in executed))
        inserts = [(sql, params) for sql, params in executed if sql.startswith("INSERT")]
        self.assertEqual(len(inserts), 1)
        self.assertIn("ON DUPLICATE KEY UPDATE", inserts[0][0])
        self.assertEqual(inserts[0][1], ("schema_ready", cfg.VERSION, cfg.VERSION))

    def test_wait_for_schema_retries_then_succeeds_and_times_out(self):
        with patch.object(runtime, "_schema_ready", side_effect=[False, False, True]), \
                patch.object(runtime.time, "sleep") as sleep, \
                patch.object(runtime.time, "monotonic", side_effect=[0.0, 1.0, 2.0, 3.0]):
            self.assertTrue(runtime._wait_for_schema(self.values(), timeout=10, interval=0.1))
        self.assertEqual(sleep.call_count, 2)
        with patch.object(runtime, "_schema_ready", side_effect=RuntimeError("db down")), \
                patch.object(runtime.time, "sleep") as sleep, \
                patch.object(runtime.time, "monotonic", side_effect=[0.0, 1.0]):
            with self.assertRaisesRegex(RuntimeError, "schema readiness did not appear") as caught:
                runtime._wait_for_schema(self.values(), timeout=0, interval=0.1)
        self.assertIn(SERVER_HOST, str(caught.exception))
        self.assertIn(runtime.CLUSTER_META_TABLE, str(caught.exception))
        self.assertIn("db down", str(caught.exception))
        self.assertEqual(sleep.call_count, 0)

    def test_ensure_schema_import_failure_cleans_only_partial_maxkey_tables(self):
        create_conn = FakeConnection(FakeCursor(fetchone=[("maxkey",)]))
        inspect_conn = FakeConnection(FakeCursor(fetchall=[[("unrelated",)]]))
        with patch.object(runtime, "_database_connect", side_effect=[create_conn, inspect_conn]), \
                patch.object(runtime, "_run_schema_import", side_effect=RuntimeError("import failed")), \
                patch.object(runtime, "_drop_mxk_tables") as drop, \
                patch.object(runtime, "_set_admin_password") as set_admin:
            with self.assertRaisesRegex(RuntimeError, "import failed"):
                runtime._ensure_schema(self.values(), {"schema": Path("/tmp/nope")})
        drop.assert_called_once()
        set_admin.assert_not_called()

    def test_ensure_schema_refuses_partial_existing_maxkey_tables(self):
        create_conn = FakeConnection(FakeCursor(fetchone=[("maxkey",)]))
        inspect_conn = FakeConnection(FakeCursor(fetchall=[[("mxk_access",), ("unrelated",)]]))
        with patch.object(runtime, "_database_connect", side_effect=[create_conn, inspect_conn]), \
                patch.object(runtime, "_run_schema_import") as imported:
            with self.assertRaisesRegex(RuntimeError, "refusing to overwrite"):
                runtime._ensure_schema(self.values(), {"schema": Path("/tmp/nope")})
        imported.assert_not_called()

    def test_create_database_failure_is_clear(self):
        create_conn = FakeConnection(FakeCursor(fetchone=[None], fail_on=["CREATE DATABASE"]))
        with patch.object(runtime, "_database_connect", return_value=create_conn):
            with self.assertRaisesRegex(RuntimeError, "does not exist") as caught:
                runtime._ensure_schema(self.values(), {"schema": Path("/tmp/nope")})
        self.assertIn("CREATE DATABASE", str(caught.exception))
        self.assertNotIn(DATABASE_PASSWORD, str(caught.exception))

    def test_admin_password_update_and_fingerprint(self):
        connection = FakeConnection(FakeCursor(fetchone=[("{plain}maxkey",), (1,)]))
        with tempfile.TemporaryDirectory() as temporary:
            paths = {"admin_fingerprint": Path(temporary) / "admin.sha256"}
            with patch.object(runtime, "_database_connect", return_value=connection), \
                    patch.object(runtime, "_bcrypt_hash", return_value="$2a$10$" + "x" * 53), \
                    patch.object(runtime, "_write_admin_fingerprint") as write_fp:
                runtime._set_admin_password(self.values(), paths, True)
        write_fp.assert_called_once()
        executed = connection.cursor_object.executed
        updates = [(sql, params) for sql, params in executed if sql.startswith("UPDATE mxk_userinfo")]
        self.assertEqual(len(updates), 1)
        self.assertEqual(updates[0][1][1], "admin")
        self.assertTrue(updates[0][1][0].startswith("{bcrypt}$2a$10$"))
        self.assertTrue(connection.closed)

    def test_already_hashed_admin_is_adopted_without_update(self):
        connection = FakeConnection(FakeCursor(fetchone=[("{bcrypt}$2a$10$" + "y" * 53,)]))
        with tempfile.TemporaryDirectory() as temporary:
            paths = {"admin_fingerprint": Path(temporary) / "admin.sha256"}
            with patch.object(runtime, "_database_connect", return_value=connection), \
                    patch.object(runtime, "_write_admin_fingerprint") as write_fp:
                runtime._set_admin_password(self.values(), paths, False)
        write_fp.assert_called_once()
        self.assertFalse(any(sql.startswith("UPDATE") for sql, _ in connection.cursor_object.executed))

    def test_existing_fingerprint_is_checked_before_touching_database(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths = {"admin_fingerprint": Path(temporary) / "admin.sha256"}
            paths["admin_fingerprint"].write_text("existing")
            with patch.object(runtime, "check_admin_password") as check, \
                    patch.object(runtime, "_database_connect") as connect:
                runtime._set_admin_password(self.values(), paths, False)
        check.assert_called_once()
        connect.assert_not_called()

    def test_database_check_requires_schema_and_bcrypt_admin(self):
        connection = FakeConnection(FakeCursor(fetchone=[(2,), (1,), (1,)]))
        with patch.object(runtime, "_database_connect", return_value=connection):
            result = runtime._check_database(self.values())
        self.assertTrue(result["schema_present"])
        self.assertTrue(result["schema_ready"])
        self.assertTrue(result["admin_password_initialized"])
        self.assertEqual(result["database"], "maxkey")
        self.assertEqual(result["host"], "node2.ambari-cluster.local")
        self.assertEqual(result["port"], 2881)
        for response in ([(1,), (1,), (1,)], [(2,), (0,), (1,)], [(2,), (1,), (0,)]):
            bad = FakeConnection(FakeCursor(fetchone=response))
            with patch.object(runtime, "_database_connect", return_value=bad):
                with self.assertRaisesRegex(RuntimeError, "database check failed"):
                    runtime._check_database(self.values())

    def test_database_connection_error_scrubs_password(self):
        import types
        fake_pymysql = types.ModuleType("pymysql")
        fake_pymysql.connect = lambda **kwargs: (_ for _ in ()).throw(RuntimeError("auth failed " + kwargs["password"]))
        with patch.dict(sys.modules, {"pymysql": fake_pymysql}):
            with self.assertRaises(RuntimeError) as caught:
                runtime._database_connect(self.values())
        self.assertIn("OceanBase connection failed", str(caught.exception))
        self.assertNotIn(DATABASE_PASSWORD, str(caught.exception))


class ArchiveTests(unittest.TestCase):
    @staticmethod
    def synthetic_release():
        members = {
            "LICENSE": b"license\n",
            "NOTICE": b"notice\n",
            "3rdpartylicenses.txt": b"third-party\n",
            "maxkey-boot.jar": b"backend-jar\n",
            "maxkey-mgt-boot.jar": b"management-jar\n",
            "frontend/maxkey/index.html": b"<html>backend</html>\n",
            "frontend/maxkey/main.js": b"console.log('b');\n",
            "frontend/maxkey-mgt/index.html": b"<html>management</html>\n",
            "frontend/maxkey-mgt/main.js": b"console.log('m');\n",
        }
        junk = {
            "jdk/bin/java": b"windows-jdk",
            "mysql/bin/mysqld": b"windows-mysql",
            "nginx.exe": b"windows-nginx",
            "start_maxkey.bat": b"windows-batch",
        }
        required = {
            "LICENSE": "LICENSE",
            "NOTICE": "NOTICE",
            "3rdpartylicenses.txt": "3rdpartylicenses.txt",
            "maxkey-boot.jar": "maxkey-boot.jar",
            "maxkey-mgt-boot.jar": "maxkey-mgt-boot.jar",
            "sql/maxkey.sql": None,
            "frontend/maxkey/index.html": "frontend/maxkey/index.html",
            "frontend/maxkey-mgt/index.html": "frontend/maxkey-mgt/index.html",
        }
        file_hashes = {
            "maxkey-boot.jar": hashlib.sha256(members["maxkey-boot.jar"]).hexdigest(),
            "maxkey-mgt-boot.jar": hashlib.sha256(members["maxkey-mgt-boot.jar"]).hexdigest(),
            "frontend/maxkey/index.html": hashlib.sha256(members["frontend/maxkey/index.html"]).hexdigest(),
            "frontend/maxkey-mgt/index.html": hashlib.sha256(members["frontend/maxkey-mgt/index.html"]).hexdigest(),
        }
        return members, junk, required, file_hashes

    @staticmethod
    def _add_file(tar, name, data, mode=0o644):
        info = tarfile.TarInfo(name)
        info.size = len(data)
        info.mode = mode
        info.mtime = 0
        tar.addfile(info, io.BytesIO(data))

    def write_tar(self, directory, prefix="MaxKey-test", omit=(), extra=(), include_junk=True,
                  symlink=None, duplicate=None, trailing=None):
        members, junk, _required, _hashes = self.synthetic_release()
        path = Path(directory) / "program.tar.gz"
        with tarfile.open(str(path), "w:gz") as tf:
            for name, data in members.items():
                if name in omit:
                    continue
                self._add_file(tf, prefix + "/" + name, data)
            if include_junk:
                for name, data in junk.items():
                    self._add_file(tf, prefix + "/" + name, data)
            for name, data in extra:
                self._add_file(tf, prefix + "/" + name, data)
            if symlink is not None:
                info = tarfile.TarInfo(prefix + "/" + symlink)
                info.type = tarfile.SYMTYPE
                info.linkname = "target"
                tf.addfile(info)
            if duplicate is not None:
                self._add_file(tf, prefix + "/" + duplicate, b"duplicate")
            if trailing is not None:
                self._add_file(tf, trailing, b"traversal")
        return path

    def patched_constants(self, prefix="MaxKey-test"):
        _members, _junk, required, hashes = self.synthetic_release()
        return {
            "PROGRAM_ARCHIVE_PREFIX": prefix,
            "APP_REQUIRED_FILES": tuple(required.keys()),
            "APP_FILE_SHA256": hashes,
        }

    def test_extract_selective_program_members_and_ignore_unselected_content(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            zip_path = self.write_tar(root, prefix="MaxKey-test")
            with patch.object(cfg, "PROGRAM_ARCHIVE_PREFIX", "MaxKey-test"):
                selected = archive._extract_program_tar(zip_path, root / "app")
            self.assertEqual(len(selected), 9)
            app = root / "app"
            self.assertEqual((app / "LICENSE").read_bytes(), b"license\n")
            self.assertEqual((app / "maxkey-boot.jar").read_bytes(), b"backend-jar\n")
            self.assertEqual((app / "frontend/maxkey/main.js").read_bytes(), b"console.log('b');\n")
            self.assertEqual((app / "frontend/maxkey-mgt/main.js").read_bytes(), b"console.log('m');\n")
            for ignored in ("jdk", "mysql", "nginx.exe", "start_maxkey.bat"):
                self.assertFalse((app / ignored).exists())

    def test_extract_rejects_traversal_nonregular_duplicate_and_missing_member(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch.object(cfg, "PROGRAM_ARCHIVE_PREFIX", "MaxKey-test"):
                traversal = self.write_tar(root, trailing="MaxKey-test/../evil")
                with self.assertRaisesRegex(ValueError, "member leaves"):
                    archive._extract_program_tar(traversal, root / "a")
                symlink = self.write_tar(root, symlink="jdk/link")
                with self.assertRaisesRegex(ValueError, "non-regular member"):
                    archive._extract_program_tar(symlink, root / "b")
                duplicate = self.write_tar(root, duplicate="NOTICE")
                with self.assertRaisesRegex(ValueError, "duplicate selected"):
                    archive._extract_program_tar(duplicate, root / "c")
                missing = self.write_tar(root, omit=("NOTICE",))
                with self.assertRaisesRegex(ValueError, "required Linux member"):
                    archive._extract_program_tar(missing, root / "d")
                wrong_prefix = self.write_tar(root, prefix="Other-test")
                with self.assertRaisesRegex(ValueError, "required Linux member"):
                    archive._extract_program_tar(wrong_prefix, root / "e")
                self.assertFalse((root / "a").exists())
                self.assertFalse((root / "d").exists())

    def test_install_app_caches_verifies_receipt_and_is_idempotent(self):
        with tempfile.TemporaryDirectory(dir=str(Path(tempfile.gettempdir()).resolve())) as temporary:
            root = Path(temporary)
            members, _junk, required, hashes = self.synthetic_release()
            prefix = "MaxKey-test"
            source_tar = self.write_tar(root, prefix=prefix)
            sql_bytes = b"-- test MaxKey schema\nCREATE TABLE mxk_userinfo (id INT);\n"
            cache = root / "cache"
            cache.mkdir()
            cached_tar = cache / "test-program.tar.gz"
            cached_tar.write_bytes(source_tar.read_bytes())
            cached_sql = cache / "test.sql"
            cached_sql.write_bytes(sql_bytes)
            program_sha512 = hashlib.sha512(cached_tar.read_bytes()).hexdigest()
            program_sha256 = hashlib.sha256(cached_tar.read_bytes()).hexdigest()
            sql_sha512 = hashlib.sha512(sql_bytes).hexdigest()
            sql_sha256 = hashlib.sha256(sql_bytes).hexdigest()
            patched = {
                "APP_HOME": root / "installed",
                "CACHE_ROOT": cache,
                "PROGRAM_ARCHIVE_PREFIX": prefix,
                "PROGRAM_ARCHIVE_FILE": "test-program.tar.gz",
                "PROGRAM_ARCHIVE_SHA512": program_sha512,
                "PROGRAM_ARCHIVE_SHA256": program_sha256,
                "PROGRAM_ARCHIVE_SIZE": cached_tar.stat().st_size,
                "SQL_FILE": "test.sql",
                "SQL_SHA512": sql_sha512,
                "SQL_SHA256": sql_sha256,
                "SQL_SIZE": len(sql_bytes),
                "APP_REQUIRED_FILES": tuple(required.keys()),
                "APP_FILE_SHA256": hashes,
            }
            with patch.multiple(cfg, **patched):
                result = archive.install_app("http://example.invalid/test.tar.gz",
                                             "http://example.invalid/test.sql")
                app = root / "installed"
                self.assertEqual(result["name"], "maxkey")
                self.assertEqual(result["required_files"], 8)
                self.assertEqual(result["program_archive_sha512"], program_sha512)
                self.assertTrue((app / "maxkey-boot.jar").is_file())
                self.assertEqual((app / "sql/maxkey.sql").read_bytes(), sql_bytes)
                self.assertFalse((app / "jdk").exists())
                self.assertFalse((app / "mysql").exists())
                self.assertTrue((app / archive._receipt_path(app).name).is_file())
                again = archive.install_app("http://example.invalid/other.tar.gz",
                                            "http://example.invalid/other.sql")
                self.assertEqual(again["frontend_tree_sha256"], result["frontend_tree_sha256"])
                (app / "frontend/maxkey/main.js").write_bytes(b"tampered")
                with self.assertRaisesRegex(ValueError, "frontends differ"):
                    archive.verify_app()

    def test_install_app_rejects_corrupt_cached_archive_before_extracting(self):
        with tempfile.TemporaryDirectory(dir=str(Path(tempfile.gettempdir()).resolve())) as temporary:
            root = Path(temporary)
            cache = root / "cache"
            cache.mkdir()
            (cache / "test-program.tar.gz").write_bytes(b"corrupt")
            patched = {
                "APP_HOME": root / "installed",
                "CACHE_ROOT": cache,
                "PROGRAM_ARCHIVE_FILE": "test-program.tar.gz",
                "PROGRAM_ARCHIVE_SHA512": "0" * 128,
                "PROGRAM_ARCHIVE_SHA256": "0" * 64,
                "PROGRAM_ARCHIVE_SIZE": 7,
                "SQL_FILE": "test.sql",
                "SQL_SHA512": "0" * 128,
                "SQL_SHA256": "0" * 64,
                "SQL_SIZE": 1,
                "PROGRAM_ARCHIVE_PREFIX": "MaxKey-test",
                "APP_REQUIRED_FILES": ("LICENSE",),
                "APP_FILE_SHA256": {},
            }
            with patch.multiple(cfg, **patched):
                with self.assertRaisesRegex(ValueError, "SHA-512"):
                    archive.install_app("http://example.invalid/a.tar.gz",
                                        "http://example.invalid/a.sql")
            self.assertFalse((root / "installed").exists())


class EndpointTests(unittest.TestCase):
    def payload(self, **data_overrides):
        data = {
            "captcha": "A1B2",
            "inst": {"name": "MaxKey"},
            "state": None,
            "otpInterval": 30,
            "socials": {},
        }
        data.update(data_overrides)
        return {"code": 0, "data": data, "message": None}

    def test_login_initialization_accepts_response_wrapper_with_null_state(self):
        with patch.object(runtime, "_http_json", return_value=self.payload()):
            result = runtime._check_login_endpoint(
                "node1.ambari-cluster.local", 9527, "/sign/login/get", "backend")
        self.assertEqual(result["response_code"], 0)
        self.assertFalse(result["state_present"])
        self.assertEqual(result["host"], "node1.ambari-cluster.local")
        self.assertEqual(result["path"], "/sign/login/get")
        self.assertNotIn("state", result)
        self.assertNotIn("captcha", result)

    def test_login_initialization_accepts_a_string_state_and_management_shape(self):
        state = "s" * 32
        payload = {"code": 0, "data": {"captcha": None, "inst": {}, "state": state}}
        with patch.object(runtime, "_http_json", return_value=payload):
            result = runtime._check_login_endpoint(
                "node1.ambari-cluster.local", 9527, "/maxkey-mgt-api/login/get", "management")
        self.assertTrue(result["state_present"])

    def test_login_initialization_rejects_unsuccessful_or_incomplete_payloads(self):
        bad_payloads = [
            {"code": 1, "data": {}},
            {"code": 0, "data": None},
            {"code": 0, "data": {"inst": {}}},
            {"code": 0, "data": {"captcha": "x", "inst": [], "state": None}},
            {"code": 0, "data": {"captcha": "x", "inst": {}, "state": 17}},
            {"code": True, "data": {"captcha": "x", "inst": {}}},
        ]
        for payload in bad_payloads:
            with patch.object(runtime, "_http_json", return_value=payload):
                with self.assertRaisesRegex(RuntimeError, "MaxKey backend login endpoint"):
                    runtime._check_login_endpoint(
                        "node1.ambari-cluster.local", 9527, "/sign/login/get", "backend")


class CaptchaEndpointTests(unittest.TestCase):
    def test_captcha_endpoint_requires_success_code_image_and_state(self):
        payload = {
            "code": 0,
            "data": {
                "image": "data:image/png;base64," + "A" * 256,
                "state": "s" * 64,
            },
        }
        with patch.object(runtime, "_http_json", return_value=payload) as request:
            result = runtime._check_captcha_for_host("node1.ambari-cluster.local", 9527)
        requested = request.call_args[0][0]
        self.assertIn("/sign/captcha?", requested)
        self.assertIn("captcha=TEXT", requested)
        self.assertEqual(result["response_code"], 0)
        self.assertTrue(result["image_present"])
        self.assertTrue(result["state_present"])
        self.assertNotIn("image", result)

    def test_captcha_endpoint_failures_are_reported(self):
        bad_payloads = [
            {"code": 2},
            {"code": 0},
            {"code": 0, "data": {}},
            {"code": 0, "data": {"image": "short", "state": "s" * 64}},
            {"code": 0, "data": {"image": "A" * 256, "state": 17}},
        ]
        for payload in bad_payloads:
            with patch.object(runtime, "_http_json", return_value=payload):
                with self.assertRaisesRegex(RuntimeError, "captcha"):
                    runtime._check_captcha_for_host("node1.ambari-cluster.local", 9527)


class LifecycleTests(unittest.TestCase):
    def test_service_account_is_created_without_login_or_root(self):
        account = type("Account", (), {"pw_uid": 989, "pw_gid": 985, "pw_name": "maxkey"})()
        group = type("Group", (), {"gr_gid": 985, "gr_name": "maxkey"})()
        completed = type("Completed", (), {"returncode": 0})()
        with patch.object(runtime.pwd, "getpwnam", side_effect=[KeyError, account]), \
                patch.object(runtime.grp, "getgrnam", side_effect=[KeyError, group]), \
                patch.object(runtime.shutil, "which", side_effect=lambda name: "/usr/sbin/" + name), \
                patch.object(runtime.subprocess, "run", return_value=completed) as run:
            uid, gid = runtime.ensure_account()
        self.assertEqual((uid, gid), (989, 985))
        commands = [call[0][0] for call in run.call_args_list]
        self.assertEqual(len(commands), 2)
        self.assertEqual(commands[0][:2], ["/usr/sbin/groupadd", "-r"])
        self.assertEqual(commands[1][0], "/usr/sbin/useradd")
        self.assertIn("-r", commands[1])
        self.assertIn("maxkey", commands[1])
        self.assertIn("-M", commands[1])
        self.assertIn("/sbin/nologin", commands[1])

    def test_existing_service_account_is_accepted_only_if_not_root(self):
        account = type("Account", (), {"pw_uid": 989, "pw_gid": 985, "pw_name": "maxkey"})()
        group = type("Group", (), {"gr_gid": 985, "gr_name": "maxkey"})()
        with patch.object(runtime.pwd, "getpwnam", return_value=account), \
                patch.object(runtime.grp, "getgrnam", return_value=group), \
                patch.object(runtime.subprocess, "run") as run:
            self.assertEqual(runtime.ensure_account(), (989, 985))
        run.assert_not_called()
        root_account = type("Account", (), {"pw_uid": 0, "pw_gid": 985, "pw_name": "maxkey"})()
        with patch.object(runtime.pwd, "getpwnam", return_value=root_account), \
                patch.object(runtime.grp, "getgrnam", return_value=group):
            with self.assertRaisesRegex(RuntimeError, "must not be root"):
                runtime.ensure_account()

    def test_unit_order_config_files_and_install_call(self):
        self.assertEqual(cfg.UNIT_ORDER, (
            "ambari-maxkey.service", "ambari-maxkey-mgt.service",
            "ambari-maxkey-gateway.service",
        ))
        self.assertEqual(cfg.CONFIG_FILES, (
            "application-maxkey.properties", "application-maxkey-mgt.properties", "nginx.conf",
        ))
        self.assertFalse(hasattr(cfg, "MYSQL_VERSION"))
        self.assertFalse(hasattr(archive, "install_mysql"))
        params = parameters()
        values = cfg.settings(params)
        with patch.object(runtime.maxkey_archive, "install_app", return_value={"name": "maxkey"}) as installed, \
                patch.object(runtime.cfg, "jdk_info", return_value=JDK), \
                patch.object(runtime.os.path, "isfile", return_value=True), \
                patch.object(runtime, "ensure_directories", return_value={
                    "data": Path("/var/lib/ambari-maxkey"),
                    "logs": Path("/var/log/ambari-maxkey"),
                }):
            result = runtime.install_service(values)
        installed.assert_called_once_with(cfg.PROGRAM_ARCHIVE_URL, cfg.SQL_SOURCE_URL)
        self.assertEqual(result["database"]["host"], "node2.ambari-cluster.local")
        self.assertEqual(result["database"]["port"], 2881)
        self.assertEqual(result["database"]["name"], "maxkey")
        self.assertNotIn("mysql", result)
        self.assertEqual(result["assigned_hosts"], [SERVER_HOST, SECOND_HOST])
        self.assertEqual(result["bootstrap_host"], SERVER_HOST)
        self.assertEqual(result["jdk"]["version"], "21.0.9")

    def test_first_start_writes_marker_before_applied_configuration_check(self):
        values = cfg.settings(parameters())
        files = {name: "content" for name in cfg.CONFIG_FILES}
        state = {"marker": False}
        calls = []
        def config_error(vals, seen_files, digest, paths):
            calls.append("config-check")
            if not state["marker"]:
                return "MaxKey has not loaded the saved runtime configuration"
            return None
        def write_marker(vals, digest):
            calls.append("write-marker")
            state["marker"] = True
        with patch.object(runtime.cfg, "jdk_info", return_value=JDK), \
                patch.object(runtime.maxkey_archive, "verify_app"), \
                patch.object(runtime, "check_admin_password"), \
                patch.object(runtime, "_prepare_configuration", return_value=(files, "d" * 64, JDK, {"marker": "m"})), \
                patch.object(runtime, "_configuration_error", side_effect=config_error), \
                patch.object(runtime, "_stop_all"), \
                patch.object(runtime, "_wait_ports_free"), \
                patch.object(runtime, "_ensure_schema", return_value={"role": "bootstrap"}), \
                patch.object(runtime, "_start_unit", return_value={"active_state": "active"}), \
                patch.object(runtime, "_wait_direct_ready"), \
                patch.object(runtime, "_wait_gateway_ready", return_value={"host": SERVER_HOST}), \
                patch.object(runtime, "_check_database", return_value={"schema_ready": True}), \
                patch.object(runtime, "_write_marker", side_effect=write_marker):
            result = runtime.start_service(values, parameters())
        self.assertTrue(result["restarted"])
        self.assertTrue(result["configuration_applied"])
        self.assertTrue(state["marker"])
        self.assertEqual(calls, ["config-check", "write-marker", "config-check"])

    def test_gateway_health_checks_every_assigned_host(self):
        values = cfg.settings(parameters())
        calls = []
        def check_host(host, seen_values):
            calls.append((host, seen_values["gateway_port"]))
            return {"host": host}
        with patch.object(runtime, "_check_gateway_health_for_host", side_effect=check_host):
            health = runtime._check_gateway_health(values)
        self.assertEqual(calls, [(SERVER_HOST, 9527), (SECOND_HOST, 9527)])
        self.assertEqual(health["host_count"], 2)
        self.assertEqual([item["host"] for item in health["hosts"]],
                         [SERVER_HOST, SECOND_HOST])
        self.assertEqual(health["gateway_port"], 9527)

    def test_execute_requires_an_assigned_host_except_for_service_check(self):
        with patch.object(runtime, "require_platform"):
            other = parameters(hostname="node4.ambari-cluster.local")
            with self.assertRaisesRegex(RuntimeError, "assigned MAXKEY_SERVER host"):
                runtime.execute({"action": "install", "parameters": other})
            with patch.object(runtime, "service_check", return_value={"checked": True}) as check:
                result = runtime.execute({"action": "check", "parameters": other})
            self.assertEqual(result, {"checked": True})
            check.assert_called_once()
        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "maxkey_archive") as archive_mod:
            archive_mod.install_app.return_value = {"name": "maxkey"}
            with patch.object(runtime, "install_service", return_value={"installed": True}) as install:
                self.assertEqual(runtime.execute({"action": "install", "parameters": parameters()}),
                                 {"installed": True})
            install.assert_called_once()

    def test_service_check_verifies_local_host_and_all_host_endpoints(self):
        values = cfg.settings(parameters(hostname=SECOND_HOST))
        files = {name: "content" for name in cfg.CONFIG_FILES}
        endpoints = {"hosts": [{"host": SERVER_HOST}, {"host": SECOND_HOST}], "host_count": 2}
        with patch.object(runtime.cfg, "jdk_info", return_value=JDK), \
                patch.object(runtime.cfg, "render_configuration", return_value=(files, "d" * 64)), \
                patch.object(runtime, "check_admin_password") as admin, \
                patch.object(runtime.maxkey_archive, "verify_app") as verify, \
                patch.object(runtime, "_configuration_error", return_value=None), \
                patch.object(runtime, "_require_all_active", return_value={
                    runtime.cfg.BACKEND_UNIT: {"active_state": "active"},
                    runtime.cfg.MGT_UNIT: {"active_state": "active"},
                    runtime.cfg.GATEWAY_UNIT: {"active_state": "active"},
                }), \
                patch.object(runtime, "_check_database", return_value={"schema_ready": True}), \
                patch.object(runtime, "_check_gateway_health", return_value=endpoints) as health:
            result = runtime.service_check(values, parameters(hostname=SECOND_HOST))
        self.assertTrue(result["local"])
        self.assertEqual(result["assigned_hosts"], [SERVER_HOST, SECOND_HOST])
        self.assertEqual(result["bootstrap_host"], SERVER_HOST)
        self.assertEqual(result["endpoints"], endpoints)
        self.assertEqual(result["local_verification"]["host"], SECOND_HOST)
        admin.assert_called_once()
        verify.assert_called_once()
        health.assert_called_once()

    def test_service_check_from_unassigned_host_skips_local_state_and_jdk(self):
        values = cfg.settings(parameters(hostname="node4.ambari-cluster.local"))
        with patch.object(runtime.cfg, "jdk_info", side_effect=ValueError("no jdk")), \
                patch.object(runtime.cfg, "render_configuration", return_value=({}, "d" * 64)) as render, \
                patch.object(runtime, "check_admin_password") as admin, \
                patch.object(runtime.maxkey_archive, "verify_app") as verify, \
                patch.object(runtime, "_require_all_active") as units, \
                patch.object(runtime, "_check_database", return_value={"schema_ready": True}), \
                patch.object(runtime, "_check_gateway_health", return_value={"hosts": []}):
            result = runtime.service_check(values, parameters(hostname="node4.ambari-cluster.local"))
        self.assertFalse(result["local"])
        self.assertIsNone(result["local_verification"])
        self.assertEqual(result["jdk_version"], "unknown")
        admin.assert_not_called()
        verify.assert_not_called()
        units.assert_not_called()
        self.assertEqual(render.call_args[0][2]["version"], "unknown")

    def test_service_check_does_not_require_jdk_when_local_jdk_is_missing(self):
        values = cfg.settings(parameters())
        with patch.object(runtime.cfg, "jdk_info", side_effect=ValueError("no jdk")), \
                patch.object(runtime.cfg, "render_configuration", return_value=({}, "d" * 64)), \
                patch.object(runtime, "_check_database", return_value={"schema_ready": True}), \
                patch.object(runtime, "_check_gateway_health", return_value={"hosts": []}):
            with self.assertRaises(ValueError):
                runtime.service_check(values, parameters())

    def test_write_units_supervises_three_units_with_loopback_services(self):
        paths = {
            "work_backend": Path("/var/lib/ambari-maxkey/work/maxkey"),
            "work_mgt": Path("/var/lib/ambari-maxkey/work/maxkey-mgt"),
            "run": Path("/var/lib/ambari-maxkey/run"),
            "dump": Path("/var/lib/ambari-maxkey/dump"),
        }
        values = cfg.settings(parameters())
        with patch.object(runtime, "unit") as unit_call, \
                patch.object(runtime, "reload_units") as reload_units:
            runtime._write_units(values, JDK, paths)
        names = [call[0][0] for call in unit_call.call_args_list]
        self.assertEqual(names, list(cfg.UNIT_ORDER))
        self.assertEqual(reload_units.call_count, 1)
        for call in unit_call.call_args_list:
            self.assertEqual(call[0][1], "maxkey")
        backend = unit_call.call_args_list[0]
        self.assertEqual(backend[0][2], JDK["java_binary"])
        self.assertIn("maxkey-boot.jar", backend[0][5])
        # The backend contains only the --spring.config.additional-location option,
        # never database credentials or JWT secrets.
        self.assertNotIn(DATABASE_PASSWORD, backend[0][5])
        self.assertNotIn(ADMIN_PASSWORD, backend[0][5])
        gateway = unit_call.call_args_list[2]
        self.assertEqual(gateway[0][2], cfg.NGINX_BIN)
        self.assertIn("-c " + str(cfg.CONFIG_DIR / cfg.NGINX_CONF), gateway[0][5])


if __name__ == "__main__":
    unittest.main()

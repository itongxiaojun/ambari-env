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
PACK = ROOT / "mpacks/oceanbase"
BASE = PACK / "extensions/OCEANBASE/1.0/services/OCEANBASE"
SCRIPTS = BASE / "package/scripts"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))

import oceanbase_config as cfg  # noqa: E402


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runtime = load("oceanbase_runtime_test", SCRIPTS / "runtime.py")

PASSWORD = "LabRootPass-2026X"
HOSTS = (
    "node2.ambari-cluster.local",
    "node3.ambari-cluster.local",
    "node4.ambari-cluster.local",
)
IPS = {
    HOSTS[0]: "192.0.2.12",
    HOSTS[1]: "192.0.2.13",
    HOSTS[2]: "192.0.2.14",
}


def property_value(name, property_name):
    root = ElementTree.parse(BASE / "configuration" / (name + ".xml")).getroot()
    for prop in root.findall("property"):
        if prop.findtext("name") == property_name:
            return prop.findtext("value") or ""
    raise AssertionError("property missing: " + property_name)


def parameters(**overrides):
    content = overrides.pop("config_content", property_value("oceanbase-observer-conf", "content"))
    values = {
        "component": "server",
        "hostname": HOSTS[0],
        "observer_hosts": ",".join(HOSTS),
        "cluster_name": "ambari_oceanbase",
        "cluster_id": "1",
        "mysql_port": "2881",
        "rpc_port": "2882",
        "memory_limit": "4G",
        "system_memory": "1G",
        "datafile_size": "2G",
        "log_disk_size": "4G",
        "cpu_count": "2",
        "min_full_resource_pool_memory": "1G",
        "data_directory": "/var/lib/ambari-oceanbase/data",
        "source_url": "",
        "root_password": PASSWORD,
        "native_configs": {
            "schema_version": 1,
            "types": {"oceanbase-observer-conf": {"content": content}},
        },
    }
    values.update(overrides)
    return values


def settings(**overrides):
    return cfg.settings(parameters(**overrides))


def server_rows():
    return [
        {
            "SVR_IP": IPS[host],
            "SVR_PORT": 2882,
            "ID": index + 1,
            "ZONE": "zone%d" % (index + 1),
            "SQL_PORT": 2881,
            "WITH_ROOTSERVER": "YES" if index == 0 else "NO",
            "STATUS": "ACTIVE",
            "BUILD_VERSION": "4.4.2.3_103000052026090811-010580d18be88ede",
        }
        for index, host in enumerate(HOSTS)
    ]


class FakeCursor(object):
    def __init__(self, rows):
        self.rows = rows

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, statement, params=None):
        self.statement = statement
        self.params = params

    def fetchall(self):
        return list(self.rows)


class FakeConnection(object):
    def __init__(self, rows):
        self.rows = rows

    def cursor(self):
        return FakeCursor(self.rows)


class OceanBaseMetadataTests(unittest.TestCase):
    def test_manifest_source_and_release_identity(self):
        manifest = json.loads((PACK / "mpack.json").read_text())
        source = json.loads((PACK / "source.json").read_text())
        release = json.loads((ROOT / "release.json").read_text())["packs"]["oceanbase"]
        self.assertEqual(release, {"path": "mpacks/oceanbase", "version": manifest["version"]})
        self.assertEqual(manifest["name"], "oceanbase")
        self.assertEqual(manifest["version"], "1.0.0.2")
        self.assertEqual(manifest["artifacts"][0]["type"], "extension-definitions")
        self.assertEqual(source["extension"], "OCEANBASE/1.0")
        self.assertEqual(source["service"], "OCEANBASE")
        self.assertEqual(source["component"], "OCEANBASE_SERVER")
        self.assertEqual(source["software_version"], cfg.VERSION)
        self.assertEqual(source["source"]["sha256"], cfg.SOURCE_SHA256)
        self.assertEqual(source["source"]["size_bytes"], cfg.SOURCE_SIZE)
        self.assertEqual(source["binary"]["sha256"], cfg.BINARY_SHA256)
        self.assertEqual(source["binary"]["size_bytes"], cfg.BINARY_SIZE)
        self.assertEqual(source["platforms"], [{"os": "rocky", "major": 8, "architecture": "x86_64"}])

    def test_service_metainfo_and_configuration_dependencies(self):
        root = ElementTree.parse(BASE / "metainfo.xml").getroot()
        service = root.find("services/service")
        self.assertEqual(service.findtext("name"), "OCEANBASE")
        self.assertEqual(service.findtext("version"), cfg.VERSION)
        component = service.find("components/component")
        self.assertEqual(component.findtext("name"), "OCEANBASE_SERVER")
        self.assertEqual(component.findtext("cardinality"), "1+")
        self.assertEqual(component.findtext("reassignAllowed"), "false")
        commands = [item.findtext("name") for item in
                    component.findall("customCommands/customCommand")]
        self.assertEqual(commands, ["VERSION_CHECK"])
        declared = set(item.text for item in service.findall(
            "configuration-dependencies/config-type"))
        self.assertEqual(declared, {"oceanbase-env", "oceanbase-observer-conf"})
        packages = set(item.findtext("name") for item in
                       service.findall("osSpecifics/osSpecific/packages/package"))
        self.assertIn("python3-PyMySQL", packages)
        self.assertIn("libaio", packages)
        self.assertIn("cpio", packages)
        self.assertIsNone(service.find("requiredServices"))
        extension = ElementTree.parse(PACK / "extensions/OCEANBASE/1.0/metainfo.xml").getroot()
        self.assertEqual(extension.findtext("prerequisites/min-stack-versions/stack/name"), "BIGTOP")
        self.assertEqual(extension.findtext("prerequisites/min-stack-versions/stack/version"), "3.3.0")

    def test_theme_covers_every_declared_property(self):
        types = {}
        for path in (BASE / "configuration").glob("*.xml"):
            root = ElementTree.parse(path).getroot()
            types[path.stem] = root
        properties = set()
        for name, root in types.items():
            for prop in root.findall("property"):
                properties.add(name + "/" + prop.findtext("name"))
        theme = json.loads((BASE / "themes/theme.json").read_text())
        placed = [item["config"] for item in theme["configuration"]["placement"]["configs"]]
        self.assertEqual(set(placed), properties)
        self.assertEqual(len(placed), len(set(placed)))
        self.assertEqual(len(theme["configuration"]["widgets"]), len(properties))
        password = next(prop for prop in types["oceanbase-env"].findall("property")
                        if prop.findtext("name") == "root_password")
        self.assertEqual(password.findtext("property-type"), "PASSWORD")
        self.assertEqual(password.findtext("value"), "")
        self.assertEqual(password.findtext("value-attributes/empty-value-valid"), "false")

    def test_default_observer_content_matches_packaged_xml(self):
        packaged = property_value("oceanbase-observer-conf", "content")
        self.assertEqual(packaged.rstrip("\n"), cfg.DEFAULT_OBSERVER_OPTIONS.rstrip("\n"))
        self.assertEqual(property_value("oceanbase-env", "mysql_port"), "2881")
        self.assertEqual(property_value("oceanbase-env", "rpc_port"), "2882")
        self.assertEqual(property_value("oceanbase-env", "source_url"), cfg.SOURCE_URL)

    def test_shared_file_digests_match_repository_sources(self):
        shared = json.loads((PACK / "shared-files.json").read_text())
        self.assertGreaterEqual(len(shared["files"]), 6)
        for item in shared["files"]:
            digest = hashlib.sha256((ROOT / item["source"]).read_bytes()).hexdigest()
            self.assertEqual(digest, item["digest"], item["source"])
            self.assertTrue(item["target"].startswith(
                "extensions/OCEANBASE/1.0/services/OCEANBASE/package/scripts/"))


class OceanBaseConfigurationTests(unittest.TestCase):
    def test_default_settings_zones_digest_and_role_check(self):
        values = settings()
        self.assertEqual(values["observer_hosts"], HOSTS)
        self.assertEqual(values["zones"], {
            HOSTS[0]: "zone1", HOSTS[1]: "zone2", HOSTS[2]: "zone3"})
        self.assertEqual(values["mysql_port"], 2881)
        self.assertEqual(values["rpc_port"], 2882)
        self.assertEqual(values["data_directory"], "/var/lib/ambari-oceanbase/data")
        self.assertEqual(values["source_url"], cfg.SOURCE_URL)
        digest = cfg.configuration_digest(values, cfg.render_options(parameters(), values)[1])
        self.assertEqual(digest, cfg.render_configuration(parameters(), values)[3])
        check_values = cfg.settings(parameters(component="check", hostname="node1.ambari.cluster"))
        self.assertEqual(check_values["observer_hosts"], HOSTS)
        with self.assertRaises(Exception):
            cfg.settings(parameters(component="server", hostname="node1.ambari.cluster"))

    def test_invalid_settings_are_rejected(self):
        cases = [
            {"observer_hosts": "node2,node2"},
            {"observer_hosts": "bad host"},
            {"mysql_port": "2882"},
            {"cluster_name": "bad name"},
            {"cluster_name": "-bad"},
            {"cluster_id": "0"},
            {"memory_limit": "1G"},
            {"memory_limit": "not-a-size"},
            {"system_memory": "4G"},
            {"datafile_size": "512M"},
            {"log_disk_size": "0G"},
            {"min_full_resource_pool_memory": "512M"},
            {"cpu_count": "0"},
            {"data_directory": "/tmp/oceanbase"},
            {"data_directory": "/var/lib/ambari-oceanbase"},
            {"source_url": "ftp://example.com/oceanbase.rpm"},
            {"source_url": "https://example.com/oceanbase.tgz"},
            {"root_password": "short1A"},
            {"root_password": "onlylowercase123"},
            {"root_password": "PASSWORD1234"},
        ]
        for overrides in cases:
            with self.subTest(overrides=overrides):
                with self.assertRaises(Exception):
                    settings(**overrides)

    def test_render_options_default_and_edits(self):
        params = parameters()
        values = cfg.settings(params)
        content, options, option_string, digest = cfg.render_configuration(params, values)
        self.assertIn("memory_limit=4G", content)
        self.assertNotIn("{{", content)
        self.assertEqual(options["memory_limit"], "4G")
        self.assertEqual(options["__min_full_resource_pool_memory"], "1073741824")
        self.assertEqual(options["enable_syslog_recycle"], "true")
        self.assertEqual(option_string.split(",")[0], "memory_limit=4G")
        self.assertEqual(digest, cfg.configuration_digest(values, options))

        edited = params["native_configs"]["types"]["oceanbase-observer-conf"]["content"]
        edited = edited.replace("enable_syslog_recycle=true", "enable_syslog_recycle=false")
        edited_params = parameters(config_content=edited)
        edited_values = cfg.settings(edited_params)
        _, edited_options, _, edited_digest = cfg.render_configuration(edited_params, edited_values)
        self.assertEqual(edited_options["enable_syslog_recycle"], "false")
        self.assertNotEqual(digest, edited_digest)

        extra = params["native_configs"]["types"]["oceanbase-observer-conf"]["content"] + "net_thread_count=4\n"
        extra_params = parameters(config_content=extra)
        _, extra_options, _, _ = cfg.render_configuration(extra_params, cfg.settings(extra_params))
        self.assertEqual(extra_options["net_thread_count"], "4")

    def test_invalid_observer_content_is_rejected(self):
        base = parameters()
        content = property_value("oceanbase-observer-conf", "content")
        cases = [
            "",
            "memory_limit={{memory_limit}}\n",
            content.replace("max_syslog_file_count=4", "max_syslog_file_count=4\nmax_syslog_file_count=5"),
            content.replace("memory_limit={{memory_limit}}", "memory_limit=4G"),
            content + "cluster_name=overwrite\n",
            content + "badline\n",
            content + "bad key=value\n",
            content + "bad_value=a,b\n",
            content + "unknown_param={{unknown}}\n",
            content.replace("{{memory_limit}}", "{{cluster_name}}"),
            content.replace("enable_syslog_wf=false", "enable_syslog_wf=false\n# {{unknown}}"),
        ]
        for item in cases:
            with self.subTest(content=item[:60]):
                params = copy.deepcopy(base)
                params["native_configs"]["types"]["oceanbase-observer-conf"]["content"] = item
                with self.assertRaises(Exception):
                    cfg.render_configuration(params, cfg.settings(params))


class OceanBaseRuntimeHelperTests(unittest.TestCase):
    def test_expected_configuration_contains_no_password_secret(self):
        params = parameters()
        values = cfg.settings(params)
        with patch.object(runtime, "resolve_ip", side_effect=lambda host: IPS[host]):
            expected = runtime._expected_configuration(values, params)
        self.assertEqual(expected["local_ip"], IPS[HOSTS[0]])
        self.assertEqual(expected["local_zone"], "zone1")
        self.assertEqual(
            expected["rs_list"],
            "%s:2882:2881;%s:2882:2881;%s:2882:2881"
            % (IPS[HOSTS[0]], IPS[HOSTS[1]], IPS[HOSTS[2]]),
        )
        self.assertEqual(
            expected["bootstrap_sql"],
            "ALTER SYSTEM BOOTSTRAP ZONE 'zone1' SERVER '%s:2882', "
            "ZONE 'zone2' SERVER '%s:2882', ZONE 'zone3' SERVER '%s:2882'"
            % (IPS[HOSTS[0]], IPS[HOSTS[1]], IPS[HOSTS[2]]),
        )
        self.assertIn("-I " + IPS[HOSTS[0]], expected["unit_text"])
        self.assertIn("-n ambari_oceanbase", expected["unit_text"])
        self.assertIn("-c 1", expected["unit_text"])
        self.assertNotIn(PASSWORD, expected["unit_text"])
        self.assertNotIn(PASSWORD, expected["runtime_text"])
        self.assertNotIn(PASSWORD, expected["content"])

    def test_bootstrap_sql_and_rs_list_single_host(self):
        self.assertEqual(
            runtime._bootstrap_sql([("zone1", "127.0.0.1", 2882)]),
            "ALTER SYSTEM BOOTSTRAP ZONE 'zone1' SERVER '127.0.0.1:2882'",
        )
        values = dict(settings(observer_hosts=HOSTS[0], hostname=HOSTS[0]),
                      observer_hosts=(HOSTS[0],))
        self.assertEqual(runtime._rs_list(values, IPS), IPS[HOSTS[0]] + ":2882:2881")

    def test_server_rows_single_and_multi(self):
        values = settings()
        rows = server_rows()
        details = runtime._verify_server_rows(rows, values, IPS)
        self.assertEqual(len(details), 3)
        self.assertEqual(sum(1 for item in details if item["with_rootserver"]), 1)

        multi_root = copy.deepcopy(rows)
        multi_root[1]["WITH_ROOTSERVER"] = "YES"
        runtime._verify_server_rows(multi_root, values, IPS)

        bad_status = copy.deepcopy(rows)
        bad_status[1]["STATUS"] = "INACTIVE"
        with self.assertRaises(Exception):
            runtime._verify_server_rows(bad_status, values, IPS)

        bad_build = copy.deepcopy(rows)
        bad_build[0]["BUILD_VERSION"] = "4.3.0.0"
        with self.assertRaises(Exception):
            runtime._verify_server_rows(bad_build, values, IPS)

        wrong_member = copy.deepcopy(rows)
        wrong_member[0]["SVR_IP"] = "192.0.2.99"
        with self.assertRaises(Exception):
            runtime._verify_server_rows(wrong_member, values, IPS)

        no_root = copy.deepcopy(rows)
        for row in no_root:
            row["WITH_ROOTSERVER"] = "NO"
        with self.assertRaises(Exception):
            runtime._verify_server_rows(no_root, values, IPS)

    def test_live_parameters_normalization_and_drift_detection(self):
        values = settings()
        options = {
            "memory_limit": "4G",
            "system_memory": "1G",
            "datafile_size": "2G",
            "log_disk_size": "4G",
            "cpu_count": "2",
            "__min_full_resource_pool_memory": "1073741824",
            "enable_syslog_recycle": "true",
            "max_syslog_file_count": "4",
            "enable_syslog_wf": "false",
        }
        rows = []
        for index, host in enumerate(HOSTS):
            ip = IPS[host]
            rows.extend([
                (ip, 2882, "cluster", "ambari_oceanbase", "STRING"),
                (ip, 2882, "cluster_id", "1", "INT"),
                (ip, 2882, "memory_limit", "4G", "CAPACITY"),
                (ip, 2882, "system_memory", "1024M", "CAPACITY"),
                (ip, 2882, "datafile_size", "2G", "CAPACITY"),
                (ip, 2882, "log_disk_size", "4096M", "CAPACITY"),
                (ip, 2882, "cpu_count", "2", "INT"),
                (ip, 2882, "__min_full_resource_pool_memory", "1073741824", "INT"),
                (ip, 2882, "enable_syslog_recycle", "True", "BOOL"),
                (ip, 2882, "max_syslog_file_count", "4", "INT"),
                (ip, 2882, "enable_syslog_wf", "False", "BOOL"),
            ])
        checked = runtime._verify_live_parameters(
            FakeConnection(rows), values, options, IPS
        )
        self.assertEqual(checked, len(HOSTS) * (len(options) + 2))

        drifted = [row if not (row[2] == "memory_limit" and row[0] == IPS[HOSTS[1]])
                   else (row[0], row[1], row[2], "8G", row[4]) for row in rows]
        with self.assertRaises(Exception):
            runtime._verify_live_parameters(FakeConnection(drifted), values, options, IPS)

        missing = [row for row in rows if not (
            row[2] == "enable_syslog_wf" and row[0] == IPS[HOSTS[2]])]
        with self.assertRaises(Exception):
            runtime._verify_live_parameters(FakeConnection(missing), values, options, IPS)

    def test_stop_accepts_failed_state_and_clears_it(self):
        params = parameters()
        values = cfg.settings(params)
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "started.json"
            marker.write_text("{}")
            with patch.object(runtime.cfg, "MARKER", marker), \
                    patch.object(runtime, "unit_observation",
                                 side_effect=RuntimeError("Systemd unit is not inactive")), \
                    patch.object(runtime, "_systemd_state",
                                 side_effect=[{"active_state": "failed"},
                                              {"active_state": "inactive"}]), \
                    patch.object(runtime, "_reset_failed_unit") as reset:
                result = runtime.stop(values, params)
            self.assertFalse(marker.exists())
            reset.assert_called_once()
            self.assertEqual(result["systemd"]["active_state"], "inactive")
            self.assertTrue(result["data_preserved"])


    def test_parameter_normalization(self):
        self.assertEqual(runtime._normalize_parameter("4G", "CAPACITY"),
                         runtime._normalize_parameter("4096M", "CAPACITY"))
        self.assertEqual(runtime._normalize_parameter("True", "BOOL"), "true")
        self.assertEqual(runtime._normalize_parameter("1073741824", "INT"), 1073741824)
        self.assertEqual(runtime._normalize_parameter("1G", "CAPACITY"), 1073741824)
        self.assertEqual(runtime._normalize_parameter("ambari_oceanbase", "STRING"),
                         "ambari_oceanbase")


if __name__ == "__main__":
    unittest.main()

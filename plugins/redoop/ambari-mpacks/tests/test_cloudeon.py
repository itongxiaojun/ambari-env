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
from unittest.mock import patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "mpacks/cloudeon/extensions/CLOUDEON/1.0/services/CLOUDEON/package/scripts"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))
import cloudeon_config as cfg  # noqa: E402


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runtime = load("cloudeon_runtime_test", SCRIPTS / "runtime.py")
launcher = load("cloudeon_launcher_test", SCRIPTS / "launcher.py")


def parameters():
    return {
        "component": "server",
        "hostname": "node1.example",
        "server_host": "node1.example",
        "server_port": "7700",
        "data_directory": "/var/lib/ambari-cloudeon",
        "db_mode": "h2",
        "mysql_host": "",
        "mysql_port": "3306",
        "mysql_database": "cloudeon",
        "mysql_user": "cloudeon",
        "mysql_password": "",
        "jvm_min_mb": "1024",
        "jvm_max_mb": "2024",
        "source_url": "",
        "native_configs": {"schema_version": 1, "types": {}},
    }


class CloudeonTests(unittest.TestCase):
    def test_manifest_source_release_and_metadata(self):
        manifest = json.loads((ROOT / "mpacks/cloudeon/mpack.json").read_text())
        source = json.loads((ROOT / "mpacks/cloudeon/source.json").read_text())
        release = json.loads((ROOT / "release.json").read_text())["packs"]["cloudeon"]
        self.assertEqual(release, {"path": "mpacks/cloudeon", "version": manifest["version"]})
        self.assertEqual(manifest["name"], "cloudeon")
        self.assertEqual(manifest["version"], "1.0.0.2")
        self.assertEqual(manifest["artifacts"][0]["type"], "extension-definitions")
        self.assertEqual(source["service"], "CLOUDEON")
        self.assertEqual(source["component"], "CLOUDEON_SERVER")
        self.assertEqual(source["software_version"], cfg.VERSION)
        self.assertEqual(source["source"]["sha256"], cfg.SOURCE_SHA256)
        self.assertEqual(source["source"]["sha512"], cfg.SOURCE_SHA512)
        self.assertEqual(source["source"]["url"], cfg.SOURCE_URL)

        metadata = ElementTree.parse(SCRIPTS.parent.parent / "metainfo.xml").getroot()
        self.assertEqual(metadata.findtext("services/service/name"), "CLOUDEON")
        self.assertEqual(metadata.findtext("services/service/version"), cfg.SERVICE_VERSION)
        self.assertEqual(metadata.findtext(
            "services/service/components/component/name"), "CLOUDEON_SERVER")
        extension = ElementTree.parse(SCRIPTS.parent.parent.parent.parent / "metainfo.xml").getroot()
        self.assertEqual(extension.findtext(
            "prerequisites/min-stack-versions/stack/name"), "BIGTOP")
        self.assertEqual(extension.findtext(
            "prerequisites/min-stack-versions/stack/version"), "3.3.0")

    def test_configuration_metadata_theme_and_quicklinks(self):
        base = SCRIPTS.parent.parent
        types = {path.stem: ElementTree.parse(str(path)).getroot()
                 for path in (base / "configuration").glob("*.xml")}
        properties = {item.findtext("name"): item for root in types.values()
                      for item in root.findall("property")}
        self.assertIn("server_port", properties)
        self.assertIn("mysql_password", properties)
        self.assertEqual(properties["mysql_password"].findtext("property-type"), "PASSWORD")
        self.assertFalse(properties["mysql_password"].findtext("value"))
        self.assertFalse(properties["mysql_host"].findtext("value"))
        theme = json.loads((base / "themes/theme.json").read_text())["configuration"]
        placed = {item["config"] for item in theme["placement"]["configs"]}
        self.assertEqual(placed, {"cloudeon-env/" + name for name in properties})
        links = json.loads((base / "quicklinks/quicklinks.json").read_text())["configuration"]["links"]
        self.assertTrue(links)
        for link in links:
            self.assertEqual(link["component_name"], "CLOUDEON_SERVER")
            self.assertEqual(link["port"]["site"], "cloudeon-env")
            self.assertIn(link["port"]["http_property"], properties)

    def test_shared_file_digests(self):
        manifest = json.loads((ROOT / "mpacks/cloudeon/shared-files.json").read_text())
        self.assertEqual(manifest["schema_version"], 1)
        for item in manifest["files"]:
            self.assertEqual(
                hashlib.sha256((ROOT / item["source"]).read_bytes()).hexdigest(), item["digest"])

    def test_settings_defaults_and_validation(self):
        values = cfg.settings(parameters())
        self.assertEqual(values["server_host"], "node1.example")
        self.assertEqual(values["server_port"], 7700)
        self.assertEqual(values["db_mode"], "h2")
        self.assertEqual(values["data_directory"], "/var/lib/ambari-cloudeon")
        self.assertEqual(values["source_url"], cfg.SOURCE_URL)
        self.assertEqual(len(cfg.configuration_digest(values)), 64)
        changed = dict(parameters(), server_port="17700")
        self.assertNotEqual(cfg.configuration_digest(values), cfg.configuration_digest(cfg.settings(changed)))
        self.assertEqual(cfg.configuration_digest(values),
                         cfg.configuration_digest(cfg.settings(dict(parameters(), source_url="https://example.test/x.tar.gz"))))
        for name, value in (("server_port", "0"), ("server_port", "70000"),
                            ("db_mode", "postgres"), ("jvm_min_mb", "9000"),
                            ("jvm_max_mb", "100"), ("data_directory", "/tmp/cloudeon"),
                            ("source_url", "ftp://example.test/cloudeon.tar.gz"),
                            ("hostname", "other.example")):
            with self.subTest(name=name, value=value), self.assertRaises(Exception):
                cfg.settings(dict(parameters(), **{name: value}))
        mysql = dict(parameters(), db_mode="mysql", mysql_host="db.example",
                     mysql_port="3306", mysql_database="cloudeon",
                     mysql_user="cloudeon", mysql_password="private-test-value")
        values = cfg.settings(mysql)
        self.assertEqual(values["mysql_host"], "db.example")
        self.assertEqual(values["mysql_password"], "private-test-value")
        for change in ({"mysql_host": ""}, {"mysql_password": ""}, {"mysql_user": ""}):
            with self.subTest(change=change), self.assertRaises(Exception):
                cfg.settings(dict(mysql, **change))

    def test_runtime_document_contains_effective_settings_and_no_source_url(self):
        with patch.object(runtime, "java_binary", return_value="/usr/bin/java"), \
                patch.object(runtime.cfg, "APPLICATION_CONF", runtime.cfg.INSTALL_HOME / "conf/application.yaml"):
            document = runtime.runtime_document(cfg.settings(parameters()))
        self.assertEqual(document["java"], "/usr/bin/java")
        self.assertEqual(document["environment"]["DB_ACTIVE"], "h2")
        self.assertEqual(document["environment"]["PROFILE_ACTIVE"], "prod")
        self.assertIn("-Xms1024M", document["command"])
        self.assertIn("-Xmx2024M", document["command"])
        self.assertIn("--spring.h2.console.enabled=false", document["command"])
        self.assertNotIn("MYSQL_PASSWORD", document["environment"])
        self.assertNotIn("source_url", document)
        mysql = dict(parameters(), db_mode="mysql", mysql_host="db.example",
                     mysql_port="3306", mysql_database="cloudeon",
                     mysql_user="cloudeon", mysql_password="private-test-value")
        with patch.object(runtime, "java_binary", return_value="/usr/bin/java"):
            document = runtime.runtime_document(cfg.settings(mysql))
        self.assertEqual(document["environment"]["MYSQL_HOST"], "db.example")
        self.assertEqual(document["environment"]["MYSQL_PASSWORD"], "private-test-value")
        self.assertNotIn("private-test-value", json.dumps(document["command"]))

    def test_archive_extraction_rejects_links_and_traversal(self):
        prefix = "cloudeon-assembly-v" + cfg.VERSION
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "ok.tar.gz"
            with tarfile.open(archive, "w:gz") as stream:
                info = tarfile.TarInfo(prefix + "/lib/example.txt")
                info.size = 4
                stream.addfile(info, io.BytesIO(b"data"))
            target = root / "target"
            runtime.extract(archive, target)
            self.assertEqual((target / "lib/example.txt").read_bytes(), b"data")
            for name, link in ((prefix + "/../escape", None),
                               (prefix + "/link", prefix + "/lib/example.txt")):
                with tempfile.TemporaryDirectory() as other:
                    bad = Path(other) / "bad.tar.gz"
                    with tarfile.open(bad, "w:gz") as stream:
                        if link is None:
                            info = tarfile.TarInfo(name)
                            info.size = 1
                            stream.addfile(info, io.BytesIO(b"x"))
                        else:
                            info = tarfile.TarInfo(name)
                            info.type = tarfile.SYMTYPE
                            info.linkname = link
                            stream.addfile(info)
                    with self.assertRaises(ValueError):
                        runtime.extract(bad, Path(other) / "target")

    def test_launcher_marker_is_a_digest_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime_file = root / "runtime.json"
            marker = root / "started.json"
            valid_runtime = {"java": "/usr/bin/java", "command": ["/usr/bin/java", "-version"],
                             "home": "/opt/cloudeon", "environment": {"A": "B"}}
            self.assertEqual(launcher.validate(valid_runtime)[1], {"A": "B"})
            data = b'{"mysql_password":"do-not-reveal"}'
            runtime_file.write_bytes(data)
            with patch.object(launcher, "RUNTIME", runtime_file), \
                    patch.object(launcher, "MARKER", marker):
                launcher.write_marker(data)
            self.assertNotIn("do-not-reveal", marker.read_text())
            self.assertEqual(json.loads(marker.read_text()),
                             {"schema_version": 1,
                              "runtime_sha256": hashlib.sha256(data).hexdigest()})

    def test_configuration_marker_detects_stale_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime_file = root / "runtime.json"
            marker = root / "started.json"
            runtime_file.write_bytes(b"first")
            with patch.object(runtime.cfg, "RUNTIME", runtime_file), \
                    patch.object(runtime.cfg, "MARKER", marker):
                self.assertFalse(runtime.configuration_applied())
                marker.write_text(json.dumps({
                    "schema_version": 1,
                    "runtime_sha256": hashlib.sha256(b"first").hexdigest(),
                }))
                self.assertTrue(runtime.configuration_applied())
                runtime_file.write_bytes(b"changed")
                self.assertFalse(runtime.configuration_applied())

    def test_start_does_not_restart_an_active_healthy_service(self):
        with patch.object(runtime, "unit_observation",
                          return_value={"active_state": "active"}) as unit_observation, \
                patch.object(runtime, "configuration_applied", return_value=True), \
                patch.object(runtime, "health", return_value=True):
            observed = runtime.start_service(cfg.settings(parameters()))
        self.assertTrue(observed["health"])
        unit_observation.assert_called_once_with(cfg.UNIT, None)

if __name__ == "__main__":
    unittest.main()

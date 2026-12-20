"""
Licensed to the Apache Software Foundation (ASF) under one
or more contributor license agreements.  See the NOTICE file
distributed with this work for additional information
regarding copyright ownership.  The ASF licenses this file
to You under the Apache License, Version 2.0 (the
"License"); you may not use this file except in compliance
with the License.  You may obtain a copy of the License at
http://www.apache.org/licenses/LICENSE-2.0
Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
"""

import importlib.util
import json
import sys
import unittest
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "shared"))
SERVICE = ROOT / "mpacks/openldap/extensions/OPENLDAP/1.0/services/OPENLDAP"
sys.path.insert(0, str(SERVICE / "package/scripts"))
spec = importlib.util.spec_from_file_location(
    "openldap_config_test", str(SERVICE / "package/scripts/openldap_config.py"))
config = importlib.util.module_from_spec(spec)
spec.loader.exec_module(config)


def parameters():
    return {
        "base_dn": "dc=example,dc=com",
        "root_dn": "cn=admin,dc=example,dc=com",
        "ldap_port": "389",
        "root_password": "",
        "source_url": "",
        "native_configs": {"schema_version": 1, "types": {
            "openldap-conf": {"content": "suffix {{base_dn}}\nrootdn {{root_dn}}\n"}}},
    }


class OpenLdapTests(unittest.TestCase):
    def test_manifest_source_and_release_identity(self):
        manifest = json.loads((ROOT / "mpacks/openldap/mpack.json").read_text())
        release = json.loads((ROOT / "release.json").read_text())["packs"]["openldap"]
        source = json.loads((ROOT / "mpacks/openldap/source.json").read_text())
        self.assertEqual(release, {"path": "mpacks/openldap", "version": manifest["version"]})
        self.assertEqual(manifest["name"], "openldap")
        self.assertEqual(manifest["artifacts"][0]["type"], "extension-definitions")
        self.assertEqual(source["source"]["sha256"], config.SOURCE_SHA256)
        self.assertEqual(source["source"]["sha512"], config.SOURCE_SHA512)
        self.assertEqual(source["source"]["sha3_512"], config.SOURCE_SHA3_512)
        self.assertEqual(len(config.SOURCE_SHA512), 128)
        metadata = ElementTree.parse(SERVICE / "metainfo.xml").getroot()
        self.assertEqual(metadata.findtext("services/service/name"), "OPENLDAP")
        self.assertEqual([item.text for item in metadata.findall(
            "services/service/components/component/name")], ["OPENLDAP_SERVER"])

    def test_native_configuration_metadata_and_theme(self):
        types = {path.stem: ElementTree.parse(path).getroot()
                 for path in (SERVICE / "configuration").glob("*.xml")}
        declared = {item.text for item in ElementTree.parse(SERVICE / "metainfo.xml").findall(
            ".//configuration-dependencies/config-type")}
        self.assertLessEqual(set(types), declared)
        properties = {kind + "/" + item.findtext("name") for kind, root in types.items()
                      for item in root.findall("property")}
        theme = json.loads((SERVICE / "themes/theme.json").read_text())["configuration"]
        placed = [item["config"] for item in theme["placement"]["configs"]]
        self.assertEqual(set(placed), properties)
        self.assertEqual(len(placed), len(set(placed)))
        for item in types["openldap-env"].findall("property"):
            if item.findtext("name") == "root_password":
                self.assertEqual(item.findtext("property-type"), "PASSWORD")
                self.assertFalse(item.findtext("value"))

    def test_configuration_identity_validation_and_digest(self):
        values = config.settings(parameters())
        self.assertEqual(values["base_dn"], "dc=example,dc=com")
        self.assertEqual(values["ldap_port"], 389)
        self.assertEqual(values["source_url"], config.DEFAULT_SOURCE_URL)
        digest = config.digest_for(values)
        self.assertEqual(digest, config.configuration_digest(parameters()))
        changed = dict(parameters(), ldap_port="1389")
        self.assertNotEqual(digest, config.configuration_digest(changed))
        for name, value in (("base_dn", "dc=example;dc=com"),
                            ("base_dn", "dc=example,dc=com\nrootpw x"),
                            ("root_dn", "cn=admin,dc=other,dc=com"),
                            ("ldap_port", "70000"),
                            ("source_url", "ftp://example.com/openldap.tgz")):
            with self.subTest(name=name, value=value):
                candidate = parameters()
                candidate[name] = value
                with self.assertRaises(Exception):
                    config.settings(candidate)
        self.assertEqual(config.ssha("changeit", b"12345678"),
                         config.ssha("changeit", b"12345678"))
        self.assertNotEqual(config.ssha("changeit", b"12345678"),
                            config.ssha("changeit", b"87654321"))

    def test_ldif_identity_and_parse(self):
        base = config.base_entry_ldif("dc=example,dc=com")
        self.assertTrue(base.startswith("dn: dc=example,dc=com\n"))
        self.assertIn("dc: example\n", base)
        marker = config.marker_entry_ldif("dc=example,dc=com", "a" * 64)
        self.assertIn("dn: cn=ambari-openldap-health,dc=example,dc=com\n", marker)
        self.assertIn("description: " + "a" * 64 + "\n", marker)
        entries = config.parse_ldif(
            "dn: dc=example,dc=com\ndescription: one\n\ndn: cn=marker,dc=example,dc=com\n")
        self.assertEqual(entries[0]["dn"], ["dc=example,dc=com"])
        self.assertEqual(entries[1]["dn"], ["cn=marker,dc=example,dc=com"])


if __name__ == "__main__":
    unittest.main()

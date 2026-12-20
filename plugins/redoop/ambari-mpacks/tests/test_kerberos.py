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
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "shared"))
SERVICE = ROOT / "mpacks/kerberos/extensions/KRB5/1.0/services/KRB5"
sys.path.insert(0, str(SERVICE / "package/scripts"))
spec = importlib.util.spec_from_file_location(
    "kdc_config_test", str(SERVICE / "package/scripts/kdc_config.py"))
config = importlib.util.module_from_spec(spec)
spec.loader.exec_module(config)

HOST = "node1.ambari-cluster.local"
LDAP_HOST = "ldap1.ambari-cluster.local"
TEMP_DIRECTORY = "/private/tmp" if Path("/private/tmp").is_dir() else None


def load_configurations():
    values = {}
    for path in (SERVICE / "configuration").glob("*.xml"):
        properties = {}
        for item in ElementTree.parse(str(path)).getroot().findall("property"):
            name = item.findtext("name")
            value = item.findtext("value")
            properties[name] = value if value is not None else ""
        values[path.stem] = properties
    return values


def parameters():
    return config.parameters_from_configurations(load_configurations(), HOST)


def ldap_configurations():
    values = load_configurations()
    values["krb5-config"].update({
        "kdc.backend": "openldap",
        "ldap_kerberos_container_dn": "cn=krbContainer,ou=Kerberos,dc=example,dc=com",
        "ldap_kdc_dn": "cn=kdc-srv,ou=Control,dc=example,dc=com",
        "ldap_kadmind_dn": "cn=kdc-adm,ou=Control,dc=example,dc=com",
        "kdc.ldap_kdc_password": "kdc-service-password",
        "kdc.ldap_kadmind_password": "kadmind-service-password",
    })
    values["openldap-env"] = {
        "base_dn": "dc=example,dc=com",
        "root_dn": "cn=admin,dc=example,dc=com",
        "ldap_port": "389",
        "root_password": "openldap-root-password",
    }
    return values


def ldap_parameters():
    return config.parameters_from_configurations(
        ldap_configurations(), HOST, {"openldap_server_hosts": [LDAP_HOST]}
    )


class KerberosTests(unittest.TestCase):
    def test_manifest_source_and_release_identity(self):
        manifest = json.loads((ROOT / "mpacks/kerberos/mpack.json").read_text())
        release = json.loads((ROOT / "release.json").read_text())["packs"]["kerberos"]
        source = json.loads((ROOT / "mpacks/kerberos/source.json").read_text())
        self.assertEqual(release, {"path": "mpacks/kerberos", "version": manifest["version"]})
        self.assertEqual(manifest["name"], "kerberos")
        self.assertEqual(manifest["version"], "1.0.1.0")
        self.assertEqual(manifest["artifacts"][0]["type"], "extension-definitions")
        self.assertEqual(source["software"], "MIT Kerberos")
        self.assertEqual(source["backend"], "local KDB database (default) or OpenLDAP kldap backend")
        self.assertTrue({"krb5-server", "krb5-server-ldap", "openldap-clients"}.issubset(
            source["packages"]))
        metadata = ElementTree.parse(SERVICE / "metainfo.xml").getroot()
        self.assertEqual(metadata.findtext("services/service/name"), "KRB5")
        self.assertEqual([item.text for item in metadata.findall(
            "services/service/components/component/name")], ["KRB5_MASTER"])
        self.assertEqual(metadata.findtext("services/service/components/component/cardinality"), "1")
        declarations = {item.text for item in metadata.findall(
            ".//configuration-dependencies/config-type")}
        self.assertEqual(declarations, {
            "krb5-config", "krb5-env", "kdc-conf", "kdc-ldap-conf", "kadm5-acl",
        })
        self.assertIn("VERSION_CHECK", {item.text for item in metadata.findall(
            ".//customCommand/name")})
        packages = {item.text for item in metadata.findall(".//osSpecific/packages/package/name")}
        self.assertTrue({"krb5-server", "krb5-workstation", "krb5-server-ldap",
                         "openldap-clients", "python3-dbus",
                         "python3-gobject-base"}.issubset(packages))
        role_order = json.loads((SERVICE / "role_command_order.json").read_text())["general_deps"]
        self.assertEqual(role_order["KRB5_MASTER-START"], ["OPENLDAP_SERVER-START"])
        self.assertEqual(role_order["KRB5_MASTER-INSTALL"], ["OPENLDAP_SERVER-INSTALL"])
        self.assertEqual(role_order["OPENLDAP_SERVER-STOP"], ["KRB5_MASTER-STOP"])
        extension = ElementTree.parse(
            ROOT / "mpacks/kerberos/extensions/KRB5/1.0/metainfo.xml").getroot()
        self.assertEqual(extension.findtext("prerequisites/min-stack-versions/stack/name"), "REDOOP")
        self.assertEqual(extension.findtext("prerequisites/min-stack-versions/stack/version"), "9.2.0")

    def test_configuration_metadata_and_theme(self):
        types = {path.stem: ElementTree.parse(path).getroot()
                 for path in (SERVICE / "configuration").glob("*.xml")}
        declared = {item.text for item in ElementTree.parse(SERVICE / "metainfo.xml").findall(
            ".//configuration-dependencies/config-type")}
        self.assertEqual(set(types), declared)
        properties = {kind + "/" + item.findtext("name") for kind, root in types.items()
                      for item in root.findall("property")}
        theme = json.loads((SERVICE / "themes/theme.json").read_text())["configuration"]
        placed = [item["config"] for item in theme["placement"]["configs"]]
        widgets = [item["config"] for item in theme["widgets"]]
        self.assertEqual(set(placed), properties)
        self.assertEqual(len(placed), len(set(placed)))
        self.assertEqual(set(widgets), properties)
        self.assertEqual(len(widgets), len(set(widgets)))
        properties_by_name = {item.findtext("name"): item
                              for item in types["krb5-config"].findall("property")}
        for name in ("kdc.adminpassword", "kdc.ldap_admin_password",
                     "kdc.ldap_kdc_password", "kdc.ldap_kadmind_password"):
            self.assertEqual(properties_by_name[name].findtext("property-type"), "PASSWORD")
            self.assertFalse(properties_by_name[name].findtext("value"))
        self.assertEqual(properties_by_name["kdc.backend"].findtext("value"), "local")
        for kind in ("krb5-env", "kdc-conf", "kdc-ldap-conf", "kadm5-acl"):
            item = types[kind].find("property")
            self.assertEqual(item.findtext("name"), "content")
            self.assertEqual(item.findtext("value-attributes/type"), "content")
            self.assertTrue(item.findtext("value-attributes/property-file-name"))
        self.assertIn("kdc.backend", properties_by_name)

    def test_settings_validation(self):
        values = config.settings(parameters())
        self.assertEqual(values["realm"], "EXAMPLE.COM")
        self.assertEqual(values["domain"], "example.com")
        self.assertEqual(values["admin"], "root/admin")
        self.assertEqual(values["admin_password"], "")
        self.assertEqual(values["kdc_port"], 88)
        self.assertEqual(values["kadmin_port"], 749)
        self.assertEqual(values["kpasswd_port"], 464)
        self.assertEqual(values["kdc_host"], HOST)
        self.assertEqual(values["backend"], "local")
        self.assertEqual(values["ldap_servers"], [])
        self.assertEqual(values["ldap_kerberos_container_dn"], "")
        for name, value in (("kdc.realm", "example.com"),
                            ("kdc.realm", ""),
                            ("kdc.realm", "EXAMPLE COM"),
                            ("kdc.domain", "Example.com"),
                            ("kdc.admin", "root/admin@EXAMPLE.COM"),
                            ("kdc.port", "70000"),
                            ("kdc.port", "abc"),
                            ("kdc.port", True),
                            ("kdc.kadmin_port", "0"),
                            ("kdc.kpasswd_port", "65536"),
                            ("kdc.adminpassword", "short"),
                            ("kdc.adminpassword", "long-enough\nvalue"),
                            ("kdc.backend", "oracle"),
                            ("kdc_host", "bad host")):
            with self.subTest(name=name, value=value):
                candidate = parameters()
                candidate[name] = value
                with self.assertRaises(Exception):
                    config.settings(candidate)
        candidate = parameters()
        del candidate["kdc.port"]
        self.assertEqual(config.settings(candidate)["kdc_port"], 88)

    def test_render_and_digest(self):
        values, rendered, digest = config.expected(parameters())
        self.assertEqual(rendered["krb5.conf"].count(values["realm"]), 4)
        self.assertIn("kdc = " + HOST + ":88", rendered["krb5.conf"])
        self.assertIn("admin_server = " + HOST + ":749", rendered["krb5.conf"])
        self.assertIn("kpasswd_server = " + HOST + ":464", rendered["krb5.conf"])
        self.assertIn("database_name = " + config.DB, rendered["kdc.conf"])
        self.assertIn("key_stash_file = " + config.STASH, rendered["kdc.conf"])
        self.assertIn("acl_file = " + config.ACL_FILE, rendered["kdc.conf"])
        self.assertIn("admin_keytab = " + config.ADMIN_KEYTAB, rendered["kdc.conf"])
        self.assertIn("root/admin@EXAMPLE.COM *", rendered["kadm5.acl"])
        self.assertIn("*/admin@EXAMPLE.COM *", rendered["kadm5.acl"])
        self.assertIn("ambari-kdc-check@EXAMPLE.COM l", rendered["kadm5.acl"])
        for value in rendered.values():
            self.assertNotIn("{{", value)
        self.assertEqual(digest, config.digest_for(values, rendered))
        changed = parameters()
        changed["kdc.domain"] = "example.net"
        self.assertNotEqual(digest, config.expected(changed)[2])
        changed = parameters()
        changed["kdc.adminpassword"] = "A-very-long-password"
        self.assertEqual(digest, config.expected(changed)[2])
        changed = parameters()
        changed["native_configs"]["types"]["kdc-conf"]["content"] += "# comment\n"
        self.assertNotEqual(digest, config.expected(changed)[2])

    def test_invalid_configuration(self):
        values, rendered, unused = config.expected(parameters())
        cases = []
        broken = dict(rendered, **{"krb5.conf": rendered["krb5.conf"].replace(
            "default_realm = EXAMPLE.COM", "default_realm = OTHER.COM")})
        cases.append(("default realm", broken))
        broken = dict(rendered, **{"kdc.conf": rendered["kdc.conf"].replace(
            "kdc_ports = 88", "kdc_ports = 89")})
        cases.append(("kdc ports", broken))
        broken = dict(rendered, **{"kdc.conf": rendered["kdc.conf"].replace(
            "database_name = " + config.DB, "database_name = /tmp/other")})
        cases.append(("database path", broken))
        broken = dict(rendered, **{"kadm5.acl": rendered["kadm5.acl"].replace(
            "root/admin@EXAMPLE.COM *", "# removed").replace(
            "*/admin@EXAMPLE.COM *", "# wildcard removed")})
        cases.append(("administrator ACL", broken))
        broken = dict(rendered, **{"kadm5.acl": rendered["kadm5.acl"].replace(
            "ambari-kdc-check@EXAMPLE.COM l", "ambari-kdc-check@EXAMPLE.COM i")})
        cases.append(("service-check ACL", broken))
        broken = dict(rendered, **{"kdc.conf": rendered["kdc.conf"].replace(
            " [logging]", "\n [logging]").replace("kdc_ports = 88", "kdc_ports = 88 {")})
        cases.append(("unbalanced block", broken))
        for name, candidate in cases:
            with self.subTest(name=name):
                with self.assertRaises(Exception):
                    config.validate_configuration(values, candidate)
        candidate = parameters()
        candidate["native_configs"]["types"]["kdc-conf"]["content"] = "realm={{unknown}}\n"
        with self.assertRaises(Exception):
            config.render_configuration(candidate)
        candidate = parameters()
        del candidate["native_configs"]["types"]["kdc-conf"]
        with self.assertRaises(Exception):
            config.render_configuration(candidate)

    def test_state_identity_and_applied_state(self):
        values, rendered, unused = config.expected(parameters())
        with tempfile.TemporaryDirectory(dir=TEMP_DIRECTORY) as directory:
            root = Path(directory)
            conf = root / "conf"
            data = root / "data"
            conf.mkdir()
            data.mkdir()
            state = {
                "schema_version": 1,
                "realm": values["realm"],
                "host": values["kdc_host"],
                "status": "ready",
            }
            (data / "state.json").write_text(json.dumps(state, sort_keys=True) + "\n", encoding="utf-8")
            (conf / "admin.secret").write_text(json.dumps({
                "schema_version": 1,
                "principal": config.admin_full(values),
                "password": "generated-password",
            }, sort_keys=True) + "\n", encoding="utf-8")
            for filename, text in rendered.items():
                (conf / filename).write_text(text, encoding="utf-8")
            (data / "configuration.sha256").write_text(
                config.digest_for(values, rendered) + "\n", encoding="utf-8")
            applied = config.verify_applied(values, rendered, conf_dir=str(conf), data_dir=str(data))
            self.assertEqual(applied["configuration_sha256"], config.digest_for(values, rendered))
            with self.assertRaises(Exception):
                changed = dict(values, admin_password="A-new-password")
                config.verify_applied(changed, rendered, conf_dir=str(conf), data_dir=str(data))
            (conf / "krb5.conf").write_text(rendered["krb5.conf"] + "# changed\n", encoding="utf-8")
            with self.assertRaises(Exception):
                config.verify_applied(values, rendered, conf_dir=str(conf), data_dir=str(data))
            (data / "state.json").write_text(
                json.dumps(dict(state, realm="OTHER.COM"), sort_keys=True) + "\n", encoding="utf-8")
            with self.assertRaises(Exception):
                config.check_state_identity(values, str(data / "state.json"))

    def test_ldap_settings_validation(self):
        values = config.settings(ldap_parameters())
        self.assertEqual(values["backend"], "openldap")
        self.assertEqual(values["ldap_servers"], ["ldap://" + LDAP_HOST + ":389/"])
        self.assertEqual(values["ldap_kerberos_container_dn"],
                         "cn=krbContainer,ou=Kerberos,dc=example,dc=com")
        self.assertEqual(values["ldap_kdc_dn"], "cn=kdc-srv,ou=Control,dc=example,dc=com")
        self.assertEqual(values["ldap_kadmind_dn"], "cn=kdc-adm,ou=Control,dc=example,dc=com")
        self.assertEqual(values["ldap_admin_dn"], "cn=admin,dc=example,dc=com")
        self.assertEqual(values["ldap_admin_password"], "openldap-root-password")
        self.assertEqual(values["ldap_kdc_password"], "kdc-service-password")
        self.assertEqual(values["ldap_kadmind_password"], "kadmind-service-password")

        probe = config.probe_settings(values)
        self.assertEqual(probe["backend"], "openldap")
        self.assertEqual(probe["ldap_admin_password"], "openldap-root-password")
        self.assertEqual(probe["ldap_kdc_password"], "kdc-service-password")
        self.assertEqual(probe["ldap_kadmind_password"], "kadmind-service-password")
        local_probe = config.probe_settings(config.settings(parameters()))
        self.assertNotIn("ldap_admin_password", local_probe)
        self.assertNotIn("ldap_servers", local_probe)

        candidate = ldap_parameters()
        candidate["kdc.ldap_servers"] = "ldap://ldap1.example.com:389/, ldaps://ldap2.example.com:636/"
        candidate["kdc.ldap_admin_dn"] = "cn=manager,ou=Control,dc=example,dc=com"
        candidate["kdc.ldap_admin_password"] = "explicit-admin-password"
        explicit = config.settings(candidate)
        self.assertEqual(explicit["ldap_servers"], [
            "ldap://ldap1.example.com:389/", "ldaps://ldap2.example.com:636/",
        ])
        self.assertEqual(explicit["ldap_admin_dn"], "cn=manager,ou=Control,dc=example,dc=com")
        self.assertEqual(explicit["ldap_admin_password"], "explicit-admin-password")

        derived = config.parameters_from_configurations(
            ldap_configurations(), HOST,
            {"openldap_server_hosts": ["ldap1.example.com", "ldap2.example.com"]},
        )
        self.assertEqual(config.settings(derived)["ldap_servers"], [
            "ldap://ldap1.example.com:389/", "ldap://ldap2.example.com:389/",
        ])

        cases = []
        candidate = ldap_parameters()
        candidate["kdc.ldap_kdc_password"] = ""
        cases.append(("missing kdc service password", candidate))
        candidate = ldap_parameters()
        candidate["kdc.ldap_admin_password"] = ""
        candidate["openldap"]["root_password"] = ""
        cases.append(("missing LDAP admin password", candidate))
        candidate = ldap_parameters()
        candidate["ldap_kerberos_container_dn"] = "not-a-dn"
        cases.append(("invalid container DN", candidate))
        candidate = ldap_parameters()
        candidate["ldap_kdc_dn"] = "cn=bad,=x"
        cases.append(("invalid service DN", candidate))
        candidate = ldap_parameters()
        candidate["kdc.ldap_servers"] = "http://ldap.example.com/"
        cases.append(("wrong LDAP scheme", candidate))
        candidate = ldap_parameters()
        candidate["kdc.ldap_servers"] = "ldap://user:pass@ldap.example.com/"
        cases.append(("LDAP URL credentials", candidate))
        candidate = ldap_parameters()
        candidate["kdc.ldap_servers"] = "ldap://ldap.example.com/?x=1"
        cases.append(("LDAP URL query", candidate))
        candidate = config.parameters_from_configurations(ldap_configurations(), HOST, {})
        cases.append(("no LDAP hosts", candidate))
        candidate = ldap_parameters()
        candidate["openldap"]["port"] = "70000"
        candidate["kdc.ldap_servers"] = ""
        cases.append(("LDAP port out of range", candidate))
        for name, candidate in cases:
            with self.subTest(name=name):
                with self.assertRaises(Exception):
                    config.settings(candidate)

    def test_ldap_render_validation_and_digest(self):
        ldap_params = ldap_parameters()
        values, rendered, digest = config.expected(ldap_params)
        config.validate_configuration(values, rendered)
        self.assertNotIn("{{", rendered["kdc.conf"])
        self.assertIn("database_module = openldap_ldapconf", rendered["kdc.conf"])
        self.assertIn("db_library = kldap", rendered["kdc.conf"])
        self.assertIn("ldap_servers = ldap://" + LDAP_HOST + ":389/", rendered["kdc.conf"])
        self.assertIn("ldap_kdc_dn = cn=kdc-srv,ou=Control,dc=example,dc=com", rendered["kdc.conf"])
        self.assertIn("ldap_service_password_file = " + config.SERVICE_PASSWORD_FILE,
                      rendered["kdc.conf"])
        self.assertNotIn("database_name", rendered["kdc.conf"])
        self.assertEqual(digest, config.digest_for(values, rendered))
        local_values, local_rendered, local_digest = config.expected(parameters())
        self.assertEqual(config.settings(ldap_params)["backend"], "openldap")
        self.assertNotEqual(local_digest, digest)

        for name in ("kdc.adminpassword", "kdc.ldap_kdc_password",
                     "kdc.ldap_kadmind_password", "kdc.ldap_admin_password"):
            changed = ldap_parameters()
            changed[name] = "a-different-long-password"
            with self.subTest(password=name):
                self.assertEqual(digest, config.expected(changed)[2])
        changed = ldap_parameters()
        changed["ldap_kerberos_container_dn"] = "cn=other,ou=Kerberos,dc=example,dc=com"
        self.assertNotEqual(digest, config.expected(changed)[2])

        cases = []
        for name, old, new in (
            ("wrong database library", "db_library = kldap", "db_library = db2"),
            ("missing database module", "database_module = openldap_ldapconf", "# removed"),
            ("wrong ldap servers", "ldap_servers = ldap://" + LDAP_HOST + ":389/",
             "ldap_servers = ldap://other.example.com:389/"),
            ("wrong container DN",
             "ldap_kerberos_container_dn = cn=krbContainer,ou=Kerberos,dc=example,dc=com",
             "ldap_kerberos_container_dn = cn=other,ou=Kerberos,dc=example,dc=com"),
            ("wrong kdc DN", "ldap_kdc_dn = cn=kdc-srv,ou=Control,dc=example,dc=com",
             "ldap_kdc_dn = cn=other,ou=Control,dc=example,dc=com"),
            ("wrong service password file",
             "ldap_service_password_file = " + config.SERVICE_PASSWORD_FILE,
             "ldap_service_password_file = /tmp/other"),
            ("missing module block", "openldap_ldapconf = {", "other_module = {"),
        ):
            broken = dict(rendered, **{"kdc.conf": rendered["kdc.conf"].replace(old, new)})
            self.assertNotEqual(broken["kdc.conf"], rendered["kdc.conf"], name + " mutation")
            cases.append((name, broken))
        broken = dict(rendered, **{"kdc.conf": rendered["kdc.conf"].replace(
            "  database_module = openldap_ldapconf",
            "  database_name = /var/lib/ambari-kdc/principal\n"
            "  database_module = openldap_ldapconf")})
        cases.append(("local database_name in LDAP mode", broken))
        broken = dict(rendered, **{"kdc.conf": rendered["kdc.conf"].replace(
            "ldap_conns_per_server = 5", "ldap_conns_per_server = 999")})
        cases.append(("LDAP connection limit", broken))
        for name, candidate in cases:
            with self.subTest(name=name):
                with self.assertRaises(Exception):
                    config.validate_configuration(values, candidate)
        candidate = ldap_parameters()
        candidate["native_configs"]["types"]["kdc-ldap-conf"]["content"] += "\n{{unknown}}\n"
        with self.assertRaises(Exception):
            config.render_configuration(candidate)

    def test_state_backend_and_ldap_applied(self):
        values, rendered, digest = config.expected(ldap_parameters())
        with tempfile.TemporaryDirectory(dir=TEMP_DIRECTORY) as directory:
            root = Path(directory)
            conf = root / "conf"
            data = root / "data"
            conf.mkdir()
            data.mkdir()
            state = {
                "schema_version": 1,
                "backend": "openldap",
                "realm": values["realm"],
                "host": values["kdc_host"],
                "status": "ready",
                "ldap_kerberos_container_dn": values["ldap_kerberos_container_dn"],
            }
            state_path = data / "state.json"
            state_path.write_text(json.dumps(state, sort_keys=True) + "\n", encoding="utf-8")
            (conf / "admin.secret").write_text(json.dumps({
                "schema_version": 1,
                "principal": config.admin_full(values),
                "password": "generated-password",
            }, sort_keys=True) + "\n", encoding="utf-8")
            for filename, text in rendered.items():
                (conf / filename).write_text(text, encoding="utf-8")
            (data / "configuration.sha256").write_text(
                config.digest_for(values, rendered) + "\n", encoding="utf-8")
            applied = config.verify_applied(values, rendered, conf_dir=str(conf), data_dir=str(data))
            self.assertEqual(applied["state"]["backend"], "openldap")
            self.assertEqual(applied["state"]["ldap_kerberos_container_dn"],
                             values["ldap_kerberos_container_dn"])

            state_path.write_text(json.dumps(dict(state, backend="local"), sort_keys=True) + "\n",
                                  encoding="utf-8")
            with self.assertRaises(Exception):
                config.verify_applied(values, rendered, conf_dir=str(conf), data_dir=str(data))
            state_path.write_text(json.dumps(dict(state, realm="OTHER.COM"), sort_keys=True) + "\n",
                                  encoding="utf-8")
            with self.assertRaises(Exception):
                config.check_state_identity(values, str(state_path))
            state_path.write_text(json.dumps(dict(
                state, ldap_kerberos_container_dn="cn=other,ou=Kerberos,dc=example,dc=com",
            ), sort_keys=True) + "\n", encoding="utf-8")
            with self.assertRaises(Exception):
                config.check_state_identity(values, str(state_path))
            state_path.write_text(json.dumps({
                "schema_version": 1, "realm": values["realm"],
                "host": values["kdc_host"], "status": "ready",
            }, sort_keys=True) + "\n", encoding="utf-8")
            with self.assertRaises(Exception):
                config.check_state_identity(values, str(state_path))

    def test_admin_secret_helpers(self):
        values = config.settings(parameters())
        with tempfile.TemporaryDirectory(dir=TEMP_DIRECTORY) as directory:
            path = str(Path(directory) / "admin.secret")
            self.assertIsNone(config.read_admin_secret(path))
            self.assertEqual(config.effective_admin_password(values, path), "")
            Path(path).write_text(json.dumps({
                "schema_version": 1,
                "principal": config.admin_full(values),
                "password": "generated-password",
            }, sort_keys=True) + "\n", encoding="utf-8")
            secret = config.read_admin_secret(path)
            self.assertEqual(secret["principal"], "root/admin@EXAMPLE.COM")
            self.assertEqual(config.effective_admin_password(values, path), "generated-password")
            configured = dict(values, admin_password="explicit-password")
            self.assertEqual(config.effective_admin_password(configured, path), "explicit-password")


if __name__ == "__main__":
    unittest.main()

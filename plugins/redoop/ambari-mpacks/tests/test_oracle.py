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

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "mpacks/oracle/extensions/ORACLE/1.0/services/ORACLE/package/scripts"
BASE = ROOT / "mpacks/oracle/extensions/ORACLE/1.0/services/ORACLE"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))

import oracle_config  # noqa: E402

runtime_spec = importlib.util.spec_from_file_location("oracle_runtime_test", str(SCRIPTS / "runtime.py"))
runtime = importlib.util.module_from_spec(runtime_spec)
runtime_spec.loader.exec_module(runtime)

PASSWORD = "Abcd1234Xyz.-"
HOST = "node4.ambari-cluster.local"


def config_content():
    root = ElementTree.parse(str(BASE / "configuration/oracle-conf.xml")).getroot()
    for prop in root.findall("property"):
        if prop.findtext("name") == "content":
            return prop.findtext("value") or ""
    raise AssertionError("oracle-conf default content is missing")


def parameters(**overrides):
    values = {
        "component": "server",
        "hostname": HOST,
        "server_host": HOST,
        "oracle_sys_password": PASSWORD,
        "accept_free_terms": "true",
        "source_url": "",
        "preinstall_url": "",
        "native_configs": {
            "schema_version": 1,
            "types": {"oracle-conf": {"content": config_content()}},
        },
    }
    values.update(overrides)
    return values


def settings(**overrides):
    return oracle_config.parse_parameters(parameters(**overrides))


def request(action, **overrides):
    return {
        "schema_version": 1,
        "definition_snapshot": "a" * 64,
        "execution_id": "12345678-1234-4234-8234-123456789abc",
        "task_id": 5,
        "action": action,
        "parameters": parameters(**overrides),
    }


def good_facts():
    return {
        "available": True,
        "instance": {"name": "FREE", "status": "OPEN", "version": "23.0.0.0.0",
                     "database_status": "ACTIVE"},
        "banner": "Oracle AI Database 26ai Free Release 23.26.4.0.0 - Develop, Learn, and Run for Free",
        "database": {"name": "FREE", "open_mode": "READ WRITE", "role": "PRIMARY"},
        "pdbs": {"FREEPDB1": "READ WRITE"},
        "charset": "AL32UTF8",
        "params": {"db_domain": "", "db_name": "FREE", "db_unique_name": "FREE"},
        "datafiles": ["/opt/oracle/oradata/FREE/system01.dbf",
                      "/opt/oracle/oradata/FREEPDB1/users01.dbf"],
    }


def good_listener(port=1521):
    return {
        "available": True,
        "completed": True,
        "ports": [port],
        "services": ["FREE", "freepdb1"],
        "instances": {"FREE": "READY"},
    }


class OracleMetadataTests(unittest.TestCase):
    def test_package_metadata(self):
        source = json.loads((ROOT / "mpacks/oracle/source.json").read_text())
        self.assertEqual(source["extension"], "ORACLE/1.0")
        self.assertEqual(source["service"], "ORACLE")
        self.assertEqual(source["component"], "ORACLE_SERVER")
        self.assertEqual(source["software"], "Oracle AI Database 26ai")
        self.assertEqual(source.get("software_edition"), "Free")
        self.assertEqual(source["software_license"], "Oracle Free Use Terms and Conditions")
        self.assertEqual(source["software_version"], "23.26.4")
        self.assertEqual(source["source"]["sha256"], oracle_config.MAIN_SHA256)
        self.assertEqual(source["preinstall"]["sha256"], oracle_config.PREINSTALL_SHA256)
        self.assertEqual(source["source"]["size_bytes"], 1528894184)
        self.assertEqual(source["limits"]["user_data_gib"], 12)
        self.assertEqual(source["limits"]["patches"], "none")

    def test_service_metainfo_is_single_node(self):
        root = ElementTree.parse(str(BASE / "metainfo.xml")).getroot()
        service = root.find("services/service")
        self.assertEqual(service.findtext("name"), "ORACLE")
        component = service.find("components/component")
        self.assertEqual(component.findtext("name"), "ORACLE_SERVER")
        self.assertEqual(component.findtext("cardinality"), "1")
        self.assertEqual(service.findtext("displayName"), "Oracle AI Database 26ai")
        self.assertIn("Free edition", service.findtext("comment"))
        self.assertEqual(service.findtext("version"), "23.26.4")
        self.assertIsNone(service.find("requiredServices"))
        commands = [item.findtext("name") for item in component.findall("customCommands/customCommand")]
        self.assertEqual(commands, ["VERSION_CHECK"])

    def test_theme_parses(self):
        value = json.loads((BASE / "themes/theme.json").read_text())
        self.assertIn("configuration", value)
        self.assertIn("widgets", value["configuration"])
        configs = [item["config"] for item in value["configuration"]["placement"]["configs"]]
        self.assertIn("oracle-conf/content", configs)
        self.assertIn("oracle-env/oracle_sys_password", configs)

    def test_default_sysconfig_matches_packaged_xml(self):
        parsed = oracle_config.parse_sysconfig(config_content())
        self.assertEqual(parsed["LISTENER_PORT"], "1521")
        self.assertEqual(parsed["CHARSET"], "AL32UTF8")
        self.assertEqual(parsed["DBFILE_DEST"], "/opt/oracle/oradata")
        self.assertEqual(parsed["DB_DOMAIN"], "")
        self.assertEqual(parsed["CONFIGURE_TDE"], "false")
        self.assertEqual(parsed["SKIP_VALIDATIONS"], "false")


class OracleConfigurationTests(unittest.TestCase):
    def test_parameters_and_effective_urls(self):
        value = settings()
        self.assertEqual(value["listener_port"], 1521)
        self.assertEqual(value["source_url"], oracle_config.MAIN_URL)
        self.assertEqual(value["preinstall_url"], oracle_config.PREINSTALL_URL)
        self.assertEqual(value["server_host"], HOST)
        self.assertTrue(value["accept_free_terms"])

    def test_password_policy(self):
        self.assertEqual(oracle_config.password_value(PASSWORD), PASSWORD)
        for bad in ("short", "Abcd1234", "abcd1234@xyz", "ABCD1234@XYZ",
                    "Abcd1234 Xyz", "Abcd1234Xyz$", "Abcd1234Xyz;", "Abcd1234Xyz@", "A" * 31):
            with self.assertRaises(oracle_config.ConfigurationError):
                oracle_config.password_value(bad)

    def test_password_record(self):
        record = oracle_config.new_password_record(PASSWORD)
        self.assertTrue(oracle_config.password_matches(PASSWORD, record))
        self.assertFalse(oracle_config.password_matches(PASSWORD + "x", record))
        record["digest"] = "0" * 64
        self.assertFalse(oracle_config.password_matches(PASSWORD, record))

    def test_sysconfig_rejects_unsafe_or_unsupported_values(self):
        content = config_content()
        cases = [
            content.replace("LISTENER_PORT=1521", "LISTENER_PORT=0"),
            content.replace("LISTENER_PORT=1521", "LISTENER_PORT=abc"),
            content.replace("CHARSET=AL32UTF8", "CHARSET=UTF-16"),
            content.replace("DBFILE_DEST=/opt/oracle/oradata", "DBFILE_DEST=/tmp/oradata"),
            content.replace("DBFILE_DEST=/opt/oracle/oradata", "DBFILE_DEST=/opt/oracle/../etc"),
            content.replace("CONFIGURE_TDE=false", "CONFIGURE_TDE=true"),
            content.replace("SKIP_VALIDATIONS=false", "SKIP_VALIDATIONS=true"),
            content.replace("ENCRYPT_TABLESPACES=", "ENCRYPT_TABLESPACES=ALL"),
            content.replace("DB_DOMAIN=", "DB_DOMAIN=bad domain"),
            content.replace("LISTENER_PORT=1521", "LISTENER_PORT=1521; echo x"),
            content.replace("LISTENER_PORT=1521", "UNKNOWN=1\nLISTENER_PORT=1521"),
            content.replace("LISTENER_PORT=1521\n", ""),
            content.replace("\n", "\r\n"),
        ]
        for value in cases:
            with self.assertRaises(oracle_config.ConfigurationError):
                oracle_config.parse_sysconfig(value)

    def test_urls_require_https_without_credentials(self):
        for bad in ("http://example.test/a.rpm", "https://u:p@example.test/a.rpm",
                    "https://example.test/a.rpm?token=x", "https://example.test/a.rpm#frag"):
            with self.assertRaises(oracle_config.ConfigurationError):
                oracle_config.parse_parameters(parameters(source_url=bad))

    def test_require_terms(self):
        value = settings(accept_free_terms="false")
        with self.assertRaises(oracle_config.ConfigurationError):
            runtime.require_terms(value)
        value = settings()
        runtime.require_terms(value)

    def test_creation_identity_and_hash(self):
        value = settings()
        identity = oracle_config.initial_identity(value)
        self.assertEqual(identity["listener_port"], 1521)
        self.assertEqual(identity["charset"], "AL32UTF8")
        self.assertEqual(oracle_config.identity_sha256(value), oracle_config.identity_sha256(value))


class OracleProtocolTests(unittest.TestCase):
    def test_parse_sql_facts(self):
        output = (
            "INSTANCE|FREE|OPEN|23.0.0.0.0|ACTIVE\n"
            "BANNER|Oracle AI Database 26ai Free Release 23.26.4.0.0 - Develop, Learn, and Run for Free\n"
            "DATABASE|FREE|READ WRITE|PRIMARY\n"
            "PDB|FREEPDB1|READ WRITE\n"
            "PARAM|db_domain|\n"
            "PARAM|db_name|FREE\n"
            "CHARSET|AL32UTF8\n"
            "DATAFILE|/opt/oracle/oradata/FREE/system01.dbf\n"
            "no rows selected\n"
        )
        facts = runtime.parse_sql_facts(output)
        self.assertEqual(facts["instance"]["status"], "OPEN")
        self.assertEqual(facts["database"]["open_mode"], "READ WRITE")
        self.assertEqual(facts["pdbs"]["FREEPDB1"], "READ WRITE")
        self.assertEqual(facts["params"]["db_domain"], "")
        self.assertEqual(facts["charset"], "AL32UTF8")
        self.assertIn("23.26.4.0.0", facts["banner"])
        self.assertEqual(len(facts["datafiles"]), 1)

    def test_readiness_success_and_failures(self):
        value = settings()
        self.assertEqual(runtime.readiness(value, good_facts(), good_listener()), [])
        broken = good_facts()
        broken["pdbs"]["FREEPDB1"] = "MOUNTED"
        errors = runtime.readiness(value, broken, good_listener())
        self.assertTrue(any("FREEPDB1" in error for error in errors))
        wrong_port = good_listener(1522)
        errors = runtime.readiness(value, good_facts(), wrong_port)
        self.assertTrue(any("configured port" in error for error in errors))

    def test_validate_against_state_detects_drift(self):
        value = settings()
        state = {"config": oracle_config.initial_identity(value),
                 "password": oracle_config.new_password_record(PASSWORD)}
        self.assertEqual(
            runtime.validate_against_state(value, state, good_facts(), good_listener()), [])
        state["config"] = dict(state["config"], charset="UTF8")
        errors = runtime.validate_against_state(value, state, good_facts(), good_listener())
        self.assertIn("creation settings are not applied", errors)
        state = {"config": oracle_config.initial_identity(value),
                 "password": oracle_config.new_password_record("Other1234Xyz.-")}
        errors = runtime.validate_against_state(value, state, good_facts(), good_listener())
        self.assertIn("recorded database password differs from the protected configuration", errors)


class OracleLifecycleTests(unittest.TestCase):
    def test_check_success_exposes_no_password(self):
        value = settings()
        state = {"config": oracle_config.initial_identity(value),
                 "password": oracle_config.new_password_record(PASSWORD),
                 "config_sha256": "a" * 64}
        installed = {"package": {"name": "oracle-ai-database-free-26ai", "version": "23.26.4",
                                 "release": "1", "architecture": "x86_64"},
                     "preinstall": {"name": "oracle-ai-database-preinstall-26ai", "version": "1.0",
                                    "release": "1.el8", "architecture": "x86_64"}}
        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "require_host"), \
                patch.object(runtime, "installed_info", return_value=installed), \
                patch.object(runtime, "applied_state", return_value=(state, True)), \
                patch.object(runtime, "sql_facts", return_value=good_facts()), \
                patch.object(runtime, "listener_facts", return_value=good_listener()):
            result = runtime.check(value)
        self.assertTrue(result["configuration_applied"])
        self.assertEqual(result["sid"], "FREE")
        self.assertEqual(result["pdb"], "FREEPDB1")
        self.assertEqual(result["listener_port"], 1521)
        self.assertEqual(result["datafile_dest"], "/opt/oracle/oradata")
        self.assertTrue(result["password_fingerprint_checked"])
        self.assertFalse(result["password_authentication_checked"])
        self.assertTrue(result["applied_config_sha256"])
        self.assertTrue(result["sysconfig_sha256"])
        self.assertNotIn(PASSWORD, json.dumps(result))

    def test_check_reports_mismatch_without_leaking_password(self):
        value = settings()
        state = {"config": oracle_config.initial_identity(value),
                 "password": oracle_config.new_password_record(PASSWORD)}
        broken = good_facts()
        broken["params"]["db_domain"] = "other.example"
        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "require_host"), \
                patch.object(runtime, "installed_info", return_value={"package": {}}), \
                patch.object(runtime, "applied_state", return_value=(state, True)), \
                patch.object(runtime, "sql_facts", return_value=broken), \
                patch.object(runtime, "listener_facts", return_value=good_listener()):
            with self.assertRaises(runtime.CheckFailure) as caught:
                runtime.check(value)
        message = caught.exception.observation["configuration_error"]
        self.assertIn("DB_DOMAIN", message)
        self.assertNotIn(PASSWORD, message)

    def test_version_uses_running_database_version(self):
        value = settings()
        installed = {"package": {"name": "oracle-ai-database-free-26ai", "version": "23.26.4",
                                 "release": "1", "architecture": "x86_64"}, "preinstall": {}}
        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "require_host"), \
                patch.object(runtime, "installed_info", return_value=installed), \
                patch.object(runtime, "database_configured", return_value=True), \
                patch.object(runtime, "sql_facts", return_value=good_facts()):
            result = runtime.version(value)
        self.assertIn("23.26.4.0.0", result["database"]["version"])
        self.assertEqual(result["software_version"], "23.26.4")

    def test_version_rejects_wrong_database_version(self):
        value = settings()
        wrong = good_facts()
        wrong["banner"] = "Oracle AI Database 26ai Free Release 23.26.3.0.0 - Develop, Learn, and Run for Free"
        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "require_host"), \
                patch.object(runtime, "installed_info", return_value={"package": {}}), \
                patch.object(runtime, "database_configured", return_value=True), \
                patch.object(runtime, "sql_facts", return_value=wrong):
            with self.assertRaises(runtime.CheckFailure):
                runtime.version(value)

    def test_version_requires_running_database_when_configured(self):
        value = settings()
        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "require_host"), \
                patch.object(runtime, "installed_info", return_value={"package": {}}), \
                patch.object(runtime, "database_configured", return_value=True), \
                patch.object(runtime, "sql_facts", return_value={"available": False}):
            with self.assertRaises(runtime.CheckFailure) as caught:
                runtime.version(value)
        self.assertIn("configured but is not running", caught.exception.observation["configuration_error"])

        value = settings()
        before = {"fs.aio-max-nr": "65536"}
        after = {"fs.aio-max-nr": "1048576"}
        resources = {"memory_total_bytes": 1, "memory_available_bytes": 1,
                     "swap_total_bytes": 0, "shm_bytes": 64 * 1024 ** 2,
                     "root_free_bytes": 100 * 1024 ** 3, "opt_free_bytes": 100 * 1024 ** 3,
                     "sysctl": before}
        installed = {"package": {"name": "oracle-ai-database-free-26ai", "version": "23.26.4",
                                 "release": "1", "architecture": "x86_64"},
                     "preinstall": {"name": "oracle-ai-database-preinstall-26ai", "version": "1.0",
                                    "release": "1.el8", "architecture": "x86_64"}}
        captured = {}
        completed = SimpleNamespace(returncode=0, stdout="installed")
        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "require_host"), \
                patch.object(runtime, "host_resources", return_value=resources), \
                patch.object(runtime, "port_conflicts", return_value=False), \
                patch.object(runtime, "read_installed_receipt", return_value=None), \
                patch.object(runtime, "rpm_query", return_value=None), \
                patch.object(runtime, "require_unmanaged_absent"), \
                patch.object(runtime, "fetch_rpm", side_effect=["/cache/main.rpm", "/cache/preinstall.rpm"]), \
                patch.object(runtime, "directory"), \
                patch.object(runtime, "subprocess") as subprocess, \
                patch.object(runtime, "write_log"), \
                patch.object(runtime, "installed_info", return_value=installed), \
                patch.object(runtime, "sysctl_snapshot", return_value=after), \
                patch.object(runtime, "host_resources", side_effect=[resources, dict(resources, sysctl=after)]), \
                patch.object(runtime, "write_installed_receipt",
                             side_effect=lambda value: captured.update(value)):
            subprocess.run.return_value = completed
            result = runtime.install(value)
        self.assertEqual(result["software_version"], "23.26.4")
        self.assertEqual(result["source_sha256"], oracle_config.MAIN_SHA256)
        self.assertEqual(result["sysctl_after"]["fs.aio-max-nr"], "1048576")
        self.assertEqual(captured["service"], "ORACLE")
        self.assertEqual(captured["preinstall_source"]["sha256"], oracle_config.PREINSTALL_SHA256)
        self.assertNotIn(PASSWORD, json.dumps(result))

    def test_main_writes_identified_result(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "request.json"
            destination = Path(temporary) / "result.json"
            source.write_text(json.dumps(request("version")))
            with patch.object(runtime, "execute", return_value={"software_version": "23.26.4"}), \
                    patch.object(runtime.sys, "argv", ["runtime.py", str(source), str(destination)]):
                runtime.main()
            value = json.loads(destination.read_text())
        self.assertEqual(value["action"], "version")
        self.assertEqual(value["outcome"], "APPLIED")
        self.assertNotIn(PASSWORD, json.dumps(value))

    def test_execute_rejects_wrong_role_for_lifecycle(self):
        with patch.object(runtime.oracle_config, "parse_parameters", return_value=settings()):
            with self.assertRaises(oracle_config.ConfigurationError):
                runtime.execute(request("install", component="check"))


if __name__ == "__main__":
    unittest.main()

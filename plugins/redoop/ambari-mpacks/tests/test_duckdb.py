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
from io import BytesIO
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
SERVICE = ROOT / "mpacks/duckdb/extensions/DUCKDB/1.0/services/DUCKDB"
SCRIPTS = SERVICE / "package/scripts"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))
import duckdb_archive as archive  # noqa: E402
import duckdb_config as cfg  # noqa: E402
from native_config import ConfigurationError  # noqa: E402

spec = importlib.util.spec_from_file_location("duckdb_runtime_test", str(SCRIPTS / "runtime.py"))
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)
launcher_spec = importlib.util.spec_from_file_location("duckdb_launcher_test", str(SCRIPTS / "launcher.py"))
launcher = importlib.util.module_from_spec(launcher_spec)
launcher_spec.loader.exec_module(launcher)

TOKEN = "AbCdEfGhIjKlMnOpQrStUvWx12345678"


def parameters(token=TOKEN, **overrides):
    value = {
        "server_host": "duckdb.test",
        "listen_host": "0.0.0.0",
        "quack_port": "9494",
        "data_directory": "/var/lib/ambari-duckdb",
        "database_file": "duckdb.duckdb",
        "threads": "4",
        "memory_limit": "2GB",
        "quack_token": token,
    }
    value.update(overrides)
    return value


def runtime_parameters(token=TOKEN, component="server", hostname="duckdb.test",
                       server_hosts="duckdb.test", **overrides):
    value = parameters(token=token, **overrides)
    value.pop("server_host", None)
    value["server_hosts"] = server_hosts
    value.update({"component": component, "hostname": hostname})
    return value


def settings_for():
    value = parameters()
    value.update({"role": "server", "host": "duckdb.test", "servers": ["duckdb.test"],
                  "execution_host": "duckdb.test",
                  "listen_host": "0.0.0.0", "port": 9494,
                  "data": Path("/var/lib/ambari-duckdb"),
                  "database_file": "duckdb.duckdb",
                  "database": Path("/var/lib/ambari-duckdb/duckdb.duckdb"),
                  "threads": 4, "memory_limit": "2GB", "token": TOKEN})
    return value


class Response:
    status = 200

    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, maximum):
        return self.payload[:maximum]


class DuckDBLauncherTests(unittest.TestCase):

    def test_launcher_redacts_the_token_from_child_logs(self):
        incoming = BytesIO(("line with " + TOKEN + " twice " + TOKEN + "\n").encode())
        outgoing = BytesIO()
        launcher.pump(incoming, outgoing, TOKEN.encode())
        self.assertEqual(outgoing.getvalue(), b"line with [REDACTED] twice [REDACTED]\n")
        self.assertNotIn(TOKEN.encode(), outgoing.getvalue())


class DuckDBMetadataTests(unittest.TestCase):
    def test_manifest_source_release_and_shared_files_agree(self):
        home = ROOT / "mpacks/duckdb"
        manifest = json.loads((home / "mpack.json").read_text())
        source = json.loads((home / "source.json").read_text())
        release = json.loads((ROOT / "release.json").read_text())["packs"]["duckdb"]
        self.assertEqual(release, {"path": "mpacks/duckdb", "version": "1.0.0.2"})
        self.assertEqual(manifest["name"], "duckdb")
        self.assertEqual(manifest["version"], "1.0.0.2")
        self.assertEqual(source["software_version"], cfg.VERSION)
        self.assertEqual(source["reported_version"], cfg.REPORTED_VERSION + " (Cyanoptera) 8d78114e90")
        self.assertEqual(source["binary"]["url"], cfg.BINARY_URL)
        self.assertEqual(source["binary"]["sha512"], cfg.BINARY_SHA512)
        self.assertEqual(source["binary"]["sha256"], "b676268be4d39e4e41a904442c9796c9914e645cc085c7505f048f2c992b5eca")
        self.assertEqual(source["binary"]["installed_sha256"], cfg.BINARY_SHA256)
        self.assertEqual(source["binary"]["archive_member"], "duckdb")
        self.assertEqual(source["extensions"]["quack"]["url"], cfg.EXTENSION_URL)
        self.assertEqual(source["extensions"]["quack"]["gzip_sha512"], cfg.EXTENSION_SHA512)
        self.assertEqual(source["extensions"]["quack"]["gzip_sha256"], cfg.EXTENSION_GZIP_SHA256)
        self.assertEqual(source["extensions"]["quack"]["sha256"], cfg.EXTENSION_SHA256)
        self.assertEqual(source["extensions"]["httpfs"]["url"], cfg.HTTPFS_URL)
        self.assertEqual(source["extensions"]["httpfs"]["gzip_sha512"], cfg.HTTPFS_GZIP_SHA512)
        self.assertEqual(source["extensions"]["httpfs"]["gzip_sha256"], cfg.HTTPFS_GZIP_SHA256)
        self.assertEqual(source["extensions"]["httpfs"]["sha256"], cfg.HTTPFS_SHA256)
        self.assertEqual(source["topology"], "MULTI_NODE_INDEPENDENT_QUACK")
        self.assertEqual(source["platforms"], [{"os": "rocky", "major": 8, "architecture": "x86_64"}])
        shared = json.loads((home / "shared-files.json").read_text())
        self.assertEqual(shared["schema_version"], 1)
        self.assertEqual(len(shared["files"]), 7)
        for item in shared["files"]:
            self.assertEqual(hashlib.sha256((ROOT / item["source"]).read_bytes()).hexdigest(), item["digest"])
            self.assertTrue(item["target"].startswith("extensions/DUCKDB/1.0/services/DUCKDB/package/scripts/"))

    def test_service_definition_declares_multi_node_topology_and_commands(self):
        metadata = ElementTree.parse(SERVICE / "metainfo.xml").getroot()
        service = metadata.find("services/service")
        self.assertEqual(service.findtext("name"), "DUCKDB")
        self.assertEqual(service.findtext("displayName"), "DuckDB")
        self.assertEqual(service.findtext("version"), cfg.VERSION)
        self.assertEqual(service.findall("requiredServices/service"), [])
        components = {item.findtext("name"): item for item in service.findall("components/component")}
        self.assertEqual(set(components), {"DUCKDB_SERVER"})
        component = components["DUCKDB_SERVER"]
        self.assertEqual(component.findtext("cardinality"), "1+")
        self.assertEqual(component.findtext("commandScript/scriptType"), "PYTHON")
        self.assertEqual(component.findtext("commandScript/script"), "scripts/server.py")
        commands = {entry.findtext("name") for entry in component.findall("customCommands/customCommand")}
        self.assertIn("VERSION_CHECK", commands)
        self.assertEqual(service.findtext("commandScript/script"), "scripts/service_check.py")
        self.assertEqual(service.findtext("themes/theme/fileName"), "theme.json")
        types = {path.stem: ElementTree.parse(path).getroot()
                 for path in (SERVICE / "configuration").glob("*.xml")}
        declared = {entry.text for entry in service.findall("configuration-dependencies/config-type")}
        self.assertEqual(set(types), declared)
        self.assertEqual(set(types), {"duckdb-env"})
        props = {kind + "/" + item.findtext("name") for kind, root in types.items()
                 for item in root.findall("property")}
        theme = json.loads((SERVICE / "themes/theme.json").read_text())["configuration"]
        placed = [entry["config"] for entry in theme["placement"]["configs"]]
        self.assertEqual(set(placed), props)
        self.assertEqual(len(placed), len(set(placed)))
        self.assertEqual({entry["config"] for entry in theme["widgets"]}, props)
        password = next(item for item in types["duckdb-env"].findall("property")
                        if item.findtext("name") == "quack_token")
        self.assertEqual(password.findtext("property-type"), "PASSWORD")
        self.assertEqual(password.findtext("value-attributes/empty-value-valid"), "false")


class DuckDBArchiveTests(unittest.TestCase):
    def test_platform_gate_accepts_only_linux_x86_64(self):
        with patch.object(archive.platform, "system", return_value="Linux"), \
                patch.object(archive.platform, "machine", return_value="x86_64"):
            archive.require_platform()
        for system, machine in (("Darwin", "x86_64"), ("Linux", "aarch64"), ("Linux", "ppc64le")):
            with self.subTest(system=system, machine=machine), \
                    patch.object(archive.platform, "system", return_value=system), \
                    patch.object(archive.platform, "machine", return_value=machine), \
                    self.assertRaises(ValueError):
                archive.require_platform()

    def receipt(self, home, version="2.0.1"):
        value = {
            "schema_version": 1, "name": "duckdb", "version": version,
            "archive_sha512": cfg.BINARY_SHA512,
            "extensions": {
                "quack": {"gzip_sha512": cfg.EXTENSION_SHA512,
                          "gzip_sha256": cfg.EXTENSION_GZIP_SHA256,
                          "sha256": cfg.EXTENSION_SHA256},
                "httpfs": {"gzip_sha512": cfg.HTTPFS_GZIP_SHA512,
                           "gzip_sha256": cfg.HTTPFS_GZIP_SHA256,
                           "sha256": cfg.HTTPFS_SHA256},
            },
        }
        (home / ".ambari-receipt.json").write_text(json.dumps(value))

    def test_verify_install_checks_receipt_and_all_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary).resolve()
            (home / "duckdb").write_text("binary")
            (home / "quack.duckdb_extension").write_text("extension")
            (home / "httpfs.duckdb_extension").write_text("extension")
            self.receipt(home)
            hashes = {"duckdb": cfg.BINARY_SHA256, "quack.duckdb_extension": cfg.EXTENSION_SHA256,
                      "httpfs.duckdb_extension": cfg.HTTPFS_SHA256}
            with patch.object(archive.platform, "system", return_value="Linux"), \
                    patch.object(archive.platform, "machine", return_value="x86_64"), \
                    patch.object(archive, "sha256_file", side_effect=lambda path: hashes[Path(path).name]):
                self.assertEqual(archive.verify_install(home)["verified_files"], 3)
            self.receipt(home, version="1.0.0")
            with patch.object(archive.platform, "system", return_value="Linux"), \
                    patch.object(archive.platform, "machine", return_value="x86_64"), \
                    self.assertRaises(ValueError):
                archive.verify_install(home)

    def test_install_reuses_a_verified_home_and_refuses_a_foreign_one(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            home = root / "home"
            home.mkdir()
            (home / "duckdb").write_text("binary")
            (home / "quack.duckdb_extension").write_text("extension")
            (home / "httpfs.duckdb_extension").write_text("extension")
            self.receipt(home)
            account = SimpleNamespace(pw_uid=os.getuid(), pw_gid=os.getgid())
            hashes = {"duckdb": cfg.BINARY_SHA256, "quack.duckdb_extension": cfg.EXTENSION_SHA256,
                      "httpfs.duckdb_extension": cfg.HTTPFS_SHA256}
            with patch.object(archive, "HOME", home), patch.object(archive.platform, "system", return_value="Linux"), \
                    patch.object(archive.platform, "machine", return_value="x86_64"), \
                    patch.object(archive, "sha256_file", side_effect=lambda path: hashes[Path(path).name]), \
                    patch.object(archive, "directory") as directory, patch("pwd.getpwnam", return_value=account):
                directory.return_value = home.parent
                self.assertEqual(archive.install()["verified_files"], 3)
            (home / "duckdb").unlink()
            with self.assertRaises(ValueError):
                with patch.object(archive, "HOME", home), \
                        patch.object(archive.platform, "system", return_value="Linux"), \
                        patch.object(archive.platform, "machine", return_value="x86_64"):
                    archive.verify_install(home)


class DuckDBConfigurationTests(unittest.TestCase):
    def test_rendered_sql_contains_required_quack_and_identity_fields(self):
        params = parameters()
        first = cfg.configuration(params)
        self.assertRegex(first["digest"], r"^[0-9a-f]{64}$")
        self.assertEqual(len(first["token_sha256"]), 64)
        self.assertIn(".bail on", first["config_sql"])
        self.assertIn(".output /dev/null", first["config_sql"])
        self.assertIn("LOAD '/opt/ambari-mpacks/duckdb/2.0.1/httpfs.duckdb_extension';", first["config_sql"])
        self.assertIn("LOAD '/opt/ambari-mpacks/duckdb/2.0.1/quack.duckdb_extension';", first["config_sql"])
        self.assertIn("CALL quack_serve('quack:0.0.0.0:9494', allow_other_hostname=true, disable_ssl=true, token='"
                      + TOKEN + "')", first["config_sql"])
        self.assertIn("SET threads = 4;", first["config_sql"])
        self.assertIn("SET memory_limit = '2GB';", first["config_sql"])
        self.assertIn("SET temp_directory = '/var/lib/ambari-duckdb/tmp';", first["config_sql"])
        self.assertIn("CREATE OR REPLACE TABLE ambari_duckdb_runtime.identity AS SELECT '"
                      + first["digest"] + "' AS configuration_sha256", first["config_sql"])
        self.assertNotIn(TOKEN, first["digest"])
        self.assertNotIn(TOKEN, first["token_sha256"])
        client = cfg.client_sql(params)
        self.assertIn("CREATE SECRET ambari_duckdb_client", client)
        self.assertIn("LOAD '/opt/ambari-mpacks/duckdb/2.0.1/httpfs.duckdb_extension';", client)
        self.assertIn("LOAD '/opt/ambari-mpacks/duckdb/2.0.1/quack.duckdb_extension';", client)
        self.assertIn(TOKEN, client)
        second = cfg.configuration(parameters(token="ZzYyXxWwVvUuTtSsRrQqPpOoNnMmLl"))
        self.assertNotEqual(first["digest"], second["digest"])
        self.assertNotEqual(first["token_sha256"], second["token_sha256"])
        changed = cfg.configuration(parameters(memory_limit="512MB", threads="8"))
        self.assertNotEqual(first["digest"], changed["digest"])
        self.assertIn("SET memory_limit = '512MB';", changed["config_sql"])
        self.assertIn("SET threads = 8;", changed["config_sql"])

    def test_configuration_rejects_unsafe_or_ambiguous_basic_settings(self):
        bad = [
            {"quack_token": "short"},
            {"quack_token": "has spaces and is definitely long enough"},
            {"quack_token": "valid_token_values_need_24_or_more_chars!"},
            {"listen_host": "http://evil"},
            {"quack_port": "0"},
            {"database_file": "../escape.duckdb"},
            {"data_directory": "/tmp/duckdb"},
            {"data_directory": "/var/lib/../etc"},
            {"memory_limit": "2GiB"},
            {"threads": "0"},
            {"threads": "10000"},
        ]
        for override in bad:
            with self.subTest(override=override), self.assertRaises(ConfigurationError):
                cfg.configuration(parameters(**override))

    def test_runtime_settings_derive_placement_and_reject_a_mismatch(self):
        request = runtime_parameters()
        settings = runtime._settings(request, True)
        self.assertEqual(settings["host"], "duckdb.test")
        self.assertEqual(settings["servers"], ["duckdb.test"])
        self.assertEqual(settings["port"], 9494)
        self.assertEqual(settings["threads"], 4)
        multi = runtime_parameters(server_hosts="b.test,a.test", hostname="a.test")
        both = runtime._settings(multi, True)
        self.assertEqual(both["servers"], ["a.test", "b.test"])
        other = dict(both)
        other["host"] = "b.test"
        self.assertNotEqual(runtime._configuration(both)["digest"], runtime._configuration(other)["digest"])
        with self.assertRaises(ConfigurationError):
            runtime._settings(runtime_parameters(hostname="other.test"), True)
        check = runtime._settings(runtime_parameters(component="check", server_hosts="a.test,b.test",
                                                     hostname="b.test"), True)
        self.assertEqual(check["role"], "check")
        self.assertEqual(check["servers"], ["a.test", "b.test"])
        with self.assertRaises(ConfigurationError):
            runtime._settings(runtime_parameters(component="check", server_hosts="a.test,b.test",
                                                 hostname="other.test"), True)
        with self.assertRaises(ConfigurationError):
            runtime._settings(runtime_parameters(server_hosts="a.test,a.test", hostname="a.test"), True)
        with self.assertRaises(ConfigurationError):
            runtime._settings(runtime_parameters(server_hosts="a.test,", hostname="a.test"), True)
        with self.assertRaises(ConfigurationError):
            runtime._settings(runtime_parameters(token=""), True)

    def test_runtime_identity_must_match_the_saved_configuration(self):
        request = runtime_parameters()
        settings = runtime._settings(request, True)
        config = cfg.configuration(parameters())
        row = {
            "version": cfg.REPORTED_VERSION, "threads": 4, "marker_rows": 1,
            "configuration_sha256": config["digest"], "token_sha256": config["token_sha256"],
            "software_version": cfg.VERSION, "hostname": "duckdb.test", "port": 9494,
            "listen_host": "0.0.0.0",
        }
        self.assertEqual(runtime._validate_identity(settings, [row], config)["threads"], 4)
        for key, value in (("configuration_sha256", "old"), ("token_sha256", "old"),
                           ("version", "v1.0.0"), ("marker_rows", 0), ("threads", 8),
                           ("hostname", "other.test"), ("port", 9495), ("listen_host", "127.0.0.1")):
            with self.subTest(key=key), self.assertRaises(ConfigurationError):
                runtime._validate_identity(settings, [dict(row, **{key: value})], config)
        with self.assertRaises(ConfigurationError):
            runtime._validate_identity(settings, [row, row], config)
        with self.assertRaisesRegex(ConfigurationError, "not been applied"):
            runtime._validate_identity(settings, [dict(row, configuration_sha256="old")], config)

    def test_client_error_redacts_the_token_and_uses_no_shell(self):
        settings = settings_for()
        settings["token"] = TOKEN
        completed = subprocess.CompletedProcess([], 1, b"", ("failed " + TOKEN).encode())
        with patch.object(runtime, "archive") as archive_mock, \
                patch.object(runtime.subprocess, "run", return_value=completed) as run:
            archive_mock.verify_install.return_value = {"version": cfg.VERSION}
            with self.assertRaises(ConfigurationError) as raised:
                runtime._run_client(settings, "SELECT 1", verify=False)
            self.assertNotIn(TOKEN, str(raised.exception))
            self.assertIn("[REDACTED]", str(raised.exception))
            self.assertIsInstance(run.call_args[0][0], list)
        completed = subprocess.CompletedProcess([], 0, b'[{"answer":42}]', b"loading")
        with patch.object(runtime.subprocess, "run", return_value=completed):
            self.assertEqual(runtime._run_client(settings, "SELECT 1", verify=False), [{"answer": 42}])

    def test_http_root_rejects_a_wrong_banner(self):
        with patch.object(runtime.urllib.request, "build_opener") as opener:
            opener.return_value.open.return_value = Response(b"This is a DuckDB Quack RPC endpoint.\n")
            runtime._http_root(settings_for())
            opener.return_value.open.return_value = Response(b"something else")
            with self.assertRaises(ConfigurationError):
                runtime._http_root(settings_for())


class DuckDBRuntimeTests(unittest.TestCase):
    def test_configure_writes_private_files_and_preserves_data_contract(self):
        account = SimpleNamespace(pw_uid=os.getuid(), pw_gid=os.getgid())
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            conf = root / "conf"
            data = root / "data"
            binary = root / "duckdb"
            startup = conf / "startup.sql"
            token_file = conf / "quack.token"
            runtime_doc = conf / "runtime.json"
            launcher = conf / "launcher.py"
            unit_dir = root / "systemd"
            settings = settings_for()
            settings.update({"data": data, "database": data / "duckdb.duckdb",
                             "database_file": "duckdb.duckdb"})
            config = {"digest": "a" * 64, "token_sha256": "b" * 64,
                      "config_sql": ".bail on\n-- " + TOKEN
                      + "\nCREATE OR REPLACE TABLE ambari_duckdb_runtime.identity AS SELECT 'a' AS configuration_sha256;\n"}
            with patch.object(runtime, "_settings", return_value=settings), \
                    patch.object(runtime, "_configuration", return_value=config), \
                    patch.object(runtime.archive, "verify_install", return_value={"version": cfg.VERSION}), \
                    patch.object(runtime, "CONF", conf), patch.object(runtime, "LAUNCHER", launcher), \
                    patch.object(runtime, "STARTUP_SQL", startup), patch.object(runtime, "TOKEN_FILE", token_file), \
                    patch.object(runtime, "RUNTIME_DOCUMENT", runtime_doc), patch.object(runtime, "BINARY", binary), \
                    patch.object(runtime, "UNIT_DIR", unit_dir), patch.object(runtime, "unit") as unit, \
                    patch.object(runtime, "reload_units"), patch("pwd.getpwnam", return_value=account):
                result = runtime.configure(runtime_parameters())
                self.assertEqual(result["configuration_sha256"], "a" * 64)
                self.assertIn(TOKEN, startup.read_text())
                self.assertEqual(token_file.read_text(), TOKEN + "\n")
                self.assertEqual((token_file.stat().st_mode & 0o777), 0o600)
                self.assertTrue(launcher.is_file())
                self.assertTrue((conf / runtime.OWNERSHIP_MARKER).is_file())
                self.assertTrue((data / runtime.OWNERSHIP_MARKER).is_file())
                self.assertNotIn(TOKEN, runtime_doc.read_text())
                self.assertTrue(unit.called)
                self.assertTrue((unit_dir / (runtime.UNIT + ".d") / "10-duckdb.conf").is_file())
                self.assertIn("KillMode=mixed", (unit_dir / (runtime.UNIT + ".d") / "10-duckdb.conf").read_text())
                self.assertTrue((data / "tmp").is_dir())
            with tempfile.TemporaryDirectory() as temporary:
                foreign = Path(temporary) / "foreign"
                foreign.mkdir()
                (foreign / "some-file").write_text("do not take over")
                with patch("pwd.getpwnam", return_value=account), self.assertRaises(ConfigurationError):
                    runtime._owned_directory(foreign, 0o750)

    def test_check_covers_every_assigned_server_and_the_executing_host(self):
        settings = settings_for()
        settings.update({"role": "check", "host": "a.test", "servers": ["a.test", "b.test"],
                         "execution_host": "a.test", "token": TOKEN})
        config = {"digest": "a" * 64, "token_sha256": "b" * 64}
        identity = {"configuration_sha256": "a" * 64, "token_sha256": "b" * 64,
                    "version": cfg.REPORTED_VERSION, "software_version": cfg.VERSION, "threads": 4}
        nodes = []

        def ready(node, supplied):
            nodes.append((node["host"], supplied["digest"]))
            if node["host"] == "b.test":
                raise ConfigurationError("b.test is not ready")
            return identity

        with patch.object(runtime, "_settings", return_value=settings), \
                patch.object(runtime, "_configuration", return_value=config), \
                patch.object(runtime.archive, "verify_install"), \
                patch.object(runtime, "_ready", side_effect=ready):
            with self.assertRaisesRegex(ConfigurationError, "b.test"):
                runtime.check(runtime_parameters(component="check", hostname="a.test"))
            self.assertEqual(nodes, [("a.test", config["digest"]), ("b.test", config["digest"])])
        nodes.clear()
        with patch.object(runtime, "_settings", return_value=settings), \
                patch.object(runtime, "_configuration", return_value=config), \
                patch.object(runtime.archive, "verify_install"), \
                patch.object(runtime, "_ready", side_effect=lambda node, supplied: identity):
            result = runtime.check(runtime_parameters(component="check", hostname="a.test"))
            self.assertEqual(result["servers"], ["a.test", "b.test"])
            self.assertEqual(result["node_count"], 2)
            self.assertEqual([item["host"] for item in result["nodes"]], ["a.test", "b.test"])
            self.assertEqual(result["check_host"], "a.test")
            self.assertTrue(result["configuration_applied"])

    def test_port_check_waits_for_a_transient_bind_conflict(self):
        attempts = []

        class FakeSocket:
            def setsockopt(self, *args):
                pass

            def bind(self, address):
                attempts.append(address)
                if len(attempts) == 1:
                    raise OSError("address already in use")

            def close(self):
                pass

        with patch.object(runtime.socket, "socket", side_effect=lambda *args: FakeSocket()), \
                patch.object(runtime.time, "sleep") as sleep:
            runtime._port_available(settings_for(), wait_seconds=5)
            self.assertEqual(len(attempts), 2)
            sleep.assert_called_once_with(1)

    def test_start_ports_are_checked_only_when_the_unit_is_not_active(self):
        settings = settings_for()
        config = {"digest": "a" * 64, "token_sha256": "b" * 64}
        identity = {"configuration_sha256": "a" * 64, "token_sha256": "b" * 64,
                    "version": cfg.REPORTED_VERSION, "software_version": cfg.VERSION, "threads": 4}
        with patch.object(runtime, "_settings", return_value=settings), \
                patch.object(runtime, "_configuration", return_value=config), \
                patch.object(runtime.archive, "verify_install"), \
                patch.object(runtime, "unit_observation", return_value={"active_state": "inactive"}) as observe, \
                patch.object(runtime, "_port_available") as port, \
                patch.object(runtime, "_wait_ready", return_value=identity):
            observe.side_effect = [{"active_state": "inactive"}, {"active_state": "active"}]
            result = runtime.start(runtime_parameters())
            port.assert_called_once_with(settings)
            self.assertTrue(result["configuration_applied"])
        with patch.object(runtime, "_settings", return_value=settings), \
                patch.object(runtime, "_configuration", return_value=config), \
                patch.object(runtime.archive, "verify_install"), \
                patch.object(runtime, "unit_observation", side_effect=[{"active_state": "active"},
                                                                      {"active_state": "active"}]), \
                patch.object(runtime, "_port_available") as port, \
                patch.object(runtime, "_wait_ready", return_value=identity):
            runtime.start(runtime_parameters())
            port.assert_not_called()

    def test_install_forwards_mirrors_and_reports_verified_software(self):
        with patch.object(runtime, "_settings", return_value=settings_for()), \
                patch.object(runtime.archive, "install", return_value={"version": cfg.VERSION}) as install, \
                patch.object(runtime.archive, "binary_version", return_value="v2.0.1 (Cyanoptera) 8d78114e90"), \
                patch.object(runtime.archive, "verify_extensions", return_value={"loaded": 2}):
            result = runtime.install(runtime_parameters(
                binary_url="https://mirror.test/duckdb.tgz",
                quack_extension_url="https://mirror.test/quack.gz",
                httpfs_extension_url="https://mirror.test/httpfs.gz"))
            self.assertEqual(result["software"]["version"], cfg.VERSION)
            self.assertEqual(install.call_args[0][0], "https://mirror.test/duckdb.tgz")
            self.assertEqual(install.call_args[0][1], "https://mirror.test/quack.gz")
            self.assertEqual(install.call_args[0][2], "https://mirror.test/httpfs.gz")


if __name__ == "__main__":
    unittest.main()

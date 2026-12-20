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
import os
import sys
import tarfile
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
SERVICE = ROOT / "mpacks/dbxio/extensions/DBX/1.0/services/DBX"
SCRIPTS = SERVICE / "package/scripts"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))

spec = importlib.util.spec_from_file_location("dbxio_runtime_test", str(SCRIPTS / "runtime.py"))
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)
import dbx_archive  # noqa: E402
import dbxio_config  # noqa: E402


def parameters(**overrides):
    value = {
        "component": "server",
        "hostname": "127.0.0.1",
        "server_host": "127.0.0.1",
        "dbx_port": "4224",
        "dbx_password": "GoodPass-123",
        "dbx_public_base_path": "/",
        "dbx_web_captcha": "off",
        "dbx_web_cookie_secure": "false",
        "dbx_log_level": "info",
        "dbx_disable_password_viewer": "false",
        "source_url": dbxio_config.SOURCE_URL,
        "native_configs": {"schema_version": 1, "types": {}},
    }
    value.update(overrides)
    return value


def digest_for(value):
    return dbxio_config.configuration_digest(dbxio_config.settings(value))


class FakeState(object):
    def __init__(self, password, version=None, captcha=False, required=True,
                 setup_required=False, page_title="DBX"):
        self.password = password
        self.version = version or runtime.BUILD_VERSION
        self.captcha = captcha
        self.required = required
        self.setup_required = setup_required
        self.page_title = page_title
        self.session = None
        self.login_attempts = 0
        self.paths = []


class FakeHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def _state(self):
        return self.server.state

    def _cookie(self):
        header = self.headers.get("Cookie", "")
        for part in header.split(";"):
            name, separator, value = part.strip().partition("=")
            if separator and name == "dbx_session":
                return value
        return None

    def _send(self, code, body, content_type="application/json", headers=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        state = self._state()
        state.paths.append(self.path)
        if self.path == "/api/auth/check":
            self._send(200, {
                "authenticated": self._cookie() == state.session,
                "required": state.required,
                "setup_required": state.setup_required,
            })
            return
        if self.path == "/api/version":
            if state.session is None or self._cookie() != state.session:
                self._send(401, b"")
                return
            self._send(200, {"version": state.version, "demoMode": False})
            return
        if self.path == "/":
            self._send(200, "<!doctype html><title>{}</title>".format(state.page_title),
                       content_type="text/html")
            return
        self._send(404, b"")

    def do_POST(self):
        state = self._state()
        state.paths.append(self.path)
        if self.path != "/api/auth/login":
            self._send(404, b"")
            return
        length = int(self.headers.get("Content-Length", "0"))
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self._send(422, b"")
            return
        state.login_attempts += 1
        if state.captcha:
            self._send(400, {"error": "captcha_invalid"})
            return
        if body.get("password") != state.password:
            self._send(401, b"")
            return
        state.session = "test-session"
        self._send(200, {"ok": True}, headers={
            "Set-Cookie": "dbx_session=test-session; Path=/; HttpOnly; SameSite=Lax",
        })


class FakeDbxServer(object):
    def __init__(self, state):
        self.state = state
        self.httpd = HTTPServer(("127.0.0.1", 0), FakeHandler)
        self.httpd.state = state
        self.thread = threading.Thread(target=self.httpd.serve_forever)
        self.thread.daemon = True

    @property
    def port(self):
        return self.httpd.server_address[1]

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


class DbxConfigTests(unittest.TestCase):
    def test_settings_validate_and_reject_unsafe_values(self):
        values = dbxio_config.settings(parameters(dbx_web_captcha="auto"))
        self.assertEqual(values["port"], 4224)
        self.assertEqual(values["web_captcha"], "auto")
        self.assertEqual(values["public_base_path"], "/")
        self.assertEqual(values["host"], "127.0.0.1")

        invalid = [
            {"dbx_password": ""},
            {"dbx_password": "short"},
            {"dbx_password": "GoodPass-123\n"},
            {"dbx_password": "GoodPass-123\tx"},
            {"dbx_port": "0"},
            {"dbx_port": "65536"},
            {"dbx_port": "abc"},
            {"dbx_public_base_path": "/dbx"},
            {"dbx_web_captcha": "never"},
            {"dbx_log_level": "verbose"},
            {"server_host": ""},
            {"server_host": "bad host"},
            {"source_url": "ftp://example.test/dbx.tar.gz"},
            {"source_url": "https://user:pass@example.test/dbx.tar.gz"},
            {"source_url": "https://example.test/dbx.zip"},
        ]
        for change in invalid:
            with self.subTest(change=change), self.assertRaises(
                    dbxio_config.ConfigurationError):
                dbxio_config.settings(parameters(**change))

    def test_runtime_rejects_tls_and_subpath_settings(self):
        self.assertEqual(
            dbxio_config.validate_runtime_settings(
                dbxio_config.settings(parameters())
            )["public_base_path"],
            "/",
        )
        with self.assertRaises(dbxio_config.ConfigurationError):
            dbxio_config.validate_runtime_settings(
                dbxio_config.settings(parameters(dbx_web_cookie_secure="true"))
            )

    def test_environment_quotes_password_and_keeps_it_out_of_summary(self):
        values = dbxio_config.settings(parameters(
            dbx_password='a"b\\c$d#e%f g',
            dbx_log_level="debug",
            dbx_disable_password_viewer="true",
        ))
        text = dbxio_config.environment_text(values)
        self.assertIn('DBX_PASSWORD="a\\"b\\\\c$d#e%f g"\n', text)
        self.assertIn('DBX_PORT="4224"\n', text)
        self.assertIn('DBX_PUBLIC_BASE_PATH="/"\n', text)
        self.assertIn('DBX_DISABLE_PASSWORD_VIEWER="1"\n', text)
        self.assertNotIn("DBX_DISABLE_PASSWORD=", text)
        self.assertNotIn("DBX_ALLOW_UNSIGNED_PLUGINS", text)

        summary = json.dumps(dbxio_config.configuration_summary(values))
        self.assertNotIn('a"b\\c$d#e%f g', summary)
        self.assertEqual(dbxio_config.configuration_summary(values)["password_configured"], True)

    def test_config_digest_changes_with_secret_and_is_not_the_secret(self):
        first = dbxio_config.settings(parameters())
        second = dbxio_config.settings(parameters(dbx_password="AnotherPass-456"))
        one = dbxio_config.configuration_digest(first)
        two = dbxio_config.configuration_digest(second)
        self.assertEqual(len(one), 64)
        self.assertNotEqual(one, two)
        self.assertNotEqual(one, dbxio_config.settings(parameters())["password"])

    def test_source_mirror_with_port_and_query_is_allowed(self):
        value = "http://192.168.100.103:8081/repository/raw/dbx/dbx.tar.gz?v=0.6.81"
        self.assertEqual(
            dbxio_config.settings(parameters(source_url=value))["source_url"], value
        )

    def test_environment_rejects_newlines_before_rendering(self):
        values = dbxio_config.settings(parameters())
        values["password"] = "GoodPass-123\ninjected"
        with self.assertRaises(dbxio_config.ConfigurationError):
            dbxio_config.environment_text(values)


class DbxMetadataTests(unittest.TestCase):
    def test_source_metadata_matches_runtime_constants(self):
        source = json.loads((ROOT / "mpacks/dbxio/source.json").read_text())
        self.assertEqual(source["service"], "DBX")
        self.assertEqual(source["component"], "DBX_SERVER")
        self.assertEqual(source["software_version"], dbxio_config.VERSION)
        self.assertEqual(source["build_version"], dbxio_config.BUILD_VERSION)
        self.assertEqual(source["source"]["sha256"], dbxio_config.ARCHIVE_SHA256)
        self.assertEqual(source["source"]["size_bytes"], dbxio_config.ARCHIVE_SIZE)
        self.assertEqual(source["source"]["file_sha256"], dbxio_config.FILE_SHA256)
        self.assertEqual(source["source"]["symlinks"], dbxio_config.SYMLINKS)
        self.assertEqual(source["source"]["url"], dbxio_config.SOURCE_URL)
        self.assertEqual(source["source_commit"], dbxio_config.COMMIT)
        self.assertEqual(source["platforms"][0]["architecture"], "x86_64")
        self.assertEqual(source["topology"], "SINGLE_SERVER")
        self.assertEqual(source["software_license"], "Apache-2.0")

    def test_manifest_and_release_index_are_consistent(self):
        manifest = json.loads((ROOT / "mpacks/dbxio/mpack.json").read_text())
        release = json.loads((ROOT / "release.json").read_text())
        self.assertEqual(manifest["name"], "dbxio")
        self.assertEqual(manifest["version"], "1.0.0.0")
        self.assertEqual(release["packs"]["dbxio"]["path"], "mpacks/dbxio")
        self.assertEqual(release["packs"]["dbxio"]["version"], "1.0.0.0")
        self.assertTrue((ROOT / "mpacks/dbxio/LICENSE").is_file())
        self.assertTrue((ROOT / "mpacks/dbxio/NOTICE").is_file())
        self.assertTrue((SCRIPTS / "third_party/dbx/LICENSE").is_file())
        self.assertTrue((SCRIPTS / "third_party/dbx/NOTICE").is_file())

    def test_shared_file_digests_match_the_locked_shared_modules(self):
        index = json.loads((ROOT / "mpacks/dbxio/shared-files.json").read_text())
        names = set()
        for entry in index["files"]:
            source = ROOT / entry["source"]
            self.assertTrue(source.is_file(), entry["source"])
            self.assertEqual(
                hashlib.sha256(source.read_bytes()).hexdigest(), entry["digest"]
            )
            self.assertTrue(entry["target"].startswith(
                "extensions/DBX/1.0/services/DBX/package/scripts/"
            ))
            names.add(entry["target"])
        self.assertIn("managed_service_v2.py", " ".join(names))

    def test_service_metadata_declares_component_commands_and_quicklinks(self):
        tree = ElementTree.parse(str(SERVICE / "metainfo.xml")).getroot()
        service = tree.find(".//services/service")
        self.assertEqual(service.findtext("name"), "DBX")
        self.assertEqual(service.findtext("version"), dbxio_config.VERSION)
        component = service.find(".//components/component")
        self.assertEqual(component.findtext("name"), "DBX_SERVER")
        self.assertEqual(component.findtext("cardinality"), "1")
        self.assertEqual(component.findtext("commandScript/script"), "scripts/server.py")
        self.assertEqual(
            component.findtext("customCommands/customCommand/name"), "VERSION_CHECK"
        )
        self.assertEqual(
            service.findtext("commandScript/script"), "scripts/service_check.py"
        )
        self.assertEqual(
            service.findtext("configuration-dependencies/config-type"), "dbx-env"
        )
        self.assertEqual(
            service.findtext("quickLinksConfigurations/quickLinksConfiguration/fileName"),
            "quicklinks.json",
        )
        self.assertEqual(
            service.findtext("themes/theme/fileName"), "theme.json"
        )

        extension = ElementTree.parse(
            str(ROOT / "mpacks/dbxio/extensions/DBX/1.0/metainfo.xml")
        ).getroot()
        stack = extension.find(".//min-stack-versions/stack")
        self.assertEqual(stack.findtext("name"), "BIGTOP")
        self.assertEqual(stack.findtext("version"), "3.3.0")

    def test_quicklink_uses_the_managed_port_and_component(self):
        quicklinks = json.loads((SERVICE / "quicklinks/quicklinks.json").read_text())
        link = quicklinks["configuration"]["links"][0]
        self.assertEqual(link["component_name"], "DBX_SERVER")
        self.assertEqual(link["url"], "%@://%@:%@/")
        self.assertEqual(link["port"]["http_property"], "dbx_port")
        self.assertEqual(link["port"]["site"], "dbx-env")
        self.assertEqual(link["port"]["http_default_port"], "4224")

    def test_configuration_xml_has_required_password_property(self):
        tree = ElementTree.parse(str(SERVICE / "configuration/dbx-env.xml")).getroot()
        properties = {item.findtext("name"): item for item in tree.findall("property")}
        password = properties["dbx_password"]
        self.assertEqual(password.findtext("property-type"), "PASSWORD")
        self.assertEqual(password.findtext("value-attributes/type"), "password")
        self.assertEqual(properties["dbx_port"].findtext("value"), "4224")
        self.assertEqual(properties["dbx_web_captcha"].findtext("value"), "off")
        self.assertIn("source_url", properties)
        self.assertNotIn("dbx_data_dir", properties)


class DbxHttpTests(unittest.TestCase):
    def test_full_check_succeeds_and_does_not_use_healthz(self):
        state = FakeState("GoodPass-123")
        with FakeDbxServer(state) as server:
            client = runtime.DbxClient("127.0.0.1", server.port)
            result = client.full_check("GoodPass-123")
        self.assertEqual(result["version"]["version"], runtime.BUILD_VERSION)
        self.assertEqual(result["page"]["title"], "DBX")
        self.assertNotIn("/healthz", state.paths)
        self.assertIn("/api/auth/check", state.paths)
        self.assertIn("/api/auth/login", state.paths)
        self.assertIn("/api/version", state.paths)

    def test_wrong_password_is_reported_without_the_secret(self):
        state = FakeState("GoodPass-123")
        with FakeDbxServer(state) as server:
            client = runtime.DbxClient("127.0.0.1", server.port)
            with self.assertRaises(runtime.CheckFailure) as failure:
                client.login("WrongPass-999")
        self.assertEqual(failure.exception.observation["stage"], "login")
        self.assertEqual(failure.exception.observation["http_status"], 401)
        self.assertNotIn("WrongPass-999", json.dumps(failure.exception.observation))

    def test_captcha_is_reported_as_blocking_authentication(self):
        state = FakeState("GoodPass-123", captcha=True)
        with FakeDbxServer(state) as server:
            client = runtime.DbxClient("127.0.0.1", server.port)
            with self.assertRaises(runtime.CheckFailure) as failure:
                client.login("GoodPass-123")
        observation = failure.exception.observation
        self.assertEqual(observation["dbx_error"], "captcha_invalid")
        self.assertIn("CAPTCHA", observation["configuration_error"])
        self.assertNotIn("GoodPass-123", json.dumps(observation))

    def test_setup_required_state_fails_auth_check(self):
        state = FakeState("GoodPass-123", setup_required=True)
        with FakeDbxServer(state) as server:
            client = runtime.DbxClient("127.0.0.1", server.port)
            with self.assertRaises(runtime.CheckFailure) as failure:
                client.auth_check()
        self.assertEqual(failure.exception.observation["stage"], "auth_check")
        self.assertIn("setup", failure.exception.observation["configuration_error"])

    def test_password_protection_must_be_required(self):
        state = FakeState("GoodPass-123", required=False, setup_required=False)
        with FakeDbxServer(state) as server:
            client = runtime.DbxClient("127.0.0.1", server.port)
            with self.assertRaises(runtime.CheckFailure) as failure:
                client.auth_check()
        self.assertIn("disabled", failure.exception.observation["configuration_error"])

    def test_version_mismatch_is_a_failure(self):
        state = FakeState("GoodPass-123", version="9.9.9")
        with FakeDbxServer(state) as server:
            client = runtime.DbxClient("127.0.0.1", server.port)
            client.login("GoodPass-123")
            with self.assertRaises(runtime.CheckFailure) as failure:
                client.version()
        self.assertEqual(failure.exception.observation["stage"], "version")
        self.assertEqual(failure.exception.observation["reported_version"], "9.9.9")
        self.assertEqual(
            failure.exception.observation["expected_version"], runtime.BUILD_VERSION
        )

    def test_wrong_page_title_is_a_failure(self):
        state = FakeState("GoodPass-123", page_title="Some Other UI")
        with FakeDbxServer(state) as server:
            client = runtime.DbxClient("127.0.0.1", server.port)
            client.login("GoodPass-123")
            with self.assertRaises(runtime.CheckFailure) as failure:
                client.page()
        self.assertEqual(failure.exception.observation["stage"], "page")


class DbxCheckTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.runtime_path = self.root / "runtime.json"
        self.started_path = self.root / "started.json"

    def tearDown(self):
        self.temporary.cleanup()

    def write_markers(self, value, runtime_digest=None, started_digest=None):
        digest = digest_for(value)
        self.runtime_path.write_text(json.dumps({
            "schema_version": 1, "service": "DBX", "host": value["server_host"],
            "config_sha256": digest if runtime_digest is None else runtime_digest,
        }))
        self.started_path.write_text(json.dumps({
            "schema_version": 1, "service": "DBX", "host": value["server_host"],
            "config_sha256": digest if started_digest is None else started_digest,
        }))

    def test_check_verifies_real_auth_and_local_marker(self):
        state = FakeState("GoodPass-123")
        with FakeDbxServer(state) as server:
            value = parameters(dbx_port=str(server.port))
            self.write_markers(value)
            with patch.object(runtime, "RUNTIME", self.runtime_path), \
                    patch.object(runtime, "STARTED", self.started_path):
                result = runtime.check(value)
        check = result["check"]
        self.assertEqual(check["host"], "127.0.0.1")
        self.assertEqual(check["version"]["version"], runtime.BUILD_VERSION)
        self.assertEqual(check["configuration"], {"checked": True, "verified": True})
        self.assertEqual(state.login_attempts, 1)

    def test_check_fails_before_login_when_marker_is_stale(self):
        state = FakeState("GoodPass-123")
        with FakeDbxServer(state) as server:
            value = parameters(dbx_port=str(server.port))
            self.write_markers(value, started_digest="0" * 64)
            with patch.object(runtime, "RUNTIME", self.runtime_path), \
                    patch.object(runtime, "STARTED", self.started_path), \
                    self.assertRaises(runtime.CheckFailure) as failure:
                runtime.check(value)
        self.assertEqual(failure.exception.observation["stage"], "configuration")
        self.assertEqual(state.login_attempts, 0)

    def test_check_skips_local_marker_when_executed_on_another_host(self):
        state = FakeState("GoodPass-123")
        with FakeDbxServer(state) as server:
            value = parameters(
                dbx_port=str(server.port), hostname="other-host.test",
            )
            self.write_markers(value, started_digest="0" * 64)
            with patch.object(runtime, "RUNTIME", self.runtime_path), \
                    patch.object(runtime, "STARTED", self.started_path):
                result = runtime.check(value)
        self.assertEqual(
            result["check"]["configuration"], {"checked": False, "verified": False}
        )
        self.assertEqual(state.login_attempts, 1)

    def test_head_check_detects_wrong_password_without_echo(self):
        state = FakeState("GoodPass-123")
        with FakeDbxServer(state) as server:
            value = parameters(
                dbx_port=str(server.port), dbx_password="WrongPass-999",
            )
            self.write_markers(value)
            with patch.object(runtime, "RUNTIME", self.runtime_path), \
                    patch.object(runtime, "STARTED", self.started_path), \
                    self.assertRaises(runtime.CheckFailure) as failure:
                runtime.check(value)
        self.assertEqual(failure.exception.observation["stage"], "login")
        self.assertNotIn("WrongPass-999", json.dumps(failure.exception.observation))


class FakeClient(object):
    def __init__(self):
        self.full_calls = []
        self.login_calls = 0

    def full_check(self, password):
        self.full_calls.append(password)
        return {
            "version": {"version": runtime.BUILD_VERSION,
                        "expected_version": runtime.BUILD_VERSION},
            "page": {"title": "DBX"},
        }

    def auth_check(self):
        return {"required": True, "setup_required": False, "authenticated": False}

    def login(self, password):
        self.login_calls += 1
        return {"ok": True}

    def version(self):
        return {"version": runtime.BUILD_VERSION,
                "expected_version": runtime.BUILD_VERSION}

    def page(self):
        return {"title": "DBX"}


class DbxLifecycleTests(unittest.TestCase):
    def test_start_does_not_restart_a_healthy_active_service(self):
        value = parameters()
        client = FakeClient()
        calls = []
        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "installed", return_value={}), \
                patch.object(runtime, "ensure_directories", return_value=(1, 1)), \
                patch.object(runtime, "unit_active", return_value=True), \
                patch.object(runtime, "configuration_applied", return_value=True), \
                patch.object(runtime, "read_runtime",
                             return_value={"config_sha256": digest_for(value)}), \
                patch.object(runtime, "unit_observation",
                             side_effect=lambda unit, action=None: calls.append(action) or
                             {"active_state": "active"}), \
                patch.object(runtime, "DbxClient", return_value=client):
            observed = runtime.start(value)
        self.assertFalse(observed["restarted"])
        self.assertEqual(calls, [None])
        self.assertEqual(client.full_calls, ["GoodPass-123"])

    def test_start_refuses_unapplied_configuration(self):
        value = parameters()
        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "installed", return_value={}), \
                patch.object(runtime, "ensure_directories", return_value=(1, 1)), \
                patch.object(runtime, "read_runtime",
                             return_value={"config_sha256": "0" * 64}), \
                patch.object(runtime, "unit_observation") as unit:
            with self.assertRaises(runtime.CheckFailure) as failure:
                runtime.start(value)
        self.assertEqual(failure.exception.observation["stage"], "configuration")
        unit.assert_not_called()

    def test_start_restarts_when_saved_configuration_is_not_applied(self):
        value = parameters()
        client = FakeClient()
        calls = []
        markers = []
        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "installed", return_value={}), \
                patch.object(runtime, "ensure_directories", return_value=(1, 1)), \
                patch.object(runtime, "unit_active", return_value=True), \
                patch.object(runtime, "configuration_applied", return_value=False), \
                patch.object(runtime, "read_runtime",
                             return_value={"config_sha256": digest_for(value)}), \
                patch.object(runtime, "unit_observation",
                             side_effect=lambda unit, action=None: calls.append(action) or
                             {"active_state": "inactive" if action == "stop" else "active"}), \
                patch.object(runtime, "wait_ports_free"), \
                patch.object(runtime, "wait_for_auth_ready"), \
                patch.object(runtime, "write_started",
                             side_effect=lambda values, host: markers.append((values, host))), \
                patch.object(runtime, "DbxClient", return_value=client):
            observed = runtime.start(value)
        self.assertTrue(observed["restarted"])
        self.assertEqual(calls, ["stop", "start"])
        self.assertEqual(client.login_calls, 1)
        self.assertEqual(len(markers), 1)
        self.assertEqual(markers[0][1], "127.0.0.1")

    def test_status_requires_active_unit_and_authentication_endpoint(self):
        value = parameters()
        client = FakeClient()
        with patch.object(runtime, "unit_observation", return_value={"active_state": "active"}), \
                patch.object(runtime, "configuration_applied", return_value=True), \
                patch.object(runtime, "DbxClient", return_value=client):
            observed = runtime.status(value)
        self.assertEqual(observed["systemd"]["active_state"], "active")
        self.assertTrue(observed["configuration_applied"])


class DbxArchiveTests(unittest.TestCase):
    def make_archive(self, path, prefix, files, symlinks):
        with tarfile.open(str(path), "w:gz") as archive:
            root = tarfile.TarInfo(prefix)
            root.type = tarfile.DIRTYPE
            root.mode = 0o755
            archive.addfile(root)
            for name, content in files.items():
                info = tarfile.TarInfo(prefix + "/" + name)
                info.size = len(content)
                info.mode = 0o755 if name.endswith(".bin") else 0o644
                archive.addfile(info, io.BytesIO(content))
            for name, target in symlinks.items():
                info = tarfile.TarInfo(prefix + "/" + name)
                info.type = tarfile.SYMTYPE
                info.linkname = target
                archive.addfile(info)

    def test_install_verifies_files_symlink_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            cache = root / "cache"
            cache.mkdir()
            home = root / "opt" / "demo" / "1.0"
            files = {"demo.bin": b"binary-data", "README.txt": b"readme"}
            symlinks = {"demo-link": "demo.bin"}
            path = cache / "demo-1.0.tar.gz"
            self.make_archive(path, "demo-1.0", files, symlinks)
            data = path.read_bytes()
            hashes = {name: hashlib.sha256(content).hexdigest()
                      for name, content in files.items()}
            with patch.object(dbx_archive, "require_x86_64"):
                first = dbx_archive.install_archive(
                    "demo", "1.0", "https://example.invalid/demo.tar.gz",
                    hashlib.sha256(data).hexdigest(), len(data), "demo-1.0",
                    list(files), hashes, symlinks, home, cache,
                    maximum_archive=1024 * 1024, maximum_expanded=1024 * 1024,
                )
                second = dbx_archive.install_archive(
                    "demo", "1.0", "https://example.invalid/demo.tar.gz",
                    hashlib.sha256(data).hexdigest(), len(data), "demo-1.0",
                    list(files), hashes, symlinks, home, cache,
                    maximum_archive=1024 * 1024, maximum_expanded=1024 * 1024,
                )
            self.assertEqual(first["verified_files"], 2)
            self.assertEqual(second["verified_files"], 2)
            self.assertEqual((home / "demo.bin").read_bytes(), b"binary-data")
            self.assertTrue((home / "demo-link").is_symlink())
            self.assertEqual(os.readlink(str(home / "demo-link")), "demo.bin")

    def test_install_rejects_a_file_with_a_wrong_pinned_digest(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            cache = root / "cache"
            cache.mkdir()
            home = root / "opt" / "demo" / "1.0"
            files = {"demo.bin": b"binary-data", "README.txt": b"readme"}
            path = cache / "demo-1.0.tar.gz"
            self.make_archive(path, "demo-1.0", files, {})
            data = path.read_bytes()
            wrong = {name: "0" * 64 for name in files}
            with patch.object(dbx_archive, "require_x86_64"), \
                    self.assertRaises(ValueError):
                dbx_archive.install_archive(
                    "demo", "1.0", "https://example.invalid/demo.tar.gz",
                    hashlib.sha256(data).hexdigest(), len(data), "demo-1.0",
                    list(files), wrong, {}, home, cache,
                    maximum_archive=1024 * 1024, maximum_expanded=1024 * 1024,
                )
            self.assertFalse(home.exists())

    def test_install_rejects_a_tampered_cache(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            cache = root / "cache"
            cache.mkdir()
            home = root / "opt" / "demo" / "1.0"
            (cache / "demo-1.0.tar.gz").write_bytes(b"not the archive")
            with patch.object(dbx_archive, "require_x86_64"), \
                    self.assertRaises(ValueError):
                dbx_archive.install_archive(
                    "demo", "1.0", "https://example.invalid/demo.tar.gz",
                    "1" * 64, 4, "demo-1.0", ["a.txt"], {"a.txt": "2" * 64},
                    {}, home, cache,
                )
            self.assertFalse(home.exists())

    def test_archive_download_rejects_bad_sources(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "archive.tar.gz"
            for url in ("ftp://example.test/a.tar.gz",
                        "https://user:pass@example.test/a.tar.gz",
                        "https://example.test/a.zip"):
                with self.subTest(url=url), self.assertRaises(ValueError):
                    dbx_archive.download_verified(url, target, "1" * 64, 10)


if __name__ == "__main__":
    unittest.main()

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
import pwd
import socket
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "mpacks/openbao/extensions/OPENBAO/1.0/services/OPENBAO/package/scripts"
BASE = ROOT / "mpacks/openbao/extensions/OPENBAO/1.0/services/OPENBAO"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))

import openbao_archive  # noqa: E402
import openbao_config  # noqa: E402

runtime_spec = importlib.util.spec_from_file_location("openbao_runtime_test", str(SCRIPTS / "runtime.py"))
runtime = importlib.util.module_from_spec(runtime_spec)
runtime_spec.loader.exec_module(runtime)
launcher_spec = importlib.util.spec_from_file_location("openbao_launcher_test", str(SCRIPTS / "launcher.py"))
launcher = importlib.util.module_from_spec(launcher_spec)
launcher_spec.loader.exec_module(launcher)

NODE1 = "node1.ambari-cluster.local"
NODE_IP = "192.168.100.11"
EXECUTION_ID = "12345678-1234-4234-8234-123456789abc"


def fake_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    if host in (NODE1, "node1"):
        address = NODE_IP
    elif host in ("localhost", "127.0.0.1"):
        address = "127.0.0.1"
    else:
        raise socket.gaierror(socket.EAI_NONAME, "mock resolver")
    return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (address, 0))]


_ADDRESS_PATCH = None


def setUpModule():
    global _ADDRESS_PATCH
    _ADDRESS_PATCH = patch.object(openbao_config.socket, "getaddrinfo", side_effect=fake_getaddrinfo)
    _ADDRESS_PATCH.start()


def tearDownModule():
    _ADDRESS_PATCH.stop()


def default_content():
    root = ElementTree.parse(str(BASE / "configuration/openbao-conf.xml")).getroot()
    for prop in root.findall("property"):
        if prop.findtext("name") == "content":
            return prop.findtext("value") or ""
    raise AssertionError("openbao-conf default content is missing")


def params(**overrides):
    values = {
        "component": "server",
        "hostname": NODE1,
        "server_host": NODE1,
        "api_port": "8200",
        "cluster_port": "8201",
        "openbao_user": "openbao",
        "data_dir": "/var/lib/ambari-openbao/raft",
        "source_url": "",
        "native_configs": {"schema_version": 1, "types": {
            "openbao-conf": {"content": default_content()}}},
    }
    values.update(overrides)
    return values


def request(action, parameters, task_id=5):
    return {
        "schema_version": 1,
        "definition_snapshot": "a" * 64,
        "execution_id": EXECUTION_ID,
        "task_id": task_id,
        "action": action,
        "parameters": parameters,
    }


def make_tar(path, entries):
    with tarfile.open(str(path), "w:gz") as archive:
        for name, data, mode in entries:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = mode
            info.mtime = 0
            archive.addfile(info, io.BytesIO(data))


class ConfigurationTests(unittest.TestCase):
    def test_default_configuration_renders_managed_values_and_is_stable(self):
        rendered = openbao_config.render_configuration(params(), NODE1)
        self.assertIn('api_addr = "http://%s:8200"' % NODE_IP, rendered)
        self.assertIn('cluster_addr = "http://%s:8201"' % NODE_IP, rendered)
        self.assertIn('address = "0.0.0.0:8200"', rendered)
        self.assertIn('cluster_address = "0.0.0.0:8201"', rendered)
        self.assertIn('storage "raft"', rendered)
        self.assertIn('path = "/var/lib/ambari-openbao/raft"', rendered)
        self.assertIn('node_id = "%s"' % NODE1, rendered)
        self.assertNotIn("{{", rendered)
        digest = openbao_config.configuration_sha256(params(), NODE1)
        self.assertRegex(digest, r"^[0-9a-f]{64}$")
        self.assertEqual(digest, openbao_config.configuration_sha256(params(), NODE1))

    def test_optional_placeholders_and_digest_inputs(self):
        content = default_content() + "# host={{host}} user={{openbao_user}} version={{version}}\n"
        values = params(native_configs={"schema_version": 1, "types": {
            "openbao-conf": {"content": content}}})
        rendered = openbao_config.render_configuration(values, NODE1)
        self.assertIn("# host=%s user=openbao version=2.7.4" % NODE1, rendered)
        base = openbao_config.configuration_sha256(values, NODE1)
        changes = [
            dict(values, api_port="18200"),
            dict(values, cluster_port="18201"),
            dict(values, openbao_user="bao"),
            dict(values, data_dir="/var/lib/ambari-openbao/other"),
            dict(values, native_configs={"schema_version": 1, "types": {
                "openbao-conf": {"content": content + "# extra\n"}}}),
        ]
        for changed in changes:
            self.assertNotEqual(base, openbao_config.configuration_sha256(changed, NODE1))
        mirror = dict(values, source_url="http://mirror.example/openbao_2.7.4_linux_amd64.tar.gz")
        self.assertEqual(base, openbao_config.configuration_sha256(mirror, NODE1))

    def test_configuration_rejects_invalid_values_and_placeholders(self):
        def with_content(content):
            return params(native_configs={"schema_version": 1, "types": {
                "openbao-conf": {"content": content}}})

        invalid_contents = [
            "",
            "   ",
            default_content().replace("{{node_id}}", ""),
            default_content().replace("{{ip}}", "{{bogus}}"),
            default_content().replace("{{data_dir}}", "{{data_dir}"),
            default_content().replace("tls_disable = true", "tls_disable = false"),
            default_content().replace('storage "raft"', 'storage "file"'),
            default_content().replace('listener "tcp"', 'listener "unix"'),
            default_content().replace("api_addr", "api_address"),
            default_content() + "}\n",
            default_content() + "x" * (256 * 1024),
        ]
        for content in invalid_contents:
            with self.assertRaises(openbao_config.ConfigurationError, msg=repr(content[:60])):
                openbao_config.render_configuration(with_content(content), NODE1)

    def test_settings_validate_ports_user_paths_source_and_host(self):
        good = openbao_config.settings(params(source_url="http://127.0.0.1:8081/repo/openbao_2.7.4_linux_amd64.tar.gz"))
        self.assertEqual(good["api_port"], 8200)
        self.assertEqual(good["cluster_port"], 8201)
        self.assertEqual(good["openbao_user"], "openbao")
        self.assertEqual(good["data_dir"], "/var/lib/ambari-openbao/raft")
        bad_values = [
            dict(params(), api_port="0"), dict(params(), api_port="65536"),
            dict(params(), api_port="8201"),
            dict(params(), api_port="true"),
            dict(params(), openbao_user="root"),
            dict(params(), openbao_user="Bad User"),
            dict(params(), data_dir="/etc/openbao"),
            dict(params(), data_dir="/var/lib/../etc/x"),
            dict(params(), server_host=""),
            dict(params(), server_host="bad host"),
            dict(params(), source_url="file:///tmp/openbao.tar.gz"),
            dict(params(), source_url="http://user:pass@host/openbao.tar.gz"),
            dict(params(), source_url="http://host/openbao.tar.gz?x=1"),
            dict(params(), source_url="http://host/openbao.zip"),
        ]
        for value in bad_values:
            with self.assertRaises(openbao_config.ConfigurationError):
                openbao_config.settings(value)

    def test_address_resolution_is_single_ipv4(self):
        self.assertEqual(openbao_config.address(NODE1), NODE_IP)
        self.assertEqual(openbao_config.address("127.0.0.1"), "127.0.0.1")
        with patch.object(openbao_config.socket, "getaddrinfo", return_value=[]):
            with self.assertRaises(openbao_config.ConfigurationError):
                openbao_config.address("ambiguous.example")
        two = fake_getaddrinfo(NODE1, None) + [
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("192.168.100.12", 0))]
        with patch.object(openbao_config.socket, "getaddrinfo", return_value=two):
            with self.assertRaises(openbao_config.ConfigurationError):
                openbao_config.address("multi.example")

    def test_ports_conflicts_and_unmanaged_paths(self):
        with patch.object(openbao_config, "listening_ports", return_value={8200, 8201, 22}):
            self.assertEqual(openbao_config.port_conflicts([8200, 8201]), [8200, 8201])
            self.assertEqual(openbao_config.port_conflicts([18200]), [])
        with patch.object(openbao_config, "UNMANAGED_BINARIES", ("/bin/sh",)), \
                patch.object(openbao_config.shutil, "which", return_value=None):
            found = openbao_config.unmanaged_openbao_paths()
            self.assertIn("/bin/sh", found)
        with patch.object(openbao_config, "port_conflicts", return_value=[8200]):
            with self.assertRaises(runtime.CheckFailure) as failure:
                runtime.assert_ports_free([8200], NODE1)
            self.assertEqual(failure.exception.observation["stage"], "port_conflict")


class ArchiveTests(unittest.TestCase):
    def test_download_verifies_sha256_with_fake_response(self):
        payload = b"openbao archive bytes"
        digest = hashlib.sha256(payload).hexdigest()
        response = io.BytesIO(payload)
        response.geturl = lambda: "https://example.invalid/openbao.tar.gz"
        response.status = 200
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "archive.tar.gz"
            with patch.object(openbao_archive, "_open_url", return_value=response):
                count = openbao_archive.download_verified(
                    "https://example.invalid/openbao.tar.gz", target, digest)
            self.assertEqual(count, len(payload))
            self.assertEqual(target.read_bytes(), payload)
        bad = io.BytesIO(payload)
        bad.geturl = lambda: "https://example.invalid/openbao.tar.gz"
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "archive.tar.gz"
            with patch.object(openbao_archive, "_open_url", return_value=bad):
                with self.assertRaises(ValueError):
                    openbao_archive.download_verified(
                        "https://example.invalid/openbao.tar.gz", target, "0" * 64)
            self.assertFalse(target.exists())

    def test_extract_rejects_traversal_links_and_accepts_regular_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            good = root / "good.tar.gz"
            make_tar(good, [("bao", b"binary", 0o755), ("LICENSE", b"mpl", 0o644)])
            target = root / "extracted"
            openbao_archive.extract(good, target)
            self.assertEqual((target / "bao").read_bytes(), b"binary")
            self.assertTrue((target / "bao").stat().st_mode & 0o111)
            bad = root / "bad.tar.gz"
            make_tar(bad, [("../escape", b"x", 0o644)])
            with self.assertRaises(ValueError):
                openbao_archive.extract(bad, root / "bad-target")
            link = root / "link.tar.gz"
            with tarfile.open(str(link), "w:gz") as archive:
                info = tarfile.TarInfo("LICENSE")
                info.type = tarfile.SYMTYPE
                info.linkname = "/etc/passwd"
                archive.addfile(info)
            with self.assertRaises(ValueError):
                openbao_archive.extract(link, root / "link-target")

    def test_archive_install_is_verified_idempotent_and_detects_tampering(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source.tar.gz"
            make_tar(source, [
                ("bao", b"fake-bao-binary", 0o755),
                ("LICENSE", b"mpl-license", 0o644),
                ("README.md", b"readme", 0o644),
            ])
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            cache_root = root / "cache"
            cache_root.mkdir()
            (cache_root / "openbao-2.7.4.tar.gz").write_bytes(source.read_bytes())
            with patch.object(openbao_archive, "ROOT", root / "opt"), \
                    patch.object(openbao_archive, "CACHE", cache_root), \
                    patch.object(openbao_archive, "require_x86_64", return_value=None):
                first = openbao_archive.install_archive(
                    "openbao", "2.7.4", "http://mirror.invalid/openbao.tar.gz",
                    digest, ["bao", "LICENSE", "README.md"])
                second = openbao_archive.install_archive(
                    "openbao", "2.7.4", "http://mirror.invalid/openbao.tar.gz",
                    digest, ["bao", "LICENSE", "README.md"])
                self.assertEqual(first["verified_files"], 3)
                self.assertEqual(second["verified_files"], 3)
                home = root / "opt" / "openbao" / "2.7.4"
                self.assertEqual((home / "bao").read_bytes(), b"fake-bao-binary")
                receipt = json.loads((home / ".ambari-receipt.json").read_text())
                self.assertEqual(receipt["required_sha256"]["bao"],
                                 hashlib.sha256(b"fake-bao-binary").hexdigest())
                (home / "bao").write_bytes(b"tampered")
                with self.assertRaises(ValueError):
                    openbao_archive.verify_installed(
                        "openbao", "2.7.4", digest, ["bao", "LICENSE", "README.md"])
            bad_cache = root / "bad-cache"
            bad_cache.mkdir()
            (bad_cache / "openbao-2.7.4.tar.gz").write_bytes(b"not the archive")
            with patch.object(openbao_archive, "ROOT", root / "opt2"), \
                    patch.object(openbao_archive, "CACHE", bad_cache), \
                    patch.object(openbao_archive, "require_x86_64", return_value=None):
                with self.assertRaises(ValueError):
                    openbao_archive.install_archive(
                        "openbao", "2.7.4", "http://mirror.invalid/openbao.tar.gz",
                        digest, ["bao", "LICENSE", "README.md"])


class RuntimeTests(unittest.TestCase):
    def test_launcher_runtime_validation_and_marker(self):
        config = {
            "schema_version": 1, "service": "OPENBAO", "software_version": "2.7.4",
            "host": NODE1, "openbao_user": "openbao",
            "data_dir": "/var/lib/ambari-openbao/raft",
            "api_port": 8200, "cluster_port": 8201,
            "config_file": "/etc/ambari-openbao/config.hcl",
            "binary": "/opt/ambari-mpacks/openbao/2.7.4/bao",
            "config_sha256": "a" * 64,
        }
        self.assertIs(launcher.validate_runtime(config), config)
        for key, value in (("api_port", 8201), ("openbao_user", "root"),
                           ("config_sha256", "short"), ("binary", "relative/path")):
            bad = dict(config)
            bad[key] = value
            with self.assertRaises(ValueError):
                launcher.validate_runtime(bad)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data = json.dumps(config, sort_keys=True).encode()
            with patch.object(launcher, "MARKER", root / "started.json"):
                launcher.write_marker(data, config)
                marker = json.loads((root / "started.json").read_text())
            self.assertEqual(marker["config_sha256"], config["config_sha256"])
            self.assertEqual(marker["runtime_sha256"], hashlib.sha256(data).hexdigest())
            self.assertNotIn("root_token", json.dumps(marker))

    def test_runtime_document_and_applied_marker(self):
        values = openbao_config.settings(params())
        digest = "b" * 64
        document = runtime.runtime_document(values, NODE1, digest)
        runtime.validate_runtime_document(document, NODE1)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            runtime_path = root / "runtime.json"
            marker_path = root / "started.json"
            runtime_path.write_text(json.dumps(document, sort_keys=True))
            with patch.object(runtime, "RUNTIME", runtime_path), \
                    patch.object(runtime, "MARKER", marker_path), \
                    patch.object(launcher, "MARKER", marker_path):
                self.assertFalse(runtime.configuration_applied())
                launcher.write_marker(runtime_path.read_bytes(), document)
                self.assertTrue(runtime.configuration_applied())
                changed = dict(document, config_sha256="c" * 64)
                runtime_path.write_text(json.dumps(changed, sort_keys=True))
                self.assertFalse(runtime.configuration_applied())
            bad = dict(document, service="OTHER")
            with self.assertRaises(ValueError):
                runtime.validate_runtime_document(bad)

    def test_unseal_uses_shares_and_never_leaks_keys(self):
        shares = ["share-one", "share-two", "share-three"]
        responses = [{"sealed": True}, {"sealed": True}, {"sealed": False}]
        with patch.object(runtime, "api_request", side_effect=[(200, item) for item in responses]) as api:
            runtime._unseal(8200, shares, NODE1)
        self.assertEqual(api.call_count, 3)
        with patch.object(runtime, "api_request", return_value=(200, {"sealed": True})):
            with self.assertRaises(runtime.CheckFailure) as failure:
                runtime._unseal(8200, shares, NODE1)
            text = json.dumps(failure.exception.observation)
            for share in shares:
                self.assertNotIn(share, text)
            self.assertEqual(failure.exception.observation["stage"], "unseal")

    def test_initialize_writes_protected_secret_file_and_returns_keys(self):
        response = {"keys": ["k1", "k2", "k3", "k4", "k5"],
                    "keys_base64": ["b1", "b2", "b3", "b4", "b5"],
                    "root_token": "root-token-value"}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            secrets = root / "secrets"
            init_file = secrets / "init.json"

            def fake_owned_file(path, content, user="root", mode=0o640):
                Path(path).parent.mkdir(parents=True, exist_ok=True)
                Path(path).write_text(content)
                os.chmod(str(path), mode)

            with patch.object(runtime, "api_request", return_value=(200, response)) as api, \
                    patch.object(runtime, "SECRETS_DIR", secrets), \
                    patch.object(runtime, "INIT_FILE", init_file), \
                    patch.object(runtime, "ensure_secrets_directory", return_value=secrets), \
                    patch.object(runtime, "owned_file", side_effect=fake_owned_file):
                result = runtime._initialize(8200, NODE1)
                saved = json.loads(init_file.read_text())
                self.assertEqual(api.call_args[0][0], "PUT")
                self.assertEqual(api.call_args[0][1], "/v1/sys/init")
                self.assertEqual(api.call_args[1]["body"],
                                 {"secret_shares": 5, "secret_threshold": 3})
            self.assertEqual(result["keys"], ["b1", "b2", "b3", "b4", "b5"])
            self.assertEqual(result["root_token"], "root-token-value")
            self.assertEqual(saved["root_token"], "root-token-value")
            self.assertEqual(saved["keys"], ["b1", "b2", "b3", "b4", "b5"])
            self.assertEqual(init_file.stat().st_mode & 0o777, 0o600)

    def test_ensure_runtime_state_initializes_unseals_and_writes_marker(self):
        values = openbao_config.settings(params(), include_content=False)
        digest = "d" * 64
        with patch.object(runtime, "wait_for_listener", return_value=None), \
                patch.object(runtime, "seal_status", return_value={
                    "initialized": False, "sealed": True, "version": "2.7.4"}), \
                patch.object(runtime, "_initialize", return_value={"keys": ["k1", "k2", "k3"]}), \
                patch.object(runtime, "_unseal") as unseal, \
                patch.object(runtime, "wait_for_active", return_value={
                    "initialized": True, "sealed": False, "standby": False}), \
                patch.object(runtime, "_ensure_check_token", return_value="check-token") as token, \
                patch.object(runtime, "_write_applied_marker") as marker:
            observed = runtime._ensure_runtime_state(values, NODE1, digest)
        unseal.assert_called_once_with(8200, ["k1", "k2", "k3"], NODE1)
        token.assert_called_once_with(8200)
        marker.assert_called_once_with(8200, "check-token", NODE1, digest)
        self.assertTrue(observed["initialized"])
        self.assertTrue(observed["marker_written"])
        self.assertEqual(observed["configuration_marker"], digest)

    def test_ensure_runtime_state_requires_secrets_when_sealed(self):
        values = openbao_config.settings(params(), include_content=False)
        with patch.object(runtime, "wait_for_listener", return_value=None), \
                patch.object(runtime, "seal_status", return_value={
                    "initialized": True, "sealed": True, "version": "2.7.4"}), \
                patch.object(runtime, "_read_init_file", return_value=None):
            with self.assertRaises(runtime.CheckFailure) as failure:
                runtime._ensure_runtime_state(values, NODE1, "d" * 64)
        self.assertEqual(failure.exception.observation["stage"], "secrets")

    def test_start_is_idempotent_and_restarts_stale_active_service(self):
        values = params()
        with patch.object(runtime, "installed", return_value={"version": "2.7.4"}), \
                patch.object(runtime, "runtime_matches", return_value=True), \
                patch.object(runtime, "ensure_account", return_value=(1000, 1000)), \
                patch.object(runtime, "ensure_conf_directory", return_value=runtime.CONF_DIR), \
                patch.object(runtime, "ensure_secrets_directory", return_value=runtime.SECRETS_DIR), \
                patch.object(runtime.openbao_config, "ensure_owned_data_directory", return_value=None), \
                patch.object(runtime.openbao_config, "configuration_sha256", return_value="e" * 64), \
                patch.object(runtime, "configuration_applied", return_value=True), \
                patch.object(runtime, "unit_observation", return_value={"active_state": "active"}), \
                patch.object(runtime, "_ensure_runtime_state", return_value={"initialized": True}):
            observed = runtime.start(values)
            self.assertFalse(observed["restarted"])
        with patch.object(runtime, "installed", return_value={"version": "2.7.4"}), \
                patch.object(runtime, "runtime_matches", return_value=True), \
                patch.object(runtime, "ensure_account", return_value=(1000, 1000)), \
                patch.object(runtime, "ensure_conf_directory", return_value=runtime.CONF_DIR), \
                patch.object(runtime, "ensure_secrets_directory", return_value=runtime.SECRETS_DIR), \
                patch.object(runtime.openbao_config, "ensure_owned_data_directory", return_value=None), \
                patch.object(runtime.openbao_config, "configuration_sha256", return_value="e" * 64), \
                patch.object(runtime, "configuration_applied", side_effect=[False, True, True]), \
                patch.object(runtime, "wait_ports_free", return_value=None) as ports, \
                patch.object(runtime, "unit_observation", side_effect=[
                    {"active_state": "active"}, {"active_state": "inactive"},
                    {"active_state": "active"}]) as unit, \
                patch.object(runtime, "_ensure_runtime_state", return_value={"initialized": True}):
            observed = runtime.start(values)
            self.assertTrue(observed["restarted"])
            unit.assert_any_call(runtime.UNIT, "stop")
            unit.assert_any_call(runtime.UNIT, "start")

    def test_start_failure_and_port_conflict_report_stage(self):
        values = params()
        common = [
            patch.object(runtime, "installed", return_value={"version": "2.7.4"}),
            patch.object(runtime, "runtime_matches", return_value=True),
            patch.object(runtime, "ensure_account", return_value=(1000, 1000)),
            patch.object(runtime, "ensure_conf_directory", return_value=runtime.CONF_DIR),
            patch.object(runtime, "ensure_secrets_directory", return_value=runtime.SECRETS_DIR),
            patch.object(runtime.openbao_config, "ensure_owned_data_directory", return_value=None),
            patch.object(runtime.openbao_config, "configuration_sha256", return_value="e" * 64),
        ]
        for item in common:
            item.start()
        try:
            with patch.object(runtime, "unit_observation", return_value={"active_state": "inactive"}), \
                    patch.object(runtime, "wait_ports_free", side_effect=runtime.CheckFailure(
                        {"stage": "port_conflict", "ports": [8200]})):
                with self.assertRaises(runtime.CheckFailure) as failure:
                    runtime.start(values)
                self.assertEqual(failure.exception.observation["stage"], "port_conflict")
            with patch.object(runtime, "unit_observation", side_effect=[
                    {"active_state": "inactive"}, RuntimeError("start failed")]), \
                    patch.object(runtime, "wait_ports_free", return_value=None):
                with self.assertRaises(runtime.CheckFailure) as failure:
                    runtime.start(values)
                self.assertEqual(failure.exception.observation["stage"], "start")
        finally:
            for item in reversed(common):
                item.stop()

    def test_stop_preserves_data_and_status_requires_active(self):
        with patch.object(runtime, "unit_observation", return_value={"active_state": "inactive"}):
            observed = runtime.stop(params())
            self.assertFalse(observed["data_removed"])
            with self.assertRaises(RuntimeError):
                runtime.status(params())
        with patch.object(runtime, "unit_observation", return_value={"active_state": "active"}), \
                patch.object(runtime, "configuration_applied", return_value=True):
            self.assertTrue(runtime.status(params())["configuration_applied"])

    def test_check_local_success_and_marker_mismatch(self):
        expected_digest = "f" * 64
        marker = {"schema_version": 1, "service": "OPENBAO", "host": NODE1,
                  "software_version": "2.7.4", "config_sha256": expected_digest,
                  "written_by": "ambari-openbao"}
        health = {"initialized": True, "sealed": False, "standby": False, "version": "2.7.4"}
        seal = {"initialized": True, "sealed": False, "version": "2.7.4"}
        runtime_doc = runtime.runtime_document(openbao_config.settings(params(), include_content=False), NODE1, expected_digest)
        with tempfile.TemporaryDirectory() as temporary:
            runtime_path = Path(temporary) / "runtime.json"
            runtime_path.write_text(json.dumps(runtime_doc, sort_keys=True))
            token_file = Path(temporary) / "check-token.json"
            token_file.write_text(json.dumps({"schema_version": 1, "service": "OPENBAO", "token": "tok"}))
            with patch.object(runtime, "RUNTIME", runtime_path), \
                    patch.object(runtime, "CHECK_TOKEN_FILE", token_file), \
                    patch.object(runtime, "installed", return_value={"version": "2.7.4"}), \
                    patch.object(runtime.openbao_config, "configuration_sha256", return_value=expected_digest), \
                    patch.object(runtime, "configuration_applied", return_value=True), \
                    patch.object(runtime, "unit_observation", return_value={"active_state": "active", "unit": runtime.UNIT}), \
                    patch.object(runtime, "health_status", return_value=(200, health)), \
                    patch.object(runtime, "seal_status", return_value=seal), \
                    patch.object(runtime, "_check_token_valid", return_value=True), \
                    patch.object(runtime, "_marker_read", return_value=marker), \
                    patch.object(runtime, "_read_write_probe", return_value={"key": "k", "verified": True, "cleanup": True}):
                observed = runtime.check(request("check", params(component="check")))
                self.assertEqual(observed["check"]["host"], NODE1)
                self.assertTrue(observed["check"]["configuration"]["marker_verified"])
                self.assertEqual(observed["check"]["read_write"]["verified"], True)
            with patch.object(runtime, "RUNTIME", runtime_path), \
                    patch.object(runtime, "CHECK_TOKEN_FILE", token_file), \
                    patch.object(runtime, "installed", return_value={"version": "2.7.4"}), \
                    patch.object(runtime.openbao_config, "configuration_sha256", return_value=expected_digest), \
                    patch.object(runtime, "configuration_applied", return_value=True), \
                    patch.object(runtime, "unit_observation", return_value={"active_state": "active"}), \
                    patch.object(runtime, "health_status", return_value=(200, health)), \
                    patch.object(runtime, "seal_status", return_value=seal), \
                    patch.object(runtime, "_check_token_valid", return_value=True), \
                    patch.object(runtime, "_marker_read", return_value=dict(marker, config_sha256="0" * 64)):
                with self.assertRaises(runtime.CheckFailure) as failure:
                    runtime.check(request("check", params(component="check")))
                self.assertEqual(failure.exception.observation["stage"], "configuration")
                self.assertIn("has not been applied", failure.exception.observation["configuration_error"])

    def test_check_failure_stages_and_remote_branch(self):
        health = {"initialized": True, "sealed": False, "standby": False, "version": "2.7.4"}
        seal = {"initialized": True, "sealed": False, "version": "2.7.4"}
        remote_params = params(component="check", hostname="node2.ambari-cluster.local",
                               server_host=NODE1)
        with patch.object(runtime, "health_status", return_value=(503, dict(health, sealed=True))), \
                patch.object(runtime, "seal_status", return_value=seal):
            with self.assertRaises(runtime.CheckFailure) as failure:
                runtime.check(request("check", remote_params))
            self.assertEqual(failure.exception.observation["stage"], "health")
            self.assertTrue(failure.exception.observation["remote"])
        with patch.object(runtime, "health_status", return_value=(200, health)), \
                patch.object(runtime, "seal_status", return_value=seal):
            observed = runtime.check(request("check", remote_params))
            self.assertTrue(observed["check"]["remote"])
            self.assertEqual(observed["check"]["host"], NODE1)

    def test_read_write_probe_and_cleanup_failure(self):
        good = [
            (200, {}),
            (200, {"data": {"data": {"value": "unused"}}}),
        ]
        # Match the generated random value by echoing request body in the fake API.
        value_seen = {}

        def fake_api(method, path, port, body=None, token=None, expect=(200,), **kwargs):
            if method == "POST":
                value_seen["value"] = body["data"]["value"]
                return (200, {})
            if method == "GET":
                return (200, {"data": {"data": {"value": value_seen["value"]}}})
            return (204, {})

        with patch.object(runtime, "api_request", side_effect=fake_api):
            observed = runtime._read_write_probe(8200, "tok", EXECUTION_ID, "127.0.0.1")
        self.assertTrue(observed["verified"])
        self.assertTrue(observed["cleanup"])

        def failing_cleanup(method, path, port, body=None, token=None, expect=(200,), **kwargs):
            if method == "POST":
                value_seen["value"] = body["data"]["value"]
                return (200, {})
            if method == "GET":
                return (200, {"data": {"data": {"value": value_seen["value"]}}})
            raise runtime.ApiFailure("delete failed")

        with patch.object(runtime, "api_request", side_effect=failing_cleanup):
            with self.assertRaises(runtime.CheckFailure) as failure:
                runtime._read_write_probe(8200, "tok", EXECUTION_ID, "127.0.0.1")
            self.assertEqual(failure.exception.observation["stage"], "cleanup")

    def test_version_check_and_execute_role_guards(self):
        with patch.object(runtime, "installed", return_value={"version": "2.7.4"}), \
                patch.object(runtime, "require_platform", return_value=None):
            observed = runtime.version_check(params())
            self.assertEqual(observed["software"]["version"], "2.7.4")
            with self.assertRaises(ValueError):
                runtime.execute(request("check", params(component="server")))
            with self.assertRaises(ValueError):
                runtime.execute(request("install", params(component="check")))
            with self.assertRaises(ValueError):
                runtime.execute(request("bogus", params()))

    def test_describe_error_redacts_exception_detail_if_secret_absent(self):
        failure = runtime.CheckFailure({"stage": "seal", "host": NODE1})
        described = runtime.describe(failure)
        self.assertEqual(described["error_type"], "CheckFailure")
        self.assertIn("stage", described)
        described = runtime.describe(ValueError("OpenBao is sealed"))
        self.assertEqual(described["configuration_error"], "OpenBao is sealed")


class MetadataTests(unittest.TestCase):
    def _parse(self, relative):
        return ElementTree.parse(str(BASE / relative)).getroot()

    def test_service_metadata_and_configuration_surface(self):
        root = self._parse("metainfo.xml")
        service = root.find(".//services/service")
        self.assertEqual(service.findtext("name"), "OPENBAO")
        self.assertEqual(service.findtext("version"), "2.7.4")
        component = service.find(".//components/component")
        self.assertEqual(component.findtext("name"), "OPENBAO_SERVER")
        self.assertEqual(component.findtext("cardinality"), "1+")
        scripts = [node.text for node in root.findall(".//package/name")] if False else []
        self.assertTrue((BASE / "package/scripts/server.py").is_file())
        self.assertTrue((BASE / "package/scripts/service_check.py").is_file())
        env = self._parse("configuration/openbao-env.xml")
        property_names = [prop.findtext("name") for prop in env.findall("property")]
        self.assertEqual(property_names, ["server_host", "api_port", "cluster_port", "openbao_user", "data_dir", "source_url"])
        conf = self._parse("configuration/openbao-conf.xml")
        content = conf.find("property/value").text
        for placeholder in ("{{ip}}", "{{api_port}}", "{{cluster_port}}", "{{data_dir}}", "{{node_id}}"):
            self.assertIn(placeholder, content)
        theme = json.loads((BASE / "themes/theme.json").read_text())
        wiring = [entry["config"] for entry in theme["configuration"]["placement"]["configs"]]
        self.assertIn("openbao-conf/content", wiring)
        self.assertIn("openbao-env/api_port", wiring)
        widgets = [entry["config"] for entry in theme["configuration"]["widgets"]]
        self.assertEqual(sorted(widgets), sorted(wiring))
        quicklinks = json.loads((BASE / "quicklinks/quicklinks.json").read_text())
        names = [link["name"] for link in quicklinks["configuration"]["links"]]
        self.assertEqual(names, ["openbao_ui", "openbao_health"])

    def test_manifest_source_and_shared_files_match_repository(self):
        mpack = json.loads((ROOT / "mpacks/openbao/mpack.json").read_text())
        self.assertEqual(mpack["name"], "openbao")
        self.assertEqual(mpack["version"], "1.0.0.1")
        source = json.loads((ROOT / "mpacks/openbao/source.json").read_text())
        self.assertEqual(source["extension"], "OPENBAO/1.0")
        self.assertEqual(source["service"], "OPENBAO")
        self.assertEqual(source["component"], "OPENBAO_SERVER")
        self.assertEqual(source["software_version"], openbao_config.VERSION)
        self.assertEqual(source["software_license"], "MPL-2.0")
        self.assertEqual(source["source"]["sha256"], openbao_config.ARCHIVE_SHA256)
        self.assertEqual(source["source"]["binary_sha256"], openbao_config.BINARY_SHA256)
        self.assertEqual(source["source"]["required_files"], openbao_config.REQUIRED)
        shared = json.loads((ROOT / "mpacks/openbao/shared-files.json").read_text())
        self.assertEqual(len(shared["files"]), 8)
        for entry in shared["files"]:
            path = ROOT / entry["source"]
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), entry["digest"], entry["source"])
            self.assertTrue(entry["target"].startswith("extensions/OPENBAO/1.0/services/OPENBAO/package/scripts/"))
        license_text = (ROOT / "mpacks/openbao/extensions/OPENBAO/1.0/services/OPENBAO/../../../../NOTICE")
        self.assertTrue((ROOT / "mpacks/openbao/NOTICE").is_file())
        self.assertIn("Mozilla Public License 2.0", (ROOT / "mpacks/openbao/NOTICE").read_text())


if __name__ == "__main__":
    unittest.main()

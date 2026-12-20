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
import socket
import sys
import tempfile
import unittest
import uuid
from contextlib import ExitStack, contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree

sys.dont_write_bytecode = True

try:
    import dbus  # noqa: F401
    from gi.repository import GLib  # noqa: F401
except ImportError:
    pass

ROOT = Path(__file__).resolve().parents[1]
SHARED = ROOT / "shared"
SCRIPTS = ROOT / "mpacks/milvus/extensions/MILVUS/1.0/services/MILVUS/package/scripts"
sys.path.insert(0, str(SHARED))
sys.path.insert(0, str(SCRIPTS))


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


milvus = load("milvus_runtime_test", SCRIPTS / "runtime.py")
prestart = load("milvus_prestart_test", SCRIPTS / "prestart.py")
milvus_check = load("milvus_check_test", SCRIPTS / "milvus_check.py")

_CONTENT = None


def config_content():
    global _CONTENT
    if _CONTENT is None:
        metadata = ElementTree.parse(
            str(SCRIPTS.parent.parent / "configuration/milvus-config.xml"))
        for item in metadata.findall("property"):
            if item.findtext("name") == "content":
                _CONTENT = item.findtext("value")
                break
        if _CONTENT is None:
            raise AssertionError("Milvus content property is missing")
    return _CONTENT


def request(component="check", password="AcceptanceSecret2", content=None, **changes):
    parameters = {
        "component": component,
        "hostname": "milvus.test",
        "server_host": "milvus.test",
        "grpc_port": "19530",
        "metrics_port": "9091",
        "embedded_etcd_port": "12379",
        "listen_address": "192.168.48.3",
        "data_directory": "/var/lib/milvus",
        "root_password": password,
        "source_url": "",
        "native_configs": {
            "schema_version": 1,
            "types": {"milvus-config": {
                "content": content if content is not None else config_content()}},
        },
    }
    parameters.update(changes)
    return {
        "schema_version": 1,
        "definition_snapshot": "a" * 64,
        "execution_id": "12345678-1234-4234-8234-123456789abc",
        "task_id": 5,
        "action": "check",
        "parameters": parameters,
    }


def collection_for(request_value):
    return "ambari_mpack_milvus_" + uuid.UUID(request_value["execution_id"]).hex


def sdk_inventory():
    value = dict(milvus.SDK_PACKAGES)
    value["pip"] = milvus.PIP_VERSION
    return value


def write_file(path, value, *args, **kwargs):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(value, bytes):
        value = value.decode("utf-8")
    path.write_text(value, encoding="utf-8")


@contextmanager
def runtime_fixture(root):
    paths = {
        "config": root / "milvus.yaml",
        "dropin": root / "milvus.service.d/ambari.conf",
        "glog": root / "glog.conf",
        "embed": root / "embedEtcd.yaml",
        "runtime": root / "runtime.json",
        "marker": root / "started.json",
        "check_script": root / "milvus_check.py",
        "prestart": root / "prestart.py",
    }
    paths["dropin"].parent.mkdir(parents=True, exist_ok=True)
    with patch.multiple(
            milvus,
            BASE_CONFIG=paths["config"], DROPIN=paths["dropin"],
            GLOG_CONFIG=paths["glog"], EMBED_ETCD_CONFIG=paths["embed"],
            RUNTIME=paths["runtime"], MARKER=paths["marker"],
            CHECK_SCRIPT=paths["check_script"], STATE_DIR=root, STATE=root,
            PRESTART=paths["prestart"]), \
            patch.multiple(
                prestart, CONFIG=paths["config"], DROPIN=paths["dropin"],
                GLOG=paths["glog"], EMBED_ETCD=paths["embed"],
                MARKER=paths["marker"]), \
            patch.object(milvus, "atomic_file", side_effect=write_file):
        yield paths


def prepare_runtime(paths, request_value):
    settings = milvus.settings(request_value["parameters"])
    prepared = milvus.runtime_configuration(request_value["parameters"], settings)
    write_file(paths["config"], prepared["configuration"])
    write_file(paths["dropin"], prepared["dropin"])
    write_file(paths["glog"], prepared["glog"])
    write_file(paths["embed"], prepared["embed"])
    write_file(paths["runtime"], json.dumps(prepared["runtime"], sort_keys=True))
    write_file(paths["check_script"], "# test SDK check placeholder\n")
    prestart.main()
    return settings, prepared


class MilvusSettingsTests(unittest.TestCase):
    def test_valid_settings(self):
        value = milvus.settings(request()["parameters"])
        self.assertEqual(value["host"], "milvus.test")
        self.assertEqual(value["grpc_port"], 19530)
        self.assertEqual(value["metrics_port"], 9091)
        self.assertEqual(value["embedded_etcd_port"], 12379)
        self.assertEqual(value["listen_address"], "192.168.48.3")
        self.assertEqual(str(value["data_directory"]), "/var/lib/milvus")
        self.assertEqual(value["source_url"], milvus.RPM_URL)
        check = dict(request()["parameters"], hostname="other.test")
        self.assertEqual(milvus.settings(check)["host"], "milvus.test")


    def test_empty_listen_address_resolves_assigned_host_ipv4(self):
        parameters = dict(request()["parameters"], listen_address="")
        with patch.object(milvus, "resolve_listen_address",
                          return_value="192.168.48.3") as resolve:
            value = milvus.settings(parameters)
        resolve.assert_called_once_with("milvus.test")
        self.assertEqual(value["listen_address"], "192.168.48.3")
        self.assertEqual(value["host"], "milvus.test")

    def test_missing_listen_address_resolves_assigned_host_ipv4(self):
        parameters = dict(request()["parameters"])
        parameters.pop("listen_address")
        with patch.object(milvus, "resolve_listen_address",
                          return_value="192.168.48.3") as resolve:
            value = milvus.settings(parameters)
        resolve.assert_called_once_with("milvus.test")
        self.assertEqual(value["listen_address"], "192.168.48.3")

    def test_listen_address_resolution_is_deterministic_and_single(self):
        record = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.48.3", 0))
        self.assertEqual(
            milvus.resolve_listen_address("milvus.test", lambda *_: [record]),
            "192.168.48.3")
        self.assertEqual(
            milvus.resolve_listen_address("milvus.test", lambda *_: [record, record]),
            "192.168.48.3")

    def test_listen_address_resolution_fails_when_missing_or_ambiguous(self):
        records = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.48.3", 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.48.4", 0)),
        ]
        for value, message in (([], "did not resolve"),
                               (records, "multiple IPv4")):
            with self.subTest(value=value), self.assertRaises(ValueError) as context:
                milvus.resolve_listen_address("milvus.test", lambda *_, v=value: v)
            self.assertIn(message, str(context.exception))
        def failing(*_):
            raise socket.gaierror("no host")
        with self.assertRaises(ValueError) as context:
            milvus.resolve_listen_address("missing.test", failing)
        self.assertIn("could not be resolved", str(context.exception))

    def test_explicit_listen_address_all_zero_is_rejected_with_reason(self):
        with self.assertRaises(ValueError) as context:
            milvus.settings(dict(request()["parameters"], listen_address="0.0.0.0"))
        message = str(context.exception)
        self.assertIn("Milvus 2.6.3", message)
        self.assertIn("0.0.0.0", message)

    def test_embedded_etcd_port_default_and_explicit_values(self):
        default = milvus.settings(request()["parameters"])
        self.assertEqual(default["embedded_etcd_port"], 12379)
        explicit = milvus.settings(dict(request()["parameters"], embedded_etcd_port="12380"))
        self.assertEqual(explicit["embedded_etcd_port"], 12380)
        port_2379 = milvus.settings(dict(request()["parameters"], embedded_etcd_port="2379"))
        self.assertEqual(port_2379["embedded_etcd_port"], 2379)
        omitted = dict(request()["parameters"])
        omitted.pop("embedded_etcd_port")
        self.assertEqual(milvus.settings(omitted)["embedded_etcd_port"], 12379)

    def test_embedded_etcd_port_does_not_conflict_with_etcd_service_on_2379(self):
        default = milvus.settings(request()["parameters"])
        with patch.object(milvus, "listening_ports", return_value={2379}):
            milvus.require_ports_free(
                [default["grpc_port"], default["metrics_port"], default["embedded_etcd_port"]])
            with self.assertRaises(ValueError):
                milvus.require_ports_free([2379])

    def test_credentials_ports_paths_and_placement_are_explicit(self):
        base = request()["parameters"]
        for change in (
                {"root_password": "short"},
                {"root_password": "Milvus"},
                {"root_password": "alllowercaseletters"},
                {"root_password": "123456789012"},
                {"root_password": "GoodPassword1:bad"},
                {"component": "server", "hostname": "foreign.test"},
                {"grpc_port": "0"},
                {"metrics_port": "70000"},
                {"metrics_port": "19530"},
                {"embedded_etcd_port": "1023"},
                {"embedded_etcd_port": "65536"},
                {"embedded_etcd_port": "0"},
                {"embedded_etcd_port": "not-a-port"},
                {"embedded_etcd_port": "19530"},
                {"embedded_etcd_port": "9091"},
                {"embedded_etcd_port": "08000"},
                {"listen_address": "0.0.0.0"},
                {"listen_address": "::1"},
                {"listen_address": "not-an-ip"},
                {"data_directory": "/tmp/milvus"},
                {"data_directory": "/var/lib/milvus/ambari/data"},
                {"data_directory": "relative"},
                {"source_url": "http://example.test/milvus.rpm"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                milvus.settings(dict(base, **change))

    def test_password_is_not_echoed_in_errors(self):
        for password in ("short", "GoodPassword1:bad"):
            value = dict(request()["parameters"], root_password=password)
            try:
                milvus.settings(value)
            except ValueError as error:
                self.assertNotIn(password, str(error))
            else:
                self.fail("invalid password was accepted")

    def test_root_password_rules(self):
        self.assertEqual(milvus.root_password("AcceptanceSecret2"), "AcceptanceSecret2")
        self.assertEqual(milvus.root_password("A12345678901"), "A12345678901")
        for value in ("A123456789", "A" * 73, "_1234567890", "Abcdefghijk", "Password1234"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                milvus.root_password(value)


class MilvusConfigurationTests(unittest.TestCase):
    def render(self, content=None, **changes):
        value = request(content=content, **changes)
        settings = milvus.settings(value["parameters"])
        return milvus.render_configuration(value["parameters"], settings)

    def test_default_content_renders_managed_values(self):
        rendered = self.render()
        self.assertNotIn("__MILVUS_", rendered)
        document = milvus.parse_yaml(rendered)
        self.assertEqual(document["etcd.use.embed"], "true")
        self.assertEqual(document["etcd.data.data.dir"], "/var/lib/milvus/etcd")
        self.assertEqual(document["etcd.endpoints"], "127.0.0.1:12379")
        self.assertEqual(document["localStorage.path"], "/var/lib/milvus/data/")
        self.assertEqual(document["mq.type"], "rocksmq")
        self.assertEqual(document["rocksmq.path"], "/var/lib/milvus/rdb_data")
        self.assertEqual(document["proxy.ip"], "192.168.48.3")
        self.assertEqual(document["proxy.port"], "19530")
        self.assertEqual(document["log.file.rootPath"], "/var/lib/milvus/logs")
        self.assertEqual(document["common.storageType"], "local")
        self.assertEqual(document["common.security.authorizationEnabled"], "true")
        self.assertEqual(document["common.security.defaultRootPassword"], "AcceptanceSecret2")
        self.assertNotIn("defaultRootPassword: Milvus", rendered)


    def test_empty_listen_address_renders_resolved_ipv4(self):
        with patch.object(milvus, "resolve_listen_address",
                          return_value="10.20.30.40"):
            rendered = self.render(listen_address="")
        document = milvus.parse_yaml(rendered)
        self.assertEqual(document["proxy.ip"], "10.20.30.40")

    def test_custom_ports_paths_and_password_are_replaced(self):
        rendered = self.render(
            grpc_port="19531", metrics_port="9092", listen_address="127.0.0.1",
            data_directory="/var/lib/milvus/custom", password="AnotherSecret9")
        document = milvus.parse_yaml(rendered)
        self.assertEqual(document["proxy.port"], "19531")
        self.assertEqual(document["proxy.ip"], "127.0.0.1")
        self.assertEqual(document["etcd.data.data.dir"], "/var/lib/milvus/custom/etcd")
        self.assertEqual(document["localStorage.path"], "/var/lib/milvus/custom/data/")
        self.assertEqual(document["rocksmq.path"], "/var/lib/milvus/custom/rdb_data")
        self.assertEqual(document["log.file.rootPath"], "/var/lib/milvus/custom/logs")
        self.assertEqual(document["common.security.defaultRootPassword"], "AnotherSecret9")

    def test_embedded_etcd_port_is_rendered_into_milvus_and_embed_config(self):
        value = request(embedded_etcd_port="12380")
        settings = milvus.settings(value["parameters"])
        prepared = milvus.runtime_configuration(value["parameters"], settings)
        document = milvus.parse_yaml(prepared["configuration"])
        self.assertEqual(document["etcd.endpoints"], "127.0.0.1:12380")
        embed = milvus.parse_yaml(prepared["embed"])
        self.assertEqual(embed["listen-client-urls"], "http://127.0.0.1:12380")
        self.assertEqual(embed["advertise-client-urls"], "http://127.0.0.1:12380")
        self.assertEqual(embed["data-dir"], "/var/lib/milvus/etcd")
        self.assertEqual(prepared["runtime"]["embedded_etcd_port"], 12380)
        self.assertIn('Environment="ETCD_DATA_DIR=/var/lib/milvus/etcd"', prepared["dropin"])
        default_value = request()
        default_settings = milvus.settings(default_value["parameters"])
        default_prepared = milvus.runtime_configuration(
            default_value["parameters"], default_settings)
        self.assertIn("http://127.0.0.1:12379", default_prepared["embed"])
        self.assertNotIn(":2379", default_prepared["embed"])
        self.assertEqual(
            milvus.parse_yaml(default_prepared["configuration"])["etcd.endpoints"],
            "127.0.0.1:12379")

    def test_legacy_2379_endpoint_content_is_rewritten_to_configured_port(self):
        legacy = config_content().replace(
            "  endpoints: __MILVUS_ETCD_ENDPOINTS__", "  endpoints: 127.0.0.1:2379", 1)
        self.assertIn("  endpoints: 127.0.0.1:2379", legacy)
        rendered = self.render(content=legacy)
        document = milvus.parse_yaml(rendered)
        self.assertEqual(document["etcd.endpoints"], "127.0.0.1:12379")

    def test_unknown_and_missing_placeholders_fail(self):
        with self.assertRaises(milvus.ConfigurationError):
            self.render(content=config_content() + "\n# __MILVUS_UNKNOWN__\n")
        with self.assertRaises(milvus.ConfigurationError):
            self.render(content=config_content().replace("__MILVUS_GRPC_PORT__", "19530"))
        with self.assertRaises(milvus.ConfigurationError):
            self.render(content=config_content().replace(
                "__MILVUS_ROOT_PASSWORD__", "AcceptanceSecret2"))

    def test_empty_and_invalid_content_fail(self):
        for value in ("", "   \n", "# only a comment\n", "not: [valid"):
            with self.subTest(value=value), self.assertRaises(milvus.ConfigurationError):
                self.render(content=value)

    def test_duplicate_yaml_keys_fail(self):
        with self.assertRaises(milvus.ConfigurationError):
            self.render(content=config_content() + "\nproxy:\n  port: 19530\n")

    def test_managed_invariants_are_not_editable(self):
        for old, new in (
                ("authorizationEnabled: true", "authorizationEnabled: false"),
                ("  type: rocksmq", "  type: pulsar"),
                ("  storageType: local", "  storageType: remote"),
                ("    embed: true", "    embed: false"),
                ("  endpoints: __MILVUS_ETCD_ENDPOINTS__", "  endpoints: etcd.example:2379"),
                ("  path: __MILVUS_DATA_DIR__/data/", "  path: /tmp/milvus-data")):
            with self.subTest(old=old):
                content = config_content()
                self.assertEqual(content.count(old), 1)
                with self.assertRaises(milvus.ConfigurationError):
                    self.render(content=content.replace(old, new, 1))

    def test_template_content_parses_and_keeps_placeholders(self):
        document = milvus.parse_yaml(config_content())
        self.assertEqual(document["proxy.port"], "__MILVUS_GRPC_PORT__")
        self.assertEqual(document["proxy.ip"], "__MILVUS_LISTEN_ADDRESS__")
        self.assertEqual(document["common.security.defaultRootPassword"],
                         "__MILVUS_ROOT_PASSWORD__")
        self.assertEqual(document["localStorage.path"], "__MILVUS_DATA_DIR__/data/")
        self.assertIn("proxy:\n", config_content())


class MilvusMarkerTests(unittest.TestCase):
    def test_prestart_marker_and_configuration_applied(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with runtime_fixture(root) as paths:
                request_value = request()
                settings, prepared = prepare_runtime(paths, request_value)
                self.assertTrue(milvus.configuration_applied())
                marker = json.loads(paths["marker"].read_text(encoding="utf-8"))
                self.assertEqual(marker["schema_version"], 1)
                self.assertEqual(marker["service"], "milvus")
                self.assertEqual(marker["config_sha256"],
                                 hashlib.sha256(paths["config"].read_bytes()).hexdigest())
                self.assertEqual(marker["config_sha256"],
                                 prepared["runtime"]["config_sha256"])
                self.assertNotIn("AcceptanceSecret2",
                                 paths["marker"].read_text(encoding="utf-8"))
                self.assertEqual(paths["marker"].stat().st_mode & 0o777, 0o640)
                paths["config"].write_text(
                    paths["config"].read_text(encoding="utf-8") + "# changed\n",
                    encoding="utf-8")
                self.assertFalse(milvus.configuration_applied())

    def test_missing_or_invalid_marker_is_not_applied(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with runtime_fixture(root) as paths:
                prepare_runtime(paths, request())
                self.assertTrue(milvus.configuration_applied())
                paths["marker"].unlink()
                self.assertFalse(milvus.configuration_applied())
                paths["marker"].write_text("not json", encoding="utf-8")
                self.assertFalse(milvus.configuration_applied())
                paths["marker"].write_text(json.dumps({
                    "schema_version": 1, "service": "other",
                    "config_sha256": "0" * 64}), encoding="utf-8")
                self.assertFalse(milvus.configuration_applied())

    def test_prestart_refuses_a_missing_configuration_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with runtime_fixture(root) as paths:
                prepare_runtime(paths, request())
                paths["config"].unlink()
                with self.assertRaises(OSError):
                    prestart.main()


class MilvusServiceCheckTests(unittest.TestCase):
    def test_service_check_success_and_no_secret_leak(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            request_value = request()
            with runtime_fixture(root) as paths:
                settings, prepared = prepare_runtime(paths, request_value)
                observed_value = {
                    "schema_version": 1,
                    "execution_id": request_value["execution_id"],
                    "outcome": "APPLIED", "stage": "verified",
                    "collection": collection_for(request_value),
                    "inserted": 2, "search_id": 1, "query_count": 2,
                    "cleanup": True, "server_version": "2.6.3",
                    "sdk_version": "2.6.3",
                }
                captured = {}

                def run(command, **kwargs):
                    captured["command"] = command
                    captured["request"] = json.loads(
                        Path(command[-2]).read_text(encoding="utf-8"))
                    Path(command[-1]).write_text(
                        json.dumps(observed_value), encoding="utf-8")
                    return SimpleNamespace(returncode=0)

                with patch.object(milvus, "installed", return_value={"rpm": "test"}), \
                        patch.object(milvus, "unit_observation",
                                     return_value={"active_state": "active"}), \
                        patch.object(milvus, "health", return_value=True), \
                        patch.object(milvus, "check_embedded_etcd", return_value=True), \
                        patch.object(milvus, "sdk_venv_python",
                                     return_value=root / "python"), \
                        patch.object(milvus.subprocess, "run", side_effect=run):
                    observed = milvus.check(request_value, settings)
                self.assertEqual(observed["collection"], collection_for(request_value))
                self.assertEqual(observed["server_version"], "2.6.3")
                self.assertEqual(observed["sdk_version"], "2.6.3")
                self.assertTrue(observed["cleanup"])
                self.assertEqual(observed["configuration_sha256"],
                                 prepared["runtime"]["config_sha256"])
                self.assertEqual(captured["request"]["root_password"], "AcceptanceSecret2")
                self.assertNotIn("AcceptanceSecret2", json.dumps(observed))

    def test_saved_but_unapplied_configuration_is_detected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with runtime_fixture(root) as paths:
                old = request(password="OldSecret123")
                prepare_runtime(paths, old)
                new = request(password="NewSecret456")
                settings = milvus.settings(new["parameters"])
                with patch.object(milvus, "installed", return_value={"rpm": "test"}):
                    with self.assertRaises(milvus.CheckFailure) as failure:
                        milvus.check(new, settings)
                self.assertEqual(failure.exception.observation["stage"], "configuration")
                self.assertIn("saved configuration that has not been applied",
                              failure.exception.observation["configuration_error"])

    def test_on_disk_configuration_mismatch_is_detected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with runtime_fixture(root) as paths:
                request_value = request()
                settings, unused = prepare_runtime(paths, request_value)
                write_file(paths["config"],
                           paths["config"].read_text(encoding="utf-8") + "# tampered\n")
                with patch.object(milvus, "installed", return_value={"rpm": "test"}):
                    with self.assertRaises(milvus.CheckFailure) as failure:
                        milvus.check(request_value, settings)
                self.assertEqual(failure.exception.observation["stage"], "configuration")
                self.assertIn("on-disk configuration differs",
                              failure.exception.observation["configuration_error"])

    def test_unloaded_configuration_is_detected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with runtime_fixture(root) as paths:
                request_value = request()
                settings, unused = prepare_runtime(paths, request_value)
                paths["marker"].unlink()
                with patch.object(milvus, "installed", return_value={"rpm": "test"}):
                    with self.assertRaises(milvus.CheckFailure) as failure:
                        milvus.check(request_value, settings)
                self.assertEqual(failure.exception.observation["stage"], "configuration")
                self.assertIn("has not loaded the saved configuration",
                              failure.exception.observation["configuration_error"])

    def test_check_fails_when_service_is_stopped(self):
        request_value = request()
        settings = milvus.settings(request_value["parameters"])
        with patch.object(milvus, "installed", return_value={"rpm": "test"}), \
                patch.object(milvus, "_check_configuration", return_value={"config_sha256": "x" * 64}), \
                patch.object(milvus, "unit_observation",
                             return_value={"active_state": "inactive"}):
            with self.assertRaises(milvus.CheckFailure) as failure:
                milvus.check(request_value, settings)
        self.assertEqual(failure.exception.observation["stage"], "systemd")

    def test_check_fails_when_health_endpoint_is_unavailable(self):
        request_value = request()
        settings = milvus.settings(request_value["parameters"])
        error = milvus.CheckFailure({
            "stage": "health", "host": "milvus.test", "port": 9091,
            "configuration_error": "Milvus health check failed"})
        with patch.object(milvus, "installed", return_value={"rpm": "test"}), \
                patch.object(milvus, "_check_configuration", return_value={"config_sha256": "x" * 64}), \
                patch.object(milvus, "unit_observation",
                             return_value={"active_state": "active"}), \
                patch.object(milvus, "check_embedded_etcd", return_value=True), \
                patch.object(milvus, "health", side_effect=error), \
                patch.object(milvus, "run_sdk_check") as run_sdk_check:
            with self.assertRaises(milvus.CheckFailure) as failure:
                milvus.check(request_value, settings)
            run_sdk_check.assert_not_called()
        self.assertEqual(failure.exception.observation["stage"], "health")

    def test_check_fails_when_embedded_etcd_is_unreachable(self):
        request_value = request()
        settings = milvus.settings(request_value["parameters"])
        with patch.object(milvus.socket, "create_connection",
                          side_effect=OSError("refused")):
            with self.assertRaises(milvus.CheckFailure) as failure:
                milvus.check_embedded_etcd(12379)
        self.assertEqual(failure.exception.observation["stage"], "dependency")
        self.assertIn("embedded etcd is not reachable",
                      failure.exception.observation["configuration_error"])

    def test_check_stops_at_the_embedded_etcd_dependency(self):
        request_value = request()
        settings = milvus.settings(request_value["parameters"])
        dependency_error = milvus.CheckFailure({
            "stage": "dependency", "configuration_error": "embedded etcd unreachable"})
        with patch.object(milvus, "installed", return_value={"rpm": "test"}), \
                patch.object(milvus, "_check_configuration", return_value={"config_sha256": "x" * 64}), \
                patch.object(milvus, "unit_observation",
                             return_value={"active_state": "active"}), \
                patch.object(milvus, "check_embedded_etcd", side_effect=dependency_error), \
                patch.object(milvus, "health") as health:
            with self.assertRaises(milvus.CheckFailure) as failure:
                milvus.check(request_value, settings)
            health.assert_not_called()
        self.assertEqual(failure.exception.observation["stage"], "dependency")

    def test_sdk_result_identity_and_version_validation(self):
        request_value = request()
        settings = milvus.settings(request_value["parameters"])
        collection = collection_for(request_value)
        good = {
            "schema_version": 1, "execution_id": request_value["execution_id"],
            "outcome": "APPLIED", "stage": "verified", "collection": collection,
            "inserted": 2, "search_id": 1, "query_count": 2, "cleanup": True,
            "server_version": "2.6.3", "sdk_version": "2.6.3",
        }
        self.assertEqual(milvus._validate_sdk_result(request_value, good), good)
        for change in ({"collection": "foreign"}, {"execution_id": "foreign"},
                       {"schema_version": 2}, {"sdk_version": "2.6.2"},
                       {"inserted": 1}, {"cleanup": False}):
            with self.subTest(change=change), self.assertRaises((ValueError, milvus.CheckFailure)):
                milvus._validate_sdk_result(request_value, dict(good, **change))
        with self.assertRaises(milvus.CheckFailure) as failure:
            milvus._validate_sdk_result(
                request_value, dict(good, server_version="2.6.2"))
        self.assertEqual(failure.exception.observation["stage"], "version")

    def test_sdk_check_failure_redacts_password(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with runtime_fixture(root) as paths:
                request_value = request()
                settings, unused = prepare_runtime(paths, request_value)
                write_file(paths["check_script"], "# test SDK check placeholder\n")
                failure_value = {
                    "schema_version": 1,
                    "execution_id": request_value["execution_id"],
                    "outcome": "UNRESOLVED", "stage": "authentication",
                    "collection": collection_for(request_value), "cleanup": True,
                    "server_version": None, "sdk_version": "2.6.3",
                    "error_type": "RuntimeError",
                    "error": "provided password AcceptanceSecret2 is wrong",
                }

                def run(command, **kwargs):
                    Path(command[-1]).write_text(
                        json.dumps(failure_value), encoding="utf-8")
                    return SimpleNamespace(returncode=1)

                with patch.object(milvus, "sdk_venv_python",
                                  return_value=root / "python"), \
                        patch.object(milvus.subprocess, "run", side_effect=run):
                    with self.assertRaises(milvus.CheckFailure) as failure:
                        milvus.run_sdk_check(request_value, settings)
                self.assertEqual(failure.exception.observation["stage"], "authentication")
                self.assertNotIn("AcceptanceSecret2",
                                 json.dumps(failure.exception.observation))

    def test_sdk_check_rejects_foreign_observations(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with runtime_fixture(root) as paths:
                request_value = request()
                settings, unused = prepare_runtime(paths, request_value)
                write_file(paths["check_script"], "# test SDK check placeholder\n")
                failure_value = {
                    "schema_version": 1,
                    "execution_id": request_value["execution_id"],
                    "outcome": "APPLIED", "stage": "verified",
                    "collection": "foreign-collection", "inserted": 2,
                    "search_id": 1, "query_count": 2, "cleanup": True,
                    "server_version": "2.6.3", "sdk_version": "2.6.3",
                }

                def run(command, **kwargs):
                    Path(command[-1]).write_text(
                        json.dumps(failure_value), encoding="utf-8")
                    return SimpleNamespace(returncode=0)

                with patch.object(milvus, "sdk_venv_python",
                                  return_value=root / "python"), \
                        patch.object(milvus.subprocess, "run", side_effect=run):
                    with self.assertRaises(ValueError):
                        milvus.run_sdk_check(request_value, settings)


class MilvusStartStopTests(unittest.TestCase):
    def server_request(self, **changes):
        return request(component="server", **changes)

    def test_start_does_not_restart_an_active_healthy_service(self):
        value = self.server_request()
        settings = milvus.settings(value["parameters"])
        with patch.object(milvus, "installed", return_value={"rpm": "test"}), \
                patch.object(milvus, "require_configured"), \
                patch.object(milvus, "unit_observation",
                             return_value={"active_state": "active"}) as unit_observation, \
                patch.object(milvus, "configuration_applied", return_value=True), \
                patch.object(milvus, "health", return_value=True), \
                patch.object(milvus, "stop_unit") as stop_unit:
            observed = milvus.start(value["parameters"], settings)
        self.assertTrue(observed["health"])
        unit_observation.assert_called_once_with(milvus.UNIT, None)
        stop_unit.assert_not_called()

    def test_start_replaces_an_active_service_with_unapplied_configuration(self):
        value = self.server_request()
        settings = milvus.settings(value["parameters"])
        calls = []

        def unit(name, action=None):
            calls.append(action)
            return {"active_state": "active"}

        with patch.object(milvus, "installed", return_value={"rpm": "test"}), \
                patch.object(milvus, "require_configured"), \
                patch.object(milvus, "unit_observation", side_effect=unit), \
                patch.object(milvus, "configuration_applied", return_value=False), \
                patch.object(milvus, "stop_unit") as stop_unit, \
                patch.object(milvus, "require_ports_free") as require_ports_free, \
                patch.object(milvus, "wait_ready") as wait_ready:
            observed = milvus.start(value["parameters"], settings)
        self.assertTrue(observed["health"])
        stop_unit.assert_called_once_with()
        require_ports_free.assert_called_once_with([19530, 9091, 12379])
        wait_ready.assert_called_once_with("milvus.test", 9091)
        self.assertIn("start", calls)

    def test_start_reports_a_failed_systemd_start(self):
        value = self.server_request()
        settings = milvus.settings(value["parameters"])

        def unit(name, action=None):
            if action == "start":
                raise RuntimeError("systemd start failed")
            return {"active_state": "inactive"}

        with patch.object(milvus, "installed", return_value={"rpm": "test"}), \
                patch.object(milvus, "require_configured"), \
                patch.object(milvus, "unit_observation", side_effect=unit), \
                patch.object(milvus, "require_ports_free"):
            with self.assertRaises(milvus.CheckFailure) as failure:
                milvus.start(value["parameters"], settings)
        self.assertEqual(failure.exception.observation["stage"], "start")
        self.assertIn("did not complete",
                      failure.exception.observation["configuration_error"])

    def test_wait_ready_reports_an_inactive_unit(self):
        health_error = milvus.CheckFailure({
            "stage": "health", "configuration_error": "unreachable"})
        with patch.object(milvus, "configuration_applied", return_value=True), \
                patch.object(milvus, "health", side_effect=health_error), \
                patch.object(milvus, "unit_observation",
                             return_value={"active_state": "inactive"}), \
                patch.object(milvus.time, "monotonic", side_effect=[0, 31]), \
                patch.object(milvus.time, "sleep"):
            with self.assertRaises(milvus.CheckFailure) as failure:
                milvus.wait_ready("milvus.test", 9091, seconds=30)
        self.assertEqual(failure.exception.observation["stage"], "start")
        self.assertIn("not active", failure.exception.observation["configuration_error"])

    def test_stop_keeps_data_and_reports_inactive_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = root / "data"
            data.mkdir()
            retained = data / "collection-data"
            retained.write_text("keep", encoding="utf-8")
            value = self.server_request()
            settings = milvus.settings(value["parameters"])
            with patch.object(milvus, "stop_unit",
                              return_value={"active_state": "inactive"}):
                observed = milvus.stop(value["parameters"], settings)
            self.assertEqual(observed["systemd"]["active_state"], "inactive")
            self.assertEqual(retained.read_text(encoding="utf-8"), "keep")


class MilvusInstallTests(unittest.TestCase):
    def server_request(self, **changes):
        return request(component="server", **changes)

    def test_idempotent_install_does_not_download_or_rewrite(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            value = self.server_request()
            settings = milvus.settings(value["parameters"])
            rpm = {"name": "milvus", "version": "2.6.3", "release": "1",
                   "architecture": "x86_64"}
            sdk = sdk_inventory()
            receipt = milvus._receipt_from(rpm, sdk, "2026-12-14T00:00:00Z")
            with patch.object(milvus, "prerequisites", return_value={"ok": True}), \
                    patch.object(milvus, "rpm_installed", return_value=rpm), \
                    patch.object(milvus, "read_receipt", return_value=receipt), \
                    patch.object(milvus, "read_install_state", return_value=None), \
                    patch.object(milvus, "verify_binary",
                                 return_value=milvus.BINARY_SHA256), \
                    patch.object(milvus, "ensure_sdk", return_value=sdk), \
                    patch.object(milvus, "INSTALL_STATE", root / "install-state.json"), \
                    patch.object(milvus, "RECEIPT", root / "install.json"), \
                    patch.object(milvus, "_run",
                                 side_effect=AssertionError("install ran a command")), \
                    patch.object(milvus, "atomic_file") as atomic_file:
                observed = milvus.install(value["parameters"], settings)
            self.assertFalse(atomic_file.called)
            self.assertEqual(observed["rpm"], rpm)
            self.assertEqual(observed["sdk"], sdk)
            self.assertEqual(observed["prerequisites"], {"ok": True})

    def test_user_home_skeleton_files_are_not_unmanaged_data(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(milvus, "DATA_ROOT", root):
                self.assertEqual(milvus._data_entries(), [])
            for name in sorted(milvus.HOME_SKELETON):
                (root / name).write_text("skeleton", encoding="utf-8")
            with patch.object(milvus, "DATA_ROOT", root):
                self.assertEqual(milvus._data_entries(), [])
            (root / "data").mkdir()
            (root / "milvus.db").write_text("foreign", encoding="utf-8")
            with patch.object(milvus, "DATA_ROOT", root):
                self.assertEqual(milvus._data_entries(), ["data", "milvus.db"])

    def test_home_skeleton_files_do_not_block_install(self):
        with tempfile.TemporaryDirectory() as directory, \
                tempfile.TemporaryDirectory() as work:
            root = Path(directory)
            cache_root = Path(work)
            for name in sorted(milvus.HOME_SKELETON):
                (root / name).write_text("skeleton", encoding="utf-8")
            value = self.server_request()
            settings = milvus.settings(value["parameters"])
            cache = cache_root / "milvus_2.6.3-1_amd64.rpm"
            cache.write_bytes(b"not the pinned rpm")
            with patch.object(milvus, "prerequisites", return_value={}), \
                    patch.object(milvus, "rpm_installed", return_value=None), \
                    patch.object(milvus, "read_receipt", return_value=None), \
                    patch.object(milvus, "read_install_state", return_value=None), \
                    patch.object(milvus, "_foreign_paths", return_value=[]), \
                    patch.object(milvus, "DATA_ROOT", root), \
                    patch.object(milvus, "require_ports_free"), \
                    patch.object(milvus, "ensure_management_directories"), \
                    patch.object(milvus, "INSTALL_STATE", cache_root / "install-state.json"), \
                    patch.object(milvus, "CACHE", cache), \
                    patch.object(milvus, "CACHE_DIR", cache_root), \
                    patch.object(milvus, "atomic_file"):
                with self.assertRaises(ValueError) as error:
                    milvus.install(value["parameters"], settings)
            self.assertIn("Cached Milvus RPM differs", str(error.exception))

    def test_foreign_data_next_to_home_skeleton_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in sorted(milvus.HOME_SKELETON):
                (root / name).write_text("skeleton", encoding="utf-8")
            (root / "data").mkdir()
            value = self.server_request()
            settings = milvus.settings(value["parameters"])
            with patch.object(milvus, "prerequisites", return_value={}), \
                    patch.object(milvus, "rpm_installed", return_value=None), \
                    patch.object(milvus, "read_receipt", return_value=None), \
                    patch.object(milvus, "read_install_state", return_value=None), \
                    patch.object(milvus, "_foreign_paths", return_value=[]), \
                    patch.object(milvus, "DATA_ROOT", root):
                with self.assertRaises(ValueError) as error:
                    milvus.install(value["parameters"], settings)
            self.assertIn("unmanaged Milvus data directory", str(error.exception))

    def test_unmanaged_rpm_is_refused(self):
        value = self.server_request()
        settings = milvus.settings(value["parameters"])
        rpm = {"name": "milvus", "version": "2.6.3", "release": "1",
               "architecture": "x86_64"}
        with patch.object(milvus, "prerequisites", return_value={}), \
                patch.object(milvus, "rpm_installed", return_value=rpm), \
                patch.object(milvus, "read_receipt", return_value=None), \
                patch.object(milvus, "read_install_state", return_value=None):
            with self.assertRaises(ValueError) as error:
                milvus.install(value["parameters"], settings)
        self.assertIn("unmanaged Milvus RPM", str(error.exception))

    def test_unmanaged_files_are_refused(self):
        value = self.server_request()
        settings = milvus.settings(value["parameters"])
        with patch.object(milvus, "prerequisites", return_value={}), \
                patch.object(milvus, "rpm_installed", return_value=None), \
                patch.object(milvus, "read_receipt", return_value=None), \
                patch.object(milvus, "read_install_state", return_value=None), \
                patch.object(milvus, "_foreign_paths", return_value=["/etc/milvus"]), \
                patch.object(milvus, "_data_entries", return_value=[]):
            with self.assertRaises(ValueError) as error:
                milvus.install(value["parameters"], settings)
        self.assertIn("Unmanaged Milvus files", str(error.exception))

    def test_unmanaged_data_is_refused(self):
        value = self.server_request()
        settings = milvus.settings(value["parameters"])
        with patch.object(milvus, "prerequisites", return_value={}), \
                patch.object(milvus, "rpm_installed", return_value=None), \
                patch.object(milvus, "read_receipt", return_value=None), \
                patch.object(milvus, "read_install_state", return_value=None), \
                patch.object(milvus, "_foreign_paths", return_value=[]), \
                patch.object(milvus, "_data_entries", return_value=["data"]):
            with self.assertRaises(ValueError) as error:
                milvus.install(value["parameters"], settings)
        self.assertIn("unmanaged Milvus data directory", str(error.exception))

    def test_cached_rpm_digest_is_verified(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cache = root / "milvus_2.6.3-1_amd64.rpm"
            cache.write_bytes(b"not the pinned rpm")
            value = self.server_request()
            settings = milvus.settings(value["parameters"])
            with patch.object(milvus, "prerequisites", return_value={}), \
                    patch.object(milvus, "rpm_installed", return_value=None), \
                    patch.object(milvus, "read_receipt", return_value=None), \
                    patch.object(milvus, "read_install_state", return_value=None), \
                    patch.object(milvus, "_foreign_paths", return_value=[]), \
                    patch.object(milvus, "_data_entries", return_value=[]), \
                    patch.object(milvus, "require_ports_free"), \
                    patch.object(milvus, "ensure_management_directories"), \
                    patch.object(milvus, "CACHE", cache), \
                    patch.object(milvus, "CACHE_DIR", root), \
                    patch.object(milvus, "atomic_file"):
                with self.assertRaises(ValueError) as error:
                    milvus.install(value["parameters"], settings)
            self.assertIn("Cached Milvus RPM differs", str(error.exception))

    def test_receipt_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            receipt = root / "install.json"
            receipt.write_text(json.dumps({
                "schema_version": 1, "name": "milvus", "version": "2.6.2",
                "release": "1", "architecture": "x86_64",
                "rpm_sha256": milvus.RPM_SHA256,
                "binary_sha256": milvus.BINARY_SHA256, "sdk": {}}),
                encoding="utf-8")
            with patch.object(milvus, "RECEIPT", receipt):
                with self.assertRaises(ValueError):
                    milvus.read_receipt()

    def test_rpm_query_parsing(self):
        completed = SimpleNamespace(
            returncode=0, stdout="milvus|2.6.3|1|x86_64\n", stderr="")
        with patch.object(milvus, "_run", return_value=completed):
            self.assertEqual(milvus.rpm_installed()["version"], "2.6.3")
        missing = SimpleNamespace(
            returncode=1, stdout="", stderr="package milvus is not installed\n")
        with patch.object(milvus, "_run", return_value=missing):
            self.assertIsNone(milvus.rpm_installed())


class MilvusPrerequisiteTests(unittest.TestCase):
    def server_request(self):
        value = request(component="server")
        return value, milvus.settings(value["parameters"])

    def patches(self):
        return [
            patch.object(milvus, "platform_identity", return_value=("rocky", "8")),
            patch.object(milvus.platform, "system", return_value="Linux"),
            patch.object(milvus.platform, "machine", return_value="x86_64"),
            patch.object(milvus.os.path, "isdir", return_value=True),
            patch.object(milvus.os.path, "isfile", return_value=True),
            patch.object(milvus, "_libstdcxx_version",
                         return_value="8.5.0-22.el8_10"),
            patch.object(milvus, "_meminfo_total_kib", return_value=16 * 1024 * 1024),
            patch.object(milvus.os, "cpu_count", return_value=8),
            patch.object(milvus, "_cpu_flags", return_value={"avx2"}),
            patch.object(milvus, "_free_bytes", return_value=100 * 1024 ** 3),
            patch.object(milvus, "sdk_python",
                         return_value=("/usr/bin/python3", "3.9")),
        ]

    def run_prerequisites(self, *extra):
        value, settings = self.server_request()
        with ExitStack() as stack:
            for item in self.patches():
                stack.enter_context(item)
            for item in extra:
                stack.enter_context(item)
            return milvus.prerequisites(value["parameters"], settings)

    def test_prerequisites_succeed(self):
        observed = self.run_prerequisites()
        self.assertEqual(observed["os"], "rocky-8")
        self.assertEqual(observed["memory_gib"], 16.0)
        self.assertEqual(observed["cpu_cores"], 8)
        self.assertEqual(observed["simd"], ["avx2"])
        self.assertEqual(observed["python"]["version"], "3.9")

    def test_prerequisite_failures(self):
        cases = [
            (patch.object(milvus, "platform_identity", return_value=("ubuntu", "22")),
             "supported only on Rocky Linux 8"),
            (patch.object(milvus.os.path, "isdir", return_value=False),
             "running systemd"),
            (patch.object(milvus, "_libstdcxx_version",
                          side_effect=ValueError("libstdc++ is old")),
             "libstdc++"),
            (patch.object(milvus, "_meminfo_total_kib", return_value=1024),
             "8 GiB of memory"),
            (patch.object(milvus.os, "cpu_count", return_value=2),
             "four CPU cores"),
            (patch.object(milvus, "_cpu_flags", return_value=set()),
             "SSE4.2 or AVX"),
            (patch.object(milvus, "_free_bytes", return_value=1024),
             "20 GiB of free disk"),
            (patch.object(milvus, "sdk_python",
                          side_effect=ValueError("Python 3.9 missing")),
             "Python 3.9"),
        ]
        for extra, message in cases:
            with self.subTest(message=message), self.assertRaises(ValueError) as error:
                self.run_prerequisites(extra)
            self.assertIn(message, str(error.exception))

    def test_libstdcxx_version_is_enforced(self):
        for version, accepted in (("8.5.0-22.el8_10", True),
                                  ("8.4.9-1.el8", False)):
            completed = SimpleNamespace(
                returncode=0, stdout=version + "\n", stderr="")
            with patch.object(milvus, "_run", return_value=completed):
                if accepted:
                    self.assertEqual(milvus._libstdcxx_version(), version)
                else:
                    with self.assertRaises(ValueError):
                        milvus._libstdcxx_version()


class MilvusSdkCheckTests(unittest.TestCase):
    def test_sdk_check_creates_searches_queries_and_cleans_up(self):
        request_value = {
            "execution_id": "12345678-1234-4234-8234-123456789abc",
            "root_user": "root", "root_password": "AcceptanceSecret2",
            "host": "milvus.test", "port": "19530",
        }
        state = {"dropped": False, "created": None}

        class FakeClient:
            def get_server_version(self):
                return "2.6.3"

            def create_collection(self, **kwargs):
                state["created"] = kwargs["collection_name"]

            def insert(self, collection_name, rows):
                return {"insert_count": len(rows)}

            def flush(self, collection_name):
                return None

            def search(self, collection_name, data, limit, output_fields, search_params):
                return [[{"id": 1, "distance": 0.0}]]

            def query(self, collection_name, filter, output_fields):
                return [{"id": 1}, {"id": 2}]

            def drop_collection(self, collection_name):
                state["dropped"] = True

        result = milvus_check.run_check(
            request_value, client_factory=lambda uri, token: FakeClient(),
            sdk_version="2.6.3")
        self.assertEqual(result["outcome"], "APPLIED")
        self.assertEqual(result["stage"], "verified")
        self.assertEqual(result["cleanup"], True)
        self.assertEqual(result["inserted"], 2)
        self.assertEqual(result["search_id"], 1)
        self.assertEqual(result["query_count"], 2)
        self.assertEqual(result["collection"], collection_for(request_value))
        self.assertEqual(state["created"], result["collection"])
        self.assertTrue(state["dropped"])
        self.assertNotIn("AcceptanceSecret2", json.dumps(result))

    def test_sdk_check_reports_authentication_failure_without_password(self):
        request_value = {
            "execution_id": "12345678-1234-4234-8234-123456789abc",
            "root_user": "root", "root_password": "AcceptanceSecret2",
            "host": "milvus.test", "port": "19530",
        }

        class FakeClient:
            def get_server_version(self):
                raise RuntimeError("provided password AcceptanceSecret2 is incorrect")

        result = milvus_check.run_check(
            request_value, client_factory=lambda uri, token: FakeClient(),
            sdk_version="2.6.3")
        self.assertEqual(result["outcome"], "UNRESOLVED")
        self.assertEqual(result["stage"], "authentication")
        self.assertEqual(result["cleanup"], True)
        self.assertNotIn("AcceptanceSecret2", json.dumps(result))

    def test_sdk_check_reports_connection_version_and_cleanup_failures(self):
        request_value = {
            "execution_id": "12345678-1234-4234-8234-123456789abc",
            "root_user": "root", "root_password": "AcceptanceSecret2",
            "host": "milvus.test", "port": "19530",
        }

        class ConnectionFailure:
            def get_server_version(self):
                raise RuntimeError("connection refused")

        result = milvus_check.run_check(
            request_value, client_factory=lambda uri, token: ConnectionFailure(),
            sdk_version="2.6.3")
        self.assertEqual(result["stage"], "client")
        self.assertEqual(result["outcome"], "UNRESOLVED")

        class WrongVersion:
            def get_server_version(self):
                return "2.6.2"

        result = milvus_check.run_check(
            request_value, client_factory=lambda uri, token: WrongVersion(),
            sdk_version="2.6.3")
        self.assertEqual(result["stage"], "version")
        self.assertEqual(result["outcome"], "UNRESOLVED")

        class CleanupFailure:
            def get_server_version(self):
                return "2.6.3"

            def create_collection(self, **kwargs):
                return None

            def insert(self, collection_name, rows):
                return {"insert_count": len(rows)}

            def flush(self, collection_name):
                return None

            def search(self, collection_name, data, limit, output_fields, search_params):
                return [[{"id": 1, "distance": 0.0}]]

            def query(self, collection_name, filter, output_fields):
                return [{"id": 1}, {"id": 2}]

            def drop_collection(self, collection_name):
                raise RuntimeError("cleanup failed")

        result = milvus_check.run_check(
            request_value, client_factory=lambda uri, token: CleanupFailure(),
            sdk_version="2.6.3")
        self.assertEqual(result["stage"], "cleanup")
        self.assertEqual(result["outcome"], "UNRESOLVED")
        self.assertFalse(result["cleanup"])

    def test_describe_redacts_secret(self):
        value = milvus.describe(ValueError("token AcceptanceSecret2 failed"),
                                "AcceptanceSecret2")
        self.assertNotIn("AcceptanceSecret2", json.dumps(value))
        self.assertIn("***", value["configuration_error"])


class MilvusMetadataTests(unittest.TestCase):
    def test_metadata_extension_and_os_dependencies(self):
        service = ROOT / "mpacks/milvus/extensions/MILVUS/1.0/services/MILVUS"
        metadata = ElementTree.parse(str(service / "metainfo.xml"))
        self.assertEqual(metadata.findtext("services/service/name"), "MILVUS")
        self.assertEqual(metadata.findtext("services/service/version"), "2.6.3")
        self.assertEqual(
            metadata.findtext("services/service/components/component/name"),
            "MILVUS_STANDALONE")
        self.assertEqual(metadata.findtext(
            "services/service/commandScript/script"), "scripts/service_check.py")
        extension = ElementTree.parse(str(service.parent.parent / "metainfo.xml"))
        self.assertEqual(extension.findtext(
            "prerequisites/min-stack-versions/stack/name"), "REDOOP")
        self.assertEqual(extension.findtext(
            "prerequisites/min-stack-versions/stack/version"), "9.2.0")
        self.assertEqual(extension.findtext("auto-link"), "false")
        packages = [item.findtext("name") for item in metadata.findall(
            "services/service/osSpecifics/osSpecific/packages/package")]
        self.assertIn("libstdc++", packages)
        self.assertIn("libquadmath", packages)
        self.assertIn("python3-pyyaml", packages)
        self.assertIn("python39", packages)
        self.assertIn("python39-pip", packages)
        access = json.loads((ROOT / "mpacks/milvus/mpack.json").read_text())
        self.assertEqual(access["name"], "milvus")
        self.assertEqual(access["version"], "1.0.0.5")
        self.assertEqual(access["artifacts"][0]["type"], "extension-definitions")

    def test_configuration_content_theme_and_quicklinks(self):
        service = ROOT / "mpacks/milvus/extensions/MILVUS/1.0/services/MILVUS"
        xmls = {path.stem: ElementTree.parse(str(path)).getroot()
                for path in (service / "configuration").glob("*.xml")}
        properties = {item.findtext("name"): item
                      for root in xmls.values() for item in root.findall("property")}
        self.assertEqual(properties["root_password"].findtext("property-type"), "PASSWORD")
        self.assertFalse(properties["root_password"].findtext("value"))
        self.assertFalse(properties["listen_address"].findtext("value"))
        self.assertEqual(properties["listen_address"].findtext(
            "value-attributes/empty-value-valid"), "true")
        content = properties["content"].findtext("value")
        self.assertNotIn("@@", content)
        self.assertIn("__MILVUS_ROOT_PASSWORD__", content)
        self.assertIn("authorizationEnabled: true", content)
        self.assertNotIn("defaultRootPassword: Milvus", content)
        for name in ("server_host", "grpc_port", "metrics_port", "embedded_etcd_port",
                     "listen_address", "data_directory", "root_password", "source_url"):
            self.assertIn(name, properties)
        theme = json.loads((service / "themes/theme.json").read_text())["configuration"]
        placed = {item["config"] for item in theme["placement"]["configs"]}
        self.assertEqual(placed, {"milvus-config/content"} |
                         {"milvus-env/" + name for name in properties
                          if name not in {"content"}})
        links = json.loads((service / "quicklinks/quicklinks.json").read_text())
        for link in links["configuration"]["links"]:
            self.assertEqual(link["component_name"], "MILVUS_STANDALONE")
            self.assertEqual(link["port"]["site"], "milvus-env")
            self.assertEqual(link["port"]["http_property"], "metrics_port")

    def test_source_runtime_and_shared_file_answers_are_pinned(self):
        source = json.loads((ROOT / "mpacks/milvus/source.json").read_text())
        self.assertEqual(source["service"], "MILVUS")
        self.assertEqual(source["component"], "MILVUS_STANDALONE")
        self.assertEqual(source["software_version"], milvus.VERSION)
        self.assertEqual(source["extension"], "MILVUS/1.0")
        self.assertEqual(source["source"]["url"], milvus.RPM_URL)
        self.assertEqual(source["source"]["sha256"], milvus.RPM_SHA256)
        self.assertEqual(source["source"]["size"], milvus.RPM_SIZE)
        self.assertEqual(source["source"]["binary_sha256"], milvus.BINARY_SHA256)
        self.assertEqual(source["sdk"]["version"], milvus.SDK_PACKAGES["pymilvus"])
        self.assertEqual(source["sdk"]["pip_version"], milvus.PIP_VERSION)
        expected = dict(milvus.SDK_PACKAGES)
        expected.pop("pymilvus")
        self.assertEqual(source["sdk"]["requirements"], expected)
        self.assertEqual(source["validation_status"], "IMPLEMENTED_PENDING_ACCEPTANCE")
        manifest = json.loads((ROOT / "mpacks/milvus/shared-files.json").read_text())
        self.assertEqual(manifest["schema_version"], 1)
        for item in manifest["files"]:
            self.assertEqual(
                hashlib.sha256((ROOT / item["source"]).read_bytes()).hexdigest(),
                item["digest"])

    def test_readme_and_acceptance_record_are_honest(self):
        readme = (ROOT / "mpacks/milvus/README.md").read_text(encoding="utf-8")
        self.assertIn("Standalone", readme)
        self.assertIn("Distributed", readme)
        self.assertIn("embedded etcd", readme)
        acceptance = (ROOT / "docs/milvus-acceptance.md").read_text(encoding="utf-8")
        self.assertIn("Live acceptance completed", acceptance)
        self.assertIn("1.0.0.4", acceptance)
        self.assertIn("1.0.0.5", acceptance)
        self.assertIn("12479", acceptance)
        for name in ("README.md", "README.zh-CN.md"):
            text = (ROOT / name).read_text(encoding="utf-8")
            self.assertIn("milvus", text)


if __name__ == "__main__":
    unittest.main()

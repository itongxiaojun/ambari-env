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
import io
import importlib.util
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "mpacks/juicefs/extensions/JUICEFS/1.0/services/JUICEFS/package/scripts"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))

runtime_spec = importlib.util.spec_from_file_location("juicefs_runtime_test", str(SCRIPTS / "runtime.py"))
juicefs = importlib.util.module_from_spec(runtime_spec)
runtime_spec.loader.exec_module(juicefs)
launcher_spec = importlib.util.spec_from_file_location("juicefs_launcher_test", str(SCRIPTS / "launcher.py"))
launcher = importlib.util.module_from_spec(launcher_spec)
launcher_spec.loader.exec_module(launcher)
probe_spec = importlib.util.spec_from_file_location("juicefs_probe_test", str(SCRIPTS / "probe.py"))
probe = importlib.util.module_from_spec(probe_spec)
probe_spec.loader.exec_module(probe)
import juicefs_archive  # noqa: E402
from native_config import ConfigurationError  # noqa: E402

EXECUTION = "12345678-1234-4234-8234-123456789abc"
ACCESS = "ACCESS-PRIVATE-123"
SECRET = "SECRET-PRIVATE-456"
META_PASSWORD = "META-PRIVATE-789"
UUID = "11111111-1111-4111-8111-111111111111"
FUSE_STATE = {
    "device": {"path": "/dev/fuse", "exists": True, "character": True,
               "mode": "0o666", "uid": 0, "gid": 0, "service_read_write": True},
    "filesystem": True,
    "fusermount3": {"path": "/usr/bin/fusermount3", "mode": "0o4755", "setuid_root": True},
    "systemd": True,
    "fuse_conf": {"path": "/etc/fuse.conf", "user_allow_other": True},
    "service_user": {"name": "juicefs", "uid": 1000, "gid": 1000},
}
UNIT_STATE = {"unit": "ambari-juicefs.service", "active_state": "active"}
MOUNT_ENTRY = {"mount_point": "/mnt/juicefs", "options": "rw,nosuid,nodev,relatime",
               "fstype": "fuse.juicefs", "source": "JuiceFS:testvol",
               "super_options": "rw,allow_other,default_permissions"}
STATUS = {"name": "testvol", "uuid": UUID, "storage": "minio",
          "bucket": "http://minio.test:9000/bucket",
          "sessions": [{"host": "node1", "mount_point": "/mnt/juicefs",
                        "version": "1.4.2", "process_id": 1234}]}
PROBE_RESULT = {"stage": "verified", "cleanup": True, "sha256": "a" * 64}


def request():
    return {"schema_version": 1, "definition_snapshot": "a" * 64,
            "execution_id": EXECUTION, "task_id": 5, "action": "check",
            "parameters": {
                "component": "check", "hostname": "node1.ambari-cluster.local",
                "client_hosts": "node1.ambari-cluster.local",
                "metadata_url": "redis://meta.test:6379/1",
                "metadata_password": META_PASSWORD, "volume_name": "testvol",
                "storage": "minio", "bucket": "http://minio.test:9000/bucket",
                "access_key": ACCESS, "secret_key": SECRET,
                "mount_point": "/mnt/juicefs", "cache_dir": "/var/lib/juicefs/cache",
                "hadoop_conf_dir": "/etc/hadoop/conf", "adopt_existing_volume": "false",
                "source_url": "",
                "native_configs": {"schema_version": 1, "types": {
                    "juicefs-options": {"content": "allow_other\n"}}}}}


def configured(**changes):
    value = request()
    value["parameters"].update(changes)
    return value


def client_request():
    value = request()
    value["parameters"]["component"] = "client"
    value["action"] = "configure"
    return value


def runtime_document(value):
    unused, document, unused_options = juicefs.runtime_configuration(value["parameters"])
    return document


def invoke_check(value, runtime_bytes=None, **overrides):
    document = runtime_document(value)
    defaults = {
        "require_target_platform": lambda: None,
        "built": lambda: {},
        "fuse_environment": lambda: FUSE_STATE,
        "require_fuse": lambda *args, **kwargs: None,
        "unit_state": lambda: UNIT_STATE,
        "mount_info": lambda *args, **kwargs: MOUNT_ENTRY,
        "_volume_status": lambda *args, **kwargs: STATUS,
        "validate_record": lambda *args, **kwargs: True,
        "_run_probe": lambda *args, **kwargs: PROBE_RESULT,
        "configuration_applied": lambda: True,
    }
    defaults.update(overrides)
    with tempfile.TemporaryDirectory() as temporary:
        runtime_file = Path(temporary) / "runtime.json"
        runtime_file.write_bytes(runtime_bytes if runtime_bytes is not None
                                 else juicefs.runtime_bytes(document))
        with ExitStack() as stack:
            stack.enter_context(patch.object(juicefs, "RUNTIME", runtime_file))
            for name, replacement in defaults.items():
                stack.enter_context(patch.object(juicefs, name, replacement))
            return juicefs.check_action(value)


class JuiceFSConfigurationTests(unittest.TestCase):
    def test_source_metadata_matches_runtime_constants(self):
        source = json.loads((ROOT / "mpacks/juicefs/source.json").read_text())
        self.assertEqual(juicefs.VERSION, source["software_version"])
        self.assertEqual(juicefs.BUILD_VERSION, source["build"]["binary_version"])
        self.assertEqual(juicefs.SOURCE_URL, source["source"]["url"])
        self.assertEqual(juicefs.SOURCE_SHA256, source["source"]["sha256"])
        self.assertEqual(juicefs.SOURCE_SHA512, source["source"]["sha512"])
        self.assertEqual(juicefs.BINARY_SHA256, source["build"]["binary_sha256"])
        self.assertEqual(juicefs.CHECKSUMS_SHA256, source["checksums"]["sha256"])
        self.assertEqual(juicefs.CHECKSUMS_URL, source["checksums"]["url"])

    def test_settings_reject_unsafe_or_incomplete_configuration(self):
        base = configured()["parameters"]
        changes = [
            {"metadata_url": ""},
            {"metadata_url": "redis://:TOPSECRET123@meta.test:6379/1"},
            {"metadata_url": "mysql://jfs:TOPSECRET123@(meta.test:3306)/juicefs"},
            {"metadata_url": "unknown://meta.test"},
            {"volume_name": "bad name"},
            {"storage": "archer"},
            {"bucket": "https://user:TOPSECRET123@minio.test/bucket"},
            {"bucket": "http://minio.test/bucket?secret=TOPSECRET123"},
            {"mount_point": "/tmp/juicefs"},
            {"cache_dir": "/tmp/cache"},
            {"metadata_url": "sqlite3:///var/lib/juicefs/meta/jfs.db",
             "metadata_password": "unused", "storage": "file",
             "bucket": "/var/lib/juicefs/bucket"},
            {"metadata_url": "sqlite3:///tmp/jfs.db", "storage": "file",
             "bucket": "/var/lib/juicefs/bucket"},
            {"metadata_url": "redis://meta.test:6379/1", "storage": "s3",
             "bucket": "https://bucket.example.test/data", "access_key": "only-access",
             "secret_key": ""},
            {"storage": "file", "bucket": "/var/lib/juicefs/bucket",
             "access_key": "unexpected", "secret_key": "unexpected"},
            {"adopt_existing_volume": "yes"},
            {"source_url": "http://example.test/juicefs.tar.gz"},
            {"metadata_url": "redis://meta.test:6379/1",
             "bucket": "http://minio.test:{{bucket}}"},
            {"hostname": "foreign.example.test"},
        ]
        for change in changes:
            with self.subTest(change=change):
                with self.assertRaises((ConfigurationError, ValueError)) as failure:
                    juicefs.settings(dict(base, **change))
                self.assertNotIn("TOPSECRET123", str(failure.exception))

    def test_local_metadata_and_file_storage_are_single_host_only(self):
        base = configured()["parameters"]
        multi = dict(base, hostname="node1.ambari-cluster.local",
                     client_hosts="node1.ambari-cluster.local,node2.ambari-cluster.local",
                     metadata_url="sqlite3:///var/lib/juicefs/meta/jfs.db",
                     metadata_password="", storage="file",
                     bucket="/var/lib/juicefs/bucket")
        with self.assertRaises(ConfigurationError):
            juicefs.settings(multi)
        shared = dict(multi, metadata_url="redis://meta.test:6379/1")
        with self.assertRaises(ConfigurationError):
            juicefs.settings(shared)
        local_host = dict(multi, metadata_url="redis://localhost:6379/1",
                          metadata_password="")
        with self.assertRaises(ConfigurationError):
            juicefs.settings(local_host)

    def test_mount_options_are_allowlisted_and_placeholder_safe(self):
        self.assertEqual(juicefs.parse_mount_options(juicefs.DEFAULT_OPTIONS), ["allow_other"])
        options = juicefs.parse_mount_options(
            "allow_other, default_permissions\nmax_read=131072 # allowed\nsync,allow_other\n")
        self.assertEqual(options, ["allow_other", "default_permissions", "max_read=131072", "sync"])
        for text in ("ro", "readonly", "allow_root", "fsname=foreign", "uid=0", "gid=0",
                     "umask=000", "password=TOPSECRET123", "secret-key=TOPSECRET123",
                     "max_read=1", "unknown", "{{mount_options}}", "${secret}"):
            with self.subTest(text=text), self.assertRaises(ConfigurationError):
                juicefs.parse_mount_options(text)

    def test_credentials_are_protected_from_argv_and_metadata(self):
        value = configured(storage="s3", bucket="https://bucket.example.test/data")
        selected, document, unused = juicefs.runtime_configuration(value["parameters"])
        self.assertEqual(selected["metadata_password"], META_PASSWORD)
        arguments = launcher.mount_arguments(document)
        self.assertNotIn(META_PASSWORD, arguments)
        self.assertNotIn(ACCESS, arguments)
        self.assertNotIn(SECRET, arguments)
        self.assertNotIn("--access-key", arguments)
        self.assertNotIn("--secret-key", arguments)
        self.assertFalse(any("ACCESS" in item or "SECRET" in item for item in arguments))
        environment = launcher.mount_environment(document)
        self.assertEqual(environment["META_PASSWORD"], META_PASSWORD)
        self.assertEqual(environment["AWS_ACCESS_KEY_ID"], ACCESS)
        self.assertEqual(environment["AWS_SECRET_ACCESS_KEY"], SECRET)
        self.assertNotIn("ACCESS_KEY", environment)
        self.assertNotIn("SECRET_KEY", environment)
        self.assertEqual(environment, juicefs.full_environment(document))

    def test_s3_and_minio_use_provider_environment(self):
        base = configured()["parameters"]
        s3, s3_document, unused = juicefs.runtime_configuration(
            dict(base, storage="s3", bucket="https://bucket.example.test/data"))
        minio, minio_document, unused = juicefs.runtime_configuration(base)
        self.assertEqual(juicefs.storage_environment(s3_document),
                         {"AWS_ACCESS_KEY_ID": ACCESS, "AWS_SECRET_ACCESS_KEY": SECRET})
        self.assertEqual(juicefs.storage_environment(minio_document),
                         {"MINIO_ACCESS_KEY": ACCESS, "MINIO_SECRET_KEY": SECRET})
        hdfs = dict(base, storage="hdfs", bucket="hdfs://namenode:8020/jfs",
                    access_key="hdfs", secret_key="", metadata_password="")
        hdfs_selected, hdfs_document, unused = juicefs.runtime_configuration(hdfs)
        self.assertEqual(hdfs_selected["bucket"], "hdfs://namenode:8020/jfs")
        self.assertEqual(juicefs.storage_environment(hdfs_document),
                         {"HADOOP_USER_NAME": "hdfs", "HADOOP_CONF_DIR": "/etc/hadoop/conf"})
        with self.assertRaises(ConfigurationError):
            juicefs.settings(dict(base, storage="hdfs", bucket="hdfs://namenode:8020/jfs",
                                  access_key="hdfs", secret_key="unexpected", metadata_password=""))

    def test_configuration_marker_detects_stale_or_missing_state(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            runtime_file = root / "runtime.json"
            marker = root / "started.json"
            data = b'{"schema_version":1}'
            digest = hashlib.sha256(data).hexdigest()
            runtime_file.write_bytes(data)
            with patch.object(juicefs, "RUNTIME", runtime_file), patch.object(juicefs, "MARKER", marker):
                self.assertFalse(juicefs.configuration_applied())
                self.assertIsNone(juicefs.marker_observation())
                marker.write_text(json.dumps({"schema_version": 1, "runtime_sha256": digest,
                                              "mount_point": "/mnt/juicefs",
                                              "volume_name": "testvol"}))
                self.assertTrue(juicefs.configuration_applied())
                self.assertEqual(juicefs.marker_observation()["mount_point"], "/mnt/juicefs")
                runtime_file.write_bytes(b'{"schema_version":1,"changed":true}')
                self.assertFalse(juicefs.configuration_applied())
                marker.write_text(json.dumps({"schema_version": 1, "runtime_sha256": "bad"}))
                self.assertFalse(juicefs.configuration_applied())
                marker.write_text(json.dumps({"schema_version": 1, "runtime_sha256": digest,
                                              "mount_point": "/etc"}))
                self.assertIsNone(juicefs.marker_observation())

    def test_launcher_marker_never_contains_runtime_credentials(self):
        value = configured()
        document = runtime_document(value)
        with tempfile.TemporaryDirectory() as temporary:
            marker = Path(temporary) / "started.json"
            with patch.object(launcher, "MARKER", marker):
                launcher.write_marker(juicefs.runtime_bytes(document), document)
            text = marker.read_text()
            self.assertNotIn(META_PASSWORD, text)
            self.assertNotIn(ACCESS, text)
            self.assertNotIn(SECRET, text)
            observed = json.loads(text)
            self.assertEqual(observed["mount_point"], "/mnt/juicefs")
            self.assertEqual(observed["volume_name"], "testvol")
            self.assertEqual(observed["runtime_sha256"],
                             hashlib.sha256(juicefs.runtime_bytes(document)).hexdigest())

    def test_describe_scrubs_secret_values_and_url_userinfo(self):
        original = set(juicefs.SECRET_VALUES)
        try:
            juicefs.SECRET_VALUES.clear()
            juicefs._remember("TOPSECRET123")
            observation = juicefs.describe(
                ValueError("connect redis://user:TOPSECRET123@meta.test failed TOPSECRET123"))
            self.assertNotIn("TOPSECRET123", json.dumps(observation))
            observation = juicefs.describe(juicefs.CheckFailure(
                {"stage": "x", "configuration_error": "leaked TOPSECRET123 value"}))
            self.assertNotIn("TOPSECRET123", json.dumps(observation))
        finally:
            juicefs.SECRET_VALUES.clear()
            juicefs.SECRET_VALUES.update(original)


class JuiceFSVolumeTests(unittest.TestCase):
    def test_volume_identity_and_owned_record(self):
        value = client_request()
        selected, document, unused = juicefs.runtime_configuration(value["parameters"])
        juicefs.check_volume_identity(STATUS, document)
        for status in (dict(STATUS, name="other"), dict(STATUS, storage="file"),
                       dict(STATUS, bucket="http://other.test/bucket")):
            with self.subTest(status=status), self.assertRaises(juicefs.CheckFailure):
                juicefs.check_volume_identity(status, document)
        with tempfile.TemporaryDirectory() as temporary:
            record_file = Path(temporary) / "volume.json"
            with patch.object(juicefs, "VOLUME_RECORD", record_file):
                self.assertIsNone(juicefs.volume_record())
                with self.assertRaises(juicefs.CheckFailure):
                    juicefs.validate_record(STATUS, document, False)
                self.assertFalse(juicefs.validate_record(STATUS, document, True))
                with patch.object(juicefs, "owned_file",
                                  side_effect=lambda path, content, *_: Path(path).write_text(content)):
                    juicefs.write_volume_record(document, STATUS)
                self.assertEqual(juicefs.volume_record()["uuid"], UUID)
                self.assertTrue(juicefs.validate_record(STATUS, document, False))
                with self.assertRaises(juicefs.CheckFailure):
                    juicefs.validate_record(dict(STATUS, uuid="22222222-2222-4222-8222-222222222222"),
                                            document, False)

    def test_shared_ownership_tag_is_validated_and_written(self):
        value = client_request()
        selected, document, unused = juicefs.runtime_configuration(value["parameters"])
        tagged = dict(STATUS, tag=juicefs.OWNER_TAG_KEY + "=" + UUID)
        with tempfile.TemporaryDirectory() as temporary:
            record_file = Path(temporary) / "volume.json"
            with patch.object(juicefs, "VOLUME_RECORD", record_file):
                self.assertFalse(juicefs.validate_record(tagged, document, False))
                with self.assertRaises(juicefs.CheckFailure):
                    juicefs.validate_record(
                        dict(tagged, tag=juicefs.OWNER_TAG_KEY + "=" + "22222222-2222-4222-8222-222222222222"),
                        document, False)
                with self.assertRaises(juicefs.CheckFailure):
                    juicefs.validate_record(STATUS, document, False)
        completed = SimpleNamespace(returncode=0, stdout="", stderr="")
        with patch.object(juicefs, "_binary_path", return_value="/opt/ambari-mpacks/juicefs/1.4.2/juicefs"), \
                patch.object(juicefs, "_run_as_juicefs", return_value=completed) as run:
            updated = juicefs.ensure_owner_tag(document, STATUS)
        self.assertEqual(juicefs._owner_tag_value(updated), UUID)
        arguments = run.call_args[0][0]
        self.assertEqual(arguments[1:3], ["config", "redis://meta.test:6379/1"])
        self.assertIn("--tag", arguments)
        self.assertIn(juicefs.OWNER_TAG_KEY + "=" + UUID, arguments)
        self.assertIn("--yes", arguments)

    def test_shared_ensure_volume_waits_for_concurrent_owner_and_claims_volume(self):
        value = client_request()
        selected, document, unused = juicefs.runtime_configuration(value["parameters"])
        tagged = dict(STATUS, tag=juicefs.OWNER_TAG_KEY + "=" + UUID)
        with patch.object(juicefs, "_volume_status", return_value=STATUS), \
                patch.object(juicefs, "volume_record", return_value=None), \
                patch.object(juicefs, "_wait_for_owner_tag", return_value=tagged) as wait, \
                patch.object(juicefs, "validate_record", return_value=False), \
                patch.object(juicefs, "ensure_owner_tag", return_value=tagged) as tag:
            status, formatted = juicefs.ensure_volume(
                document, False, selected["host"], shared=True)
        self.assertFalse(formatted)
        wait.assert_called_once_with(document, selected["host"])
        tag.assert_called_once_with(document, tagged)
        self.assertEqual(juicefs._owner_tag_value(status), UUID)

    def test_metadata_status_reads_ownership_tag(self):
        value = client_request()
        unused, document, unused_options = juicefs.runtime_configuration(value["parameters"])
        completed = SimpleNamespace(returncode=0, stdout=json.dumps({
            "Setting": {"Name": "testvol", "UUID": UUID, "Storage": "minio",
                        "Bucket": "http://minio.test:9000/bucket",
                        "Tiers": {"0": {"Tag": juicefs.OWNER_TAG_KEY + "=" + UUID}}},
            "Sessions": []}), stderr="")
        with patch.object(juicefs, "_binary_path", return_value="/opt/ambari-mpacks/juicefs/1.4.2/juicefs"), \
                patch.object(juicefs, "_run_as_juicefs", return_value=completed):
            status = juicefs._volume_status(document)
        self.assertEqual(juicefs._owner_tag_value(status), UUID)

    def test_metadata_status_runs_as_service_user(self):
        value = client_request()
        selected, document, unused = juicefs.runtime_configuration(value["parameters"])
        document = dict(document, metadata_url="sqlite3:///var/lib/juicefs/meta/jfs.db")
        completed = SimpleNamespace(returncode=1, stdout="",
                                    stderr="INFO: Meta address\nFATAL: database is not formatted\n")
        with patch.object(juicefs, "_binary_path",
                          return_value="/opt/ambari-mpacks/juicefs/1.4.2/juicefs"), \
                patch.object(juicefs, "_run_as_juicefs", return_value=completed) as run, \
                patch.object(juicefs, "_run") as root_run:
            self.assertIsNone(juicefs._volume_status(document, allow_absent=True))
        root_run.assert_not_called()
        arguments = run.call_args[0][0]
        self.assertEqual(arguments[1], "status")
        self.assertEqual(arguments[2], "sqlite3:///var/lib/juicefs/meta/jfs.db")

    def test_error_detail_prefers_fatal_line(self):
        self.assertEqual(juicefs._detail_line("INFO: Meta address\nERROR: boom\n"),
                         "ERROR: boom")
        self.assertEqual(juicefs._detail_line("INFO: only\n"), "INFO: only")
        self.assertEqual(juicefs._detail_line(""), "")

    def test_format_only_runs_for_absent_volume_and_never_force(self):
        value = client_request()
        selected, document, unused = juicefs.runtime_configuration(value["parameters"])
        completed = SimpleNamespace(returncode=0, stdout="", stderr="")
        statuses = [None, STATUS]
        with patch.object(juicefs, "_volume_status", side_effect=statuses), \
                patch.object(juicefs, "_binary_path", return_value="/opt/ambari-mpacks/juicefs/1.4.2/juicefs"), \
                patch.object(juicefs, "_run_as_juicefs", return_value=completed) as run, \
                patch.object(juicefs, "check_volume_identity"), \
                patch.object(juicefs, "validate_record") as validate:
            status, formatted = juicefs.ensure_volume(document, False, selected["host"])
        self.assertTrue(formatted)
        self.assertEqual(status["uuid"], UUID)
        arguments = run.call_args[0][0]
        self.assertEqual(arguments[1], "format")
        self.assertIn("--no-update", arguments)
        self.assertNotIn("--force", arguments)
        self.assertNotIn("--access-key", arguments)
        self.assertNotIn("--secret-key", arguments)
        self.assertEqual(arguments[2], document["metadata_url"])
        validate.assert_not_called()

    def test_existing_volume_is_not_reformatted(self):
        value = client_request()
        selected, document, unused = juicefs.runtime_configuration(value["parameters"])
        with patch.object(juicefs, "_volume_status", return_value=STATUS), \
                patch.object(juicefs, "_binary_path", return_value="/opt/ambari-mpacks/juicefs/1.4.2/juicefs"), \
                patch.object(juicefs, "_run_as_juicefs") as run, \
                patch.object(juicefs, "check_volume_identity"), \
                patch.object(juicefs, "validate_record") as validate:
            status, formatted = juicefs.ensure_volume(document, False, selected["host"])
        self.assertFalse(formatted)
        self.assertEqual(status["name"], "testvol")
        run.assert_not_called()
        validate.assert_called_once_with(STATUS, document, False)

    def test_format_failure_is_explicit_and_does_not_pretend_success(self):
        value = client_request()
        selected, document, unused = juicefs.runtime_configuration(value["parameters"])
        failed = SimpleNamespace(returncode=1, stdout="", stderr="format failed without details")
        with patch.object(juicefs, "_volume_status", side_effect=[None, None]), \
                patch.object(juicefs, "_binary_path", return_value="/opt/ambari-mpacks/juicefs/1.4.2/juicefs"), \
                patch.object(juicefs, "_run_as_juicefs", return_value=failed), \
                patch.object(juicefs, "check_volume_identity"), \
                patch.object(juicefs, "validate_record"):
            with self.assertRaises(juicefs.CheckFailure) as failure:
                juicefs.ensure_volume(document, False, selected["host"])
        self.assertEqual(failure.exception.observation["stage"], "format")

    def test_mount_table_identity_and_allow_other(self):
        self.assertTrue(juicefs.mount_is_ours(MOUNT_ENTRY, "/mnt/juicefs", "testvol"))
        self.assertFalse(juicefs.mount_is_ours(MOUNT_ENTRY, "/mnt/other", "testvol"))
        self.assertFalse(juicefs.mount_is_ours(dict(MOUNT_ENTRY, source="other"), "/mnt/juicefs", "testvol"))
        self.assertFalse(juicefs.mount_is_ours(dict(MOUNT_ENTRY, fstype="ext4"), "/mnt/juicefs", "testvol"))
        observation = juicefs.mount_observation(MOUNT_ENTRY, "/mnt/juicefs", "testvol")
        self.assertTrue(observation["allow_other"])
        self.assertTrue(observation["ours"])
        self.assertFalse(juicefs.mount_observation(
            dict(MOUNT_ENTRY, super_options="rw,default_permissions"),
            "/mnt/juicefs", "testvol")["allow_other"])

    def test_mount_point_conflict_is_refused(self):
        value = client_request()
        selected, document, unused = juicefs.runtime_configuration(value["parameters"])
        foreign = dict(MOUNT_ENTRY, source="other")
        with patch.object(juicefs, "mount_info", return_value=foreign):
            with self.assertRaises(juicefs.CheckFailure):
                juicefs.ensure_mount_point(document, selected["host"])
        with patch.object(juicefs, "mount_info", return_value=None), \
                patch.object(juicefs, "directory") as directory:
            self.assertTrue(juicefs.ensure_mount_point(
                document, selected["host"])["mounted"] is False)
            directory.assert_called_once()

    def test_unmount_uses_our_mount_only(self):
        value = client_request()
        unused, document, unused_options = juicefs.runtime_configuration(value["parameters"])
        completed = SimpleNamespace(returncode=0, stdout="", stderr="")
        with patch.object(juicefs, "BINARY", Path("/bin/true")), \
                patch.object(juicefs, "mount_info", side_effect=[MOUNT_ENTRY, None]), \
                patch.object(juicefs, "_run", return_value=completed) as run:
            self.assertTrue(juicefs._unmount_ours("/mnt/juicefs", "testvol"))
        self.assertEqual(run.call_args[0][0][1:], ["umount", "/mnt/juicefs"])
        with patch.object(juicefs, "BINARY", Path("/bin/true")), \
                patch.object(juicefs, "mount_info", return_value=dict(MOUNT_ENTRY, source="other")), \
                patch.object(juicefs, "_run") as run:
            self.assertFalse(juicefs._unmount_ours("/mnt/juicefs", "testvol"))
        run.assert_not_called()

    def test_fuse_environment_detection_and_allow_other_config(self):
        good = {
            "device": {"exists": True, "character": True, "service_read_write": True},
            "filesystem": True, "fusermount3": {"setuid_root": True},
            "systemd": True, "fuse_conf": {"user_allow_other": True}, "service_user": {"name": "juicefs"},
        }
        self.assertEqual(juicefs._fuse_problems(good), [])
        self.assertTrue(juicefs._fuse_problems({}))
        denied = copy.deepcopy(good)
        denied["fuse_conf"]["user_allow_other"] = False
        with self.assertRaises(juicefs.CheckFailure) as failure:
            juicefs.require_fuse(denied, True)
        self.assertIn("allow_other requires",
                      failure.exception.observation["configuration_error"])
        with tempfile.TemporaryDirectory() as temporary:
            conf = Path(temporary) / "fuse.conf"
            conf.write_text("# keep me\n# user_allow_other\n")
            with patch.object(juicefs, "FUSE_CONF", conf), \
                    patch.object(juicefs, "owned_file",
                                 side_effect=lambda path, content, *_: Path(path).write_text(content)):
                result = juicefs.ensure_fuse_conf(True)
                self.assertTrue(result["changed"])
                text = conf.read_text()
                self.assertIn("# keep me", text)
                self.assertIn("\nuser_allow_other\n", text)
                again = juicefs.ensure_fuse_conf(True)
                self.assertFalse(again["changed"])
                untouched = juicefs.ensure_fuse_conf(False)
                self.assertTrue(untouched["user_allow_other"])

    def test_archive_extraction_rejects_traversal_links_and_directories(self):
        def archive(entries):
            descriptor, name = tempfile.mkstemp(suffix=".tar.gz")
            os.close(descriptor)
            with tarfile.open(name, "w:gz") as output:
                for info, content in entries:
                    output.addfile(info, io.BytesIO(content) if content is not None else None)
            return name

        good = []
        for name, content, mode in (("juicefs", b"binary", 0o755), ("LICENSE", b"license", 0o644)):
            info = tarfile.TarInfo(name)
            info.size = len(content)
            info.mode = mode
            good.append((info, content))
        with tempfile.TemporaryDirectory() as temporary:
            source = archive(good)
            target = Path(temporary) / "target"
            self.assertEqual(juicefs_archive.extract(source, target, ("juicefs", "LICENSE")), 2)
            self.assertTrue((target / "juicefs").is_file())
            for label, info in (
                    ("traversal", tarfile.TarInfo("../evil")),
                    ("directory", tarfile.TarInfo("subdir")),
                    ("symlink", tarfile.TarInfo("link"))):
                if label == "directory":
                    info.type = tarfile.DIRTYPE
                    bad = archive([(info, None)])
                elif label == "symlink":
                    info.type = tarfile.SYMTYPE
                    info.linkname = "/etc/passwd"
                    bad = archive([(info, None)])
                else:
                    info.size = 1
                    bad = archive([(info, b"x")])
                with self.subTest(label=label), self.assertRaises(ValueError):
                    juicefs_archive.extract(bad, Path(temporary) / label,
                                            ("juicefs", "LICENSE"))

    def test_verified_install_is_idempotent_and_detects_tampering(self):
        def tarball(path):
            with tarfile.open(str(path), "w:gz") as output:
                for name, content, mode in (("juicefs", b"#!/bin/sh\nexit 0\n", 0o755),
                                            ("LICENSE", b"license", 0o644)):
                    info = tarfile.TarInfo(name)
                    info.size = len(content)
                    info.mode = mode
                    output.addfile(info, io.BytesIO(content))
            data = Path(path).read_bytes()
            return hashlib.sha256(data).hexdigest(), hashlib.sha512(data).hexdigest()

        def create(path, *args, **kwargs):
            Path(path).mkdir(parents=True, exist_ok=True, mode=kwargs.get("mode", 0o755))
            return Path(path)

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "root"
            cache = Path(temporary) / "cache"
            cache.mkdir()
            package = cache / "juicefs-1.4.2-linux-amd64.tar.gz"
            sha256, sha512 = tarball(package)
            binary = hashlib.sha256(b"#!/bin/sh\nexit 0\n").hexdigest()
            with patch.object(juicefs_archive, "ROOT", root), \
                    patch.object(juicefs_archive, "CACHE", cache), \
                    patch.object(juicefs_archive, "require_platform"), \
                    patch.object(juicefs_archive, "directory", side_effect=create):
                installed = juicefs_archive.install_archive(
                    "juicefs", "1.4.2", "https://example.test/juicefs.tar.gz",
                    sha256, sha512, ("juicefs", "LICENSE"), binary)
                again = juicefs_archive.install_archive(
                    "juicefs", "1.4.2", "https://example.test/juicefs.tar.gz",
                    sha256, sha512, ("juicefs", "LICENSE"), binary)
                self.assertEqual(installed["install"], again["install"])
                self.assertEqual((root / "juicefs/1.4.2/juicefs").read_bytes(),
                                 b"#!/bin/sh\nexit 0\n")
                (root / "juicefs/1.4.2/juicefs").write_bytes(b"tampered")
                with self.assertRaises(ValueError):
                    juicefs_archive.install_archive(
                        "juicefs", "1.4.2", "https://example.test/juicefs.tar.gz",
                        sha256, sha512, ("juicefs", "LICENSE"), binary)


class JuiceFSServiceCheckTests(unittest.TestCase):
    def test_successful_check_verifies_host_mount_metadata_sessions_and_cleanup(self):
        value = request()
        result = invoke_check(value)
        self.assertTrue(result["configuration_applied"])
        self.assertTrue(result["probe"]["cleanup"])
        self.assertEqual(result["host"], "node1.ambari-cluster.local")
        self.assertEqual(result["sessions"]["present_hosts"], ["node1"])
        observed = json.dumps(result)
        for secret in (META_PASSWORD, ACCESS, SECRET):
            self.assertNotIn(secret, observed)

    def test_check_rejects_saved_unapplied_configuration(self):
        value = request()
        with self.assertRaises(juicefs.CheckFailure) as failure:
            invoke_check(value, runtime_bytes=b'{"schema_version":1,"changed":true}')
        self.assertEqual(failure.exception.observation["stage"], "configuration")

    def test_check_requires_restart_when_marker_is_stale(self):
        with self.assertRaises(juicefs.CheckFailure) as failure:
            invoke_check(request(), configuration_applied=lambda: False)
        self.assertEqual(failure.exception.observation["stage"], "configuration")

    def test_check_rejects_inactive_unit_missing_mount_and_foreign_mount(self):
        with self.assertRaises(juicefs.CheckFailure) as failure:
            invoke_check(request(), unit_state=lambda: {"active_state": "inactive"})
        self.assertEqual(failure.exception.observation["stage"], "systemd")
        with self.assertRaises(juicefs.CheckFailure) as failure:
            invoke_check(request(), mount_info=lambda *args, **kwargs: None)
        self.assertEqual(failure.exception.observation["stage"], "mount")
        with self.assertRaises(juicefs.CheckFailure) as failure:
            invoke_check(request(), mount_info=lambda *args, **kwargs: dict(MOUNT_ENTRY, source="other"))
        self.assertEqual(failure.exception.observation["stage"], "mount")

    def test_check_detects_missing_allow_other_wrong_volume_record_and_sessions(self):
        with self.assertRaises(juicefs.CheckFailure) as failure:
            invoke_check(request(), mount_info=lambda *args, **kwargs: dict(
                MOUNT_ENTRY, super_options="rw,default_permissions"))
        self.assertEqual(failure.exception.observation["stage"], "mount")
        with self.assertRaises(juicefs.CheckFailure) as failure:
            invoke_check(request(), _volume_status=lambda *args, **kwargs: dict(STATUS, name="other"))
        self.assertEqual(failure.exception.observation["stage"], "volume")
        missing = juicefs.CheckFailure({"stage": "volume", "configuration_error": "record missing"})
        with self.assertRaises(juicefs.CheckFailure) as failure:
            invoke_check(request(), validate_record=Mock(side_effect=missing))
        self.assertEqual(failure.exception.observation["stage"], "volume")
        with self.assertRaises(juicefs.CheckFailure) as failure:
            invoke_check(request(), _volume_status=lambda *args, **kwargs: dict(STATUS, sessions=[]))
        self.assertEqual(failure.exception.observation["stage"], "sessions")

    def test_check_probe_failure_is_reported_without_credentials(self):
        failed = juicefs.CheckFailure({"stage": "probe", "cleanup": False,
                                       "configuration_error": "probe failed at stage cleanup"})
        with self.assertRaises(juicefs.CheckFailure) as failure:
            invoke_check(request(), _run_probe=Mock(side_effect=failed))
        self.assertEqual(failure.exception.observation["stage"], "probe")
        self.assertFalse(failure.exception.observation["cleanup"])
        observed = json.dumps(failure.exception.observation)
        for secret in (META_PASSWORD, ACCESS, SECRET):
            self.assertNotIn(secret, observed)

    def test_probe_writes_reads_verifies_and_cleans_its_own_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            mount = Path(temporary)
            completed = SimpleNamespace(returncode=0, stdout=json.dumps({
                "schema_version": 1, "execution_id": EXECUTION, "outcome": "APPLIED",
                "stage": "verified", "mount_point": str(mount),
                "directory": str(mount / ("ambari-mpack-juicefs-check-" + EXECUTION)),
                "file": str(mount / ("ambari-mpack-juicefs-check-" + EXECUTION) / "probe"),
                "sha256": hashlib.sha256(("ambari-mpack-juicefs:" + EXECUTION + "\n").encode()).hexdigest(),
                "cleanup": True}), stderr="")
            with patch.object(juicefs, "PROBE", Path(temporary) / "probe.py"), \
                    patch.object(juicefs, "_run_as_juicefs", return_value=completed):
                (Path(temporary) / "probe.py").write_text("")
                observed = juicefs._run_probe(
                    {"host": "node1.ambari-cluster.local"},
                    {"mount_point": str(mount)}, EXECUTION)
            self.assertTrue(observed["cleanup"])
            self.assertFalse((mount / ("ambari-mpack-juicefs-check-" + EXECUTION)).exists())
            # Exercise the real helper against a normal directory as well.
            process = subprocess.run(
                [sys.executable, str(SCRIPTS / "probe.py"), str(mount), EXECUTION],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                universal_newlines=True, check=False)
            self.assertEqual(process.returncode, 0, process.stderr)
            result = json.loads(process.stdout)
            self.assertEqual(result["outcome"], "APPLIED")
            self.assertTrue(result["cleanup"])
            self.assertFalse((mount / ("ambari-mpack-juicefs-check-" + EXECUTION)).exists())


class JuiceFSLifecycleTests(unittest.TestCase):
    def test_start_is_idempotent_for_active_applied_mount(self):
        value = client_request()
        document = runtime_document(value)
        marker = {"runtime_sha256": hashlib.sha256(juicefs.runtime_bytes(document)).hexdigest(),
                  "mount_point": "/mnt/juicefs", "volume_name": "testvol"}
        defaults = {
            "require_target_platform": lambda: None, "built": lambda: {},
            "ensure_fuse_conf": lambda *args, **kwargs: {"changed": False},
            "fuse_environment": lambda: FUSE_STATE,
            "require_fuse": lambda *args, **kwargs: None,
            "marker_observation": lambda: marker,
            "mount_info": lambda *args, **kwargs: MOUNT_ENTRY,
            "unit_state": lambda: UNIT_STATE,
            "configuration_applied": lambda: True,
            "_volume_status": lambda *args, **kwargs: STATUS,
            "validate_record": lambda *args, **kwargs: True,
            "ensure_volume": Mock(side_effect=AssertionError("volume must not be formatted or checked")),
            "_start_unit_or_failure": Mock(side_effect=AssertionError("unit must not restart")),
            "wait_ready": Mock(side_effect=AssertionError("unit must not wait")),
            "write_volume_record": Mock(),
            "ensure_mount_point": Mock(), "ensure_storage_paths": Mock(),
            "_cleanup_mount_targets": Mock(),
        }
        with tempfile.TemporaryDirectory() as temporary:
            runtime_file = Path(temporary) / "runtime.json"
            runtime_file.write_bytes(juicefs.runtime_bytes(document))
            with ExitStack() as stack:
                stack.enter_context(patch.object(juicefs, "RUNTIME", runtime_file))
                for name, replacement in defaults.items():
                    stack.enter_context(patch.object(juicefs, name, replacement))
                result = juicefs.start_action(value["parameters"])
        self.assertFalse(result["formatted"])
        self.assertTrue(result["configuration_applied"])
        self.assertNotIn(META_PASSWORD, json.dumps(result))

    def test_start_formats_absent_volume_and_cleans_after_start_failure(self):
        value = client_request()
        document = runtime_document(value)
        failure = juicefs.CheckFailure({"stage": "start", "configuration_error": "not ready"})
        defaults = {
            "require_target_platform": lambda: None, "built": lambda: {},
            "ensure_fuse_conf": lambda *args, **kwargs: {"changed": False},
            "fuse_environment": lambda: FUSE_STATE,
            "require_fuse": lambda *args, **kwargs: None,
            "marker_observation": lambda: None,
            "mount_info": lambda *args, **kwargs: None,
            "unit_state": lambda: {"active_state": "inactive"},
            "configuration_applied": lambda: False,
            "ensure_mount_point": Mock(), "ensure_storage_paths": Mock(),
            "_cleanup_mount_targets": Mock(),
            "ensure_volume": Mock(return_value=(STATUS, True)),
            "write_volume_record": Mock(),
            "_start_unit_or_failure": Mock(return_value=UNIT_STATE),
            "wait_ready": Mock(side_effect=failure),
        }
        with tempfile.TemporaryDirectory() as temporary:
            runtime_file = Path(temporary) / "runtime.json"
            runtime_file.write_bytes(juicefs.runtime_bytes(document))
            with ExitStack() as stack:
                stack.enter_context(patch.object(juicefs, "RUNTIME", runtime_file))
                for name, replacement in defaults.items():
                    stack.enter_context(patch.object(juicefs, name, replacement))
                cleanup = stack.enter_context(patch.object(juicefs, "_cleanup_after_failure"))
                with self.assertRaises(juicefs.CheckFailure):
                    juicefs.start_action(value["parameters"])
                cleanup.assert_called_once()
        defaults["ensure_volume"].assert_called_once()
        defaults["write_volume_record"].assert_called()

    def test_start_refuses_runtime_not_yet_configured(self):
        value = client_request()
        with tempfile.TemporaryDirectory() as temporary:
            runtime_file = Path(temporary) / "runtime.json"
            runtime_file.write_bytes(b'{"schema_version":1,"changed":true}')
            with patch.object(juicefs, "RUNTIME", runtime_file), \
                    patch.object(juicefs, "require_target_platform"), \
                    patch.object(juicefs, "built"):
                with self.assertRaises(juicefs.CheckFailure) as failure:
                    juicefs.start_action(value["parameters"])
        self.assertEqual(failure.exception.observation["stage"], "configuration")

    def test_stop_unmounts_owned_mount_and_leaves_foreign_mounts(self):
        value = client_request()
        unused, document, unused_options = juicefs.runtime_configuration(value["parameters"])
        with patch.object(juicefs, "read_runtime", return_value=document), \
                patch.object(juicefs, "marker_observation", return_value=None), \
                patch.object(juicefs, "settings", side_effect=ConfigurationError("unused")), \
                patch.object(juicefs, "stop_unit", return_value=UNIT_STATE), \
                patch.object(juicefs, "mount_info", return_value=MOUNT_ENTRY), \
                patch.object(juicefs, "_unmount_ours", return_value=True) as unmount:
            result = juicefs.stop_action({})
        self.assertEqual(result["unmounted"], ["/mnt/juicefs"])
        self.assertTrue(result["data_retained"])
        unmount.assert_called_once_with("/mnt/juicefs", "testvol")
        with patch.object(juicefs, "read_runtime", return_value=document), \
                patch.object(juicefs, "marker_observation", return_value=None), \
                patch.object(juicefs, "settings", side_effect=ConfigurationError("unused")), \
                patch.object(juicefs, "stop_unit", return_value=UNIT_STATE), \
                patch.object(juicefs, "mount_info", return_value=dict(MOUNT_ENTRY, source="other")), \
                patch.object(juicefs, "_unmount_ours") as unmount:
            result = juicefs.stop_action({})
        self.assertEqual(result["foreign_mounts"], ["/mnt/juicefs"])
        unmount.assert_not_called()

    def test_stop_continues_unmount_after_systemd_stop_failure(self):
        value = client_request()
        unused, document, unused_options = juicefs.runtime_configuration(value["parameters"])
        failure = juicefs.CheckFailure({"stage": "systemd",
                                        "configuration_error": "Systemd could not stop the JuiceFS unit"})
        with patch.object(juicefs, "read_runtime", return_value=document), \
                patch.object(juicefs, "marker_observation", return_value=None), \
                patch.object(juicefs, "settings", side_effect=ConfigurationError("unused")), \
                patch.object(juicefs, "stop_unit", side_effect=failure), \
                patch.object(juicefs, "mount_info", return_value=MOUNT_ENTRY), \
                patch.object(juicefs, "_unmount_ours", return_value=True) as unmount, \
                patch.object(juicefs, "unit_state", return_value={
                    "unit": "ambari-juicefs.service", "active_state": "failed"}):
            result = juicefs.stop_action({})
        self.assertTrue(result["systemd_stop_recovered"])
        self.assertEqual(result["unmounted"], ["/mnt/juicefs"])
        unmount.assert_called_once_with("/mnt/juicefs", "testvol")

    def test_stop_still_fails_when_unit_remains_active(self):
        failure = juicefs.CheckFailure({"stage": "systemd",
                                        "configuration_error": "Systemd could not stop the JuiceFS unit"})
        with patch.object(juicefs, "read_runtime", return_value=None), \
                patch.object(juicefs, "marker_observation", return_value=None), \
                patch.object(juicefs, "settings", side_effect=ConfigurationError("unused")), \
                patch.object(juicefs, "stop_unit", side_effect=failure), \
                patch.object(juicefs, "mount_info", return_value=None), \
                patch.object(juicefs, "unit_state", return_value=UNIT_STATE):
            with self.assertRaises(juicefs.CheckFailure):
                juicefs.stop_action({})

    def test_unmount_falls_back_to_lazy_for_stale_mount(self):
        completed = SimpleNamespace(returncode=0, stdout="", stderr="")
        with patch.object(juicefs, "BINARY", Path("/bin/sh")), \
                patch.object(juicefs, "mount_info",
                             side_effect=[MOUNT_ENTRY, MOUNT_ENTRY, None]), \
                patch.object(juicefs, "_run",
                             side_effect=[completed, completed]) as run:
            self.assertTrue(juicefs._unmount_ours("/mnt/juicefs", "testvol"))
        commands = [item[0][0] for item in run.call_args_list]
        self.assertEqual(commands[0][1:], ["umount", "/mnt/juicefs"])
        self.assertEqual(commands[1][1:], ["-l", "/mnt/juicefs"])

    def test_stop_unit_waits_for_systemd_timeout_to_settle(self):
        with patch.object(juicefs, "unit_state", side_effect=[
                    {"active_state": "active"}, {"active_state": "deactivating"},
                    {"active_state": "failed"}]), \
                patch.object(juicefs, "unit_observation",
                             side_effect=RuntimeError("job timeout")), \
                patch.object(juicefs.time, "sleep"), \
                patch.object(juicefs.time, "monotonic", side_effect=[0, 1, 2]):
            state = juicefs.stop_unit()
        self.assertEqual(state["active_state"], "failed")

    def test_status_uses_runtime_and_marker_around_saved_configuration(self):
        value = client_request()
        unused, document, unused_options = juicefs.runtime_configuration(value["parameters"])
        with patch.object(juicefs, "read_runtime", return_value=document), \
                patch.object(juicefs, "configuration_applied", return_value=True), \
                patch.object(juicefs, "unit_state", return_value=UNIT_STATE), \
                patch.object(juicefs, "mount_info", return_value=MOUNT_ENTRY), \
                patch.object(juicefs, "_volume_status", return_value=STATUS):
            result = juicefs.status_action({})
        self.assertTrue(result["configuration_applied"])
        self.assertTrue(result["metadata_checked"])
        marker = {"runtime_sha256": "a" * 64, "mount_point": "/mnt/juicefs",
                  "volume_name": "testvol"}
        with patch.object(juicefs, "read_runtime", return_value=document), \
                patch.object(juicefs, "configuration_applied", return_value=False), \
                patch.object(juicefs, "marker_observation", return_value=marker), \
                patch.object(juicefs, "unit_state", return_value=UNIT_STATE), \
                patch.object(juicefs, "mount_info", return_value=MOUNT_ENTRY), \
                patch.object(juicefs, "_volume_status") as status:
            result = juicefs.status_action({})
        self.assertFalse(result["configuration_applied"])
        self.assertFalse(result["metadata_checked"])
        status.assert_not_called()


class JuiceFSMetadataTests(unittest.TestCase):
    def test_package_definitions_configurations_release_and_shared_files(self):
        home = ROOT / "mpacks/juicefs"
        manifest = json.loads((home / "mpack.json").read_text())
        release = json.loads((ROOT / "release.json").read_text())["packs"]
        self.assertEqual(manifest["name"], "juicefs")
        self.assertEqual(manifest["version"], "1.0.0.5")
        self.assertEqual(release["juicefs"], {"path": "mpacks/juicefs", "version": "1.0.0.5"})
        source = json.loads((home / "source.json").read_text())
        self.assertEqual(source["validation_status"], "IMPLEMENTED_PENDING_ACCEPTANCE")
        self.assertEqual(source["schema_version"], 1)
        self.assertEqual(len(source["source"]["sha512"]), 128)
        extension = ElementTree.parse(str(
            home / "extensions/JUICEFS/1.0/metainfo.xml")).getroot()
        self.assertEqual(extension.findtext(
            "prerequisites/min-stack-versions/stack/name"), "REDOOP")
        self.assertEqual(extension.findtext(
            "prerequisites/min-stack-versions/stack/version"), "9.2.0")
        base = home / "extensions/JUICEFS/1.0/services/JUICEFS"
        metadata = ElementTree.parse(str(base / "metainfo.xml")).getroot()
        self.assertEqual(metadata.findtext("services/service/name"), "JUICEFS")
        self.assertEqual(metadata.findtext("services/service/version"), "1.4.2")
        component = metadata.find("services/service/components/component")
        self.assertEqual(component.findtext("category"), "SLAVE")
        self.assertEqual(component.findtext("name"), "JUICEFS_CLIENT")
        self.assertEqual(component.findtext("cardinality"), "1+")
        self.assertEqual(component.findtext("commandScript/script"), "scripts/client.py")
        self.assertEqual(metadata.findtext("services/service/commandScript/script"),
                         "scripts/service_check.py")
        self.assertEqual(metadata.findtext("services/service/themes/theme/fileName"), "theme.json")
        packages = {item.findtext("name") for item in metadata.findall(
            "services/service/osSpecifics/osSpecific/packages/package")}
        self.assertIn("fuse3", packages)
        declared = {item.text for item in metadata.findall(
            "services/service/configuration-dependencies/config-type")}
        types = {path.stem: ElementTree.parse(str(path)).getroot()
                 for path in (base / "configuration").glob("*.xml")}
        self.assertEqual(set(types), {"juicefs-env", "juicefs-options"})
        self.assertTrue(set(types) <= declared)
        properties = {item.findtext("name"): item for root in types.values()
                      for item in root.findall("property")}
        for name in ("metadata_password", "access_key", "secret_key"):
            self.assertEqual(properties[name].findtext("property-type"), "PASSWORD")
            self.assertFalse(properties[name].findtext("value"))
        options = types["juicefs-options"].find("property")
        self.assertIn("allow_other", options.findtext("value"))
        theme = json.loads((base / "themes/theme.json").read_text())["configuration"]
        placed = {item["config"] for item in theme["placement"]["configs"]}
        env_names = {item.findtext("name") for item in types["juicefs-env"].findall("property")}
        self.assertEqual(placed, {"juicefs-options/content"} |
                         {"juicefs-env/" + name for name in env_names})
        shared = json.loads((home / "shared-files.json").read_text())
        self.assertEqual(shared["schema_version"], 1)
        for item in shared["files"]:
            self.assertEqual(hashlib.sha256((ROOT / item["source"]).read_bytes()).hexdigest(),
                             item["digest"])
            self.assertTrue(item["target"].startswith(
                "extensions/JUICEFS/1.0/services/JUICEFS/package/scripts/"))


if __name__ == "__main__":
    unittest.main()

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
import http.server
import importlib.util
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "mpacks/trino/extensions/TRINO/1.0/services/TRINO/package/scripts"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))
PATH = SCRIPTS / "runtime.py"
spec = importlib.util.spec_from_file_location("trino_runtime_test", str(PATH))
trino = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trino)
import trino_archive  # noqa: E402
import verified_archive  # noqa: E402


class Response:
    status = 200

    def __init__(self, value):
        self.value = value

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, maximum):
        return json.dumps(self.value).encode()


class Opener:
    def __init__(self, values):
        self.values = iter(values)

    def open(self, request, timeout):
        return Response(next(self.values))


class TrinoMetadataTests(unittest.TestCase):
    def test_service_requires_at_least_one_worker(self):
        metadata = ElementTree.parse(
            ROOT / "mpacks/trino/extensions/TRINO/1.0/services/TRINO/metainfo.xml"
        )
        components = {
            item.findtext("name"): item.findtext("cardinality")
            for item in metadata.findall("services/service/components/component")
        }
        self.assertEqual(components, {"TRINO_COORDINATOR": "1", "TRINO_WORKER": "1+"})


class TrinoArchiveTests(unittest.TestCase):
    def test_source_declares_both_supported_linux_architectures(self):
        source = json.loads((ROOT / "mpacks/trino/source.json").read_text())
        self.assertEqual({item["architecture"] for item in source["platforms"]},
                         {"x86_64", "aarch64"})
        self.assertEqual(source["binary"]["size"], 851844304)
        self.assertEqual(source["binary"]["mirror_url"],
                         "http://192.168.100.103:8081/repository/raw/ambari-env/trino/483/trino-server-483.tar.gz")

    def test_required_launcher_matches_host_architecture(self):
        for machine, launcher in (("x86_64", "bin/linux-amd64/launcher"),
                                   ("amd64", "bin/linux-amd64/launcher"),
                                   ("aarch64", "bin/linux-arm64/launcher"),
                                   ("arm64", "bin/linux-arm64/launcher")):
            with self.subTest(machine=machine):
                required = trino_archive.required_files(machine)
                self.assertIn(launcher, required)
                self.assertIn("bin/launcher", required)
                self.assertIn("lib/io.trino_trino-main-483.jar", required)
        with self.assertRaises(ValueError):
            trino_archive.required_files("ppc64le")

    def test_platform_gate_accepts_linux_x86_64_and_restores_shared_guard(self):
        original = verified_archive.require_platform
        with patch.object(trino_archive.platform, "system", return_value="Linux"), \
                patch.object(trino_archive.platform, "machine", return_value="x86_64"), \
                patch.object(verified_archive, "install_archive", return_value="installed") as install:
            self.assertEqual(trino_archive.install_archive("trino", "1"), "installed")
            install.assert_called_once_with("trino", "1")
        self.assertIs(verified_archive.require_platform, original)
        for system, machine in (("Darwin", "x86_64"), ("Linux", "ppc64le")):
            with self.subTest(system=system, machine=machine), \
                    patch.object(trino_archive.platform, "system", return_value=system), \
                    patch.object(trino_archive.platform, "machine", return_value=machine), \
                    self.assertRaises(ValueError):
                trino_archive.install_archive("trino", "1")
        self.assertIs(verified_archive.require_platform, original)

    def test_download_accepts_http_mirror_verifies_digest_and_never_deletes_existing(self):
        payload = b"trino-archive"
        digest = hashlib.sha512(payload).hexdigest()

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *_):
                return

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = "http://127.0.0.1:%d/archive" % server.server_port
            with tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                target = root / "archive"
                self.assertEqual(trino_archive.download(url, target, digest, maximum=1000), len(payload))
                self.assertEqual(target.read_bytes(), payload)
                bad = root / "bad"
                with self.assertRaises(ValueError):
                    trino_archive.download(url, bad, "0" * 128, maximum=1000)
                self.assertFalse(bad.exists())
                existing = root / "existing"
                existing.write_bytes(b"keep")
                with self.assertRaises(FileExistsError):
                    trino_archive.download(url, existing, digest, maximum=1000)
                self.assertEqual(existing.read_bytes(), b"keep")
                with self.assertRaises(ValueError):
                    trino_archive.download("ftp://example.test/trino.tar.gz", root / "ftp", digest)
        finally:
            server.shutdown()
            server.server_close()

    def test_verify_install_checks_the_same_supported_platforms(self):
        with patch.object(trino_archive.platform, "system", return_value="Linux"), \
                patch.object(trino_archive.platform, "machine", return_value="aarch64"), \
                patch.object(verified_archive, "verify_install", return_value="verified") as verify:
            self.assertEqual(trino_archive.verify_install("a"), "verified")
            verify.assert_called_once_with("a")
        with patch.object(trino_archive.platform, "system", return_value="Darwin"), \
                self.assertRaises(ValueError):
            trino_archive.verify_install("a")


class TrinoTests(unittest.TestCase):
    def test_service_account_is_idempotent_and_never_root(self):
        account = SimpleNamespace(pw_uid=1234)
        group = SimpleNamespace(gr_gid=1234, gr_name="trino")
        with patch.object(trino.pwd, "getpwnam", return_value=account), \
                patch.object(trino.grp, "getgrnam", return_value=group), \
                patch.object(trino.subprocess, "run") as run:
            self.assertEqual(trino.ensure_account(), (1234, 1234))
            run.assert_not_called()
        with patch.object(trino.pwd, "getpwnam", side_effect=[KeyError, account]), \
                patch.object(trino.grp, "getgrnam", side_effect=[KeyError, group]), \
                patch.object(trino.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as run:
            self.assertEqual(trino.ensure_account(), (1234, 1234))
            self.assertEqual(run.call_count, 2)
        with patch.object(trino.pwd, "getpwnam", return_value=SimpleNamespace(pw_uid=0)), \
                patch.object(trino.grp, "getgrnam", return_value=group), \
                self.assertRaises(RuntimeError):
            trino.ensure_account()

    def test_multi_node_check_validates_every_worker(self):
        settings = ("check", "coordinator.test", ["worker-a.test", "worker-b.test"],
                    "worker-b.test", 8086, Path("/usr/lib/jvm/temurin-25"), "2G", "production")
        coordinator = {"nodeId": "coordinator-id", "state": "ACTIVE", "starting": False,
                       "coordinator": True, "environment": "production", "nodeVersion": {"version": "483"}}
        nodes = [coordinator, dict(coordinator, nodeId="worker-a-id", coordinator=False),
                 dict(coordinator, nodeId="worker-b-id", coordinator=False)]
        with patch.object(trino, "settings", return_value=settings), \
                patch.object(trino, "json_http", side_effect=nodes) as info, \
                patch.object(trino, "statement", return_value=("query-1", [[25]])):
            result = trino.check({})
        self.assertEqual(result["workers"], ["worker-a.test", "worker-b.test"])
        self.assertEqual(len(result["nodes"]), 3)
        self.assertEqual(info.call_count, 3)

    def test_readiness_waits_for_startup_but_rejects_foreign_versions(self):
        ready = {"nodeId": "node-1", "state": "ACTIVE", "starting": False,
                 "coordinator": True, "environment": "production", "nodeVersion": {"version": "483"}}
        with patch.object(trino, "json_http", side_effect=[dict(ready, starting=True), ready]), patch.object(trino.time, "sleep"):
            self.assertEqual(trino.ready_info("http://trino.test/v1/info", "production", True)["nodeId"], "node-1")
        with patch.object(trino, "json_http", return_value=dict(ready, nodeVersion={"version": "other"})), patch.object(
                trino.time, "sleep") as sleep, self.assertRaises(ValueError):
            trino.ready_info("http://trino.test/v1/info", "production", True)
        sleep.assert_not_called()

    def test_node_info_requires_exact_version_role_and_active_state(self):
        value = {"nodeId": "node-1", "state": "ACTIVE", "starting": False,
                 "coordinator": True, "environment": "production", "nodeVersion": {"version": "483"}}
        self.assertEqual(trino.validate_info(value, "483", "production", True)["nodeId"], "node-1")
        for key, bad in (("nodeId", ""), ("state", "INACTIVE"), ("starting", True),
                         ("coordinator", False), ("environment", "other"),
                         ("nodeVersion", {"version": "482"})):
            with self.subTest(key=key), self.assertRaises(ValueError):
                trino.validate_info(dict(value, **{key: bad}), "483", "production", True)

    def test_statement_follows_only_exact_query_lineage_and_origin(self):
        first = {"id": "query-1", "nextUri": "http://trino.test:8086/v1/statement/query-1/1",
                 "stats": {"state": "RUNNING"}}
        final = {"id": "query-1", "data": [[25]], "stats": {"state": "FINISHED"}}
        with patch.object(trino.urllib.request, "build_opener", return_value=Opener([first, final])):
            self.assertEqual(trino.statement("http://trino.test:8086", "SELECT 1"), ("query-1", [[25]]))
        for terminal in (dict(final, id="query-2"), dict(final, stats={"state": "FAILED"}),
                         dict(final, error={"message": "failed"})):
            with self.subTest(terminal=terminal), patch.object(
                    trino.urllib.request, "build_opener", return_value=Opener([first, terminal])), self.assertRaises(ValueError):
                trino.statement("http://trino.test:8086", "SELECT 1")
        foreign = dict(first, nextUri="http://foreign.test:8086/v1/statement/query-1/1")
        with patch.object(trino.urllib.request, "build_opener", return_value=Opener([foreign])), self.assertRaises(ValueError):
            trino.statement("http://trino.test:8086", "SELECT 1")

    def test_check_rejects_incorrect_query_result_and_duplicate_nodes(self):
        settings = ("check", "coordinator.test", ["worker.test"], "worker.test", 8086,
                    Path("/usr/lib/jvm/temurin-25"), "2G", "production")
        coordinator = {"nodeId": "coordinator-id", "state": "ACTIVE", "starting": False,
                       "coordinator": True, "environment": "production", "nodeVersion": {"version": "483"}}
        worker = dict(coordinator, nodeId="worker-id", coordinator=False)
        with patch.object(trino, "settings", return_value=settings), patch.object(
                trino, "json_http", side_effect=[coordinator, worker]), patch.object(
                trino, "statement", return_value=("query-1", [[25]])):
            self.assertEqual(trino.check({})["query_id"], "query-1")
        for rows in ([[True]], [[24]], [], [[25], [25]]):
            with self.subTest(rows=rows), patch.object(trino, "settings", return_value=settings), patch.object(
                    trino, "json_http", side_effect=[coordinator, worker]), patch.object(
                    trino, "statement", return_value=("query-1", rows)), self.assertRaises(ValueError):
                trino.check({})
        with patch.object(trino, "settings", return_value=settings), patch.object(
                trino, "json_http", side_effect=[coordinator, dict(worker, nodeId="coordinator-id")]), self.assertRaises(ValueError):
            trino.check({})


if __name__ == "__main__":
    unittest.main()

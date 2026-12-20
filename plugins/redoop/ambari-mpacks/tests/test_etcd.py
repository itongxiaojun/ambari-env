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
import socket
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "mpacks/etcd/extensions/ETCD/1.0/services/ETCD/package/scripts"
BASE = ROOT / "mpacks/etcd/extensions/ETCD/1.0/services/ETCD"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))

import etcd_config  # noqa: E402
import etcd_archive  # noqa: E402

runtime_spec = importlib.util.spec_from_file_location("etcd_runtime_test", str(SCRIPTS / "runtime.py"))
runtime = importlib.util.module_from_spec(runtime_spec)
runtime_spec.loader.exec_module(runtime)
launcher_spec = importlib.util.spec_from_file_location("etcd_launcher_test", str(SCRIPTS / "launcher.py"))
launcher = importlib.util.module_from_spec(launcher_spec)
launcher_spec.loader.exec_module(launcher)

NODE1 = "node1.ambari-cluster.local"
NODE2 = "node2.ambari-cluster.local"
NODE3 = "node3.ambari-cluster.local"
NODE_IPS = {
    NODE1: "192.168.100.11",
    NODE2: "192.168.100.12",
    NODE3: "192.168.100.13",
}
IP_TO_HOST = {ip: host for host, ip in NODE_IPS.items()}
EXECUTION_ID = "12345678-1234-4234-8234-123456789abc"


def fake_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    """Resolve only the test cluster mapping; never query real DNS."""
    if host in NODE_IPS:
        address = NODE_IPS[host]
    elif host in ("localhost", "127.0.0.1"):
        address = "127.0.0.1"
    else:
        raise socket.gaierror(socket.EAI_NONAME, "mock resolver")
    return [(
        socket.AF_INET,
        socket.SOCK_STREAM,
        socket.IPPROTO_TCP,
        "",
        (address, 0),
    )]


_ADDRESS_PATCH = None


def setUpModule():
    global _ADDRESS_PATCH
    _ADDRESS_PATCH = patch.object(
        etcd_config.socket, "getaddrinfo", side_effect=fake_getaddrinfo)
    _ADDRESS_PATCH.start()


def tearDownModule():
    _ADDRESS_PATCH.stop()


def default_content():
    root = ElementTree.parse(str(BASE / "configuration/etcd-conf.xml")).getroot()
    for prop in root.findall("property"):
        if prop.findtext("name") == "content":
            return prop.findtext("value") or ""
    raise AssertionError("etcd-conf default content is missing")


def params(hosts=(NODE1,), content=None, **overrides):
    hosts = tuple(sorted(hosts))
    if content is None:
        content = default_content()
    values = {
        "component": "server",
        "hostname": hosts[0],
        "etcd_hosts": ",".join(hosts),
        "etcd_user": "etcd",
        "data_dir": "/var/lib/etcd",
        "client_port": "2379",
        "peer_port": "2380",
        "cluster_token": "",
        "source_url": "",
        "conf_content": "",
        "native_configs": {"schema_version": 1, "types": {
            "etcd-conf": {"content": content}}},
    }
    values.update(overrides)
    return values


def request(action, parameters):
    return {
        "schema_version": 1,
        "definition_snapshot": "a" * 64,
        "execution_id": EXECUTION_ID,
        "task_id": 5,
        "action": action,
        "parameters": parameters,
    }


def members_for(hosts, client_port=2379, peer_port=2380):
    return [
        {
            "id": index + 1,
            "name": host,
            "peer_urls": ["http://%s:%d" % (NODE_IPS[host], peer_port)],
            "client_urls": ["http://%s:%d" % (NODE_IPS[host], client_port)],
            "is_learner": False,
        }
        for index, host in enumerate(sorted(hosts))
    ]


def markers_for(parameters, stale=(), missing=()):
    values = etcd_config.settings(parameters)
    prefix = etcd_config.marker_prefix(values["cluster_token"])
    result = {}
    for host in values["hosts"]:
        if host in missing:
            continue
        digest = etcd_config.configuration_sha256(parameters, host)
        if host in stale:
            digest = "0" * 64
        result[prefix + host] = json.dumps({
            "schema_version": 1,
            "service": "ETCD",
            "host": host,
            "name": host,
            "config_sha256": digest,
            "software_version": "3.5.18",
        }, sort_keys=True)
    return result


def host_from_endpoint(endpoint):
    host = endpoint.split("://", 1)[1].rsplit(":", 1)[0]
    return IP_TO_HOST.get(host, host)


def execute_check(parameters, health=None, statuses=None, member_list=None,
                  markers=None, probe=None):
    hosts = sorted(parameters["etcd_hosts"].split(","))
    if health is None:
        health = {host: True for host in hosts}
    if statuses is None:
        statuses = {
            host: {"version": "3.5.18", "leader": 1} for host in hosts
        }
    if member_list is None:
        member_list = members_for(hosts)
    if markers is None:
        markers = markers_for(parameters)
    if probe is None:
        probe = {"key": "/ambari-mpack/etcd/checks/probe",
                 "verified": True, "cleanup": True}

    def health_side_effect(etcdctl, endpoint):
        return bool(health.get(host_from_endpoint(endpoint), False))

    def status_side_effect(etcdctl, endpoint):
        return statuses.get(host_from_endpoint(endpoint))

    with patch.object(runtime, "installed",
                      return_value={"version": "3.5.18", "binaries": {}}), \
            patch.object(runtime, "endpoint_health", side_effect=health_side_effect), \
            patch.object(runtime, "endpoint_status", side_effect=status_side_effect), \
            patch.object(runtime, "members_of", return_value=member_list), \
            patch.object(runtime, "_get_prefix", return_value=markers), \
            patch.object(runtime, "_read_write_probe", return_value=probe), \
            patch.object(runtime, "MARKER_WAIT_SECONDS", 0):
        return runtime.execute(request("check", parameters))


class FakeResponse(object):
    def __init__(self, data, url="https://example.test/etcd.tar.gz"):
        self.data = data
        self.url = url
        self.index = 0

    def __enter__(self):
        return self

    def __exit__(self, *unused):
        return False

    def geturl(self):
        return self.url

    def read(self, size=-1):
        if size is None or size < 0:
            size = len(self.data) - self.index
        block = self.data[self.index:self.index + size]
        self.index += len(block)
        return block


def make_archive(required):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for index, name in enumerate(required):
            data = ("etcd-test-" + name).encode("utf-8")
            information = tarfile.TarInfo("etcd-v3.5.18-linux-amd64/" + name)
            information.size = len(data)
            information.mode = 0o755
            archive.addfile(information, io.BytesIO(data))
    return buffer.getvalue()


class EtcdConfigurationTests(unittest.TestCase):
    def test_single_member_configuration_and_managed_values(self):
        value = params()
        text = etcd_config.render_configuration(value, NODE1, "new")
        document = etcd_config.parse_content(text)
        node_ip = NODE_IPS[NODE1]
        self.assertEqual(document["name"], NODE1)
        self.assertEqual(document["data-dir"], "/var/lib/etcd")
        self.assertEqual(document["listen-peer-urls"], "http://%s:2380" % node_ip)
        self.assertEqual(document["listen-client-urls"],
                         "http://%s:2379,http://127.0.0.1:2379" % node_ip)
        self.assertEqual(document["initial-advertise-peer-urls"], "http://%s:2380" % node_ip)
        self.assertEqual(document["advertise-client-urls"], "http://%s:2379" % node_ip)
        self.assertEqual(document["initial-cluster"],
                         "%s=http://%s:2380" % (NODE1, node_ip))
        self.assertEqual(document["initial-cluster-state"], "new")
        self.assertTrue(document["initial-cluster-token"].startswith("ambari-etcd-"))
        self.assertNotIn("{{", text)
        self.assertEqual(etcd_config.listen_client_urls("localhost", 2379),
                         "http://127.0.0.1:2379")
        self.assertEqual(etcd_config.listen_client_urls("127.0.0.1", 2379),
                         "http://127.0.0.1:2379")

    def test_member_address_resolution_is_ipv4_only_and_deterministic(self):
        self.assertEqual(etcd_config.address(" 10.0.0.5 "), "10.0.0.5")
        self.assertEqual(etcd_config.address(NODE1), NODE_IPS[NODE1])
        duplicate = [(
            socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "",
            (NODE_IPS[NODE1], 0),
        )] * 2
        with patch.object(etcd_config.socket, "getaddrinfo", return_value=duplicate):
            self.assertEqual(etcd_config.address(NODE1), NODE_IPS[NODE1])
        multiple = [(
            socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "",
            (address, 0),
        ) for address in ("10.0.0.7", "10.0.0.8")]
        for resolved in (multiple, []):
            with self.subTest(resolved=resolved), \
                    patch.object(etcd_config.socket, "getaddrinfo",
                                 return_value=resolved):
                with self.assertRaises(etcd_config.ConfigurationError):
                    etcd_config.address("multi.example.test")
        with patch.object(etcd_config.socket, "getaddrinfo",
                          side_effect=socket.gaierror(
                              socket.EAI_NONAME, "missing")):
            with self.assertRaises(etcd_config.ConfigurationError):
                etcd_config.address("missing.example.test")
        for host in ("", "   ", None, 123):
            with self.subTest(host=host), \
                    self.assertRaises(etcd_config.ConfigurationError):
                etcd_config.address(host)

    def test_three_member_identity_listeners_and_initial_cluster(self):
        hosts = (NODE1, NODE2, NODE3)
        value = params(hosts=hosts)
        expected_cluster = ",".join(
            "%s=http://%s:2380" % (host, NODE_IPS[host]) for host in hosts
        )
        digests = set()
        names = set()
        for host in hosts:
            text = etcd_config.render_configuration(value, host, "existing")
            document = etcd_config.parse_content(text)
            self.assertEqual(document["name"], host)
            self.assertEqual(document["initial-cluster"], expected_cluster)
            self.assertEqual(document["listen-client-urls"],
                             "http://%s:2379,http://127.0.0.1:2379" % NODE_IPS[host])
            names.add(document["name"])
            digests.add(etcd_config.configuration_sha256(value, host))
        self.assertEqual(names, set(hosts))
        self.assertEqual(len(digests), 3)

    def test_topology_rejects_even_duplicate_and_unsupported_member_counts(self):
        for value in ("", "node1,node2", "node1,node1", "a,b,c,d", "a,b,c,d,e"):
            with self.subTest(value=value), self.assertRaises(etcd_config.ConfigurationError):
                etcd_config.settings({"etcd_hosts": value}, include_content=False)
        with self.assertRaises(etcd_config.ConfigurationError):
            etcd_config.settings({"etcd_hosts": "not a host"}, include_content=False)
        self.assertEqual(etcd_config.host_list("%s,%s,%s" % (NODE3, NODE1, NODE2)),
                         [NODE1, NODE2, NODE3])

    def test_invalid_content_and_unsupported_settings_are_rejected(self):
        base = default_content()
        cases = {
            "empty": "",
            "not a mapping": "- one\n- two\n",
            "duplicate key": base + "\nname: duplicate\n",
            "unknown placeholder": base.replace("{{initial_cluster}}", "{{bogus}}"),
            "hardcoded member name": base.replace(
                "name: '{{member_name}}'", "name: 'default'"),
            "discovery": base + "\ndiscovery: http://discovery.example.test:2379\n",
            "force new cluster": base + "\nforce-new-cluster: true\n",
            "proxy mode": base + "\nproxy: on\n",
            "client tls": base + "\nclient-transport-security:\n  cert-file: /etc/etcd/cert\n",
            "peer tls": base + "\npeer-transport-security:\n  auto-tls: true\n",
            "wal dir": base.replace("wal-dir: ''", "wal-dir: /var/lib/etcd-wal"),
            "bad numeric": base.replace("snapshot-count: 10000", "snapshot-count: many"),
            "zero heartbeat": base.replace("heartbeat-interval: 100", "heartbeat-interval: 0"),
            "flow style with missing managed keys": "{log-level: info}\n",
        }
        for name, content in cases.items():
            with self.subTest(case=name), self.assertRaises(etcd_config.ConfigurationError):
                etcd_config.render_configuration(params(content=content), NODE1, "new")

    def test_managed_keys_are_restored_when_a_block_document_omits_them(self):
        content = "# minimal custom settings\nlog-level: info\n"
        text = etcd_config.render_configuration(params(content=content), NODE1, "new")
        document = etcd_config.parse_content(text)
        self.assertEqual(document["log-level"], "info")
        self.assertEqual(document["name"], NODE1)
        self.assertEqual(document["initial-cluster"],
                         "%s=http://%s:2380" % (NODE1, NODE_IPS[NODE1]))

    def test_legacy_conf_content_is_accepted_and_conflicts_fail(self):
        legacy_only = params(
            native_configs={"schema_version": 1, "types": {}},
            conf_content=default_content(),
        )
        self.assertEqual(
            etcd_config.parse_content(
                etcd_config.render_configuration(legacy_only, NODE1, "new")
            )["name"],
            NODE1,
        )
        both_same = params(conf_content=default_content())
        etcd_config.render_configuration(both_same, NODE1, "new")
        both_different = params(conf_content="log-level: debug\n")
        with self.assertRaises(etcd_config.ConfigurationError):
            etcd_config.render_configuration(both_different, NODE1, "new")
        both_empty = params(
            native_configs={"schema_version": 1, "types": {}},
            conf_content="",
        )
        with self.assertRaises(etcd_config.ConfigurationError):
            etcd_config.settings(both_empty)

    def test_digest_covers_content_topology_ports_and_user(self):
        value = params()
        digest = etcd_config.configuration_sha256(value, NODE1)
        changed_content = params(content=default_content().replace(
            "log-level: info", "log-level: debug"))
        changed_port = params(client_port="3379")
        changed_user = params(etcd_user="etcd-alt")
        changed_topology = params(hosts=(NODE1, NODE2, NODE3))
        for other in (changed_content, changed_port, changed_user, changed_topology):
            self.assertNotEqual(etcd_config.configuration_sha256(other, NODE1), digest)
        new_text = etcd_config.render_configuration(value, NODE1, "new")
        existing_text = etcd_config.render_configuration(value, NODE1, "existing")
        self.assertNotEqual(new_text, existing_text)
        parsed_new = etcd_config.parse_content(new_text)
        parsed_existing = etcd_config.parse_content(existing_text)
        self.assertEqual(parsed_new["initial-cluster-state"], "new")
        self.assertEqual(parsed_existing["initial-cluster-state"], "existing")

    def test_data_directory_state_ownership_and_conflicts(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data = root / "etcd-data"
            etcd_config.ensure_owned_data_directory(
                str(data), "etcd", os.getuid(), os.getgid())
            self.assertEqual(etcd_config.state_for_data_dir(str(data)), "new")
            self.assertTrue((data / ".ambari-etcd-owned").is_file())
            self.assertEqual(data.stat().st_mode & 0o777, 0o700)
            (data / "member" / "wal").mkdir(parents=True)
            (data / "member" / "wal" / "0000000000000000-0000000000000000.wal").write_text("x")
            self.assertEqual(etcd_config.state_for_data_dir(str(data)), "existing")
            etcd_config.ensure_owned_data_directory(
                str(data), "etcd", os.getuid(), os.getgid())
            marker = json.loads((data / ".ambari-etcd-owned").read_text())
            marker["etcd_user"] = "previous-user"
            (data / ".ambari-etcd-owned").write_text(json.dumps(marker))
            etcd_config.ensure_owned_data_directory(
                str(data), "etcd", os.getuid(), os.getgid())
            self.assertEqual(
                json.loads((data / ".ambari-etcd-owned").read_text())["etcd_user"],
                "etcd",
            )
            foreign = root / "foreign"
            foreign.mkdir()
            (foreign / "unrelated").write_text("x")
            with self.assertRaises(etcd_config.ConfigurationError):
                etcd_config.ensure_owned_data_directory(
                    str(foreign), "etcd", os.getuid(), os.getgid())
            symlink = root / "symlink"
            symlink.symlink_to(data)
            with self.assertRaises(etcd_config.ConfigurationError):
                etcd_config.ensure_owned_data_directory(
                    str(symlink), "etcd", os.getuid(), os.getgid())

    def test_port_conflict_and_unmanaged_etcd_detection(self):
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        try:
            port = listener.getsockname()[1]
            self.assertIn(port, etcd_config.listening_ports())
            self.assertEqual(etcd_config.port_conflicts([port]), [port])
        finally:
            listener.close()
        with tempfile.TemporaryDirectory() as temporary:
            binary = Path(temporary) / "etcd"
            binary.write_text("x")
            with patch.object(etcd_config, "UNMANAGED_BINARIES", (str(binary),)), \
                    patch.object(etcd_config, "UNMANAGED_UNITS", ()), \
                    patch.object(etcd_config, "UNMANAGED_CONFIGS", ()), \
                    patch.object(etcd_config.shutil, "which", return_value=None):
                self.assertEqual(etcd_config.unmanaged_etcd_paths(), [str(binary)])
            with patch.object(etcd_config, "UNMANAGED_BINARIES", ()), \
                    patch.object(etcd_config, "UNMANAGED_UNITS", ()), \
                    patch.object(etcd_config, "UNMANAGED_CONFIGS", ()), \
                    patch.object(etcd_config.shutil, "which", return_value=None):
                self.assertEqual(etcd_config.unmanaged_etcd_paths(), [])
        with patch.object(etcd_config, "unmanaged_etcd_paths", return_value=["/usr/bin/etcd"]):
            with self.assertRaises(etcd_config.ConfigurationError):
                runtime.unmanaged_etcd()


class EtcdArchiveTests(unittest.TestCase):
    def test_download_verifies_sha256_and_sha512(self):
        data = b"etcd-archive-test-bytes"
        sha256 = hashlib.sha256(data).hexdigest()
        sha512 = hashlib.sha512(data).hexdigest()
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "etcd.tar.gz"
            with patch.object(etcd_archive, "_open_url",
                              return_value=FakeResponse(data)):
                size = etcd_archive.download_verified(
                    "https://example.test/etcd-v3.5.18-linux-amd64.tar.gz",
                    target, sha256, sha512)
            self.assertEqual(size, len(data))
            self.assertEqual(target.read_bytes(), data)
            wrong = Path(temporary) / "wrong.tar.gz"
            with patch.object(etcd_archive, "_open_url",
                              return_value=FakeResponse(data)):
                with self.assertRaises(ValueError):
                    etcd_archive.download_verified(
                        "https://example.test/etcd-v3.5.18-linux-amd64.tar.gz",
                        wrong, "0" * 64, sha512)
            self.assertFalse(wrong.exists())
            with self.assertRaises(ValueError):
                etcd_archive.download_verified(
                    "https://example.test/etcd.tar.gz?token=value", target, sha256, sha512)

    def test_archive_install_is_verified_idempotent_and_detects_tampering(self):
        required = ["etcd", "etcdctl", "etcdutl", "README.md"]
        archive = make_archive(required)
        sha256 = hashlib.sha256(archive).hexdigest()
        sha512 = hashlib.sha512(archive).hexdigest()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch.object(etcd_archive, "ROOT", root / "opt"), \
                    patch.object(etcd_archive, "CACHE", root / "cache"), \
                    patch.object(etcd_archive.platform, "system", return_value="Linux"), \
                    patch.object(etcd_archive.platform, "machine", return_value="x86_64"), \
                    patch.object(etcd_archive, "_open_url",
                                 return_value=FakeResponse(archive)):
                first = etcd_archive.install_archive(
                    "etcd", "3.5.18", "https://example.test/etcd.tar.gz",
                    sha256, sha512, "etcd-v3.5.18-linux-amd64", required)
                second = etcd_archive.install_archive(
                    "etcd", "3.5.18", "https://example.test/etcd.tar.gz",
                    sha256, sha512, "etcd-v3.5.18-linux-amd64", required)
                self.assertEqual(first["verified_files"], 4)
                self.assertEqual(second, first)
                home = root / "opt" / "etcd" / "3.5.18"
                self.assertTrue((home / "etcd").is_file())
                self.assertTrue((home / ".ambari-receipt.json").is_file())
                (home / "etcd").write_text("tampered")
                with self.assertRaises(ValueError):
                    etcd_archive.verify_installed(
                        "etcd", "3.5.18", sha256, sha512, required)
                with patch.object(etcd_archive.platform, "machine", return_value="aarch64"):
                    with self.assertRaises(ValueError):
                        etcd_archive.install_archive(
                            "etcd", "3.5.18", "https://example.test/etcd.tar.gz",
                            sha256, sha512, "etcd-v3.5.18-linux-amd64", required)


class EtcdLauncherAndMarkerTests(unittest.TestCase):
    def test_launcher_marker_contains_only_digests(self):
        values = etcd_config.settings(params())
        digest = etcd_config.configuration_sha256(params(), NODE1)
        config = runtime.runtime_document(values, NODE1, digest, "new")
        self.assertEqual(set(config), launcher.ALLOWED)
        self.assertEqual(launcher.validate_runtime(config), config)
        with self.assertRaises(ValueError):
            launcher.validate_runtime(dict(config, extra="value"))
        missing = dict(config)
        missing.pop("binary")
        with self.assertRaises(ValueError):
            launcher.validate_runtime(missing)
        with tempfile.TemporaryDirectory() as temporary:
            marker = Path(temporary) / "started.json"
            data = json.dumps(config).encode("utf-8")
            with patch.object(launcher, "MARKER", marker):
                launcher.write_marker(data, config)
            observed = json.loads(marker.read_text())
            self.assertEqual(observed["config_sha256"], digest)
            self.assertEqual(observed["runtime_sha256"],
                             hashlib.sha256(data).hexdigest())
            self.assertNotIn("root", observed)
            self.assertNotIn("password", json.dumps(observed))
            self.assertEqual(
                json.loads(launcher.marker_value(config))["config_sha256"], digest)
        with patch.object(launcher.subprocess, "run",
                          return_value=SimpleNamespace(returncode=0)) as ran:
            self.assertTrue(launcher.write_applied_marker(config, timeout=1))
        command = ran.call_args[0][0]
        self.assertIn("put", command)
        self.assertIn(config["marker_prefix"] + NODE1, command)
        self.assertTrue(command[0].endswith("etcdctl"))

    def test_saved_marker_detects_unapplied_runtime(self):
        digest = "a" * 64
        runtime_data = json.dumps(
            {"config_sha256": digest, "host": NODE1, "name": NODE1}
        ).encode("utf-8")
        marker_value = {
            "schema_version": 1, "host": NODE1, "name": NODE1,
            "config_sha256": digest,
            "runtime_sha256": hashlib.sha256(runtime_data).hexdigest(),
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            runtime_file = root / "runtime.json"
            marker_file = root / "started.json"
            runtime_file.write_bytes(runtime_data)
            marker_file.write_text(json.dumps(marker_value))
            with patch.object(runtime, "RUNTIME", runtime_file), \
                    patch.object(runtime, "MARKER", marker_file):
                self.assertTrue(runtime.configuration_applied())
                marker_file.write_text(json.dumps(dict(marker_value,
                                                       config_sha256="b" * 64)))
                self.assertFalse(runtime.configuration_applied())
                marker_file.write_text(json.dumps(marker_value))
                runtime_file.write_bytes(runtime_data + b" ")
                self.assertFalse(runtime.configuration_applied())

    def test_unit_text_contains_expected_systemd_settings(self):
        text = runtime.unit_text("etcd", "/var/lib/etcd")
        for expected in ("User=etcd", "Group=etcd", "Type=simple", "ExecStart=",
                         "Restart=no", "KillMode=control-group", "LimitNOFILE=65536",
                         "[Install]", "WantedBy=multi-user.target"):
            self.assertIn(expected, text)
        self.assertNotIn("{{", text)


class EtcdLifecycleTests(unittest.TestCase):
    def test_start_is_idempotent_for_active_applied_service(self):
        value = params()
        with patch.object(runtime, "installed", return_value={}), \
                patch.object(runtime, "runtime_matches", return_value=True), \
                patch.object(runtime, "configuration_applied", return_value=True), \
                patch.object(runtime, "unit_observation",
                             return_value={"active_state": "active"}) as unit, \
                patch.object(runtime, "wait_for_listeners", return_value=None):
            observed = runtime.start(value)
        self.assertFalse(observed["restarted"])
        self.assertTrue(observed["configuration_applied"])
        unit.assert_called_once_with(runtime.UNIT, None)

    def test_start_restarts_active_service_for_stale_configuration(self):
        value = params()
        unit_states = [
            {"active_state": "active"},
            {"active_state": "inactive"},
            {"active_state": "active"},
        ]
        with patch.object(runtime, "installed", return_value={}), \
                patch.object(runtime, "runtime_matches", return_value=True), \
                patch.object(runtime, "configuration_applied",
                             side_effect=[False, True]), \
                patch.object(runtime, "unit_observation", side_effect=unit_states) as unit, \
                patch.object(runtime, "wait_ports_free", return_value=None) as ports, \
                patch.object(runtime, "wait_for_listeners", return_value=None):
            observed = runtime.start(value)
        self.assertTrue(observed["restarted"])
        ports.assert_called_once()
        unit.assert_any_call(runtime.UNIT, "stop")
        unit.assert_any_call(runtime.UNIT, "start")

    def test_start_inactive_service_and_port_conflict_failure(self):
        value = params()
        with patch.object(runtime, "installed", return_value={}), \
                patch.object(runtime, "runtime_matches", return_value=True), \
                patch.object(runtime, "configuration_applied", return_value=True), \
                patch.object(runtime, "unit_observation",
                             side_effect=[{"active_state": "inactive"},
                                          {"active_state": "active"}]), \
                patch.object(runtime, "wait_ports_free", return_value=None), \
                patch.object(runtime, "wait_for_listeners", return_value=None):
            observed = runtime.start(value)
        self.assertTrue(observed["restarted"])
        with patch.object(runtime, "installed", return_value={}), \
                patch.object(runtime, "runtime_matches", return_value=True), \
                patch.object(runtime, "configuration_applied", return_value=True), \
                patch.object(runtime, "unit_observation",
                             return_value={"active_state": "inactive"}), \
                patch.object(runtime, "wait_ports_free",
                             side_effect=runtime.CheckFailure({
                                 "stage": "port_conflict",
                                 "configuration_error": "port busy",
                             })):
            with self.assertRaises(runtime.CheckFailure) as failure:
                runtime.start(value)
        self.assertEqual(failure.exception.observation["stage"], "port_conflict")

    def test_stop_preserves_data_and_status_reports_inactive(self):
        value = params()
        with tempfile.TemporaryDirectory() as temporary:
            data = Path(temporary) / "data"
            data.mkdir()
            (data / "member").write_text("data")
            with patch.object(runtime, "unit_observation",
                              return_value={"active_state": "inactive"}):
                observed = runtime.stop(value)
            self.assertFalse(observed["data_removed"])
            self.assertTrue((data / "member").is_file())
        with patch.object(runtime, "unit_observation",
                          return_value={"active_state": "inactive"}):
            with self.assertRaises(RuntimeError):
                runtime.status(value)
        with patch.object(runtime, "unit_observation",
                          return_value={"active_state": "active"}), \
                patch.object(runtime, "configuration_applied", return_value=True):
            self.assertTrue(runtime.status(value)["configuration_applied"])

    def test_install_calls_verified_archive_and_writes_receipt(self):
        value = params()
        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "unmanaged_etcd"), \
                patch.object(runtime, "ensure_account",
                             return_value=(os.getuid(), os.getgid())), \
                patch.object(runtime, "ensure_conf_directory"), \
                patch.object(etcd_config, "ensure_owned_data_directory"), \
                patch.object(runtime, "unit_active", return_value=True), \
                patch.object(runtime.etcd_archive, "install_archive",
                             return_value={"verified_files": 4}) as archive, \
                patch.object(runtime, "write_install_receipt") as receipt, \
                patch.object(runtime, "installed",
                             return_value={"version": "3.5.18", "binaries": {}}):
            observed = runtime.install(value)
        self.assertEqual(observed["software"]["version"], "3.5.18")
        archive.assert_called_once()
        arguments = archive.call_args[0]
        self.assertEqual(arguments[0], "etcd")
        self.assertEqual(arguments[1], "3.5.18")
        self.assertEqual(arguments[3], etcd_config.ARCHIVE_SHA256)
        self.assertEqual(arguments[4], etcd_config.ARCHIVE_SHA512)
        receipt.assert_called_once()

    def test_port_conflict_helper_and_version_action(self):
        with patch.object(runtime.etcd_config, "port_conflicts", return_value=[2379]):
            with self.assertRaises(runtime.CheckFailure) as failure:
                runtime.assert_ports_free([2379], NODE1)
        self.assertEqual(failure.exception.observation["stage"], "port_conflict")
        self.assertEqual(failure.exception.observation["ports"], [2379])
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in ("etcd", "etcdctl", "etcdutl"):
                (root / name).write_text("x")
            outputs = [
                SimpleNamespace(returncode=0, stdout="etcd Version: 3.5.18\nGit SHA: x\n"),
                SimpleNamespace(returncode=0, stdout="etcdctl version: 3.5.18\nAPI version: 3.5\n"),
                SimpleNamespace(returncode=0, stdout="etcdutl version: 3.5.18\nAPI version: 3.5\n"),
            ]
            with patch.object(runtime, "HOME", root), \
                    patch.object(runtime.subprocess, "run", side_effect=outputs):
                versions = runtime.installed_versions()
            self.assertEqual(versions, {"etcd": "3.5.18", "etcdctl": "3.5.18",
                                        "etcdutl": "3.5.18"})
            with patch.object(runtime, "HOME", root), \
                    patch.object(runtime.subprocess, "run",
                                 return_value=SimpleNamespace(
                                     returncode=0,
                                     stdout="etcd Version: 3.4.0\n")):
                with self.assertRaises(ValueError):
                    runtime.installed_versions()
        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "installed",
                             return_value={"version": "3.5.18", "binaries": {}}):
            observed = runtime.execute(request("version", params()))
        self.assertEqual(observed["software"]["version"], "3.5.18")


class EtcdServiceCheckTests(unittest.TestCase):
    def test_service_check_succeeds_for_one_and_three_members(self):
        for hosts in ((NODE1,), (NODE1, NODE2, NODE3)):
            with self.subTest(hosts=hosts):
                value = params(hosts=hosts, component="check")
                observed = execute_check(value)
                check = observed["check"]
                self.assertEqual(check["service"], "ETCD")
                self.assertEqual(check["version"], "3.5.18")
                self.assertTrue(check["quorum"]["available"])
                self.assertEqual(check["quorum"]["healthy"], len(hosts))
                self.assertEqual(len(check["members"]), len(hosts))
                self.assertTrue(check["configuration"]["markers_verified"])
                self.assertTrue(check["read_write"]["cleanup"])

    def test_service_check_reports_degraded_member_with_quorum(self):
        hosts = (NODE1, NODE2, NODE3)
        value = params(hosts=hosts, component="check")
        health = {NODE1: True, NODE2: True, NODE3: False}
        statuses = {NODE1: {"version": "3.5.18", "leader": 1},
                    NODE2: {"version": "3.5.18", "leader": 1},
                    NODE3: None}
        with self.assertRaises(runtime.CheckFailure) as failure:
            execute_check(value, health=health, statuses=statuses)
        observed = failure.exception.observation
        self.assertEqual(observed["stage"], "member_health")
        self.assertTrue(observed["quorum"]["available"])
        self.assertEqual(observed["degraded_hosts"], [NODE3])

    def test_service_check_reports_missing_member_and_no_quorum(self):
        hosts = (NODE1, NODE2, NODE3)
        value = params(hosts=hosts, component="check")
        with self.assertRaises(runtime.CheckFailure) as failure:
            execute_check(value, member_list=members_for((NODE1, NODE2)))
        self.assertEqual(failure.exception.observation["stage"], "membership")
        health = {NODE1: True, NODE2: False, NODE3: False}
        statuses = {NODE1: {"version": "3.5.18", "leader": 1},
                    NODE2: None, NODE3: None}
        with self.assertRaises(runtime.CheckFailure) as failure:
            execute_check(value, health=health, statuses=statuses)
        self.assertEqual(failure.exception.observation["stage"], "quorum")
        self.assertFalse(failure.exception.observation["quorum"]["available"])

    def test_service_check_reports_version_and_leader_failures(self):
        hosts = (NODE1, NODE2, NODE3)
        value = params(hosts=hosts, component="check")
        statuses = {
            NODE1: {"version": "3.5.18", "leader": 1},
            NODE2: {"version": "3.5.17", "leader": 1},
            NODE3: {"version": "3.5.18", "leader": 1},
        }
        with self.assertRaises(runtime.CheckFailure) as failure:
            execute_check(value, statuses=statuses)
        self.assertEqual(failure.exception.observation["stage"], "version")
        self.assertEqual(failure.exception.observation["version_mismatch_hosts"], [NODE2])
        statuses = {
            host: {"version": "3.5.18", "leader": 0} for host in hosts
        }
        with self.assertRaises(runtime.CheckFailure) as failure:
            execute_check(value, statuses=statuses)
        self.assertEqual(failure.exception.observation["stage"], "quorum")

    def test_service_check_detects_saved_but_unapplied_configuration(self):
        hosts = (NODE1, NODE2, NODE3)
        value = params(hosts=hosts, component="check")
        markers = markers_for(value, stale=(NODE2,))
        with self.assertRaises(runtime.CheckFailure) as failure:
            execute_check(value, markers=markers)
        observed = failure.exception.observation
        self.assertEqual(observed["stage"], "configuration")
        self.assertEqual(observed["stale_hosts"], [NODE2])
        self.assertNotIn("log-level", json.dumps(observed))
        markers = markers_for(value, missing=(NODE3,))
        with self.assertRaises(runtime.CheckFailure) as failure:
            execute_check(value, markers=markers)
        self.assertEqual(failure.exception.observation["stage"], "configuration")
        self.assertEqual(failure.exception.observation["missing_hosts"], [NODE3])

    def test_read_write_probe_verifies_and_cleans_only_its_key(self):
        state = {}

        def run(etcdctl, endpoint, *arguments, **unused):
            if arguments[0] == "put":
                state[arguments[1]] = arguments[2]
                return 0, "", ""
            if arguments[0] == "get":
                key = arguments[1]
                return 0, state.get(key, ""), ""
            if arguments[0] == "del":
                state.pop(arguments[1], None)
                return 0, "", ""
            return 1, "", ""

        with patch.object(runtime, "run_etcdctl", side_effect=run):
            observed = runtime._read_write_probe(
                "etcdctl", "http://%s:2379" % NODE1, EXECUTION_ID)
        self.assertTrue(observed["cleanup"])
        self.assertEqual(state, {})

        def failing_delete(etcdctl, endpoint, *arguments, **unused):
            if arguments[0] == "put":
                state[arguments[1]] = arguments[2]
                return 0, "", ""
            if arguments[0] == "get":
                return 0, state.get(arguments[1], ""), ""
            if arguments[0] == "del":
                return 1, "", "failed"
            return 1, "", ""

        with patch.object(runtime, "run_etcdctl", side_effect=failing_delete):
            with self.assertRaises(runtime.CheckFailure) as failure:
                runtime._read_write_probe(
                    "etcdctl", "http://%s:2379" % NODE1, EXECUTION_ID)
        self.assertEqual(failure.exception.observation["stage"], "cleanup")
        self.assertFalse(failure.exception.observation["cleanup"])

    def test_service_check_rejects_unknown_response_shapes(self):
        hosts = (NODE1, NODE2, NODE3)
        value = params(hosts=hosts, component="check")
        with self.assertRaises(runtime.CheckFailure) as failure:
            execute_check(value, statuses={host: None for host in hosts})
        self.assertEqual(failure.exception.observation["stage"], "status")
        members = members_for(hosts)
        members[0]["is_learner"] = True
        with self.assertRaises(runtime.CheckFailure) as failure:
            execute_check(value, member_list=members)
        self.assertEqual(failure.exception.observation["stage"], "membership")


class EtcdMetadataTests(unittest.TestCase):
    def test_source_constants_match_metadata(self):
        source = json.loads((ROOT / "mpacks/etcd/source.json").read_text())
        self.assertEqual(source["software_version"], etcd_config.VERSION)
        self.assertEqual(source["tag"], etcd_config.TAG)
        self.assertEqual(source["source_commit"], etcd_config.COMMIT)
        self.assertEqual(source["source"]["url"], etcd_config.SOURCE_URL)
        self.assertEqual(source["source"]["sha256"], etcd_config.ARCHIVE_SHA256)
        self.assertEqual(source["source"]["sha512"], etcd_config.ARCHIVE_SHA512)
        self.assertEqual(source["source"]["size_bytes"], etcd_config.ARCHIVE_SIZE)
        self.assertEqual(source["source"]["archive_prefix"], etcd_config.ARCHIVE_PREFIX)
        self.assertEqual(source["source"]["required_files"], etcd_config.REQUIRED)
        self.assertEqual(source["binaries"], etcd_config.BINARIES)
        mpack = json.loads((ROOT / "mpacks/etcd/mpack.json").read_text())
        self.assertEqual(mpack["name"], "etcd")
        self.assertEqual(mpack["version"], "1.0.0.2")
        release = json.loads((ROOT / "release.json").read_text())
        self.assertEqual(release["packs"]["etcd"],
                         {"path": "mpacks/etcd", "version": "1.0.0.2"})

    def test_shared_files_match_repository_sources(self):
        manifest = json.loads((ROOT / "mpacks/etcd/shared-files.json").read_text())
        self.assertEqual(manifest["schema_version"], 1)
        for item in manifest["files"]:
            self.assertEqual(
                hashlib.sha256((ROOT / item["source"]).read_bytes()).hexdigest(),
                item["digest"])

    def test_service_metadata_theme_and_quicklinks(self):
        metadata = ElementTree.parse(str(BASE / "metainfo.xml"))
        self.assertEqual(metadata.findtext("services/service/name"), "ETCD")
        self.assertEqual(metadata.findtext("services/service/version"), "3.5.18")
        self.assertEqual(
            metadata.findtext("services/service/components/component/name"), "ETCD")
        self.assertEqual(
            metadata.findtext("services/service/components/component/cardinality"), "1+")
        self.assertEqual(
            metadata.findtext("services/service/configuration-dependencies/config-type"),
            "etcd-env")
        self.assertEqual(
            metadata.findall("services/service/configuration-dependencies/config-type")[1].text,
            "etcd-conf")
        extension = ElementTree.parse(str(BASE.parent.parent / "metainfo.xml"))
        self.assertEqual(
            extension.findtext("prerequisites/min-stack-versions/stack/name"), "REDOOP")
        self.assertEqual(
            extension.findtext("prerequisites/min-stack-versions/stack/version"), "9.2.0")
        packages = {
            item.findtext("name")
            for item in metadata.findall(
                "services/service/osSpecifics/osSpecific/packages/package")
        }
        self.assertIn("python3-pyyaml", packages)
        self.assertIn("python3-dbus", packages)
        types = {
            path.stem: ElementTree.parse(str(path)).getroot()
            for path in (BASE / "configuration").glob("*.xml")
        }
        properties = {
            item.findtext("name"): item
            for root in types.values() for item in root.findall("property")
        }
        self.assertFalse(properties["source_url"].findtext("value") or "")
        self.assertEqual(properties["conf_content"].findtext("property-type"), None)
        self.assertEqual(
            types["etcd-conf"].find("property/value-attributes/type").text, "content")
        theme = json.loads((BASE / "themes/theme.json").read_text())["configuration"]
        placed = {item["config"] for item in theme["placement"]["configs"]}
        expected = {"etcd-conf/content"} | {
            "etcd-env/" + name for name in properties
            if name not in {"content", "conf_content"}
        }
        self.assertEqual(placed, expected)
        links = json.loads(
            (BASE / "quicklinks/quicklinks.json").read_text())["configuration"]["links"]
        for link in links:
            self.assertEqual(link["component_name"], "ETCD")
            self.assertEqual(link["port"]["site"], "etcd-env")
            self.assertIn(link["port"]["http_property"], properties)


if __name__ == "__main__":
    unittest.main()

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

import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
SERVICE = ROOT / "mpacks/nebula/extensions/NEBULA/1.0/services/NEBULA"
SCRIPTS = SERVICE / "package/scripts"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))

import nebula_archive  # noqa: E402
import nebula_config as cfg  # noqa: E402
import nebula_console  # noqa: E402
import runtime  # noqa: E402
import verified_archive  # noqa: E402
from native_config import ConfigurationError  # noqa: E402

PASSWORD = "Test-Passw0rd!"
ALTERNATE_PASSWORD = "Other-Passw0rd9"
EXECUTION_ID = "12345678-1234-4234-8234-123456789abc"


def native_types():
    values = {}
    for path in sorted((SERVICE / "configuration").glob("*.xml")):
        if path.stem == "nebula-env":
            continue
        values[path.stem] = {"content": ElementTree.parse(str(path)).findtext("property/value")}
    return values


def parameters(component="metad", hostname="node1", metad="node1", storaged="node2",
               graphd="node3", **overrides):
    value = {
        "component": component,
        "hostname": hostname,
        "metad_hosts": metad,
        "storaged_hosts": storaged,
        "graphd_hosts": graphd,
        "root_password": PASSWORD,
        "source_url": "",
        "console_url": "",
        "native_configs": {"schema_version": 1, "types": native_types()},
    }
    for name, default in cfg.DEFAULT_PORTS.items():
        value[name] = str(default)
    value.update(overrides)
    return value


def table(role, hosts, port, label, status="ONLINE", version="3.8.0"):
    lines = [
        "| Host | Port | Status | Role | Git Info Sha | Version |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for host in hosts:
        lines.append('| "%s" | %s | "%s" | "%s" | "7458486" | "%s" |' %
                     (host, port, status, label, version))
    return "\n".join(lines) + "\n"


def leader_table(host, port):
    return ('| Meta Leader | secs from last heart beat |\n'
            '| --- | --- |\n'
            '| "%s:%s" | 1 |\n' % (host, port))


class NebulaMetadataTests(unittest.TestCase):
    def test_metadata_release_sources_and_components_are_pinned(self):
        release = json.loads((ROOT / "release.json").read_text())["packs"]["nebula"]
        manifest = json.loads((ROOT / "mpacks/nebula/mpack.json").read_text())
        source = json.loads((ROOT / "mpacks/nebula/source.json").read_text())
        self.assertEqual(release, {"path": "mpacks/nebula", "version": "1.0.0.3"})
        self.assertEqual(manifest["name"], "nebula")
        self.assertEqual(manifest["version"], "1.0.0.3")
        self.assertEqual(manifest["dependencies"], [])
        self.assertEqual(source["software_version"], "3.8.0")
        self.assertEqual(source["software_license"], "Apache-2.0")
        self.assertEqual(source["service_definition_version"], "1.0")
        self.assertEqual(source["extension"], "NEBULA/1.0")
        self.assertEqual(source["validation_status"], "IMPLEMENTED_PENDING_ACCEPTANCE")
        self.assertEqual(source["platforms"], [{"os": "rocky", "major": 8, "architecture": "x86_64"}])
        self.assertEqual(source["target_stack"], "REDOOP/9.2.0")
        self.assertEqual(source["source"]["sha256"], cfg.TAR_SHA256)
        self.assertEqual(source["source"]["sha512"], cfg.TAR_SHA512)
        self.assertEqual(source["rpm_reference"]["sha256"], cfg.RPM_SHA256)
        self.assertEqual(source["console"]["sha256"], cfg.CONSOLE_SHA256)
        self.assertEqual(source["console"]["sha512"], cfg.CONSOLE_SHA512)
        self.assertEqual(len(source["source"]["sha512"]), 128)
        self.assertEqual(len(source["console"]["sha512"]), 128)

    def test_service_metadata_declares_three_real_components_and_config_types(self):
        metadata = ElementTree.parse(str(SERVICE / "metainfo.xml")).getroot()
        self.assertEqual(metadata.findtext("services/service/name"), "NEBULA")
        self.assertEqual(metadata.findtext("services/service/version"), "1.0")
        components = {}
        for item in metadata.findall("services/service/components/component"):
            components[item.findtext("name")] = item
        self.assertEqual(set(components), {"NEBULA_METAD", "NEBULA_STORAGED", "NEBULA_GRAPHD"})
        scripts = {"NEBULA_METAD": "scripts/metad.py", "NEBULA_STORAGED": "scripts/storaged.py",
                   "NEBULA_GRAPHD": "scripts/graphd.py"}
        for name, item in components.items():
            self.assertEqual(item.findtext("commandScript/script"), scripts[name])
            self.assertTrue((SERVICE / "package" / scripts[name]).is_file())
            self.assertIsNotNone(item.find("customCommands/customCommand"))
        declared = {item.text for item in metadata.findall(
            ".//configuration-dependencies/config-type")}
        self.assertEqual(declared, {"nebula-env", "nebula-metad-conf",
                                    "nebula-storaged-conf", "nebula-graphd-conf"})
        env = ElementTree.parse(str(SERVICE / "configuration/nebula-env.xml")).getroot()
        properties = {item.findtext("name"): item for item in env.findall("property")}
        self.assertEqual(properties["root_password"].findtext("property-type"), "PASSWORD")
        self.assertFalse(properties["root_password"].findtext("value"))
        self.assertEqual(properties["metad_hosts"].findtext("value"), "")
        self.assertEqual(properties["storaged_hosts"].findtext("value"), "")
        self.assertEqual(properties["graphd_hosts"].findtext("value"), "")
        extension = ElementTree.parse(
            str(SERVICE.parents[1] / "metainfo.xml")).getroot()
        self.assertEqual(extension.findtext("auto-link"), "false")
        stack = extension.find("prerequisites/min-stack-versions/stack")
        self.assertEqual(stack.findtext("name"), "REDOOP")
        self.assertEqual(stack.findtext("version"), "9.2.0")

    def test_theme_places_every_property_once(self):
        types = {}
        for path in (SERVICE / "configuration").glob("*.xml"):
            types[path.stem] = ElementTree.parse(str(path)).getroot()
        props = {kind + "/" + item.findtext("name") for kind, root in types.items()
                 for item in root.findall("property")}
        theme = json.loads((SERVICE / "themes/theme.json").read_text())["configuration"]
        placed = [item["config"] for item in theme["placement"]["configs"]]
        self.assertEqual(set(placed), props)
        self.assertEqual(len(placed), len(set(placed)))

    def test_role_order_starts_meta_then_graph_then_storage_and_stops_reverse(self):
        order = json.loads((SERVICE / "role_command_order.json").read_text())["general_deps"]
        self.assertIn("NEBULA_METAD-START", order["NEBULA_GRAPHD-START"])
        self.assertIn("NEBULA_GRAPHD-START", order["NEBULA_STORAGED-START"])
        self.assertIn("NEBULA_GRAPHD-STOP", order["NEBULA_STORAGED-STOP"])
        self.assertIn("NEBULA_STORAGED-STOP", order["NEBULA_METAD-STOP"])
        self.assertEqual(set(order["NEBULA_SERVICE_CHECK-SERVICE_CHECK"]),
                         {"NEBULA_METAD-START", "NEBULA_GRAPHD-START", "NEBULA_STORAGED-START"})

    def test_shared_file_locks_and_license_are_consistent(self):
        manifest = json.loads((ROOT / "mpacks/nebula/shared-files.json").read_text())
        self.assertEqual(manifest["schema_version"], 1)
        for item in manifest["files"]:
            self.assertTrue(item["target"].startswith(
                "extensions/NEBULA/1.0/services/NEBULA/package/scripts/"))
            source = (ROOT / item["source"]).read_bytes()
            import hashlib
            self.assertEqual(hashlib.sha256(source).hexdigest(), item["digest"])
        self.assertTrue((ROOT / "mpacks/nebula/LICENSE").is_file())
        self.assertIn("NebulaGraph 3.8.0", (ROOT / "mpacks/nebula/NOTICE").read_text())


class NebulaConfigurationTests(unittest.TestCase):
    def test_metadata_generation_is_sorted_per_host_and_uses_official_ports(self):
        value = cfg.settings(parameters(component="check", hostname="node3",
                                        metad="node1,node2,node3"))
        expected = "node1:9559,node2:9559,node3:9559"
        for role in cfg.ROLES:
            for host, content in value["configs"][role].items():
                self.assertIn("--meta_server_addrs=" + expected, content)
                self.assertIn("--local_ip=" + host, content)
                self.assertIn("--ws_ip=" + host, content)
                self.assertNotIn("127.0.0.1", content.replace("127.0.0.1:9559", ""))
                self.assertNotIn("{{", content)
                self.assertNotIn("}}", content)
        self.assertEqual(value["ports"], cfg.DEFAULT_PORTS)
        self.assertEqual(value["configs"]["metad"]["node1"].count("--port=9559"), 1)
        self.assertIn("--ws_http_port=19559", value["configs"]["metad"]["node1"])
        self.assertIn("--ws_http_port=19779", value["configs"]["storaged"]["node2"])
        self.assertIn("--ws_http_port=19669", value["configs"]["graphd"]["node3"])
        self.assertIn("--enable_authorize=true", value["configs"]["graphd"]["node3"])
        self.assertIn("--auth_type=password", value["configs"]["graphd"]["node3"])
        self.assertIn("--data_path=/var/lib/nebula/meta", value["configs"]["metad"]["node1"])
        self.assertIn("--data_path=/var/lib/nebula/storage",
                      value["configs"]["storaged"]["node2"])
        self.assertIn("--cluster_id_path=/var/lib/nebula/storage/cluster.id",
                      value["configs"]["storaged"]["node2"])

    def test_meta_addresses_sort_three_hosts_and_single_host_is_supported(self):
        value = cfg.settings(parameters(component="metad", hostname="node2",
                                        metad="node3,node1,node2"))
        self.assertEqual(value["topology"]["metad"], ["node1", "node2", "node3"])
        self.assertIn("--meta_server_addrs=node1:9559,node2:9559,node3:9559",
                      value["configs"]["metad"]["node2"])
        self.assertEqual(value["configs"]["graphd"]["node3"].splitlines()[0].startswith("#"), True)
        single = cfg.settings(parameters(component="metad", hostname="node1",
                                         metad="node1"))
        self.assertIn("--meta_server_addrs=node1:9559",
                      single["configs"]["metad"]["node1"])

    def test_topology_placement_and_meta_cardinality_are_strict(self):
        invalid = [
            parameters(metad="node1,node2"),
            parameters(metad="node1,node2,node3,node4"),
            parameters(storaged="node2,node2"),
            parameters(component="metad", hostname="node2"),
            parameters(component="check", hostname="node9"),
            parameters(component="bogus"),
        ]
        for item in invalid:
            with self.subTest(component=item.get("component"), hostname=item.get("hostname"),
                              metad=item.get("metad_hosts")):
                with self.assertRaises(ConfigurationError):
                    cfg.settings(item)
        cfg.settings(parameters(component="check", hostname="node1"))

    def test_port_conflicts_and_listener_ranges_are_rejected(self):
        co_located = parameters(component="metad", hostname="node1", metad="node1",
                                storaged="node1", graphd="node2",
                                metad_http_port="19779", storaged_http_port="19779")
        with self.assertRaises(ConfigurationError):
            cfg.settings(co_located)
        with self.assertRaises(ConfigurationError):
            cfg.port("0", "p")
        with self.assertRaises(ConfigurationError):
            cfg.port("65536", "p")
        with self.assertRaises(ConfigurationError):
            cfg.settings(parameters(storaged_port="1"))

    def test_placeholder_and_native_flag_validation(self):
        params = parameters(component="graphd", hostname="node3")
        topology = cfg.topology(params)
        ports = cfg.ports(params)
        content = native_types()["nebula-graphd-conf"]["content"]
        bad = [
            content + "\n{{unknown}}\n",
            content + "\n{{local_ip\n",
            content + "\nnot-a-flag\n",
            content + "\n--minloglevel=0\n",
            content.replace("--local_ip={{local_ip}}", "--local_ip=127.0.0.1", 1),
            "",
        ]
        for item in bad:
            with self.subTest(item=item[:40]):
                with self.assertRaises(ConfigurationError):
                    cfg.render("graphd", item, ports, "node3", topology)
        missing = content.replace("--daemonize=false\n", "", 1)
        rendered, flags = cfg.render("graphd", missing, ports, "node3", topology)
        self.assertIn("--daemonize=false", rendered)
        self.assertEqual(flags["daemonize"], "false")
        self.assertIn("--local_ip=node3", rendered)
        self.assertEqual(cfg.flags_equal("true", "1"), True)
        self.assertEqual(cfg.flags_equal("false", "0"), True)
        self.assertEqual(cfg.flags_equal('"node3"', "node3"), True)
        self.assertEqual(cfg.flags_equal("true", "false"), False)

    def test_password_policy_and_digest_do_not_publish_password_dependency(self):
        for item in ("short", "nebula", "administrator", "has space 1234!",
                     "a" * 25, "Quotes'NotAllowed1"):
            with self.subTest(item=item):
                with self.assertRaises(ConfigurationError):
                    cfg.password(item)
        self.assertEqual(cfg.password(PASSWORD), PASSWORD)
        first = cfg.settings(parameters())
        second = cfg.settings(parameters(root_password=ALTERNATE_PASSWORD))
        self.assertEqual(first["configuration_sha256"], second["configuration_sha256"])
        self.assertNotEqual(first["applied_sha256"], second["applied_sha256"])
        for value in (first, second):
            dumped = json.dumps({key: item for key, item in value.items() if key != "password"})
            self.assertNotIn(PASSWORD, dumped)
            self.assertNotIn(ALTERNATE_PASSWORD, dumped)

    def test_source_urls_require_https_and_pinned_suffix(self):
        self.assertEqual(cfg.source_url("", "x", cfg.TAR_URL, ".tar.gz"), cfg.TAR_URL)
        for item in ("http://example.test/nebula.tar.gz",
                     "https://user:pass@example.test/nebula.tar.gz",
                     "https://example.test/nebula.tar.gz?token=x",
                     "https://example.test/nebula.tgz"):
            with self.subTest(item=item):
                with self.assertRaises(ConfigurationError):
                    cfg.source_url(item, "x", cfg.TAR_URL, ".tar.gz")
        self.assertEqual(cfg.source_url("https://mirror.test/nebula.tar.gz", "x",
                                        cfg.TAR_URL, ".tar.gz"),
                         "https://mirror.test/nebula.tar.gz")

    def test_ownership_marker_rejects_foreign_data_and_validates_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            marker = root / ".owned.json"
            with patch.object(cfg, "DATA_ROOT", root), patch.object(cfg, "OWNED_MARKER", marker):
                (root / "foreign").write_text("do not take over")
                with self.assertRaises(runtime.Failure):
                    runtime.ownership(create=False)
                (root / "foreign").unlink()
                with self.assertRaises(runtime.Failure):
                    runtime.ownership(create=False)
                valid = {"schema_version": 1, "service": "NEBULA", "package": "nebula",
                         "software": "NebulaGraph", "software_version": "3.8.0"}
                marker.write_text(json.dumps(valid))
                self.assertEqual(runtime.ownership(create=False)["software_version"], "3.8.0")
                marker.write_text(json.dumps(dict(valid, software_version="3.7.0")))
                with self.assertRaises(runtime.Failure):
                    runtime.ownership(create=False)
                marker.write_text(json.dumps(dict(valid, schema_version=True)))
                with self.assertRaises(runtime.Failure):
                    runtime.ownership(create=False)

    def test_install_rejects_a_partial_or_foreign_installation_before_download(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory) / "3.8.0"
            home.mkdir()
            receipt = home / ".ambari-receipt.json"
            with patch.object(cfg, "HOME", home), patch.object(cfg, "RECEIPT", receipt):
                with self.assertRaises(runtime.Failure):
                    runtime.install_tar({"source_url": cfg.TAR_URL})

    def test_password_bootstrap_rotation_and_failure_are_safe(self):
        value = cfg.settings(parameters(component="graphd", hostname="node3"))
        state = {"password": "nebula"}
        written = []

        def works(host, port, password):
            return password == state["password"]

        def change(host, port, statements, password, timeout=60, stage="console", redact=()):
            self.assertIn("ALTER USER root WITH PASSWORD", statements)
            self.assertNotIn(state["password"], statements)
            state["password"] = PASSWORD
            return "Execution succeeded"

        with patch.object(runtime, "read_password", return_value=None), \
                patch.object(runtime, "write_password", side_effect=written.append), \
                patch.object(runtime, "console_works", side_effect=works), \
                patch.object(runtime, "console_run", side_effect=change):
            runtime.ensure_root_password(value)
        self.assertEqual(state["password"], PASSWORD)
        self.assertEqual(written, [PASSWORD])

        state = {"password": ALTERNATE_PASSWORD}
        written = []

        def rotate(host, port, statements, password, timeout=60, stage="console", redact=()):
            self.assertIn("ALTER USER root WITH PASSWORD", statements)
            state["password"] = PASSWORD
            return "Execution succeeded"

        with patch.object(runtime, "read_password", return_value=ALTERNATE_PASSWORD), \
                patch.object(runtime, "write_password", side_effect=written.append), \
                patch.object(runtime, "console_works",
                             side_effect=lambda host, port, item: item == state["password"]), \
                patch.object(runtime, "console_run", side_effect=rotate):
            runtime.ensure_root_password(value)
        self.assertEqual(state["password"], PASSWORD)
        self.assertEqual(written, [PASSWORD])

        written = []
        with patch.object(runtime, "read_password", return_value=None), \
                patch.object(runtime, "write_password", side_effect=written.append), \
                patch.object(runtime, "console_works", return_value=False), \
                patch.object(runtime, "console_run") as console:
            with self.assertRaises(runtime.Failure) as failure:
                runtime.ensure_root_password(value)
        self.assertEqual(failure.exception.observation["kind"], "authentication")
        self.assertEqual(written, [])
        self.assertNotIn(PASSWORD, json.dumps(failure.exception.observation))
        console.assert_not_called()


class NebulaConsoleTests(unittest.TestCase):
    def test_pseudo_terminal_password_is_not_in_arguments_and_output_is_redacted(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            record = root / "console.log"
            fake = root / "fake-console"
            fake.write_text(
                "#!%s\n"
                "import sys\n"
                "record = %r\n"
                "with open(record, 'w') as out:\n"
                "    out.write('\\n'.join(sys.argv) + '\\n')\n"
                "script = ''\n"
                "if '-f' in sys.argv:\n"
                "    with open(sys.argv[sys.argv.index('-f') + 1]) as handle:\n"
                "        script = handle.read()\n"
                "with open(record, 'a') as out:\n"
                "    out.write('---SCRIPT---\\n' + script)\n"
                "print(script, end='')\n"
                "print('Password: ', end='', flush=True)\n"
                "line = sys.stdin.readline().strip()\n"
                "if line != %r:\n"
                "    print('Fail to create a new session from connection pool')\n"
                "    sys.exit(1)\n"
                "print('Execution succeeded (time spent 1/2)')\n" %
                (sys.executable, str(record), PASSWORD))
            fake.chmod(0o755)
            try:
                text = nebula_console.run("node3", 9669, "SHOW USERS;\n", PASSWORD,
                                          timeout=10, executable=str(fake))
            except OSError as error:
                if "pty" in str(error).lower():
                    self.skipTest("PTY devices are unavailable in this test environment")
                raise
            self.assertIn("Execution succeeded", text)
            self.assertNotIn(PASSWORD, text)
            recorded = record.read_text()
            self.assertNotIn(PASSWORD, recorded)
            secret = "New-Secret-Value1"
            text = nebula_console.run(
                "node3", 9669, "ALTER USER root WITH PASSWORD '%s';\n" % secret, PASSWORD,
                timeout=10, executable=str(fake), redact=(secret, PASSWORD))
            self.assertNotIn(secret, text)
            self.assertNotIn(PASSWORD, text)
            recorded = record.read_text()
            argv, _, script = recorded.partition("---SCRIPT---")
            self.assertNotIn(PASSWORD, argv)
            self.assertNotIn(secret, argv)
            self.assertIn(secret, script)

    def test_table_and_leader_parsing(self):
        text = table("metad", ["node1", "node2"], 9559, "META")
        parsed = nebula_console.hosts(text)
        self.assertEqual([item["host"] for item in parsed], ["node1", "node2"])
        self.assertEqual(parsed[0]["version"], "3.8.0")
        self.assertEqual(parsed[0]["status"], "ONLINE")
        self.assertEqual(nebula_console.meta_leader(leader_table("node1", 9559)),
                         "node1:9559")

    def test_verify_role_and_leader_fail_with_host_and_reason(self):
        value = cfg.settings(parameters())
        good = table("metad", ["node1"], 9559, "META")
        self.assertEqual(len(runtime.verify_role(value, "metad", good, "check")), 1)
        cases = [
            table("metad", [], 9559, "META"),
            table("metad", ["node1", "node9"], 9559, "META"),
            table("metad", ["node1"], 9779, "META"),
            table("metad", ["node1"], 9559, "META", status="OFFLINE"),
            table("metad", ["node1"], 9559, "META", version="3.7.0"),
            table("metad", ["node1"], 9559, "META", status="ONLINE").replace("META", "STORAGE"),
        ]
        for item in cases:
            with self.subTest(item=item):
                with self.assertRaises(runtime.Failure):
                    runtime.verify_role(value, "metad", item, "check")
        self.assertEqual(runtime.verify_leader(value, leader_table("node1", 9559)),
                         "node1:9559")
        with self.assertRaises(runtime.Failure):
            runtime.verify_leader(value, leader_table("node9", 9559))


class NebulaLifecycleTests(unittest.TestCase):
    def test_service_check_environment_checks_every_assigned_host(self):
        value = cfg.settings(parameters(component="check", hostname="node6",
                                        metad="node1,node2,node3", storaged="node4,node5",
                                        graphd="node6,node7"))
        seen = []
        with patch.object(runtime, "verify_flags",
                          side_effect=lambda item, role, host: seen.append((role, host)) or 1):
            verified = runtime.service_check_environment(value)
        expected = {(role, host) for role in cfg.ROLES for host in value["topology"][role]}
        self.assertEqual(set(seen), expected)
        self.assertEqual(verified, len(expected))

    def test_storage_registration_adds_only_missing_hosts_and_is_idempotent(self):
        value = cfg.settings(parameters(component="check", hostname="node1",
                                        storaged="node2,node3", graphd="node4"))
        registered = {"node2"}
        additions = []

        def query(item, statements, timeout=60, stage="query", prefer=None):
            if statements.startswith("SHOW HOSTS STORAGE;"):
                return table("storaged", sorted(registered), 9779, "STORAGE")
            if statements.startswith("ADD HOSTS"):
                match = re.search(r'ADD HOSTS "([^"]+)":(\d+);', statements)
                self.assertIsNotNone(match)
                registered.add(match.group(1))
                additions.append(match.group(1))
                return "Execution succeeded"
            raise AssertionError(statements)

        with patch.object(runtime, "query_any", side_effect=query), \
                patch.object(runtime.time, "sleep"):
            result = runtime.ensure_storaged_registered(value)
        self.assertEqual(result["added"], ["node3"])
        self.assertEqual(registered, {"node2", "node3"})
        with patch.object(runtime, "query_any", side_effect=query), \
                patch.object(runtime.time, "sleep"):
            again = runtime.ensure_storaged_registered(value)
        self.assertEqual(again["added"], [])
        self.assertEqual(additions, ["node3"])
        self.assertFalse(any("DROP HOSTS" in statement for statement in additions))

    def test_service_check_success_queries_all_graph_hosts(self):
        value = cfg.settings(parameters(component="check", hostname="node3",
                                        graphd="node3,node4"))
        request = {"execution_id": EXECUTION_ID}

        def console(host, port, statements, password, timeout=60, stage="console", redact=()):
            if statements.startswith("SHOW HOSTS GRAPH;"):
                return table("graphd", ["node3", "node4"], 9669, "GRAPH")
            if statements.startswith("SHOW HOSTS META;"):
                return table("metad", ["node1"], 9559, "META")
            if statements.startswith("SHOW HOSTS STORAGE;"):
                return table("storaged", ["node2"], 9779, "STORAGE")
            if statements.startswith("SHOW META LEADER;"):
                return leader_table("node1", 9559)
            raise AssertionError(statements)

        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "ownership"), \
                patch.object(runtime, "installed"), \
                patch.object(runtime, "installed_console"), \
                patch.object(runtime, "foreign_installation"), \
                patch.object(runtime, "verify_local"), \
                patch.object(runtime, "configuration_applied", return_value=True), \
                patch.object(runtime, "service_check_environment", return_value=31), \
                patch.object(runtime, "check_space",
                             return_value={"space": "ambari_mpack_test", "cleanup": True}), \
                patch.object(runtime, "console_run", side_effect=console) as query:
            result = runtime.service_check(value, request)
        self.assertEqual(result["graphd"], ["node3", "node4"])
        self.assertEqual(result["meta_leader"], "node1:9559")
        self.assertTrue(result["cleanup"])
        self.assertNotIn(PASSWORD, json.dumps(result))
        queried = [call.args[0] for call in query.call_args_list
                   if call.args[2].startswith("SHOW HOSTS GRAPH;")]
        self.assertEqual(queried, ["node3", "node4"])

    def test_service_check_fails_for_offline_host_and_unapplied_change(self):
        value = cfg.settings(parameters(component="check", hostname="node3"))
        request = {"execution_id": EXECUTION_ID}

        def offline(host, port, statements, password, timeout=60, stage="console", redact=()):
            if statements.startswith("SHOW HOSTS GRAPH;"):
                return table("graphd", ["node3"], 9669, "GRAPH", status="OFFLINE")
            if statements.startswith("SHOW HOSTS META;"):
                return table("metad", ["node1"], 9559, "META")
            if statements.startswith("SHOW HOSTS STORAGE;"):
                return table("storaged", ["node2"], 9779, "STORAGE")
            if statements.startswith("SHOW META LEADER;"):
                return leader_table("node1", 9559)
            raise AssertionError(statements)

        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "ownership"), \
                patch.object(runtime, "installed"), \
                patch.object(runtime, "installed_console"), \
                patch.object(runtime, "foreign_installation"), \
                patch.object(runtime, "verify_local"), \
                patch.object(runtime, "configuration_applied", return_value=True), \
                patch.object(runtime, "service_check_environment"), \
                patch.object(runtime, "console_run", side_effect=offline):
            with self.assertRaises(runtime.Failure) as failure:
                runtime.service_check(value, request)
        self.assertIn("not ONLINE", failure.exception.observation["configuration_error"])
        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "ownership"), \
                patch.object(runtime, "installed"), \
                patch.object(runtime, "installed_console"), \
                patch.object(runtime, "foreign_installation"), \
                patch.object(runtime, "verify_local"), \
                patch.object(runtime, "configuration_applied", return_value=False), \
                patch.object(runtime, "console_run") as query:
            with self.assertRaises(runtime.Failure) as failure:
                runtime.service_check(value, request)
        self.assertIn("not been applied", failure.exception.observation["configuration_error"])
        query.assert_not_called()

    def test_runtime_flags_check_managed_values_not_process_resolved_defaults(self):
        value = cfg.settings(parameters(component="graphd", hostname="node3"))
        actual = dict(value["flags"]["graphd"]["node3"])
        actual["num_netio_threads"] = "80"
        actual["num_worker_threads"] = "80"
        actual["stderrthreshold"] = "0"
        with patch.object(runtime, "flags_at", return_value=actual):
            self.assertEqual(runtime.verify_flags(value, "graphd", "node3"),
                             len(cfg.managed_flags("graphd", "node3", value["ports"],
                                                   value["topology"])))
        actual["port"] = "9779"
        with patch.object(runtime, "flags_at", return_value=actual):
            with self.assertRaises(runtime.Failure):
                runtime.verify_flags(value, "graphd", "node3")

    def test_check_space_uses_unique_space_and_always_drops_it(self):
        value = cfg.settings(parameters(component="check", hostname="node3"))
        token = re.sub(r"[^0-9a-f]", "", EXECUTION_ID)[:16]
        expected = "ambari_value_" + token
        calls = []

        def success(host, port, statements, password, timeout=60, stage="console", redact=()):
            calls.append(statements)
            if statements.startswith("CREATE SPACE"):
                return "Execution succeeded"
            if statements.startswith("USE "):
                return '| properties(vertex).name |\n| --- |\n| "%s" |\n' % expected
            if statements.startswith("DROP SPACE"):
                return "Execution succeeded"
            raise AssertionError(statements)

        with patch.object(runtime, "console_run", side_effect=success):
            result = runtime.check_space(value, "node3", EXECUTION_ID)
        self.assertEqual(result["space"], "ambari_mpack_" + token)
        self.assertTrue(result["cleanup"])
        self.assertTrue(any(item.startswith("USE ") for item in calls))
        self.assertTrue(calls[-1].startswith("DROP SPACE"))

        calls = []
        clock = [0.0]

        def clock_now():
            clock[0] += 30
            return clock[0]

        def failing(host, port, statements, password, timeout=60, stage="console", redact=()):
            calls.append(statements)
            if statements.startswith("CREATE SPACE"):
                return "Execution succeeded"
            if statements.startswith("USE "):
                raise runtime.failure("check", "space is not ready")
            if statements.startswith("DROP SPACE"):
                return "Execution succeeded"
            raise AssertionError(statements)

        with patch.object(runtime, "console_run", side_effect=failing), \
                patch.object(runtime.time, "monotonic", side_effect=clock_now), \
                patch.object(runtime.time, "sleep"):
            with self.assertRaises(runtime.Failure) as failure:
                runtime.check_space(value, "node3", EXECUTION_ID)
        self.assertTrue(calls[-1].startswith("DROP SPACE"))
        self.assertIn("space", failure.exception.observation)

        calls = []

        def cleanup_failure(host, port, statements, password, timeout=60, stage="console", redact=()):
            calls.append(statements)
            if statements.startswith("CREATE SPACE"):
                return "Execution succeeded"
            if statements.startswith("USE "):
                return '| properties(vertex).name |\n| --- |\n| "%s" |\n' % expected
            if statements.startswith("DROP SPACE"):
                raise runtime.failure("cleanup", "drop failed")
            raise AssertionError(statements)

        with patch.object(runtime, "console_run", side_effect=cleanup_failure):
            with self.assertRaises(runtime.Failure) as failure:
                runtime.check_space(value, "node3", EXECUTION_ID)
        self.assertEqual(failure.exception.observation["stage"], "cleanup")
        self.assertTrue(calls[-1].startswith("DROP SPACE"))

        calls = []
        clock = [0.0]

        def echo_only(host, port, statements, password, timeout=60, stage="console", redact=()):
            calls.append(statements)
            if statements.startswith("CREATE SPACE"):
                return "Execution succeeded"
            if statements.startswith("USE "):
                return 'nebula> INSERT VERTEX ambari_check(name) VALUES "v": ("%s");\n' % expected
            if statements.startswith("DROP SPACE"):
                return "Execution succeeded"
            raise AssertionError(statements)

        with patch.object(runtime, "console_run", side_effect=echo_only), \
                patch.object(runtime.time, "monotonic",
                             side_effect=lambda: (clock.__setitem__(0, clock[0] + 30), clock[0])[1]), \
                patch.object(runtime.time, "sleep"):
            with self.assertRaises(runtime.Failure):
                runtime.check_space(value, "node3", EXECUTION_ID)
        self.assertTrue(calls[-1].startswith("DROP SPACE"))

    def test_start_is_idempotent_and_stop_preserves_data(self):
        value = cfg.settings(parameters(component="metad", hostname="node1"))
        active = {"active_state": "active"}
        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "ownership"), \
                patch.object(runtime, "installed"), \
                patch.object(runtime, "installed_console"), \
                patch.object(runtime, "foreign_installation"), \
                patch.object(runtime, "unit_observation", return_value=active) as unit, \
                patch.object(runtime, "configuration_applied", return_value=True), \
                patch.object(runtime, "health", return_value=True), \
                patch.object(runtime, "write_marker") as marker:
            result = runtime.start({}, value)
        self.assertTrue(result["idempotent"])
        self.assertEqual(unit.call_count, 1)
        self.assertEqual(unit.call_args[0], (cfg.UNITS["metad"], None))
        marker.assert_not_called()

        class FakePath(object):
            def __truediv__(self, other):
                return self

            def is_file(self):
                return True

        role = cfg.role_settings(parameters(component="metad", hostname="node1"))
        with patch.object(runtime, "Path", return_value=FakePath()), \
                patch.object(runtime, "unit_observation",
                             return_value={"active_state": "inactive"}) as unit, \
                patch.object(runtime.os, "unlink") as unlink, \
                patch.object(runtime.shutil, "rmtree") as remove:
            result = runtime.stop({}, role)
        self.assertTrue(result["data_preserved"])
        self.assertEqual(result["active_state"], "inactive")
        self.assertEqual(unit.call_args[0], (cfg.UNITS["metad"], "stop"))
        unlink.assert_not_called()
        remove.assert_not_called()

    def test_start_cleans_stale_pidfile_before_starting_unit(self):
        value = cfg.settings(parameters(component="metad", hostname="node1"))
        events = []

        def observe(name, action=None):
            events.append((name, action))
            if action is None:
                return {"active_state": "inactive"}
            return {"active_state": "active"}

        def clear(role):
            events.append(("clear", role))
            return True

        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "ownership"), \
                patch.object(runtime, "installed"), \
                patch.object(runtime, "installed_console"), \
                patch.object(runtime, "foreign_installation"), \
                patch.object(runtime, "unit_observation", side_effect=observe), \
                patch.object(runtime, "wait_ports_free"), \
                patch.object(runtime, "clear_stale_pidfile", side_effect=clear), \
                patch.object(runtime, "wait_flags"), \
                patch.object(runtime, "wait_tcp"), \
                patch.object(runtime, "write_marker") as marker:
            result = runtime.start({}, value)
        self.assertFalse(result["idempotent"])
        self.assertEqual(events, [
            (cfg.UNITS["metad"], None),
            ("clear", "metad"),
            (cfg.UNITS["metad"], "start"),
        ])
        marker.assert_called_once_with(value)

    def test_stale_pidfile_is_cleared_only_for_unrelated_or_dead_pid(self):
        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            pidfile = run_dir / "nebula-metad.pid"
            with patch.object(cfg, "RUN_DIR", run_dir), \
                    patch.object(runtime, "no_links"):
                pidfile.write_text("4511\n", encoding="utf-8")
                with patch.object(runtime, "process_comm", return_value="GC task thread#"):
                    self.assertTrue(runtime.clear_stale_pidfile("metad"))
                self.assertFalse(pidfile.exists())

                pidfile.write_text("5631\n", encoding="utf-8")
                with patch.object(runtime, "process_comm", side_effect=FileNotFoundError()):
                    self.assertTrue(runtime.clear_stale_pidfile("metad"))
                self.assertFalse(pidfile.exists())

                pidfile.write_text("1234\n", encoding="utf-8")
                with patch.object(runtime, "process_comm", return_value="nebula-metad"):
                    self.assertFalse(runtime.clear_stale_pidfile("metad"))
                self.assertTrue(pidfile.exists())

                pidfile.write_text("not-a-pid\n", encoding="utf-8")
                self.assertFalse(runtime.clear_stale_pidfile("metad"))
                self.assertTrue(pidfile.exists())

                pidfile.write_text("4511\n", encoding="utf-8")
                with patch.object(runtime, "process_comm", side_effect=PermissionError()):
                    self.assertFalse(runtime.clear_stale_pidfile("metad"))
                self.assertTrue(pidfile.exists())

    def test_marker_write_detects_applied_change_and_is_atomic(self):
        value = cfg.settings(parameters())
        changed = cfg.settings(parameters(root_password=ALTERNATE_PASSWORD))
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "applied.json"
            account = SimpleNamespace(pw_uid=os.getuid())
            group = SimpleNamespace(gr_gid=os.getgid())
            with patch.object(cfg, "APPLIED_MARKER", marker), \
                    patch.object(runtime.pwd, "getpwnam", return_value=account), \
                    patch.object(runtime.grp, "getgrnam", return_value=group):
                runtime.write_marker(value)
                self.assertTrue(runtime.configuration_applied(value))
                self.assertFalse(runtime.configuration_applied(changed))
                self.assertNotIn(PASSWORD, marker.read_text())
                runtime.write_marker(changed)
                self.assertTrue(runtime.configuration_applied(changed))
            target = Path(directory) / "atomic.conf"
            target.write_text("old\n")
            with patch.object(runtime.pwd, "getpwnam", return_value=account), \
                    patch.object(runtime.grp, "getgrnam", return_value=group), \
                    patch.object(runtime.os, "replace", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    runtime.secure_write(target, "new\n", "root", "root", 0o600)
            self.assertEqual(target.read_text(), "old\n")
            self.assertEqual([item.name for item in Path(directory).glob(".ambari-*")], [])


class NebulaPlatformTests(unittest.TestCase):
    def test_glibc_version_prefers_c_library_and_ldd_over_python36_parse(self):
        with patch.object(runtime.os, "confstr", return_value="glibc 2.28"):
            self.assertEqual(runtime.libc_version_info(), ("glibc", "2.28"))
        with patch.object(runtime.os, "confstr", return_value=None), \
                patch.object(runtime.platform, "libc_ver", return_value=("glibc", "2.3.4")), \
                patch.object(runtime.subprocess, "check_output",
                             return_value=b"ldd (GNU libc) 2.28\n"):
            self.assertEqual(runtime.libc_version_info(), ("glibc", "2.28"))
        with patch.object(runtime.os, "confstr", side_effect=ValueError("unsupported")), \
                patch.object(runtime.subprocess, "check_output", side_effect=OSError("no ldd")), \
                patch.object(runtime.platform, "libc_ver", return_value=("glibc", "2.28")):
            self.assertEqual(runtime.libc_version_info(), ("glibc", "2.28"))

    def test_platform_accepts_glibc_2_28_and_rejects_2_27(self):
        class FakePath(object):
            def __init__(self, value):
                self.value = value

            def read_text(self, encoding=None):
                return 'ID=rocky\nVERSION_ID="8.10"\n'

            def is_dir(self):
                return True

        def platform_for(version):
            return (patch.object(runtime.platform, "system", return_value="Linux"),
                    patch.object(runtime.platform, "machine", return_value="x86_64"),
                    patch.object(runtime, "Path", FakePath),
                    patch.object(runtime, "libc_version_info", return_value=("glibc", version)))

        patches = platform_for("2.28")
        with patches[0], patches[1], patches[2], patches[3]:
            self.assertEqual(runtime.require_platform()["glibc"], "2.28")
        patches = platform_for("2.27")
        with patches[0], patches[1], patches[2], patches[3]:
            with self.assertRaises(runtime.Failure):
                runtime.require_platform()
        patches = platform_for("")
        with patches[0], patches[1], patches[2], patches[3]:
            with self.assertRaises(runtime.Failure):
                runtime.require_platform()

    def test_platform_and_archive_guards_require_x86_64(self):
        with patch.object(runtime.platform, "system", return_value="Linux"), \
                patch.object(runtime.platform, "machine", return_value="aarch64"):
            with self.assertRaises(runtime.Failure):
                runtime.require_platform()
        original = verified_archive.require_platform
        with patch.object(nebula_archive.platform, "system", return_value="Linux"), \
                patch.object(nebula_archive.platform, "machine", return_value="aarch64"):
            with self.assertRaises(ValueError):
                nebula_archive.install_archive("name")
        with patch.object(nebula_archive.platform, "system", return_value="Linux"), \
                patch.object(nebula_archive.platform, "machine", return_value="x86_64"), \
                patch.object(verified_archive, "install_archive", return_value="installed") as install:
            self.assertEqual(nebula_archive.install_archive("name", "1"), "installed")
            install.assert_called_once_with("name", "1")
        self.assertIs(verified_archive.require_platform, original)


if __name__ == "__main__":
    unittest.main()

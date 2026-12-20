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
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "mpacks/k8s"
SERVICE = PACK / "extensions/K8S/1.0/services/K8S"
SCRIPTS = SERVICE / "package/scripts"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))

spec = importlib.util.spec_from_file_location("k8s_runtime_test", str(SCRIPTS / "runtime.py"))
k8s = importlib.util.module_from_spec(spec)
spec.loader.exec_module(k8s)

FLANNEL = """apiVersion: v1
kind: ConfigMap
metadata:
  name: kube-flannel-cfg
  namespace: kube-flannel
data:
  net-conf.json: |
    {
      "Network": "{{POD_NETWORK_CIDR}}",
      "Backend": { "Type": "vxlan" }
    }
---
apiVersion: apps/v1
kind: DaemonSet
metadata:
  name: kube-flannel-ds
  namespace: kube-flannel
spec:
  template:
    spec:
      containers:
      - name: kube-flannel
        image: ghcr.io/flannel-io/flannel@sha256:""" + "1" * 64 + """
      initContainers:
      - name: install-cni-plugin
        image: ghcr.io/flannel-io/flannel-cni-plugin@sha256:""" + "2" * 64 + """
"""


def parameters(role="master", **changes):
    value = {
        "component": role,
        "hostname": "master.example.test" if role != "node" else "node.example.test",
        "master_host": "master.example.test",
        "node_host": "node.example.test" if role == "node" else "",
        "node_hosts": "node.example.test" if role == "client" else "",
        "control_plane_endpoint": "",
        "pod_network_cidr": "10.245.0.0/16",
        "service_network_cidr": "10.254.0.0/16",
        "cluster_dns_domain": "cluster.local",
        "image_repository": "",
        "bootstrap_token": "abcdef.0123456789abcdef",
        "bootstrap_ca_cert_hash": "sha256:" + "ab" * 32,
        "native_configs": {"schema_version": 1, "types": {"k8s-flannel": {"content": FLANNEL}}},
    }
    value.update(changes)
    return value


class Coordinates(unittest.TestCase):
    def setUp(self):
        self.resolver = patch.object(k8s.socket, "getaddrinfo",
                                     return_value=[(2, 1, 6, "", ("127.0.0.1", 6443))])
        self.resolver.start()

    def tearDown(self):
        self.resolver.stop()


class MetadataTests(unittest.TestCase):
    def test_source_metadata_and_runtime_constants_agree(self):
        source = json.loads((PACK / "source.json").read_text())
        self.assertEqual(source["software_version"], k8s.KUBERNETES_VERSION)
        self.assertEqual(source["tag"], k8s.KUBERNETES_TAG)
        self.assertEqual(source["service"], "K8S")
        self.assertEqual(source["extension"], "K8S/1.0")
        self.assertEqual(source["validation_status"], "IMPLEMENTED_PENDING_ACCEPTANCE")
        self.assertEqual(len(source["binary"]["sha512"]), 128)
        self.assertEqual(source["binary"]["sha256"], k8s.ARTIFACTS["kubeadm"]["sha256"])
        for artifact in source["artifacts"]:
            self.assertEqual(artifact["sha256"], k8s.ARTIFACTS[artifact["name"]]["sha256"])
            self.assertTrue(artifact["url"].startswith("https://"))
        self.assertEqual(len(source["image_manifest_digests"]["images"]), 10)
        self.assertEqual(source["components"], ["KUBE_MASTER", "KUBE_NODE", "KUBE_CLIENT"])

    def test_client_components_do_not_rely_on_an_ambiguous_cluster_host_key(self):
        for path in (SCRIPTS / "client.py", SCRIPTS / "kube_service.py", SCRIPTS / "runtime.py"):
            self.assertNotIn("kube_client_hosts", path.read_text())

    def test_shared_file_locks_match_repository_sources(self):
        manifest = json.loads((PACK / "shared-files.json").read_text())
        self.assertEqual(manifest["schema_version"], 1)
        for item in manifest["files"]:
            self.assertEqual(hashlib.sha256((ROOT / item["source"]).read_bytes()).hexdigest(),
                             item["digest"])

    def test_pack_and_extension_metadata(self):
        manifest = json.loads((PACK / "mpack.json").read_text())
        release = json.loads((ROOT / "release.json").read_text())
        self.assertEqual(manifest["name"], "k8s")
        self.assertEqual(manifest["version"], "1.0.0.25")
        self.assertEqual(release["packs"]["k8s"], {"path": "mpacks/k8s", "version": "1.0.0.25"})
        self.assertEqual(k8s.PACKAGE_VERSION, manifest["version"])
        extension = ElementTree.parse(PACK / "extensions/K8S/1.0/metainfo.xml")
        self.assertEqual(extension.findtext("prerequisites/min-stack-versions/stack/name"), "BIGTOP")
        self.assertEqual(extension.findtext("prerequisites/min-stack-versions/stack/version"), "3.3.0")

    def test_headlamp_quick_link_is_declared(self):
        metadata = ElementTree.parse(SERVICE / "metainfo.xml")
        quicklinks = metadata.findall("services/service/quickLinksConfigurations/quickLinksConfiguration")
        self.assertEqual([item.findtext("fileName") for item in quicklinks], ["quicklinks.json"])
        data = json.loads((SERVICE / "quicklinks/quicklinks.json").read_text())
        links = data["configuration"]["links"]
        self.assertEqual(links[0]["component_name"], "KUBE_MASTER")
        self.assertEqual(links[0]["host"]["http_property"], "headlamp_external_host")
        self.assertEqual(links[0]["port"]["http_property"], "headlamp_external_port")
        self.assertEqual(links[0]["port"]["http_default_port"], "28090")
        self.assertEqual(links[0]["url"], "%@://%@:%@/")

    def test_service_metadata_declares_real_components_and_check(self):
        metadata = ElementTree.parse(SERVICE / "metainfo.xml")
        self.assertEqual(metadata.findtext("services/service/name"), "K8S")
        self.assertEqual(metadata.findtext("services/service/version"), "1.37.4")
        components = {part.findtext("name"): part for part in metadata.findall("services/service/components/component")}
        self.assertEqual(set(components), {"KUBE_MASTER", "KUBE_NODE", "KUBE_CLIENT"})
        self.assertEqual(components["KUBE_MASTER"].findtext("cardinality"), "1")
        self.assertEqual(components["KUBE_NODE"].findtext("cardinality"), "0+")
        self.assertEqual(components["KUBE_CLIENT"].findtext("category"), "CLIENT")
        self.assertEqual(metadata.findtext("services/service/commandScript/script"), "scripts/service_check.py")
        order = json.loads((SERVICE / "role_command_order.json").read_text())
        self.assertEqual(order["general_deps"]["KUBE_NODE-START"], ["KUBE_MASTER-START"])
        self.assertNotIn("HEADLAMP-START", order["general_deps"])
        declared = {item.text for item in metadata.findall(".//configuration-dependencies/config-type")}
        self.assertEqual(declared, {"k8s-env", "k8s-flannel"})
        for component in components.values():
            self.assertTrue(component.findtext("commandScript/script").endswith(".py"))
            self.assertTrue(component.findtext("customCommands/customCommand/commandScript/script").endswith(".py"))
        master_commands = {item.findtext("name"): item for item in
                           components["KUBE_MASTER"].findall("customCommands/customCommand")}
        self.assertEqual(set(master_commands), {"VERSION_CHECK", "HEADLAMP_DEPLOY", "HEADLAMP_UNDEPLOY"})
        for name in ("HEADLAMP_DEPLOY", "HEADLAMP_UNDEPLOY"):
            self.assertTrue(master_commands[name].findtext("commandScript/script").endswith("master.py"))

    def test_configuration_theme_and_defaults_are_complete(self):
        types = {path.stem: ElementTree.parse(path).getroot()
                 for path in (SERVICE / "configuration").glob("*.xml")}
        self.assertEqual(set(types), {"k8s-env", "k8s-flannel"})
        properties = {kind + "/" + prop.findtext("name"): prop
                      for kind, root in types.items() for prop in root.findall("property")}
        theme = json.loads((SERVICE / "themes/theme.json").read_text())["configuration"]
        placed = [item["config"] for item in theme["placement"]["configs"]]
        self.assertEqual(set(placed), set(properties))
        self.assertEqual(len(placed), len(set(placed)))
        self.assertEqual({widget["config"] for widget in theme["widgets"]}, set(properties))
        token = properties["k8s-env/bootstrap_token"]
        self.assertEqual(token.findtext("property-type"), "PASSWORD")
        self.assertFalse(token.findtext("value"))
        self.assertEqual(properties["k8s-env/pod_network_cidr"].findtext("value"), "10.245.0.0/16")
        self.assertEqual(properties["k8s-env/service_network_cidr"].findtext("value"), "10.254.0.0/16")
        self.assertEqual(properties["k8s-env/cluster_dns_domain"].findtext("value"), "cluster.local")
        self.assertEqual(properties["k8s-env/containerd_snapshotter"].findtext("value"), "auto")
        self.assertEqual(properties["k8s-env/headlamp_node_port"].findtext("value"), "30080")
        self.assertEqual(properties["k8s-env/headlamp_auto_login"].findtext("value"), "true")
        self.assertEqual(properties["k8s-env/headlamp_external_host"].findtext("value"), "192.168.100.103")
        self.assertEqual(properties["k8s-env/headlamp_external_port"].findtext("value"), "28090")
        content = properties["k8s-flannel/content"].findtext("value")
        self.assertIn("{{POD_NETWORK_CIDR}}", content)
        self.assertNotIn("10.245.0.0/16", content)
        self.assertEqual(hashlib.sha256(content.encode()).hexdigest(),
                         json.loads((PACK / "source.json").read_text())["flannel_manifest"]["sha256"])
        images = [line.split("image:", 1)[1].strip() for line in content.splitlines() if "image:" in line]
        self.assertTrue(images)
        self.assertTrue(all("@sha256:" in image for image in images))


class PersistenceTests(Coordinates):
    def test_applied_markers_detect_missing_and_saved_but_unapplied_configuration(self):
        with tempfile.TemporaryDirectory() as directory:
            initialized = Path(directory) / "initialized.json"
            applied = Path(directory) / "applied.json"
            parameters_now = parameters(role="client")
            core = k8s.core_sha(parameters_now, "client")
            cni = k8s.cni_sha(parameters_now)
            with patch.object(k8s, "STATE_INITIALIZED", initialized), \
                    patch.object(k8s, "STATE_APPLIED", applied):
                with self.assertRaises(Exception):
                    k8s.verify_configuration(parameters_now, "client")
                initialized.write_text(json.dumps({"schema_version": 1, "core_sha256": core}))
                applied.write_text(json.dumps({"schema_version": 1, "core_sha256": core,
                                               "cni_sha256": cni}))
                k8s.verify_configuration(parameters_now, "client")
                changed_cni = FLANNEL.replace("{{POD_NETWORK_CIDR}}", "10.245.0.0/16").replace(
                    "Backend", "Backend\n  # changed")
                changed = parameters(role="client", native_configs={"schema_version": 1, "types": {
                    "k8s-flannel": {"content": changed_cni}}})
                with self.assertRaises(Exception) as failure:
                    k8s.verify_configuration(changed, "client")
                self.assertIn("not been applied", str(failure.exception))
                changed_cidr = parameters(role="client", pod_network_cidr="10.246.0.0/16")
                with self.assertRaises(Exception) as failure:
                    k8s.verify_configuration(changed_cidr, "client")
                self.assertIn("initialized configuration", str(failure.exception))


class TopologyTests(Coordinates):
    def test_roles_resolve_and_enforce_placement(self):
        self.assertEqual(k8s.topology(parameters(), "master")["master_host"], "master.example.test")
        self.assertEqual(k8s.topology(parameters(), "master")["endpoint"], "master.example.test")
        self.assertEqual(k8s.topology(parameters(role="node"), "node")["host"], "node.example.test")
        self.assertEqual(k8s.topology(parameters(role="client"), "client")["host"],
                         "master.example.test")
        with self.assertRaises(Exception):
            k8s.topology(parameters(master_host="other.example.test"), "master")
        with self.assertRaises(Exception):
            k8s.topology(parameters(role="node", node_host="other.example.test"), "node")
        with self.assertRaises(Exception):
            k8s.topology(parameters(role="client", hostname="node.example.test",
                                    master_host="master.example.test"), "client")

    def test_endpoint_override_does_not_accept_a_port_or_scheme(self):
        self.assertEqual(k8s.topology(parameters(control_plane_endpoint="api.example.test"), "master")["endpoint"],
                         "api.example.test")
        for value in ("https://api.example.test", "api.example.test:6443", "api.example.test/"):
            with self.subTest(value=value), self.assertRaises(Exception):
                k8s.topology(parameters(control_plane_endpoint=value), "master")

    def test_cidr_and_join_input_validation(self):
        with self.assertRaises(Exception):
            k8s.validation(parameters(pod_network_cidr="10.254.0.0/16"), "master")
        with self.assertRaises(Exception):
            k8s.topology(parameters(bootstrap_token="not-a-token"), "master")
        with self.assertRaises(Exception):
            k8s.topology(parameters(bootstrap_ca_cert_hash="sha256:xyz"), "master")
        with self.assertRaises(Exception):
            k8s.topology(parameters(pod_network_cidr="not-a-cidr"), "master")
        self.assertEqual(k8s.topology(parameters(bootstrap_token="", bootstrap_ca_cert_hash=""), "master")
                         ["bootstrap_token"], "")

    def test_headlamp_settings_are_validated(self):
        values = k8s.topology(parameters(), "master")
        self.assertEqual(values["headlamp_node_port"], 30080)
        self.assertTrue(values["headlamp_auto_login"])
        self.assertFalse(k8s.topology(parameters(headlamp_auto_login="false"), "master")["headlamp_auto_login"])
        self.assertEqual(k8s.topology(parameters(headlamp_node_port="30100"), "master")["headlamp_node_port"], 30100)
        self.assertTrue(k8s.topology(parameters(headlamp_auto_login="true"), "master")["headlamp_auto_login"])
        for value in ("80", "29999", "32768", "abc", "3008"):
            with self.subTest(port=value), self.assertRaises(Exception):
                k8s.topology(parameters(headlamp_node_port=value), "master")
        with self.assertRaises(Exception):
            k8s.topology(parameters(headlamp_auto_login="yes"), "master")

    def test_core_identity_ignores_join_secrets_and_changes_with_cluster_settings(self):
        base = k8s.core_sha(parameters(), "master")
        changed_secrets = k8s.core_sha(parameters(
            bootstrap_token="123456.abcdef0123456789",
            bootstrap_ca_cert_hash="sha256:" + "cd" * 32), "master")
        self.assertEqual(base, changed_secrets)
        changed_cidr = k8s.core_sha(parameters(pod_network_cidr="10.246.0.0/16"), "master")
        self.assertNotEqual(base, changed_cidr)

    def test_etcd_ports_are_validated_and_change_the_core_identity(self):
        values = k8s.topology(parameters(), "master")
        self.assertEqual(values["etcd_client_port"], 12379)
        self.assertEqual(values["etcd_peer_port"], 12380)
        with self.assertRaises(Exception):
            k8s.topology(parameters(etcd_client_port="80"), "master")
        with self.assertRaises(Exception):
            k8s.topology(parameters(etcd_client_port="6443"), "master")
        with self.assertRaises(Exception):
            k8s.validation(parameters(etcd_client_port="12379", etcd_peer_port="12379"), "master")
        self.assertNotEqual(k8s.core_sha(parameters(), "master"),
                            k8s.core_sha(parameters(etcd_client_port="13379"), "master"))

    def test_containerd_snapshotter_is_validated_and_changes_the_core_identity(self):
        self.assertEqual(k8s.topology(parameters(), "master")["containerd_snapshotter"], "auto")
        with self.assertRaises(Exception):
            k8s.topology(parameters(containerd_snapshotter="btrfs"), "master")
        self.assertNotEqual(k8s.core_sha(parameters(), "master"),
                            k8s.core_sha(parameters(containerd_snapshotter="native"), "master"))

    def test_init_configuration_uses_the_configured_etcd_ports(self):
        values = k8s.validation(parameters(etcd_client_port="13379", etcd_peer_port="13380"), "master")
        configuration = k8s.init_configuration(values)
        self.assertIn('value: "https://127.0.0.1:13379,https://127.0.0.1:13379"', configuration)
        self.assertIn('value: "master.example.test=https://127.0.0.1:13380"', configuration)
        self.assertIn('dataDir: "/var/lib/k8s-etcd"', configuration)

    def test_artifact_download_limits_cover_the_published_archives(self):
        minimums = {"kubeadm": 74715298, "kubelet": 61337865, "kubectl": 61964450,
                    "runc": 8687184, "containerd": 35960863, "cni_plugins": 79263797}
        for name, size in minimums.items():
            self.assertGreaterEqual(k8s.ARTIFACTS[name]["maximum"], size, name)
        self.assertIn("containerd-static-2.4.3", k8s.ARTIFACTS["containerd"]["url"])

    def test_cni_rendering_and_validation(self):
        rendered = k8s.render_cni(parameters())
        self.assertIn('"Network": "10.245.0.0/16"', rendered)
        self.assertNotIn("{{POD_NETWORK_CIDR}}", rendered)
        with self.assertRaises(Exception):
            k8s.render_cni(parameters(native_configs={"schema_version": 1, "types": {
                "k8s-flannel": {"content": FLANNEL.replace("{{POD_NETWORK_CIDR}}", "10.246.0.0/16")}}}))
        with self.assertRaises(Exception):
            k8s.render_cni(parameters(native_configs={"schema_version": 1, "types": {
                "k8s-flannel": {"content": FLANNEL.replace("{{POD_NETWORK_CIDR}}", "{{OTHER}}")}}}))
        with self.assertRaises(Exception):
            k8s.render_cni(parameters(native_configs={"schema_version": 1, "types": {
                "k8s-flannel": {"content": FLANNEL.replace("@sha256:" + "1" * 64, ":v0.28.11")}}}))

    def test_image_names_follow_the_configured_repository(self):
        default = k8s.image_names("registry.k8s.io")
        self.assertEqual(default["coredns"], "registry.k8s.io/coredns/coredns:v1.14.6")
        custom = k8s.image_names("registry.example.test/k8s")
        self.assertEqual(custom["coredns"], "registry.example.test/k8s/coredns:v1.14.6")
        self.assertEqual(custom["etcd"], "registry.example.test/k8s/etcd:3.7.0-0")


class RenderAndCommandTests(Coordinates):
    def test_kubeadm_authentication_is_tls_and_token_is_not_in_arguments(self):
        values = k8s.validation(parameters(), "master")
        configuration = k8s.init_configuration(values)
        self.assertIn('kubernetesVersion: "v1.37.4"', configuration)
        self.assertIn('podSubnet: "10.245.0.0/16"', configuration)
        self.assertIn('serviceSubnet: "10.254.0.0/16"', configuration)
        self.assertIn('dataDir: "/var/lib/k8s-etcd"', configuration)
        self.assertIn('value: "https://127.0.0.1:12379"', configuration)
        self.assertIn('name: "master.example.test"', configuration)
        self.assertIn("bootstrapTokens:", configuration)
        self.assertIn("  ttl: 0s", configuration)
        self.assertIn('  token: ' + json.dumps(values["bootstrap_token"]), configuration)
        self.assertNotIn("--insecure-port", configuration)
        self.assertNotIn("--authorization-mode", configuration)
        config = k8s.join_configuration(values, "master.example.test", "node.example.test",
                                        values["bootstrap_token"], values["ca_hash"])
        self.assertIn("token: " + json.dumps(values["bootstrap_token"]), config)
        self.assertIn("caCertHashes:", config)
        self.assertIn(values["ca_hash"], config)
        self.assertEqual(k8s.join_arguments(values, "master.example.test", "node.example.test"),
                         ["join", "--config", "/etc/ambari-k8s/join.yaml",
                          "--ignore-preflight-errors=SystemVerification"])
        self.assertNotIn(values["bootstrap_token"], " ".join(k8s.join_arguments(values, "x", "y")))

    def test_persistent_token_is_used_for_init_and_optional_ca_hash_uses_token_discovery(self):
        values = k8s.validation(parameters(), "master")
        configuration = k8s.init_configuration(values)
        self.assertIn("bootstrapTokens:", configuration)
        self.assertIn("  ttl: 0s", configuration)
        self.assertIn('  token: ' + json.dumps(values["bootstrap_token"]), configuration)
        empty = k8s.validation(parameters(bootstrap_token="", bootstrap_ca_cert_hash=""), "master")
        self.assertNotIn("bootstrapTokens:", k8s.init_configuration(empty))
        no_hash = k8s.validation(parameters(bootstrap_ca_cert_hash=""), "master")
        join = k8s.join_configuration(no_hash, "master.example.test", "node.example.test",
                                      no_hash["bootstrap_token"], no_hash["ca_hash"])
        self.assertIn('    token: ' + json.dumps(no_hash["bootstrap_token"]), join)
        self.assertNotIn("caCertHashes:", join)
        self.assertIn("    unsafeSkipCAVerification: true", join)
        self.assertEqual(k8s.join_arguments(no_hash, "master.example.test", "node.example.test"),
                         ["join", "--config", "/etc/ambari-k8s/join.yaml",
                          "--ignore-preflight-errors=SystemVerification"])
        with self.assertRaises(Exception):
            k8s.join_configuration(no_hash, "master.example.test", "node.example.test", "", "")

    def test_ensure_bootstrap_token_creates_a_non_expiring_secret_when_missing(self):
        values = k8s.validation(parameters(), "master")
        missing = type("Result", (), {"returncode": 1, "stdout": "", "stderr": ""})()
        with patch.object(k8s.subprocess, "run", return_value=missing), \
                patch.object(k8s, "kubeadm") as kubeadm:
            self.assertTrue(k8s.ensure_bootstrap_token(values))
        kubeadm.assert_called_once()
        args = kubeadm.call_args[0][0]
        self.assertEqual(args[:4], ["token", "create", values["bootstrap_token"], "--ttl"])

    def test_headlamp_manifest_pins_image_and_uses_nodeport(self):
        values = k8s.validation(parameters(), "master")
        manifest = k8s.headlamp_manifest(values)
        self.assertIn("namespace: headlamp", manifest)
        self.assertIn("name: headlamp-admin", manifest)
        self.assertIn("name: headlamp-admin-token", manifest)
        self.assertIn("kubernetes.io/service-account-token", manifest)
        self.assertIn("type: NodePort", manifest)
        self.assertIn("nodePort: 30080", manifest)
        self.assertIn("image: " + k8s.HEADLAMP_IMAGE, manifest)
        self.assertIn("@sha256:", manifest)
        self.assertNotIn("privileged: true", manifest)
        self.assertIn("node-role.kubernetes.io/control-plane", manifest)
        self.assertIn("node-role.kubernetes.io/master", manifest)
        self.assertIn("-unsafe-use-service-account-token", manifest)
        token = k8s.headlamp_manifest(k8s.validation(parameters(headlamp_auto_login="false"), "master"))
        self.assertNotIn("-unsafe-use-service-account-token", token)
        self.assertIn("nodePort: 30080", token)

    def test_containerd_configuration_sets_systemd_cgroup_and_sandbox(self):
        sample = """version = 4
[plugins.'io.containerd.cri.v1.images']
  snapshotter = 'overlayfs'
  sandbox = 'registry.k8s.io/pause:3.10.2'
[plugins.'io.containerd.cri.v1.runtime'.containerd.runtimes.runc.options]
  SystemdCgroup = false
[plugins.'io.containerd.cri.v1.runtime'.cni]
  bin_dirs = ['/opt/cni/bin']
  conf_dir = '/etc/cni/net.d'
[plugins.'io.containerd.transfer.v1.local']
  max_concurrent_downloads = 3
"""
        with patch.object(k8s, "run_command", return_value=sample):
            default = k8s.containerd_configuration("registry.k8s.io", "overlayfs")
            custom = k8s.containerd_configuration("registry.example.test/k8s", "native")
        self.assertIn("SystemdCgroup = true", default)
        self.assertNotIn("SystemdCgroup = false", default)
        self.assertIn("snapshotter = 'native'", custom)
        self.assertIn("unpack_config = [{ platform = 'linux/amd64', snapshotter = 'native', differ = 'walking' }]", custom)
        self.assertNotIn("unpack_config", default)
        self.assertIn("sandbox = 'registry.example.test/k8s/pause:3.10.2'", custom)

    def test_kubeadm_version_and_network_probes_are_pinned(self):
        self.assertIn("docker.io/library/busybox@sha256:", k8s.NETWORK_CHECK_IMAGE)
        server = k8s.network_server_manifest("ambari-k8s-check-test", "netcheck-server")
        client = k8s.network_client_manifest("ambari-k8s-check-test", "netcheck-client", "10.245.0.7")
        self.assertIn(k8s.NETWORK_CHECK_IMAGE, server)
        self.assertIn(k8s.NETWORK_CHECK_IMAGE, client)
        self.assertIn("exec httpd -f -p 8080 -h /www", server)
        self.assertIn("http://10.245.0.7:8080/", client)
        self.assertIn("nc -w 5 kubernetes.default.svc 443 < /dev/null", client)
        self.assertIn("node-role.kubernetes.io/control-plane", client)
        self.assertIn("echo ambari-k8s-ok", client)
        self.assertIn("nslookup kubernetes.default.svc.cluster.local", client)
        self.assertIn("automountServiceAccountToken: false", server)
        self.assertIn("automountServiceAccountToken: false", client)

    def test_headlamp_custom_actions_manage_resources_on_master(self):
        with tempfile.TemporaryDirectory() as directory:
            kubeconfig = Path(directory) / "admin.conf"
            kubeconfig.write_text("test")
            with patch.object(k8s, "ADMIN_KUBECONFIG", kubeconfig), \
                    patch.object(k8s, "wait_api"), patch.object(k8s, "headlamp_apply") as apply, \
                    patch.object(k8s, "headlamp_wait") as wait:
                observed = k8s.headlamp_deploy_action(parameters())
            self.assertIn("url", observed)
            self.assertEqual(observed["headlamp"]["node_port"], 30080)
            apply.assert_called_once()
            wait.assert_called_once()
            with patch.object(k8s, "ADMIN_KUBECONFIG", kubeconfig), \
                    patch.object(k8s, "headlamp_delete") as delete:
                stopped = k8s.headlamp_undeploy_action(parameters())
            self.assertTrue(stopped["headlamp"]["stopped"])
            delete.assert_called_once()

    def test_version_action_parses_kubeadm_kubelet_and_kubectl(self):
        with tempfile.TemporaryDirectory() as directory:
            kubeadm = Path(directory) / "kubeadm"
            kubelet = Path(directory) / "kubelet"
            kubectl = Path(directory) / "kubectl"
            for path in (kubeadm, kubelet, kubectl):
                path.write_text("binary")

            class Completed(object):
                def __init__(self, stdout):
                    self.returncode = 0
                    self.stdout = stdout
                    self.stderr = ""

            def run(command, **unused):
                if command[0] == str(kubeadm):
                    return Completed("v1.37.4\n")
                if command[0] == str(kubelet):
                    return Completed("Kubernetes v1.37.4\n")
                return Completed(json.dumps({"clientVersion": {"gitVersion": "v1.37.4"}}))

            with patch.object(k8s, "KUBEADM", kubeadm), patch.object(k8s, "KUBELET", kubelet), \
                    patch.object(k8s, "KUBECTL", kubectl), patch.object(k8s.subprocess, "run", side_effect=run):
                observed = k8s.version_action(parameters(), "master")
        self.assertEqual(observed["binaries"], {"kubeadm": "v1.37.4", "kubelet": "v1.37.4",
                                                "kubectl": "v1.37.4"})

    def test_default_flannel_manifest_is_valid_kubernetes_yaml(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML is not installed")
        xml = ElementTree.parse(SERVICE / "configuration/k8s-flannel.xml").getroot()
        content = xml.find("property").findtext("value").replace("{{POD_NETWORK_CIDR}}", "10.245.0.0/16")
        documents = list(yaml.safe_load_all(content))
        self.assertEqual([document.get("kind") for document in documents],
                         ["Namespace", "ServiceAccount", "ClusterRole", "ClusterRoleBinding",
                          "ConfigMap", "DaemonSet"])
        network = json.loads(documents[4]["data"]["net-conf.json"])["Network"]
        self.assertEqual(network, "10.245.0.0/16")

    def test_redaction_hides_tokens_and_private_keys(self):
        text = "token abcdef.0123456789abcdef\n-----BEGIN RSA PRIVATE KEY-----\nsecret\n-----END RSA PRIVATE KEY-----"
        value = k8s.redact(text)
        self.assertNotIn("abcdef.0123456789abcdef", value)
        self.assertNotIn("secret", value)

    def test_daemon_nodes_requires_one_ready_pod_per_assigned_node(self):
        pods = {"items": [
            {"metadata": {"labels": {"k8s-app": "kube-proxy"}},
             "spec": {"nodeName": "master.example.test", "containers": [{"image": "proxy"}]},
             "status": {"phase": "Running", "conditions": [{"type": "Ready", "status": "True"}]}},
            {"metadata": {"labels": {"k8s-app": "kube-proxy"}},
             "spec": {"nodeName": "node.example.test", "containers": [{"image": "proxy"}]},
             "status": {"phase": "Running", "conditions": [{"type": "Ready", "status": "False"}]}},
        ]}
        self.assertEqual(k8s.daemon_nodes(pods, "kube-proxy", None), ["master.example.test"])


if __name__ == "__main__":
    unittest.main()

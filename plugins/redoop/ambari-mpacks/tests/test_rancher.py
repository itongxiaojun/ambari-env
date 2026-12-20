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
import shutil
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "mpacks/rancher"
BASE = PACK / "extensions/RANCHER/1.0/services/RANCHER"
SCRIPTS = BASE / "package/scripts"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))
import rancher_config as cfg  # noqa: E402


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runtime = load("rancher_runtime_test", SCRIPTS / "runtime.py")
EXECUTION = "12345678-1234-4234-8234-123456789abc"
HOST = "node2.ambari-cluster.local"
HOSTNAME = "rancher.ambari-cluster.local"
PASSWORD = "LabPassword-2026"


def parameters(**overrides):
    values = {
        "component": "server",
        "hostname": HOST,
        "server_host": HOST,
        "rancher_hostname": HOSTNAME,
        "bootstrap_password": PASSWORD,
        "https_node_port": "30443",
        "rancher_replicas": "3",
        "native_configs": {"schema_version": 1, "types": {}},
    }
    values.update(overrides)
    return values


def request(action="check", **overrides):
    return {
        "schema_version": 1,
        "definition_snapshot": "a" * 64,
        "execution_id": EXECUTION,
        "task_id": 5,
        "action": action,
        "parameters": parameters(**overrides),
    }


class RancherMetadataTests(unittest.TestCase):
    def test_manifest_source_release_and_readme_metadata(self):
        manifest = json.loads((PACK / "mpack.json").read_text())
        source = json.loads((PACK / "source.json").read_text())
        release = json.loads((ROOT / "release.json").read_text())["packs"]["rancher"]
        self.assertEqual(release, {"path": "mpacks/rancher", "version": "1.1.0.0"})
        self.assertEqual(manifest["name"], "rancher")
        self.assertEqual(manifest["version"], "1.1.0.0")
        self.assertEqual(manifest["artifacts"][0]["type"], "extension-definitions")
        self.assertEqual(source["service"], "RANCHER")
        self.assertEqual(source["component"], "RANCHER_SERVER")
        self.assertEqual(source["extension"], "RANCHER/1.0")
        self.assertEqual(source["software_version"], cfg.SOFTWARE_VERSION)
        self.assertEqual(source["deployment"]["namespace"], cfg.RELEASE_NAMESPACE)
        self.assertEqual(source["deployment"]["release"], cfg.RELEASE_NAME)
        self.assertEqual(source["deployment"]["chart_sha256"], cfg.RANCHER_CHART_SHA256)
        self.assertEqual(source["ingress"]["chart_sha256"], cfg.TRAEFIK_CHART_SHA256)
        self.assertEqual(source["ingress"]["ingress_class"], cfg.INGRESS_CLASS)
        self.assertEqual(source["ingress"]["traefik_version"], cfg.TRAEFIK_VERSION)
        self.assertEqual(source["helm"]["version"], cfg.HELM_VERSION)
        self.assertEqual(source["helm"]["archive_sha256"], cfg.HELM_ARCHIVE_SHA256)
        self.assertEqual(source["helm"]["binary_sha256"], cfg.HELM_BINARY_SHA256)
        self.assertEqual(source["topology"], "SINGLE_OR_MULTI_REPLICA_ON_EXISTING_KUBERNETES")
        self.assertEqual(source["deployment"]["replicas"], {"default": 3, "allowed": [1, 3], "anti_affinity": "required for 3 replicas"})
        self.assertEqual(source["validation_status"], "IMPLEMENTED_PENDING_ACCEPTANCE")
        readme = (PACK / "README.md").read_text()
        self.assertIn("IMPLEMENTED_PENDING_ACCEPTANCE", readme)
        self.assertIn("Traefik", readme)

    def test_service_metadata_dependencies_commands_and_quicklinks(self):
        metadata = ElementTree.parse(BASE / "metainfo.xml").getroot()
        self.assertEqual(metadata.findtext("services/service/name"), "RANCHER")
        self.assertEqual(metadata.findtext("services/service/version"), "2.16.0")
        self.assertEqual(metadata.findtext("services/service/components/component/name"), "RANCHER_SERVER")
        self.assertEqual(metadata.findtext("services/service/components/component/cardinality"), "1")
        self.assertEqual(metadata.findtext("services/service/components/component/category"), "MASTER")
        self.assertEqual(metadata.findtext("services/service/components/component/commandScript/script"), "scripts/server.py")
        self.assertIn("K8S", [item.text for item in metadata.findall("services/service/requiredServices/service")])
        self.assertEqual(metadata.findtext("services/service/components/component/customCommands/customCommand/name"), "VERSION_CHECK")
        self.assertEqual(metadata.findtext("services/service/commandScript/script"), "scripts/service_check.py")
        self.assertEqual(metadata.findtext("services/service/configuration-dependencies/config-type"), "rancher-env")
        self.assertEqual(metadata.findtext("services/service/quickLinksConfigurations/quickLinksConfiguration/fileName"), "quicklinks.json")
        self.assertEqual(metadata.findtext("services/service/themes/theme/fileName"), "theme.json")
        extension = ElementTree.parse(PACK / "extensions/RANCHER/1.0/metainfo.xml").getroot()
        self.assertEqual(extension.findtext("prerequisites/min-stack-versions/stack/name"), "BIGTOP")
        self.assertEqual(extension.findtext("prerequisites/min-stack-versions/stack/version"), "3.3.0")
        quicklink = json.loads((BASE / "quicklinks/quicklinks.json").read_text())
        link = quicklink["configuration"]["links"][0]
        self.assertEqual(quicklink["configuration"]["protocol"]["type"], "https")
        self.assertEqual(link["component_name"], "RANCHER_SERVER")
        self.assertEqual(link["host"]["http_property"], "rancher_hostname")
        self.assertEqual(link["port"]["http_property"], "https_node_port")
        self.assertEqual(link["port"]["http_default_port"], "30443")
        theme = json.loads((BASE / "themes/theme.json").read_text())
        widgets = {item["config"].split("/")[-1]: item["widget"]["type"] for item in theme["configuration"]["widgets"]}
        self.assertEqual(widgets["bootstrap_password"], "password")
        self.assertEqual(widgets["rancher_hostname"], "text-field")

    def test_configuration_types_passwords_and_packages(self):
        config = ElementTree.parse(BASE / "configuration/rancher-env.xml").getroot()
        properties = {item.findtext("name"): item for item in config.findall("property")}
        self.assertEqual(set(properties), {"rancher_hostname", "bootstrap_password", "rancher_replicas", "https_node_port"})
        self.assertEqual(properties["bootstrap_password"].findtext("property-type"), "PASSWORD")
        self.assertFalse(properties["bootstrap_password"].findtext("value"))
        self.assertEqual(properties["bootstrap_password"].findtext("value-attributes/empty-value-valid"), "false")
        self.assertEqual(properties["rancher_replicas"].findtext("value"), "3")
        self.assertEqual(properties["https_node_port"].findtext("value"), "30443")
        self.assertEqual(properties["https_node_port"].findtext("value-attributes/minimum"), "30000")
        self.assertEqual(properties["https_node_port"].findtext("value-attributes/maximum"), "32767")
        metadata = ElementTree.parse(BASE / "metainfo.xml").getroot()
        packages = {item.findtext("name") for item in metadata.findall(
            "services/service/osSpecifics/osSpecific/packages/package")}
        self.assertTrue({"curl", "openssl", "tar", "gzip", "ca-certificates"}.issubset(packages))

    def test_shared_file_sources_and_digests(self):
        shared = json.loads((PACK / "shared-files.json").read_text())
        expected = {
            "observations.py", "managed_runtime.py", "managed_service.py",
            "managed_service_v2.py", "managed_topology.py", "native_config.py",
            "content_formats.py",
        }
        names = {Path(item["source"]).name for item in shared["files"]}
        self.assertEqual(names, expected)
        for item in shared["files"]:
            source = ROOT / item["source"]
            self.assertTrue(source.is_file(), str(source))
            self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), item["digest"])
            self.assertTrue(item["target"].endswith("/" + Path(item["source"]).name))


class RancherConfigurationTests(unittest.TestCase):
    def test_valid_defaults_digest_and_state(self):
        values = cfg.values(parameters())
        final = cfg.finalize(values)
        self.assertEqual(final["rancher_hostname"], HOSTNAME)
        self.assertEqual(final["https_node_port"], 30443)
        self.assertEqual(final["rancher_replicas"], 3)
        self.assertEqual(len(final["configuration_sha256"]), 64)
        self.assertEqual(len(final["bootstrap_password_fingerprint"]), 64)
        state = cfg.application_state(final, "v1.37.4", "2026-12-16T00:00:00Z")
        cfg.applied(final, state)
        self.assertNotIn(PASSWORD, json.dumps(state))
        self.assertNotIn(PASSWORD, final["configuration_sha256"])

    def test_bootstrap_password_is_not_part_of_runtime_digest(self):
        first = cfg.finalize(cfg.values(parameters(bootstrap_password="FirstPassword-2026")))
        second = cfg.finalize(cfg.values(parameters(bootstrap_password="SecondPassword-2026")))
        self.assertEqual(first["configuration_sha256"], second["configuration_sha256"])
        self.assertNotEqual(first["bootstrap_password_fingerprint"],
                            second["bootstrap_password_fingerprint"])
        self.assertNotIn("FirstPassword-2026", first["bootstrap_password_fingerprint"])

    def test_hostname_and_port_changes_change_runtime_digest(self):
        first = cfg.finalize(cfg.values(parameters()))
        other_host = cfg.finalize(cfg.values(parameters(rancher_hostname="rancher2.ambari-cluster.local")))
        other_port = cfg.finalize(cfg.values(parameters(https_node_port=30444)))
        self.assertNotEqual(first["configuration_sha256"], other_host["configuration_sha256"])
        self.assertNotEqual(first["configuration_sha256"], other_port["configuration_sha256"])

    def test_hostname_validation_normalizes_case_and_rejects_unsafe_values(self):
        self.assertEqual(cfg.host("RANCHER.Ambari-Cluster.Local"), HOSTNAME)
        for value in ("", "rancher", "rancher..local", "rancher_local", "192.168.100.103",
                      "-rancher.local", "rancher-.local", "rancher.local.", "a" * 254 + ".local"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    cfg.host(value)

    def test_password_validation(self):
        with self.assertRaises(ValueError):
            cfg.password("")
        with self.assertRaises(ValueError):
            cfg.password("short")
        with self.assertRaises(ValueError):
            cfg.password("A" * 11)
        with self.assertRaises(ValueError):
            cfg.password("Long Enough Password\nInjected")
        with self.assertRaises(ValueError):
            cfg.password("             ")
        self.assertEqual(cfg.password("A" * 12), "A" * 12)
        self.assertEqual(cfg.password("A" * 128), "A" * 128)
        with self.assertRaises(ValueError):
            cfg.password("A" * 129)

    def test_node_port_validation(self):
        self.assertEqual(cfg.node_port("30000"), 30000)
        self.assertEqual(cfg.node_port("32767"), 32767)
        self.assertEqual(cfg.node_port(30443), 30443)
        for value in (29999, 32768, 0, -1, "30443.0", "https", True, None):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    cfg.node_port(value)

    def test_replica_count_validation(self):
        self.assertEqual(cfg.replica_count("1"), 1)
        self.assertEqual(cfg.replica_count(3), 3)
        for value in (0, 2, 4, -1, "3.0", "three", True, None):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    cfg.replica_count(value)

    def test_replica_count_changes_digest(self):
        single = cfg.finalize(cfg.values(parameters(rancher_replicas="1")))
        multi = cfg.finalize(cfg.values(parameters(rancher_replicas="3")))
        self.assertNotEqual(single["configuration_sha256"], multi["configuration_sha256"])

    def test_topology_server_host_validation(self):
        with self.assertRaises(ValueError):
            cfg.values(parameters(server_host=""))
        with self.assertRaises(ValueError):
            cfg.values(parameters(server_host="node2"))
        self.assertEqual(cfg.values(parameters(server_host="NODE2.ambari-cluster.local"))["server_host"], HOST)

    def test_missing_parameters_are_rejected_without_leaking_password(self):
        bad = parameters(bootstrap_password="VerySecretPassword-2026", rancher_hostname="bad name")
        with self.assertRaises(Exception) as context:
            cfg.values(bad)
        self.assertNotIn("VerySecretPassword-2026", str(context.exception))

    def test_applied_rejects_hostname_change(self):
        values = cfg.finalize(cfg.values(parameters()))
        state = cfg.application_state(values, "v1.37.4", "2026-12-16T00:00:00Z")
        changed = cfg.finalize(cfg.values(parameters(rancher_hostname="other.ambari-cluster.local")))
        with self.assertRaises(Exception) as context:
            cfg.applied(changed, state)
        self.assertIn("immutable", str(context.exception))

    def test_applied_rejects_bootstrap_password_change(self):
        values = cfg.finalize(cfg.values(parameters()))
        state = cfg.application_state(values, "v1.37.4", "2026-12-16T00:00:00Z")
        changed = cfg.finalize(cfg.values(parameters(bootstrap_password="OtherPassword-2026")))
        with self.assertRaises(Exception) as context:
            cfg.applied(changed, state)
        self.assertIn("one-time bootstrap", str(context.exception))

    def test_applied_rejects_other_service_or_definition(self):
        values = cfg.finalize(cfg.values(parameters()))
        state = cfg.application_state(values, "v1.37.4", "2026-12-16T00:00:00Z")
        for key, value in (("service", "RANGER"), ("service_definition_version", "2.0")):
            altered = dict(state)
            altered[key] = value
            with self.subTest(key=key):
                with self.assertRaises(Exception):
                    cfg.applied(values, altered)

    def test_applied_accepts_port_change_for_restart(self):
        values = cfg.finalize(cfg.values(parameters()))
        state = cfg.application_state(values, "v1.37.4", "2026-12-16T00:00:00Z")
        changed = cfg.finalize(cfg.values(parameters(https_node_port=30444)))
        cfg.applied(changed, state)
        self.assertNotEqual(changed["configuration_sha256"], state["configuration_sha256"])


class RancherRuntimeHelpersTests(unittest.TestCase):
    def test_kubernetes_version_boundaries(self):
        self.assertTrue(runtime._supported_version((1, 30, 0)))
        self.assertTrue(runtime._supported_version((1, 37, 99)))
        self.assertFalse(runtime._supported_version((1, 29, 9)))
        self.assertFalse(runtime._supported_version((1, 38, 0)))
        self.assertEqual(runtime._parse_version("v1.37.4+rke2r1"), (1, 37, 4))

    def test_deployment_running_and_stopped_contract(self):
        running = {"metadata": {"generation": 2}, "spec": {"replicas": 1},
                   "status": {"availableReplicas": 1, "updatedReplicas": 1, "observedGeneration": 2}}
        self.assertTrue(runtime._deployment_running(running))
        self.assertFalse(runtime._deployment_running(dict(running, status={"availableReplicas": 0})))
        stopped = {"spec": {"replicas": 0}, "status": {}}
        self.assertTrue(runtime._deployment_stopped(stopped))
        self.assertFalse(runtime._deployment_stopped(running))

    def test_pod_ready_and_replica_failure(self):
        pod = {"metadata": {}, "spec": {"nodeName": "node1"},
               "status": {"phase": "Running", "conditions": [{"type": "Ready", "status": "True"}]}}
        self.assertTrue(runtime._pod_ready(pod))
        self.assertFalse(runtime._pod_ready(dict(pod, metadata={"deletionTimestamp": "now"})))
        self.assertFalse(runtime._pod_ready({"status": {"phase": "Pending"}}))

    def test_foreign_resource_filter_ignores_kubernetes_defaults(self):
        resources = [
            {"kind": "ConfigMap", "metadata": {"name": "kube-root-ca.crt"}},
            {"kind": "Secret", "metadata": {"name": "default-token-x"},
             "type": "kubernetes.io/service-account-token"},
        ]
        self.assertIsNone(runtime._foreign_resources(resources))
        self.assertEqual(runtime._foreign_resources(
            resources + [{"kind": "Deployment", "metadata": {"name": "existing"}}]),
            "Deployment/existing")

    def test_replica_nodes_requires_ready_pods_on_distinct_nodes(self):
        pods = {"items": [
            {"metadata": {}, "spec": {"nodeName": "node1"},
             "status": {"phase": "Running", "conditions": [{"type": "Ready", "status": "True"}]}},
            {"metadata": {}, "spec": {"nodeName": "node3"},
             "status": {"phase": "Running", "conditions": [{"type": "Ready", "status": "True"}]}},
            {"metadata": {}, "spec": {"nodeName": "node4"},
             "status": {"phase": "Running", "conditions": [{"type": "Ready", "status": "True"}]}},
        ]}
        with patch.object(runtime, "_kubectl_json", return_value=pods):
            self.assertEqual(runtime._replica_nodes(3), ["node1", "node3", "node4"])
        pods["items"][2]["spec"]["nodeName"] = "node3"
        with patch.object(runtime, "_kubectl_json", return_value=pods):
            with self.assertRaises(runtime.RancherFailure):
                runtime._replica_nodes(3)

    def test_nodeport_conflict_allows_our_service_only(self):
        services = [
            {"metadata": {"namespace": cfg.INGRESS_NAMESPACE, "name": cfg.INGRESS_SERVICE},
             "spec": {"ports": [{"nodePort": 30443}]}},
        ]
        self.assertIsNone(runtime._nodeport_conflict(services, 30443))
        self.assertEqual(runtime._nodeport_conflict(services, 30444), None)
        services.append({"metadata": {"namespace": "other", "name": "svc"},
                         "spec": {"ports": [{"nodePort": 30444}]}})
        self.assertEqual(runtime._nodeport_conflict(services, 30444), "other/svc")

    def test_helm_values_pin_image_and_use_only_https(self):
        values = cfg.finalize(cfg.values(parameters()))
        traefik = runtime.traefik_values(values)
        self.assertEqual(traefik["ingressClass"]["name"], cfg.INGRESS_CLASS)
        self.assertFalse(traefik["ingressClass"]["isDefaultClass"])
        self.assertEqual(traefik["service"]["spec"]["type"], "NodePort")
        self.assertFalse(traefik["ports"]["web"]["enabled"])
        self.assertEqual(traefik["ports"]["websecure"]["nodePort"], 30443)
        self.assertFalse(traefik["providers"]["kubernetesCRD"]["enabled"])
        self.assertFalse(traefik["providers"]["kubernetesGateway"]["enabled"])
        rancher = runtime.rancher_values(values)
        self.assertEqual(rancher["hostname"], HOSTNAME)
        self.assertEqual(rancher["replicas"], 3)
        self.assertEqual(rancher["antiAffinity"], "required")
        self.assertTrue(rancher["privateCA"])
        self.assertEqual(rancher["ingress"]["tls"]["source"], "secret")
        self.assertEqual(rancher["ingress"]["tls"]["secretName"], cfg.TLS_SECRET)
        self.assertEqual(rancher["image"], {"repository": "rancher/rancher-server", "tag": "v2.16.0"})
        self.assertEqual(rancher["bootstrapPassword"], PASSWORD)
        single = cfg.finalize(cfg.values(parameters(rancher_replicas="1")))
        self.assertEqual(runtime.rancher_values(single)["replicas"], 1)
        self.assertEqual(runtime.rancher_values(single)["antiAffinity"], "preferred")

    @unittest.skipUnless(shutil.which("openssl"), "openssl is required")
    def test_generated_certificate_has_expected_hostname(self):
        ca, cert, key = runtime._generate_certificates(HOSTNAME)
        self.assertTrue(runtime._certificate_matches(ca, cert, HOSTNAME))
        self.assertFalse(runtime._certificate_matches(ca, cert, "other.ambari-cluster.local"))
        self.assertIn(b"BEGIN CERTIFICATE", cert)
        self.assertIn(b"BEGIN PRIVATE KEY", key)

    def test_execute_rejects_unknown_action(self):
        with self.assertRaises(ValueError):
            runtime.execute({"action": "rollback", "parameters": parameters()})

    def test_configure_reports_saved_but_not_applied(self):
        old = cfg.finalize(cfg.values(parameters()))
        state = cfg.application_state(old, "v1.37.4", "2026-12-16T00:00:00Z")
        changed = parameters(https_node_port="30444")
        with patch.object(runtime, "_require_platform"), \
                patch.object(runtime, "_kubeconfig"), \
                patch.object(runtime, "_require_supported_kubernetes", return_value="v1.37.4"), \
                patch.object(runtime, "read_state", return_value=state):
            observed = runtime.configure(changed)
        self.assertTrue(observed["configuration_saved"])
        self.assertFalse(observed["configuration_applied"])
        self.assertEqual(observed["applied_configuration_sha256"], old["configuration_sha256"])
        self.assertNotEqual(observed["configuration_sha256"], old["configuration_sha256"])

    def test_configure_rejects_password_change_after_apply(self):
        old = cfg.finalize(cfg.values(parameters()))
        state = cfg.application_state(old, "v1.37.4", "2026-12-16T00:00:00Z")
        with patch.object(runtime, "_require_platform"), \
                patch.object(runtime, "_kubeconfig"), \
                patch.object(runtime, "_require_supported_kubernetes", return_value="v1.37.4"), \
                patch.object(runtime, "read_state", return_value=state):
            with self.assertRaises(Exception) as context:
                runtime.configure(parameters(bootstrap_password="DifferentPassword-2026"))
        self.assertIn("one-time bootstrap", str(context.exception))

    def test_check_rejects_saved_configuration_drift(self):
        old = cfg.finalize(cfg.values(parameters()))
        state = cfg.application_state(old, "v1.37.4", "2026-12-16T00:00:00Z")
        with patch.object(runtime, "_require_platform"), \
                patch.object(runtime, "_kubeconfig"), \
                patch.object(runtime, "_kubectl_path"), \
                patch.object(runtime, "_ensure_tooling"), \
                patch.object(runtime, "read_state", return_value=state), \
                patch.object(runtime, "_require_supported_kubernetes", return_value="v1.37.4"), \
                patch.object(runtime, "_verify_running") as verify:
            with self.assertRaises(runtime.RancherFailure):
                runtime.check(parameters(https_node_port="30444"))
        verify.assert_not_called()

    def test_start_refuses_foreign_namespace_before_changes(self):
        with patch.object(runtime, "_require_platform"), \
                patch.object(runtime, "_kubeconfig"), \
                patch.object(runtime, "_kubectl_path"), \
                patch.object(runtime, "_require_supported_kubernetes", return_value="v1.37.4"), \
                patch.object(runtime, "_node_ip", return_value="192.168.48.4"), \
                patch.object(runtime, "read_state", return_value=None), \
                patch.object(runtime, "_preflight_adoption", side_effect=runtime.RancherFailure("foreign")), \
                patch.object(runtime, "_mark_namespaces") as mark:
            with self.assertRaises(runtime.RancherFailure):
                runtime.start(parameters())
        mark.assert_not_called()

    def test_start_installs_releases_and_writes_state_after_verification(self):
        runtime_observed = {
            "rancher_version": "v2.16.0", "deployment": {"desired": 1, "available": 1},
            "helm": {"rancher_chart": "rancher-2.16.0"},
            "ingress": {"https_node_port": 30443}, "node_ip": "192.168.48.4",
            "replicas": 3, "replica_nodes": ["node1", "node3", "node4"],
            "api_ping": "pong",
        }
        with patch.object(runtime, "_require_platform"), \
                patch.object(runtime, "_kubeconfig"), \
                patch.object(runtime, "_kubectl_path"), \
                patch.object(runtime, "_require_supported_kubernetes", return_value="v1.37.4"), \
                patch.object(runtime, "_node_ip", return_value="192.168.48.4"), \
                patch.object(runtime, "read_state", return_value=None), \
                patch.object(runtime, "_preflight_adoption"), \
                patch.object(runtime, "_mark_namespaces"), \
                patch.object(runtime, "_list", return_value=[]), \
                patch.object(runtime, "_ensure_tls"), \
                patch.object(runtime, "_ensure_tooling"), \
                patch.object(runtime, "_bootstrap_value", side_effect=[None, PASSWORD]), \
                patch.object(runtime, "_helm_upgrade") as helm, \
                patch.object(runtime, "_wait_verify", return_value=runtime_observed), \
                patch.object(runtime, "_write_state") as write_state:
            observed = runtime.start(parameters())
        self.assertEqual(helm.call_count, 2)
        self.assertEqual(observed["software_version"], "v2.16.0")
        write_state.assert_called_once()
        self.assertEqual(write_state.call_args[0][0]["configuration_sha256"],
                         cfg.configuration_digest(cfg.finalize(cfg.values(parameters()))))

    def test_stop_scales_rancher_only_after_confirmation(self):
        deployment = {"spec": {"replicas": 1}, "status": {"availableReplicas": 1}}
        stopped = {"spec": {"replicas": 0}, "status": {}}
        namespace = {"metadata": {"labels": {cfg.OWNER_LABEL: cfg.OWNER_LABEL_VALUE}}}
        with patch.object(runtime, "_kubeconfig"), \
                patch.object(runtime, "_get", side_effect=[namespace, deployment, stopped]), \
                patch.object(runtime, "_deployment_stopped", return_value=True), \
                patch.object(runtime, "_kubectl"):
            observed = runtime.stop(parameters())
        self.assertTrue(observed["stopped"])
        self.assertTrue(observed["deployment_exists"])

    def test_status_fails_when_deployment_is_not_running(self):
        namespace = {"metadata": {"labels": {cfg.OWNER_LABEL: cfg.OWNER_LABEL_VALUE}}}
        with patch.object(runtime, "_kubeconfig"), \
                patch.object(runtime, "_get", side_effect=[namespace, {"spec": {"replicas": 0}, "status": {}}]):
            with self.assertRaises(runtime.RancherFailure):
                runtime.status(parameters())

    def test_main_records_unresolved_without_password(self):
        # The runtime main writes a bounded observation and exits 1 on failure.
        # The helper is exercised through execute; this test covers redaction.
        self.assertEqual(runtime._redact("command failed " + PASSWORD, [PASSWORD]),
                         "command failed [redacted]")


if __name__ == "__main__":
    unittest.main()

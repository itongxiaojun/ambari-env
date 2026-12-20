"""
Licensed to the Apache Software Foundation (ASF) under one
or more contributor license agreements.  See the NOTICE file
distributed with this work for additional information
regarding copyright ownership.  The ASF licenses this file
to you under the Apache License, Version 2.0 (the
"License"); you may not use this file except in compliance
with the License.  You may obtain a copy of the License at
http://www.apache.org/licenses/LICENSE-2.0
Unless required by applicable law or agreed to in writing,
software distributed under the License is distributed on an
"AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
KIND, either express or implied.  See the License for the
specific language governing permissions and limitations
under the License.
"""

import hashlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "mpacks/haiplatform"
BASE = PACK / "extensions/HAIPLATFORM/1.0/services/HAIPLATFORM"
SCRIPTS = BASE / "package/scripts"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))

import haiplatform_config as cfg  # noqa: E402


def load_runtime():
    spec = importlib.util.spec_from_file_location(
        "haiplatform_runtime_test", str(SCRIPTS / "runtime.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runtime = load_runtime()


def temp_directory():
    base = "/private/tmp" if Path("/private/tmp").is_dir() else None
    return tempfile.TemporaryDirectory(dir=base)

HOST = "node1.ambari-cluster.local"
SECRETS = {
    "postgres_password": "PgPass0123456789",
    "redis_password": "RedisPass0123456789",
    "admin_token": "AdminToken0123456789",
    "bff_admin_token": "BffToken0123456789",
}
KUBECONFIG = "apiVersion: v1\nclusters:\n- cluster:\n    server: https://192.168.48.4:6443\n  name: c\nusers:\n- name: u\ncontexts:\n- name: x\n"


def parameters(**overrides):
    values = {
        "component": "server",
        "hostname": HOST,
        "server_hosts": HOST,
        "server_address": "192.168.48.3",
        "ingress_host": "haiplatform.local",
        "shared_fs_root": "/mnt/juicefs",
        "kubeconfig_path": "/etc/kubernetes/admin.conf",
        "http_port": "28190",
        "studio_port": "28191",
        "postgres_port": "35432",
        "redis_port": "36379",
        "postgres_user": "root",
        "admin_user": "haiadmin",
        "admin_uid": "10020",
        "training_group": "training",
        "jupyter_group": "jupyter_cpu",
        "training_nodes": "",
        "jupyter_nodes": "",
        "manager_nodes": "",
        "node_gpus": "0",
        "has_rdma_hca_resource": "0",
        "task_namespace": "hai-platform",
        "mars_prefix": "hai",
        "image_ref": cfg.IMAGE_REF,
        "train_image": "",
        "docker_url": "",
        "compose_url": "",
        "registry_mirrors": "",
        "insecure_registries": "192.168.100.103:8083",
        "native_configs": {"schema_version": 1, "types": {}},
    }
    values.update(SECRETS)
    values.update(overrides)
    return values


def settings(**overrides):
    return cfg.parse_parameters(parameters(**overrides))


def request(action, **overrides):
    return {
        "schema_version": 1,
        "definition_snapshot": "a" * 64,
        "execution_id": "12345678-1234-4234-8234-123456789abc",
        "task_id": 5,
        "action": action,
        "parameters": parameters(**overrides),
    }


def property_values(name):
    root = ElementTree.parse(str(BASE / "configuration" / (name + ".xml"))).getroot()
    return {item.findtext("name"): item for item in root.findall("property")}


class HAIplatformMetadataTests(unittest.TestCase):
    def test_package_metadata_and_release_index(self):
        mpack = json.loads((PACK / "mpack.json").read_text())
        source = json.loads((PACK / "source.json").read_text())
        release = json.loads((ROOT / "release.json").read_text())["packs"]
        self.assertEqual(mpack["schema_version"], 1)
        self.assertEqual(mpack["type"], "full-release")
        self.assertEqual(mpack["name"], "haiplatform")
        self.assertEqual(mpack["version"], cfg.PACKAGE_VERSION)
        self.assertEqual(mpack["artifacts"][0]["type"], "extension-definitions")
        self.assertEqual(mpack["dependencies"], [])
        self.assertEqual(release["haiplatform"],
                         {"path": "mpacks/haiplatform", "version": cfg.PACKAGE_VERSION})
        self.assertEqual(source["service"], "HAIPLATFORM")
        self.assertEqual(source["extension"], "HAIPLATFORM/1.0")
        self.assertEqual(source["component"], "HAIPLATFORM_SERVER")
        self.assertEqual(source["software_license"], "LGPL-3.0-only")
        self.assertFalse(source["redistributes_software"])
        self.assertEqual(source["image"]["digest"], cfg.IMAGE_DIGEST)
        self.assertEqual(source["image"]["ref"], cfg.IMAGE_REF)
        self.assertEqual(source["image"]["tag"], "7589fb1")
        self.assertEqual(source["source_commit"], cfg.SOURCE_COMMIT)
        self.assertEqual(source["docker"]["sha256"], cfg.DOCKER_SHA256)
        self.assertEqual(source["compose"]["sha256"], cfg.COMPOSE_SHA256)
        self.assertEqual(source["validation_status"], "IMPLEMENTED_PENDING_ACCEPTANCE")
        self.assertFalse(source["reference_repository"]["service_present"])

    def test_service_and_extension_metadata(self):
        root = ElementTree.parse(str(BASE / "metainfo.xml")).getroot()
        service = root.find("services/service")
        self.assertEqual(service.findtext("name"), "HAIPLATFORM")
        self.assertEqual(service.findtext("version"), "1.0.0")
        components = {item.findtext("name"): item for item in
                      service.findall("components/component")}
        self.assertEqual(set(components), {"HAIPLATFORM_SERVER"})
        component = components["HAIPLATFORM_SERVER"]
        self.assertEqual(component.findtext("cardinality"), "1")
        self.assertEqual(component.findtext("category"), "MASTER")
        self.assertEqual(component.findtext("commandScript/script"), "scripts/server.py")
        commands = [item.findtext("name") for item in
                    component.findall("customCommands/customCommand")]
        self.assertEqual(commands, ["VERSION_CHECK"])
        self.assertEqual(service.findtext("commandScript/script"), "scripts/service_check.py")
        deps = [item.text for item in service.findall("configuration-dependencies/config-type")]
        self.assertEqual(deps, ["haiplatform-env"])
        self.assertEqual(service.findtext("restartRequiredAfterChange"), "true")
        extension = ElementTree.parse(
            str(PACK / "extensions/HAIPLATFORM/1.0/metainfo.xml")).getroot()
        stack = extension.find("prerequisites/min-stack-versions/stack")
        self.assertEqual(stack.findtext("name"), "REDOOP")
        self.assertEqual(stack.findtext("version"), "9.2.0")

    def test_environment_theme_and_quicklinks(self):
        props = property_values("haiplatform-env")
        self.assertEqual(len(props), 30)
        self.assertEqual(props["http_port"].findtext("value"), "28190")
        self.assertEqual(props["studio_port"].findtext("value"), "28191")
        self.assertEqual(props["shared_fs_root"].findtext("value"), "/mnt/juicefs")
        for secret in SECRETS:
            self.assertEqual(props[secret].findtext("property-type"), "PASSWORD")
            self.assertFalse(props[secret].findtext("value"))
            self.assertEqual(props[secret].find("value-attributes/type").text, "password")
        self.assertNotEqual(props["image_ref"].findtext("value"), "")
        self.assertIn("sha256:", props["image_ref"].findtext("value"))
        theme = json.loads((BASE / "themes/theme.json").read_text())
        placed = {item["config"] for item in theme["configuration"]["placement"]["configs"]}
        self.assertEqual(placed, {"haiplatform-env/" + name for name in props})
        widgets = {item["config"]: item["widget"]["type"]
                   for item in theme["configuration"]["widgets"]}
        for secret in SECRETS:
            self.assertEqual(widgets["haiplatform-env/" + secret], "password")
        links = json.loads((BASE / "quicklinks/quicklinks.json").read_text())
        self.assertEqual(links["configuration"]["links"][0]["port"]["http_property"],
                         "studio_port")
        self.assertEqual(links["configuration"]["links"][0]["component_name"],
                         "HAIPLATFORM_SERVER")

    def test_shared_file_digests_match_repository(self):
        manifest = json.loads((PACK / "shared-files.json").read_text())
        self.assertEqual(len(manifest["files"]), 8)
        for item in manifest["files"]:
            with self.subTest(source=item["source"]):
                self.assertEqual(
                    hashlib.sha256((ROOT / item["source"]).read_bytes()).hexdigest(),
                    item["digest"])


class HAIplatformConfigurationTests(unittest.TestCase):
    def test_defaults_and_derived_paths(self):
        current = settings()
        self.assertEqual(current["server_host"], HOST)
        self.assertEqual(current["platform_path"], "/mnt/juicefs/hai-platform")
        self.assertEqual(current["workspace_path"], "/mnt/juicefs/hai-platform/workspace")
        self.assertEqual(current["training_nodes"], [HOST])
        self.assertEqual(current["manager_nodes"], [HOST])
        self.assertEqual(current["jupyter_nodes"], [])
        self.assertEqual(current["jupyter_group_env"], "")
        self.assertEqual(current["image_ref"], cfg.IMAGE_REF)
        self.assertEqual(current["train_image"], cfg.IMAGE_REF)
        self.assertTrue(current["has_rdma_hca_resource"] is False)
        self.assertEqual(current["http_port"], 28190)
        self.assertEqual(current["studio_port"], 28191)
        self.assertEqual(current["postgres_port"], 35432)
        self.assertEqual(current["redis_port"], 36379)

        with_jupyter = settings(training_nodes="node1.ambari-cluster.local",
                                jupyter_nodes="node2.ambari-cluster.local",
                                manager_nodes="node2.ambari-cluster.local",
                                node_gpus="2")
        self.assertEqual(with_jupyter["jupyter_group_env"], "jupyter_cpu")
        self.assertEqual(with_jupyter["manager_nodes"], ["node2.ambari-cluster.local"])
        self.assertEqual(with_jupyter["node_gpus"], 2)

    def test_rendered_files_and_digest(self):
        current = settings(jupyter_nodes="node2.ambari-cluster.local",
                           training_nodes="node1.ambari-cluster.local")
        files, digest = cfg.render_configuration(current, "b" * 64)
        self.assertEqual(sorted(files), ["docker-compose.yaml", "init.sql", "override.toml"])
        self.assertRegex(digest, r"^[0-9a-f]{64}$")
        self.assertEqual(files, cfg.render_configuration(current, "b" * 64)[0])
        self.assertIn("[database.postgres.primary]", files["override.toml"])
        self.assertIn("host = '192.168.48.3'", files["override.toml"])
        self.assertIn("port = 35432", files["override.toml"])
        self.assertIn("password = '" + SECRETS["postgres_password"] + "'",
                      files["override.toml"])
        self.assertIn("api_server = '192.168.48.3:28190'", files["override.toml"])
        self.assertIn("manager_nodes = ['node1.ambari-cluster.local']",
                      files["override.toml"])
        self.assertIn("kubeconfig = '/mnt/juicefs/hai-platform/kubeconfig:/root/.kube'",
                      files["override.toml"])
        self.assertIn("external = 'hai-platform-external'", files["override.toml"])
        self.assertIn("shared_node_group_prefix = 'jupyter_cpu'", files["override.toml"])
        self.assertIn("'marsv2-scripts-{task.id}:suspend_helper.py'", files["init.sql"])
        self.assertIn("'/mnt/juicefs/hai-platform/workspace/{user.user_name}'", files["init.sql"])
        self.assertIn("'bff_admin', '" + SECRETS["bff_admin_token"] + "'", files["init.sql"])
        self.assertIn("'haiadmin', '" + SECRETS["admin_token"] + "'", files["init.sql"])
        self.assertIn("('node2.ambari-cluster.local', 0, 'gpu', 'training', 'jupyter_cpu', 'A')",
                      files["init.sql"])
        self.assertIn("http://192.168.48.3:28190", files["init.sql"])
        self.assertIn("ws://192.168.48.3:28191", files["init.sql"])
        self.assertNotIn(SECRETS["postgres_password"], files["init.sql"])
        self.assertIn(SECRETS["postgres_password"], files["docker-compose.yaml"])
        self.assertIn(cfg.DOCKER_CONFIG_LABEL + '"', files["docker-compose.yaml"])
        self.assertIn('"0.0.0.0:28190:80"', files["docker-compose.yaml"])
        self.assertIn('"0.0.0.0:28191:8080"', files["docker-compose.yaml"])
        self.assertIn('"0.0.0.0:35432:5432"', files["docker-compose.yaml"])
        self.assertIn('"0.0.0.0:36379:6379"', files["docker-compose.yaml"])
        self.assertIn('JUPYTER_GROUP: "jupyter_cpu"', files["docker-compose.yaml"])
        self.assertIn('HAI_SERVER_ADDR: "192.168.48.3:28190"', files["docker-compose.yaml"])
        self.assertIn('BFF_ADDR: "192.168.48.3:28191"', files["docker-compose.yaml"])

    def test_no_jupyter_group_environment(self):
        current = settings()
        files, _ = cfg.render_configuration(current, "b" * 64)
        self.assertIn('JUPYTER_GROUP: ""', files["docker-compose.yaml"])
        self.assertIn("shared_node_group_prefix = ''", files["override.toml"])
        self.assertNotIn("('public', 'jupyter:", files["init.sql"])

    def test_reject_invalid_configuration(self):
        rejected = [
            {"server_address": ""}, {"server_address": "127.0.0.1"},
            {"server_address": "http://192.168.48.3"},
            {"hostname": "node2.ambari-cluster.local"},
            {"server_hosts": "node1.ambari-cluster.local,node2.ambari-cluster.local"},
            {"http_port": "0"}, {"http_port": "65536"}, {"http_port": "abc"},
            {"studio_port": "28190"}, {"postgres_port": "28190"},
            {"ingress_host": "192.168.48.3"}, {"ingress_host": "bad host"},
            {"shared_fs_root": "/tmp"}, {"shared_fs_root": "/mnt"},
            {"kubeconfig_path": "relative"},
            {"postgres_user": "bad user"},
            {"admin_user": "bff_admin"}, {"admin_uid": "10000"},
            {"training_nodes": "bad host"},
            {"training_nodes": "node1.ambari-cluster.local,node1.ambari-cluster.local"},
            {"training_nodes": "node1.ambari-cluster.local",
             "jupyter_nodes": "node1.ambari-cluster.local"},
            {"jupyter_nodes": "node2.ambari-cluster.local", "jupyter_group": ""},
            {"jupyter_group": "training"},
            {"node_gpus": "65"}, {"node_gpus": "-1"},
            {"has_rdma_hca_resource": "sometimes"},
            {"task_namespace": "Bad_Namespace"}, {"mars_prefix": "Bad_Prefix"},
            {"image_ref": "registry.example/hai-platform:latest"},
            {"image_ref": "registry.example/hai-platform@sha256:abc"},
            {"train_image": "registry.example/hai-platform:latest"},
            {"docker_url": "ftp://example.test/docker.tgz"},
            {"compose_url": "https://user:pass@example.test/compose"},
            {"registry_mirrors": "http://mirror.example.test"},
            {"registry_mirrors": "https://a.example,https://a.example"},
            {"registry_mirrors": "https://a.example,https://b.example,https://c.example,"
                                 "https://d.example,https://e.example,https://f.example"},
            {"insecure_registries": "http://192.168.100.103:8083"},
            {"insecure_registries": "192.168.100.103:8083,192.168.100.103:8083"},
            {"postgres_password": "short"},
            {"postgres_password": "A" * 16, "redis_password": "A" * 16,
             "admin_token": "B" * 16, "bff_admin_token": "C" * 16},
            {"postgres_password": "bad 'quote' 1234"},
            {"component": "unexpected"},
        ]
        for change in rejected:
            with self.subTest(change=change), self.assertRaises(cfg.ConfigurationError):
                cfg.parse_parameters(parameters(**change))

    def test_accepts_valid_overrides(self):
        current = settings(
            server_address="node1.ambari-cluster.local",
            ingress_host="hai.example.test",
            shared_fs_root="/data/shared",
            http_port="18090", studio_port="18091",
            postgres_port="15432", redis_port="16379",
            has_rdma_hca_resource="true",
            image_ref="mirror.example.test:5000/hai/platform@sha256:" + "c" * 64,
            train_image="mirror.example.test:5000/hai/train@sha256:" + "d" * 64,
            docker_url="https://mirror.example.test/docker-29.7.2.tgz",
            compose_url="https://mirror.example.test/docker-compose",
            registry_mirrors="https://mirror.example.test,https://mirror2.example.test",
            jupyter_nodes="node3.ambari-cluster.local",
            jupyter_group="jupyter_gpu",
        )
        self.assertEqual(current["platform_path"], "/data/shared/hai-platform")
        self.assertTrue(current["has_rdma_hca_resource"] is True)
        self.assertEqual(current["registry_mirrors"],
                         ["https://mirror.example.test", "https://mirror2.example.test"])
        self.assertEqual(current["manager_nodes"], [HOST])


class HAIplatformRuntimeTests(unittest.TestCase):
    def _temp_settings(self, temp):
        current = settings()
        current["shared_fs_root"] = temp
        current["platform_path"] = temp + "/hai-platform"
        current["workspace_path"] = current["platform_path"] + "/workspace"
        current["log_path"] = current["platform_path"] + "/log"
        current["db_path"] = current["platform_path"] + "/db"
        current["redis_path"] = current["platform_path"] + "/redis"
        current["kubeconfig_bundle_dir"] = current["platform_path"] + "/kubeconfig"
        current["kubeconfig_copy"] = current["kubeconfig_bundle_dir"] + "/config"
        return current

    def _patch_paths(self, root):
        return patch.multiple(
            cfg,
            CONFIG_ROOT=root + "/config",
            OVERRIDE_FILE=root + "/config/override.toml",
            INIT_SQL_FILE=root + "/config/init.sql",
            COMPOSE_FILE_PATH=root + "/config/docker-compose.yaml",
            STATE_DIR=root + "/state",
            INSTALL_RECEIPT=root + "/state/install.json",
            START_MARKER=root + "/state/started.json",
            LOG_DIR=root + "/log",
            KUBE_MANIFEST=root + "/config/kube-apply.yaml",
            CACHE_DIR=root + "/cache",
            DOCKER_CONFIG_DIR=root + "/config/docker",
            CONTAINERD_ROOT=root + "/state/containerd",
            CONTAINERD_STATE_DIR=root + "/run/containerd",
            CONTAINERD_CONFIG=root + "/config/containerd.toml",
            CONTAINERD_UNIT=root + "/systemd/ambari-haiplatform-containerd.service",
            CONTAINERD_OWNERSHIP_MARKER=root + "/state/containerd-owner.json",
            CONTAINERD_APPLIED_HASH=root + "/state/containerd-applied.sha256",
            DOCKER_DAEMON_CONFIG=root + "/config/docker/daemon.json",
            DOCKER_OWNERSHIP_MARKER=root + "/state/docker-owner.json",
            DOCKER_APPLIED_HASH=root + "/state/docker-applied.sha256",
        )

    def test_kube_manifest_and_node_validation(self):
        current = settings(task_namespace="haiplatform",
                           training_nodes="node1.ambari-cluster.local,node3.ambari-cluster.local",
                           manager_nodes="node1.ambari-cluster.local")
        manifest = runtime.kube_manifest_text(current)
        self.assertIn("kind: Namespace", manifest)
        self.assertIn("name: haiplatform", manifest)
        self.assertIn("kind: ClusterRoleBinding", manifest)
        self.assertIn("name: default", manifest)
        nodes = {"items": [
            {"metadata": {"name": "node1.ambari-cluster.local"},
             "status": {"conditions": [{"type": "Ready", "status": "True"}]}},
            {"metadata": {"name": "node3.ambari-cluster.local"},
             "status": {"conditions": [{"type": "Ready", "status": "True"}]}}
        ]}
        with temp_directory() as temp:
            current["kubeconfig_bundle_dir"] = temp + "/bundle"
            with self._patch_paths(temp):
                os.makedirs(current["kubeconfig_bundle_dir"], exist_ok=True)
                with patch.object(runtime, "kubectl",
                                  side_effect=["", json.dumps(nodes)]) as mocked:
                    result = runtime.ensure_kube_access(current)
                self.assertEqual(result["namespace"], "haiplatform")
                self.assertEqual(result["nodes"], ["node1.ambari-cluster.local",
                                                   "node3.ambari-cluster.local"])
                self.assertEqual(mocked.call_count, 2)
                self.assertEqual(Path(cfg.KUBE_MANIFEST).stat().st_mode & 0o777, 0o600)
                nodes["items"][1]["status"]["conditions"][0]["status"] = "False"
                with patch.object(runtime, "kubectl",
                                  side_effect=["", json.dumps(nodes)]):
                    with self.assertRaises(RuntimeError):
                        runtime.ensure_kube_access(current)
                nodes["items"] = []
                with patch.object(runtime, "kubectl",
                                  side_effect=["", json.dumps(nodes)]):
                    with self.assertRaises(RuntimeError):
                        runtime.ensure_kube_access(current)

    def test_docker_configuration_and_unit(self):
        current = settings(registry_mirrors="https://mirror.example.test")
        profile = runtime.docker_configuration(current)
        self.assertEqual(profile["data-root"], cfg.STATE_DIR + "/docker")
        self.assertTrue(profile["features"]["containerd-snapshotter"])
        self.assertEqual(profile["storage-driver"], "native")
        self.assertEqual(profile["registry-mirrors"], ["https://mirror.example.test"])
        self.assertEqual(profile["insecure-registries"], ["192.168.100.103:8083"])
        _, digest = runtime.docker_profile(current)
        self.assertRegex(digest, r"^[0-9a-f]{64}$")
        unit = runtime.docker_unit_text()
        self.assertIn("Ambari HAIPLATFORM management pack", unit)
        self.assertIn("--config-file=" + cfg.DOCKER_DAEMON_CONFIG, unit)
        self.assertIn("--host=" + cfg.DOCKER_HOST, unit)
        self.assertIn("--containerd=" + cfg.CONTAINERD_SOCKET, unit)
        self.assertIn("Requires=ambari-haiplatform-containerd.service", unit)
        self.assertNotIn("/etc/docker/daemon.json", unit)
        containerd = runtime.containerd_unit_text()
        self.assertIn("ExecStart=" + cfg.DOCKER_BIN_DIR + "/containerd --config " + cfg.CONTAINERD_CONFIG,
                      containerd)
        self.assertIn("containerd.grpc.v1.cri", runtime.containerd_configuration_text())
        self.assertIn("address = '" + cfg.CONTAINERD_SOCKET + "'",
                      runtime.containerd_configuration_text())
        self.assertIn("snapshotter = \"native\"", runtime.containerd_configuration_text())

    def test_kubeconfig_validation(self):
        with temp_directory() as temp:
            path = Path(temp) / "kubeconfig"
            path.write_text(KUBECONFIG)
            self.assertEqual(runtime.validate_kubeconfig(path),
                             hashlib.sha256(KUBECONFIG.encode()).hexdigest())
            path.write_text("not a kubeconfig")
            with self.assertRaises(RuntimeError):
                runtime.validate_kubeconfig(path)
            path.unlink()
            with self.assertRaises(RuntimeError):
                runtime.validate_kubeconfig(path)

    @patch("os.chown", lambda *args, **kwargs: None)
    def test_write_configuration_protects_files_and_detects_kubeconfig(self):
        with temp_directory() as temp:
            current = self._temp_settings(temp)
            source = Path(temp) / "admin.conf"
            source.write_text(KUBECONFIG)
            current["kubeconfig_path"] = str(source)
            # write_configuration uses cfg.OVERRIDE_FILE / INIT_SQL_FILE / COMPOSE_FILE_PATH
            # and cfg.render_configuration embeds cfg.INIT_SQL_FILE into the compose file.
            with self._patch_paths(temp):
                written = runtime.write_configuration(current)
                self.assertRegex(written["configuration_sha256"], r"^[0-9a-f]{64}$")
                self.assertEqual(written["files"], ["override.toml", "init.sql", "docker-compose.yaml"])
                for path in (current["kubeconfig_copy"], cfg.OVERRIDE_FILE,
                             cfg.INIT_SQL_FILE, cfg.COMPOSE_FILE_PATH):
                    self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
                self.assertIn(SECRETS["postgres_password"],
                              Path(cfg.OVERRIDE_FILE).read_text())
                self.assertNotIn(SECRETS["postgres_password"],
                                 written["configuration_sha256"])
                files, digest, _ = runtime.expected_configuration(current)
                self.assertEqual(digest, written["configuration_sha256"])
                source.write_text(KUBECONFIG + "\n# changed\n")
                _, changed_digest, _ = runtime.expected_configuration(current)
                self.assertNotEqual(changed_digest, digest)
                with patch.object(runtime, "ensure_platform_layout", lambda s: None):
                    # The destination copy is only updated by write_configuration; the
                    # expected digest is computed from the source kubeconfig.
                    pass

    @patch("os.chown", lambda *args, **kwargs: None)
    def test_install_receipt_and_preflight(self):
        with temp_directory() as temp:
            current = self._temp_settings(temp)
            with self._patch_paths(temp):
                os.makedirs(cfg.STATE_DIR, exist_ok=True)
                receipt = {
                    "schema_version": 1, "name": "haiplatform",
                    "package_version": cfg.PACKAGE_VERSION,
                    "software_version": cfg.SOFTWARE_VERSION,
                    "image_ref": current["image_ref"],
                    "image_id": "sha256:" + "a" * 64,
                    "platform_path": current["platform_path"],
                    "server_host": current["server_host"],
                }
                runtime.write_json(cfg.INSTALL_RECEIPT, receipt)
                self.assertEqual(runtime.installed_receipt()["image_id"],
                                 "sha256:" + "a" * 64)
                self.assertTrue(runtime.preflight_receipt_consistency(current, receipt))
                changed = dict(current, image_ref="mirror.example/hai@sha256:" + "b" * 64)
                with self.assertRaises(cfg.ConfigurationError):
                    runtime.preflight_receipt_consistency(changed, receipt)
                changed = dict(current, platform_path="/data/shared/hai-platform")
                with self.assertRaises(cfg.ConfigurationError):
                    runtime.preflight_receipt_consistency(changed, receipt)
                changed = dict(current, server_host="node2.ambari-cluster.local")
                with self.assertRaises(cfg.ConfigurationError):
                    runtime.preflight_receipt_consistency(changed, receipt)

    def test_container_helpers_and_ports(self):
        info = {"running": True, "ports": {"80/tcp": [{"HostPort": "28190"}]}}
        self.assertTrue(runtime.container_owns_port(info, 28190))
        self.assertFalse(runtime.container_owns_port(info, 28191))
        self.assertFalse(runtime.container_owns_port({"running": False, "ports": info["ports"]},
                                                     28190))
        with patch.object(runtime, "port_in_use", lambda port: port == 28191):
            with self.assertRaises(RuntimeError):
                runtime.check_ports(settings(), info)
        with patch.object(runtime, "port_in_use", lambda port: port in (28190, 28191)):
            with self.assertRaises(RuntimeError):
                runtime.check_ports(settings(), info)
        info["ports"]["8080/tcp"] = [{"HostPort": "28191"}]
        with patch.object(runtime, "port_in_use", lambda port: port in (28190, 28191)):
            runtime.check_ports(settings(), info)

    def test_http_probes(self):
        statuses = {"/": 200, "/query/": 404, "/operating/": 404,
                    "/ugc/": 404, "/monitor_v2/": 404}
        with patch.object(runtime, "wait_for_http", lambda host, port, path, timeout=10: statuses[path]):
            with patch.object(runtime, "tcp_reachable", lambda host, port, timeout=4: True):
                probe = runtime.probe_service(settings())
        self.assertEqual(probe["studio_status"], 200)
        self.assertEqual(probe["api_status"]["/query/"], 404)
        statuses["/query/"] = 503
        with patch.object(runtime, "wait_for_http", lambda host, port, path, timeout=10: statuses[path]):
            with patch.object(runtime, "tcp_reachable", lambda host, port, timeout=4: True):
                with self.assertRaises(runtime.CheckFailure):
                    runtime.probe_service(settings())

    def test_start_marker_and_container_info(self):
        with temp_directory() as temp:
            current = self._temp_settings(temp)
            current["_config_digest"] = "f" * 64
            with self._patch_paths(temp):
                os.makedirs(cfg.STATE_DIR, exist_ok=True)
                marker = runtime.write_start_marker(
                    current, {"id": "container-id"},
                    {"image_id": "sha256:" + "a" * 64})
                self.assertEqual(marker["applied_config_sha256"], "f" * 64)
                self.assertEqual(runtime.read_json(cfg.START_MARKER)["container_id"], "container-id")
                with patch.object(runtime, "docker_cli", lambda *args, **kwargs: (
                        0, "cid|sha256:img|true|{\"ambari.haiplatform.config_sha256\": \""
                           + "f" * 64 + "\"}|{\"80/tcp\": [{\"HostPort\": \"28190\"}]}", "")):
                    info = runtime.container_info(current)
                self.assertTrue(info["running"])
                self.assertEqual(info["labels"][cfg.DOCKER_CONFIG_LABEL], "f" * 64)

    def test_main_reports_unresolved_without_secret_leak(self):
        bad = parameters(postgres_password="ShortSecret")
        bad["redis_password"] = "R" * 16
        bad["admin_token"] = "A" * 16
        bad["bff_admin_token"] = "B" * 16
        value = request("status")
        value["parameters"] = bad
        with temp_directory() as temp:
            source = Path(temp) / "request.json"
            destination = Path(temp) / "result.json"
            source.write_text(json.dumps(value))
            with patch.object(sys, "argv", ["runtime.py", str(source), str(destination)]):
                with self.assertRaises(SystemExit):
                    runtime.main()
            result = json.loads(destination.read_text())
            self.assertEqual(result["outcome"], "UNRESOLVED")
            text = json.dumps(result)
            self.assertNotIn("ShortSecret", text)
            self.assertIn("postgres_password", text)


if __name__ == "__main__":
    unittest.main()

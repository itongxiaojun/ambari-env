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

import contextlib
import copy
import hashlib
import importlib.util
import io
import json
import tarfile
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "mpacks/jumpserver"
BASE = PACK / "extensions/JUMPSERVER/1.0/services/JUMPSERVER"
SCRIPTS = BASE / "package/scripts"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))

import jumpserver_config as cfg  # noqa: E402


def load_runtime():
    spec = importlib.util.spec_from_file_location(
        "jumpserver_runtime_test", str(SCRIPTS / "runtime.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runtime = load_runtime()

HOST = "node1.ambari-cluster.local"
DATA_HOST = "node4.ambari-cluster.local"
SECRET_KEY = "A" * 40
BOOTSTRAP_TOKEN = "B" * 24
DB_PASSWORD = "C" * 20
REDIS_PASSWORD = "D" * 20
SECRETS = (SECRET_KEY, BOOTSTRAP_TOKEN, DB_PASSWORD, REDIS_PASSWORD)


def property_value(name, property_name="content"):
    root = ElementTree.parse(str(BASE / "configuration" / (name + ".xml"))).getroot()
    for prop in root.findall("property"):
        if prop.findtext("name") == property_name:
            return prop.findtext("value") or ""
    raise AssertionError("property missing: " + property_name)


DEFAULT_CONF = property_value("jumpserver-conf")


def parameters(**overrides):
    values = {
        "component": "server",
        "hostname": HOST,
        "server_hosts": HOST,
        "data_host": DATA_HOST,
        "http_port": "80",
        "https_port": "0",
        "ssh_port": "2222",
        "web_proxy_port": "5001",
        "db_expose_host": "0.0.0.0",
        "db_expose_port": "25432",
        "redis_expose_port": "26379",
        "volume_dir": "/var/lib/ambari-jumpserver/data",
        "data_volume_dir": "/var/lib/ambari-jumpserver/data",
        "docker_dir": "/var/lib/ambari-jumpserver/docker",
        "image_pull_prefix": "",
        "registry_mirrors": "",
        "installer_url": "",
        "docker_url": "",
        "compose_url": "",
        "secret_key": SECRET_KEY,
        "bootstrap_token": BOOTSTRAP_TOKEN,
        "db_password": DB_PASSWORD,
        "redis_password": REDIS_PASSWORD,
        "native_configs": {
            "schema_version": 1,
            "types": {"jumpserver-conf": {"content": DEFAULT_CONF}},
        },
    }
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


def response(status=200, body=b"", headers=None):
    return runtime._Response(status, headers or {}, body)


def receipt_for(value):
    return {
        "schema_version": 1,
        "name": "jumpserver",
        "software_version": cfg.SOFTWARE_VERSION,
        "installer_sha256": cfg.INSTALLER_SHA256,
        "installer_version": cfg.INSTALLER_VERSION,
        "docker_version": cfg.DOCKER_VERSION,
        "compose_version": cfg.COMPOSE_VERSION,
        "volume_dir": value["volume_dir"],
        "docker_dir": value["docker_dir"],
        "images": {image: "sha256:" + ("a" * 64) for image in cfg.APP_IMAGE_REFS},
    }


def data_receipt_for(value):
    return {
        "schema_version": 1,
        "name": "jumpserver-data",
        "software_version": cfg.SOFTWARE_VERSION,
        "installer_sha256": cfg.INSTALLER_SHA256,
        "installer_version": cfg.INSTALLER_VERSION,
        "docker_version": cfg.DOCKER_VERSION,
        "compose_version": cfg.COMPOSE_VERSION,
        "data_volume_dir": value["data_volume_dir"],
        "docker_dir": value["docker_dir"],
        "db_password_sha256": runtime.sha256_text(value["db_password"]),
        "redis_password_sha256": runtime.sha256_text(value["redis_password"]),
        "images": {image: "sha256:" + ("a" * 64) for image in cfg.DATA_IMAGE_REFS},
    }


def healthy_states(health="healthy", running=True):
    states = {}
    for name in cfg.APP_CONTAINER_NAMES:
        states[name] = {
            "name": name,
            "running": running,
            "health": health,
            "project": "jms",
            "image": "jumpserver/test:v5.2.1-ce",
        }
    return states


def healthy_data_states(health="healthy", running=True):
    states = {}
    for name in cfg.DATA_CONTAINER_NAMES:
        states[name] = {
            "name": name,
            "running": running,
            "health": health,
            "project": "jms",
            "image": "postgres:18.7-trixie" if name == "jms_postgresql" else "redis:8.10.3-trixie",
        }
    return states


def _write_tar(path, root, files):
    with tarfile.open(str(path), "w:gz") as stream:
        root_info = tarfile.TarInfo(root)
        root_info.type = tarfile.DIRTYPE
        root_info.mode = 0o755
        stream.addfile(root_info)
        for name, data, mode in files:
            info = tarfile.TarInfo(root + "/" + name)
            info.size = len(data)
            info.mode = mode
            stream.addfile(info, io.BytesIO(data))


class JumpServerMetadataTests(unittest.TestCase):
    def test_package_metadata(self):
        mpack = json.loads((PACK / "mpack.json").read_text())
        self.assertEqual(mpack["name"], "jumpserver")
        self.assertEqual(mpack["version"], "1.1.0.3")
        self.assertEqual(mpack["type"], "full-release")
        self.assertEqual(mpack["artifacts"][0]["type"], "extension-definitions")
        source = json.loads((PACK / "source.json").read_text())
        self.assertEqual(source["extension"], cfg.EXTENSION)
        self.assertEqual(source["service"], cfg.SERVICE)
        self.assertEqual(source["components"],
                         [cfg.COMPONENT, cfg.DATA_COMPONENT])
        self.assertEqual(source["software_version"], cfg.SOFTWARE_VERSION)
        self.assertEqual(source["software_image_tag"], cfg.IMAGE_VERSION)
        self.assertEqual(source["installer"]["sha256"], cfg.INSTALLER_SHA256)
        self.assertEqual(source["installer"]["size_bytes"], cfg.INSTALLER_SIZE)
        self.assertEqual(source["docker"]["sha256"], cfg.DOCKER_SHA256)
        self.assertEqual(source["docker"]["size_bytes"], cfg.DOCKER_SIZE)
        self.assertEqual(source["compose"]["sha256"], cfg.COMPOSE_SHA256)
        self.assertEqual(source["compose"]["size_bytes"], cfg.COMPOSE_SIZE)
        self.assertEqual(source["images"], list(cfg.IMAGE_REFS))
        self.assertEqual(source["software_license"], "GPL-3.0-only")
        self.assertFalse(source["redistributes_software"])

    def test_service_metainfo(self):
        root = ElementTree.parse(str(BASE / "metainfo.xml")).getroot()
        service = root.find("services/service")
        self.assertEqual(service.findtext("name"), cfg.SERVICE)
        self.assertEqual(service.findtext("version"), cfg.SOFTWARE_VERSION)
        components = {item.findtext("name"): item for item in
                      service.findall("components/component")}
        self.assertEqual(set(components), {cfg.COMPONENT, cfg.DATA_COMPONENT})
        component = components[cfg.COMPONENT]
        self.assertEqual(component.findtext("cardinality"), "1+")
        self.assertEqual(component.findtext("category"), "MASTER")
        self.assertEqual(component.findtext("commandScript/script"), "scripts/server.py")
        data_component = components[cfg.DATA_COMPONENT]
        self.assertEqual(data_component.findtext("cardinality"), "1")
        self.assertEqual(data_component.findtext("commandScript/script"), "scripts/data.py")
        self.assertEqual(service.findtext("commandScript/script"), "scripts/service_check.py")
        commands = [item.findtext("name") for item in
                    component.findall("customCommands/customCommand")]
        self.assertEqual(commands, ["VERSION_CHECK"])
        data_commands = [item.findtext("name") for item in
                         data_component.findall("customCommands/customCommand")]
        self.assertEqual(data_commands, ["VERSION_CHECK"])
        order = json.loads((BASE / "role_command_order.json").read_text())
        self.assertIn("JUMPSERVER_SERVER-INSTALL", order["general_deps"])
        self.assertIn("JUMPSERVER_SERVER-START", order["general_deps"])
        deps = [item.text for item in service.findall("configuration-dependencies/config-type")]
        self.assertEqual(deps, ["jumpserver-env", "jumpserver-conf"])
        packages = [item.findtext("name") for item in service.findall("osSpecifics/osSpecific/packages/package")]
        for required in ("python3", "wget", "iptables", "curl"):
            self.assertIn(required, packages)

    def test_extension_metainfo_is_bigtop_330(self):
        root = ElementTree.parse(
            str(PACK / "extensions/JUMPSERVER/1.0/metainfo.xml")).getroot()
        stack = root.find("prerequisites/min-stack-versions/stack")
        self.assertEqual(stack.findtext("name"), "BIGTOP")
        self.assertEqual(stack.findtext("version"), "3.3.0")

    def test_theme_and_environment_properties(self):
        theme = json.loads((BASE / "themes/theme.json").read_text())
        placement = [item["config"] for item in
                     theme["configuration"]["placement"]["configs"]]
        self.assertIn("jumpserver-conf/content", placement)
        env_root = ElementTree.parse(str(BASE / "configuration/jumpserver-env.xml")).getroot()
        names = [prop.findtext("name") for prop in env_root.findall("property")]
        for name in ("http_port", "https_port", "ssh_port", "web_proxy_port",
                     "volume_dir", "data_volume_dir", "db_expose_host",
                     "db_expose_port", "redis_expose_port", "docker_dir",
                     "image_pull_prefix", "registry_mirrors",
                     "installer_url", "docker_url", "compose_url", "secret_key",
                     "bootstrap_token", "db_password", "redis_password"):
            self.assertIn(name, names)
            self.assertIn("jumpserver-env/" + name, placement)
        for secret in ("secret_key", "bootstrap_token", "db_password", "redis_password"):
            prop = [item for item in env_root.findall("property")
                    if item.findtext("name") == secret][0]
            self.assertEqual(prop.findtext("property-type"), "PASSWORD")
        widgets = {item["config"]: item["widget"]["type"]
                   for item in theme["configuration"]["widgets"]}
        self.assertEqual(widgets["jumpserver-conf/content"], "text-area")
        self.assertEqual(widgets["jumpserver-env/secret_key"], "password")

    def test_quicklink_uses_http_port_property(self):
        quicklink = json.loads(
            (BASE / "quicklinks/quicklinks.json").read_text())
        link = quicklink["configuration"]["links"][0]
        self.assertEqual(link["component_name"], cfg.COMPONENT)
        self.assertEqual(link["port"]["http_property"], "http_port")
        self.assertEqual(link["port"]["http_default_port"], "80")
        self.assertEqual(link["port"]["site"], "jumpserver-env")
        self.assertEqual(link["url"], "%@://%@:%@/")

    def test_default_content_matches_packaged_xml(self):
        self.assertEqual(DEFAULT_CONF.strip(), cfg.DEFAULT_CONFIG.strip())
        values = cfg.parse_config_text(DEFAULT_CONF)
        self.assertEqual(values["VOLUME_DIR"], "{{volume_dir}}")
        self.assertEqual(values["SECRET_KEY"], "{{secret_key}}")
        self.assertEqual(values["HTTP_PORT"], "{{http_port}}")
        self.assertEqual(values["DB_HOST"], "{{db_host}}")
        self.assertEqual(values["REDIS_HOST"], "{{redis_host}}")


class JumpServerConfigTests(unittest.TestCase):
    def test_default_parameters_render(self):
        value = settings()
        self.assertEqual(value["http_port"], 80)
        self.assertEqual(value["https_port"], 0)
        self.assertEqual(value["ssh_port"], 2222)
        self.assertEqual(value["web_proxy_port"], 5001)
        self.assertEqual(value["server_host"], HOST)
        self.assertEqual(value["server_hosts"], [HOST])
        self.assertEqual(value["data_host"], DATA_HOST)
        self.assertEqual(value["db_host"], DATA_HOST)
        self.assertEqual(value["db_port"], 25432)
        self.assertEqual(value["redis_host"], DATA_HOST)
        self.assertEqual(value["redis_port"], 26379)
        self.assertEqual(value["local_role"], "server")
        self.assertNotEqual(value["data_sha256"], value["config_sha256"])
        self.assertEqual(value["installer_url"], cfg.INSTALLER_URL)
        self.assertEqual(value["docker_url"], cfg.DOCKER_URL)
        self.assertEqual(value["compose_url"], cfg.COMPOSE_URL)
        self.assertEqual(len(value["config_values"]), len(cfg.REQUIRED_CONFIG_KEYS))
        self.assertEqual(value["config_values"]["SECRET_KEY"], SECRET_KEY)
        self.assertEqual(value["config_values"]["DB_ENGINE"], "postgresql")
        self.assertEqual(len(value["config_sha256"]), 64)
        self.assertNotEqual(value["config_sha256"], cfg.config_digest(
            dict(value["config_values"], EXTRA="x")))

    def test_template_does_not_contain_actual_secrets(self):
        value = settings()
        for secret in SECRETS:
            self.assertNotIn(secret, value["config_template"])
            self.assertIn(secret, value["config_rendered"])

    def test_secret_policy_and_redaction(self):
        for name, bad in (
                ("secret_key", "short"), ("secret_key", "A" * 31),
                ("secret_key", "A" * 129), ("bootstrap_token", "short"),
                ("db_password", "short"), ("redis_password", "short"),
                ("db_password", "bad value with spaces"),
                ("db_password", "bad'quote"), ("redis_password", "bad\nnewline")):
            with self.assertRaises(cfg.ConfigurationError) as caught:
                settings(**{name: bad})
            self.assertNotIn(bad, str(caught.exception))
        with self.assertRaises(cfg.ConfigurationError) as caught:
            settings(secret_key=SECRET_KEY, db_password=SECRET_KEY)
        self.assertNotIn(SECRET_KEY, str(caught.exception))

    def test_port_policy(self):
        for overrides in (
                {"http_port": "0"}, {"http_port": "65536"}, {"http_port": "abc"},
                {"https_port": "65536"}, {"ssh_port": "0"},
                {"web_proxy_port": "65536"},
                {"http_port": "2222"}, {"http_port": "80", "https_port": "2222"},
                {"ssh_port": "2222", "web_proxy_port": "2222"},
                {"db_expose_port": "0"}, {"redis_expose_port": "65536"},
                {"db_expose_port": "25432", "redis_expose_port": "25432"},
                {"http_port": "25432"}, {"db_expose_host": "127.0.0.1"}):
            with self.assertRaises(cfg.ConfigurationError):
                settings(**overrides)
        self.assertEqual(settings(https_port="443")["https_port"], 443)
        self.assertEqual(settings(db_expose_host="192.168.48.6")["db_expose_host"],
                         "192.168.48.6")

    def test_path_policy(self):
        for overrides in (
                {"volume_dir": "/tmp/data"}, {"volume_dir": "/var/lib/ambari-jumpserver/../x"},
                {"volume_dir": "/var/lib/ambari-jumpserver//data"},
                {"docker_dir": "relative/path"},
                {"data_volume_dir": "/mnt/juicefs/data"},
                {"volume_dir": "/var/lib/ambari-jumpserver/data",
                 "docker_dir": "/var/lib/ambari-jumpserver/data"}):
            with self.assertRaises(cfg.ConfigurationError):
                settings(**overrides)
        self.assertEqual(
            settings(volume_dir="/mnt/juicefs/jumpserver")["volume_dir"],
            "/mnt/juicefs/jumpserver")
        with self.assertRaises(cfg.ConfigurationError):
            settings(server_hosts=HOST + ",node2.ambari-cluster.local",
                     volume_dir="/var/lib/ambari-jumpserver/data")

    def test_url_and_mirror_policy(self):
        for name, bad in (
                ("installer_url", "ftp://example.test/a.tar.gz"),
                ("docker_url", "https://user:pass@example.test/a.tgz"),
                ("compose_url", "https://example.test/a?x=1"),
                ("installer_url", "https://example.test/a#fragment")):
            with self.assertRaises(cfg.ConfigurationError):
                settings(**{name: bad})
        self.assertEqual(settings(installer_url="http://192.168.100.103/mirror/a.tar.gz")
                         ["installer_url"], "http://192.168.100.103/mirror/a.tar.gz")
        value = settings(registry_mirrors="https://docker.1ms.run, https://docker.m.daocloud.io/")
        self.assertEqual(value["registry_mirrors"],
                         ["https://docker.1ms.run", "https://docker.m.daocloud.io"])
        for bad in ("http://mirror.test", "https://user:pass@mirror.test",
                    "https://mirror.test/path", "https://a.test,https://a.test",
                    ",".join("https://m%d.test" % index for index in range(6))):
            with self.assertRaises(cfg.ConfigurationError):
                settings(registry_mirrors=bad)

    def test_image_prefix_policy(self):
        self.assertEqual(settings(image_pull_prefix="registry.test/jumpserver")["image_pull_prefix"],
                         "registry.test/jumpserver")
        for bad in ("https://registry.test/jumpserver", "registry.test/a b",
                    "registry.test/../x"):
            with self.assertRaises(cfg.ConfigurationError):
                settings(image_pull_prefix=bad)

    def test_template_validation(self):
        content = DEFAULT_CONF
        cases = [
            content.replace("{{secret_key}}", SECRET_KEY),
            content.replace("{{http_port}}", "8080"),
            content.replace("{{unknown}}", "x") + "\nUNKNOWN={{unknown}}\n",
            content.replace("DB_PASSWORD={{db_password}}", "DB_PASSWORD=RawSecret"),
            content.replace("HTTP_PORT={{http_port}}", "HTTP_PORT=9999"),
            content.replace("DB_ENGINE=postgresql", "DB_ENGINE=mysql"),
            content.replace("DB_HOST={{db_host}}", "DB_HOST=db.example.test"),
            content.replace("REDIS_HOST={{redis_host}}", "REDIS_HOST=redis.example.test"),
            content.replace("USE_XPACK=0", "USE_XPACK=1"),
            content.replace("VAULT_ENABLED=false", "VAULT_ENABLED=true"),
            content.replace("KOKO_ENABLED=1", "KOKO_ENABLED=0"),
            content.replace("DOCKER_SUBNET=192.168.250.0/24", "DOCKER_SUBNET=192.168.252.0/24"),
            content.replace("DOCKER_SUBNET=192.168.250.0/24", "DOCKER_SUBNET=not-a-subnet"),
            content.replace("HTTP_PORT={{http_port}}\n", ""),
            content.replace("SECRET_KEY={{secret_key}}", "SECRET_KEY={{secret_key}}\nSECRET_KEY=again"),
            content.replace("\n", "\r\n"),
            content + "\nEMPTY=\x00",
            content + "\nHA_MODE=1\n",
            content + "\nNAMESPACE=other\n",
        ]
        for case in cases:
            with self.assertRaises(cfg.ConfigurationError):
                cfg.parse_parameters(parameters(
                    native_configs={"schema_version": 1,
                                    "types": {"jumpserver-conf": {"content": case}}}))
        with self.assertRaises(cfg.ConfigurationError):
            cfg.parse_parameters(parameters(
                native_configs={"schema_version": 1,
                                "types": {"jumpserver-conf": {"content": ""}}}))

    def test_extra_keys_are_supported_and_in_digest(self):
        extra = DEFAULT_CONF + "\nMY_EXTRA_SETTING=value\n"
        value = settings(native_configs={
            "schema_version": 1,
            "types": {"jumpserver-conf": {"content": extra}}})
        self.assertEqual(value["config_values"]["MY_EXTRA_SETTING"], "value")
        first = value["config_sha256"]
        changed = extra.replace("MY_EXTRA_SETTING=value", "MY_EXTRA_SETTING=other")
        second = settings(native_configs={
            "schema_version": 1,
            "types": {"jumpserver-conf": {"content": changed}}})["config_sha256"]
        self.assertNotEqual(first, second)


class JumpServerMergeTests(unittest.TestCase):
    def test_merge_preserves_installer_keys_and_removes_old_managed_keys(self):
        value = settings()
        existing = (DEFAULT_CONF.replace("{{secret_key}}", SECRET_KEY)
                    .replace("{{http_port}}", "8080")
                    + "\nHOST_IP=192.168.48.3\nCURRENT_VERSION=v5.2.1-ce\n"
                    + "OLD_MANAGED=legacy\n")
        previous = list(value["authored_keys"]) + ["OLD_MANAGED"]
        merged, keys = cfg.merge_config(value["config_rendered"], existing, previous)
        self.assertIn("HOST_IP=192.168.48.3", merged)
        self.assertIn("CURRENT_VERSION=v5.2.1-ce", merged)
        self.assertNotIn("OLD_MANAGED", merged)
        parsed = cfg.parse_config_text(merged)
        self.assertEqual(parsed["HTTP_PORT"], str(value["http_port"]))
        self.assertEqual(parsed["HOST_IP"], "192.168.48.3")
        self.assertEqual(keys, value["authored_keys"])

    def test_merge_rejects_malformed_existing_content(self):
        value = settings()
        with self.assertRaises(cfg.ConfigurationError):
            cfg.merge_config(value["config_rendered"], "NOT A KEY VALUE", [])

    def test_receipt_consistency_rejects_path_changes(self):
        value = settings()
        receipt = receipt_for(value)
        self.assertTrue(cfg.preflight_receipt_consistency(value, receipt))
        with self.assertRaises(cfg.ConfigurationError):
            cfg.preflight_receipt_consistency(settings(volume_dir="/var/lib/ambari-jumpserver/other"),
                                              receipt)
        with self.assertRaises(cfg.ConfigurationError):
            cfg.preflight_receipt_consistency(settings(docker_dir="/var/lib/ambari-jumpserver/other"),
                                              receipt)


class JumpServerDockerTests(unittest.TestCase):
    def test_docker_configuration_contains_no_secrets(self):
        value = settings(registry_mirrors="https://docker.1ms.run")
        document = cfg.docker_configuration(value)
        self.assertEqual(document["data-root"], value["docker_dir"])
        self.assertEqual(document["storage-driver"], "vfs")
        self.assertFalse(document["features"]["containerd-snapshotter"])
        self.assertEqual(document["registry-mirrors"], ["https://docker.1ms.run"])
        text = json.dumps(document)
        for secret in SECRETS:
            self.assertNotIn(secret, text)

    def test_docker_configuration_ownership(self):
        value = settings()
        with tempfile.TemporaryDirectory() as temporary:
            temporary = str(Path(temporary).resolve())
            daemon = Path(temporary) / "daemon.json"
            marker = Path(temporary) / "owner.json"
            with patch.object(cfg, "DOCKER_DAEMON_CONFIG", str(daemon)), \
                    patch.object(cfg, "DOCKER_OWNERSHIP_MARKER", str(marker)):
                digest, changed = runtime.install_docker_configuration(value)
                self.assertTrue(changed)
                self.assertTrue(daemon.is_file())
                ownership = json.loads(marker.read_text())
                self.assertEqual(ownership["profile_sha256"], digest)
                self.assertEqual(ownership["sha256"], runtime.sha256_file(daemon))
                digest2, changed2 = runtime.install_docker_configuration(value)
                self.assertEqual(digest, digest2)
                self.assertFalse(changed2)
                daemon.write_text("{}")
                with self.assertRaises(RuntimeError):
                    runtime.install_docker_configuration(value)

    def test_extract_archive_rejects_path_traversal(self):
        with tempfile.TemporaryDirectory() as temporary:
            temporary = Path(temporary).resolve()
            archive = temporary / "bad.tar.gz"
            with tarfile.open(str(archive), "w:gz") as stream:
                info = tarfile.TarInfo("docker/../escape")
                data = b"x"
                info.size = len(data)
                stream.addfile(info, io.BytesIO(data))
            with self.assertRaises(ValueError):
                runtime.extract_archive(archive, temporary / "stage", "docker", 1024)

    def test_ensure_docker_installed_extracts_and_marks_artifacts(self):
        value = settings()
        with tempfile.TemporaryDirectory() as temporary:
            temporary = Path(temporary).resolve()
            docker_archive = temporary / "docker.tgz"
            compose = temporary / "compose"
            compose.write_bytes(b"compose-binary")
            _write_tar(docker_archive, "docker", [
                ("docker", b"docker-binary", 0o755),
                ("dockerd", b"dockerd-binary", 0o755),
            ])
            cfg_root = temporary / "opt"
            cfg_state = temporary / "etc" / "docker-config"
            compose_sha = hashlib.sha256(b"compose-binary").hexdigest()
            with patch.multiple(
                    cfg,
                    ROOT=str(cfg_root),
                    CACHE_DIR=str(temporary / "cache"),
                    DOCKER_INSTALL=str(cfg_root / "docker"),
                    DOCKER_BIN_DIR=str(cfg_root / "docker" / "bin"),
                    DOCKER_CONFIG_DIR=str(cfg_state),
                    SYSTEM_COMPOSE_PLUGIN=str(temporary / "system" / "docker-compose"),
                    DOCKER_MARKER=str(cfg_root / "docker" / "bin"
                                      / ".ambari-jumpserver-docker.json"),
                    DOCKER_SHA256="d" * 64,
                    DOCKER_VERSION="29.7.2-test",
                    COMPOSE_SHA256=compose_sha,
                    COMPOSE_VERSION="vtest"),                     patch.object(runtime, "download_artifact",
                                 side_effect=[docker_archive, compose, docker_archive, compose]) as download:
                observed = runtime.ensure_docker_installed(value)
                self.assertEqual(observed["docker_version"], "29.7.2-test")
                self.assertEqual(download.call_count, 2)
                target = Path(cfg.DOCKER_BIN_DIR)
                self.assertTrue((target / "docker").is_file())
                self.assertTrue((target / "dockerd").is_file())
                self.assertTrue((target / ".ambari-jumpserver-docker.json").is_file())
                plugin = Path(cfg.DOCKER_CONFIG_DIR) / "cli-plugins" / "docker-compose"
                self.assertTrue(plugin.is_file())
                self.assertEqual(runtime.sha256_file(plugin), compose_sha)
                system_plugin = Path(cfg.SYSTEM_COMPOSE_PLUGIN)
                self.assertTrue(system_plugin.is_file())
                self.assertEqual(runtime.sha256_file(system_plugin), compose_sha)
                runtime.ensure_docker_installed(value)
                self.assertEqual(download.call_count, 4)
                self.assertTrue((target / "docker").is_file())

    def test_ensure_installer_accepts_upstream_v_prefixed_root(self):
        value = settings()
        with tempfile.TemporaryDirectory() as temporary:
            temporary = Path(temporary).resolve()
            archive = temporary / "jumpserver-installer-v5.2.1.tar.gz"
            _write_tar(archive, "jumpserver-installer-v5.2.1", [
                ("jmsctl.sh", b"#!/bin/sh\n", 0o755),
                ("config-example.txt", b"example\n", 0o644),
            ])
            root = temporary / "opt"
            installer = root / "installer-5.2.1"
            marker = installer / ".ambari-jumpserver-installer.json"
            with patch.multiple(
                    cfg,
                    ROOT=str(root),
                    INSTALLER_DIR=str(installer),
                    INSTALLER_MARKER=str(marker),
                    INSTALLER_VERSION="5.2.1",
                    INSTALLER_SHA256="i" * 64), \
                    patch.object(runtime, "download_artifact", return_value=archive):
                runtime.ensure_installer(value)
                self.assertTrue((installer / "jmsctl.sh").is_file())
                self.assertTrue(marker.is_file())

    def test_unowned_docker_configuration_is_refused(self):
        value = settings()
        with tempfile.TemporaryDirectory() as temporary:
            temporary = str(Path(temporary).resolve())
            daemon = Path(temporary) / "daemon.json"
            marker = Path(temporary) / "owner.json"
            daemon.write_text("{}")
            with patch.object(cfg, "DOCKER_DAEMON_CONFIG", str(daemon)), \
                    patch.object(cfg, "DOCKER_OWNERSHIP_MARKER", str(marker)):
                with self.assertRaises(RuntimeError):
                    runtime.install_docker_configuration(value)
                self.assertEqual(daemon.read_text(), "{}")
                self.assertFalse(marker.exists())


class JumpServerRuntimeHelperTests(unittest.TestCase):
    def test_image_inventory(self):
        value = settings()
        outputs = [(0, "sha256:" + str(index) * 64, "") for index in range(len(cfg.APP_IMAGE_REFS))]
        with patch.object(runtime, "docker_cli", side_effect=outputs):
            ids = runtime.image_ids(value)
        self.assertEqual(len(ids), len(cfg.APP_IMAGE_REFS))
        receipt = receipt_for(value)
        receipt["images"] = dict(ids)
        with patch.object(runtime, "docker_cli", side_effect=outputs):
            self.assertEqual(runtime.verify_receipt_images(value, receipt), ids)
        receipt["images"][cfg.APP_IMAGE_REFS[0]] = "sha256:" + "f" * 64
        with patch.object(runtime, "docker_cli", side_effect=outputs):
            with self.assertRaises(RuntimeError):
                runtime.verify_receipt_images(value, receipt)

    def test_container_states_parse_and_missing(self):
        value = settings()
        outputs = []
        for index, name in enumerate(cfg.APP_CONTAINER_NAMES):
            outputs.append((0, "/%s|true|healthy|jms|jumpserver/core:v5.2.1-ce"
                            % name, ""))
        with patch.object(runtime, "docker_cli", side_effect=outputs):
            states = runtime.container_states(value)
        self.assertTrue(runtime.containers_running(states))
        self.assertTrue(runtime.containers_healthy(states))
        outputs = [(1, "", "No such object") for _ in cfg.APP_CONTAINER_NAMES]
        with patch.object(runtime, "docker_cli", side_effect=outputs):
            states = runtime.container_states(value)
        self.assertFalse(runtime.containers_running(states))
        self.assertFalse(runtime.containers_healthy(states))

    def test_health_and_web_checks(self):
        value = settings()
        with patch.object(runtime, "http_get", return_value=response(
                200, b'{"status": true, "db_status": true, "redis_status": true, "time": 1}')):
            health = runtime.health_status(HOST, 80)
        self.assertTrue(health["status"])
        with patch.object(runtime, "http_get", return_value=response(
                200, b'{"status": false, "db_status": true, "redis_status": true}')):
            with self.assertRaises(runtime.CheckFailure):
                runtime.health_status(HOST, 80)
        with patch.object(runtime, "http_get", return_value=response(500, b"bad")):
            with self.assertRaises(runtime.CheckFailure):
                runtime.health_status(HOST, 80)
        web_responses = [
            response(200, b'{"status": "ok"}'),
            response(200, b"<html><title>JumpServer</title></html>",
                     {"content-type": "text/html; charset=utf-8"}),
        ]
        with patch.object(runtime, "http_get", side_effect=web_responses):
            web = runtime.web_status(HOST, 80)
        self.assertTrue(web["web_health"])
        redirect = [
            response(200, b'{"status": "ok"}'),
            response(302, b"", {"location": "/ui/"}),
            response(200, b"<html></html>",
                     {"content-type": "text/html; charset=utf-8"}),
        ]
        with patch.object(runtime, "http_get", side_effect=redirect):
            self.assertTrue(runtime.web_status(HOST, 80)["status"])
        with patch.object(runtime, "http_get", return_value=response(
                200, b"plain text", {"content-type": "text/plain"})):
            with self.assertRaises(runtime.CheckFailure):
                runtime.web_status(HOST, 80)

    def test_describe_redacts_nothing_but_has_safe_shape(self):
        failure = runtime.CheckFailure({"stage": "health", "host": HOST}, "safe message")
        described = runtime.describe(failure)
        self.assertEqual(described["error_type"], "CheckFailure")
        self.assertEqual(described["configuration_error"], "safe message")
        generic = runtime.describe(ValueError("safe error"))
        self.assertEqual(generic["error_type"], "ValueError")
        self.assertEqual(generic["configuration_error"], "safe error")

    def test_start_marker_does_not_contain_secrets(self):
        value = settings()
        marker = runtime._started_marker(value, healthy_states(), "start")
        text = json.dumps(marker)
        for secret in SECRETS:
            self.assertNotIn(secret, text)
        self.assertEqual(marker["applied_config_sha256"], value["config_sha256"])
        for name in cfg.APP_CONTAINER_NAMES:
            self.assertIn(name, marker["containers"])

    def test_check_remote_uses_assigned_host(self):
        value = settings(component="check", hostname="node9.ambari-cluster.local")
        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "health_status", return_value={"status": True}) as health, \
                patch.object(runtime, "web_status", return_value={"status": True}) as web, \
                patch.object(runtime, "tcp_reachable", return_value=True) as tcp:
            observed = runtime.check(value)
        health.assert_called_once_with(HOST, 80)
        web.assert_called_once_with(HOST, 80)
        self.assertEqual(tcp.call_count, 2)
        self.assertFalse(observed["configuration_applied"])
        self.assertFalse(observed["local_state_checked"])

    def test_check_local_detects_saved_but_not_restarted(self):
        value = settings()
        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "health_status", return_value={"status": True}), \
                patch.object(runtime, "web_status", return_value={"status": True}), \
                patch.object(runtime, "tcp_reachable", return_value=True), \
                patch.object(runtime, "installed_receipt", return_value=receipt_for(value)), \
                patch.object(runtime, "systemctl", return_value=(0, "active")), \
                patch.object(runtime, "verify_receipt_images", return_value=receipt_for(value)["images"]), \
                patch.object(runtime, "read_installed_config", return_value=value["config_values"]), \
                patch.object(runtime, "container_states", return_value=healthy_states()), \
                patch.object(runtime, "read_json", return_value={
                    "applied_config_sha256": "0" * 64,
                    "software_version": cfg.SOFTWARE_VERSION}):
            with tempfile.TemporaryDirectory() as temporary:
                temporary = str(Path(temporary).resolve())
                applied = Path(temporary) / "applied"
                applied.write_text(cfg.docker_profile(value)[1] + "\n")
                with patch.object(cfg, "DOCKER_APPLIED_HASH", str(applied)):
                    with self.assertRaises(runtime.CheckFailure) as caught:
                        runtime.check(value)
        self.assertIn("saved but not restarted", str(caught.exception))

    def test_jmsctl_does_not_export_docker_config(self):
        value = settings()
        with tempfile.TemporaryDirectory() as temporary:
            installer = Path(temporary) / "jmsctl.sh"
            installer.write_text("#!/bin/sh\n")
            installer.chmod(0o755)
            with patch.object(cfg, "INSTALLER_DIR", temporary), \
                    patch.object(runtime, "run_logged") as run_logged:
                runtime.jmsctl(value, "install")
        environment = run_logged.call_args[0][2]
        self.assertNotIn("DOCKER_CONFIG", environment)

    def test_port_preflight(self):
        value = settings()
        states = healthy_states(running=False)
        with patch.object(runtime, "port_in_use", side_effect=[False, True, False]):
            with self.assertRaises(runtime.CheckFailure):
                runtime.check_ports(value, states)
        with patch.object(runtime, "port_in_use", side_effect=[False, False, False]):
            runtime.check_ports(value, states)
        with patch.object(runtime, "port_in_use", side_effect=AssertionError("should not run")):
            runtime.check_ports(value, healthy_states())
        # A changed port must be checked even while the old stack is running;
        # unchanged ports owned by the previous stack are skipped.
        changed = settings(http_port="8080")
        with patch.object(runtime, "port_in_use", side_effect=[True]):
            with self.assertRaises(runtime.CheckFailure):
                runtime.check_ports(changed, healthy_states(), [80, 2222, 5001, 443])
        with patch.object(runtime, "port_in_use", side_effect=[False]):
            runtime.check_ports(changed, healthy_states(), [80, 2222, 5001, 443])
        with patch.object(runtime, "port_in_use", side_effect=AssertionError("should not run")):
            runtime.check_ports(value, healthy_states(), [80, 2222, 5001, 443])

    def test_install_orders_docker_before_daemon_start(self):
        value = settings()
        order = []
        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "require_local"), \
                patch.object(runtime, "preflight_unmanaged"), \
                patch.object(runtime, "preflight_existing_docker"), \
                patch.object(runtime, "ensure_runtime_directories"), \
                patch.object(runtime, "ensure_docker_installed",
                             side_effect=lambda *args: order.append("docker")), \
                patch.object(runtime, "apply_docker",
                             side_effect=lambda *args: order.append("daemon")), \
                patch.object(runtime, "ensure_installer"), \
                patch.object(runtime, "write_configuration"), \
                patch.object(runtime, "wait_for_remote_ports"), \
                patch.object(runtime, "install_lock", return_value=contextlib.nullcontext()), \
                patch.object(runtime, "read_json", return_value=None), \
                patch.object(runtime, "jmsctl"), \
                patch.object(runtime, "image_ids",
                             return_value={image: "sha256:" + "a" * 64 for image in cfg.APP_IMAGE_REFS}), \
                patch.object(runtime, "write_json") as write_json:
            observed = runtime.install(value)
        self.assertEqual(order, ["docker", "daemon"])
        self.assertFalse(observed["already_installed"])
        receipt = write_json.call_args_list[-1][0][1]
        self.assertEqual(receipt["name"], "jumpserver")
        self.assertEqual(receipt["volume_dir"], value["volume_dir"])

    def test_install_is_idempotent_with_valid_receipt_and_images(self):
        value = settings()
        receipt = receipt_for(value)
        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "require_local"), \
                patch.object(runtime, "preflight_unmanaged"), \
                patch.object(runtime, "preflight_existing_docker"), \
                patch.object(runtime, "ensure_runtime_directories"), \
                patch.object(runtime, "ensure_docker_installed"), \
                patch.object(runtime, "apply_docker"), \
                patch.object(runtime, "ensure_installer"), \
                patch.object(runtime, "write_configuration"), \
                patch.object(runtime, "read_json", return_value=receipt), \
                patch.object(runtime, "installed_receipt", return_value=receipt), \
                patch.object(runtime, "verify_receipt_images",
                             return_value=receipt["images"]), \
                patch.object(runtime, "jmsctl") as jmsctl, \
                patch.object(runtime, "write_json"):
            observed = runtime.install(value)
        self.assertTrue(observed["already_installed"])
        jmsctl.assert_not_called()

    def test_start_selects_restart_when_applied_digest_differs(self):
        value = settings()
        receipt = receipt_for(value)
        states = healthy_states(health="starting")
        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "require_local"), \
                patch.object(runtime, "installed_receipt", return_value=receipt), \
                patch.object(runtime, "write_configuration"), \
                patch.object(runtime, "apply_docker"), \
                patch.object(runtime, "wait_for_remote_ports"), \
                patch.object(runtime, "container_states", return_value=states), \
                patch.object(runtime, "read_json", return_value={
                    "applied_config_sha256": "0" * 64}), \
                patch.object(runtime, "jmsctl") as jmsctl, \
                patch.object(runtime, "wait_for_service", return_value=(
                    {"status": True}, {"status": True}, healthy_states())), \
                patch.object(runtime, "write_json"):
            observed = runtime.start(value)
        jmsctl.assert_called_once_with(value, "restart", timeout=900, attempts=2)
        self.assertTrue(observed["restarted"])

    def test_stop_refuses_when_containers_remain_running(self):
        value = settings()
        receipt = receipt_for(value)
        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "require_local"), \
                patch.object(runtime, "installed_receipt", return_value=receipt), \
                patch.object(runtime, "ensure_docker_active"), \
                patch.object(runtime, "jmsctl"), \
                patch.object(runtime, "container_states", return_value=healthy_states()):
            with self.assertRaises(runtime.CheckFailure):
                runtime.stop(value)

    def test_request_dispatch_rejects_unknown_role(self):
        with self.assertRaises(cfg.ConfigurationError):
            runtime.execute(request("status", component="other"))
        with self.assertRaises(cfg.ConfigurationError):
            runtime.execute(request("unknown"))


class JumpServerMultiNodeTests(unittest.TestCase):
    def test_server_and_data_topology_is_separate(self):
        value = settings(server_hosts=HOST + ",node2.ambari-cluster.local",
                         volume_dir="/mnt/juicefs/jumpserver")
        self.assertEqual(value["server_hosts"],
                         [HOST, "node2.ambari-cluster.local"])
        self.assertEqual(value["db_host"], DATA_HOST)
        self.assertEqual(value["data_host"], DATA_HOST)
        self.assertEqual(value["volume_dir"], "/mnt/juicefs/jumpserver")
        data = settings(component="data", hostname=DATA_HOST)
        self.assertEqual(data["local_role"], "data")
        self.assertEqual(data["db_host"], "postgresql")
        self.assertEqual(data["redis_host"], "redis")
        with self.assertRaises(cfg.ConfigurationError):
            settings(data_host=HOST)
        with self.assertRaises(cfg.ConfigurationError):
            settings(hostname="node3.ambari-cluster.local",
                     server_hosts=HOST + ",node2.ambari-cluster.local",
                     volume_dir="/mnt/juicefs/jumpserver")
        with self.assertRaises(cfg.ConfigurationError):
            settings(component="data", hostname=HOST)

    def test_shared_volume_preflight(self):
        value = settings(server_hosts=HOST + ",node2.ambari-cluster.local",
                         volume_dir="/mnt/juicefs/jumpserver")
        with tempfile.TemporaryDirectory() as temporary:
            value = dict(value)
            value["volume_dir"] = str(Path(temporary).resolve())
            with patch.object(runtime, "_shared_mount", return_value=("/", "overlay")):
                with self.assertRaises(runtime.CheckFailure):
                    runtime.require_shared_volume(value)
            with patch.object(runtime, "_shared_mount", return_value=("/", "fuse.juicefs")):
                runtime.require_shared_volume(value)

    def test_data_install_starts_shared_database_and_cache(self):
        value = settings(component="data", hostname=DATA_HOST)
        states = healthy_data_states()
        data_images = {image: "sha256:" + "b" * 64
                       for image in cfg.DATA_IMAGE_REFS}
        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "require_local"), \
                patch.object(runtime, "preflight_unmanaged"), \
                patch.object(runtime, "preflight_existing_docker"), \
                patch.object(runtime, "ensure_data_directories"), \
                patch.object(runtime, "ensure_docker_installed"), \
                patch.object(runtime, "apply_docker"), \
                patch.object(runtime, "ensure_installer"), \
                patch.object(runtime, "ensure_data_files"), \
                patch.object(runtime, "ensure_data_image") as ensure_image, \
                patch.object(runtime, "image_ids", return_value=data_images), \
                patch.object(runtime, "read_json", return_value=None), \
                patch.object(runtime, "container_states", return_value={}), \
                patch.object(runtime, "check_ports"), \
                patch.object(runtime, "data_compose") as compose, \
                patch.object(runtime, "wait_for_data_containers", return_value=states), \
                patch.object(runtime, "write_json") as write_json:
            observed = runtime.install_data(value)
        self.assertEqual(ensure_image.call_count, 2)
        compose.assert_called_once_with(value, ["up", "-d"], timeout=1800,
                                        name="data-install")
        self.assertEqual(write_json.call_args_list[0][0][0], cfg.DATA_INSTALL_RECEIPT)
        self.assertEqual(observed["component"], "data")
        self.assertFalse(observed["already_running"])

    def test_data_start_recreates_when_marker_is_stale(self):
        value = settings(component="data", hostname=DATA_HOST)
        receipt = data_receipt_for(value)
        states = healthy_data_states(health="starting")
        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "require_local"), \
                patch.object(runtime, "installed_data_receipt", return_value=receipt), \
                patch.object(runtime, "ensure_data_files"), \
                patch.object(runtime, "apply_docker"), \
                patch.object(runtime, "container_states", return_value=states), \
                patch.object(runtime, "read_json", return_value={
                    "applied_config_sha256": "0" * 64}), \
                patch.object(runtime, "check_ports"), \
                patch.object(runtime, "data_compose") as compose, \
                patch.object(runtime, "wait_for_data_containers",
                             return_value=healthy_data_states()), \
                patch.object(runtime, "write_json"):
            observed = runtime.start_data(value)
        compose.assert_called_once_with(value, ["up", "-d"], timeout=1800,
                                        name="data-start")
        self.assertEqual(observed["component"], "data")

    def test_data_credentials_cannot_change_silently(self):
        value = settings(component="data", hostname=DATA_HOST)
        receipt = data_receipt_for(value)
        changed = settings(component="data", hostname=DATA_HOST,
                           db_password="E" * 20)
        with self.assertRaises(cfg.ConfigurationError):
            runtime.verify_data_credentials(changed, receipt)

    def test_cluster_check_reports_every_server(self):
        value = settings(component="check", hostname="node9.ambari-cluster.local",
                         server_hosts=HOST + ",node2.ambari-cluster.local",
                         volume_dir="/mnt/juicefs/jumpserver")
        with patch.object(runtime, "require_platform"), \
                patch.object(runtime, "health_status", return_value={"status": True}) as health, \
                patch.object(runtime, "web_status", return_value={"status": True}) as web, \
                patch.object(runtime, "tcp_reachable", return_value=True) as tcp:
            observed = runtime.check(value)
        self.assertEqual(health.call_count, 2)
        self.assertEqual(web.call_count, 2)
        self.assertEqual(tcp.call_count, 2)
        self.assertEqual(observed["server_hosts"], value["server_hosts"])
        self.assertFalse(observed["local_state_checked"])


if __name__ == "__main__":
    unittest.main()

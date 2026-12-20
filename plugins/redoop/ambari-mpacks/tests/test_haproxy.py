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

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "mpacks/haproxy/extensions/HAPROXY/1.0/services/HAPROXY/package/scripts"
sys.path.insert(0, str(ROOT / "shared"))
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("haproxy_runtime_test", str(SCRIPTS / "runtime.py"))
haproxy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(haproxy)
spec = importlib.util.spec_from_file_location("haproxy_proxygen_test", str(SCRIPTS / "proxygen.py"))
proxygen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(proxygen)


def hdfs_quicklinks():
    port = {"http_property": "dfs.namenode.http-address", "http_default_port": "50070",
            "regex": r"\w*:(\d+)", "site": "hdfs-site"}
    return {"protocol": {"type": "https"}, "links": [
        {"name": "namenode_ui", "label": "NameNode UI", "component_name": "NAMENODE",
         "url": "%@://%@:%@", "requires_user_name": "false", "port": port},
        {"name": "namenode_logs", "label": "NameNode Logs", "component_name": "NAMENODE",
         "url": "%@://%@:%@/logs", "requires_user_name": "false", "port": port},
        {"name": "namenode_jmx", "label": "NameNode JMX", "component_name": "NAMENODE",
         "url": "%@://%@:%@/jmx", "requires_user_name": "false", "port": port},
        {"name": "Thread Stacks", "label": "Thread Stacks", "component_name": "NAMENODE",
         "url": "%@://%@:%@/stacks", "requires_user_name": "false", "port": port},
    ]}


def yarn_quicklinks():
    port = {"http_property": "yarn.resourcemanager.webapp.address", "http_default_port": "8088",
            "https_property": "yarn.resourcemanager.webapp.https.address", "https_default_port": "8090",
            "regex": r"\w*:(\d+)", "site": "yarn-site"}
    return {"protocol": {"type": "https"}, "links": [
        {"name": "resourcemanager_ui", "label": "ResourceManager UI", "component_name": "RESOURCEMANAGER",
         "url": "%@://%@:%@/ui2", "requires_user_name": "false", "port": port},
        {"name": "resourcemanager_logs", "label": "ResourceManager Logs", "component_name": "RESOURCEMANAGER",
         "url": "%@://%@:%@/logs", "requires_user_name": "false", "port": port},
    ]}


class DiscoveryResolutionTests(unittest.TestCase):
    def test_protocol_checks_follow_ambari_rules(self):
        configs = {"hdfs-site": {"dfs.http.policy": "HTTP_ONLY"}}
        self.assertEqual(proxygen.resolve_scheme({"type": "HTTP_ONLY"}, configs), "http")
        self.assertEqual(proxygen.resolve_scheme({"type": "HTTPS_ONLY"}, configs), "https")
        self.assertEqual(proxygen.resolve_scheme({"type": "https", "checks": [
            {"site": "hdfs-site", "property": "dfs.http.policy", "desired": "HTTP_ONLY"}]}, configs), "https")
        self.assertEqual(proxygen.resolve_scheme({"type": "https", "checks": [
            {"site": "hdfs-site", "property": "dfs.http.policy", "desired": "HTTPS_ONLY"}]}, configs), "http")
        self.assertEqual(proxygen.resolve_scheme({"type": "https"}, configs), "http")
        self.assertEqual(proxygen.resolve_scheme({"type": "https"}, {"hdfs-site": {"dfs.http.policy": "HTTPS_ONLY"}}), "https")

    def test_port_regex_and_default_fallbacks(self):
        configs = {"hdfs-site": {"dfs.namenode.http-address": "localhost:50070"}}
        spec = {"http_property": "dfs.namenode.http-address", "http_default_port": "50070",
                "regex": r"\w*:(\d+)", "site": "hdfs-site"}
        self.assertEqual(proxygen.resolve_port(spec, "http", configs), 50070)
        # Ranger uses a nested-quantifier regex whose capture can be empty in Python.
        ranger = {"http_property": "ranger.service.http.port", "http_default_port": "6080",
                  "regex": r"(\d*)+", "site": "ranger-admin-site"}
        self.assertEqual(proxygen.resolve_port(ranger, "http", {"ranger-admin-site": {"ranger.service.http.port": "6080"}}), 6080)
        missing = {"http_property": "missing", "http_default_port": "9000", "site": "site"}
        self.assertEqual(proxygen.resolve_port(missing, "http", {}), 9000)
        with self.assertRaises(proxygen.Skip):
            proxygen.resolve_port({"http_property": "missing", "site": "site"}, "http", {})

    def test_haproxy_name_never_comes_from_the_address_property(self):
        configs = {"hdfs-site": {"dfs.http.policy": "HTTP_ONLY",
                                 "dfs.namenode.http-address": "localhost:50070"}}
        parsed = proxygen.parse_quicklink(hdfs_quicklinks()["links"][0], hdfs_quicklinks()["protocol"], configs)
        self.assertEqual(parsed["port"], 50070)
        self.assertEqual(parsed["scheme"], "http")

    def test_links_parse_defaults_include_component_endpoints(self):
        self.assertEqual(proxygen.parse_links(None)["component_endpoints"], [])


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.configs = {"hdfs-site": {"dfs.http.policy": "HTTP_ONLY",
                                      "dfs.namenode.http-address": "localhost:50070"},
                        "yarn-site": {"yarn.resourcemanager.webapp.address": "localhost:8088"},
                        "ranger-admin-site": {"ranger.service.http.port": "6080"},
                        "zoo.cfg": {"admin.serverPort": "8180"}}
        self.quicklinks = {"HDFS": hdfs_quicklinks(), "YARN": yarn_quicklinks(),
                           "RANGER": {"protocol": {"type": "https", "checks": [
                               {"site": "ranger-admin-site", "property": "ranger.service.https.attrib.ssl.enabled", "desired": "true"}]},
                                      "links": [{"name": "ranger_admin_ui", "label": "Ranger Admin UI",
                                                 "component_name": "RANGER_ADMIN", "url": "%@://%@:%@",
                                                 "requires_user_name": "false",
                                                 "port": {"http_property": "ranger.service.http.port",
                                                          "http_default_port": "6080",
                                                          "regex": r"(\d*)+", "site": "ranger-admin-site"}}]},
                           "ZOOKEEPER": {"protocol": {"type": "http"}, "links": [
                               {"name": "admin_server", "label": "AdminServer", "component_name": "ZOOKEEPER_SERVER",
                                "url": "%@://%@:%@/commands", "requires_user_name": "false",
                                "port": {"http_property": "admin.serverPort", "http_default_port": "8180",
                                         "regex": r"^(\d+)$", "site": "zoo.cfg"}},
                               {"name": "zookeeper-adminserver", "label": "AdminServer 2",
                                "component_name": "ZOOKEEPER_SERVER", "url": "%@://%@:%@/commands/",
                                "requires_user_name": "false",
                                "port": {"http_property": "admin.serverPort", "http_default_port": "8180",
                                         "regex": r"^(\d+)$", "site": "zoo.cfg"}}]}}
        self.topology = {("HDFS", "NAMENODE"): ["node1.example", "node2.example"],
                         ("YARN", "RESOURCEMANAGER"): ["node1.example", "node2.example"],
                         ("RANGER", "RANGER_ADMIN"): ["node1.example"],
                         ("ZOOKEEPER", "ZOOKEEPER_SERVER"): ["node1.example", "node2.example", "node3.example"]}

    def build(self, proxy_fields=None, portal_fields=None, links=""):
        proxy = proxygen.parse_proxy(dict({"enabled": "true", "mode": "vhost",
                                           "base_domain": "proxy.lab", "public_port": "18080"},
                                          **(proxy_fields or {})))
        portal = proxygen.parse_portal(dict({"enabled": "true", "default_embed": "tab"},
                                            **(portal_fields or {})))
        links_value = proxygen.parse_links(links)
        return proxygen.build(proxy, portal, links_value, self.configs,
                              sorted(self.quicklinks), self.quicklinks, self.topology)

    def test_diagnostics_filtered_and_groups_deduplicated(self):
        result = self.build()
        groups = {group["id"] for group in result["groups"]}
        self.assertEqual(groups, {"hdfs-namenode", "yarn-resourcemanager", "ranger-ranger-admin",
                                  "zookeeper-zookeeper-server"})
        self.assertNotIn("namenode_jmx", result["config"])
        self.assertNotIn("/logs ", result["config"])
        zookeeper = [group for group in result["groups"] if group["service"] == "ZOOKEEPER"][0]
        self.assertEqual(len(zookeeper["links"]), 2)
        self.assertIn("zookeeper-zookeeper-server.proxy.lab", result["config"])

    def test_ha_active_checks_are_built_in(self):
        result = self.build()
        self.assertIn('http-check send meth GET uri /jmx?qry=Hadoop:service=NameNode,name=NameNodeStatus',
                      result["config"])
        self.assertIn('http-check expect string "\\"State\\" : \\"active\\""', result["config"])
        self.assertIn("http-check send meth GET uri /ws/v1/cluster/info hdr Accept application/json",
                      result["config"])
        self.assertIn('http-check expect string "\\"haState\\":\\"ACTIVE\\""', result["config"])

    def test_default_embed_is_tab_and_wujie_opens_cors(self):
        result = self.build()
        self.assertFalse(any(group["cors"] for group in result["groups"]))
        self.assertNotIn("Access-Control-Allow-Origin", result["config"])
        result = self.build(portal_fields={"default_embed": "wujie"})
        self.assertTrue(any(group["cors"] for group in result["groups"]))
        self.assertIn("Access-Control-Allow-Origin", result["config"])
        self.assertIn("acl portal_origin req.hdr(Origin) -m str http://portal.proxy.lab:18080",
                      result["config"])
        self.assertNotIn("Access-Control-Allow-Origin *", result["config"])
        # the CORS value is captured in the request phase and only for the portal origin
        self.assertIn("http-request set-var(txn.ambari_cors_origin) req.hdr(Origin) if portal_origin wujie_host",
                      result["config"])
        self.assertIn('http-after-response set-header Access-Control-Allow-Origin "%[var(txn.ambari_cors_origin)]"',
                      result["config"])

    def test_public_manifest_contains_no_internal_topology(self):
        result = self.build(portal_fields={"default_embed": "wujie"})
        payload = json.dumps(result["public"], sort_keys=True)
        self.assertNotIn("node1.example", payload)
        self.assertNotIn("192.168.", payload)
        self.assertNotIn("ambari-cluster.local", payload)
        self.assertNotIn("addr", payload)
        for link in result["public"]["links"]:
            self.assertNotIn("hosts", link)
            self.assertNotIn("port", link)
            self.assertTrue(link["url"].startswith("http://"))
        self.assertEqual(result["public"]["wujie"]["version"], "2.1.1")

    def test_iframe_requires_explicit_allowlist(self):
        result = self.build(portal_fields={"default_embed": "iframe", "allow_iframe_fallback": "false"})
        self.assertFalse(any(group["iframe"] for group in result["groups"]))
        self.assertNotIn("X-Frame-Options", result["config"])
        result = self.build(portal_fields={"default_embed": "iframe", "allow_iframe_fallback": "true",
                                           "iframing_allowlist": "ranger-ranger-admin"})
        self.assertIn("http-request set-var(txn.ambari_iframe) str(1) if iframe_host", result["config"])
        self.assertIn("http-response del-header X-Frame-Options if { var(txn.ambari_iframe) -m found }", result["config"])
        self.assertIn('add-header Content-Security-Policy "frame-ancestors http://portal.proxy.lab:18080"',
                      result["config"])
        self.assertEqual([group["id"] for group in result["groups"] if group["iframe"]],
                         ["ranger-ranger-admin"])

    def test_overrides_set_embed_and_health_check(self):
        links = json.dumps({"extra": [], "overrides": [
            {"service": "HDFS", "link": "namenode_ui", "embed": "wujie", "embed_verified": True,
             "health_check": {"path": "/health", "expect_string": "ok"}}], "exclude": []})
        result = self.build(portal_fields={"default_embed": "tab"}, links=links)
        hdfs = [group for group in result["groups"] if group["service"] == "HDFS"][0]
        self.assertEqual((hdfs["embed"], hdfs["embed_verified"]), ("wujie", True))
        self.assertIn("http-check send meth GET uri /health", result["config"])
        self.assertIn('http-check expect string "ok"', result["config"])

    def test_component_endpoint_overrides_all_component_links(self):
        links = json.dumps({"component_endpoints": [
            {"service": "ZOOKEEPER", "component": "ZOOKEEPER_SERVER",
             "hosts": ["192.168.100.104", "192.168.100.105"],
             "port": 18181, "scheme": "https"}]})
        result = self.build(links=links)
        zookeeper = [group for group in result["groups"] if group["service"] == "ZOOKEEPER"][0]
        self.assertEqual(zookeeper["hosts"], ["192.168.100.104", "192.168.100.105"])
        self.assertEqual((zookeeper["port"], zookeeper["scheme"]), (18181, "https"))
        self.assertEqual(len(zookeeper["links"]), 2)
        self.assertIn("server srv-192-1 192.168.100.104:18181 ssl verify none", result["config"])
        self.assertIn("server srv-192-2 192.168.100.105:18181 ssl verify none", result["config"])

    def test_component_endpoint_port_allows_missing_quicklink_port(self):
        self.quicklinks["HDFS"]["links"].append({
            "name": "namenode_custom", "label": "Custom", "component_name": "NAMENODE",
            "url": "%@://%@:%@/custom", "requires_user_name": "false"})
        links = json.dumps({"component_endpoints": [
            {"service": "HDFS", "component": "NAMENODE", "host": "node9.example", "port": 50071}]})
        result = self.build(links=links)
        self.assertFalse([item for item in result["skipped"] if item["link"] == "namenode_custom"])
        hdfs = [group for group in result["groups"] if group["service"] == "HDFS"][0]
        self.assertEqual((hdfs["port"], hdfs["hosts"]), (50071, ["node9.example"]))
        self.assertIn("namenode_custom", [item["name"] for item in hdfs["links"]])

    def test_link_override_wins_over_component_endpoint(self):
        links = json.dumps({
            "overrides": [{"service": "HDFS", "link": "namenode_ui",
                           "host": "node8.example", "port": 50072}],
            "component_endpoints": [{"service": "HDFS", "component": "NAMENODE",
                                     "host": "node9.example", "port": 50071}]})
        result = self.build(links=links)
        hdfs = [group for group in result["groups"] if group["service"] == "HDFS"][0]
        self.assertEqual((hdfs["port"], hdfs["hosts"]), (50072, ["node8.example"]))

    def test_component_endpoint_validation(self):
        cases = [
            [{"component": "NAMENODE", "port": 50071}],
            [{"service": "HDFS", "port": 50071}],
            [{"service": "HDFS", "component": "NAMENODE"}],
            [{"service": "HDFS", "component": "NAMENODE", "host": "bad host", "port": 50071}],
            [{"service": "HDFS", "component": "NAMENODE", "host": "node9.example",
              "hosts": ["node8.example"], "port": 50071}],
            [{"service": "HDFS", "component": "NAMENODE", "port": 0}],
            [{"service": "HDFS", "component": "NAMENODE", "port": 50071, "scheme": "ftp"}],
            [{"service": "HDFS", "component": "NAMENODE", "port": 50071, "unknown": True}],
            [{"service": "HDFS", "component": "NAMENODE", "host": "node9.example", "port": 50071},
             {"service": "HDFS", "component": "NAMENODE", "host": "node8.example", "port": 50072}],
        ]
        for entry in cases:
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                self.build(links=json.dumps({"component_endpoints": entry}))

    def test_port_mode_requires_public_host_and_allocates_ports(self):
        with self.assertRaises(ValueError):
            self.build(proxy_fields={"mode": "port"})
        result = self.build(proxy_fields={"mode": "port", "public_host": "proxy.example", "port_base": "18100"},
                            portal_fields={"enabled": "false"})
        ports = [group["frontend_port"] for group in result["groups"]]
        self.assertEqual(len(ports), len(set(ports)))
        self.assertTrue(all("http://proxy.example:" in link["url"] for link in result["public_links"]))

    def test_port_mode_uses_ip_urls_and_rewrites_redirects(self):
        result = self.build(
            proxy_fields={"mode": "port", "base_domain": "", "public_host": "192.168.100.103",
                          "port_base": "18100"},
            portal_fields={"portal_host": "192.168.100.103", "portal_port": "18080",
                           "portal_origin": "http://192.168.100.103:18080", "default_embed": "wujie"})
        self.assertIn("frontend ambari_proxy_portal", result["config"])
        self.assertIn("bind *:18080", result["config"])
        self.assertIn("bind *:18100", result["config"])
        self.assertNotIn("hdr(host)", result["config"])
        self.assertNotIn("hdr(Host)", result["config"])
        for link in result["public_links"]:
            self.assertTrue(link["url"].startswith("http://192.168.100.103:1810"), link["url"])
        payload = json.dumps(result["public"], sort_keys=True)
        self.assertNotIn("proxy.lab", payload)
        self.assertNotIn("sslip", payload)
        self.assertIn('http-response replace-header Location ^https?://(node1\\.example|node2\\.example)(:[0-9]+)?(/.*)$ http://192.168.100.103:18100\\3',
                      result["config"])
        self.assertIn("acl portal_origin req.hdr(Origin) -m str http://192.168.100.103:18080",
                      result["config"])

    def test_iframe_wildcard_allows_every_group(self):
        result = self.build(portal_fields={"default_embed": "iframe", "allow_iframe_fallback": "true",
                                           "iframing_allowlist": "*"})
        self.assertTrue(result["groups"])
        self.assertTrue(all(group["embed"] == "iframe" for group in result["groups"]))
        self.assertTrue(all(group["iframe"] for group in result["groups"]))
        self.assertEqual(len(result["public"]["links"]), len(result["groups"]))
        self.assertTrue(all(link["embed"] == "iframe" for link in result["public"]["links"]))
        self.assertIn("http-response del-header X-Frame-Options if { var(txn.ambari_iframe) -m found }",
                      result["config"])
        self.assertIn("acl iframe_host hdr(host) -i", result["config"])

    def test_default_health_check_uses_primary_path(self):
        self.quicklinks["ETCD"] = {"protocol": {"type": "http"}, "links": [
            {"name": "etcd_version", "label": "etcd Client API", "component_name": "ETCD",
             "url": "%@://%@:%@/version", "requires_user_name": "false",
             "port": {"http_property": "client_port", "http_default_port": "2379",
                      "regex": r"^(\d+)$", "site": "etcd-env"}},
            {"name": "etcd_health", "label": "etcd Health", "component_name": "ETCD",
             "url": "%@://%@:%@/health", "requires_user_name": "false",
             "port": {"http_property": "client_port", "http_default_port": "2379",
                      "regex": r"^(\d+)$", "site": "etcd-env"}}]}
        self.topology[("ETCD", "ETCD")] = ["node1.example"]
        result = self.build()
        self.assertIn("http-check send meth GET uri /health", result["config"])

    def test_primary_ignores_diagnostic_links(self):
        self.quicklinks["HBASE"] = {"protocol": {"type": "http"}, "links": [
            {"name": "hbase_master_ui", "label": "HBase Master UI", "component_name": "HBASE_MASTER",
             "url": "%@://%@:%@/master-status", "requires_user_name": "false",
             "port": {"http_property": "hbase.master.info.port", "http_default_port": "16010",
                      "regex": r"^(\d+)$", "site": "hbase-site"}},
            {"name": "hbase_master_jmx", "label": "HBase Master JMX", "component_name": "HBASE_MASTER",
             "url": "%@://%@:%@/jmx", "requires_user_name": "false",
             "port": {"http_property": "hbase.master.info.port", "http_default_port": "16010",
                      "regex": r"^(\d+)$", "site": "hbase-site"}}]}
        self.topology[("HBASE", "HBASE_MASTER")] = ["node1.example"]
        result = self.build(proxy_fields={"include_diagnostics": "true"})
        hbase = [group for group in result["groups"] if group["service"] == "HBASE"][0]
        link = [item for item in result["public"]["links"] if item["id"] == hbase["id"]][0]
        self.assertTrue(link["url"].endswith("/master-status"), link["url"])

    def test_unknown_links_template_is_skipped_not_guessed(self):
        self.quicklinks["HDFS"]["links"].append({
            "name": "custom", "label": "Custom", "component_name": "NAMENODE",
            "url": "${hdfs-site/dfs.namenode.http-address}", "requires_user_name": "false",
            "port": {"http_property": "dfs.namenode.http-address", "http_default_port": "50070",
                     "regex": r"\w*:(\d+)", "site": "hdfs-site"}})
        result = self.build()
        reasons = {item["reason"] for item in result["skipped"]}
        self.assertIn("config_placeholder_unsupported", reasons)

    def test_manifest_digest_is_stable_and_sensitive_to_content(self):
        first = self.build()
        second = self.build()
        self.assertEqual(haproxy._manifest_digest(first["manifest"]),
                         haproxy._manifest_digest(second["manifest"]))
        changed = self.build(portal_fields={"default_embed": "wujie"})
        self.assertNotEqual(haproxy._manifest_digest(first["manifest"]),
                            haproxy._manifest_digest(changed["manifest"]))


class RuntimeHelperTests(unittest.TestCase):
    def test_config_digest_masks_passwords(self):
        first = haproxy._user_digest("global\n    stats auth admin:secret-one\n")
        second = haproxy._user_digest("global\n    stats auth admin:another\n")
        self.assertEqual(first, second)
        self.assertNotEqual(first, haproxy._user_digest("global\n    stats auth admin:secret-one\n    maxconn 10\n"))
        masked = haproxy._user_digest("userlist x\n    user bob password topsecret\n")
        self.assertEqual(masked, haproxy._user_digest("userlist x\n    user bob password changed\n"))

    def test_environment_rejects_unsafe_values(self):
        good = {"management_port": "8405", "enable_stats": "false", "stats_port": "8404",
                "maxconn": "4096", "nbthread": "1", "log_level": "info"}
        env = haproxy.environment(good)
        self.assertEqual(env["management_port"], 8405)
        for change in ({"management_port": "0"}, {"maxconn": "3"}, {"log_level": "loud"},
                       {"runtime_socket": "/tmp/admin.sock"}, {"enable_stats": "true", "stats_password": ""},
                       {"source_url": "http://example.com/haproxy.tar.gz"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                haproxy.environment(dict(good, **change))

    def test_user_config_validation(self):
        content = ("global\n    stats socket {{runtime_socket}} mode 660 level admin\n"
                   "    user haproxy\n    group haproxy\n    maxconn {{maxconn}}\n")
        parameters = {"native_configs": {"schema_version": 1, "types": {
            "haproxy-conf": {"content": content}}}}
        env = {"management_port": 8405, "enable_stats": False, "stats_port": 8404,
               "stats_username": "", "stats_password": "", "runtime_socket": "/run/ambari-haproxy/admin.sock",
               "maxconn": 4096, "nbthread": 1, "log_level": "info"}
        rendered = haproxy._render_user(parameters, env)
        self.assertIn("maxconn 4096", rendered)
        self.assertIn("stats socket /run/ambari-haproxy/admin.sock", rendered)
        broken_cases = [
            content + "{{unknown}}\n",
            content.replace("stats socket {{runtime_socket}} mode 660 level admin", "# no stats socket"),
            content.replace("    user haproxy\n", ""),
        ]
        for value in broken_cases:
            broken = {"native_configs": {"schema_version": 1, "types": {
                "haproxy-conf": {"content": value}}}}
            with self.subTest(value=value), self.assertRaises((ValueError, KeyError)):
                haproxy._render_user(broken, env)

    def test_bind_parser_only_reads_addresses(self):
        text = "frontend a\n    bind *:18080\n    bind 127.0.0.1:18081 ssl crt /x.pem\n    bind :18082, :18083\n"
        self.assertEqual(haproxy._binds(text), {18080, 18081, 18082, 18083})

    def test_service_metainfo_declares_quicklinks(self):
        path = (ROOT / "mpacks/haproxy/extensions/HAPROXY/1.0/services/HAPROXY"
                "/metainfo.xml")
        text = path.read_text(encoding="utf-8")
        self.assertIn("<quickLinksConfigurations>", text)
        self.assertIn("<fileName>quicklinks.json</fileName>", text)
        self.assertIn("<default>true</default>", text)

    def test_extension_quicklinks_load_from_snapshot(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = Path(temporary) / "snapshot-1"
            config_path = (store / "resources/extensions/MINIO_BIGTOP/1.0/services/MINIO"
                           "/quicklinks/quicklinks.json")
            config_path.parent.mkdir(parents=True)
            (store / "snapshot.json").write_text(json.dumps({"bindings": [{
                "stack_name": "BIGTOP", "stack_version": "3.3.0",
                "extension_name": "MINIO_BIGTOP", "extension_version": "1.0"}]}), encoding="utf-8")
            config_path.write_text(json.dumps({"name": "default", "configuration": {
                "protocol": {"type": "http"}, "links": [
                    {"name": "minio", "label": "MinIO", "component_name": "MINIO_SERVER",
                     "url": "%@://%@:%@/minio/", "requires_user_name": "false"}]}}),
                encoding="utf-8")
            found = proxygen._extension_quicklinks("snapshot-1", "BIGTOP", "3.3.0",
                                                   ["MINIO"], store_root=temporary)
            self.assertIn("MINIO", found)
            self.assertEqual(found["MINIO"]["links"][0]["name"], "minio")
            self.assertEqual(proxygen._extension_quicklinks("missing", "BIGTOP", "3.3.0",
                                                            ["MINIO"], store_root=temporary), {})

    def test_mapreduce2_quicklinks_alias(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "3.3.0/services/YARN/quicklinks-mapred/quicklinks.json"
            path.parent.mkdir(parents=True)
            path.write_text("{}", encoding="utf-8")
            self.assertEqual(proxygen._local_quicklinks_path(Path(temporary), ["3.3.0"], "MAPREDUCE2"), path)
            self.assertIsNone(proxygen._local_quicklinks_path(Path(temporary), ["3.3.0"], "UNKNOWN"))

    def test_theme_widgets_are_at_configuration_level(self):
        path = (ROOT / "mpacks/haproxy/extensions/HAPROXY/1.0/services/HAPROXY"
                "/themes/theme.json")
        data = json.loads(path.read_text(encoding="utf-8"))
        configuration = data["configuration"]
        placement = configuration["placement"]
        self.assertNotIn("widgets", placement)
        widgets = configuration["widgets"]
        self.assertEqual(len(widgets), len(placement["configs"]))
        self.assertEqual({item["config"] for item in widgets},
                         {item["config"] for item in placement["configs"]})
        types = {item["config"]: item["widget"]["type"] for item in widgets}
        self.assertEqual(types["haproxy-conf/content"], "text-area")
        self.assertEqual(types["haproxy-links/content"], "text-area")
        self.assertEqual(types["haproxy-env/enable_stats"], "checkbox")
        self.assertEqual(types["haproxy-env/stats_password"], "password")

    def test_managed_block_includes_stats_listener(self):
        env = {"management_port": 8405, "enable_stats": True, "stats_port": 8404,
               "stats_username": "ambari", "stats_password": "Secret-12345",
               "runtime_socket": "/run/ambari-haproxy/admin.sock"}
        block = haproxy._managed_block(env, "config", "manifest", 23)
        self.assertIn("listen ambari_haproxy_stats", block)
        self.assertIn("bind *:8404", block)
        self.assertIn("stats uri /__ambari/stats", block)
        self.assertIn("stats auth ambari:Secret-12345", block)

    def test_quicklinks_expose_the_portal_url(self):
        path = (ROOT / "mpacks/haproxy/extensions/HAPROXY/1.0/services/HAPROXY"
                "/quicklinks/quicklinks.json")
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["name"], "default")
        link = data["configuration"]["links"][0]
        self.assertEqual(link["label"], "HAProxy Service Portal")
        self.assertEqual(link["component_name"], "HAPROXY_SERVER")
        self.assertIn("${haproxy-portal/portal_origin}", link["url"])

    def test_quicklinks_expose_the_stats_url(self):
        path = (ROOT / "mpacks/haproxy/extensions/HAPROXY/1.0/services/HAPROXY"
                "/quicklinks/quicklinks.json")
        data = json.loads(path.read_text(encoding="utf-8"))
        links = {item["name"]: item for item in data["configuration"]["links"]}
        self.assertIn("haproxy_stats", links)
        stats = links["haproxy_stats"]
        self.assertEqual(stats["label"], "HAProxy Stats")
        self.assertEqual(stats["component_name"], "HAPROXY_SERVER")
        self.assertEqual(stats["url"],
                         "http://${haproxy-proxy/public_host}:${haproxy-env/stats_port}/__ambari/stats")

    def test_portal_bundle_and_assets_are_vendored(self):
        portal = SCRIPTS / "portal"
        for name in ("index.html", "portal.js", "portal.css", "empty.html",
                     "vendor/wujie.iife.js", "vendor/LICENSE.wujie.txt"):
            self.assertTrue((portal / name).is_file(), name)
        bundle = (portal / "vendor/wujie.iife.js").read_text(encoding="utf-8")
        self.assertGreater(len(bundle), 50000)
        self.assertIn("startApp", bundle)
        self.assertNotIn("new Function", bundle)
        script = (portal / "portal.js").read_text(encoding="utf-8")
        self.assertIn("startApp", script)
        self.assertIn("destroyApp", script)


if __name__ == "__main__":
    unittest.main()

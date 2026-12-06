"""测试工具链自身单测：不依赖 docker / RPM / 网络。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from ambari_test import blueprint as bp
from ambari_test import checks as checks_mod
from ambari_test import imagebuild
from ambari_test.cluster import Cluster, PHASES
from ambari_test.model import (
    DeploymentSpec,
    SpecError,
    normalize_services,
)
from ambari_test.runner import RecordingRunner
from ambari_test.state import StateStore

FAKE_RPMS = (
    "ambari-server-3.1.0.0-1.el8.x86_64.rpm",
    "ambari-agent-3.1.0.0-1.el8.x86_64.rpm",
    "ambari-metrics-3.1.0.0-1.el8.x86_64.rpm",
    "zookeeper_3_6_0-3.8.4-1.el8.x86_64.rpm",
    "hadoop_3_6_0-3.4.3-1.el8.x86_64.rpm",
    "kafka_3_6_0-3.4.1-1.el8.noarch.rpm",
)


def make_repo(root: Path) -> Path:
    repo = root / "rpms"
    repo.mkdir(parents=True, exist_ok=True)
    for name in FAKE_RPMS:
        (repo / name).write_text("", encoding="utf-8")
    return repo


def make_spec(root: Path, **overrides) -> DeploymentSpec:
    repo = make_repo(root)
    payload = dict(
        work_dir=root / "work",
        repo_dir=repo,
        services=normalize_services("ambari,zookeeper,hdfs,yarn,hive,hbase,metrics"),
        nodes=3,
        memory="8g",
        port=18080,
    )
    payload.update(overrides)
    (payload["work_dir"]).mkdir(parents=True, exist_ok=True)
    return DeploymentSpec(**payload)


class SpecTests(unittest.TestCase):
    def test_rejects_bad_node_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SpecError):
                make_spec(Path(tmp), nodes=0).validate()

    def test_rejects_bad_memory(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SpecError):
                make_spec(Path(tmp), memory="8").validate()

    def test_rejects_missing_rpms(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            empty = root / "empty"
            empty.mkdir()
            spec = make_spec(root)
            spec = DeploymentSpec(
                work_dir=spec.work_dir, repo_dir=empty, services=spec.services
            )
            with self.assertRaises(SpecError):
                spec.validate()

    def test_rejects_mutable_image_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SpecError):
                make_spec(Path(tmp), image="jialiangcai/ambari-community:latest").validate()

    def test_fingerprint_is_stable_and_sensitive(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = make_spec(Path(tmp))
            b = make_spec(Path(tmp))
            self.assertEqual(a.fingerprint(), b.fingerprint())
            c = make_spec(Path(tmp), port=18081)
            self.assertNotEqual(a.fingerprint(), c.fingerprint())

    def test_unknown_service_rejected(self):
        with self.assertRaises(SpecError):
            normalize_services("ambari,not-a-service")

    def test_cluster_services_excludes_ambari(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = make_spec(Path(tmp))
            self.assertNotIn("ambari", spec.cluster_services)
            self.assertIn("hdfs", spec.cluster_services)


class BlueprintTests(unittest.TestCase):
    def test_placement_distributes_components(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = make_spec(Path(tmp))
            groups = bp.placement(spec)
            self.assertEqual(len(groups), 3)
            flat = {name: components for name, components in groups.items()}
            self.assertIn("NAMENODE", flat["host_group_1"])
            self.assertNotIn("NAMENODE", flat["host_group_2"])
            for group in ("host_group_2", "host_group_3"):
                self.assertIn("DATANODE", flat[group])
                self.assertIn("HDFS_CLIENT", flat[group])

    def test_blueprint_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = make_spec(Path(tmp))
            blueprint = bp.build_blueprint(spec)
            self.assertEqual(blueprint["Blueprints"]["stack_name"], "BIGTOP")
            self.assertEqual(blueprint["Blueprints"]["stack_version"], "3.6.0")
            self.assertEqual(len(blueprint["host_groups"]), 3)
            for group in blueprint["host_groups"]:
                self.assertEqual(group["cardinality"], "1")
                self.assertTrue(all("name" in c for c in group["components"]))

    def test_cluster_template_maps_hosts(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = make_spec(Path(tmp))
            template = bp.build_cluster_template(spec)
            hosts = [g["hosts"][0]["fqdn"] for g in template["host_groups"]]
            self.assertEqual(hosts, ["node1", "node2", "node3"])
            self.assertEqual(template["blueprint"], f"{spec.cluster_name}-bp")

    def test_component_count_matches_sum(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = make_spec(Path(tmp))
            groups = bp.placement(spec)
            self.assertEqual(
                bp.component_count(spec), sum(len(v) for v in groups.values())
            )


class StateTests(unittest.TestCase):
    def test_lifecycle_and_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = StateStore(Path(tmp) / "state", "demo")
            store.write_plan({"x": 1}, ("a", "b"))
            store.phase_started("a")
            store.phase_completed("a", "ok")
            snapshot = store.snapshot()
            self.assertEqual(snapshot["status"], "planned")
            store.phase_started("b")
            store.phase_failed("b", "boom")
            self.assertEqual(store.snapshot()["status"], "failed")
            events = store.read_events()
            names = [event["event"] for event in events]
            self.assertIn("plan.created", names)
            self.assertIn("phase.completed", names)
            self.assertIn("phase.failed", names)
            self.assertTrue(store.state_path.exists())

    def test_finish_marks_applied(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = StateStore(Path(tmp) / "state", "demo")
            store.write_plan({}, ("a",))
            store.phase_started("a")
            store.phase_completed("a")
            payload = store.finish("applied")
            self.assertEqual(payload["status"], "applied")
            self.assertEqual(payload["phases"][0]["status"], "completed")


class ImageTests(unittest.TestCase):
    def test_collect_rpms_classifies(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_repo(Path(tmp))
            groups = imagebuild.collect_rpms(repo)
            self.assertEqual(len(groups["ambari"]), 3)
            self.assertEqual(len(groups["bigtop"]), 3)

    def test_prepare_context_writes_expected_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = make_spec(Path(tmp))
            context = imagebuild.prepare_context(spec, Path(tmp) / "ctx")
            dockerfile = (context / "Dockerfile").read_text(encoding="utf-8")
            repo_file = (context / "redoop-test.repo").read_text(encoding="utf-8")
            self.assertIn(f"FROM {spec.base_image}", dockerfile)
            self.assertIn("skip_if_unavailable", dockerfile)
            self.assertIn("file:///opt/ambari/packages/ambari", repo_file)
            self.assertIn("file:///opt/ambari/packages/bigtop", repo_file)
            self.assertIn(spec.fingerprint(), dockerfile)
            self.assertTrue((context / "rpms" / "ambari").is_dir())
            self.assertTrue((context / "rpms" / "bigtop").is_dir())
            self.assertEqual(
                len(list((context / "rpms" / "bigtop").iterdir())), 3
            )

    def test_image_tag_is_deterministic(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = make_spec(Path(tmp))
            self.assertEqual(imagebuild.image_tag(spec), imagebuild.image_tag(spec))
            self.assertTrue(imagebuild.image_tag(spec).startswith("redoop-test-runtime:"))


class CheckTests(unittest.TestCase):
    def test_checks_follow_selected_services(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = make_spec(Path(tmp))
            names = [c.name for c in checks_mod.checks_for(spec)]
            for expected in (
                "zookeeper.znode",
                "hdfs.put-get",
                "yarn.nodemanagers",
                "hive.select1",
                "hbase.status",
                "metrics.collector",
            ):
                self.assertIn(expected, names)

    def test_commands_use_install_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = make_spec(Path(tmp), install_prefix="/usr/hdp/3.6.0")
            kafka = [c for c in checks_mod.checks_for(spec) if c.service == "kafka"]
            hive = [c for c in checks_mod.checks_for(spec) if c.service == "hive"]
            if kafka:
                self.assertIn("/usr/hdp/3.6.0/kafka", kafka[0].command)
            self.assertTrue(hive[0].command.startswith("beeline"))

    def test_judges(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = make_spec(Path(tmp))
            hdfs = next(c for c in checks_mod.checks_for(spec) if c.name == "hdfs.put-get")
            self.assertTrue(hdfs.judge("redoop-123"))
            self.assertFalse(hdfs.judge(""))
            yarn = next(c for c in checks_mod.checks_for(spec) if c.name == "yarn.nodemanagers")
            self.assertTrue(yarn.judge("node1: RUNNING"))
            self.assertFalse(yarn.judge("node1: LOST"))


class ClusterDryRunTests(unittest.TestCase):
    def _cluster(self, tmp: Path, **overrides):
        spec = make_spec(tmp, **overrides)
        runner = RecordingRunner()
        store = StateStore(spec.work_dir / "state", spec.id)
        return spec, runner, store, Cluster(spec, runner, store, dry_run=True)

    def test_plan_lists_all_phases(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, _, _, cluster = self._cluster(Path(tmp))
            plan = cluster.plan()
            self.assertEqual(tuple(plan["phases"]), PHASES)
            self.assertGreater(plan["components"], 0)
            self.assertIn("hdfs.put-get", plan["checks"])

    def test_dry_run_completes_all_phases(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec, runner, store, cluster = self._cluster(Path(tmp))
            result = cluster.up()
            self.assertEqual(result.status, "applied")
            self.assertTrue(all(item.skipped for item in result.checks))
            self.assertEqual(store.snapshot()["status"], "applied")
            self.assertEqual(len(store.snapshot()["phases"]), len(PHASES))
            for needle in (
                "docker build",
                "network create",
                "dnf -y install ambari-server",
                "/blueprints/",
                "ambari-server setup -s",
            ):
                runner.assert_ran(needle)
            self.assertTrue((spec.work_dir / "report.json").exists())

    def test_phase_failure_is_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = make_spec(Path(tmp))
            runner = RecordingRunner(fail_on={"network create"})
            store = StateStore(spec.work_dir / "state", spec.id)
            cluster = Cluster(spec, runner, store, dry_run=True)
            result = cluster.up()
            self.assertEqual(result.status, "failed")
            self.assertEqual(result.failed_phase, "network")
            snapshot = store.snapshot()
            self.assertEqual(snapshot["status"], "failed")
            failed = [p for p in snapshot["phases"] if p["status"] == "failed"]
            self.assertEqual(len(failed), 1)
            self.assertTrue(
                any(e["event"] == "phase.failed" for e in store.read_events())
            )

    def test_destroy_removes_nodes_and_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec, runner, _, cluster = self._cluster(Path(tmp))
            payload = cluster.destroy()
            self.assertEqual(len(payload["removed"]), spec.nodes)
            runner.assert_ran("network rm")


if __name__ == "__main__":
    unittest.main()

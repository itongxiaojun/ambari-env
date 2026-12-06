"""阶段编排：把「装包 → 建集群 → 跑检查」变成可重放的流水线。

阶段（与 community 镜像的 12 阶段对齐后裁剪）：

    preflight → image → network → nodes → ambari_server → ambari_agents
    → blueprint → cluster_install → checks → report

每个阶段失败都会写 state/events，并停止后续阶段（``resume`` 语义由重跑实现）。
"""

from __future__ import annotations

import base64
import json
import shutil
import socket
import time
from dataclasses import dataclass, field
from pathlib import Path

from ambari_test import blueprint as bp
from ambari_test import checks as checks_mod
from ambari_test import imagebuild
from ambari_test.model import DeploymentSpec
from ambari_test.runner import CommandError, Runner
from ambari_test.state import StateStore

PHASES: tuple[str, ...] = (
    "preflight",
    "image",
    "network",
    "nodes",
    "ambari_server",
    "ambari_agents",
    "blueprint",
    "cluster_install",
    "checks",
    "report",
)


@dataclass
class CheckResult:
    name: str
    service: str
    ok: bool
    output: str = ""
    duration_seconds: float = 0.0
    skipped: bool = False

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "service": self.service,
            "ok": self.ok,
            "skipped": self.skipped,
            "duration_seconds": self.duration_seconds,
            "output": self.output[-2000:],
        }


@dataclass
class ClusterResult:
    status: str
    checks: list[CheckResult] = field(default_factory=list)
    failed_phase: str = ""
    artifacts: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status == "applied" and all(
            item.ok or item.skipped for item in self.checks
        )


class Cluster:
    """一次测试集群的生命周期。"""

    def __init__(
        self,
        spec: DeploymentSpec,
        runner: Runner,
        state: StateStore,
        *,
        dry_run: bool = False,
        poll_attempts: int = 120,
        poll_delay: float = 5.0,
    ):
        self.spec = spec
        self.runner = runner
        self.state = state
        self.dry_run = dry_run
        self.poll_attempts = 1 if dry_run else poll_attempts
        self.poll_delay = 0.0 if dry_run else poll_delay
        self.image = spec.image
        self.results: list[CheckResult] = []
        self.artifacts: dict = {}

    # -------------------------------------------------------------- 命名助手
    @property
    def network(self) -> str:
        return f"{self.spec.id}-net"

    def container(self, node: str) -> str:
        return f"{self.spec.id}-{node}"

    @property
    def api_base(self) -> str:
        return "http://localhost:8080/api/v1"

    # -------------------------------------------------------------- 通用执行
    def _exec(self, node: str, command: str, *, check: bool = True, timeout=None):
        argv = ["docker", "exec", self.container(node), "bash", "-lc", command]
        result = self.runner.run(argv, timeout=timeout)
        if check and not result.ok:
            raise CommandError(f"{node} 执行命令", result)
        return result

    def _write_file(self, node: str, path: str, content: str) -> None:
        """用 base64 传输，避免引号/换行转义问题。"""
        blob = base64.b64encode(content.encode("utf-8")).decode("ascii")
        self._exec(
            node,
            f"mkdir -p '{path.rsplit('/', 1)[0]}' && "
            f"printf '%s' '{blob}' | base64 -d > '{path}'",
        )

    def _docker(self, argv: list[str], *, check: bool = True):
        result = self.runner.run(["docker", *argv])
        if check and not result.ok:
            raise CommandError(f"docker {' '.join(argv[:2])}", result)
        return result

    def _poll(self, description: str, argv: list[str], predicate):
        if self.dry_run:
            # 干跑不等待真实就绪，只记录一次调用。
            return self.runner.run(argv)
        last = None
        for attempt in range(1, self.poll_attempts + 1):
            result = self.runner.run(argv)
            last = result
            if result.ok and predicate(result.stdout):
                return result
            if attempt < self.poll_attempts and self.poll_delay:
                time.sleep(self.poll_delay)
        raise RuntimeError(f"{description} 超时（{self.poll_attempts} 次）: {last}")

    # ------------------------------------------------------------------ 计划
    def plan(self) -> dict:
        return {
            "deployment_id": self.spec.id,
            "phases": list(PHASES),
            "spec": self.spec.to_dict(),
            "blueprint_services": list(self.spec.cluster_services),
            "components": bp.component_count(self.spec),
            "checks": [check.name for check in checks_mod.checks_for(self.spec)],
            "unchecked_services": checks_mod.unknown_services(self.spec),
        }

    # ------------------------------------------------------------------ 阶段
    def preflight(self) -> str:
        version = self.runner.run(["docker", "version", "--format", "{{.Server.Version}}"])
        if not version.ok:
            raise RuntimeError("docker 不可用：" + version.stderr.strip())

        usage = shutil.disk_usage(self.spec.work_dir)
        free_gb = usage.free / 1024**3
        if free_gb < 20 and not self.dry_run:
            raise RuntimeError(f"磁盘不足：可用 {free_gb:.1f}G < 20G")

        rpms = list(self.spec.repo_dir.rglob("*.rpm"))
        if not rpms:
            raise RuntimeError(f"{self.spec.repo_dir} 下没有 rpm")

        if not self.dry_run and self._port_busy(self.spec.port):
            raise RuntimeError(f"端口 {self.spec.port} 已被占用")

        return f"docker={version.stdout.strip()} rpm={len(rpms)} free={free_gb:.1f}G"

    def image_phase(self) -> str:
        if self.image:
            return f"复用镜像 {self.image}"
        tag, info = imagebuild.build_runtime_image(
            self.runner,
            self.spec,
            self.spec.work_dir / "runtime",
            offline=self.spec.offline,
            base_rpms=self.spec.base_rpms,
        )
        self.image = tag
        self.artifacts["image"] = info
        self.artifacts["image_id"] = imagebuild.image_id(self.runner, tag)
        return f"{tag} (ambari {info['ambari_rpms']} + bigtop {info['bigtop_rpms']} rpm)"

    def network_phase(self) -> str:
        self._docker(["network", "create", self.network])
        return self.network

    def nodes_phase(self) -> str:
        started = []
        for index, node in enumerate(self.spec.nodes_named, start=1):
            argv = [
                "run",
                "-d",
                "--name",
                self.container(node),
                "--hostname",
                node,
                "--network",
                self.network,
                "--memory",
                self.spec.memory,
                "--privileged",
            ]
            if index == 1:
                argv += ["-p", f"{self.spec.port}:8080"]
            argv += [self.image]
            self._docker(argv)
            started.append(node)
        return f"{len(started)} 节点: {' '.join(started)}"

    def ambari_server_phase(self) -> str:
        node = self.spec.nodes_named[0]
        self._write_file(node, imagebuild.REPO_FILE, imagebuild.repo_file_content(self.spec))
        self._exec(node, "dnf -y install ambari-server", timeout=1800)
        self._exec(node, "ambari-server setup -s", timeout=900)
        self._exec(node, "ambari-server start", timeout=600)
        self._poll(
            "Ambari Server 就绪",
            [
                "docker",
                "exec",
                self.container(node),
                "curl",
                "-fsS",
                "-u",
                f"{self.spec.ambari_user}:{self.spec.ambari_password}",
                f"{self.api_base}/hosts",
            ],
            lambda out: "hosts" in out or out.strip().startswith("{"),
        )
        return f"server on {node}"

    def ambari_agents_phase(self) -> str:
        server = self.spec.nodes_named[0]
        for node in self.spec.nodes_named:
            self._exec(node, "dnf -y install ambari-agent", timeout=1200)
            self._exec(
                node,
                "sed -i 's/^hostname=.*/hostname=" + self.container(server) + "/' "
                "/etc/ambari-agent/conf/ambari-agent.ini",
            )
            self._exec(node, "ambari-agent start")
        self._poll(
            "agent 注册",
            [
                "docker",
                "exec",
                self.container(server),
                "curl",
                "-fsS",
                "-u",
                f"{self.spec.ambari_user}:{self.spec.ambari_password}",
                f"{self.api_base}/hosts",
            ],
            lambda out: out.count("host_name") >= self.spec.nodes,
        )
        return f"{self.spec.nodes} 个 agent 已注册"

    def blueprint_phase(self) -> str:
        server = self.spec.nodes_named[0]
        blueprint = bp.build_blueprint(self.spec)
        template = bp.build_cluster_template(self.spec)
        self._write_file(server, "/tmp/blueprint.json", bp.dumps(blueprint))
        self._write_file(server, "/tmp/cluster-template.json", bp.dumps(template))

        creds = f"{self.spec.ambari_user}:{self.spec.ambari_password}"
        self._exec(
            server,
            f"curl -fsS -u {creds} -H 'X-Requested-By: ambari' "
            f"-X POST {self.api_base}/blueprints/{blueprint['Blueprints']['blueprint_name']} "
            "-d @/tmp/blueprint.json",
        )
        self._exec(
            server,
            f"curl -fsS -u {creds} -H 'X-Requested-By: ambari' "
            f"-X POST {self.api_base}/clusters/{self.spec.cluster_name} "
            "-d @/tmp/cluster-template.json",
        )
        return f"blueprint {blueprint['Blueprints']['blueprint_name']}"

    def cluster_install_phase(self) -> str:
        server = self.spec.nodes_named[0]
        creds = f"{self.spec.ambari_user}:{self.spec.ambari_password}"
        self._poll(
            "集群安装完成",
            [
                "docker",
                "exec",
                self.container(server),
                "curl",
                "-fsS",
                "-u",
                creds,
                f"{self.api_base}/clusters/{self.spec.cluster_name}?fields=Clusters/provisioning_state",
            ],
            lambda out: "COMPLETED" in out,
        )
        return "cluster provisioning COMPLETED"

    def checks_phase(self) -> str:
        node = self.spec.nodes_named[0]
        for spec_check in checks_mod.checks_for(self.spec):
            if self.dry_run:
                # 干跑不执行命令，也不假装通过：显式标记为 skipped。
                self.results.append(
                    CheckResult(
                        name=spec_check.name,
                        service=spec_check.service,
                        ok=True,
                        skipped=True,
                        output="dry-run: 未执行",
                    )
                )
                continue
            started = time.monotonic()
            try:
                result = self._exec(node, spec_check.command, check=False, timeout=spec_check.timeout)
                output = (result.stdout + result.stderr).strip()
                ok = result.ok and spec_check.judge(output)
            except Exception as exc:  # noqa: BLE001 - 单条检查失败不应中断整批
                output = f"exception: {exc}"
                ok = False
            self.results.append(
                CheckResult(
                    name=spec_check.name,
                    service=spec_check.service,
                    ok=ok,
                    output=output,
                    duration_seconds=round(time.monotonic() - started, 2),
                )
            )
        passed = sum(1 for item in self.results if item.ok)
        return f"{passed}/{len(self.results)} 通过"

    def report_phase(self) -> str:
        report = {
            "deployment_id": self.spec.id,
            "spec": self.spec.to_dict(),
            "image": self.image,
            "checks": [item.to_dict() for item in self.results],
            "unchecked_services": checks_mod.unknown_services(self.spec),
            "artifacts": self.artifacts,
        }
        path = self.spec.work_dir / "report.json"
        path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return str(path)

    # ------------------------------------------------------------------ 驱动
    def up(self) -> ClusterResult:
        handlers = {
            "preflight": self.preflight,
            "image": self.image_phase,
            "network": self.network_phase,
            "nodes": self.nodes_phase,
            "ambari_server": self.ambari_server_phase,
            "ambari_agents": self.ambari_agents_phase,
            "blueprint": self.blueprint_phase,
            "cluster_install": self.cluster_install_phase,
            "checks": self.checks_phase,
            "report": self.report_phase,
        }
        self.state.write_plan(self.spec.to_dict(), PHASES)
        for name in PHASES:
            self.state.phase_started(name)
            try:
                detail = handlers[name]()
            except Exception as exc:  # noqa: BLE001 - 统一落证据
                self.state.phase_failed(name, str(exc))
                self.state.finish("failed")
                return ClusterResult("failed", self.results, failed_phase=name)
            self.state.phase_completed(name, detail)
        self.state.finish("applied")
        ok = all(item.ok or item.skipped for item in self.results)
        return ClusterResult("applied" if ok else "checks_failed", self.results)

    # ------------------------------------------------------------- status/清理
    def status(self) -> dict:
        result = self.runner.run(
            ["docker", "ps", "-a", "--filter", f"name={self.spec.id}", "--format",
             "{{.Names}}\t{{.Status}}"]
        )
        state = json.loads(self.state.state_path.read_text(encoding="utf-8")) \
            if self.state.state_path.exists() else {}
        return {
            "deployment_id": self.spec.id,
            "state": state.get("status", "unknown"),
            "containers": [line for line in result.stdout.splitlines() if line],
        }

    def destroy(self) -> dict:
        removed: list[str] = []
        for node in self.spec.nodes_named:
            name = self.container(node)
            result = self.runner.run(["docker", "rm", "-f", name])
            if result.ok:
                removed.append(name)
        self.runner.run(["docker", "network", "rm", self.network])
        self.state.event("deployment.destroyed", removed=removed)
        return {"deployment_id": self.spec.id, "removed": removed}

    # ------------------------------------------------------------------ 工具
    @staticmethod
    def _port_busy(port: int) -> bool:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.2)
            return sock.connect_ex(("127.0.0.1", port)) == 0

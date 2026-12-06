"""命令行入口：plan / up / status / checks / destroy / report。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ambari_test import checks as checks_mod
from ambari_test.cluster import Cluster
from ambari_test.model import (
    DEFAULT_SERVICES,
    DeploymentSpec,
    SpecError,
    normalize_services,
)
from ambari_test.runner import RecordingRunner, SubprocessRunner
from ambari_test.state import StateStore


def _common(parser: argparse.ArgumentParser, name: str) -> None:
    parser.add_argument("--work-dir", default="ambari-test-work", help="工作目录（放镜像上下文/状态/报告）")
    parser.add_argument("--repo", default="", help="待测 RPM 目录（含 *.rpm）")
    parser.add_argument("--services", default=",".join(DEFAULT_SERVICES), help="逗号分隔的服务列表")
    parser.add_argument("--nodes", type=int, default=3)
    parser.add_argument("--memory", default="8g", help="每节点内存上限，如 8g")
    parser.add_argument("--port", type=int, default=8080, help="Ambari UI 对外端口")
    parser.add_argument("--image", default="", help="复用已构建镜像（必须带 @sha256）")
    parser.add_argument("--base-image", default="rockylinux/rockylinux:8.10")
    parser.add_argument("--prefix", default="/usr/bigtop/3.6.0", help="组件安装前缀")
    parser.add_argument("--deployment-id", default="")
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="离线基线：不装系统依赖，改用 --base-rpms 提供的 rpm",
    )
    parser.add_argument(
        "--base-rpms",
        default="",
        help="离线系统依赖 rpm 目录（initscripts/iproute/nc/psmisc/postgresql 等）",
    )
    if name == "verify-rpms":
        parser.add_argument("--keep", action="store_true", help="保留下容器便于排查")
        parser.add_argument("--timeout", type=int, default=1800)
        parser.add_argument(
            "--hdfs-smoke",
            action="store_true",
            help="额外用显式 classpath 跑 HDFS（绕过 launcher，判定 jar 层可用性）",
        )
        return
    if name == "up":
        parser.add_argument("--echo", action="store_true", help="打印每条 docker 命令")
        parser.add_argument("--dry-run", action="store_true", help="只走编排，不真正执行")
        parser.add_argument("--poll-attempts", type=int, default=120)
        parser.add_argument("--poll-delay", type=float, default=5.0)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ambari-test",
        description="用编译好的 RPM 拉起测试集群并做组件功能检查",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("plan", "打印部署计划（阶段/组件/检查项）"),
        ("up", "构建镜像、建集群、跑检查"),
        ("status", "查看容器与状态"),
        ("checks", "列出将要执行的检查项"),
        ("destroy", "删除本部署的容器和网络"),
        ("report", "打印上次运行的报告"),
        ("verify-rpms", "离线验证 rpm 能否安装并运行（不建集群）"),
    ):
        child = sub.add_parser(name, help=help_text)
        _common(child, name)
    return parser


def build_spec(args: argparse.Namespace) -> DeploymentSpec:
    work_dir = Path(args.work_dir).expanduser().resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    repo_dir = Path(args.repo).expanduser().resolve() if args.repo else work_dir / "rpms"
    spec = DeploymentSpec(
        work_dir=work_dir,
        repo_dir=repo_dir,
        services=normalize_services(args.services),
        nodes=args.nodes,
        memory=args.memory,
        port=args.port,
        image=args.image,
        base_image=args.base_image,
        install_prefix=args.prefix,
        deployment_id=args.deployment_id,
        offline=getattr(args, "offline", False),
        base_rpms=(
            Path(args.base_rpms).expanduser().resolve()
            if getattr(args, "base_rpms", "")
            else None
        ),
    )
    return spec


def _print(payload, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(payload if isinstance(payload, str) else json.dumps(payload, indent=2, sort_keys=True))


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        spec = build_spec(args)
        spec.validate()
    except SpecError as exc:
        print(f"参数错误：{exc}", file=sys.stderr)
        return 2

    state = StateStore(spec.work_dir / spec.id, spec.id)
    dry_run = getattr(args, "dry_run", False)
    runner = (
        RecordingRunner()
        if dry_run
        else SubprocessRunner(cwd=str(spec.work_dir), echo=getattr(args, "echo", False))
    )
    cluster = Cluster(
        spec,
        runner,
        state,
        dry_run=dry_run,
        poll_attempts=getattr(args, "poll_attempts", 120),
        poll_delay=getattr(args, "poll_delay", 5.0),
    )

    if args.command == "plan":
        plan = cluster.plan()
        if args.json:
            _print(plan, True)
        else:
            print(f"部署: {plan['deployment_id']}")
            print(f"节点: {spec.nodes} × {spec.memory}，端口 {spec.port}")
            print(f"服务: {', '.join(plan['blueprint_services'])}")
            print(f"组件数: {plan['components']}")
            print("阶段: " + " → ".join(plan["phases"]))
            print("检查: " + (", ".join(plan["checks"]) or "（无）"))
            if plan["unchecked_services"]:
                print("无检查的服务: " + ", ".join(plan["unchecked_services"]))
        return 0

    if args.command == "checks":
        specs = checks_mod.checks_for(spec)
        payload = [
            {"name": c.name, "service": c.service, "description": c.description, "expect": c.expect}
            for c in specs
        ]
        if args.json:
            _print(payload, True)
        else:
            for item in payload:
                print(f"{item['name']:<22} [{item['service']}] {item['description']}")
            unknown = checks_mod.unknown_services(spec)
            if unknown:
                print("无检查的服务: " + ", ".join(unknown))
        return 0

    if args.command == "verify-rpms":
        from ambari_test.rpmverify import verify_packages

        payload = verify_packages(
            runner if not dry_run else RecordingRunner(),
            spec.repo_dir,
            spec.base_image,
            keep=getattr(args, "keep", False),
            timeout=getattr(args, "timeout", 1800),
            hdfs_smoke=getattr(args, "hdfs_smoke", False),
            prefix=spec.install_prefix,
        )
        if args.json:
            _print(payload, True)
        else:
            print(f"镜像: {payload['base_image']}")
            print(f"rpm: {payload['rpm_count']} 个，累计 {payload['duration_seconds']}s")
            print(f"已装: {len(payload.get('installed', []))} 个包")
            for item in payload["checks"]:
                print(f"[{'PASS' if item['ok'] else 'FAIL'}] {item['name']}")
                for line in item["output_tail"]:
                    print(f"       {line[:160]}")
            smoke = payload.get("hdfs_smoke")
            if smoke:
                print(f"-- HDFS 原生冒烟（{smoke['jar_count']} 个 jar，绕过 launcher）")
                for item in smoke["checks"]:
                    print(f"[{'PASS' if item['ok'] else 'FAIL'}] {item['name']}: {item['output'][:120]}")
        return 0 if payload["ok"] else 1

    if args.command == "status":
        _print(cluster.status(), args.json)
        return 0

    if args.command == "destroy":
        _print(cluster.destroy(), args.json)
        return 0

    if args.command == "report":
        path = spec.work_dir / "report.json"
        if not path.exists():
            print(f"报告不存在：{path}", file=sys.stderr)
            return 1
        _print(path.read_text(encoding="utf-8"), True)
        return 0

    # up
    result = cluster.up()
    if args.json:
        _print(
            {
                "status": result.status,
                "failed_phase": result.failed_phase,
                "checks": [item.to_dict() for item in result.checks],
                "state": str(state.state_path),
                "report": str(spec.work_dir / "report.json"),
            },
            True,
        )
    else:
        for item in result.checks:
            mark = "SKIP" if item.skipped else ("PASS" if item.ok else "FAIL")
            print(f"[{mark}] {item.name}")
            if not item.ok and item.output:
                print(f"       {item.output.splitlines()[-1][:200]}")
        print(f"状态: {result.status}" + (f"（失败阶段：{result.failed_phase}）" if result.failed_phase else ""))
        print(f"状态目录: {state.root}")
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

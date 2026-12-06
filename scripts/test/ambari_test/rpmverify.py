"""离线包验证：不依赖外网、不建集群，只回答「这些 rpm 能不能装上、能不能跑」。

适用场景：目标机没有外网/代理，或磁盘不足以跑三节点集群时，
先用它验证 Ambari 与 Bigtop 的编译产物本身是否完好。

做法：起一个一次性容器（基底镜像需自带 java/python 与 rpm），
把 rpm 目录只读挂进去，用 dnf 的本地文件安装能力装 Bigtop，
用 rpm -ivh --nodeps 装 Ambari（Ambari 声明依赖 postgresql-server，集群测试时才需要），
再逐项检查二进制、版本、stack 目录。
"""

from __future__ import annotations

import time
from pathlib import Path

from ambari_test.runner import Runner

#: 基线检查：命令 + 判定子串
SMOKE_COMMANDS: tuple[tuple[str, str, str], ...] = (
    (
        "ambari-server.version",
        "ambari-server --version 2>&1 | head -5",
        "3.1.0",
    ),
    (
        "ambari.stack.bigtop360",
        "ls /var/lib/ambari-server/resources/stacks/BIGTOP/3.6.0",
        "metainfo.xml",
    ),
    (
        "hadoop.version",
        "/usr/bigtop/3.6.0/usr/bin/hadoop version 2>&1 | head -3",
        "Hadoop 3",
    ),
    (
        "hdfs.binary",
        "/usr/bigtop/3.6.0/usr/bin/hdfs version 2>&1 | head -3",
        "Hadoop",
    ),
    (
        "yarn.binary",
        "/usr/bigtop/3.6.0/usr/bin/yarn version 2>&1 | head -3",
        "Hadoop",
    ),
    (
        "zookeeper.version",
        "JH=$(dirname $(dirname $(readlink -f $(command -v java)))); "
        "JAVA_HOME=$JH ZOOCFGDIR=/usr/bigtop/3.6.0/usr/lib/zookeeper/conf "
        "/usr/bigtop/3.6.0/usr/lib/zookeeper/bin/zkServer.sh version 2>&1 | head -5",
        "ZooKeeper",
    ),
)


INSTALLED_PATTERNS = ("ambari", "bigtop", "hadoop_3_6_0", "zookeeper_3_6_0")


def _container_name(prefix: str) -> str:
    return f"{prefix}-{int(time.time())}"


def verify_packages(
    runner: Runner,
    repo_dir: Path,
    base_image: str,
    *,
    keep: bool = False,
    timeout: int = 1800,
    hdfs_smoke: bool = False,
    prefix: str = "/usr/bigtop/3.6.0",
) -> dict:
    """在一次性容器里安装并验证 rpm，返回结构化结果。"""
    name = _container_name("redoop-rpmverify")
    rpms = sorted(Path(repo_dir).rglob("*.rpm"))
    if not rpms:
        raise RuntimeError(f"{repo_dir} 下没有 rpm")

    started = time.monotonic()
    result: dict = {
        "base_image": base_image,
        "repo_dir": str(repo_dir),
        "rpm_count": len(rpms),
        "container": name,
        "steps": [],
        "checks": [],
    }

    def step(label: str, argv: list[str], check: bool = True) -> str:
        proc = runner.run(argv, timeout=timeout)
        result["steps"].append(
            {
                "step": label,
                "returncode": proc.returncode,
                "duration_seconds": round(proc.duration_seconds, 2),
                "output_tail": (proc.stdout + proc.stderr).strip().splitlines()[-6:],
            }
        )
        if check and not proc.ok:
            raise RuntimeError(f"{label} 失败：{(proc.stderr or proc.stdout)[-300:]}")
        return proc.stdout + proc.stderr

    try:
        step(
            "启动容器",
            [
                "docker", "run", "-d", "--name", name,
                "-v", f"{repo_dir}:/rpms:ro",
                "--entrypoint", "sleep",
                base_image, "infinity",
            ],
        )

        # 1) Bigtop：优先 dnf 解析依赖；离线镜像缺包时降级为 --nodeps，
        #    并把 degraded 标记写进报告，避免把「绕过依赖」说成「完整安装」。
        first = runner.run(
            [
                "docker", "exec", name, "bash", "-lc",
                "dnf -y --disablerepo='*' --nogpgcheck install /rpms/bigtop/*.rpm",
            ],
            timeout=timeout,
        )
        result["steps"].append(
            {
                "step": "安装 Bigtop rpm (dnf)",
                "returncode": first.returncode,
                "duration_seconds": round(first.duration_seconds, 2),
                "output_tail": (first.stdout + first.stderr).strip().splitlines()[-6:],
            }
        )
        if first.ok:
            result["degraded_deps"] = False
        else:
            result["degraded_deps"] = True
            step(
                "安装 Bigtop rpm (rpm --nodeps 降级)",
                [
                    "docker", "exec", name, "bash", "-lc",
                    "rpm -ivh --nodeps --nosignature /rpms/bigtop/*.rpm",
                ],
            )

        # 2) Ambari：声明依赖 postgresql-server（集群测试才需要），这里只验证包本身
        step(
            "安装 Ambari rpm",
            [
                "docker", "exec", name, "bash", "-lc",
                "rpm -ivh --nodeps --nosignature /rpms/ambari/*.rpm",
            ],
        )

        # 3) 已装包清单
        listing = step(
            "已安装包清单",
            [
                "docker", "exec", name, "bash", "-lc",
                "rpm -qa | grep -Ei 'ambari|bigtop|hadoop_3_6_0|zookeeper_3_6_0' | sort",
            ],
        )
        installed = [line for line in listing.splitlines() if line.strip()]
        result["installed"] = installed

        # 4) 功能冒烟
        for check_name, command, expect in SMOKE_COMMANDS:
            proc = runner.run(["docker", "exec", name, "bash", "-lc", command])
            output = (proc.stdout + proc.stderr).strip()
            ok = proc.ok and expect in output
            result["checks"].append(
                {
                    "name": check_name,
                    "ok": ok,
                    "expect": expect,
                    "output_tail": output.splitlines()[-4:],
                }
            )
        # 5) 可选：绕过 launcher 直接跑 HDFS，判定 jar 层是否可用
        if hdfs_smoke:
            from ambari_test.hdfssmoke import run_hdfs_smoke

            result["hdfs_smoke"] = run_hdfs_smoke(runner, name, prefix, timeout=timeout)
    finally:
        if not keep:
            runner.run(["docker", "rm", "-f", name])

    result["duration_seconds"] = round(time.monotonic() - started, 1)
    smoke_ok = result.get("hdfs_smoke", {}).get("ok", True)
    result["ok"] = (
        bool(result["checks"])
        and all(item["ok"] for item in result["checks"])
        and smoke_ok
    )
    return result

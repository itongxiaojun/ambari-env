"""组件功能冒烟检查。

每个检查 = 在节点容器里执行一条命令 + 一个判定规则。
判定规则是纯函数，可单测；命令模板与安装前缀绑定，便于 Bigtop/HDP 切换。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from ambari_test.model import DeploymentSpec


@dataclass(frozen=True)
class CheckSpec:
    """一个可执行的组件检查。"""

    name: str
    service: str
    command: str
    expect: str
    judge: Callable[[str], bool]
    timeout: int = 120
    description: str = ""


def _contains(token: str) -> Callable[[str], bool]:
    return lambda output: token in output


def _regex(pattern: str) -> Callable[[str], bool]:
    compiled = re.compile(pattern)

    def judge(output: str) -> bool:
        return compiled.search(output) is not None

    return judge


def checks_for(spec: DeploymentSpec) -> list[CheckSpec]:
    """按选中的服务生成检查，顺序与依赖顺序一致。"""
    prefix = spec.install_prefix
    catalog: dict[str, list[CheckSpec]] = {
        "zookeeper": [
            CheckSpec(
                name="zookeeper.znode",
                service="zookeeper",
                command=(
                    f"{prefix}/zookeeper/bin/zkCli.sh -server localhost:2181 "
                    "create /redoop-test ok && "
                    f"{prefix}/zookeeper/bin/zkCli.sh -server localhost:2181 get /redoop-test"
                ),
                expect="ok",
                judge=_contains("ok"),
                description="创建并读取 znode",
            )
        ],
        "hdfs": [
            CheckSpec(
                name="hdfs.put-get",
                service="hdfs",
                command=(
                    "set -e; echo redoop-$(date +%s) > /tmp/check.txt; "
                    "hdfs dfs -mkdir -p /redoop-test && "
                    "hdfs dfs -put -f /tmp/check.txt /redoop-test/check.txt && "
                    "hdfs dfs -cat /redoop-test/check.txt"
                ),
                expect="redoop-",
                judge=_contains("redoop-"),
                description="HDFS 写入并读回",
            )
        ],
        "yarn": [
            CheckSpec(
                name="yarn.nodemanagers",
                service="yarn",
                command="yarn node -list",
                expect="RUNNING",
                judge=_contains("RUNNING"),
                description="至少一个 NodeManager 处于 RUNNING",
            )
        ],
        "hive": [
            CheckSpec(
                name="hive.select1",
                service="hive",
                command="beeline -u 'jdbc:hive2://localhost:10000/default' -e 'select 1'",
                expect="1",
                judge=_regex(r"\b1\b"),
                timeout=180,
                description="HiveServer2 能执行 select 1",
            )
        ],
        "hbase": [
            CheckSpec(
                name="hbase.status",
                service="hbase",
                command="hbase shell -n <<'EOF'\nstatus\nEOF",
                expect="1 active master",
                judge=_contains("active master"),
                timeout=180,
                description="HBase master 可用",
            )
        ],
        "kafka": [
            CheckSpec(
                name="kafka.topic",
                service="kafka",
                command=(
                    f"{prefix}/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 "
                    "--create --topic redoop-test --partitions 1 --replication-factor 1 --if-not-exists && "
                    f"{prefix}/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 "
                    "--describe --topic redoop-test"
                ),
                expect="Topic: redoop-test",
                judge=_contains("redoop-test"),
                description="创建并描述 topic",
            )
        ],
        "spark": [
            CheckSpec(
                name="spark.pi",
                service="spark",
                command=(
                    f"{prefix}/spark/bin/spark-submit --master yarn --deploy-mode client "
                    "--class org.apache.spark.examples.SparkPi "
                    f"{prefix}/spark/lib/spark-examples*.jar 2"
                ),
                expect="Pi is roughly",
                judge=_contains("Pi is roughly"),
                timeout=600,
                description="Spark on YARN 跑 SparkPi",
            )
        ],
        "metrics": [
            CheckSpec(
                name="metrics.collector",
                service="metrics",
                command="curl -fsS http://localhost:6188/ws/v1/timeline/metrics/status || true",
                expect="",
                judge=lambda output: True,
                description="Metrics collector 端口可达（无硬断言，仅记录）",
            )
        ],
    }

    selected: list[CheckSpec] = []
    for service in spec.cluster_services:
        selected.extend(catalog.get(service, []))
    return selected


def unknown_services(spec: DeploymentSpec) -> list[str]:
    """已选服务里没有对应检查的服务。"""
    known = {check.service for check in checks_for(spec)}
    return [name for name in spec.cluster_services if name not in known]

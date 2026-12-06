"""部署规格与服务目录。

这里刻意只描述「要装什么、装到几台机器、从哪个仓库取包」，
不描述「怎么装」——执行细节在 ``cluster`` 里，便于单测与替换后端。
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path


class SpecError(ValueError):
    """部署规格不合法。"""


@dataclass(frozen=True)
class ServiceDefinition:
    """一个 Ambari 服务的组件构成。

    ``servers`` 是服务端组件，``clients`` 是客户端组件；
    ``multi`` 里的组件会铺到所有节点，其余只落在第一台。
    """

    name: str
    servers: tuple[str, ...]
    clients: tuple[str, ...] = ()
    multi: frozenset[str] = frozenset()
    include_in_blueprint: bool = True

    @property
    def components(self) -> tuple[str, ...]:
        return self.servers + self.clients


#: 与 Ambari BIGTOP stack 名称对齐的组件目录。
#:
#: 注意：这是「声明能力」，能否真正装上取决于仓库里有没有对应 RPM；
#: 这一点和 ambari-community 镜像的行为一致（校验只查目录，不查包）。
SERVICE_CATALOG: dict[str, ServiceDefinition] = {
    "ambari": ServiceDefinition(
        name="ambari",
        servers=(),
        clients=(),
        include_in_blueprint=False,
    ),
    "zookeeper": ServiceDefinition(
        name="zookeeper",
        servers=("ZOOKEEPER_SERVER",),
        clients=("ZOOKEEPER_CLIENT",),
        multi=frozenset({"ZOOKEEPER_SERVER"}),
    ),
    "hdfs": ServiceDefinition(
        name="hdfs",
        servers=("NAMENODE", "SECONDARY_NAMENODE", "DATANODE"),
        clients=("HDFS_CLIENT",),
        multi=frozenset({"DATANODE"}),
    ),
    "yarn": ServiceDefinition(
        name="yarn",
        servers=(
            "RESOURCEMANAGER",
            "NODEMANAGER",
            "HISTORY_SERVER",
            "APP_TIMELINE_SERVER",
        ),
        clients=("YARN_CLIENT",),
        multi=frozenset({"NODEMANAGER"}),
    ),
    "hive": ServiceDefinition(
        name="hive",
        servers=("HIVE_METASTORE", "HIVE_SERVER", "MYSQL_SERVER"),
        clients=("HIVE_CLIENT",),
    ),
    "hbase": ServiceDefinition(
        name="hbase",
        servers=("HBASE_MASTER", "HBASE_REGIONSERVER"),
        clients=("HBASE_CLIENT",),
        multi=frozenset({"HBASE_REGIONSERVER"}),
    ),
    "metrics": ServiceDefinition(
        name="metrics",
        servers=("METRICS_COLLECTOR", "METRICS_MONITOR"),
        clients=(),
        multi=frozenset({"METRICS_MONITOR"}),
    ),
    "kafka": ServiceDefinition(
        name="kafka",
        servers=("KAFKA_BROKER",),
        clients=("KAFKA_CLIENT",),
        multi=frozenset({"KAFKA_BROKER"}),
    ),
    "spark": ServiceDefinition(
        name="spark",
        servers=("SPARK_JOBHISTORYSERVER",),
        clients=("SPARK_CLIENT",),
    ),
}

#: 建集群时服务的推荐顺序（依赖在前）。
SERVICE_ORDER: tuple[str, ...] = (
    "zookeeper",
    "hdfs",
    "yarn",
    "hive",
    "hbase",
    "metrics",
    "kafka",
    "spark",
)

#: 默认测试集合：与 ambari-community 的默认拓扑对齐。
DEFAULT_SERVICES: tuple[str, ...] = (
    "ambari",
    "zookeeper",
    "hdfs",
    "yarn",
    "hive",
    "hbase",
    "metrics",
)

_MEMORY_RE = re.compile(r"^(\d+)([gGmM])$")


def normalize_services(raw: str | tuple[str, ...] | list[str]) -> tuple[str, ...]:
    """把 ``a,b,c`` 形式的服务列表去空白、去重，并校验是否在目录里。"""
    if isinstance(raw, str):
        items = raw.split(",")
    else:
        items = list(raw)
    seen: list[str] = []
    for item in items:
        name = item.strip()
        if not name:
            continue
        if name not in SERVICE_CATALOG:
            raise SpecError(
                f"未知服务 {name!r}；可用：{', '.join(sorted(SERVICE_CATALOG))}"
            )
        if name not in seen:
            seen.append(name)
    if not seen:
        raise SpecError("至少需要一个服务")
    return tuple(seen)


def ordered_services(services: tuple[str, ...]) -> tuple[str, ...]:
    """按依赖顺序排列，未在 ``SERVICE_ORDER`` 里的服务排在最后。"""
    rank = {name: index for index, name in enumerate(SERVICE_ORDER)}
    return tuple(
        sorted(
            services,
            key=lambda name: (rank.get(name, len(SERVICE_ORDER)), name),
        )
    )


@dataclass(frozen=True)
class DeploymentSpec:
    """一次测试部署的完整输入。"""

    work_dir: Path
    repo_dir: Path
    services: tuple[str, ...] = DEFAULT_SERVICES
    nodes: int = 3
    memory: str = "8g"
    port: int = 8080
    image: str = ""
    base_image: str = "rockylinux/rockylinux:8.10"
    stack_name: str = "BIGTOP"
    stack_version: str = "3.6.0"
    cluster_name: str = "redoop_test"
    install_prefix: str = "/usr/bigtop/3.6.0"
    ambari_user: str = "admin"
    ambari_password: str = "admin"
    deployment_id: str = ""
    offline: bool = False
    base_rpms: Path | None = None
    extra: dict = field(default_factory=dict, compare=False)

    # ------------------------------------------------------------------ 校验
    def validate(self) -> None:
        if not 1 <= self.nodes <= 9:
            raise SpecError(f"nodes 必须在 1..9 之间，当前 {self.nodes}")
        match = _MEMORY_RE.match(self.memory)
        if not match:
            raise SpecError(f"memory 需形如 8g/4096m，当前 {self.memory!r}")
        amount = int(match.group(1))
        if match.group(2).lower() == "g":
            amount *= 1024
        if amount < 1024:
            raise SpecError("memory 至少 1g")
        if not 1 <= self.port <= 65535:
            raise SpecError(f"port 越界：{self.port}")
        if not self.services:
            raise SpecError("services 不能为空")
        if not self.repo_dir.is_dir():
            raise SpecError(f"RPM 仓库目录不存在：{self.repo_dir}")
        if not any(self.repo_dir.rglob("*.rpm")):
            raise SpecError(f"RPM 仓库目录里没有 rpm：{self.repo_dir}")
        if self.base_rpms is not None and not Path(self.base_rpms).is_dir():
            raise SpecError(f"--base-rpms 目录不存在：{self.base_rpms}")
        if self.image and "@sha256:" not in self.image:
            raise SpecError("给定 --image 时必须带 @sha256 摘要，避免跑错镜像")

    # ------------------------------------------------------------- 派生属性
    @property
    def id(self) -> str:
        """稳定的部署标识，用于容器/网络命名。"""
        if self.deployment_id:
            return self.deployment_id
        digest = self.fingerprint()[:8]
        return f"{self.cluster_name}-{digest}"

    @property
    def cluster_services(self) -> tuple[str, ...]:
        """真正进 blueprint 的服务（去掉 ambari 自身）。"""
        return tuple(
            name
            for name in ordered_services(self.services)
            if SERVICE_CATALOG[name].include_in_blueprint
        )

    @property
    def nodes_named(self) -> tuple[str, ...]:
        return tuple(f"node{index}" for index in range(1, self.nodes + 1))

    def fingerprint(self) -> str:
        payload = {
            "services": list(self.services),
            "nodes": self.nodes,
            "memory": self.memory,
            "port": self.port,
            "repo": str(self.repo_dir),
            "stack": [self.stack_name, self.stack_version],
            "prefix": self.install_prefix,
            "base_image": self.base_image,
        }
        blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict:
        return {
            "deployment_id": self.id,
            "cluster_name": self.cluster_name,
            "services": list(self.services),
            "cluster_services": list(self.cluster_services),
            "nodes": self.nodes,
            "hosts": list(self.nodes_named),
            "memory": self.memory,
            "port": self.port,
            "repo_dir": str(self.repo_dir),
            "image": self.image,
            "base_image": self.base_image,
            "stack": {"name": self.stack_name, "version": self.stack_version},
            "install_prefix": self.install_prefix,
            "offline": self.offline,
            "base_rpms": str(self.base_rpms) if self.base_rpms else "",
            "fingerprint": self.fingerprint(),
        }

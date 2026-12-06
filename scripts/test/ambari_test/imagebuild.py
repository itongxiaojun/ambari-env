"""用本地 RPM 目录构建测试运行时镜像。

两种模式：

- **在线/完整基线**（默认）：从 base image 用 dnf 装系统依赖，再放本地仓库。
- **离线基线**（``--offline``）：base image 已自带 JDK/python，额外系统包由
  ``--base-rpms`` 目录提供，全程 ``--disablerepo='*'``，不访问网络。

组件 rpm 在镜像构建期就装好：这样 Ambari 后续的 `yum install` 变成 no-op，
避免内网/离线环境里 Ambari 自己配的远端仓库不可达导致安装失败。
"""

from __future__ import annotations

import shutil
from pathlib import Path

from ambari_test.model import DeploymentSpec, SERVICE_CATALOG
from ambari_test.runner import CommandError, Runner

REPO_AMBARI_DIR = "/opt/ambari/packages/ambari"
REPO_BIGTOP_DIR = "/opt/ambari/packages/bigtop"
REPO_FILE = "/etc/yum.repos.d/redoop-test.repo"

#: 在线模式下的最小系统依赖。
BASE_PACKAGES = (
    "java-1.8.0-openjdk-headless",
    "java-17-openjdk-headless",
    "postgresql-server",
    "python39",
    "python3",
    "sudo",
    "tar",
    "gzip",
    "hostname",
    "iproute",
    "net-tools",
    "nc",
    "psmisc",
    "initscripts",
    "procps-ng",
    "openssl",
    "which",
)

#: 服务 → 需要预装的 Bigtop 包名（安装期就装好，运行期才不依赖网络）。
SERVICE_PACKAGES: dict[str, tuple[str, ...]] = {
    "zookeeper": ("bigtop-utils", "bigtop-select", "zookeeper_3_6_0"),
    "hdfs": (
        "bigtop-utils",
        "bigtop-select",
        "hadoop_3_6_0",
        "hadoop_3_6_0-client",
    ),
    "yarn": (
        "bigtop-utils",
        "bigtop-select",
        "hadoop_3_6_0",
        "hadoop_3_6_0-client",
    ),
    "hive": ("bigtop-utils", "bigtop-select", "hive_3_6_0"),
    "hbase": ("bigtop-utils", "bigtop-select", "hbase_3_6_0"),
    "metrics": (),
    "kafka": ("bigtop-utils", "bigtop-select", "kafka_3_6_0"),
    "spark": ("bigtop-utils", "bigtop-select", "spark_3_6_0"),
}


def component_packages(spec: DeploymentSpec) -> tuple[str, ...]:
    """按选中服务汇总要预装的包名（去重、保序）。"""
    packages: list[str] = []
    for service in spec.cluster_services:
        if not SERVICE_CATALOG[service].include_in_blueprint:
            continue
        for package in SERVICE_PACKAGES.get(service, ()):
            if package not in packages:
                packages.append(package)
    return tuple(packages)


def collect_rpms(repo_dir: Path) -> dict[str, list[Path]]:
    """把 RPM 分成 ambari / bigtop 两组（按包名前缀）。"""
    ambari: list[Path] = []
    bigtop: list[Path] = []
    for rpm in sorted(repo_dir.rglob("*.rpm")):
        name = rpm.name.lower()
        if name.startswith(("ambari-", "ambari_", "ambari-metrics")):
            ambari.append(rpm)
        else:
            bigtop.append(rpm)
    return {"ambari": ambari, "bigtop": bigtop}


def repo_file_content(spec: DeploymentSpec) -> str:
    return (
        "[redoop-test-ambari]\n"
        "name=redoop-test-ambari\n"
        f"baseurl=file://{REPO_AMBARI_DIR}\n"
        "enabled=1\n"
        "gpgcheck=0\n"
        "\n"
        "[redoop-test-bigtop]\n"
        "name=redoop-test-bigtop\n"
        f"baseurl=file://{REPO_BIGTOP_DIR}\n"
        "enabled=1\n"
        "gpgcheck=0\n"
    )


def render_dockerfile(
    spec: DeploymentSpec,
    groups: dict[str, list[Path]],
    *,
    offline: bool = False,
    base_rpms: Path | None = None,
) -> str:
    """生成 Dockerfile；内容会落到工作目录作为证据。"""
    lines = [
        f"# 由 ambari-env 测试工具链生成；spec fingerprint={spec.fingerprint()}",
        f"# 模式：{'离线基线' if offline else '在线基线'}",
        f"FROM {spec.base_image}",
        "",
    ]

    if offline:
        if base_rpms:
            lines += [
                "# 0) 离线系统包（由 --base-rpms 提供）",
                "COPY base-rpms/ /tmp/redoop-base-rpms/",
                "RUN dnf -y --disablerepo='*' --nogpgcheck install /tmp/redoop-base-rpms/*.rpm \\",
                " || rpm -ivh --nodeps /tmp/redoop-base-rpms/*.rpm || true",
                "",
            ]
    else:
        packages = " ".join(BASE_PACKAGES)
        lines += [
            "# 0) 基线系统依赖",
            f"RUN dnf -y install {packages} && dnf -y clean all",
            "",
        ]

    lines += [
        "# 1) 内置本地 yum 仓库，运行期不访问外网",
        f"COPY rpms/ambari/ {REPO_AMBARI_DIR}/",
        f"COPY rpms/bigtop/ {REPO_BIGTOP_DIR}/",
        f"COPY redoop-test.repo {REPO_FILE}",
        "RUN printf 'skip_if_unavailable=True\\n' >> /etc/dnf/dnf.conf",
        "",
    ]

    components = component_packages(spec)
    if components:
        joined = " ".join(components)
        lines += [
            f"# 2) 预装组件包：{joined}",
            "RUN dnf -y --disablerepo='*' --nogpgcheck install "
            f"{joined} \\",
            " || rpm -ivh --nodeps "
            f"{REPO_BIGTOP_DIR}/*.rpm || true",
            "",
        ]

    lines += [
        "# 3) 容器常驻；由编排逐阶段 exec，不依赖 systemd",
        'CMD ["sleep", "infinity"]',
        "",
        f'LABEL org.apache.ambari-env.test.fingerprint="{spec.fingerprint()}"',
        f'LABEL org.apache.ambari-env.test.stack="{spec.stack_name}-{spec.stack_version}"',
        f'LABEL org.apache.ambari-env.test.services="{",".join(spec.services)}"',
        f'LABEL org.apache.ambari-env.test.offline="{str(offline).lower()}"',
        "",
    ]
    return "\n".join(lines)


def prepare_context(
    spec: DeploymentSpec,
    context_dir: Path,
    *,
    offline: bool = False,
    base_rpms: Path | None = None,
) -> Path:
    """准备 docker build 上下文：rpms/ + repo 文件 + Dockerfile（可选 base-rpms/）。"""
    if context_dir.exists():
        shutil.rmtree(context_dir)
    (context_dir / "rpms" / "ambari").mkdir(parents=True)
    (context_dir / "rpms" / "bigtop").mkdir(parents=True)

    groups = collect_rpms(spec.repo_dir)
    for group, files in groups.items():
        for rpm in files:
            shutil.copy2(rpm, context_dir / "rpms" / group / rpm.name)

    if offline and base_rpms:
        target = context_dir / "base-rpms"
        target.mkdir()
        for rpm in sorted(Path(base_rpms).rglob("*.rpm")):
            shutil.copy2(rpm, target / rpm.name)

    (context_dir / "redoop-test.repo").write_text(repo_file_content(spec), encoding="utf-8")
    (context_dir / "Dockerfile").write_text(
        render_dockerfile(spec, groups, offline=offline, base_rpms=base_rpms),
        encoding="utf-8",
    )
    return context_dir


def image_tag(spec: DeploymentSpec, offline: bool = False) -> str:
    suffix = "-offline" if offline else ""
    return f"redoop-test-runtime:{spec.fingerprint()[:12]}{suffix}"


def build_runtime_image(
    runner: Runner,
    spec: DeploymentSpec,
    work_root: Path,
    *,
    no_cache: bool = False,
    offline: bool = False,
    base_rpms: Path | None = None,
) -> tuple[str, dict]:
    """构建镜像并返回 (tag, 统计信息)。"""
    context_dir = prepare_context(
        spec, work_root / "image-context", offline=offline, base_rpms=base_rpms
    )
    tag = image_tag(spec, offline=offline)
    argv = ["docker", "build", "-t", tag, "-f", str(context_dir / "Dockerfile")]
    if no_cache:
        argv.append("--no-cache")
    argv.append(str(context_dir))
    result = runner.run(argv)
    if not result.ok:
        raise CommandError("docker build 运行时镜像", result)

    groups = collect_rpms(spec.repo_dir)
    info = {
        "image": tag,
        "context": str(context_dir),
        "offline": offline,
        "base_rpms": str(base_rpms) if base_rpms else "",
        "ambari_rpms": len(groups["ambari"]),
        "bigtop_rpms": len(groups["bigtop"]),
        "components": list(component_packages(spec)),
        "base_image": spec.base_image,
    }
    return tag, info


def image_id(runner: Runner, tag: str) -> str:
    result = runner.run(["docker", "image", "inspect", "--format", "{{.Id}}", tag])
    return result.stdout.strip() or "unknown"

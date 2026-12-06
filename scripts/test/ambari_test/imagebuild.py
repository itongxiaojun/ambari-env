"""用本地 RPM 目录构建测试运行时镜像。

对应 ambari-community 镜像里的 ``verified-binary-repack``：
把「我们自己编出来的 rpm」放进镜像的固定仓库路径，镜像内不访问外网 yum。
"""

from __future__ import annotations

import shutil
from pathlib import Path

from ambari_test.model import DeploymentSpec
from ambari_test.runner import CommandError, Runner

REPO_AMBARI_DIR = "/opt/ambari/packages/ambari"
REPO_BIGTOP_DIR = "/opt/ambari/packages/bigtop"
REPO_FILE = "/etc/yum.repos.d/redoop-test.repo"

#: 镜像内需要的最小系统依赖。ambari-server 由 rpm 自带 JVM 依赖声明，
#: 这里显式安装的是「容器里跑服务端最少要有的东西」。
BASE_PACKAGES = (
    "java-1.8.0-openjdk-headless",
    "java-17-openjdk-headless",
    "postgresql-server",
    "python3",
    "sudo",
    "tar",
    "gzip",
    "hostname",
    "iproute",
    "net-tools",
    "openssl",
    "which",
)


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


def render_dockerfile(spec: DeploymentSpec, groups: dict[str, list[Path]]) -> str:
    """生成 Dockerfile；文件内容会原样落到工作目录作为证据。"""
    packages = " ".join(BASE_PACKAGES)
    lines = [
        f"# 由 ambari-env 测试工具链生成；spec fingerprint={spec.fingerprint()}",
        f"FROM {spec.base_image}",
        "",
        "# 1) 内置本地 yum 仓库，运行期不访问外网",
        f"COPY rpms/ambari/ {REPO_AMBARI_DIR}/",
        f"COPY rpms/bigtop/ {REPO_BIGTOP_DIR}/",
        f"COPY redoop-test.repo {REPO_FILE}",
        "",
        "# 2) 基础依赖 + 建立仓库元数据",
        f"RUN dnf -y install {packages} \\",
        " && dnf -y makecache \\",
        " && (command -v createrepo_c >/dev/null 2>&1 || dnf -y install createrepo_c) \\",
        f" && createrepo_c {REPO_AMBARI_DIR} && createrepo_c {REPO_BIGTOP_DIR} \\",
        " && dnf -y clean all",
        "",
        "# 3) 集群节点需要 systemd/特权模式；保持容器常驻便于逐阶段 exec",
        "STOPSIGNAL SIGRTMIN+3",
        "CMD [\"/sbin/init\"]",
        "",
        f"LABEL org.apache.ambari-env.test.fingerprint=\"{spec.fingerprint()}\"",
        f"LABEL org.apache.ambari-env.test.stack=\"{spec.stack_name}-{spec.stack_version}\"",
        f"LABEL org.apache.ambari-env.test.services=\"{','.join(spec.services)}\"",
        "",
    ]
    return "\n".join(lines)


def prepare_context(spec: DeploymentSpec, context_dir: Path) -> Path:
    """准备 docker build 上下文：rpms/ + repo 文件 + Dockerfile。"""
    if context_dir.exists():
        shutil.rmtree(context_dir)
    (context_dir / "rpms" / "ambari").mkdir(parents=True)
    (context_dir / "rpms" / "bigtop").mkdir(parents=True)

    groups = collect_rpms(spec.repo_dir)
    for group, files in groups.items():
        for rpm in files:
            shutil.copy2(rpm, context_dir / "rpms" / group / rpm.name)

    (context_dir / "redoop-test.repo").write_text(repo_file_content(spec), encoding="utf-8")
    (context_dir / "Dockerfile").write_text(
        render_dockerfile(spec, groups), encoding="utf-8"
    )
    return context_dir


def image_tag(spec: DeploymentSpec) -> str:
    return f"redoop-test-runtime:{spec.fingerprint()[:12]}"


def build_runtime_image(
    runner: Runner,
    spec: DeploymentSpec,
    work_root: Path,
    *,
    no_cache: bool = False,
) -> tuple[str, dict]:
    """构建镜像并返回 (tag, 统计信息)。"""
    context_dir = prepare_context(spec, work_root / "image-context")
    tag = image_tag(spec)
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
        "ambari_rpms": len(groups["ambari"]),
        "bigtop_rpms": len(groups["bigtop"]),
        "base_image": spec.base_image,
    }
    return tag, info


def image_id(runner: Runner, tag: str) -> str:
    result = runner.run(["docker", "image", "inspect", "--format", "{{.Id}}", tag])
    return result.stdout.strip() or "unknown"

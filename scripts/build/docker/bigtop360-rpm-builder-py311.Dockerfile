# Bigtop 3.6.0 构建镜像的 Python 3.11 派生层
#
# 背景：bigtop 3.6.0 的 airflow 是 2.11.0，要求 Python >= 3.8；
# 而基础镜像 bigtop360-rpm-builder:el8（Rocky 8.10）自带 python3 = 3.6.8，
# airflow 的 do-component-build 里 `python3 -m venv --upgrade-deps` 会直接报
#   venv: error: unrecognized arguments: --upgrade-deps
# 且即便去掉该参数，3.6 也装不了 airflow 2.11。
#
# 这里只在基础镜像上加装 Rocky 8 AppStream 的 python3.11（不动系统默认 python3，
# 避免影响其它组件），供 airflow Job 通过 IMAGE 参数指定使用。
#
# 构建（CI 主机无外网直连，需要 LAN 代理）：
#   docker build \
#     --build-arg http_proxy=http://192.168.100.107:7890 \
#     --build-arg https_proxy=http://192.168.100.107:7890 \
#     -f bigtop360-rpm-builder-py311.Dockerfile \
#     -t bigtop360-rpm-builder:el8-py311 .
#
# 主 Dockerfile 已把 python3.11 并入常规安装列表；下次完整重建主镜像后，
# 这个派生镜像就可以退役（airflow Job 把 IMAGE 改回 bigtop360-rpm-builder:el8 即可）。

FROM bigtop360-rpm-builder:el8

RUN set -eux; \
    dnf -y --setopt=install_weak_deps=False install \
      python3.11 python3.11-devel python3.11-pip; \
    dnf clean all && rm -rf /var/cache/dnf; \
    python3.11 -V; \
    python3.11 -m venv --copies --upgrade-deps /tmp/_venv_probe; \
    /tmp/_venv_probe/bin/python -V; \
    rm -rf /tmp/_venv_probe

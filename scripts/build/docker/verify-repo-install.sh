#!/bin/bash
# 仓库安装验证：在干净的 el8 容器里从 Nexus 仓库安装 Ambari 3.1.0 / Bigtop 3.6.0 的 rpm
#
# 前置：已执行 publish-to-nexus.sh
# 用法：NEXUS_HOST=192.168.100.103:8081 ./verify-repo-install.sh

set -e

NEXUS_HOST="${NEXUS_HOST:-192.168.100.103:8081}"
ROOT_PATH="${NEXUS_ROOT_PATH:-ambari-env/3.1.0-bigtop-3.6.0}"
IMAGE="${VERIFY_IMAGE:-rockylinux/rockylinux:8.10}"
AMBARI_BASE="http://${NEXUS_HOST}/repository/raw/${ROOT_PATH}/ambari310"
BIGTOP_BASE="http://${NEXUS_HOST}/repository/raw/${ROOT_PATH}/bigtop360"

docker run --rm --name ambari-env-verify "${IMAGE}" /bin/bash -lc "
set -e
cat > /etc/yum.repos.d/ambari-env.repo <<EOF
[ambari310]
name=ambari310
baseurl=${AMBARI_BASE}/
enabled=1
gpgcheck=0

[bigtop360]
name=bigtop360
baseurl=${BIGTOP_BASE}/
enabled=1
gpgcheck=0
EOF

echo '== 可用包'
dnf -q list --available ambari-server ambari-agent ambari-metrics kafka_3_6_0 zookeeper_3_6_0 2>/dev/null | tail -8

echo '== 安装 Ambari'
dnf -y --nogpgcheck --setopt=install_weak_deps=False install ambari-server ambari-agent >/tmp/ambari-install.log 2>&1 && echo 'ambari: OK' || { echo 'ambari: FAIL'; tail -20 /tmp/ambari-install.log; }

echo '== 安装 Ambari Metrics'
dnf -y --nogpgcheck --setopt=install_weak_deps=False install ambari-metrics >/tmp/metrics-install.log 2>&1 && echo 'metrics: OK' || { echo 'metrics: FAIL'; tail -20 /tmp/metrics-install.log; }

echo '== 安装 Bigtop 组件'
dnf -y --nogpgcheck --setopt=install_weak_deps=False install kafka_3_6_0 zookeeper_3_6_0 >/tmp/bigtop-install.log 2>&1 && echo 'bigtop: OK' || { echo 'bigtop: FAIL'; tail -20 /tmp/bigtop-install.log; }

echo '== 已安装包'
rpm -qa | grep -E '^(ambari|kafka|zookeeper|bigtop)' | sort
echo '== metrics 落盘'
ls -d /usr/lib/ambari-metrics* /usr/lib/python*/site-packages/ambari_metrics 2>/dev/null | head

echo '== 落盘路径'
ls -d /usr/lib/ambari-server 2>/dev/null || true
ls /usr/hdp/3.6.0 2>/dev/null || true
ls /var/lib/ambari-server/resources/stacks/BIGTOP 2>/dev/null || true
"

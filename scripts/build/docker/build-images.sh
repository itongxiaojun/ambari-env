#!/bin/bash
# 构建 ambari-env 用到的本地 docker 工具链镜像
#
#   ambari310-rpm-builder:el8   Ambari 3.1.0 / Ambari Plus 3.1.0 的 rpm 构建
#   bigtop360-rpm-builder:el8   Bigtop 3.6.0 的 rpm 构建（默认 /usr/bigtop 前缀）
#
# 用法：
#   ./build-images.sh                 # 全部
#   ./build-images.sh ambari310       # 只构建 Ambari 镜像
set -euo pipefail
cd "$(dirname "$0")"

AMBARI_IMAGE="${AMBARI_IMAGE:-ambari310-rpm-builder:el8}"
BIGTOP_IMAGE="${BIGTOP_IMAGE:-bigtop360-rpm-builder:el8}"

build_ambari() {
  echo "==== docker build -t ${AMBARI_IMAGE} -f ambari310-builder.Dockerfile ."
  docker build -t "${AMBARI_IMAGE}" -f ambari310-builder.Dockerfile .
}

build_bigtop() {
  echo "==== docker build -t ${BIGTOP_IMAGE} -f bigtop360-rpm-builder.Dockerfile ."
  docker build -t "${BIGTOP_IMAGE}" -f bigtop360-rpm-builder.Dockerfile .
}

targets="${*:-all}"
for t in $targets; do
  case "$t" in
    all)            build_ambari; build_bigtop ;;
    ambari|ambari310) build_ambari ;;
    bigtop|bigtop360) build_bigtop ;;
    *) echo "未知目标：$t"; exit 1 ;;
  esac
done
echo "== 镜像列表"
docker images --format '{{.Repository}}:{{.Tag}} {{.Size}}' | grep -E 'ambari310-rpm-builder|bigtop360-rpm-builder'

#!/bin/bash
# Ambari-3.1.0-rpm / Ambari-Metrics-3.1.0-rpm 编译产物的安装冒烟测试
#
# 在构建主机（fireflyer-0003 / 192.168.100.103）上，用 jialiangcai/ambari-community
# 自部署镜像拉一个干净的 3 节点集群，并把 Jenkins 编译出来的 ambari-server /
# ambari-agent / ambari-metrics 作为 "development repo" 装进去。
#
# 前置：
#   1) 镜像已在本机（无外网直连，docker daemon 不能 pull；镜像需经 LAN 代理取回后 docker load）
#   2) Jenkins 产物已下载到 RPM_DIR（默认 /opt/ambari-community/rpms）
#
# 用法：
#   ./ambari-community-smoke.sh [RUN_DIR] [PORT]
#
# 说明：镜像里的 `up` 不暴露 --ambari-rpms，所以这里直接调用同镜像内的底层命令
#       `python -m ambari_deploy.cli quickstart --ambari-rpms <dir>`。

set -euo pipefail

IMAGE_DIGEST=${IMAGE_DIGEST:-sha256:997c8088659c0d81cbef153de9b9cc4e5eb5e2ced9ec14b9805ef07f63f3e1db}
IMAGE=${IMAGE:-jialiangcai/ambari-community@${IMAGE_DIGEST}}
RUN_DIR=${1:-/opt/ambari-community/run1}
PORT=${2:-28080}
RPM_DIR=${RPM_DIR:-/opt/ambari-community/rpms}
NODES=${NODES:-3}
MEMORY=${MEMORY:-8g}
SERVICES=${SERVICES:-ambari,zookeeper,hdfs,yarn,hive,hbase,metrics}

mkdir -p "$RUN_DIR" "$RPM_DIR"
cd "$RUN_DIR"

exec docker run --rm --name ambari-community-test \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v "$RUN_DIR":"$RUN_DIR" \
  -v "$RPM_DIR":"$RPM_DIR":ro \
  -w "$RUN_DIR" \
  -e AMBARI_DEPLOY_PASSWORD=admin \
  --entrypoint /opt/ambari-deploy/.venv/bin/python \
  "$IMAGE" -m ambari_deploy.cli quickstart \
    --config "$RUN_DIR/community-deployment.yml" \
    --image "$IMAGE" \
    --nodes "$NODES" --memory "$MEMORY" --port "$PORT" \
    --services "$SERVICES" \
    --ambari-rpms "$RPM_DIR" \
    --state-dir "$RUN_DIR/.ambari-deploy"

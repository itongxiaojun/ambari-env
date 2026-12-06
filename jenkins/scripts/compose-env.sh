#!/bin/bash
# Licensed to the Apache Software Foundation (ASF) under one or more
# contributor license agreements. See the NOTICE file distributed with
# this work for additional information regarding copyright ownership.
# The ASF licenses this file to You under the Apache License, Version 2.0
# (the "License"); you may not use this file except in compliance with
# the License. You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# ambari-env 容器矩阵构建环境控制（3.0.1 线，docker-compose.yaml）
#
# 用法：
#   compose-env.sh up       # 准备目录 + docker compose up -d <节点...>
#   compose-env.sh wait     # 等待各节点初始化完成（容器内 sshd -D 就绪）
#   compose-env.sh status   # 查看容器状态
#   compose-env.sh down     # 停止并删除容器（保留 common/data 下的产物）
#
# 环境变量：
#   AMBARI_ENV_HOME   仓库目录，默认脚本上两级
#   COMPOSE_FILE      compose 文件，默认 $AMBARI_ENV_HOME/docker-compose.yaml
#   NODES             逗号分隔的节点名，默认 rocky8
#   INIT_TIMEOUT_MIN  等待就绪超时（分钟），默认 180
#   POLL_SECONDS      轮询间隔（秒），默认 30

set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
REPO_ROOT=${AMBARI_ENV_HOME:-$(cd "$HERE/../.." && pwd)}
COMPOSE_FILE=${COMPOSE_FILE:-$REPO_ROOT/docker-compose.yaml}
NODES_CSV=${NODES:-rocky8}
IFS=',' read -r -a NODE_ARR <<<"$NODES_CSV"
INIT_TIMEOUT_MIN=${INIT_TIMEOUT_MIN:-180}
POLL_SECONDS=${POLL_SECONDS:-30}

log() { printf '\n==> %s\n' "$*"; }
die() { echo "[ERROR] $*" >&2; exit 1; }

dc() { docker compose -f "$COMPOSE_FILE" "$@"; }

prepare_dirs() {
  # 等价于 run.sh 的准备动作：nexus 数据目录 + compose 声明但仓库中可能缺失的挂载点
  mkdir -p "$REPO_ROOT/common/data/nexus-data"
  mkdir -p "$REPO_ROOT/common/etc/apt/ubuntu2204/sources.list.d"
  mkdir -p "$REPO_ROOT/common/etc/yum.repos.d/kylin-v10"
  chmod -R 777 "$REPO_ROOT/common" 2>/dev/null || true
}

node_ready() {
  local node=$1
  docker exec "$node" bash -lc '
    if command -v ps >/dev/null 2>&1; then
      ps -ef | grep -q "[s]shd -D"
    else
      pgrep -f "sshd -D" >/dev/null 2>&1
    fi
  ' >/dev/null 2>&1
}

cmd=${1:-}
case "$cmd" in
  up)
    [ -f "$COMPOSE_FILE" ] || die "缺少 compose 文件: $COMPOSE_FILE"
    prepare_dirs
    log "启动节点: ${NODE_ARR[*]}"
    dc up -d "${NODE_ARR[@]}"
    dc ps
    ;;

  wait)
    deadline=$(( $(date +%s) + INIT_TIMEOUT_MIN * 60 ))
    for node in "${NODE_ARR[@]}"; do
      log "等待节点 ${node} 初始化完成（超时 ${INIT_TIMEOUT_MIN} 分钟）"
      while :; do
        status=$(docker inspect -f '{{.State.Status}}' "$node" 2>/dev/null || echo missing)
        case "$status" in
          running)
            if node_ready "$node"; then
              log "节点 ${node} 已就绪"
              break
            fi
            ;;
          exited|dead)
            die "节点 ${node} 容器已退出（$status）：docker logs --tail 100 $node"
            ;;
          missing)
            die "节点 ${node} 容器不存在：先执行 compose-env.sh up"
            ;;
          *)
            : # created / restarting，继续等
            ;;
        esac
        [ "$(date +%s)" -lt "$deadline" ] || \
          die "等待节点 ${node} 超时（${INIT_TIMEOUT_MIN} 分钟）：docker logs --tail 100 $node"
        sleep "$POLL_SECONDS"
      done
    done
    log "全部节点就绪: ${NODE_ARR[*]}"
    ;;

  status)
    dc ps
    ;;

  down)
    log "停止并清理容器: ${NODE_ARR[*]}"
    dc down --remove-orphans || true
    ;;

  *)
    die "用法: $0 {up|wait|status|down}"
    ;;
esac

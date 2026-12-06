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
# 在指定 compose 节点容器内执行一个编译任务（3.0.1 线）。
#
# 用法：
#   compose-build.sh <节点> <任务>
#     节点: rocky8 | ubuntu22 | kylinv10 | kylinv10-arm
#     任务: ambari3 | bigtop3 | ambari-infra | ambari-metrics
#
# 说明：脚本在节点容器内以 root 执行（构建需要写 /opt/modules 与 /data/*-package），
#       节点内的初始化（换源、JDK/Maven/Gradle、源码克隆）由 master_*.sh 负责，
#       本脚本只负责“选对入口并跑起来”，与手工执行 /scripts/build/... 完全一致。

set -euo pipefail

NODE=${1:-}
TASK=${2:-}
if [ -z "$NODE" ] || [ -z "$TASK" ]; then
  echo "用法: $0 <rocky8|ubuntu22|kylinv10|kylinv10-arm> <ambari3|bigtop3|ambari-infra|ambari-metrics>" >&2
  exit 2
fi

case "$NODE" in
  rocky8)
    AMBARI3=/scripts/build/ambari3/el8/build_ambari_all.sh
    BIGTOP3=/scripts/build/bigtop3/el8/build_bigtop_all.sh
    ;;
  ubuntu22)
    AMBARI3=/scripts/build/ambari3/ub2204/build_ambari_all.sh
    BIGTOP3=/scripts/build/bigtop3/ub2204/build_bigtop_all.sh
    ;;
  kylinv10)
    AMBARI3=/scripts/build/ambari3/kylinv10/build_ambari_all.sh
    BIGTOP3=/scripts/build/bigtop3/ky10-x86/build_bigtop_all.sh
    ;;
  kylinv10-arm)
    AMBARI3=/scripts/build/ambari3/kylinv10arm/build_ambari_all.sh
    BIGTOP3=""
    ;;
  *)
    echo "未知节点: $NODE" >&2
    exit 2
    ;;
esac

case "$TASK" in
  ambari3)
    SCRIPT=$AMBARI3
    ;;
  bigtop3)
    SCRIPT=$BIGTOP3
    if [ -z "$SCRIPT" ]; then
      echo "节点 $NODE 没有 bigtop3 构建入口（bigtop3 只有 el7/el8/ky10-x86/ub2204）" >&2
      exit 2
    fi
    ;;
  ambari-infra)
    SCRIPT=/scripts/build/ambari-infra/build.sh
    ;;
  ambari-metrics)
    SCRIPT=/scripts/build/ambari-metrics/build.sh
    ;;
  *)
    echo "未知任务: $TASK" >&2
    exit 2
    ;;
esac

echo "节点=${NODE}  任务=${TASK}  入口=${SCRIPT}"
docker exec -u root "$NODE" bash -lc "test -f ${SCRIPT} || { echo '节点内缺少 ${SCRIPT}' >&2; exit 2; }"
docker exec -u root "$NODE" bash -lc "set -e; bash ${SCRIPT}"

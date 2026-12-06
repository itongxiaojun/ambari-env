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
# Author: JaneTTR
#
# 按 Bigtop 依赖顺序逐个编译 3.6.0 组件（默认安装前缀 /usr/bigtop）
#
# 依赖顺序（bigtop.bom 的 dependencies）：
#   bigtop-utils -> bigtop-groovy / bigtop-jsvc -> zookeeper -> hadoop
#   -> hbase -> hive -> phoenix -> tez -> spark -> ranger
#   （hadoop 是其余大数据组件的编译基础；hbase 先于 hive，hbase/hive 先于 phoenix）
#
# 用法：
#   ./build-components.sh                      # 默认组件序列
#   COMPONENTS="hadoop hive" ./build-components.sh
#   BIGTOP_PARENT_DIR=/usr/bigtop ./build-components.sh
#   CLEAN_BUILD=0 ./build-components.sh        # 保留 build/<c> 便于续编

set -uo pipefail

WORK_ROOT="${WORK_ROOT:-$HOME/work/ambari-env-build}"
BIGTOP_SRC="${BIGTOP_SRC:-$WORK_ROOT/fork-bigtop}"
IMAGE="${BIGTOP_RPM_BUILDER_IMAGE:-bigtop360-rpm-builder:el8}"
PARENT_DIR="${BIGTOP_PARENT_DIR:-/usr/bigtop}"
OUT_DIR="${OUT_DIR:-$WORK_ROOT/out360rpm-bigtop}"
LOG_DIR="${LOG_DIR:-$WORK_ROOT/component-logs}"
COMPONENTS="${COMPONENTS:-bigtop-utils bigtop-groovy bigtop-jsvc zookeeper hadoop hbase hive phoenix tez spark ranger}"
CLEAN_BUILD="${CLEAN_BUILD:-1}"

mkdir -p "$OUT_DIR" "$LOG_DIR"

run_one() {
  local c=$1
  local logf="$LOG_DIR/$c.log"
  echo "########## $(date '+%F %T') START $c"
  # 先清理该组件的 build/output：Bigtop 的 xxx-rpm 任务看到既有 rpm 会直接 "Nothing to do"，
  # 切换 parentDir（或改 patch/spec）后必须强制重编，否则会收集到旧前缀的包。
  if [ "$CLEAN_BUILD" = "1" ]; then
    rm -rf "${BIGTOP_SRC:?}/build/$c" "${BIGTOP_SRC:?}/output/$c" 2>/dev/null || true
  fi
  docker run --rm --name "bt360-$c" \
    -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0="*" \
    -v "$BIGTOP_SRC":/bigtop -w /bigtop "$IMAGE" /bin/bash -lc "
      gradle --no-daemon -PparentDir=${PARENT_DIR} -PpkgSuffix -Dbuildwithdeps=false ${c}-rpm > /tmp/${c}.log 2>&1
      rc=\$?
      mkdir -p /bigtop/component-logs && cp /tmp/${c}.log /bigtop/component-logs/
      tail -5 /tmp/${c}.log
      exit \$rc
    " > "$logf" 2>&1
  local rc=$?
  echo "########## $(date '+%F %T') END $c rc=$rc"
  if [ -d "$BIGTOP_SRC/output/$c" ]; then
    find "$BIGTOP_SRC/output/$c" -name '*.rpm' -not -name '*.src.rpm' -not -name '*debug*' \
      -exec cp -f {} "$OUT_DIR/" \; 2>/dev/null
  fi
  if [ "$CLEAN_BUILD" = "1" ] && { [ "$c" != "hadoop" ] || [ $rc -eq 0 ]; }; then
    rm -rf "${BIGTOP_SRC:?}/build/$c" 2>/dev/null || true
  fi
  df -h / | tail -1 || true
  return $rc
}

failed=()
for c in $COMPONENTS; do
  if run_one "$c"; then
    echo "[OK] $c"
  else
    echo "[FAIL] $c"
    failed+=("$c")
  fi
done

echo "== 汇总"
echo "产物目录：$OUT_DIR（$(ls "$OUT_DIR" 2>/dev/null | wc -l) 个 rpm）"
if [ ${#failed[@]} -gt 0 ]; then
  echo "失败组件：${failed[*]}"
  exit 1
fi

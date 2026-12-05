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
# 逐个构建 Bigtop 3.6.0 组件（rpm，安装前缀 /usr/bigtop），单个失败不中断后续组件。
#
# 用法：
#   ./build-components.sh hive hbase phoenix tez spark ranger
#   KEEP_BUILD=1 ./build-components.sh spark       # 保留 build/<component>（默认构建后清理，省磁盘）
#   OUT_DIR=... ./build-components.sh ...
#
# 说明：
#   - 用 fork 的 bigtop-3.6.0 源码 + 已验证的 bigtop360-rpm-builder:el8 镜像
#   - 每个组件单独一次 gradle 调用，日志落在 $LOG_DIR/<component>.log
#   - 成功后把 rpm 收集到 $OUT_DIR，再按 KEEP_BUILD 决定是否清理 build/<component>

set -uo pipefail

SRC="${BIGTOP_SRC:-$HOME/work/ambari-env-build/fork-bigtop}"
IMG="${BIGTOP_RPM_BUILDER_IMAGE:-bigtop360-rpm-builder:el8}"
OUT="${OUT_DIR:-$HOME/work/ambari-env-build/out360rpm}"
LOG_DIR="${LOG_DIR:-$HOME/work/ambari-env-build/logs}"
PARENT_DIR="${BIGTOP_PARENT_DIR:-/usr/bigtop}"
WITHDEPS="${BIGTOP_BUILD_WITHDEPS:-true}"
KEEP_BUILD="${KEEP_BUILD:-0}"

mkdir -p "$OUT" "$LOG_DIR"
[ -d "$SRC/.git" ] || { echo "缺少 bigtop 源码：$SRC" >&2; exit 1; }

declare -a OK=() FAIL=()
for c in "$@"; do
  ts=$(date '+%H:%M:%S')
  logf="$LOG_DIR/${c}.log"
  echo "[$ts] ===== $c 开始（日志：$logf）"
  start=$(date +%s)
  docker run --rm --name "bigtop-${c}" \
    -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0="*" \
    -v "$SRC":/bigtop -w /bigtop "$IMG" /bin/bash -lc "
      gradle --no-daemon -PparentDir=${PARENT_DIR} -PpkgSuffix -Dbuildwithdeps=${WITHDEPS} ${c}-rpm
    " >"$logf" 2>&1
  rc=$?
  cost=$(( $(date +%s) - start ))
  if [ $rc -ne 0 ]; then
    echo "[$ts] ----- $c 失败（${cost}s），错误摘要："
    grep -E "^\[ERROR\]|error:|Failed to execute goal|Bad exit status" "$logf" | tail -8
    FAIL+=("$c")
    continue
  fi
  # 收集 rpm（排除 src/debug）
  n=$(find "$SRC/output/$c" -name '*.rpm' -not -name '*.src.rpm' -not -name '*debug*' 2>/dev/null | wc -l)
  find "$SRC/output/$c" -name '*.rpm' -not -name '*.src.rpm' -not -name '*debug*' \
    -exec cp -f {} "$OUT"/ \; 2>/dev/null || true
  echo "[$ts] ----- $c 成功（${cost}s，${n} 个 rpm）"
  OK+=("$c")
  if [ "$KEEP_BUILD" != "1" ]; then
    rm -rf "$SRC/build/$c" 2>/dev/null || true
  fi
done

echo
echo "================ 汇总 ================"
echo "成功：${OK[*]:-无}"
echo "失败：${FAIL[*]:-无}"
echo "产物：$OUT"
exit 0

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
# 把 ambari-env 的 Ambari Plus 补丁集移植到 "Ambari 3.1.0 + BIGTOP/3.6.0"。
#
# 思路（已在 fireflyer 上实际执行并产出 fork 分支 ambari-plus-3.1.0-bigtop-3.6.0）：
#   1. 在 apache/ambari 的 release-3.0.0 上按顺序应用本仓库的 29 个补丁，重建 "Plus 3.0.1" 源码树
#      （实测 23/29 可应用；6 个依赖 solr_cloud_util_v2.py 的补丁在 3.0.0 上也不存在该文件）
#   2. 把重建出来的 stacks/BIGTOP/3.2.0（含全部自研组件）整体迁移为 3.1.0 中的 stacks/BIGTOP/3.6.0
#   3. 叠加 3.6.0 自带的版本相关配置（cluster-env/repoinfo/stack_packages/HIVE/FLINK/SOLR/RANGER_KMS）
#   4. 搬运 Python 资源侧改动（ambari-common/python、stack-hooks、custom_actions、ambari-server/python）
#   5. 提交到 fork 分支（Java/pom 侧改动因 3.1.0 已大改，本脚本不合并，见文档"未移植项"）
#
# 用法：
#   AMBARI_SRC=~/work/ambari/ambari PORT_WORK=~/work/ambari-port ./port_plus_patches_3_6_0.sh
#
# 说明：本脚本会修改 AMBARI_SRC 的工作区（新 stack 目录 + python 资源），执行前请确认分支干净。

set -euo pipefail

AMBARI_ENV_ROOT="${AMBARI_ENV_ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}"
AMBARI_SRC="${AMBARI_SRC:-$HOME/work/ambari-env-build/ambari}"
PORT_WORK="${PORT_WORK:-$HOME/work/ambari-port}"
BASE_TAG="${BASE_TAG:-release-3.0.0}"
PLUS_STACK="${PLUS_STACK:-3.2.0}"
TARGET_STACK="${TARGET_STACK:-3.6.0}"
PATCH_DIR="${AMBARI_ENV_ROOT}/scripts/build/ambari3/common"

log() { echo "[$(date '+%H:%M:%S')] $*"; }
die() { echo "[ERROR] $*" >&2; exit 1; }

[ -d "$AMBARI_SRC/.git" ] || die "AMBARI_SRC 不是 git 仓库：$AMBARI_SRC"
mkdir -p "$PORT_WORK"
cd "$PORT_WORK"

# ---------- 1. 重建 Plus 树 ----------
if [ ! -d "$PORT_WORK/ambari-plus-base/.git" ]; then
  log "克隆 apache/ambari（$BASE_TAG）到 $PORT_WORK/ambari-plus-base"
  git clone -q --branch "$BASE_TAG" --depth 1 https://github.com/apache/ambari.git ambari-plus-base
fi
PLUS="$PORT_WORK/ambari-plus-base"
cd "$PLUS"
git checkout -f -q "$BASE_TAG"
git clean -fdq

log "应用补丁集（顺序：patch2_0_0 → patch2_2_3）"
applied=0; failed=0
: > "$PORT_WORK/failed-patches.txt"
for p in $(ls "$PATCH_DIR"/patch2_0_0/*.diff \
              "$PATCH_DIR"/patch2_1_0/*.diff \
              "$PATCH_DIR"/patch2_2_0/*.diff \
              "$PATCH_DIR"/patch2_2_1/*.diff \
              "$PATCH_DIR"/patch2_2_2/*.diff \
              "$PATCH_DIR"/patch2_2_3/*.diff 2>/dev/null); do
  if git apply -p1 "$p" 2>/dev/null; then
    applied=$((applied+1))
  else
    failed=$((failed+1)); echo "$(basename "$p")" >> "$PORT_WORK/failed-patches.txt"
  fi
done
log "补丁应用：成功 ${applied}，失败 ${failed}（清单：$PORT_WORK/failed-patches.txt）"
[ "$applied" -gt 0 ] || die "没有补丁被应用，检查 PATCH_DIR=$PATCH_DIR"

# ---------- 2. 迁移 stack ----------
SDIR="ambari-server/src/main/resources/stacks/BIGTOP"
TARGET="$AMBARI_SRC/$SDIR/$TARGET_STACK"
[ -d "$PLUS/$SDIR/$PLUS_STACK" ] || die "Plus 树中找不到 $PLUS_STACK stack"
log "备份并替换 $TARGET"
rm -rf "$PORT_WORK/stack-thin-backup"
if [ -d "$TARGET" ] && git -C "$AMBARI_SRC" ls-files --error-unmatch "$SDIR/$TARGET_STACK" >/dev/null 2>&1; then
  cp -a "$TARGET" "$PORT_WORK/stack-thin-backup"
else
  git -C "$AMBARI_SRC" archive HEAD "$SDIR/$TARGET_STACK" 2>/dev/null | tar -x -C "$PORT_WORK" 2>/dev/null || true
  [ -d "$PORT_WORK/$TARGET_STACK" ] && mv "$PORT_WORK/$TARGET_STACK" "$PORT_WORK/stack-thin-backup"
fi
rm -rf "$TARGET"
mkdir -p "$(dirname "$TARGET")"
cp -a "$PLUS/$SDIR/$PLUS_STACK" "$TARGET"
log "stack 文件数：$(find "$TARGET" -type f | wc -l)"

# metainfo：独立 stack（不 extends）
python3 - "$TARGET/metainfo.xml" <<'PY'
import re,sys
p=sys.argv[1]
s=open(p).read()
s=re.sub(r'<active>.*?</active>','<active>true</active>',s)
s=re.sub(r'\s*<extends>.*?</extends>','',s)
open(p,'w').write(s)
PY

# ---------- 3. 叠加 3.6.0 版本相关配置 ----------
BK="$PORT_WORK/stack-thin-backup"
if [ -d "$BK" ]; then
  for rel in properties/stack_packages.json repos/repoinfo.xml configuration/cluster-env.xml; do
    [ -f "$BK/$rel" ] && { mkdir -p "$TARGET/$(dirname "$rel")"; cp -f "$BK/$rel" "$TARGET/$rel"; log "overlay: $rel"; }
  done
  for svc in HIVE FLINK SOLR RANGER_KMS; do
    [ -d "$BK/services/$svc" ] && cp -a "$BK/services/$svc/." "$TARGET/services/$svc/" && log "overlay service: $svc"
  done
fi

# ---------- 4. Python 资源 ----------------
for rel in \
  ambari-common/src/main/python \
  ambari-server/src/main/python \
  ambari-server/src/main/resources/stack-hooks \
  ambari-server/src/main/resources/custom_actions; do
  if [ -d "$PLUS/$rel" ]; then
    mkdir -p "$AMBARI_SRC/$rel"
    rsync -a "$PLUS/$rel/" "$AMBARI_SRC/$rel/"
    log "python 资源: $rel"
  fi
done

# ---------- 5. 结果 ----------
cd "$AMBARI_SRC"
log "变更统计："
git status --porcelain | awk '{print $1}' | sort | uniq -c
log "提示：Java/pom 侧改动未合并（3.1.0 已重构，强合并会破坏编译），详见 analysis/new-version-3.1.0-3.6.0.md"
log "提交示例：git add -A && git commit -m 'feat(stack): port BIGTOP/${TARGET_STACK} from ambari-env patch set'"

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
# 一键复现：Ambari 3.1.0 (Ambari Plus 3.1.0) + Bigtop 3.6.0 的 rpm 构建、仓库发布与安装验证
#
# 阶段：images -> sources -> ambari -> bigtop -> repo -> publish -> verify
#
# 示例：
#   ./build-all.sh                       # 全流程（默认）
#   ./build-all.sh --only sources,ambari # 只跑指定阶段
#   ./build-all.sh --skip verify         # 跳过某阶段
#   FORCE=1 ./build-all.sh               # 强制重建镜像/重新编包
#
# 所有可调参数见文件顶部变量，均可用同名环境变量覆盖。

set -euo pipefail

# ---------------- 路径与镜像 ----------------
WORK_ROOT="${WORK_ROOT:-$HOME/work/ambari-env-build}"
AMBARI_SRC="${AMBARI_SRC:-$WORK_ROOT/ambari}"
BIGTOP_SRC="${BIGTOP_SRC:-$WORK_ROOT/bigtop}"
AMBARI_OUT="${AMBARI_OUT:-$WORK_ROOT/out310}"
BIGTOP_OUT="${BIGTOP_OUT:-$WORK_ROOT/out360rpm}"
REPO_ROOT="${REPO_ROOT:-$WORK_ROOT/repo}"
LOG_DIR="${LOG_DIR:-$WORK_ROOT/logs}"
M2_DIR="${M2_DIR:-$WORK_ROOT/.m2}"

AMBARI_IMAGE="${AMBARI_IMAGE:-ambari310-rpm-builder:el8}"
BIGTOP_IMAGE="${BIGTOP_IMAGE:-bigtop360-rpm-builder:el8}"

# ---------------- 源码 ----------------
AMBARI_GIT_URL="${AMBARI_GIT_URL:-https://github.com/itongxiaojun/ambari.git}"
AMBARI_GIT_REF="${AMBARI_GIT_REF:-ambari-plus-3.1.0-bigtop-3.6.0}"
BIGTOP_GIT_URL="${BIGTOP_GIT_URL:-https://github.com/itongxiaojun/bigtop.git}"
BIGTOP_GIT_REF="${BIGTOP_GIT_REF:-bigtop-3.6.0}"

# ---------------- 构建参数 ----------------
AMBARI_METRICS_PROFILE="${AMBARI_METRICS_PROFILE:-metrics-rpm}"
AMBARI_METRICS_ARCH="${AMBARI_METRICS_ARCH:-x86_64}"
AMBARI_METRICS_VERSION="${AMBARI_METRICS_VERSION:-3.1.0.0}"
BIGTOP_PARENT_DIR="${BIGTOP_PARENT_DIR:-/usr/bigtop}"
# 是否连带构建依赖组件（hadoop 需要 zookeeper/bigtop-utils 等，建议 true）
BIGTOP_BUILD_WITHDEPS="${BIGTOP_BUILD_WITHDEPS:-false}"
# 默认只构建"从源码包重打包"的轻量组件，保证干净环境可复现；
# kafka/hadoop/hive 等需要现场编译（耗时长、依赖外网 maven），用 BIGTOP_COMPONENTS 显式开启。
BIGTOP_COMPONENTS="${BIGTOP_COMPONENTS:-bigtop-utils bigtop-select zookeeper}"
CREATEREPO_IMAGE="${CREATEREPO_IMAGE:-rockylinux/rockylinux:8.10}"
VERIFY_IMAGE="${VERIFY_IMAGE:-rockylinux/rockylinux:8.10}"

# ---------------- Nexus ----------------
NEXUS_URL="${NEXUS_URL:-http://127.0.0.1:8081}"
NEXUS_USER="${NEXUS_USER:-admin}"
NEXUS_PASS="${NEXUS_PASS:-admin123}"
NEXUS_RAW_REPO="${NEXUS_RAW_REPO:-raw}"
NEXUS_ROOT_PATH="${NEXUS_ROOT_PATH:-ambari-env/3.1.0-bigtop-3.6.0}"
NEXUS_HOST_FOR_CLIENT="${NEXUS_HOST_FOR_CLIENT:-192.168.100.103:8081}"

FORCE="${FORCE:-0}"
ALL_PHASES=(images sources ambari metrics bigtop repo publish verify)

# ---------------- 基础设施 ----------------
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
DOCKER_DIR="$(cd "$SCRIPT_DIR/../docker" && pwd)"
LOG_FILE=""

detect_docker() {
  if docker info >/dev/null 2>&1; then
    DOCKER="docker"
  elif sudo -n docker info >/dev/null 2>&1; then
    DOCKER="sudo -n docker"
  else
    echo "无法访问 docker daemon（既非当前用户，也无法免密 sudo）" >&2
    exit 1
  fi
}

log()  { echo "[$(date '+%H:%M:%S')] $*"; }
step() { log "==== $* ===="; }
die()  { echo "[ERROR] $*" >&2; exit 1; }

run_logged() {
  local title=$1; shift
  local logf="$LOG_DIR/${title}.log"
  LOG_FILE="$logf"
  step "$title（日志：$logf）"
  local start; start=$(date +%s)
  if "$@" >>"$logf" 2>&1; then
    log "完成 $title，用时 $(( $(date +%s) - start ))s"
  else
    log "失败 $title，末尾日志："
    tail -n 30 "$logf" >&2
    exit 1
  fi
}

preflight() {
  detect_docker
  command -v git >/dev/null || die "缺少 git"
  command -v curl >/dev/null || die "缺少 curl"
  mkdir -p "$WORK_ROOT" "$LOG_DIR" "$M2_DIR" "$AMBARI_OUT" "$BIGTOP_OUT" "$REPO_ROOT"
  local avail
  avail=$(df -Pk "$WORK_ROOT" | awk 'NR==2{print int($4/1024/1024)}')
  [ "$avail" -ge 25 ] || die "磁盘可用空间不足 25G（当前 ${avail}G）"
  log "工作目录 $WORK_ROOT，可用磁盘 ${avail}G，docker=$DOCKER"
}

# ---------------- 各阶段 ----------------
phase_images() {
  if [ "$FORCE" != "1" ] \
     && $DOCKER image inspect "$AMBARI_IMAGE" >/dev/null 2>&1 \
     && $DOCKER image inspect "$BIGTOP_IMAGE" >/dev/null 2>&1; then
    log "镜像已存在，跳过（FORCE=1 可强制重建）"
    return
  fi
  run_logged images bash -c "cd '$DOCKER_DIR' && AMBARI_IMAGE='$AMBARI_IMAGE' BIGTOP_IMAGE='$BIGTOP_IMAGE' ./build-images.sh"
}

phase_sources() {
  sync_repo() {
    local dir=$1 url=$2 ref=$3
    if [ -d "$dir/.git" ]; then
      log "更新 $dir（$ref）"
      git -C "$dir" fetch --all --prune --tags
      git -C "$dir" checkout -B "$ref" "origin/$ref" 2>/dev/null || git -C "$dir" checkout -f "$ref"
      git -C "$dir" reset --hard "origin/$ref" 2>/dev/null || true
    else
      log "克隆 $url -> $dir（$ref）"
      git clone -b "$ref" "$url" "$dir"
    fi
  }
  run_logged sources bash -c "
    set -euo pipefail
    $(declare -f sync_repo log)
    sync_repo '$AMBARI_SRC' '$AMBARI_GIT_URL' '$AMBARI_GIT_REF'
    sync_repo '$BIGTOP_SRC' '$BIGTOP_GIT_URL' '$BIGTOP_GIT_REF'
    git -C '$AMBARI_SRC' log --oneline -1
    git -C '$BIGTOP_SRC' log --oneline -1
  "
}

phase_ambari() {
  [ -d "$AMBARI_SRC/.git" ] || die "缺少 Ambari 源码，先跑 sources 阶段"
  if [ "$FORCE" != "1" ] && ls "$AMBARI_OUT"/ambari-server-*.rpm >/dev/null 2>&1; then
    log "Ambari rpm 已存在，跳过（FORCE=1 可强制重编）"
    return
  fi
  rm -f "$AMBARI_OUT"/*.rpm
  run_logged ambari $DOCKER run --rm --name ambari-env-build-ambari \
    -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0="*" \
    -v "$AMBARI_SRC":/workspace/ambari \
    -v "$M2_DIR":/root/.m2 \
    -w /workspace/ambari \
    "$AMBARI_IMAGE" /bin/bash -lc '
      git config --global --add safe.directory /workspace/ambari
      mvn -B clean install package rpm:rpm \
        -pl "!contrib/views/ambari-views-package" \
        -DskipTests -Drat.skip=true -Dcheckstyle.skip=true \
        -Dspotbugs.skip=true -Dmaven.javadoc.skip=true \
        -Dmaven.wagon.http.retryHandler.count=6 -Dmaven.wagon.rto=120000
    '
  # 构建产物里有 root 属主的目录（容器内生成），find 会因权限返回非 0，这里显式忽略
  find "$AMBARI_SRC" -name '*.rpm' -not -path '*/src/*' -exec cp -n {} "$AMBARI_OUT"/ \; 2>/dev/null || true
  ls "$AMBARI_OUT" | wc -l
}

phase_metrics() {
  [ -d "$AMBARI_SRC/.git" ] || die "缺少 Ambari 源码，先跑 sources 阶段"
  if [ "$FORCE" != "1" ] && ls "$AMBARI_OUT"/ambari-metrics-*.rpm >/dev/null 2>&1; then
    log "ambari-metrics rpm 已存在，跳过（FORCE=1 可强制重编）"
    return
  fi
  rm -f "$AMBARI_OUT"/ambari-metrics-*.rpm
  run_logged metrics $DOCKER run --rm --name ambari-env-build-metrics \
    -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0="*" \
    -v "$AMBARI_SRC":/workspace/ambari \
    -v "$M2_DIR":/root/.m2 \
    -w /workspace/ambari \
    "$AMBARI_IMAGE" /bin/bash -lc "
      git config --global --add safe.directory /workspace/ambari
      mvn -B -P${AMBARI_METRICS_PROFILE} -pl ambari-metrics \
        -Dbuild.os_arch=${AMBARI_METRICS_ARCH} \
        -Dmetrics.package.version=${AMBARI_METRICS_VERSION} \
        -DskipTests -Drat.skip=true -Dcheckstyle.skip=true -Dspotbugs.skip=true package
    "
  find "$AMBARI_SRC" -name '*.rpm' -path '*metrics*' -not -path '*/src/*' -exec cp -n {} "$AMBARI_OUT"/ \; 2>/dev/null || true
  ls "$AMBARI_OUT"/ambari-metrics-*.rpm 2>/dev/null | wc -l
}

phase_bigtop() {
  [ -d "$BIGTOP_SRC/.git" ] || die "缺少 Bigtop 源码，先跑 sources 阶段"
  local tasks=""
  for c in $BIGTOP_COMPONENTS; do tasks="$tasks ${c}-rpm"; done
  if [ "$FORCE" != "1" ] && ls "$BIGTOP_OUT"/zookeeper_*.rpm >/dev/null 2>&1; then
    log "Bigtop rpm 已存在，跳过（FORCE=1 可强制重编）"
    return
  fi
  run_logged bigtop $DOCKER run --rm --name ambari-env-build-bigtop \
    -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0="*" \
    -v "$BIGTOP_SRC":/bigtop -w /bigtop \
    "$BIGTOP_IMAGE" /bin/bash -lc "
      gradle --no-daemon -PparentDir=${BIGTOP_PARENT_DIR} -PpkgSuffix -Dbuildwithdeps=${BIGTOP_BUILD_WITHDEPS} ${tasks}
    "
  find "$BIGTOP_SRC"/output -name '*.rpm' -not -name '*.src.rpm' -not -name '*debug*' -exec cp -n {} "$BIGTOP_OUT"/ \; 2>/dev/null || true
  ls "$BIGTOP_OUT" | wc -l
}

phase_repo() {
  mkdir -p "$REPO_ROOT/ambari310" "$REPO_ROOT/bigtop360"
  cp -n "$AMBARI_OUT"/*.rpm "$REPO_ROOT/ambari310/" 2>/dev/null || true
  cp -n "$BIGTOP_OUT"/*.rpm "$REPO_ROOT/bigtop360/" 2>/dev/null || true
  run_logged repo $DOCKER run --rm -v "$REPO_ROOT":/repo "$CREATEREPO_IMAGE" /bin/bash -lc '
    dnf -q -y install createrepo_c >/dev/null 2>&1 || dnf -q -y install createrepo >/dev/null 2>&1
    for d in /repo/*; do
      [ -d "$d" ] || continue
      createrepo_c --update "$d" >/dev/null 2>&1 || createrepo --update "$d" >/dev/null 2>&1
    done
    ls -l /repo/ambari310/repodata/repomd.xml /repo/bigtop360/repodata/repomd.xml
  '
}

phase_publish() {
  run_logged publish env \
    NEXUS_URL="$NEXUS_URL" NEXUS_USER="$NEXUS_USER" NEXUS_PASS="$NEXUS_PASS" \
    NEXUS_RAW_REPO="$NEXUS_RAW_REPO" NEXUS_ROOT_PATH="$NEXUS_ROOT_PATH" \
    REPO_ROOT="$REPO_ROOT" \
    "$DOCKER_DIR/publish-to-nexus.sh"
}

phase_verify() {
  run_logged verify env \
    NEXUS_HOST="$NEXUS_HOST_FOR_CLIENT" NEXUS_ROOT_PATH="$NEXUS_ROOT_PATH" \
    VERIFY_IMAGE="$VERIFY_IMAGE" \
    "$DOCKER_DIR/verify-repo-install.sh"
}

# ---------------- 参数解析 ----------------
WANTED=("${ALL_PHASES[@]}")
usage() {
  cat <<EOF
用法：$0 [--only p1,p2] [--skip p1,p2] [--list] [-h]

阶段：${ALL_PHASES[*]}

环境变量（示例）：
  WORK_ROOT=$WORK_ROOT
  AMBARI_GIT_REF=$AMBARI_GIT_REF
  BIGTOP_GIT_REF=$BIGTOP_GIT_REF
  BIGTOP_PARENT_DIR=$BIGTOP_PARENT_DIR
  BIGTOP_COMPONENTS="$BIGTOP_COMPONENTS"
  BIGTOP_BUILD_WITHDEPS=$BIGTOP_BUILD_WITHDEPS
  NEXUS_URL=$NEXUS_URL
  FORCE=1            重建镜像/重新编包
EOF
}

parse_phases() {
  local csv=$1
  IFS=',' read -ra arr <<<"$csv"
  for p in "${arr[@]}"; do
    [[ " ${ALL_PHASES[*]} " == *" $p "* ]] || die "未知阶段：$p"
  done
  printf '%s\n' "${arr[@]}"
}

while [ $# -gt 0 ]; do
  case "$1" in
    --only) WANTED=($(parse_phases "$2")); shift 2 ;;
    --skip)
      skip=($(parse_phases "$2"))
      tmp=()
      for p in "${WANTED[@]}"; do
        [[ " ${skip[*]} " == *" $p "* ]] || tmp+=("$p")
      done
      WANTED=("${tmp[@]}"); shift 2 ;;
    --list) printf '%s\n' "${ALL_PHASES[@]}"; exit 0 ;;
    -h|--help) usage; exit 0 ;;
    *) usage; die "未知参数：$1" ;;
  esac
done
[ ${#WANTED[@]} -gt 0 ] || die "没有要执行的阶段"

preflight
log "执行阶段：${WANTED[*]}"
for p in "${WANTED[@]}"; do
  "phase_${p}"
done

echo
log "======== 结果汇总 ========"
echo "Ambari rpm（$(ls "$AMBARI_OUT" 2>/dev/null | wc -l) 个，含 ambari-metrics）：$AMBARI_OUT"
echo "Bigtop rpm（$(ls "$BIGTOP_OUT" 2>/dev/null | wc -l) 个）：$BIGTOP_OUT"
echo "本地仓库：$REPO_ROOT/{ambari310,bigtop360}"
echo "Nexus：$NEXUS_URL/repository/$NEXUS_RAW_REPO/$NEXUS_ROOT_PATH/"
echo "日志：$LOG_DIR"

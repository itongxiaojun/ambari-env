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
# Bigtop 3.6.0 组件包构建入口（配合 Apache Ambari 3.1.0）
#   - 源码：itongxiaojun/bigtop bigtop-3.6.0 分支（基于 apache rel/3.6.0）
#   - 默认产出 rpm，安装前缀 /usr/bigtop（即包内路径 /usr/bigtop/3.6.0/...）
#   - 产物汇总到 $BIGTOP_RPM_DIR / $BIGTOP_DEB_DIR
#
# 用法：
#   /scripts/build/bigtop3/build_3_6_0.sh                       # 默认组件集（rpm）
#   BIGTOP_COMPONENTS="zookeeper kafka bigtop-utils" /scripts/build/bigtop3/build_3_6_0.sh
#   BIGTOP_PKG_TYPE=deb /scripts/build/bigtop3/build_3_6_0.sh   # 仅在 deb 环境使用

set -e

source /scripts/build/versions/ambari-3.1.0_bigtop-3.6.0.env
source /scripts/build/bigtop3/common/patches3_6_0.sh

PROJECT_PATH="${BIGTOP_PROJECT_DIR}"
PKG_TYPE="${BIGTOP_PKG_TYPE}"

echo "############## BUILD BIGTOP ${BIGTOP_VERSION} (${PKG_TYPE}) start #############"

if [ ! -d "$PROJECT_PATH/.git" ]; then
  echo "未找到 Bigtop 源码：$PROJECT_PATH"
  echo "请先执行 /scripts/system/init/setup_github_code.sh（或手工 git clone ${BIGTOP_GIT_URL} -b ${BIGTOP_GIT_REF}）"
  exit 1
fi

cd "$PROJECT_PATH"
git checkout -- . 2>/dev/null || true

# ---------- 补丁 ----------
for patch_file in "${patch_files[@]}"; do
  [ -f "$patch_file" ] || continue
  /scripts/util/apply_patch.sh "$PROJECT_PATH" "$patch_file"
done

# ---------- 环境校验 ----------
if [ -f /etc/os-release ]; then
  . /etc/os-release
else
  echo "/etc/os-release 不存在，无法判断系统类型"
  exit 2
fi

if [ "$PKG_TYPE" = "rpm" ] && [ ! -f /etc/redhat-release ]; then
  echo "rpm 打包必须在 el 系环境（Rocky/RHEL/CentOS 8）内执行；"
  echo "宿主机是 Ubuntu 时请使用 scripts/build/docker/bigtop360-build-docker.sh（容器内自带 el8 工具链）"
  exit 1
fi

# ---------- 组件清单 ----------
# 默认只构建轻量组件（无需编译大数据源码），用于验证打包与安装路径；
# 重组件（hadoop/hive/hbase 等）请用 BIGTOP_COMPONENTS 显式指定并预留足够时间。
DEFAULT_COMPONENTS=(
  bigtop-utils
  bigtop-select
  zookeeper
  kafka
)
COMPONENTS=(${BIGTOP_COMPONENTS:-"${DEFAULT_COMPONENTS[@]}"})

# ---------- 编译 ----------
export JAVA_HOME="${BIGTOP_BUILD_JDK}"
export PATH="$JAVA_HOME/bin:$PATH"
java -version

GRADLE_TASKS=()
for c in "${COMPONENTS[@]}"; do
  GRADLE_TASKS+=("${c}-${PKG_TYPE}")
done

GRADLE_ARGS=("--no-daemon" "-POS=${BIGTOP_OS:-rockylinux-8}")
if [ "$PKG_TYPE" = "rpm" ]; then
  GRADLE_ARGS+=("-PparentDir=${BIGTOP_PARENT_DIR}")
  [ "${BIGTOP_PKG_SUFFIX}" = "1" ] && GRADLE_ARGS+=("-PpkgSuffix")
fi

echo "构建任务：${GRADLE_TASKS[*]}"
echo "gradle 参数：${GRADLE_ARGS[*]}"
mkdir -p "${BIGTOP_RPM_DIR}" "${BIGTOP_DEB_DIR}"

gradle "${GRADLE_ARGS[@]}" -Dbuildwithdeps=false "${GRADLE_TASKS[@]}"

# ---------- 产物收集 ----------
for dir in "$PROJECT_PATH"/output/*; do
  [ -d "$dir" ] || continue
  if [ "$PKG_TYPE" = "deb" ]; then
    find "$dir" -name '*.deb' -exec cp -v {} "${BIGTOP_DEB_DIR}/" \;
  else
    find "$dir" -name '*.rpm' -not -name '*.src.rpm' -exec cp -v {} "${BIGTOP_RPM_DIR}/" \;
  fi
done

echo "############## BUILD BIGTOP ${BIGTOP_VERSION} end #############"
ls -l "${BIGTOP_RPM_DIR}" 2>/dev/null | tail -15 || true
ls -l "${BIGTOP_DEB_DIR}" 2>/dev/null | tail -10 || true

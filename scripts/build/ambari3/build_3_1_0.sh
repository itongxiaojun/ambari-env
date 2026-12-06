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
# Ambari 3.1.0 构建入口（配合 Apache Bigtop 3.6.0）
#   - 源码：itongxiaojun/ambari trunk（3.1.0 + stacks/BIGTOP/3.6.0）
#   - 产物：ambari-server / ambari-agent / ambari-metrics 等 rpm 或 deb
#
# 用法：
#   /scripts/build/ambari3/build_3_1_0.sh

set -ex

source /scripts/build/versions/ambari-3.1.0_bigtop-3.6.0.env
source /scripts/build/ambari3/common/patches3_1_0.sh

PROJECT_PATH="${AMBARI_PROJECT_DIR}"
PATCH_SCRIPT="/scripts/util/apply_patch.sh"

echo "############## BUILD AMBARI ${AMBARI_VERSION} (BIGTOP ${AMBARI_STACK_VERSION}) start #############"

# ---------- 源码校验 ----------
if [ ! -d "$PROJECT_PATH/.git" ]; then
  echo "未找到 Ambari 源码：$PROJECT_PATH"
  echo "请先执行 /scripts/system/init/setup_github_code.sh（或手工 git clone ${AMBARI_GIT_URL} -b ${AMBARI_GIT_REF}）"
  exit 1
fi

STACK_DIR="$PROJECT_PATH/ambari-server/src/main/resources/stacks/BIGTOP/${AMBARI_STACK_VERSION}"
if [ ! -f "$STACK_DIR/metainfo.xml" ]; then
  echo "源码中缺少 BIGTOP/${AMBARI_STACK_VERSION} stack：$STACK_DIR"
  echo "Ambari 3.1.0 + Bigtop ${BIGTOP_VERSION} 组合要求 fork 分支 ${AMBARI_GIT_REF} 已包含该 stack。"
  exit 1
fi
echo "检测到 stack：BIGTOP/${AMBARI_STACK_VERSION}（$(find "$STACK_DIR" -type f | wc -l) 个文件）"

# ---------- 重置工作区并打补丁 ----------
cd "$PROJECT_PATH"
git checkout -- .
for patch_file in "${patch_files[@]}"; do
  [ -f "$patch_file" ] || continue
  "$PATCH_SCRIPT" "$PROJECT_PATH" "$patch_file"
done

# ---------- 编译 ----------
export JAVA_HOME="${AMBARI_BUILD_JDK}"
export PATH="$JAVA_HOME/bin:$PATH"
java -version

mkdir -p "${AMBARI_RPM_DIR}" "${AMBARI_DEB_DIR}"

if [ -f /etc/redhat-release ]; then
  echo "############## BUILD AMBARI ${AMBARI_VERSION} RPM #############"
  # 注意：
  #   1) 不要加 -T 并行：3.1.0 的 capacity-scheduler 会触发 maven-remote-resources-plugin
  #      的 "Could not acquire lock(s)" 失败（Maven 3.9 已知并发问题）。
  #   2) 不要用 -Pstatic-web：该 profile 跳过 contrib/views 的 jar 产出，但 rpm:rpm 仍会
  #      打包 ambari-views-package，报 "views-jars does not exist"。这里改用 -pl 排除该模块。
  mvn -B clean install package rpm:rpm \
    -pl '!contrib/views/ambari-views-package' \
    -DskipTests \
    -Drat.skip=true \
    -Dcheckstyle.skip=true \
    -Dspotbugs.skip=true \
    -Dmaven.javadoc.skip=true \
    ${AMBARI_MAVEN_PROFILE:+-P${AMBARI_MAVEN_PROFILE}}
  find "$PROJECT_PATH" -iname '*.rpm' -not -path '*/src/*' -exec cp -v {} "${AMBARI_RPM_DIR}" \;
elif [ -f /etc/debian_version ]; then
  echo "############## BUILD AMBARI ${AMBARI_VERSION} DEB #############"
  mvn -B clean install package jdeb:jdeb \
    -pl '!contrib/views/ambari-views-package' \
    -DskipTests \
    -Drat.skip=true \
    -Dcheckstyle.skip=true \
    -Dspotbugs.skip=true \
    -Dmaven.javadoc.skip=true \
    ${AMBARI_MAVEN_PROFILE:+-P${AMBARI_MAVEN_PROFILE}}
  find "$PROJECT_PATH" -iname '*.deb' -exec cp -v {} "${AMBARI_DEB_DIR}" \;
else
  echo "不支持的系统类型，仅支持 RedHat/CentOS/Rocky 和 Debian/Ubuntu！"
  exit 1
fi

# ---------- Ambari Metrics（ambari-metrics 模块的 rpm） ----------
echo "############## BUILD AMBARI METRICS ${AMBARI_METRICS_VERSION} start #############"
mvn -B -P"${AMBARI_METRICS_PROFILE}" -pl ambari-metrics \
  -Dbuild.os_arch="${AMBARI_METRICS_ARCH}" \
  -Dmetrics.package.version="${AMBARI_METRICS_VERSION}" \
  -DskipTests \
  -Drat.skip=true \
  -Dcheckstyle.skip=true \
  -Dspotbugs.skip=true \
  package
find "$PROJECT_PATH" -name '*.rpm' -path '*metrics*' -not -path '*/src/*' \
  -exec cp -v {} "${AMBARI_RPM_DIR}" \; 2>/dev/null || true

echo "############## BUILD AMBARI METRICS end #############"

echo "############## BUILD AMBARI ${AMBARI_VERSION} end #############"
ls -l "${AMBARI_RPM_DIR}" 2>/dev/null | head -20 || true
ls -l "${AMBARI_DEB_DIR}" 2>/dev/null | head -20 || true

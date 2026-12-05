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
# 宿主机侧构建包装：用 el8 工具链镜像产出 Bigtop 3.6.0 的 rpm
#   - 镜像：bigtop360-rpm-builder:el8（见 bigtop360-rpm-builder.Dockerfile）
#   - 安装前缀：-PparentDir=/usr/hdp → 包内路径 /usr/hdp/3.6.0/...
#
# 用法：
#   BIGTOP_COMPONENTS="bigtop-utils bigtop-select zookeeper kafka" ./bigtop360-rpm-docker.sh

set -e

IMAGE="${BIGTOP_RPM_BUILDER_IMAGE:-bigtop360-rpm-builder:el8}"
SRC="${BIGTOP_SRC_DIR:-$HOME/work/ambari-env-build/fork-bigtop}"
PARENT_DIR="${BIGTOP_PARENT_DIR:-/usr/hdp}"
COMPONENTS="${BIGTOP_COMPONENTS:-bigtop-utils bigtop-select zookeeper kafka}"
OUT="${OUT_DIR:-$HOME/work/ambari-env-build/out360rpm}"

if [ ! -d "$SRC/.git" ]; then
  echo "未找到 Bigtop 源码目录：$SRC"
  exit 1
fi
mkdir -p "$OUT"

TASKS=""
for c in $COMPONENTS; do
  TASKS="$TASKS ${c}-rpm"
done

echo "== 镜像：$IMAGE"
echo "== 源码：$SRC"
echo "== 安装前缀：$PARENT_DIR"
echo "== 任务：$TASKS"

docker run --rm \
  -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0="*" \
  -v "$SRC":/bigtop \
  -w /bigtop \
  "$IMAGE" /bin/bash -lc "
    gradle --version | head -4
    gradle --no-daemon -PparentDir=${PARENT_DIR} -PpkgSuffix -Dbuildwithdeps=false ${TASKS}
  "

find "$SRC"/output -name '*.rpm' -not -name '*.src.rpm' -exec cp -v {} "$OUT"/ \;
echo "== 产物清单"
ls -lh "$OUT"

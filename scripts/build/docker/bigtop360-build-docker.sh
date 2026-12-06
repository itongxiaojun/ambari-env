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
# 宿主机侧构建包装：用 bigtop/slaves 镜像编译 Bigtop 3.6.0 组件包（deb 为例）
# 已验证环境：Ubuntu 22.04 + bigtop/slaves:trunk-ubuntu-22.04（JDK8 + Gradle 5.6.4）
#
# 用法：
#   BIGTOP_TASKS="bigtop-utils-deb bigtop-groovy-deb bigtop-jsvc-deb" ./bigtop360-build-docker.sh

set -e

IMAGE="${BIGTOP_SLAVES_IMAGE:-bigtop/slaves:trunk-ubuntu-22.04}"
SRC="${BIGTOP_SRC_DIR:-$HOME/work/ambari-env-build/fork-bigtop}"
OS="${BIGTOP_OS:-ubuntu-22.04}"
TASKS="${BIGTOP_TASKS:-bigtop-utils-deb bigtop-groovy-deb bigtop-jsvc-deb}"
OUT="${OUT_DIR:-$HOME/work/ambari-env-build/out360}"

if [ ! -d "$SRC/.git" ]; then
  echo "未找到 Bigtop 源码目录：$SRC"
  exit 1
fi
mkdir -p "$OUT"

echo "== 镜像：$IMAGE"
echo "== 源码：$SRC"
echo "== 任务：$TASKS"

docker run --rm \
  -v "$SRC":/bigtop \
  -w /bigtop \
  "$IMAGE" /bin/bash -lc "
    gradle --version | head -4
    gradle -POS=${OS} --no-daemon ${TASKS}
  "

if ls "$SRC"/output/*/*.deb >/dev/null 2>&1; then
  cp -v "$SRC"/output/*/*.deb "$OUT"/
fi
if ls "$SRC"/output/*/*.rpm >/dev/null 2>&1; then
  cp -v "$SRC"/output/*/*.rpm "$OUT"/
fi
echo "== 产物清单"
ls -lh "$OUT"

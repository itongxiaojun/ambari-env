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
# 宿主机（无 docker-compose 环境）侧构建包装：用 docker 镜像编译 Ambari 3.1.0 rpm
# 已验证环境：Ubuntu 22.04 + docker 29.x，镜像 ambari-community-rpm-builder:31（Rocky 8 工具链）
#
# 用法：
#   AMBARI_SRC_DIR=~/work/ambari-env-build/fork-ambari ./ambari310-build-docker.sh

set -e

IMAGE="${AMBARI_BUILDER_IMAGE:-ambari-community-rpm-builder:31}"
SRC="${AMBARI_SRC_DIR:-$HOME/work/ambari-env-build/fork-ambari}"
M2="${M2_CACHE:-$HOME/.m2}"
OUT="${OUT_DIR:-$HOME/work/ambari-env-build/out310}"

if [ ! -d "$SRC/.git" ]; then
  echo "未找到 Ambari 源码目录：$SRC"
  exit 1
fi
mkdir -p "$OUT" "$M2"

echo "== 镜像：$IMAGE"
echo "== 源码：$SRC"
echo "== 产物：$OUT"

# 说明：
#   * safe.directory：源码目录属主是宿主机用户，容器内 root 执行 git 会被判定 dubious ownership
#   * wagon 重试：maven.aliyun.com 偶发超时会直接拖垮 ambari-server 依赖解析
docker run --rm \
  -e GIT_CONFIG_COUNT=1 \
  -e GIT_CONFIG_KEY_0=safe.directory \
  -e GIT_CONFIG_VALUE_0="*" \
  -v "$SRC":/workspace/ambari \
  -v "$M2":/root/.m2 \
  -v "$OUT":/workspace/out \
  -w /workspace/ambari \
  "$IMAGE" /bin/bash -lc '
    java -version 2>&1 | head -2
    mvn -v | head -1
    mvn -B clean install package rpm:rpm \
      -pl "!contrib/views/ambari-views-package" \
      -DskipTests \
      -Drat.skip=true \
      -Dcheckstyle.skip=true \
      -Dspotbugs.skip=true \
      -Dmaven.javadoc.skip=true \
      -Dmaven.wagon.http.retryHandler.count=6 \
      -Dmaven.wagon.rto=120000
  '

find "$SRC" -name '*.rpm' -not -path '*/src/*' -exec cp -v {} "$OUT"/ \;
echo "== 产物清单"
ls -lh "$OUT"

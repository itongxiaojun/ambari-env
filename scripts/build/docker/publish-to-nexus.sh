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
# 把 Ambari 3.1.0 / Bigtop 3.6.0 的 rpm 做成可安装的 yum 仓库，并发布到 Nexus（raw 仓库）。
#
# 步骤：
#   1. 收集 rpm 到本地目录
#   2. 用 el8 容器里的 createrepo_c 生成 repodata
#   3. 逐文件上传到 Nexus raw 仓库 <rootPath>/<repo>/
#   4. 校验 repomd.xml 可访问
#
# 用法：
#   NEXUS_URL=http://127.0.0.1:8081 NEXUS_USER=admin NEXUS_PASS=admin123 \
#   AMBARI_RPM_DIR=~/work/ambari-env-build/out310 \
#   BIGTOP_RPM_DIR=~/work/ambari-env-build/out360rpm \
#   ./publish-to-nexus.sh

set -e

NEXUS_URL="${NEXUS_URL:-http://127.0.0.1:8081}"
NEXUS_USER="${NEXUS_USER:-admin}"
NEXUS_PASS="${NEXUS_PASS:-admin123}"
NEXUS_RAW_REPO="${NEXUS_RAW_REPO:-raw}"
NEXUS_ROOT_PATH="${NEXUS_ROOT_PATH:-ambari-env/3.1.0-bigtop-3.6.0}"

AMBARI_RPM_DIR="${AMBARI_RPM_DIR:-$HOME/work/ambari-env-build/out310}"
BIGTOP_RPM_DIR="${BIGTOP_RPM_DIR:-$HOME/work/ambari-env-build/out360rpm}"
REPO_ROOT="${REPO_ROOT:-$HOME/work/ambari-env-build/repo}"

CREATEREPO_IMAGE="${CREATEREPO_IMAGE:-rockylinux/rockylinux:8.10}"

mkdir -p "${REPO_ROOT}/ambari310" "${REPO_ROOT}/bigtop360"
cp -n "${AMBARI_RPM_DIR}"/*.rpm "${REPO_ROOT}/ambari310/" 2>/dev/null || true
cp -n "${BIGTOP_RPM_DIR}"/*.rpm "${REPO_ROOT}/bigtop360/" 2>/dev/null || true

echo "== 生成 repodata（容器内 createrepo_c）"
docker run --rm -v "${REPO_ROOT}":/repo "${CREATEREPO_IMAGE}" /bin/bash -lc '
  dnf -q -y install createrepo_c >/dev/null 2>&1 || (dnf -q -y install createrepo >/dev/null 2>&1)
  for d in /repo/*; do [ -d "$d" ] && createrepo_c --update "$d" >/dev/null 2>&1 || createrepo --update "$d" >/dev/null 2>&1; done
  ls /repo/ambari310/repodata/repomd.xml /repo/bigtop360/repodata/repomd.xml
'

upload_tree() {
  local local_dir=$1 remote_dir=$2
  local ok=0 fail=0
  while IFS= read -r f; do
    rel=${f#"${local_dir}/"}
    dir="$(dirname "$rel")"; dir=${dir/#./}
    code=$(curl -sS -o /tmp/upload.out -w '%{http_code}' -u "${NEXUS_USER}:${NEXUS_PASS}" \
      -X POST "${NEXUS_URL}/service/rest/v1/components?repository=${NEXUS_RAW_REPO}" \
      -F "raw.directory=${remote_dir}/${dir}" \
      -F "raw.asset1=@${f}" \
      -F "raw.asset1.filename=$(basename "$f")")
    if [ "$code" = "204" ]; then ok=$((ok+1)); else fail=$((fail+1)); echo "  失败(${code}): ${rel}"; fi
  done < <(find "$local_dir" -type f | sort)
  echo "  上传 ${remote_dir}: 成功 ${ok}，失败 ${fail}"
}

echo "== 上传到 Nexus raw 仓库"
upload_tree "${REPO_ROOT}/ambari310" "${NEXUS_ROOT_PATH}/ambari310"
upload_tree "${REPO_ROOT}/bigtop360" "${NEXUS_ROOT_PATH}/bigtop360"

echo "== 校验"
for r in ambari310 bigtop360; do
  base="${NEXUS_URL}/repository/${NEXUS_RAW_REPO}/${NEXUS_ROOT_PATH}/${r}"
  echo "-- ${base}"
  curl -sS -o /dev/null -w '   repomd.xml: %{http_code}\n' "${base}/repodata/repomd.xml"
  echo "   repo 配置："
  cat <<EOF
[${r}]
name=${r} (Ambari 3.1.0 / Bigtop 3.6.0)
baseurl=${base}/
enabled=1
gpgcheck=0
EOF
done

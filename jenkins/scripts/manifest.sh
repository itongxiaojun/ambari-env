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
# 生成编译产物清单（sha256 + 字节数 + rpm 元数据），供 Jenkins 归档与审计。
#
# 用法：
#   ./manifest.sh [输出文件] [目录1 目录2 ...]
#   ./manifest.sh artifacts-manifest.txt "$AMBARI_OUT" "$BIGTOP_OUT" "$REPO_ROOT"
#
# 说明：只读取文件，不改动产物；缺少 rpm/sha256sum 时自动降级，不阻断流水线。

set -uo pipefail

OUT="${1:-artifacts-manifest.txt}"
shift || true

DIRS=("$@")
if [ ${#DIRS[@]} -eq 0 ]; then
  DIRS=("${AMBARI_OUT:-}" "${BIGTOP_OUT:-}" "${REPO_ROOT:-}")
fi

size_of() {
  if stat -c %s "$1" >/dev/null 2>&1; then
    stat -c %s "$1"
  else
    stat -f %z "$1"
  fi
}

sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | awk '{print $1}'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" | awk '{print $1}'
  else
    echo 'n/a'
  fi
}

{
  echo "# ambari-env 编译产物清单"
  echo "# 生成时间: $(date -u '+%Y-%m-%dT%H:%M:%SZ')"
  echo "# jenkins  : ${BUILD_TAG:-local} job=${JOB_NAME:-local} build=${BUILD_NUMBER:-0}"
  echo "# 源码     : ambari=${AMBARI_GIT_REF:-unknown} bigtop=${BIGTOP_GIT_REF:-unknown}"
  echo "# 格式     : sha256  字节数  文件名"
  echo

  total_bytes=0
  total_count=0

  for d in "${DIRS[@]}"; do
    [ -n "$d" ] || continue
    echo "## $d"
    if [ ! -d "$d" ]; then
      echo "   (目录不存在)"
      echo
      continue
    fi
    n=0
    while IFS= read -r f; do
      sz=$(size_of "$f")
      sum=$(sha256_of "$f")
      printf '   %s  %12s  %s\n' "$sum" "$sz" "$(basename "$f")"
      n=$((n + 1))
      total_count=$((total_count + 1))
      total_bytes=$((total_bytes + sz))
    done < <(find "$d" -maxdepth 1 -type f \( -name '*.rpm' -o -name '*.deb' \) 2>/dev/null | sort)
    echo "   小计: ${n} 个"
    echo
  done

  echo "## 合计: ${total_count} 个包，$((total_bytes / 1024 / 1024)) MB"

  if command -v rpm >/dev/null 2>&1; then
    echo
    echo "## rpm 元数据"
    for d in "${DIRS[@]}"; do
      [ -n "$d" ] && [ -d "$d" ] || continue
      for f in "$d"/*.rpm; do
        [ -f "$f" ] || continue
        printf '   %-56s %s\n' "$(basename "$f")" \
          "$(rpm -qp --qf '%{VERSION}-%{RELEASE}.%{ARCH}' "$f" 2>/dev/null)"
      done
    done
  fi
} >"$OUT"

echo "产物清单已生成: $OUT"

#!/bin/bash
# 产物校验：检查 Ambari / Bigtop 包元数据，并确认 Ambari 包内包含 BIGTOP/3.6.0 stack
#
# 用法：
#   ./verify-artifacts.sh <ambari 产物目录> [bigtop 产物目录]

set -u

AMBARI_DIR="${1:-}"
BIGTOP_DIR="${2:-}"

echo "================ Ambari 产物 ================"
if [ -n "$AMBARI_DIR" ] && [ -d "$AMBARI_DIR" ]; then
  for f in "$AMBARI_DIR"/*.rpm; do
    [ -f "$f" ] || continue
    echo "--- $f"
    rpm -qip "$f" 2>/dev/null | sed -n '1,8p'
    if [[ "$f" == *ambari-server* ]]; then
      echo "    stack 目录检查："
      rpm -qpl "$f" 2>/dev/null | grep -E 'stacks/BIGTOP/(3\.6\.0|3\.2\.0)/metainfo\.xml' | sed 's/^/      /' | head -5
    fi
  done
  for f in "$AMBARI_DIR"/*.deb; do
    [ -f "$f" ] || continue
    echo "--- $f"
    dpkg-deb -f "$f" Package Version Architecture 2>/dev/null | sed 's/^/    /'
  done
else
  echo "（跳过：未提供有效目录）"
fi

echo
echo "================ Bigtop 产物 ================"
if [ -n "$BIGTOP_DIR" ] && [ -d "$BIGTOP_DIR" ]; then
  cnt_deb=$(find "$BIGTOP_DIR" -name '*.deb' | wc -l)
  cnt_rpm=$(find "$BIGTOP_DIR" -name '*.rpm' | wc -l)
  echo "deb=$cnt_deb rpm=$cnt_rpm"
  for f in $(find "$BIGTOP_DIR" -name '*.deb' | sort); do
    printf "%-70s " "$(basename "$f")"
    dpkg-deb -f "$f" Version 2>/dev/null
  done
  for f in $(find "$BIGTOP_DIR" -name '*.rpm' | sort); do
    printf "%-70s " "$(basename "$f")"
    rpm -qp --qf '%{VERSION}-%{RELEASE}\n' "$f" 2>/dev/null
  done
else
  echo "（跳过：未提供有效目录）"
fi

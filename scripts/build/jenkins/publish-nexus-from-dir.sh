#!/bin/bash
# 把指定目录下的 rpm 做成 yum 仓库并发布到 Nexus（raw 仓库），作为编译包的统一来源。
#
# 设计：
#   - 各组件 Jenkins Job 只负责把产物丢到本地投放目录（DROP_DIR），不直接联网上传
#   - 本脚本统一做 repodata + 上传 + 校验（幂等：重复发布会覆盖同名文件）
#
# 用法：
#   DROP_DIR=/opt/ci-cache/artifacts/bigtop360 ./publish-nexus-from-dir.sh
#
# 环境变量：
#   DROP_DIR     本地 rpm 目录（默认 /opt/ci-cache/artifacts/bigtop360）
#   NEXUS_URL    默认 http://192.168.100.103:8081
#   NEXUS_USER   admin
#   NEXUS_PASS   默认读 /opt/bigtop-ci/jenkins-admin-password，读不到则 admin123
#   NEXUS_RAW_REPO   raw
#   NEXUS_ROOT_PATH  ambari-env/3.1.0-bigtop-3.6.0/bigtop360

set -euo pipefail

DROP_DIR="${DROP_DIR:-/opt/ci-cache/artifacts/bigtop360}"
NEXUS_URL="${NEXUS_URL:-http://192.168.100.103:8081}"
NEXUS_USER="${NEXUS_USER:-admin}"
if [ -z "${NEXUS_PASS:-}" ]; then
  if [ -r /opt/bigtop-ci/jenkins-admin-password ]; then
    NEXUS_PASS="$(cat /opt/bigtop-ci/jenkins-admin-password)"
  else
    NEXUS_PASS="admin123"
  fi
fi
NEXUS_RAW_REPO="${NEXUS_RAW_REPO:-raw}"
NEXUS_ROOT_PATH="${NEXUS_ROOT_PATH:-ambari-env/3.1.0-bigtop-3.6.0/bigtop360}"
CREATEREPO_IMAGE="${CREATEREPO_IMAGE:-bigtop360-rpm-builder:el8}"

[ -d "$DROP_DIR" ] || { echo "投放目录不存在：$DROP_DIR" >&2; exit 1; }
if ! ls "$DROP_DIR"/*.rpm >/dev/null 2>&1; then
  echo "投放目录里没有 rpm：$DROP_DIR" >&2
  exit 1
fi

echo "== 1/3 生成 repodata（$DROP_DIR）"
docker run --rm -v "$DROP_DIR":/repo "$CREATEREPO_IMAGE" /bin/bash -lc '
  set -e
  command -v createrepo_c >/dev/null 2>&1 || dnf -q -y install createrepo_c >/dev/null 2>&1 || dnf -q -y install createrepo >/dev/null 2>&1
  createrepo_c --update /repo >/dev/null 2>&1 || createrepo --update /repo >/dev/null 2>&1
  test -f /repo/repodata/repomd.xml && echo "repodata ok"
'

echo "== 2/3 上传到 Nexus：${NEXUS_URL}/repository/${NEXUS_RAW_REPO}/${NEXUS_ROOT_PATH}/"
ok=0; fail=0
while IFS= read -r f; do
  rel="${f#"$DROP_DIR"/}"
  dir="$(dirname "$rel")"; [ "$dir" = "." ] && dir=""
  code=$(curl -sS -o /dev/null -w '%{http_code}' -u "${NEXUS_USER}:${NEXUS_PASS}" \
    -X POST "${NEXUS_URL}/service/rest/v1/components?repository=${NEXUS_RAW_REPO}" \
    -F "raw.directory=${NEXUS_ROOT_PATH}/${dir}" \
    -F "raw.asset1=@${f}" \
    -F "raw.asset1.filename=$(basename "$f")")
  if [ "$code" = "204" ]; then ok=$((ok+1)); else fail=$((fail+1)); echo "  失败($code): $rel"; fi
done < <(find "$DROP_DIR" -type f | sort)
echo "  上传成功 ${ok}，失败 ${fail}"

echo "== 3/3 校验"
base="${NEXUS_URL}/repository/${NEXUS_RAW_REPO}/${NEXUS_ROOT_PATH}"
curl -sS -o /dev/null -w "  repomd.xml: %{http_code}\n" "${base}/repodata/repomd.xml"
echo "  repo 地址：${base}/"
echo "  rpm 数量：$(find "$DROP_DIR" -name '*.rpm' | wc -l)"
[ "$fail" -eq 0 ] || exit 1

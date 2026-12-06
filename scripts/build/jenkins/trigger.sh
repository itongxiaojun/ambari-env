#!/bin/bash
# 触发 Jenkins 上的编译 Job（默认取口令 /opt/bigtop-ci/jenkins-admin-password）
#
# 用法：
#   ./trigger.sh Bigtop-3.6.0-hive
#   ./trigger.sh Bigtop-3.6.0-hive WITH_DEPS=false
#   ./trigger.sh Ambari-Plus-3.1.0-rpm GIT_BRANCH=ambari-plus-3.1.0-bigtop-3.6.0
#   ./trigger.sh --all "hive hbase phoenix tez spark ranger"     # 依次触发多个组件 Job
#
# 环境变量：JENKINS_URL（默认 http://127.0.0.1:8089）、JENKINS_USER、JENKINS_PASS

set -euo pipefail

JENKINS_URL="${JENKINS_URL:-http://127.0.0.1:8089}"
JENKINS_USER="${JENKINS_USER:-admin}"
if [ -z "${JENKINS_PASS:-}" ]; then
  JENKINS_PASS="$(cat /opt/bigtop-ci/jenkins-admin-password)"
fi
AUTH="-u ${JENKINS_USER}:${JENKINS_PASS}"
COOKIE="$(mktemp)"; trap 'rm -f "$COOKIE"' EXIT
CJ="$(curl -s -c "$COOKIE" ${AUTH} "${JENKINS_URL}/crumbIssuer/api/json")"
FIELD="$(printf '%s' "$CJ" | python3 -c 'import sys,json;print(json.load(sys.stdin)["crumbRequestField"])')"
VALUE="$(printf '%s' "$CJ" | python3 -c 'import sys,json;print(json.load(sys.stdin)["crumb"])')"

trigger() {
  local job=$1; shift
  local qs=""
  for kv in "$@"; do qs="${qs}&${kv}"; done
  local code
  if [ -n "$qs" ]; then
    code=$(curl -s -o /dev/null -w '%{http_code}' -b "$COOKIE" ${AUTH} \
      -H "${FIELD}: ${VALUE}" -X POST "${JENKINS_URL}/job/${job}/buildWithParameters?${qs#&}")
  else
    code=$(curl -s -o /dev/null -w '%{http_code}' -b "$COOKIE" ${AUTH} \
      -H "${FIELD}: ${VALUE}" -X POST "${JENKINS_URL}/job/${job}/build")
  fi
  echo "触发 ${job} -> HTTP ${code}  (${JENKINS_URL}/job/${job}/)"
}

if [ "${1:-}" = "--all" ]; then
  shift
  for c in $1; do trigger "Bigtop-3.6.0-${c}"; done
else
  job="$1"; shift || true
  trigger "$job" "$@"
fi

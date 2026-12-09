#!/usr/bin/env bash
# 触发器回归检查：默认 plan 无变更；拓扑参数变化必须触发 cluster replacement。
# 只执行 plan，不 apply，不修改 state。
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
cd "$here"
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT

if ! terraform plan -input=false -detailed-exitcode -no-color >"$tmp" 2>&1; then
  cat "$tmp"
  echo "FAIL: 默认 plan 不是 No changes" >&2
  exit 1
fi
echo "OK: 默认 plan 为 No changes"

assert_replace() {
  local desc=$1
  shift
  local code
  set +e
  terraform plan -input=false -detailed-exitcode -no-color "$@" >"$tmp" 2>&1
  code=$?
  set -e
  if [[ $code -ne 2 ]] || ! grep -q "terraform_data.cluster will be replaced due to changes in replace_triggered_by" "$tmp"; then
    cat "$tmp"
    echo "FAIL: ${desc} 未触发 cluster replacement" >&2
    exit 1
  fi
  echo "OK: ${desc} 触发 replacement"
}

assert_replace "node_count 3→4" -var node_count=4
assert_replace "ha true→false" -var ha_enabled=false
assert_replace "components 变更" -var 'components=["bigtop-utils","hive"]'

echo "全部触发器检查通过"

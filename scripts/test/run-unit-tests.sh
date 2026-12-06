#!/bin/bash
# 测试工具链自身的单测：不需要 docker、不需要 RPM、不联网。
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
export PYTHONPATH="${here}${PYTHONPATH:+:$PYTHONPATH}"

echo "== 1/3 语法与导入检查"
python3 -m compileall -q "${here}/ambari_test"

echo "== 2/3 单元测试"
python3 -m unittest discover -s "${here}/tests" -t "${here}" -v

echo "== 3/3 干跑（plan）"
python3 -m ambari_test plan \
  --work-dir "${TMPDIR:-/tmp}/ambari-test-selftest" \
  --repo "${here}/tests/fixtures/rpms" \
  --nodes 3 --port 18080

echo "OK"

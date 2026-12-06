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
# 把本仓库的 Jenkinsfile 部署成 Jenkins 里的 Pipeline 任务（创建或热更新）。
#
# 适用场景：仓库还没推到 Jenkins 能访问的分支，但需要先把编译流水线跑起来；
#           推送之后可改用 jenkins/jobs.groovy 的 cpsScm 版本，本脚本仍可用于更新内联脚本。
#
# 用法：
#   ./jenkins/deploy.sh [Jenkinsfile 路径] [任务名]
#
# 环境变量：
#   JENKINS_URL         默认 http://127.0.0.1:8089
#   JENKINS_USER        默认 admin
#   JENKINS_PASS        口令（优先）；未设置则读 JENKINS_PASS_FILE
#   JENKINS_PASS_FILE   默认 /opt/bigtop-ci/jenkins-admin-password
#   JOB_NAME            默认 ambari-env-build
#   JOB_DISABLED        true 时创建为 disabled
#
# 实现要点：
#   - 从 Jenkinsfile 的 parameters 块里解析参数定义（单行 string/choice/booleanParam），
#     生成作业 XML，保证首次构建就能带参数触发（Jenkinsfile 仍是参数的唯一来源）；
#   - XML 由 python3 生成并做转义，脚本内容原样内联（sandbox=true）；
#   - 已存在则 POST config.xml 更新，不存在则 createItem。

set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
JENKINS_URL=${JENKINS_URL:-http://127.0.0.1:8089}
JENKINS_USER=${JENKINS_USER:-admin}
JENKINS_PASS=${JENKINS_PASS:-}
JENKINS_PASS_FILE=${JENKINS_PASS_FILE:-/opt/bigtop-ci/jenkins-admin-password}
JOB_NAME=${JOB_NAME:-ambari-env-build}
JOB_DISABLED=${JOB_DISABLED:-false}

JENKINSFILE=${1:-$HERE/../Jenkinsfile}
JOB_NAME=${2:-$JOB_NAME}

[ -f "$JENKINSFILE" ] || { echo "找不到 Jenkinsfile: $JENKINSFILE" >&2; exit 2; }
command -v python3 >/dev/null 2>&1 || { echo "需要 python3 生成作业配置" >&2; exit 2; }

if [ -z "$JENKINS_PASS" ]; then
  [ -r "$JENKINS_PASS_FILE" ] || {
    echo "无法读取口令文件 $JENKINS_PASS_FILE；请改用 JENKINS_PASS=... 传入" >&2; exit 2; }
  JENKINS_PASS=$(cat "$JENKINS_PASS_FILE")
fi

JAR=$(mktemp)
CFG=$(mktemp)
OUT=$(mktemp)
trap 'rm -f "$JAR" "$CFG" "$OUT"' EXIT

AUTH=(-u "${JENKINS_USER}:${JENKINS_PASS}")
CRUMB_ARGS=()
crumb=$(curl -sS -c "$JAR" "${AUTH[@]}" "$JENKINS_URL/crumbIssuer/api/json" 2>/dev/null \
  | python3 -c 'import sys,json; print(json.load(sys.stdin).get("crumb",""))' 2>/dev/null || true)
if [ -n "${crumb:-}" ]; then
  CRUMB_ARGS=(-H "Jenkins-Crumb: ${crumb}")
fi

python3 - "$JENKINSFILE" "$JOB_DISABLED" >"$CFG" <<'PY'
import re
import sys
import xml.sax.saxutils as sx

jenkinsfile = sys.argv[1]
disabled = sys.argv[2]

src = open(jenkinsfile, encoding='utf-8').read()

params = []
in_block = False
for ln in src.splitlines():
    if not in_block:
        if re.match(r'^\s*parameters\s*\{\s*$', ln):
            in_block = True
        continue
    if re.match(r'^\s*\}\s*$', ln):
        break
    m = re.match(r"^\s*(string|text|choice|booleanParam)\((.*)\)\s*$", ln)
    if not m:
        continue
    kind, body = m.group(1), m.group(2)

    def quoted(key):
        mm = re.search(r"\b" + key + r":\s*'([^']*)'", body)
        return mm.group(1) if mm else ''

    name = quoted('name')
    if not name:
        continue
    desc = sx.escape(quoted('description'))

    if kind in ('string', 'text'):
        params.append('\n'.join([
            '    <hudson.model.StringParameterDefinition>',
            '      <name>%s</name>' % name,
            '      <description>%s</description>' % desc,
            '      <defaultValue>%s</defaultValue>' % sx.escape(quoted('defaultValue')),
            '      <trim>false</trim>',
            '    </hudson.model.StringParameterDefinition>',
        ]))
    elif kind == 'booleanParam':
        mm = re.search(r'defaultValue:\s*(true|false)', body)
        params.append('\n'.join([
            '    <hudson.model.BooleanParameterDefinition>',
            '      <name>%s</name>' % name,
            '      <description>%s</description>' % desc,
            '      <defaultValue>%s</defaultValue>' % (mm.group(1) if mm else 'false'),
            '    </hudson.model.BooleanParameterDefinition>',
        ]))
    else:  # choice
        mm = re.search(r'choices:\s*\[([^\]]*)\]', body)
        choices = re.findall(r"'([^']*)'", mm.group(1)) if mm else []
        if not choices:
            choices = ['']
        items = '\n'.join('          <string>%s</string>' % sx.escape(c) for c in choices)
        params.append('\n'.join([
            '    <hudson.model.ChoiceParameterDefinition>',
            '      <name>%s</name>' % name,
            '      <description>%s</description>' % desc,
            '      <choices class="java.util.Arrays$ArrayList">',
            '        <a class="string-array">',
            items,
            '        </a>',
            '      </choices>',
            '    </hudson.model.ChoiceParameterDefinition>',
        ]))

props = ''
if params:
    props = ('  <hudson.model.ParametersDefinitionProperty>\n'
             '    <parameterDefinitions>\n'
             + '\n'.join(params) + '\n'
             '    </parameterDefinitions>\n'
             '  </hudson.model.ParametersDefinitionProperty>\n')

script = sx.escape(src)
print("""<?xml version='1.1' encoding='UTF-8'?>
<flow-definition plugin="workflow-job">
  <actions/>
  <description>ambari-env 编译工作流（由 jenkins/deploy.sh 生成；参数来源：Jenkinsfile）</description>
  <keepDependencies>false</keepDependencies>
  <properties>
%s  </properties>
  <definition class="org.jenkinsci.plugins.workflow.cps.CpsFlowDefinition" plugin="workflow-cps">
    <script>%s</script>
    <sandbox>true</sandbox>
  </definition>
  <triggers/>
  <disabled>%s</disabled>
</flow-definition>""" % (props, script, 'true' if disabled == 'true' else 'false'))
PY

exists=$(curl -sS -o /dev/null -w '%{http_code}' "${AUTH[@]}" "$JENKINS_URL/job/$JOB_NAME/api/json" || true)
if [ "$exists" = "200" ]; then
  code=$(curl -sS -o "$OUT" -w '%{http_code}' "${AUTH[@]}" "${CRUMB_ARGS[@]}" \
    -H 'Content-Type: application/xml' --data-binary @"$CFG" \
    "$JENKINS_URL/job/$JOB_NAME/config.xml")
  action="更新"
else
  code=$(curl -sS -o "$OUT" -w '%{http_code}' "${AUTH[@]}" "${CRUMB_ARGS[@]}" \
    -H 'Content-Type: application/xml' --data-binary @"$CFG" \
    "$JENKINS_URL/createItem?name=$JOB_NAME")
  action="创建"
fi

if [ "$code" != "200" ]; then
  echo "[ERROR] ${action}作业失败，HTTP ${code}" >&2
  head -c 800 "$OUT" >&2
  exit 1
fi

nb_params=$(grep -c '<hudson.model.[A-Za-z]*ParameterDefinition>' "$CFG" || true)
echo "作业已${action}: ${JENKINS_URL}/job/${JOB_NAME}/  （参数 ${nb_params} 个，来源 ${JENKINSFILE}）"

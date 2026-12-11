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
# 把 ambari-env 的编译流水线发布到 Jenkins（创建或更新 Job，含参数定义）。
#
# Jenkins：http://192.168.100.103:8089/ （8080 被 chequ-site 占用，按指南避让到 8089）
# 用户：admin，口令默认读 /opt/bigtop-ci/jenkins-admin-password
#
# 用法：
#   ./publish-jobs.sh                 # 发布 pipelines/ 下全部 Job
#   ./publish-jobs.sh bigtop-360-rpm  # 只发布匹配的 Job
#
# 环境变量：JENKINS_URL / JENKINS_USER / JENKINS_PASS

set -euo pipefail
cd "$(dirname "$0")"

JENKINS_URL="${JENKINS_URL:-http://127.0.0.1:8089}"
JENKINS_USER="${JENKINS_USER:-admin}"
if [ -z "${JENKINS_PASS:-}" ]; then
  if [ -r /opt/bigtop-ci/jenkins-admin-password ]; then
    JENKINS_PASS="$(cat /opt/bigtop-ci/jenkins-admin-password)"
  else
    echo "缺少 JENKINS_PASS，且读不到 /opt/bigtop-ci/jenkins-admin-password" >&2
    exit 1
  fi
fi

# Bigtop 3.6.0 的 19 个组件：每个组件一个独立 Job（Bigtop-3.6.0-<component>）
BIGTOP_COMPONENTS="hadoop hive hbase phoenix tez spark ranger solr flink alluxio zeppelin livy airflow zookeeper kafka bigtop-utils bigtop-select bigtop-groovy bigtop-jsvc"

JOBS="bigtop-360-sync-source:Bigtop-3.6.0-sync-source
bigtop-360-publish-nexus:Bigtop-3.6.0-publish-nexus
bigtop-360-rpm:Bigtop-3.6.0-rpm
bigtop-360-rpm-all:Bigtop-3.6.0-rpm-all
ambari-310-rpm:Ambari-3.1.0-rpm
ambari-310-metrics-rpm:Ambari-Metrics-3.1.0-rpm
bigtop-330-ranger:Bigtop-3.3.0-ranger"

# 参数定义（与各 pipeline 里的 parameters 块保持一致；Jenkins 要求 Job 本身带参数才能 buildWithParameters）
params_xml() {
  case "$1" in
    bigtop-330-ranger)
      # Bigtop 3.3.0 的 ranger（2.4.0）；参数与 3.6.0 组件 Job 一致，去掉 3.3.0 线不存在的 PUBLISH_NEXUS
      cat <<'XML'
    <hudson.model.ParametersDefinitionProperty>
      <parameterDefinitions>
        <hudson.model.StringParameterDefinition>
          <name>PARENT_DIR</name><defaultValue>/usr/bigtop</defaultValue>
          <description>安装前缀（/usr/bigtop → /usr/bigtop/3.3.0/...），须与已编译依赖一致</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.BooleanParameterDefinition>
          <name>WITH_DEPS</name><defaultValue>true</defaultValue><description>先确保依赖组件已编译（DROP_DIR 已有同前缀 rpm 则跳过）</description>
        </hudson.model.BooleanParameterDefinition>
        <hudson.model.BooleanParameterDefinition>
          <name>FORCE_DEPS</name><defaultValue>false</defaultValue><description>依赖组件即使已编译也强制重编</description>
        </hudson.model.BooleanParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>SOURCE_CACHE</name><defaultValue>/opt/ci-cache/src/bigtop330</defaultValue>
          <description>3.3.0 源码缓存目录（rel/3.3.0 浅克隆，不访问 GitHub）</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>DROP_DIR</name><defaultValue>/opt/ci-cache/artifacts/bigtop330</defaultValue>
          <description>产物投放目录（同时作为“依赖已编译”的判据）</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>IMAGE</name><defaultValue>bigtop360-rpm-builder:el8</defaultValue>
          <description>构建镜像（与 3.6.0 共用：JDK8 + Gradle 5.6.4 + Maven）</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>CI_CONFIG</name><defaultValue>/opt/ci-cache/ci-config</defaultValue>
          <description>CI 构建配置目录（Maven/Ivy/Gradle 仓库与 LAN 代理）</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>CI_PROXY</name><defaultValue>http://192.168.100.107:7890</defaultValue>
          <description>构建容器访问外网用的 HTTP 代理（内网 Nexus 直连，不走代理）</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
      </parameterDefinitions>
    </hudson.model.ParametersDefinitionProperty>
XML
      ;;
    bigtop-component-job)
      cat <<'XML'
    <hudson.model.ParametersDefinitionProperty>
      <parameterDefinitions>
        <hudson.model.StringParameterDefinition>
          <name>PARENT_DIR</name><defaultValue>/usr/bigtop</defaultValue>
          <description>安装前缀（/usr/bigtop → /usr/bigtop/3.6.0/...），须与已编译依赖一致</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.BooleanParameterDefinition>
          <name>WITH_DEPS</name><defaultValue>true</defaultValue><description>先确保依赖组件已编译（DROP_DIR 已有同前缀 rpm 则跳过）</description>
        </hudson.model.BooleanParameterDefinition>
        <hudson.model.BooleanParameterDefinition>
          <name>FORCE_DEPS</name><defaultValue>false</defaultValue><description>依赖组件即使已编译也强制重编</description>
        </hudson.model.BooleanParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>SOURCE_CACHE</name><defaultValue>/opt/ci-cache/src/bigtop</defaultValue>
          <description>源码缓存目录（由 Bigtop-3.6.0-sync-source 维护）</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>DROP_DIR</name><defaultValue>/opt/ci-cache/artifacts/bigtop360</defaultValue>
          <description>产物投放目录（Nexus 发布来源；同时作为“依赖已编译”的判据）</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>IMAGE</name><defaultValue>__IMAGE_DEFAULT__</defaultValue>
          <description>构建镜像（airflow 用 el8-py311：airflow 2.11 要求 Python&gt;=3.8）</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>CI_CONFIG</name><defaultValue>/opt/ci-cache/ci-config</defaultValue>
          <description>CI 构建配置目录（Maven/Ivy/Gradle 仓库与 LAN 代理）</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>CI_PROXY</name><defaultValue>http://192.168.100.107:7890</defaultValue>
          <description>构建容器访问外网用的 HTTP 代理（内网 Nexus 直连，不走代理）</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.BooleanParameterDefinition>
          <name>PUBLISH_NEXUS</name><defaultValue>true</defaultValue><description>构建后触发 Nexus 发布</description>
        </hudson.model.BooleanParameterDefinition>
      </parameterDefinitions>
    </hudson.model.ParametersDefinitionProperty>
XML
      ;;
    bigtop-360-rpm|bigtop-component-rpm)
      cat <<'XML'
    <hudson.model.ParametersDefinitionProperty>
      <parameterDefinitions>
        <hudson.model.ChoiceParameterDefinition>
          <name>COMPONENT</name>
          <description>Bigtop 3.6.0 组件（19 个）</description>
          <choices class="java.util.Arrays$ArrayList">
            <a class="string-array">
              <string>hadoop</string><string>hive</string><string>hbase</string><string>phoenix</string>
              <string>tez</string><string>spark</string><string>ranger</string><string>solr</string>
              <string>flink</string><string>alluxio</string><string>zeppelin</string><string>livy</string>
              <string>airflow</string><string>zookeeper</string><string>kafka</string>
              <string>bigtop-utils</string><string>bigtop-select</string><string>bigtop-groovy</string><string>bigtop-jsvc</string>
            </a>
          </choices>
        </hudson.model.ChoiceParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>PARENT_DIR</name><defaultValue>/usr/bigtop</defaultValue>
          <description>安装前缀（/usr/bigtop → /usr/bigtop/3.6.0/...）</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.BooleanParameterDefinition>
          <name>WITH_DEPS</name><defaultValue>true</defaultValue><description>先确保依赖组件已编译（DROP_DIR 已有同前缀 rpm 则跳过）</description>
        </hudson.model.BooleanParameterDefinition>
        <hudson.model.BooleanParameterDefinition>
          <name>FORCE_DEPS</name><defaultValue>false</defaultValue><description>依赖组件即使已编译也强制重编</description>
        </hudson.model.BooleanParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>SOURCE_CACHE</name><defaultValue>/opt/ci-cache/src/bigtop</defaultValue>
          <description>源码缓存目录（由 Bigtop-3.6.0-sync-source 维护）</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>DROP_DIR</name><defaultValue>/opt/ci-cache/artifacts/bigtop360</defaultValue>
          <description>产物投放目录（Nexus 发布来源）</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>IMAGE</name><defaultValue>bigtop360-rpm-builder:el8</defaultValue>
          <description>构建镜像</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>CI_CONFIG</name><defaultValue>/opt/ci-cache/ci-config</defaultValue>
          <description>CI 构建配置目录（Maven/Ivy/Gradle 仓库与 LAN 代理）</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>CI_PROXY</name><defaultValue>http://192.168.100.107:7890</defaultValue>
          <description>构建容器访问外网用的 HTTP 代理</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.BooleanParameterDefinition>
          <name>PUBLISH_NEXUS</name><defaultValue>true</defaultValue><description>构建后触发 Nexus 发布</description>
        </hudson.model.BooleanParameterDefinition>
      </parameterDefinitions>
    </hudson.model.ParametersDefinitionProperty>
XML
      ;;
    bigtop-360-rpm-all)
      cat <<'XML'
    <hudson.model.ParametersDefinitionProperty>
      <parameterDefinitions>
        <hudson.model.StringParameterDefinition>
          <name>COMPONENTS</name><defaultValue>hive hbase phoenix tez spark ranger</defaultValue>
          <description>空格分隔的组件列表</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>PARENT_DIR</name><defaultValue>/usr/bigtop</defaultValue>
          <description>安装前缀</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.BooleanParameterDefinition>
          <name>WITH_DEPS</name><defaultValue>true</defaultValue><description>先确保依赖组件已编译（DROP_DIR 已有同前缀 rpm 则跳过）</description>
        </hudson.model.BooleanParameterDefinition>
        <hudson.model.BooleanParameterDefinition>
          <name>FORCE_DEPS</name><defaultValue>false</defaultValue><description>依赖组件即使已编译也强制重编</description>
        </hudson.model.BooleanParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>SOURCE_CACHE</name><defaultValue>/opt/ci-cache/src/bigtop</defaultValue>
          <description>源码缓存目录（由 Bigtop-3.6.0-sync-source 维护）</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>DROP_DIR</name><defaultValue>/opt/ci-cache/artifacts/bigtop360</defaultValue>
          <description>产物投放目录（Nexus 发布来源）</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>IMAGE</name><defaultValue>bigtop360-rpm-builder:el8</defaultValue>
          <description>构建镜像</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>CI_CONFIG</name><defaultValue>/opt/ci-cache/ci-config</defaultValue>
          <description>CI 构建配置目录（Maven/Ivy/Gradle 仓库与 LAN 代理）</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>CI_PROXY</name><defaultValue>http://192.168.100.107:7890</defaultValue>
          <description>构建容器访问外网用的 HTTP 代理</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.BooleanParameterDefinition>
          <name>PUBLISH_NEXUS</name><defaultValue>true</defaultValue><description>构建后触发 Nexus 发布</description>
        </hudson.model.BooleanParameterDefinition>
      </parameterDefinitions>
    </hudson.model.ParametersDefinitionProperty>
XML
      ;;
    bigtop-360-publish-nexus)
      cat <<'XML'
    <hudson.model.ParametersDefinitionProperty>
      <parameterDefinitions>
        <hudson.model.StringParameterDefinition>
          <name>DROP_DIR</name><defaultValue>/opt/ci-cache/artifacts/bigtop360</defaultValue>
          <description>本地投放目录（rpm）</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>NEXUS_URL</name><defaultValue>http://192.168.100.103:8081</defaultValue>
          <description>Nexus 地址</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>NEXUS_RAW_REPO</name><defaultValue>raw</defaultValue>
          <description>Nexus raw 仓库名</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>NEXUS_ROOT_PATH</name><defaultValue>ambari-env/3.1.0-bigtop-3.6.0/bigtop360</defaultValue>
          <description>仓库内路径</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>NEXUS_USER</name><defaultValue>admin</defaultValue>
          <description>Nexus 用户</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
      </parameterDefinitions>
    </hudson.model.ParametersDefinitionProperty>
XML
      ;;
    bigtop-360-sync-source)
      cat <<'XML'
    <hudson.model.ParametersDefinitionProperty>
      <parameterDefinitions>
        <hudson.model.StringParameterDefinition>
          <name>GIT_BRANCH</name><defaultValue>bigtop-3.6.0</defaultValue>
          <description>bigtop fork 分支</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>CACHE_DIR</name><defaultValue>/opt/ci-cache/src/bigtop</defaultValue>
          <description>源码缓存目录</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>GIT_URL</name><defaultValue>https://github.com/itongxiaojun/bigtop.git</defaultValue>
          <description>bigtop fork 地址</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
      </parameterDefinitions>
    </hudson.model.ParametersDefinitionProperty>
XML
      ;;
    ambari-310-rpm)
      cat <<'XML'
    <hudson.model.ParametersDefinitionProperty>
      <parameterDefinitions>
        <hudson.model.StringParameterDefinition>
          <name>GIT_BRANCH</name><defaultValue>ambari-3.1.0-bigtop-3.6.0</defaultValue>
          <description>ambari fork 分支</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>STACK_VERSION</name><defaultValue>3.6.0</defaultValue>
          <description>校验 BIGTOP/&lt;version&gt; stack 存在</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>IMAGE</name><defaultValue>ambari310-rpm-builder:el8</defaultValue>
          <description>构建镜像</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>CI_CONFIG</name><defaultValue>/opt/ci-cache/ci-config</defaultValue>
          <description>CI 构建配置目录（代理 / Maven / Ivy / 缓存入口）</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>CI_PROXY</name><defaultValue>http://192.168.100.107:7890</defaultValue>
          <description>构建容器访问外网用的 HTTP 代理（内网 Nexus 直连）</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>M2_CACHE</name><defaultValue>/opt/jenkins_home/.m2/repository</defaultValue>
          <description>持久化 Maven 本地仓库（沿用已有缓存）</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
      </parameterDefinitions>
    </hudson.model.ParametersDefinitionProperty>
XML
      ;;
    ambari-310-metrics-rpm)
      cat <<'XML'
    <hudson.model.ParametersDefinitionProperty>
      <parameterDefinitions>
        <hudson.model.StringParameterDefinition>
          <name>GIT_BRANCH</name><defaultValue>ambari-3.1.0-bigtop-3.6.0</defaultValue>
          <description>ambari fork 分支</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>BUILD_ARCH</name><defaultValue>x86_64</defaultValue>
          <description>build.os_arch</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
        <hudson.model.StringParameterDefinition>
          <name>METRICS_VERSION</name><defaultValue>3.1.0.0</defaultValue>
          <description>metrics.package.version</description><trim>false</trim>
        </hudson.model.StringParameterDefinition>
      </parameterDefinitions>
    </hudson.model.ParametersDefinitionProperty>
XML
      ;;
  esac
}

AUTH="-u ${JENKINS_USER}:${JENKINS_PASS}"
COOKIE_JAR="$(mktemp)"; CFG="$(mktemp)"
trap 'rm -f "$COOKIE_JAR" "$CFG"' EXIT
CRUMB_JSON="$(curl -s -c "$COOKIE_JAR" ${AUTH} "${JENKINS_URL}/crumbIssuer/api/json")"
CRUMB_FIELD="$(printf '%s' "$CRUMB_JSON" | python3 -c 'import sys,json;print(json.load(sys.stdin)["crumbRequestField"])')"
CRUMB_VALUE="$(printf '%s' "$CRUMB_JSON" | python3 -c 'import sys,json;print(json.load(sys.stdin)["crumb"])')"

filter="${1:-}"
while IFS=: read -r key job; do
  [ -n "$job" ] || continue
  if [ -n "$filter" ] && [[ "$key" != *"$filter"* ]]; then continue; fi
  if [ "$key" = "bigtop-component-rpm" ]; then
    src="pipelines/bigtop-component-rpm.template"
  else
    src="pipelines/${key}.groovy"
  fi
  [ -f "$src" ] || { echo "缺少流水线文件：$src" >&2; continue; }

  {
    printf '<?xml version="1.1" encoding="UTF-8"?>\n'
    printf '<flow-definition plugin="workflow-job">\n'
    case "$key" in
      bigtop-330-ranger) desc='Bigtop 3.3.0 组件 ranger 的 rpm 构建（/usr/bigtop 前缀，el8；ranger 2.4.0，先确保依赖已编译，已编译则跳过）' ;;
      *) desc="ambari-env: $key（源码/镜像/版本组合见 analysis/new-version-3.1.0-3.6.0.md）" ;;
    esac
    printf '  <description>%s</description>\n' "$desc"
    printf '  <keepDependencies>false</keepDependencies>\n'
    printf '  <properties>\n'
    params_xml "$key"
    printf '  </properties>\n'
    printf '  <definition class="org.jenkinsci.plugins.workflow.cps.CpsFlowDefinition" plugin="workflow-cps">\n'
    printf '    <script><![CDATA[\n'
    cat "$src"
    printf '\n]]></script>\n    <sandbox>true</sandbox>\n  </definition>\n'
    printf '  <triggers/>\n  <disabled>false</disabled>\n</flow-definition>\n'
  } > "$CFG"

  hdr=(-H 'Content-Type: application/xml; charset=UTF-8' -H "${CRUMB_FIELD}: ${CRUMB_VALUE}")
  code=$(curl -s -o /dev/null -w '%{http_code}' -b "$COOKIE_JAR" ${AUTH} "${hdr[@]}" \
    --data-binary "@${CFG}" "${JENKINS_URL}/createItem?name=${job}")
  if [ "$code" = "200" ]; then
    echo "创建 Job：${job}"
  else
    ucode=$(curl -s -o /dev/null -w '%{http_code}' -b "$COOKIE_JAR" ${AUTH} "${hdr[@]}" \
      --data-binary "@${CFG}" "${JENKINS_URL}/job/${job}/config.xml")
    echo "更新 Job：${job}（create=${code}, update=${ucode}）"
  fi
done <<< "$JOBS"

# ---- 每个 Bigtop 组件一个独立 Job ----
if [ -z "$filter" ] || [[ "bigtop-component" == *"$filter"* ]] || [[ "$filter" == "component" ]]; then
  for comp in $BIGTOP_COMPONENTS; do
    job="Bigtop-3.6.0-${comp}"
    src="pipelines/bigtop-component-rpm.template"
    {
      printf '<?xml version="1.1" encoding="UTF-8"?>\n'
      printf '<flow-definition plugin="workflow-job">\n'
      printf '  <description>Bigtop 3.6.0 组件 %s 的 rpm 构建（/usr/bigtop 前缀，el8；先确保依赖已编译，已编译则跳过）</description>\n' "$comp"
      printf '  <keepDependencies>false</keepDependencies>\n  <properties>\n'
      # airflow 2.11 需要 Python>=3.8，单独用带 python3.11 的派生镜像
      if [ "$comp" = "airflow" ]; then
        params_xml bigtop-component-job | sed 's|__IMAGE_DEFAULT__|bigtop360-rpm-builder:el8-py311|'
      else
        params_xml bigtop-component-job | sed 's|__IMAGE_DEFAULT__|bigtop360-rpm-builder:el8|'
      fi
      printf '  </properties>\n'
      printf '  <definition class="org.jenkinsci.plugins.workflow.cps.CpsFlowDefinition" plugin="workflow-cps">\n'
      printf '    <script><![CDATA[\n'
      sed "s/@@COMPONENT@@/${comp}/g" "$src"
      printf '\n]]></script>\n    <sandbox>true</sandbox>\n  </definition>\n'
      printf '  <triggers/>\n  <disabled>false</disabled>\n</flow-definition>\n'
    } > "$CFG"

    hdr=(-H 'Content-Type: application/xml; charset=UTF-8' -H "${CRUMB_FIELD}: ${CRUMB_VALUE}")
    code=$(curl -s -o /dev/null -w '%{http_code}' -b "$COOKIE_JAR" ${AUTH} "${hdr[@]}" \
      --data-binary "@${CFG}" "${JENKINS_URL}/createItem?name=${job}")
    if [ "$code" = "200" ]; then
      echo "创建组件 Job：${job}"
    else
      ucode=$(curl -s -o /dev/null -w '%{http_code}' -b "$COOKIE_JAR" ${AUTH} "${hdr[@]}" \
        --data-binary "@${CFG}" "${JENKINS_URL}/job/${job}/config.xml")
      echo "更新组件 Job：${job}（create=${code}, update=${ucode}）"
    fi
  done
fi

echo
echo "== 当前 Job"
JOBS_JSON="$(mktemp)"
curl -s -b "$COOKIE_JAR" ${AUTH} "${JENKINS_URL}/api/json?tree=jobs[name]" > "$JOBS_JSON"
JOBS_JSON="$JOBS_JSON" python3 - <<'PY'
import json, os
d=json.load(open(os.environ["JOBS_JSON"]))
for j in d.get("jobs", []):
    print("  %-34s %s" % (j["name"], j.get("color","")))
PY

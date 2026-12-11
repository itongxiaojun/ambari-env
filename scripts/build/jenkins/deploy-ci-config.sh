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
# 把 scripts/build/docker/assets/ci/ 下的 CI 构建配置部署到构建主机
#
# 部署目标：${CI_CONFIG:-/opt/ci-cache/ci-config}
#   - maven-settings.xml            Maven（Nexus 优先 + Central 回退 + LAN 代理）
#   - ivysettings.xml               Ant/Ivy（local-m2 -> Nexus -> Central）
#   - zz-ci-gradle-mirror.gradle    Gradle 仓库与插件解析 init 脚本
#   - docker-ci.sh                  流水线用 docker_ci() 包装函数
#   - patches/                      每次构建前应用到 Bigtop 源码的补丁
#
# 用法：
#   ./deploy-ci-config.sh                                  # 本机 /opt/ci-cache/ci-config
#   ./deploy-ci-config.sh --ssh fireflyer-0003             # 部署到远端构建主机
#   ./deploy-ci-config.sh --proxy http://192.168.100.107:7890
#
# 环境变量：CI_CONFIG（目标目录）、CI_PROXY（LAN 代理，默认 http://192.168.100.107:7890）

set -euo pipefail

cd "$(dirname "$0")"
ASSET_DIR="$(cd ../docker/assets/ci && pwd)"

SSH_TARGET=""
CONFIG_DIR="${CI_CONFIG:-/opt/ci-cache/ci-config}"
PROXY="${CI_PROXY:-http://192.168.100.107:7890}"

while [ $# -gt 0 ]; do
  case "$1" in
    --ssh) SSH_TARGET="$2"; shift 2 ;;
    --config-dir) CONFIG_DIR="$2"; shift 2 ;;
    --proxy) PROXY="$2"; shift 2 ;;
    -h|--help) sed -n '2,30p' "$0"; exit 0 ;;
    *) echo "未知参数：$1" >&2; exit 2 ;;
  esac
done

PROXY_HOST="${PROXY#*://}"; PROXY_HOST="${PROXY_HOST%%:*}"
PROXY_PORT="${PROXY##*:}"

STAGE="$(mktemp -d)"; trap 'rm -rf "$STAGE"' EXIT

echo "== 渲染 CI 配置（proxy=${PROXY_HOST}:${PROXY_PORT}）"
cp -R "${ASSET_DIR}/." "$STAGE/"
sed -i.bak -e "s|__CI_PROXY_HOST__|${PROXY_HOST}|g" -e "s|__CI_PROXY_PORT__|${PROXY_PORT}|g" \
  "$STAGE/maven-settings.xml"
rm -f "$STAGE/maven-settings.xml.bak"
# git 只认 gitconfig，不认 http_proxy 环境变量（bower/npm 的 GitHub 依赖走 git）
sed -i.bak -e "s|__CI_PROXY__|${PROXY}|g" "$STAGE/gitconfig"
rm -f "$STAGE/gitconfig.bak"
chmod 0755 "$STAGE/docker-ci.sh"

# 统一下载函数：先探代理，代理可用就只走代理（CI 主机所在网段直连外网会 TLS 中断，
# 直连尝试往往"连上但不传数据"，白白等满 --max-time）。代理不可用才退回直连。
PROXY_OK=0
if [ -n "${PROXY:-}" ] && curl -sf -m 8 -x "$PROXY" -o /dev/null https://repo1.maven.org/maven2/ 2>/dev/null; then
  PROXY_OK=1
fi
fetch_url() { # fetch_url <url> <out> <max_seconds>
  if [ "$PROXY_OK" = "1" ]; then
    curl -fsSL --retry 2 --connect-timeout 10 --max-time "$3" -x "$PROXY" -o "$2" "$1" 2>/dev/null
  else
    curl -fsSL --retry 2 --connect-timeout 10 --max-time "$3" -o "$2" "$1" 2>/dev/null
  fi
}
echo "== 外网出口：$([ "$PROXY_OK" = 1 ] && echo "LAN 代理 ${PROXY}" || echo "直连（代理不可用）")"
# ---- 预置 Maven 种子（Nexus 有模块但缺 artifact / Ivy 不回退的特例）----
# 只预置"必须"的：solr 的 lucene 构建里 spatial4j-0.7-tests.jar 在 Nexus 是 404，
# 而 Ivy 只从"模块描述符所在 resolver"取 artifact，不会回退到 central，必须本地命中。
MAVEN_MIRROR="${CI_MAVEN_MIRROR:-https://repo1.maven.org/maven2}"
# 注意：SEED_LIST 是用 for 逐词展开的，里面不能放注释行（会被当成 URL 去下载）。
# hadoop 3.2.4 的条目是给 solr 8.11.4 用的：solr/core/ivy.xml 的 test.DfsMiniCluster
# 直接依赖 hadoop-minicluster、hadoop-common(tests)、hadoop-hdfs(+tests)。Nexus 只缓存了
# 这些模块的 pom，jar 全是 404（proxy 抓不到上游）；Ivy 命中 ci-nexus 的描述符后不会为
# artifact 回退 central —— 只有 pom+jar 一起放进链首 ci-seed，描述符与 artifact 同源才行。
SEED_LIST="
org/codehaus/groovy/groovy-all/2.4.17/groovy-all-2.4.17.pom
org/codehaus/groovy/groovy-all/2.4.17/groovy-all-2.4.17.jar
org/locationtech/spatial4j/spatial4j/0.7/spatial4j-0.7.pom
org/locationtech/spatial4j/spatial4j/0.7/spatial4j-0.7.jar
org/locationtech/spatial4j/spatial4j/0.7/spatial4j-0.7-tests.jar
org/apache/hadoop/hadoop-common/3.2.4/hadoop-common-3.2.4.pom
org/apache/hadoop/hadoop-common/3.2.4/hadoop-common-3.2.4.jar
org/apache/hadoop/hadoop-common/3.2.4/hadoop-common-3.2.4-tests.jar
org/apache/hadoop/hadoop-hdfs/3.2.4/hadoop-hdfs-3.2.4.pom
org/apache/hadoop/hadoop-hdfs/3.2.4/hadoop-hdfs-3.2.4.jar
org/apache/hadoop/hadoop-hdfs/3.2.4/hadoop-hdfs-3.2.4-tests.jar
org/apache/hadoop/hadoop-minicluster/3.2.4/hadoop-minicluster-3.2.4.pom
org/apache/hadoop/hadoop-minicluster/3.2.4/hadoop-minicluster-3.2.4.jar
"

echo "== 下载 Maven 种子（mirror=${MAVEN_MIRROR}）"
for rel in $SEED_LIST; do
  dst="${STAGE}/m2-seed/${rel}"
  mkdir -p "$(dirname "$dst")"
  if [ -s "$dst" ]; then continue; fi
  if fetch_url "${MAVEN_MIRROR}/${rel}" "$dst" 120; then
    echo "   ok(maven) ${rel}"
  else
    echo "   !! 下载失败：${rel}" >&2
    rm -f "$dst"
  fi
done
ls -lR "${STAGE}/m2-seed" 2>/dev/null | tail -3 || true

# ---- 源码分发包种子（dl-seed）----
# BIGTOP_APACHE_MIRROR 指向 Nexus 的 apache-archive（proxy 仓库），但 Nexus 自身没有外网出口，
# 未缓存的分发包一律 404：zeppelin-0.11.2.tgz 就是如此，表现为
#   :zeppelin-download FAILED (HTTP 404 .../apache-archive//zeppelin/zeppelin-0.11.2//zeppelin-0.11.2.tgz)
# packages.gradle 的 download 任务在 DOWNLOAD_DST 已存在时会直接跳过下载，所以把分发包预置到
# dl-seed、构建前拷进 <workspace>/dl/ 即可。
# 下载结果缓存在 SEED_CACHE，重复部署不再走网络。
ARCHIVE_MIRROR="${CI_ARCHIVE_MIRROR:-https://archive.apache.org/dist}"
# 格式：<archive 相对路径>|<dl/ 下的文件名>|<sha256>
# 第二列必须等于 bigtop.bom 里的 tarball.destination（packages.gradle 用
#   downloaddst = DL_DIR + "/" + tarball.destination
# 做存在性判断；zeppelin 的 destination 是 zeppelin-0.11.2.tar.gz，而上游文件名是 .tgz）。
DL_SEED_LIST="
zeppelin/zeppelin-0.11.2/zeppelin-0.11.2.tgz|zeppelin-0.11.2.tar.gz|1a9249627a64fb223108120210c4e922532ae98aebf4743925de4418836501d9
"
SEED_CACHE="${CI_SEED_CACHE:-${TMPDIR:-/tmp}/ambari-env-ci-seed}"
mkdir -p "$SEED_CACHE"
echo "== 下载源码分发包种子（mirror=${ARCHIVE_MIRROR}, cache=${SEED_CACHE}）"
for entry in $DL_SEED_LIST; do
  rel="${entry%%|*}"; rest="${entry#*|}"
  name="${rest%%|*}"; want_sha="${rest##*|}"
  dst="${STAGE}/dl-seed/${name}"
  cached="${SEED_CACHE}/${name}"
  mkdir -p "$(dirname "$dst")" "$(dirname "$cached")"
  if [ -s "$cached" ] && ! gzip -t "$cached" 2>/dev/null; then
    echo "   !! 缓存文件损坏，删除重下：${name}" >&2
    rm -f "$cached"
  fi
  if [ ! -s "$cached" ]; then
    if fetch_url "${ARCHIVE_MIRROR}/${rel}" "$cached" 180; then
      echo "   ok(archive) ${rel}"
    else
      echo "   !! 下载失败：${rel}（该组件的 -download 任务会 404）" >&2
      rm -f "$cached"
      continue
    fi
  fi
  # 完整性校验：压缩包必须可读，且 sha256 与钉住值一致（防止"下载被截断但文件存在"被当成成功）
  if ! gzip -t "$cached" 2>/dev/null; then
    echo "   !! ${name} 不是完整 gzip，丢弃" >&2
    rm -f "$cached"; continue
  fi
  got_sha="$(sha256sum "$cached" 2>/dev/null | cut -d" " -f1)"
  if [ "$got_sha" != "$want_sha" ]; then
    echo "   !! ${name} sha256 不符（got=${got_sha} want=${want_sha}），丢弃" >&2
    rm -f "$cached"; continue
  fi
  cp -f "$cached" "$dst" && echo "   ok(seed)  ${name} ($(du -h "$dst" | cut -f1), sha256 ${got_sha:0:12}…)"
done

# ---- airflow 2.11.0 官方 constraints（pip 版本回溯慢且不可复现，且不 pin 会装到 cryptography>=45）----
AIRFLOW_CONSTRAINTS_URL="${CI_AIRFLOW_CONSTRAINTS_URL:-https://raw.githubusercontent.com/apache/airflow/constraints-2.11.0/constraints-3.11.txt}"
if [ ! -s "${STAGE}/airflow-constraints-3.11.txt" ]; then
  if ! curl -fsSL --retry 3 --connect-timeout 10 -o "${STAGE}/airflow-constraints-3.11.txt" "$AIRFLOW_CONSTRAINTS_URL" 2>/dev/null; then
    curl -fsSL --retry 3 -x "${PROXY}" -o "${STAGE}/airflow-constraints-3.11.txt" "$AIRFLOW_CONSTRAINTS_URL" 2>/dev/null || true
  fi
  [ -s "${STAGE}/airflow-constraints-3.11.txt" ] && echo "   ok airflow constraints: $(wc -l < "${STAGE}/airflow-constraints-3.11.txt") 行" \
    || echo "   !! airflow constraints 下载失败（构建时会退化为 cryptography<45）" >&2
fi


# ---- livy 0.9.0 的 apache-incubator-disclaimer-resource-bundle:1.2-SNAPSHOT ----
# Livy 0.9.0 的 pom.xml 里 hardcode 了 1.2-SNAPSHOT，Apache snapshots 仓库早已不再提供该版本，
# 而 Central 只有 1.5/1.7/1.8。这里用 1.5 的内容在本地装成 1.2-SNAPSHOT（只是 disclaimer 资源包，
# remote-resources 插件只做拷贝，不校验版本内容），让 livy 的 mvn install 能离线解析。
DISCLAIMER_VER="1.5"
DISCLAIMER_DIR="org/apache/apache/resources/apache-incubator-disclaimer-resource-bundle"
DISCLAIMER_REL="${DISCLAIMER_DIR}/${DISCLAIMER_VER}/apache-incubator-disclaimer-resource-bundle-${DISCLAIMER_VER}"
DST="${STAGE}/m2-seed/${DISCLAIMER_DIR}/1.2-SNAPSHOT"
mkdir -p "$DST"
if [ ! -s "${DST}/apache-incubator-disclaimer-resource-bundle-1.2-SNAPSHOT.jar" ]; then
  if ! curl -fsSL --retry 3 --connect-timeout 10 -o "${DST}/apache-incubator-disclaimer-resource-bundle-1.2-SNAPSHOT.jar" "${MAVEN_MIRROR}/${DISCLAIMER_REL}.jar" 2>/dev/null; then
    curl -fsSL --retry 3 -x "${PROXY}" -o "${DST}/apache-incubator-disclaimer-resource-bundle-1.2-SNAPSHOT.jar" "${MAVEN_MIRROR}/${DISCLAIMER_REL}.jar" 2>/dev/null || true
  fi
  if ! curl -fsSL --retry 3 --connect-timeout 10 -o /tmp/disclaimer.pom "${MAVEN_MIRROR}/${DISCLAIMER_REL}.pom" 2>/dev/null; then
    curl -fsSL --retry 3 -x "${PROXY}" -o /tmp/disclaimer.pom "${MAVEN_MIRROR}/${DISCLAIMER_REL}.pom" 2>/dev/null || true
  fi
  if [ -s /tmp/disclaimer.pom ]; then
    sed -e "s|<version>${DISCLAIMER_VER}</version>|<version>1.2-SNAPSHOT</version>|" /tmp/disclaimer.pom \
      > "${DST}/apache-incubator-disclaimer-resource-bundle-1.2-SNAPSHOT.pom" || true
    rm -f /tmp/disclaimer.pom
  fi
  ls -l "$DST" | tail -3
fi
find "$STAGE" -type f -name '*.patch' -exec chmod 0644 {} + 2>/dev/null || true

if [ -n "$SSH_TARGET" ]; then
  echo "== 上传到 ${SSH_TARGET}:${CONFIG_DIR}"
  ssh -o BatchMode=yes "$SSH_TARGET" "mkdir -p '${CONFIG_DIR}' && rm -rf '${CONFIG_DIR}/patches'"
  # COPYFILE_DISABLE 避免 macOS 的 ._* AppleDouble 文件混进配置目录
  COPYFILE_DISABLE=1 tar -C "$STAGE" -cf - . | ssh -o BatchMode=yes "$SSH_TARGET" "tar -C '${CONFIG_DIR}' -xf -"
  ssh -o BatchMode=yes "$SSH_TARGET" "chmod 0755 '${CONFIG_DIR}/docker-ci.sh'; ls -l '${CONFIG_DIR}'"
else
  echo "== 安装到本机 ${CONFIG_DIR}"
  mkdir -p "$CONFIG_DIR"
  rm -rf "${CONFIG_DIR:?}/patches"
  cp -R "$STAGE/." "$CONFIG_DIR/"
  chmod 0755 "$CONFIG_DIR/docker-ci.sh"
  ls -l "$CONFIG_DIR"
fi

echo
echo "== 自检"
if [ -n "$SSH_TARGET" ]; then
  ssh -o BatchMode=yes "$SSH_TARGET" "
    bash -n '${CONFIG_DIR}/docker-ci.sh' && echo 'docker-ci.sh 语法 OK'
    grep -q '${PROXY_HOST}' '${CONFIG_DIR}/maven-settings.xml' && echo 'maven-settings.xml 代理已注入'
    grep -q '${PROXY}' '${CONFIG_DIR}/gitconfig' && echo 'gitconfig 代理已注入'
    python3 -c 'import xml.dom.minidom,sys; xml.dom.minidom.parse(sys.argv[1])' '${CONFIG_DIR}/maven-settings.xml' && echo 'maven-settings.xml XML OK'
    python3 -c 'import xml.dom.minidom,sys; xml.dom.minidom.parse(sys.argv[1])' '${CONFIG_DIR}/ivysettings.xml' && echo 'ivysettings.xml XML OK'
  "
else
  bash -n "$CONFIG_DIR/docker-ci.sh" && echo 'docker-ci.sh 语法 OK'
  grep -q "$PROXY_HOST" "$CONFIG_DIR/maven-settings.xml" && echo 'maven-settings.xml 代理已注入'
  python3 -c 'import xml.dom.minidom,sys; xml.dom.minidom.parse(sys.argv[1])' "$CONFIG_DIR/maven-settings.xml" && echo 'maven-settings.xml XML OK'
  python3 -c 'import xml.dom.minidom,sys; xml.dom.minidom.parse(sys.argv[1])' "$CONFIG_DIR/ivysettings.xml" && echo 'ivysettings.xml XML OK'
fi

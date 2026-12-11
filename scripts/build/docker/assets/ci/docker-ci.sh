#!/bin/bash
# CI 构建容器的统一入口：docker_ci <docker run 参数...>
#
# 由流水线在 stage 里 `. "${CI_CONFIG}/docker-ci.sh"` 后使用（Jenkins 的 sh 是 dash，
# 必须用 `.` 而不是 `source`），负责把
#   - 外网出口（LAN HTTP 代理）
#   - Maven settings（Nexus 优先 + Central 回退）
#   - Ivy settings（local-m2 -> Nexus -> Central）
#   - Gradle 仓库 init 脚本
#   - 持久化 Maven / Ivy / yarn / npm 缓存
#   - 容器内 git 代理配置（bower 等用 git 拉 GitHub 依赖）
# 一次性注入构建容器，避免每个组件 Job 各写一遍。
#
# 依赖：CI_CONFIG 目录（默认 /opt/ci-cache/ci-config，由 deploy-ci-config.sh 部署）
#
# 关键点：Java 系工具（Maven/Gradle/Ant-Ivy）不读 http_proxy 环境变量，
# 而且不能把 JVM 参数塞进 MAVEN_OPTS / GRADLE_OPTS / ANT_OPTS —— 这些变量会被
# 各启动脚本 unquoted 展开，值里的 `|`（http.nonProxyHosts 的分隔符）会被当成管道，
# 实测报 `gradle: line 181: localhost: command not found`。
# 用 JAVA_TOOL_OPTIONS 由 JVM 自己解析，不经过任何 shell 展开，最稳。
#
# 其余客户端（curl/wget/git/pip/npm/yarn/bower 脚本）通过 http_proxy/https_proxy/no_proxy 生效。
# 例外是 git 自己：它不读这些环境变量，只能靠 ~/.gitconfig 里的 http.proxy，
# 所以这里额外挂载 ${CI_CONFIG}/gitconfig（由 deploy-ci-config.sh 渲染代理地址）。

CI_CONFIG="${CI_CONFIG:-/opt/ci-cache/ci-config}"
CI_PROXY="${CI_PROXY:-http://192.168.100.107:7890}"
# 持久化 Maven 本地仓库：避免每轮把同一个依赖重新下几百 MB（spark 冷仓 help:evaluate 就要 8.5min）
CI_M2_CACHE="${CI_M2_CACHE:-/opt/ci-cache/m2/repository}"
# 持久化 Ivy 缓存：solr 这类 ant+ivy 组件每个容器都从零下载（上一轮 solr 光解析就 48min），
# 缓存到宿主后重跑只补增量。ci-seed 在 resolver 链首，seed 增减会自然生效。
CI_IVY_CACHE="${CI_IVY_CACHE:-/opt/ci-cache/ivy2}"
# 持久化 yarn/npm 缓存：ambari-web 的 mvn clean 会删掉 classic/latest 的 node_modules，
# 每轮都要重新拉 1300+ 个包（冷缓存走代理 10min+，中途代理抖动就得重来）。
# 缓存落到宿主后重跑只补增量；yarn/npm 自带完整性校验，不会用到坏包。
CI_YARN_CACHE="${CI_YARN_CACHE:-/opt/ci-cache/yarn}"
CI_NPM_CACHE="${CI_NPM_CACHE:-/opt/ci-cache/npm}"

_ci_proxy_host="${CI_PROXY#*://}"
_ci_proxy_host="${_ci_proxy_host%%:*}"
_ci_proxy_port="${CI_PROXY##*:}"

CI_JAVA_PROXY="-Dhttp.proxyHost=${_ci_proxy_host} -Dhttp.proxyPort=${_ci_proxy_port}"
CI_JAVA_PROXY="${CI_JAVA_PROXY} -Dhttps.proxyHost=${_ci_proxy_host} -Dhttps.proxyPort=${_ci_proxy_port}"
CI_JAVA_PROXY="${CI_JAVA_PROXY} -Dhttp.nonProxyHosts=192.168.100.*|localhost|127.0.0.1"

# curl/wget/git/pip 等认这个
export CI_NO_PROXY="192.168.100.0/24,localhost,127.0.0.1"

docker_ci() {
  # 代理探活（只告警不阻断：内网 Nexus 命中时本来就不需要代理）
  if command -v curl >/dev/null 2>&1; then
    if ! curl -sf -m 5 -x "${CI_PROXY}" -o /dev/null https://repo.maven.apache.org/maven2/ 2>/dev/null; then
      echo "!! WARN: LAN 代理 ${CI_PROXY} 不可用；Nexus 未缓存的依赖会失败" >&2
    fi
  fi
  # git 只认 ~/.gitconfig：bower/npm 用 git 拉 GitHub 依赖时需要代理；文件不存在就跳过（兼容老部署）
  mkdir -p "${CI_YARN_CACHE}" "${CI_NPM_CACHE}"
  _ci_gitconfig=""
  if [ -f "${CI_CONFIG}/gitconfig" ]; then
    _ci_gitconfig="-v ${CI_CONFIG}/gitconfig:/root/.gitconfig:ro"
  fi
  docker run --rm \
    -e http_proxy="${CI_PROXY}" -e https_proxy="${CI_PROXY}" \
    -e HTTP_PROXY="${CI_PROXY}" -e HTTPS_PROXY="${CI_PROXY}" \
    -e no_proxy="${CI_NO_PROXY}" -e NO_PROXY="${CI_NO_PROXY}" \
    -e JAVA_TOOL_OPTIONS="${JAVA_TOOL_OPTIONS:-} ${CI_JAVA_PROXY}" \
    -e PIP_INDEX_URL="${PIP_INDEX_URL:-https://pypi.org/simple}" \
    -e PIP_DEFAULT_TIMEOUT="${PIP_DEFAULT_TIMEOUT:-60}" \
    -e PIP_TRUSTED_HOST="${PIP_TRUSTED_HOST:-}" \
    -e YARN_CACHE_FOLDER=/root/.cache/yarn \
    -e npm_config_cache=/root/.npm \
    ${_ci_gitconfig} \
    -v "${CI_CONFIG}":/ci-config:ro \
    -v "${CI_CONFIG}/maven-settings.xml":/root/.m2/settings.xml:ro \
    -v "${CI_CONFIG}/zz-ci-gradle-mirror.gradle":/root/.gradle/init.d/zz-ci-gradle-mirror.gradle:ro \
    -v "${CI_M2_CACHE}":/root/.m2/repository \
    -v "${CI_IVY_CACHE}":/root/.ivy2 \
    -v "${CI_YARN_CACHE}":/root/.cache/yarn \
    -v "${CI_NPM_CACHE}":/root/.npm \
    "$@"
}

# 兼容：只要求"有代理/配置"但不跑 docker 的场景（例如宿主侧命令）
ci_env_summary() {
  echo "CI_CONFIG=${CI_CONFIG}"
  echo "CI_PROXY=${CI_PROXY}"
  echo "CI_NO_PROXY=${CI_NO_PROXY}"
  echo "JAVA_TOOL_OPTIONS: ${CI_JAVA_PROXY}"
  echo "CI_YARN_CACHE=${CI_YARN_CACHE}"
  echo "CI_NPM_CACHE=${CI_NPM_CACHE}"
}

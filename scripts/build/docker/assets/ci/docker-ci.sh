#!/bin/bash
# CI 构建容器的统一入口：docker_ci <docker run 参数...>
#
# 由流水线在 stage 里 `. "${CI_CONFIG}/docker-ci.sh"` 后使用（Jenkins 的 sh 是 dash，
# 必须用 `.` 而不是 `source`），负责把
#   - 外网出口（LAN HTTP 代理）
#   - Maven settings（Nexus 优先 + Central 回退）
#   - Ivy settings（local-m2 -> Nexus -> Central）
#   - Gradle 仓库 init 脚本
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
# 其余客户端（curl/wget/git/pip/dnf/rpm 脚本）通过 http_proxy/https_proxy/no_proxy 生效。

CI_CONFIG="${CI_CONFIG:-/opt/ci-cache/ci-config}"
CI_PROXY="${CI_PROXY:-http://192.168.100.107:7890}"
# 持久化 Maven 本地仓库：避免每轮把同一个依赖重新下几百 MB（spark 冷仓 help:evaluate 就要 8.5min）
CI_M2_CACHE="${CI_M2_CACHE:-/opt/ci-cache/m2/repository}"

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
  docker run --rm \
    -e http_proxy="${CI_PROXY}" -e https_proxy="${CI_PROXY}" \
    -e HTTP_PROXY="${CI_PROXY}" -e HTTPS_PROXY="${CI_PROXY}" \
    -e no_proxy="${CI_NO_PROXY}" -e NO_PROXY="${CI_NO_PROXY}" \
    -e JAVA_TOOL_OPTIONS="${JAVA_TOOL_OPTIONS:-} ${CI_JAVA_PROXY}" \
    -e PIP_INDEX_URL="${PIP_INDEX_URL:-https://pypi.org/simple}" \
    -e PIP_DEFAULT_TIMEOUT="${PIP_DEFAULT_TIMEOUT:-60}" \
    -e PIP_TRUSTED_HOST="${PIP_TRUSTED_HOST:-}" \
    -v "${CI_CONFIG}":/ci-config:ro \
    -v "${CI_CONFIG}/maven-settings.xml":/root/.m2/settings.xml:ro \
    -v "${CI_CONFIG}/zz-ci-gradle-mirror.gradle":/root/.gradle/init.d/zz-ci-gradle-mirror.gradle:ro \
    -v "${CI_M2_CACHE}":/root/.m2/repository \
    "$@"
}

# 兼容：只要求"有代理/配置"但不跑 docker 的场景（例如宿主侧命令）
ci_env_summary() {
  echo "CI_CONFIG=${CI_CONFIG}"
  echo "CI_PROXY=${CI_PROXY}"
  echo "CI_NO_PROXY=${CI_NO_PROXY}"
  echo "JAVA_TOOL_OPTIONS: ${CI_JAVA_PROXY}"
}

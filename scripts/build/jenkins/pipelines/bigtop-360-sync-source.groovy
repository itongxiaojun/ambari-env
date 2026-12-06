// Bigtop 3.6.0 源码缓存同步（只在这里下载/更新 git 仓库，其他组件 Job 复用本地缓存）
//
// 缓存位置：/opt/ci-cache/src/bigtop（宿主机 /opt/ci-cache 已挂进 Jenkins 容器，路径一致）
// 组件 Job 直接从这个目录拷贝源码，不再访问 GitHub。
//
// 注意：不要用 `git fetch origin branch:refs/remotes/origin/branch` 这种带目标 ref 的写法，
//       缓存里残留的 remote-tracking ref/lock 会让 fetch 报
//       “cannot lock ref ... unable to resolve reference”，同步直接失败。
//       这里统一 fetch 到 FETCH_HEAD 再 reset，最稳。

pipeline {
  agent any

  options {
    timestamps()
    buildDiscarder(logRotator(numToKeepStr: '10'))
    timeout(time: 30, unit: 'MINUTES')
  }

  parameters {
    string(name: 'GIT_BRANCH', defaultValue: 'bigtop-3.6.0', description: 'bigtop fork 分支')
    string(name: 'CACHE_DIR', defaultValue: '/opt/ci-cache/src/bigtop', description: '宿主机与容器内一致的缓存路径')
    string(name: 'GIT_URL', defaultValue: 'https://github.com/itongxiaojun/bigtop.git', description: 'bigtop fork 地址')
    string(name: 'CI_PROXY', defaultValue: 'http://192.168.100.107:7890', description: '访问 GitHub 用的 HTTP 代理（CI 主机无外网直连，内网 Nexus 不走代理）')
  }

  stages {
    stage('Sync cache') {
      steps {
        sh '''
          set -euo pipefail
          CACHE="${CACHE_DIR:-/opt/ci-cache/src/bigtop}"
          BRANCH="${GIT_BRANCH:-bigtop-3.6.0}"
          GIT_URL="${GIT_URL:-https://github.com/itongxiaojun/bigtop.git}"
          # CI 主机外网只能走 LAN 代理；git 认 http.proxy，Nexus/GitHub 二选一时用 -c 传入
          CI_PROXY="${CI_PROXY:-}"
          GIT_PROXY_OPTS=""
          if [ -n "$CI_PROXY" ]; then
            GIT_PROXY_OPTS="-c http.proxy=$CI_PROXY -c https.proxy=$CI_PROXY"
            echo "== git 走代理：$CI_PROXY"
          fi

          if [ -d "$CACHE/.git" ]; then
            echo "== 更新已有缓存：$CACHE"
            git -C "$CACHE" remote set-url origin "${GIT_URL}" || true
            # 清掉可能损坏的 remote-tracking ref 与残留锁，避免 fetch 时 lock ref 失败
            rm -f "$CACHE/.git/refs/remotes/origin/${BRANCH}" \
                  "$CACHE/.git/refs/remotes/origin/${BRANCH}.lock" 2>/dev/null || true
            git -C "$CACHE" $GIT_PROXY_OPTS fetch --depth=1 --force origin "${BRANCH}"
            git -C "$CACHE" reset --hard FETCH_HEAD
          else
            echo "== 首次克隆（浅克隆）：$CACHE"
            mkdir -p "$(dirname "$CACHE")"
            rm -rf "$CACHE"
            git $GIT_PROXY_OPTS clone --depth 1 --branch "${BRANCH}" "${GIT_URL}" "$CACHE"
          fi

          git -C "$CACHE" log --oneline -1
          echo "缓存大小：$(du -sh "$CACHE" | cut -f1)"
        '''
      }
    }
  }

  post {
    success { echo "源码缓存已更新：${params.CACHE_DIR}（${params.GIT_BRANCH}）" }
  }
}

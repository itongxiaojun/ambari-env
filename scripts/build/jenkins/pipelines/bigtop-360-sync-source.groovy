// Bigtop 3.6.0 源码缓存同步（只在这里下载/更新 git 仓库，其他组件 Job 复用本地缓存）
//
// 缓存位置：/opt/ci-cache/src/bigtop（宿主机 /opt/ci-cache 已挂进 Jenkins 容器，路径一致）
// 组件 Job 直接从这个目录拷贝源码，不再访问 GitHub。
//
// 建议：分支变更后手动跑一次；或用 SCM 轮询/定时触发。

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
  }

  stages {
    stage('Sync cache') {
      steps {
        sh '''
          set -euo pipefail
          CACHE="${CACHE_DIR}"
          if [ -d "$CACHE/.git" ]; then
            echo "== 更新已有缓存：$CACHE"
            git -C "$CACHE" remote set-url origin https://github.com/itongxiaojun/bigtop.git || true
            git -C "$CACHE" fetch --prune --force origin "${GIT_BRANCH}:refs/remotes/origin/${GIT_BRANCH}"
            git -C "$CACHE" checkout -f -B "${GIT_BRANCH}" "origin/${GIT_BRANCH}"
          else
            echo "== 首次克隆（浅克隆）：$CACHE"
            mkdir -p "$(dirname "$CACHE")"
            git clone --depth 1 --branch "${GIT_BRANCH}" \\
              https://github.com/itongxiaojun/bigtop.git "$CACHE"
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

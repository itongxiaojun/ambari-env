// Bigtop 3.6.0 多组件批量 rpm 构建（顺序执行，单个失败不中断，最后统一归档）
// 默认构建：hive hbase phoenix tez spark ranger（按依赖与常见程度排序）
// 可用 COMPONENTS 覆盖；每个组件独立日志，失败会在构建摘要中列出

pipeline {
  agent any

  options {
    timestamps()
    buildDiscarder(logRotator(numToKeepStr: '10'))
    timeout(time: 8, unit: 'HOURS')
  }

  parameters {
    string(name: 'COMPONENTS',
           defaultValue: 'hive hbase phoenix tez spark ranger',
           description: '空格分隔的组件列表（19 个可选）')
    string(name: 'PARENT_DIR', defaultValue: '/usr/bigtop', description: '安装前缀')
    booleanParam(name: 'WITH_DEPS', defaultValue: true, description: '连带构建依赖组件')
    string(name: 'SOURCE_CACHE', defaultValue: '/opt/ci-cache/src/bigtop', description: '源码缓存目录（由 Bigtop-3.6.0-sync-source 维护）')
    string(name: 'DROP_DIR', defaultValue: '/opt/ci-cache/artifacts/bigtop360', description: '产物投放目录（Nexus 发布来源）')
    booleanParam(name: 'PUBLISH_NEXUS', defaultValue: true, description: '构建后触发 Nexus 发布')
  }

  stages {
    stage('Source from cache') {
      steps {
        sh '''
          set -euo pipefail
          WS_HOST=$(echo "$WORKSPACE" | sed 's|^/var/jenkins_home|/opt/jenkins_home|')
          [ -d "${SOURCE_CACHE}/.git" ] || {
            echo "缺少源码缓存 ${SOURCE_CACHE}，请先运行 Job: Bigtop-3.6.0-sync-source"
            exit 1
          }
          echo "== 清理旧工作区（容器内 root 执行）"
          docker run --rm -v "$WS_HOST":/bigtop bigtop360-rpm-builder:el8 \
            /bin/bash -lc 'find /bigtop -mindepth 1 -maxdepth 1 -exec rm -rf {} +'
          echo "== 从缓存拷贝源码（不访问 GitHub）"
          tar -C "${SOURCE_CACHE}" -cf - . | tar -C "$WORKSPACE" -xf -
          git -C "$WORKSPACE" log --oneline -1
        '''
      }
    }

    stage('Build components') {
      steps {
        sh '''
          set -uo pipefail
          WS_HOST=$(echo "$WORKSPACE" | sed 's|^/var/jenkins_home|/opt/jenkins_home|')
          mkdir -p rpm-out
          ok=""; fail=""
          for c in ${COMPONENTS}; do
            echo "==================== $c ===================="
            if docker run --rm \
                 -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0="*" \
                 -e BIGTOP_APACHE_MIRROR="http://192.168.100.103:8081/repository/apache-archive" \
            -e BIGTOP_APACHE_ARCHIVE="http://192.168.100.103:8081/repository/apache-archive" \
            -v "$WS_HOST":/bigtop -w /bigtop \
                 bigtop360-rpm-builder:el8 /bin/bash -lc \
                 "gradle --no-daemon -PparentDir=${PARENT_DIR} -PpkgSuffix -Dbuildwithdeps=${WITH_DEPS} ${c}-rpm"; then
              ok="$ok $c"
              find "output/$c" -name '*.rpm' -not -name '*.src.rpm' -not -name '*debug*' -print0 2>/dev/null | xargs -0 -r -I{} cp -f {} rpm-out/ || true
              rm -rf "build/$c" || true
            else
              fail="$fail $c"
            fi
          done
          echo "==== 成功:${ok:- 无}"
          echo "==== 失败:${fail:- 无}"
          [ -z "$fail" ]
        '''
      }
    }

    stage('Stage to mirror') {
      steps {
        sh '''
          set -euo pipefail
          mkdir -p "${DROP_DIR}"
          cp -f rpm-out/*.rpm "${DROP_DIR}"/ 2>/dev/null || true
          echo "已投放 $(ls rpm-out/*.rpm 2>/dev/null | wc -l) 个 rpm 到 ${DROP_DIR}"
        '''
      }
    }

    stage('Archive') {
      steps {
        archiveArtifacts artifacts: 'rpm-out/*.rpm', allowEmptyArchive: true
      }
    }
  }
  post {
    success {
      script {
        if (params.PUBLISH_NEXUS) {
          build job: 'Bigtop-3.6.0-publish-nexus', wait: false
        }
      }
    }
  }
}

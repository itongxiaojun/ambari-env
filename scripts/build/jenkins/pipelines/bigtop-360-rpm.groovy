// Bigtop 3.6.0 单组件 rpm 构建（安装前缀 /usr/bigtop）
// 镜像：bigtop360-rpm-builder:el8（Rocky 8 + JDK8 + Gradle 5.6.4 + Maven 3.8.6 + Boost 1.83）
// 源码：itongxiaojun/bigtop 的 bigtop-3.6.0 分支（基于 apache rel/3.6.0）

pipeline {
  agent any

  options {
    timestamps()
    buildDiscarder(logRotator(numToKeepStr: '30'))
    timeout(time: 4, unit: 'HOURS')
  }

  parameters {
    choice(
      name: 'COMPONENT',
      choices: ['hadoop', 'hive', 'hbase', 'phoenix', 'tez', 'spark', 'ranger', 'solr',
                'flink', 'alluxio', 'zeppelin', 'livy', 'airflow', 'zookeeper', 'kafka',
                'bigtop-utils', 'bigtop-select', 'bigtop-groovy', 'bigtop-jsvc'],
      description: 'Bigtop 3.6.0 组件（19 个）'
    )
    string(name: 'PARENT_DIR', defaultValue: '/usr/bigtop', description: '安装前缀（/usr/bigtop → /usr/bigtop/3.6.0/...）')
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
          echo "== 清理旧工作区（容器内 root 执行，避免 root 属主文件删不掉）"
          docker run --rm -v "$WS_HOST":/bigtop bigtop360-rpm-builder:el8 \
            /bin/bash -lc 'find /bigtop -mindepth 1 -maxdepth 1 -exec rm -rf {} +'
          echo "== 从缓存拷贝源码（不访问 GitHub）"
          tar -C "${SOURCE_CACHE}" -cf - . | tar -C "$WORKSPACE" -xf -
          git -C "$WORKSPACE" log --oneline -1
        '''
      }
    }

    stage('Build rpm') {
      steps {
        sh '''
          set -euo pipefail
          WS_HOST=$(echo "$WORKSPACE" | sed 's|^/var/jenkins_home|/opt/jenkins_home|')
          docker run --rm \
            -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0="*" \
            -e BIGTOP_APACHE_MIRROR="http://192.168.100.103:8081/repository/apache-archive" \
            -e BIGTOP_APACHE_ARCHIVE="http://192.168.100.103:8081/repository/apache-archive" \
            -v "$WS_HOST":/bigtop -w /bigtop \
            bigtop360-rpm-builder:el8 /bin/bash -lc \
            "gradle --no-daemon -PparentDir=${PARENT_DIR} -PpkgSuffix -Dbuildwithdeps=${WITH_DEPS} ${COMPONENT}-rpm"
        '''
      }
    }

    stage('Stage to mirror') {
      steps {
        sh '''
          set -uo pipefail
          mkdir -p "${DROP_DIR}"
          n=$(find output -name '*.rpm' -not -name '*.src.rpm' -not -name '*debug*' 2>/dev/null | wc -l || true)
          if [ "${n:-0}" -gt 0 ]; then
            find output -name '*.rpm' -not -name '*.src.rpm' -not -name '*debug*' -print0 2>/dev/null | xargs -0 -r -I{} cp -f {} "${DROP_DIR}"/ || true
            echo "已投放 $n 个 rpm 到 ${DROP_DIR}"
          else
            echo "没有可投放的 rpm（output 为空）"
          fi
          ls -l "${DROP_DIR}" | tail -5
        '''
      }
    }

    stage('Archive') {
      steps {
        archiveArtifacts artifacts: 'output/**/*.rpm', excludes: '**/*debuginfo*,**/*debugsource*,**/*.src.rpm', allowEmptyArchive: false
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

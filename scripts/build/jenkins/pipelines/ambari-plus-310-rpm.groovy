// Ambari Plus 3.1.0 rpm 构建（含 BIGTOP/3.6.0 stack）
// 镜像：ambari310-rpm-builder:el8（Rocky 8 + JDK17/8 + Maven 3.9.9 + Node 22 + python3.9/3.11）
// 源码：itongxiaojun/ambari 的 ambari-plus-3.1.0-bigtop-3.6.0 分支

pipeline {
  agent any

  options {
    timestamps()
    buildDiscarder(logRotator(numToKeepStr: '20'))
    timeout(time: 3, unit: 'HOURS')
  }

  parameters {
    string(name: 'GIT_BRANCH', defaultValue: 'ambari-plus-3.1.0-bigtop-3.6.0', description: 'ambari fork 分支')
    string(name: 'STACK_VERSION', defaultValue: '3.6.0', description: '校验 stack 目录 BIGTOP/<version> 存在')
  }

  stages {
    stage('Checkout') {
      steps {
        checkout([$class: 'GitSCM',
          branches: [[name: params.GIT_BRANCH]],
          userRemoteConfigs: [[url: 'https://github.com/itongxiaojun/ambari.git']]])
        sh '''
          set -e
          test -f "ambari-server/src/main/resources/stacks/BIGTOP/${STACK_VERSION}/metainfo.xml" \
            || { echo "缺少 stacks/BIGTOP/${STACK_VERSION}"; exit 1; }
          echo "stack 文件数: $(find ambari-server/src/main/resources/stacks/BIGTOP/${STACK_VERSION} -type f | wc -l)"
          git log --oneline -1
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
            -v "$WS_HOST":/workspace/ambari \
            -v "/opt/jenkins_home/.m2":/root/.m2 \
            -w /workspace/ambari \
            ambari310-rpm-builder:el8 /bin/bash -lc \
            "git config --global --add safe.directory /workspace/ambari;
             mvn -B clean install package rpm:rpm -pl '!contrib/views/ambari-views-package' \\
               -DskipTests -Drat.skip=true -Dcheckstyle.skip=true -Dspotbugs.skip=true \\
               -Dmaven.javadoc.skip=true -Dmaven.wagon.http.retryHandler.count=6 -Dmaven.wagon.rto=120000"
        '''
      }
    }

    stage('Archive') {
      steps {
        archiveArtifacts artifacts: '**/target/rpm/**/*.rpm', excludes: '**/*.src.rpm', allowEmptyArchive: false
      }
    }
  }
}

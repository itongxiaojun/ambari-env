// Ambari Metrics 3.1.0 rpm 构建（ambari-metrics 模块）
// 等价命令：mvn -Pmetrics-rpm -pl ambari-metrics -Dbuild.os_arch=x86_64 \
//                -Dmetrics.package.version=3.1.0.0 package

pipeline {
  agent any

  options {
    timestamps()
    buildDiscarder(logRotator(numToKeepStr: '20'))
    timeout(time: 1, unit: 'HOURS')
  }

  parameters {
    string(name: 'GIT_BRANCH', defaultValue: 'ambari-plus-3.1.0-bigtop-3.6.0', description: 'ambari fork 分支')
    string(name: 'BUILD_ARCH', defaultValue: 'x86_64', description: 'build.os_arch')
    string(name: 'METRICS_VERSION', defaultValue: '3.1.0.0', description: 'metrics.package.version')
  }

  stages {
    stage('Checkout') {
      steps {
        checkout([$class: 'GitSCM',
          branches: [[name: params.GIT_BRANCH]],
          userRemoteConfigs: [[url: 'https://github.com/itongxiaojun/ambari.git']]])
      }
    }

    stage('Build metrics rpm') {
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
             mvn -B -Pmetrics-rpm -pl ambari-metrics \\
               -Dbuild.os_arch=${BUILD_ARCH} -Dmetrics.package.version=${METRICS_VERSION} \\
               -DskipTests -Drat.skip=true -Dcheckstyle.skip=true -Dspotbugs.skip=true package"
        '''
      }
    }

    stage('Archive') {
      steps {
        archiveArtifacts artifacts: 'ambari-metrics/target/rpm/**/*.rpm', excludes: '**/*.src.rpm', allowEmptyArchive: false
      }
    }
  }
}

// Ambari 3.1.0 rpm 构建（含 BIGTOP/3.6.0 stack）
// 镜像：ambari310-rpm-builder:el8（Rocky 8 + JDK17/8 + Maven 3.9.9 + Node 22 + python3.9/3.11）
// 源码：itongxiaojun/ambari 的 ambari-3.1.0-bigtop-3.6.0 分支
//
// 2026-12-07 修复（#4 失败在 ambari-web）：构建容器没有外网直连，
// 而 ambari-web/classic 的 `yarn install`、ambari-web/latest 与 ambari-admin 的 `npm ci`、
// ambari-admin/admin-web 的 `npm install` + `bower install` 都要访问
// registry.yarnpkg.com / registry.npmjs.org / registry.bower.io / github.com，
// 直连的报错是 “Client network socket disconnected before secure TLS connection was established”。
// 现在统一走 CI 配置里的 docker_ci()：注入 LAN 代理（http_proxy/https_proxy/JAVA_TOOL_OPTIONS）、
// Maven settings（Nexus 优先 + Central 回退）、容器内 git 代理，并复用宿主的
// m2 / yarn / npm 缓存，重跑只补增量。

pipeline {
  agent any

  options {
    timestamps()
    buildDiscarder(logRotator(numToKeepStr: '20'))
    timeout(time: 3, unit: 'HOURS')
  }

  parameters {
    string(name: 'GIT_BRANCH', defaultValue: 'ambari-3.1.0-bigtop-3.6.0', description: 'ambari fork 分支')
    string(name: 'STACK_VERSION', defaultValue: '3.6.0', description: '校验 stack 目录 BIGTOP/<version> 存在')
    string(name: 'IMAGE', defaultValue: 'ambari310-rpm-builder:el8', description: '构建镜像')
    string(name: 'CI_CONFIG', defaultValue: '/opt/ci-cache/ci-config', description: 'CI 构建配置目录（代理 / Maven / Ivy / 缓存入口）')
    string(name: 'CI_PROXY', defaultValue: 'http://192.168.100.107:7890', description: '构建容器访问外网用的 HTTP 代理（内网 Nexus 直连）')
    string(name: 'M2_CACHE', defaultValue: '/opt/jenkins_home/.m2/repository', description: '持久化 Maven 本地仓库（沿用已有缓存）')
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
          # docker_ci 提供：LAN 代理、Maven settings（Nexus 优先）、持久化 m2/yarn/npm 缓存、git 代理
          # Jenkins 的 sh 是 dash，必须用 `.` 而不是 `source`
          . "${CI_CONFIG}/docker-ci.sh"
          CI_M2_CACHE="${M2_CACHE}"
          docker_ci \
            -v "$WS_HOST":/workspace/ambari \
            -w /workspace/ambari \
            "$IMAGE" /bin/bash -lc "
              mvn -B clean install package rpm:rpm -pl '!contrib/views/ambari-views-package' \
                -DskipTests -Drat.skip=true -Dcheckstyle.skip=true -Dspotbugs.skip=true \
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

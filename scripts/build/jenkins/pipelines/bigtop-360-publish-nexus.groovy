// 把本地投放目录里的 rpm 统一发布到 Nexus（Nexus 作为编译包的唯一分发来源）
//
// 流程：工作区 clone ambari-env（拿发布脚本）→ createrepo → 上传 Nexus raw → 校验 repomd
// 说明：组件 Job 只把产物丢到 DROP_DIR（/opt/ci-cache/artifacts/bigtop360），由本 Job 统一发布。

pipeline {
  agent any

  options {
    timestamps()
    buildDiscarder(logRotator(numToKeepStr: '20'))
    timeout(time: 30, unit: 'MINUTES')
  }

  parameters {
    string(name: 'DROP_DIR', defaultValue: '/opt/ci-cache/artifacts/bigtop360', description: '本地投放目录（rpm）')
    string(name: 'NEXUS_URL', defaultValue: 'http://192.168.100.103:8081', description: 'Nexus 地址')
    string(name: 'NEXUS_RAW_REPO', defaultValue: 'raw', description: 'Nexus raw 仓库名')
    string(name: 'NEXUS_ROOT_PATH', defaultValue: 'ambari-env/3.1.0-bigtop-3.6.0/bigtop360', description: '仓库内路径')
    string(name: 'NEXUS_USER', defaultValue: 'admin', description: 'Nexus 用户')
  }

  stages {
    stage('Get publisher') {
      steps {
        checkout([$class: 'GitSCM',
          branches: [[name: 'master']],
          userRemoteConfigs: [[url: 'https://github.com/itongxiaojun/ambari-env.git']]])
        sh 'ls -l scripts/build/jenkins/publish-nexus-from-dir.sh'
      }
    }

    stage('Publish to Nexus') {
      steps {
        sh '''
          set -euo pipefail
          chmod +x scripts/build/jenkins/publish-nexus-from-dir.sh
          DROP_DIR="${DROP_DIR}" \
          NEXUS_URL="${NEXUS_URL}" \
          NEXUS_RAW_REPO="${NEXUS_RAW_REPO}" \
          NEXUS_ROOT_PATH="${NEXUS_ROOT_PATH}" \
          NEXUS_USER="${NEXUS_USER}" \
          NEXUS_PASS="admin123" \
          scripts/build/jenkins/publish-nexus-from-dir.sh
        '''
      }
    }
  }

  post {
    success {
      echo "已发布到 Nexus：${NEXUS_URL}/repository/${NEXUS_RAW_REPO}/${NEXUS_ROOT_PATH}/"
    }
  }
}

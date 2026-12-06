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
    string(name: 'IMAGE', defaultValue: 'bigtop360-rpm-builder:el8', description: '构建镜像（airflow 用 el8-py311：airflow 2.11 要求 Python>=3.8）')
    string(name: 'CI_CONFIG', defaultValue: '/opt/ci-cache/ci-config', description: 'CI 构建配置目录（Maven/Ivy/Gradle 仓库与 LAN 代理）')
    string(name: 'CI_PROXY', defaultValue: 'http://192.168.100.107:7890', description: '构建容器访问外网用的 HTTP 代理（内网 Nexus 直连）')
    booleanParam(name: 'PUBLISH_NEXUS', defaultValue: true, description: '构建后触发 Nexus 发布')
  }

  stages {
    stage('Source from cache') {
      steps {
        sh '''
          set -euo pipefail
          WS_HOST=$(echo "$WORKSPACE" | sed 's|^/var/jenkins_home|/opt/jenkins_home|')
          IMAGE="${IMAGE:-bigtop360-rpm-builder:el8}"
          . "${CI_CONFIG:-/opt/ci-cache/ci-config}/docker-ci.sh"
          [ -d "${SOURCE_CACHE}/.git" ] || {
            echo "缺少源码缓存 ${SOURCE_CACHE}，请先运行 Job: Bigtop-3.6.0-sync-source"
            exit 1
          }
          echo "== 清理旧工作区（容器内 root 执行）"
          docker run --rm -v "$WS_HOST":/bigtop "${IMAGE:-bigtop360-rpm-builder:el8}" \
            /bin/bash -lc 'find /bigtop -mindepth 1 -maxdepth 1 -exec rm -rf {} +'
          echo "== 从缓存拷贝源码（不访问 GitHub）"
          tar -C "${SOURCE_CACHE}" -cf - . | tar -C "$WORKSPACE" -xf -
          git -C "$WORKSPACE" log --oneline -1
        '''
      }
    }


    stage('CI patches') {
      steps {
        sh '''
          set -euo pipefail
          CI_CONFIG="${CI_CONFIG:-/opt/ci-cache/ci-config}"
          patches_dir="${CI_CONFIG}/patches"
          [ -d "$patches_dir" ] || { echo "== 没有 CI 补丁目录，跳过"; exit 0; }
          applied=0
          for p in "$patches_dir"/*.patch; do
            [ -e "$p" ] || continue
            if git -C "$WORKSPACE" apply --check "$p" 2>/dev/null; then
              git -C "$WORKSPACE" apply --verbose "$p"
              echo "== 已应用补丁 $(basename "$p")"
              applied=$((applied + 1))
            elif git -C "$WORKSPACE" apply --check --reverse "$p" 2>/dev/null; then
              echo "== 补丁 $(basename "$p") 已在工作区，跳过"
            else
              echo "!! 补丁 $(basename "$p") 无法应用" >&2
              exit 1
            fi
          done
          echo "== 本次新应用补丁 $applied 个"
        '''
      }
    }

    stage('Build components') {
      steps {
        sh '''
          set -uo pipefail
          WS_HOST=$(echo "$WORKSPACE" | sed 's|^/var/jenkins_home|/opt/jenkins_home|')
          IMAGE="${IMAGE:-bigtop360-rpm-builder:el8}"
          . "${CI_CONFIG:-/opt/ci-cache/ci-config}/docker-ci.sh"
          mkdir -p rpm-out
          ok=""; fail=""
          for c in ${COMPONENTS}; do
            echo "==================== $c ===================="
            if docker_ci \
                 -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0="*" \
                 -e BIGTOP_APACHE_MIRROR="http://192.168.100.103:8081/repository/apache-archive" \
            -e BIGTOP_APACHE_ARCHIVE="http://192.168.100.103:8081/repository/apache-archive" \
            -e IVY_MIRROR_PROP="http://192.168.100.103:8081/repository/maven-public" \
            -e ANT_ARGS="-Divysettings.xml=/ci-config/ivysettings.xml" \
            -v "$WS_HOST":/bigtop -w /bigtop \
                 "$IMAGE" /bin/bash -lc \
                 "mkdir -p /root/.m2/repository && cp -a /ci-config/m2-seed/. /root/.m2/repository/ 2>/dev/null || true; gradle --no-daemon -PparentDir=${PARENT_DIR} -PpkgSuffix -Dbuildwithdeps=${WITH_DEPS} ${c}-rpm"; then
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

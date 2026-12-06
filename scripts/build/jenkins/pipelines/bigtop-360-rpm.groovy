// Bigtop 3.6.0 任意组件的 rpm 构建（安装前缀 /usr/bigtop）
// 镜像：bigtop360-rpm-builder:el8（Rocky 8 + JDK8 + Gradle 5.6.4 + Maven 3.9.9 + Boost 1.83 + R）
// 源码：itongxiaojun/bigtop 的 bigtop-3.6.0 分支
// 说明：COMPONENT 下拉选择，临时验证用；正式构建请用 Bigtop-3.6.0-<component> 单组件 Job
//
// 构建顺序（与 bigtop.bom 的 dependencies 一致，以 spark 为例）：
//   bigtop-utils → bigtop-groovy / bigtop-jsvc → zookeeper → hadoop → spark
//
//   - 先“确保依赖已编译”：DROP_DIR 里已有同前缀（PARENT_DIR）rpm 的依赖直接跳过；
//   - 缺失、或 rpm 落盘前缀与 PARENT_DIR 不一致的依赖才补编；
//   - 目标组件用 -Dbuildwithdeps=false 编，避免 Gradle 把整条依赖链再编一遍；
//   - FORCE_DEPS=true 时依赖也强制重编。

pipeline {
  agent any

  options {
    timestamps()
    buildDiscarder(logRotator(numToKeepStr: '30'))
    timeout(time: 8, unit: 'HOURS')
  }

  parameters {
    choice(
      name: 'COMPONENT',
      choices: ['hadoop', 'hive', 'hbase', 'phoenix', 'tez', 'spark', 'ranger', 'solr',
                'flink', 'alluxio', 'zeppelin', 'livy', 'airflow', 'zookeeper', 'kafka',
                'bigtop-utils', 'bigtop-select', 'bigtop-groovy', 'bigtop-jsvc'],
      description: 'Bigtop 3.6.0 组件（19 个）'
    )
    string(name: 'PARENT_DIR', defaultValue: '/usr/bigtop', description: '安装前缀（/usr/bigtop → /usr/bigtop/3.6.0/...），须与已编译依赖一致')
    booleanParam(name: 'WITH_DEPS', defaultValue: true, description: '先确保依赖组件已编译（DROP_DIR 已有同前缀 rpm 则跳过）')
    booleanParam(name: 'FORCE_DEPS', defaultValue: false, description: '依赖组件即使已编译也强制重编')
    string(name: 'SOURCE_CACHE', defaultValue: '/opt/ci-cache/src/bigtop', description: '源码缓存目录（由 Bigtop-3.6.0-sync-source 维护）')
    string(name: 'DROP_DIR', defaultValue: '/opt/ci-cache/artifacts/bigtop360', description: '产物投放目录（Nexus 发布来源；同时作为“依赖已编译”的判据）')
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
          SOURCE_CACHE="${SOURCE_CACHE:-/opt/ci-cache/src/bigtop}"
          WS_HOST=$(echo "$WORKSPACE" | sed 's|^/var/jenkins_home|/opt/jenkins_home|')
          IMAGE="${IMAGE:-bigtop360-rpm-builder:el8}"
          . "${CI_CONFIG:-/opt/ci-cache/ci-config}/docker-ci.sh"
          [ -d "${SOURCE_CACHE}/.git" ] || {
            echo "缺少源码缓存 ${SOURCE_CACHE}，请先运行 Job: Bigtop-3.6.0-sync-source"
            exit 1
          }
          echo "== 清理旧工作区（容器内 root 执行，避免 root 属主文件删不掉）"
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

    stage('Ensure dependencies') {
      when { expression { params.WITH_DEPS } }
      steps {
        sh '''
          set -euo pipefail
          COMPONENT="${COMPONENT}"
          PARENT_DIR="${PARENT_DIR:-/usr/bigtop}"
          DROP_DIR="${DROP_DIR:-/opt/ci-cache/artifacts/bigtop360}"
          IMAGE="bigtop360-rpm-builder:el8"
          MIRROR="http://192.168.100.103:8081/repository/apache-archive"
          WS_HOST=$(echo "$WORKSPACE" | sed 's|^/var/jenkins_home|/opt/jenkins_home|')
          IMAGE="${IMAGE:-bigtop360-rpm-builder:el8}"
          . "${CI_CONFIG:-/opt/ci-cache/ci-config}/docker-ci.sh"

          # 依赖关系来自 bigtop.bom 的 dependencies（X:[Y] 表示 X 先于 Y 编译），这里展开成传递闭包
          deps_of() {
            case "$1" in
              bigtop-utils|bigtop-groovy|bigtop-jsvc|bigtop-select|airflow) echo "" ;;
              zookeeper|flink)      echo "bigtop-utils" ;;
              kafka)                echo "bigtop-utils zookeeper" ;;
              hadoop)               echo "bigtop-utils bigtop-groovy bigtop-jsvc zookeeper" ;;
              hbase|tez|ranger|solr|alluxio) echo "bigtop-utils zookeeper hadoop" ;;
              hive|phoenix)         echo "bigtop-utils zookeeper hadoop hbase" ;;
              spark)                echo "bigtop-utils bigtop-groovy bigtop-jsvc zookeeper hadoop" ;;
              livy)                 echo "bigtop-utils zookeeper hadoop spark" ;;
              zeppelin)             echo "bigtop-utils zookeeper hadoop hbase hive spark" ;;
              *)                    echo "" ;;
            esac
          }

          # 按 DROP_DIR 里已有的 rpm 判断依赖是否已编译；一次容器内全部探完，避免多次 docker run。
          #   OK        : 已编译，且（前缀相关组件）rpm 落盘路径与 PARENT_DIR 一致
          #   MISMATCH  : 有 rpm，但是 /usr/hdp 或 /usr/bigtop 另一种前缀编的，需要按当前 PARENT_DIR 重编
          #   MISSING   : 没有 rpm
          probe_deps() {
            docker_ci -v "${DROP_DIR}":/drop:ro \
              -e "PARENT_DIR=${PARENT_DIR}" -e "DEPS=$1" \
              "$IMAGE" /bin/bash -c '
                for c in $DEPS; do
                  case "$c" in
                    bigtop-utils|bigtop-groovy|bigtop-jsvc) indep=1 ;;
                    *) indep=0 ;;
                  esac
                  f=""
                  for g in /drop/${c}_3_6_0-[0-9]*.rpm /drop/${c}-[0-9]*.rpm; do
                    if [ -e "$g" ] && [ -f "$g" ]; then f="$g"; break; fi
                  done
                  if [ -z "$f" ]; then echo "MISSING $c"; continue; fi
                  if [ "$indep" = "1" ]; then echo "OK $c"; continue; fi
                  if rpm -qpl "$f" 2>/dev/null | grep -q -- "^${PARENT_DIR}/3.6.0/"; then
                    echo "OK $c"
                  elif rpm -qpl "$f" 2>/dev/null | grep -qE -- "^/usr/(hdp|bigtop)/3[.]6[.]0/"; then
                    echo "MISMATCH $c"
                  else
                    echo "OK $c"
                  fi
                done
              '
          }

          build_one() {
            local c="$1" n
            echo "== 依赖 $c 需要编译（parentDir=${PARENT_DIR}）"
            docker_ci \
              -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0="*" \
              -e BIGTOP_APACHE_MIRROR="$MIRROR" -e BIGTOP_APACHE_ARCHIVE="$MIRROR" \
              -e IVY_MIRROR_PROP="http://192.168.100.103:8081/repository/maven-public" \
              -e ANT_ARGS="-Divysettings.xml=/ci-config/ivysettings.xml" \
              -v "$WS_HOST":/bigtop -w /bigtop \
              "$IMAGE" /bin/bash -lc \
              "mkdir -p /root/.m2/repository && cp -a /ci-config/m2-seed/. /root/.m2/repository/ 2>/dev/null || true; gradle --no-daemon -PparentDir=${PARENT_DIR} -PpkgSuffix -Dbuildwithdeps=false ${c}-rpm"
            mkdir -p "$DROP_DIR"
            n=$(find "output/$c" -name '*.rpm' -not -name '*.src.rpm' -not -name '*debug*' 2>/dev/null | wc -l || true)
            find "output/$c" -name '*.rpm' -not -name '*.src.rpm' -not -name '*debug*' -print0 2>/dev/null \
              | xargs -0 -r -I{} cp -f {} "$DROP_DIR"/ || true
            echo "== 依赖 $c 产出 ${n:-0} 个 rpm，已投放 $DROP_DIR"
            # 及时清掉 build 目录，避免多个重组件叠加把磁盘吃满
            rm -rf "build/$c"
          }

          if [ "${WITH_DEPS:-true}" != "true" ]; then
            echo "== WITH_DEPS=false，不做依赖预编译"
            exit 0
          fi

          deps=$(deps_of "$COMPONENT")
          if [ -z "$deps" ]; then
            echo "== $COMPONENT 无依赖组件，跳过依赖编译"
            exit 0
          fi

          echo "== $COMPONENT 的依赖链：$deps"
          mkdir -p "$DROP_DIR"
          verdicts=$(probe_deps "$deps")
          echo "$verdicts" | sed 's/^/  /'

          for d in $deps; do
            status=$(echo "$verdicts" | awk -v c="$d" '$2 == c { print $1; exit }')
            if [ "$status" = "OK" ] && [ "${FORCE_DEPS:-false}" != "true" ]; then
              echo "== 依赖 $d 已编译（$DROP_DIR，前缀 $PARENT_DIR），跳过"
              continue
            fi
            build_one "$d"
          done
          echo "== 依赖检查完成，开始编译 $COMPONENT"
        '''
      }
    }

    stage('Build rpm') {
      steps {
        sh '''
          set -euo pipefail
          PARENT_DIR="${PARENT_DIR:-/usr/bigtop}"
          WS_HOST=$(echo "$WORKSPACE" | sed 's|^/var/jenkins_home|/opt/jenkins_home|')
          IMAGE="${IMAGE:-bigtop360-rpm-builder:el8}"
          . "${CI_CONFIG:-/opt/ci-cache/ci-config}/docker-ci.sh"
          docker_ci \
            -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0="*" \
            -e BIGTOP_APACHE_MIRROR="http://192.168.100.103:8081/repository/apache-archive" \
            -e BIGTOP_APACHE_ARCHIVE="http://192.168.100.103:8081/repository/apache-archive" \
            -e IVY_MIRROR_PROP="http://192.168.100.103:8081/repository/maven-public" \
            -e ANT_ARGS="-Divysettings.xml=/ci-config/ivysettings.xml" \
            -v "$WS_HOST":/bigtop -w /bigtop \
            bigtop360-rpm-builder:el8 /bin/bash -lc \
            "mkdir -p /root/.m2/repository && cp -a /ci-config/m2-seed/. /root/.m2/repository/ 2>/dev/null || true; gradle --no-daemon -PparentDir=${PARENT_DIR} -PpkgSuffix -Dbuildwithdeps=false ${COMPONENT}-rpm"
        '''
      }
    }

    stage('Stage to mirror') {
      steps {
        sh '''
          set -uo pipefail
          DROP_DIR="${DROP_DIR:-/opt/ci-cache/artifacts/bigtop360}"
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

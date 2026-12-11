// Bigtop 3.3.0 组件：ranger 的 rpm 构建（安装前缀 /usr/bigtop）
// 镜像：bigtop360-rpm-builder:el8（Rocky 8 + JDK8 + Gradle 5.6.4 + Maven 3.9.9；
//       3.3.0 的 build.gradle 与 3.6.0 同为 Gradle 5.6.4，仅 ranger 版本不同：2.4.0 vs 2.8.0）
// 源码：Bigtop rel/3.3.0 的浅克隆缓存 /opt/ci-cache/src/bigtop330（不访问 GitHub）
// 说明：本作业对应 Bigtop-3.6.0-ranger，版本换成 3.3.0（rpm 名 ranger_3_3_0-*，落盘 /usr/bigtop/3.3.0/）
//       3.3.0 的 build.gradle 需要 org.nosphere.apache.rat:0.2.0 插件，构建镜像内置插件仓库只有 0.6.0，
//       需 CI 的 zz-ci-gradle-mirror.gradle 把 https://plugins.gradle.org/m2 作为最后的插件仓库回退。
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
    string(name: 'PARENT_DIR', defaultValue: '/usr/bigtop', description: '安装前缀（/usr/bigtop → /usr/bigtop/3.3.0/...），须与已编译依赖一致')
    booleanParam(name: 'WITH_DEPS', defaultValue: true, description: '先确保依赖组件已编译（DROP_DIR 已有同前缀 rpm 则跳过）')
    booleanParam(name: 'FORCE_DEPS', defaultValue: false, description: '依赖组件即使已编译也强制重编')
    string(name: 'SOURCE_CACHE', defaultValue: '/opt/ci-cache/src/bigtop330', description: '3.3.0 源码缓存目录（rel/3.3.0 浅克隆，不访问 GitHub）')
    string(name: 'DROP_DIR', defaultValue: '/opt/ci-cache/artifacts/bigtop330', description: '产物投放目录（同时作为“依赖已编译”的判据）')
    string(name: 'IMAGE', defaultValue: 'bigtop360-rpm-builder:el8', description: '构建镜像（与 3.6.0 共用：JDK8 + Gradle 5.6.4 + Maven）')
    string(name: 'CI_CONFIG', defaultValue: '/opt/ci-cache/ci-config', description: 'CI 构建配置目录（Maven/Ivy/Gradle 仓库与 LAN 代理；由 scripts/build/jenkins/deploy-ci-config.sh 部署）')
    string(name: 'CI_PROXY', defaultValue: 'http://192.168.100.107:7890', description: '构建容器访问外网用的 HTTP 代理（内网 Nexus 直连，不走代理）')
  }

  stages {
    stage('Source from cache') {
      steps {
        sh '''
          set -euo pipefail
          SOURCE_CACHE="${SOURCE_CACHE:-/opt/ci-cache/src/bigtop330}"
          WS_HOST=$(echo "$WORKSPACE" | sed 's|^/var/jenkins_home|/opt/jenkins_home|')
          [ -d "${SOURCE_CACHE}/.git" ] || {
            echo "缺少 3.3.0 源码缓存 ${SOURCE_CACHE}（应为 rel/3.3.0 的浅克隆）"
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

    stage('Select Bigtop 3.3.0 Ranger components') {
      steps {
        sh '''
          set -euo pipefail
          spec="$WORKSPACE/bigtop-packages/src/rpm/ranger/SPECS/ranger.spec"
          build="$WORKSPACE/bigtop-packages/src/common/ranger/do-component-build"

          # 保留 Ranger 服务和 3.3.0 BOM 里的 HDFS、YARN、Hive、HBase、Kafka、Solr 集成。
          keep="admin usersync kms tagsync hdfs-plugin yarn-plugin hive-plugin hbase-plugin kafka-plugin solr-plugin"
          awk -v keep="$keep" '
            BEGIN {
              count = split(keep, names, " ")
              for (i = 1; i <= count; i++) selected[names[i]] = 1
            }
            /^%(package|description|files)( |$)/ { skip = ($2 != "" && !($2 in selected)) }
            /^%(prep|build|clean|install|changelog|pre|post|preun|postun)( |$)/ { skip = 0 }
            /^for comp in / { print "for comp in " keep; next }
            !skip { print }
          ' "$spec" > "$spec.new"
          mv "$spec.new" "$spec"

          # Ranger 2.4.0 的 hdfs-agent.xml 未包含 Jackson 1.x。把同次构建的
          # Admin 发行包中的依赖放入 HDFS 插件自己的类加载目录。
          # Gradle 也用 BOM 中的 release 查找生成的 source RPM。
          sed -i "/^    'ranger' {/,/^    }/s/release = 1 }/release = 2 }/" "$WORKSPACE/bigtop.bom"
          grep -Fq "base = '2.4.0'; pkg = base; release = 2" "$WORKSPACE/bigtop.bom"
          cat > "$spec.hdfs-libs" <<'HDFS_LIBS'
admin_lib="$RPM_BUILD_ROOT/%{usr_lib_ranger}-admin/ews/webapp/WEB-INF/lib"
for plugin_lib in \
    "$RPM_BUILD_ROOT/%{usr_lib_ranger}-hdfs-plugin/lib/ranger-hdfs-plugin-impl" \
    "$RPM_BUILD_ROOT/%{usr_lib_hadoop}/lib/ranger-hdfs-plugin-impl"; do
  test -d "$plugin_lib"
  for artifact in core-asl jaxrs mapper-asl xc; do
    install -m 0644 "$admin_lib/jackson-$artifact-1.9.13.jar" "$plugin_lib/"
  done
done

HDFS_LIBS
          sed -i '/^%__install -d -m 0755 .*%{initd_dir}/e cat "'"$spec.hdfs-libs"'"' "$spec"
          rm "$spec.hdfs-libs"
          grep -Fq 'install -m 0644 "$admin_lib/jackson-' "$spec"

          # do-component-build 在 RPM 解包后执行，此时可同步裁剪 reactor 和 distro。
          {
            head -n 1 "$build"
            cat <<'TRIM'
set -e
unused='knox|storm|atlas|sqoop|kylin|elasticsearch|presto|trino|ozone|schema-registry|nifi|nifi-registry|kudu|nestedstructure'
sed -Ei "/<module>((knox|storm)-agent|plugin-($unused)|ranger-($unused)-plugin-shim|ranger-examples)<[/]module>/d" pom.xml
sed -Ei "/<descriptor>.*[/]((knox|storm)-agent|plugin-($unused)|sample-client)[.]xml<[/]descriptor>/d" distro/pom.xml
awk -v unused="$unused" '
  /<dependency>/ { in_dependency = 1; block = ""; omit = 0 }
  in_dependency {
    block = block $0 ORS
    if ($0 ~ ("<artifactId>ranger-(" unused ")-plugin(-shim)?<[/]artifactId>")) omit = 1
    if (/<[/]dependency>/) {
      if (!omit) printf "%s", block
      in_dependency = 0
    }
    next
  }
  { print }
' distro/pom.xml > distro/pom.xml.new
mv distro/pom.xml.new distro/pom.xml
TRIM
            tail -n +2 "$build"
          } > "$build.new"
          mv "$build.new" "$build"
        '''
      }
    }

    stage('Ensure dependencies') {
      when { expression { params.WITH_DEPS } }
      steps {
        sh '''
          set -euo pipefail
          COMPONENT="ranger"
          PARENT_DIR="${PARENT_DIR:-/usr/bigtop}"
          DROP_DIR="${DROP_DIR:-/opt/ci-cache/artifacts/bigtop330}"
          IMAGE="${IMAGE:-bigtop360-rpm-builder:el8}"
          MIRROR="http://192.168.100.103:8081/repository/apache-archive"
          WS_HOST=$(echo "$WORKSPACE" | sed 's|^/var/jenkins_home|/opt/jenkins_home|')
          # 统一注入外网出口（LAN 代理）+ Maven/Ivy/Gradle 仓库配置；见 docker-ci.sh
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
                  for g in /drop/${c}_3_3_0-[0-9]*.rpm /drop/${c}-[0-9]*.rpm; do
                    if [ -e "$g" ] && [ -f "$g" ]; then f="$g"; break; fi
                  done
                  if [ -z "$f" ]; then echo "MISSING $c"; continue; fi
                  if [ "$indep" = "1" ]; then echo "OK $c"; continue; fi
                  if rpm -qpl "$f" 2>/dev/null | grep -q -- "^${PARENT_DIR}/3.3.0/"; then
                    echo "OK $c"
                  elif rpm -qpl "$f" 2>/dev/null | grep -qE -- "^/usr/(hdp|bigtop)/3[.]3[.]0/"; then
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
              "mkdir -p /bigtop/dl /root/.m2/repository && cp -a /ci-config/m2-seed/. /root/.m2/repository/ 2>/dev/null || true; cp -a /ci-config/dl-seed/. /bigtop/dl/ 2>/dev/null || true; gradle --no-daemon -PparentDir=${PARENT_DIR} -PpkgSuffix -Dbuildwithdeps=false ${c}-rpm"
            mkdir -p "$DROP_DIR"
            n=$(find "output/$c" -name '*.rpm' -not -name '*.src.rpm' -not -name '*debug*' 2>/dev/null | wc -l || true)
            find "output/$c" -name '*.rpm' -not -name '*.src.rpm' -not -name '*debug*' -print0 2>/dev/null \
              | xargs -0 -r -I{} cp -f {} "$DROP_DIR"/ || true
            echo "== 依赖 $c 产出 ${n:-0} 个 rpm，已投放 $DROP_DIR"
            # 及时清掉 build 目录，避免多个重组件叠加把磁盘吃满。
            # build/ 由构建容器以 root 写入，Jenkins 的 sh 用户删不掉（rm: Permission denied，
            # set -e 会把整个 stage 判失败），必须回到同一个容器里用 root 删。
            docker run --rm -v "$WS_HOST":/bigtop "$IMAGE" \
              /bin/bash -lc "rm -rf /bigtop/build/$c" || true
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

    stage('Build ranger rpm') {
      steps {
        sh '''
          set -euo pipefail
          PARENT_DIR="${PARENT_DIR:-/usr/bigtop}"
          IMAGE="${IMAGE:-bigtop360-rpm-builder:el8}"
          WS_HOST=$(echo "$WORKSPACE" | sed 's|^/var/jenkins_home|/opt/jenkins_home|')
          . "${CI_CONFIG:-/opt/ci-cache/ci-config}/docker-ci.sh"
          docker_ci \
            -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0="*" \
            -e BIGTOP_APACHE_MIRROR="http://192.168.100.103:8081/repository/apache-archive" \
            -e BIGTOP_APACHE_ARCHIVE="http://192.168.100.103:8081/repository/apache-archive" \
            -e IVY_MIRROR_PROP="http://192.168.100.103:8081/repository/maven-public" \
            -e ANT_ARGS="-Divysettings.xml=/ci-config/ivysettings.xml" \
            -v "$WS_HOST":/bigtop -w /bigtop \
            "$IMAGE" /bin/bash -lc \
            "mkdir -p /bigtop/dl /root/.m2/repository && cp -a /ci-config/m2-seed/. /root/.m2/repository/ 2>/dev/null || true; cp -a /ci-config/dl-seed/. /bigtop/dl/ 2>/dev/null || true; gradle --no-daemon -PparentDir=${PARENT_DIR} -PpkgSuffix -Dbuildwithdeps=false ranger-rpm"
        '''
      }
    }

    stage('Verify HDFS plugin RPM') {
      steps {
        sh '''
          set -euo pipefail
          IMAGE="${IMAGE:-bigtop360-rpm-builder:el8}"
          WS_HOST=$(echo "$WORKSPACE" | sed 's|^/var/jenkins_home|/opt/jenkins_home|')
          docker run --rm -v "$WS_HOST/output/ranger:/rpms:ro" --entrypoint /bin/bash "$IMAGE" -ec '
            set -- /rpms/x86_64/ranger_3_3_0-hdfs-plugin-2.4.0-2*.rpm
            test "$#" -eq 1
            rpm -K --nosignature "$1"
            files=$(rpm -qpl "$1")
            for component in hadoop ranger-hdfs-plugin; do
              for artifact in core-asl jaxrs mapper-asl xc; do
                grep -F "/usr/lib/$component/lib/ranger-hdfs-plugin-impl/jackson-$artifact-1.9.13.jar" <<< "$files"
              done
            done
          '
        '''
      }
    }

    stage('Stage to mirror') {
      steps {
        sh '''
          set -uo pipefail
          DROP_DIR="${DROP_DIR:-/opt/ci-cache/artifacts/bigtop330}"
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
      echo "ranger_3_3_0 rpm 已投放 ${params.DROP_DIR}（3.3.0 线暂无 publish Job，按需手工发布到 Nexus/本地仓）"
    }
  }
}

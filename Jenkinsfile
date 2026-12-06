#!/usr/bin/env groovy
/*
 * Licensed to the Apache Software Foundation (ASF) under one or more
 * contributor license agreements. See the NOTICE file distributed with
 * this work for additional information regarding copyright ownership.
 * The ASF licenses this file to You under the Apache License, Version 2.0
 * (the "License"); you may not use this file except in compliance with
 * the License. You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

/*
 * ambari-env 编译工作流 —— Apache Ambari 3.1.0（Ambari Plus 3.1.0）+ Apache Bigtop 3.6.0
 *
 * 本流水线不重新实现编译逻辑，只做“编排”：每个 Jenkins stage 对应
 * scripts/build/host/build-all.sh 的一个阶段（该脚本是这条链路的唯一入口）。
 *
 *   阶段依赖链：
 *
 *     images ──► sources ──┬─► ambari ──► metrics ──┐
 *                          ├─► bigtop ──────────────┤
 *                          │                        ▼
 *                          └──────────────────►  repo ──► publish ──► verify
 *
 *   - images   构建 ambari310-rpm-builder:el8 / bigtop360-rpm-builder:el8
 *   - sources  同步 itongxiaojun/ambari（Plus 分支）与 itongxiaojun/bigtop（bigtop-3.6.0）
 *   - ambari   mvn clean install package rpm:rpm（排除 contrib/views/ambari-views-package）
 *   - metrics  mvn -Pmetrics-rpm -pl ambari-metrics 打包 ambari-metrics rpm
 *   - bigtop   gradle -PparentDir=/usr/bigtop -PpkgSuffix <component>-rpm
 *   - repo     createrepo_c 生成 repodata（repo/{ambari310,bigtop360}）
 *   - publish  上传 Nexus raw 仓库（需要 Jenkins 用户名/口令凭据）
 *   - verify   干净 el8 容器从 Nexus 仓库 dnf install 验证
 *
 *   ambari/metrics 与 bigtop 互不共享源码目录与工具链镜像，可并行；
 *   metrics 依赖 ambari 的同一份源码与 target 目录，必须串行在 ambari 之后。
 *
 * 运行环境要求（见 jenkins/README.md）：
 *   - Jenkins agent 上有 bash/git/curl/docker CLI，且能访问 docker daemon；
 *   - WORK_ROOT 在 agent 与 docker daemon 侧是同一个路径（容器内跑 Jenkins 时必须）；
 *   - 磁盘可用 ≥ 25G，首次 ambari 编译约 20~30 分钟。
 *
 * 参数说明：
 *   PHASES=preflight 只做环境自检（不编译），用于验证流水线接线是否正常。
 */

def PHASE_ORDER = ['images', 'sources', 'ambari', 'metrics', 'bigtop', 'repo', 'publish', 'verify']

/** 解析 PHASES 参数（支持 all / 逗号分隔 / preflight 特殊值） */
def requestedPhases() {
  def raw = (params.PHASES ?: '').trim()
  if (raw == '' || raw.equalsIgnoreCase('all')) {
    return PHASE_ORDER as Set
  }
  def wanted = raw.tokenize(',').collect { it.trim() }.findAll { it }
  def allowed = PHASE_ORDER + ['preflight']
  def unknown = wanted.findAll { !allowed.contains(it) }
  if (!unknown.isEmpty()) {
    error("PHASES 含未知阶段 ${unknown.join(',')}；可用值：all / preflight / ${PHASE_ORDER.join(',')}")
  }
  return wanted as Set
}

/** 本次构建是否需要某个（些）阶段，只要其中一个命中即为 true */
def needs(String... phases) {
  def wanted = requestedPhases()
  return phases.any { wanted.contains(it) }
}

/** 定位 ambari-env 仓库：优先用 Pipeline-from-SCM 的检出，否则回退到 AMBARI_ENV_HOME */
def resolveRepoRoot() {
  def probe = 'scripts/build/host/build-all.sh'
  if (fileExists(probe)) {
    return env.WORKSPACE
  }
  if (fileExists("${params.AMBARI_ENV_HOME}/${probe}")) {
    return params.AMBARI_ENV_HOME
  }
  error("找不到 ambari-env 源码：workspace 无 ${probe}，$params.AMBARI_ENV_HOME 也不存在。" +
        '请检查 AMBARI_ENV_HOME 参数，或改用 Pipeline script from SCM。')
}

/** 执行 build-all.sh 的单个阶段，日志落盘并在失败时回显日志尾部 */
def runPhase(String phase) {
  withEnv(["AMBARI_ENV_PHASE=${phase}"]) {
    sh '''
      set -u
      mkdir -p logs
      log="logs/phase-${AMBARI_ENV_PHASE}.log"
      echo "====> phase ${AMBARI_ENV_PHASE} 开始，日志: ${log}"
      if "$AMBARI_ENV_HOME/scripts/build/host/build-all.sh" --only "${AMBARI_ENV_PHASE}" > "$log" 2>&1
      then
        tail -n 60 "$log"
        echo "<==== phase ${AMBARI_ENV_PHASE} 完成"
      else
        rc=$?
        echo "---- ${AMBARI_ENV_PHASE} 失败，日志尾部 ----"
        tail -n 200 "$log"
        echo "<==== phase ${AMBARI_ENV_PHASE} 失败 rc=$rc"
        exit $rc
      fi
    '''
  }
}

pipeline {
  agent any

  options {
    timestamps()
    timeout(time: 12, unit: 'HOURS')
    buildDiscarder(logRotator(numToKeepStr: '30', artifactNumToKeepStr: '10'))
    disableConcurrentBuilds()
    skipDefaultCheckout(true)
  }

  parameters {
    string(name: 'PHASES', defaultValue: 'images,sources,ambari,metrics,bigtop,repo,publish,verify', description: '要执行的阶段（逗号分隔）；all=全流程，preflight=只做环境自检')
    string(name: 'AMBARI_ENV_HOME', defaultValue: '/opt/ci-cache/ambari-env', description: 'ambari-env 仓库目录（未使用 Pipeline-from-SCM 时生效；容器内须与宿主同路径）')
    string(name: 'WORK_ROOT', defaultValue: '/opt/ci-cache/ambari-env-build', description: '源码/产物/日志工作目录（须在 agent 与 docker daemon 侧同路径可见）')
    booleanParam(name: 'FORCE', defaultValue: false, description: '强制重建构建镜像并重新编包（等价 FORCE=1）')
    string(name: 'AMBARI_GIT_URL', defaultValue: 'https://github.com/itongxiaojun/ambari.git', description: 'Ambari 源码地址（团队 fork）')
    string(name: 'AMBARI_GIT_REF', defaultValue: 'ambari-plus-3.1.0-bigtop-3.6.0', description: 'Ambari 分支/标签（纯上游基线可用 trunk）')
    string(name: 'BIGTOP_GIT_URL', defaultValue: 'https://github.com/itongxiaojun/bigtop.git', description: 'Bigtop 源码地址（团队 fork）')
    string(name: 'BIGTOP_GIT_REF', defaultValue: 'bigtop-3.6.0', description: 'Bigtop 分支/标签')
    string(name: 'BIGTOP_COMPONENTS', defaultValue: 'bigtop-utils bigtop-select zookeeper', description: 'Bigtop 组件清单（空格分隔）；hadoop/hive 等重组件请单独排期')
    string(name: 'BIGTOP_PARENT_DIR', defaultValue: '/usr/bigtop', description: 'Bigtop 安装前缀（-PparentDir），最终落盘 ${parentDir}/3.6.0/...')
    choice(name: 'AMBARI_METRICS_ARCH', choices: ['x86_64', 'aarch64'], description: 'ambari-metrics rpm 架构')
    booleanParam(name: 'PUBLISH_TO_NEXUS', defaultValue: true, description: '是否把仓库发布到 Nexus raw 仓库')
    string(name: 'NEXUS_URL', defaultValue: 'http://192.168.100.103:8081', description: 'Nexus 地址（从容器内访问请用宿主 IP，不要用 127.0.0.1）')
    string(name: 'NEXUS_CREDENTIALS_ID', defaultValue: 'nexus-ambari-env', description: 'Jenkins 用户名/口令凭据 ID（Nexus 账号）')
    string(name: 'NEXUS_ROOT_PATH', defaultValue: 'ambari-env/3.1.0-bigtop-3.6.0', description: 'Nexus raw 仓库下的发布路径')
    string(name: 'NEXUS_HOST_FOR_CLIENT', defaultValue: '192.168.100.103:8081', description: '验证阶段客户端使用的 Nexus host:port')
    booleanParam(name: 'VERIFY_INSTALL', defaultValue: true, description: '是否在干净 el8 容器里从仓库安装验证')
    string(name: 'VERIFY_IMAGE', defaultValue: 'rockylinux/rockylinux:8.10', description: '安装验证用的干净容器镜像')
  }

  environment {
    AMBARI_ENV_HOME      = "${params.AMBARI_ENV_HOME}"
    WORK_ROOT            = "${params.WORK_ROOT}"
    LOG_DIR              = "${params.WORK_ROOT}/logs"
    M2_DIR               = "${params.WORK_ROOT}/.m2"
    AMBARI_OUT           = "${params.WORK_ROOT}/out310"
    BIGTOP_OUT           = "${params.WORK_ROOT}/out360rpm"
    REPO_ROOT            = "${params.WORK_ROOT}/repo"

    AMBARI_GIT_URL       = "${params.AMBARI_GIT_URL}"
    AMBARI_GIT_REF       = "${params.AMBARI_GIT_REF}"
    BIGTOP_GIT_URL       = "${params.BIGTOP_GIT_URL}"
    BIGTOP_GIT_REF       = "${params.BIGTOP_GIT_REF}"
    BIGTOP_COMPONENTS    = "${params.BIGTOP_COMPONENTS}"
    BIGTOP_PARENT_DIR    = "${params.BIGTOP_PARENT_DIR}"

    AMBARI_METRICS_PROFILE = 'metrics-rpm'
    AMBARI_METRICS_ARCH  = "${params.AMBARI_METRICS_ARCH}"
    AMBARI_METRICS_VERSION = '3.1.0.0'

    CREATEREPO_IMAGE     = 'rockylinux/rockylinux:8.10'
    VERIFY_IMAGE         = "${params.VERIFY_IMAGE}"

    NEXUS_URL            = "${params.NEXUS_URL}"
    NEXUS_RAW_REPO       = 'raw'
    NEXUS_ROOT_PATH      = "${params.NEXUS_ROOT_PATH}"
    NEXUS_HOST_FOR_CLIENT = "${params.NEXUS_HOST_FOR_CLIENT}"

    FORCE                = "${params.FORCE ? '1' : '0'}"
    LANG                 = 'C.UTF-8'
  }

  stages {
    stage('S0 · 准备与预检') {
      steps {
        script {
          env.AMBARI_ENV_HOME = resolveRepoRoot()
        }
        sh '''
          set -eu
          echo "ambari-env  : $AMBARI_ENV_HOME"
          echo "WORK_ROOT   : $WORK_ROOT"
          echo "PHASES      : $PHASES"
          echo "FORCE       : $FORCE"

          case "${WORK_ROOT}/" in
            "${WORKSPACE}/"*) echo "WORK_ROOT 不能位于 workspace 内: $WORK_ROOT" >&2; exit 2 ;;
          esac

          for c in bash docker git curl awk; do
            command -v "$c" >/dev/null 2>&1 || { echo "缺少命令: $c" >&2; exit 2; }
          done
          docker info >/dev/null 2>&1 || {
            echo "无法访问 docker daemon：agent 需要 docker CLI + /var/run/docker.sock" >&2; exit 2; }

          mkdir -p "$WORK_ROOT" "$LOG_DIR" "$M2_DIR" "$AMBARI_OUT" "$BIGTOP_OUT" "$REPO_ROOT"

          for s in scripts/build/host/build-all.sh \
                   scripts/build/docker/build-images.sh \
                   scripts/build/docker/publish-to-nexus.sh \
                   scripts/build/docker/verify-repo-install.sh \
                   scripts/build/docker/verify-artifacts.sh \
                   jenkins/scripts/manifest.sh; do
            [ -f "$AMBARI_ENV_HOME/$s" ] || { echo "缺少脚本: $s" >&2; exit 2; }
            bash -n "$AMBARI_ENV_HOME/$s" || { echo "脚本语法错误: $s" >&2; exit 2; }
          done

          avail=$(df -Pk "$WORK_ROOT" | awk "NR==2{print int(\\$4/1024/1024)}")
          echo "可用磁盘    : ${avail}G（$WORK_ROOT）"
          [ "$avail" -ge 25 ] || { echo "磁盘可用空间不足 25G: ${avail}G" >&2; exit 2; }

          echo "---- 阶段清单 ----"
          "$AMBARI_ENV_HOME/scripts/build/host/build-all.sh" --list
          echo "---- 预检通过 ----"
        '''
      }
    }

    stage('S1 · 构建工具链镜像 (images)') {
      when { expression { needs('images') } }
      steps { runPhase('images') }
    }

    stage('S2 · 同步源码 (sources)') {
      when { expression { needs('sources') } }
      steps { runPhase('sources') }
    }

    stage('S3 · 并行编译 (ambari/metrics ∥ bigtop)') {
      parallel {
        stage('S3a · Ambari 3.1.0 系列') {
          stages {
            stage('S3a-1 · Ambari rpm') {
              when { expression { needs('ambari') } }
              options { timeout(time: 6, unit: 'HOURS') }
              steps { runPhase('ambari') }
            }
            stage('S3a-2 · Ambari Metrics rpm') {
              when { expression { needs('metrics') } }
              options { timeout(time: 2, unit: 'HOURS') }
              steps { runPhase('metrics') }
            }
          }
        }
        stage('S3b · Bigtop 3.6.0 组件 rpm') {
          when { expression { needs('bigtop') } }
          options { timeout(time: 6, unit: 'HOURS') }
          steps { runPhase('bigtop') }
        }
      }
    }

    stage('S4 · 生成本地仓库 (repo)') {
      when { expression { needs('repo') } }
      steps { runPhase('repo') }
    }

    stage('S5 · 发布到 Nexus (publish)') {
      when {
        allOf {
          expression { needs('publish') }
          expression { params.PUBLISH_TO_NEXUS as boolean }
        }
      }
      steps {
        withCredentials([usernamePassword(
            credentialsId: "${params.NEXUS_CREDENTIALS_ID}",
            usernameVariable: 'NEXUS_USER',
            passwordVariable: 'NEXUS_PASS')]) {
          runPhase('publish')
        }
      }
    }

    stage('S6 · 仓库安装验证 (verify)') {
      when {
        allOf {
          expression { needs('verify') }
          expression { params.VERIFY_INSTALL as boolean }
        }
      }
      options { timeout(time: 2, unit: 'HOURS') }
      steps { runPhase('verify') }
    }

    stage('S7 · 产物汇总与归档') {
      steps {
        sh '''
          set -u
          mkdir -p logs
          if [ -d "$LOG_DIR" ]; then
            cp -f "$LOG_DIR"/*.log logs/ 2>/dev/null || true
          fi

          bash "$AMBARI_ENV_HOME/jenkins/scripts/manifest.sh" artifacts-manifest.txt \
            "$AMBARI_OUT" "$BIGTOP_OUT" "$REPO_ROOT" || echo "产物清单生成失败（不阻断）"

          for d in "$AMBARI_OUT" "$BIGTOP_OUT" "$REPO_ROOT/ambari310" "$REPO_ROOT/bigtop360"; do
            [ -d "$d" ] || continue
            printf "产物 %-52s %s 个 rpm/deb\n" "$d" "$(ls "$d"/*.rpm "$d"/*.deb 2>/dev/null | wc -l)"
          done
        '''
        script {
          def version = "${params.AMBARI_GIT_REF} + ${params.BIGTOP_GIT_REF}"
          def components = "${params.BIGTOP_COMPONENTS}"
          currentBuild.description = "Ambari 3.1.0 / Bigtop 3.6.0 | ${version} | bigtop: ${components} | phases: ${params.PHASES}"
        }
      }
    }
  }

  post {
    always {
      archiveArtifacts artifacts: 'logs/**/*.log, artifacts-manifest.txt', allowEmptyArchive: true
    }
    success {
      echo "编译工作流成功：产物在 ${params.WORK_ROOT}（out310 / out360rpm / repo），详见 artifacts-manifest.txt"
    }
    failure {
      echo "编译工作流失败：请查看对应 stage 的 logs/phase-<阶段>.log，或 ${params.WORK_ROOT}/logs"
    }
  }
}

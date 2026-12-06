// Ambari-env 编译工作流 Job DSL
// Licensed to the Apache Software Foundation (ASF) under one or more
// contributor license agreements. See the NOTICE file distributed with
// this work for additional information regarding copyright ownership.
// The ASF licenses this file to You under the Apache License, Version 2.0
// (the "License"); you may not use this file except in compliance with
// the License. You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// 与 ci-setup/jenkins/jobs.groovy 同一风格（Job DSL，可被 JCasC 或 seed job 执行）。
// 参数（PHASES/WORK_ROOT/FORCE/...）由 Jenkinsfile 自身声明，这里不重复定义，
// 首次构建后 Jenkins 会自动同步成与 Jenkinsfile 一致的参数列表。
//
// 适用前提：ambari-env 已经推送到 Jenkins 可访问的 Git 仓库。

def gitUrl = 'https://github.com/itongxiaojun/ambari-env.git'
def gitBranch = '*/master'

pipelineJob('ambari-env-build') {
  description('''ambari-env 编译工作流：Apache Ambari 3.1.0（Ambari Plus 3.1.0）+ Apache Bigtop 3.6.0。
阶段与 scripts/build/host/build-all.sh 一一对应：
  images -> sources -> (ambari -> metrics) ∥ bigtop -> repo -> publish -> verify
跑在带 docker 的 agent 上，产物落 WORK_ROOT（out310 / out360rpm / repo），并按需发布到 Nexus。
参数见 Jenkinsfile parameters；PHASES=preflight 只做环境自检。''')

  logRotator(-1, 30, -1, 10)
  concurrentBuild(false)

  definition {
    cpsScm {
      scm {
        git {
          remote { url(gitUrl) }
          branch(gitBranch)
        }
      }
      scriptPath('Jenkinsfile')
    }
  }
}

pipelineJob('ambari-env-compose') {
  description('''ambari-env 容器矩阵编译（Ambari Plus 3.0.1 / Bigtop 3.2.0 线）。
用 docker-compose.yaml 起 rocky8 / ubuntu22 / kylinv10 构建节点，在节点容器内跑
/scripts/build/{ambari3,bigtop3,...} 的编译入口。
默认 disabled：每个节点首次初始化（换源、装工具链、克隆 5 个仓库）耗时数十分钟，
且 kylinv10-arm 需要 arm64 运行环境，按需手动启用。''')

  disabled(true)
  logRotator(-1, 20, -1, 10)
  concurrentBuild(false)

  definition {
    cpsScm {
      scm {
        git {
          remote { url(gitUrl) }
          branch(gitBranch)
        }
      }
      scriptPath('jenkins/Jenkinsfile.compose')
    }
  }
}

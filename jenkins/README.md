# ambari-env 编译任务的 Jenkins 编排

把 `ambari-env` 里散落在 `scripts/` 下的编译动作，编排成可参数化、可重跑、可归档的 Jenkins 流水线。
**本目录不复制编译逻辑**：每个 Jenkins stage 直接调用仓库既有入口，`scripts/build/host/build-all.sh`
仍是唯一事实来源，Jenkins 只负责顺序、并行、参数注入、日志与产物归档。

```
jenkins/
├── Jenkinsfile              主流水线：Ambari 3.1.0（Ambari Plus 3.1.0）+ Bigtop 3.6.0，跑在带 docker 的节点上
├── Jenkinsfile.compose      容器矩阵流水线（可选）：docker-compose 起 rocky8/ubuntu22/kylin 节点，编 3.0.1 线
├── jobs.groovy              Job DSL：仓库推到 Git 之后，用 cpsScm 自动创建/更新上面两个作业
├── deploy.sh                把 Jenkinsfile 部署成 Jenkins 内联 Pipeline 作业（创建 / 热更新，幂等）
└── scripts/
    ├── manifest.sh          产物清单（sha256 + 大小 + rpm 元数据），供 archiveArtifacts
    ├── compose-env.sh       compose 环境 up / wait / status / down
    └── compose-build.sh     在指定节点容器内跑 ambari3 / bigtop3 / ambari-infra / ambari-metrics
```

## 1. 任务映射：仓库脚本 → Jenkins stage

主流水线（根 `Jenkinsfile`）的每个 stage 都是一次 `build-all.sh --only <阶段>`：

| Jenkins stage | 实际执行的命令 | 产物 / 耗时参考 |
| --- | --- | --- |
| S0 准备与预检 | 环境自检（docker、磁盘 ≥25G、脚本 `bash -n`）+ `build-all.sh --list` | 秒级 |
| S1 工具链镜像 | `build-all.sh --only images` → `scripts/build/docker/build-images.sh` | `ambari310-rpm-builder:el8`、`bigtop360-rpm-builder:el8`（首次 5~15 min，已有则跳过） |
| S2 同步源码 | `build-all.sh --only sources` → `git clone/fetch` 两个 fork | `$WORK_ROOT/{ambari,bigtop}`（首次 1~3 min） |
| S3a-1 Ambari rpm | `mvn -B clean install package rpm:rpm -pl '!contrib/views/ambari-views-package'` | `out310/*.rpm`（15 个，约 20~30 min） |
| S3a-2 Metrics rpm | `mvn -B -Pmetrics-rpm -pl ambari-metrics ...` | `out310/ambari-metrics-*.rpm`（约 1~5 min） |
| S3b Bigtop rpm | `gradle --no-daemon -PparentDir=/usr/bigtop -PpkgSuffix <comp>-rpm` | `out360rpm/*.rpm`（默认组件集约 1~20 min） |
| S4 本地仓库 | `build-all.sh --only repo`（createrepo_c） | `repo/{ambari310,bigtop360}` |
| S5 发布 Nexus | `build-all.sh --only publish` → `publish-to-nexus.sh` | Nexus raw 仓库 `<rootPath>/{ambari310,bigtop360}` |
| S6 安装验证 | `build-all.sh --only verify` → `verify-repo-install.sh` | 干净 el8 容器 `dnf install` 通过 |
| S7 汇总归档 | `jenkins/scripts/manifest.sh` + `archiveArtifacts` | `artifacts-manifest.txt` + `logs/phase-*.log` |

依赖关系（与 `build-all.sh` 完全一致）：

```
images ──► sources ──┬─► ambari ──► metrics ──┐
                     ├─► bigtop ──────────────┤
                     │                        ▼
                     └──────────────────►  repo ──► publish ──► verify
```

- `ambari`/`metrics` 与 `bigtop` **并行**（源码目录、工具链镜像互不共享）；
- `metrics` 与 `ambari` **必须串行**：同一份 Ambari 源码、同一个 `target` 树，`ambari` 阶段会 `clean`；
- `repo → publish → verify` 串行。

### 容器矩阵线（`jenkins/Jenkinsfile.compose`）

用于 Ambari Plus 3.0.1（Ambari 3.0.0 + Bigtop 3.2.0）在多发行版上的矩阵编译：

| 节点（compose service） | 发行版目录 | 入口 |
| --- | --- | --- |
| `rocky8` | `el8` | `scripts/build/ambari3/el8/build_ambari_all.sh`、`scripts/build/bigtop3/el8/build_bigtop_all.sh` |
| `ubuntu22` | `ub2204` | `scripts/build/ambari3/ub2204/...`、`scripts/build/bigtop3/ub2204/...` |
| `kylinv10` | `kylinv10` / `ky10-x86` | `scripts/build/ambari3/kylinv10/...`、`scripts/build/bigtop3/ky10-x86/...` |
| `kylinv10-arm` | `kylinv10arm` | 仅 `ambari3`（bigtop3 无 ARM 目录） |

节点初始化由 `scripts/master_*.sh` 负责（换源到 Nexus、装 JDK/Maven/Gradle、克隆 5 个上游仓库），
就绪判据是容器内出现 `sshd -D` 进程。首次初始化通常 30~90 分钟，`KEEP_ENV=true` 可复用。

## 2. 前置条件

| 项 | 要求 |
| --- | --- |
| Jenkins agent | `bash`、`git`、`curl`、`docker` CLI，可访问 docker daemon（挂载 `/var/run/docker.sock` 或 dind） |
| 路径一致性 | `WORK_ROOT` 在 agent 与 docker daemon 侧**必须是同一个路径**（Jenkins 跑在容器里时尤其重要） |
| 磁盘 | 可用 ≥ 25G（`build-all.sh` 会硬校验）；Ambari 15 个 rpm 约 560 MB |
| 网络 | GitHub（两个 fork）、Huawei/Rocky/aliyun 镜像、Nexus |
| Nexus | 用户名/口令凭据，ID 默认 `nexus-ambari-env`；从容器内访问用宿主 IP（`http://192.168.100.103:8081`），不要用 `127.0.0.1` |
| WORK_ROOT 建议 | `/opt/ci-cache/ambari-env-build`（持久盘；不要放在 workspace 内，否则 `cleanWs` 会丢产物） |

## 3. 部署到 Jenkins

### 3.1 方式 A：`deploy.sh`（仓库未推送时的内联流水线）

```bash
# 在 Jenkins 所在主机执行（脚本需要 python3 + curl）
cd /opt/ci-cache/ambari-env
./jenkins/deploy.sh                      # 默认：Jenkinsfile -> 作业 ambari-env-build
JENKINS_URL=http://192.168.100.103:8089 \
JENKINS_PASS_FILE=/opt/bigtop-ci/jenkins-admin-password \
  ./jenkins/deploy.sh ./jenkins/Jenkinsfile.compose ambari-env-compose   # 矩阵线（建议 disabled）
```

脚本会解析 `Jenkinsfile` 的 `parameters` 块，把参数定义一起写进作业配置（保证首次构建即可带参数触发），
作业内容为内联脚本（`sandbox=true`）。重复执行即热更新。

### 3.2 方式 B：`jobs.groovy`（仓库推送之后）

把 `jobs.groovy` 合并进 `ci-setup/jenkins/jobs.groovy`（或作为 seed job 执行），
作业会自动跟随 `master` 分支的 `Jenkinsfile` / `jenkins/Jenkinsfile.compose`。

### 3.3 凭据

Nexus 用户名/口令存为 Jenkins 凭据（`credentialsId=nexus-ambari-env`）：`Jenkins → Manage Credentials → System → Global → Add Credentials → Username with password`。
也可用 API 创建：

```bash
PW=$(cat /opt/bigtop-ci/jenkins-admin-password)
CRUMB=$(curl -s -c /tmp/cj -u admin:$PW "http://127.0.0.1:8089/crumbIssuer/api/json" | python3 -c 'import sys,json;print(json.load(sys.stdin)["crumb"])')
curl -s -b /tmp/cj -u admin:$PW -H "Jenkins-Crumb: $CRUMB" \
  -F 'json={"":"0","credentials":{"scope":"GLOBAL","id":"nexus-ambari-env","username":"admin","password":"admin123","description":"Nexus for ambari-env","$class":"com.cloudbees.plugins.credentials.impl.UsernamePasswordCredentialsImpl"}}' \
  http://127.0.0.1:8089/credentials/store/system/domain/_/createCredentials
```

## 4. 触发构建

```bash
PW=$(cat /opt/bigtop-ci/jenkins-admin-password)
CRUMB=$(curl -s -c /tmp/cj -u admin:$PW "http://127.0.0.1:8089/crumbIssuer/api/json" | python3 -c 'import sys,json;print(json.load(sys.stdin)["crumb"])')

# 只做环境自检（几秒钟，用于确认接线）
curl -s -b /tmp/cj -u admin:$PW -H "Jenkins-Crumb: $CRUMB" -X POST \
  "http://127.0.0.1:8089/job/ambari-env-build/buildWithParameters?PHASES=preflight"

# 只同步源码 + 打镜像
curl -s -b /tmp/cj -u admin:$PW -H "Jenkins-Crumb: $CRUMB" -X POST \
  "http://127.0.0.1:8089/job/ambari-env-build/buildWithParameters?PHASES=images,sources"

# 全流程（默认参数）
curl -s -b /tmp/cj -u admin:$PW -H "Jenkins-Crumb: $CRUMB" -X POST \
  "http://127.0.0.1:8089/job/ambari-env-build/build"

# 强制重编 Ambari（忽略已有 rpm）
curl -s -b /tmp/cj -u admin:$PW -H "Jenkins-Crumb: $CRUMB" -X POST \
  "http://127.0.0.1:8089/job/ambari-env-build/buildWithParameters?PHASES=images,sources,ambari,metrics&FORCE=true"
```

## 5. 参数

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `PHASES` | `images,sources,ambari,metrics,bigtop,repo,publish,verify` | 要执行的阶段；`all`=全流程，`preflight`=只自检 |
| `WORK_ROOT` | `/opt/ci-cache/ambari-env-build` | 源码 / 产物 / 日志根目录（agent 与 daemon 同路径） |
| `AMBARI_ENV_HOME` | `/opt/ci-cache/ambari-env` | 仓库目录（未用 Pipeline-from-SCM 时生效） |
| `FORCE` | `false` | 强制重建镜像、重新编包 |
| `AMBARI_GIT_REF` | `ambari-plus-3.1.0-bigtop-3.6.0` | Ambari fork 分支（纯上游基线用 `trunk`） |
| `BIGTOP_GIT_REF` | `bigtop-3.6.0` | Bigtop fork 分支 |
| `BIGTOP_COMPONENTS` | `bigtop-utils bigtop-select zookeeper` | Bigtop 组件；`kafka`/`hadoop`/`hive` 属重组件，单独排期 |
| `BIGTOP_PARENT_DIR` | `/usr/bigtop` | 安装前缀，落盘 `/usr/bigtop/3.6.0/...` |
| `AMBARI_METRICS_ARCH` | `x86_64` | metrics rpm 架构（`aarch64` 用于 ARM 环境） |
| `PUBLISH_TO_NEXUS` | `true` | 是否发布到 Nexus |
| `NEXUS_URL` | `http://192.168.100.103:8081` | Nexus 地址（容器内勿用 127.0.0.1） |
| `NEXUS_CREDENTIALS_ID` | `nexus-ambari-env` | Jenkins 凭据 ID |
| `NEXUS_ROOT_PATH` | `ambari-env/3.1.0-bigtop-3.6.0` | Nexus raw 仓库发布路径 |
| `VERIFY_INSTALL` | `true` | 是否做仓库安装验证 |

## 6. 产物与归档

- 编译产物（不进 Jenkins 工作区，避免大文件污染）：`$WORK_ROOT/out310`、`$WORK_ROOT/out360rpm`、`$WORK_ROOT/repo`
- 归档到 Jenkins 的：`artifacts-manifest.txt`（每个包 sha256/大小/rpm 元数据）、`logs/phase-<阶段>.log`、`logs/build-<节点>-<任务>.log`
- 发布后客户端 repo 配置：

```ini
[ambari310]
name=ambari310
baseurl=http://192.168.100.103:8081/repository/raw/ambari-env/3.1.0-bigtop-3.6.0/ambari310/
enabled=1
gpgcheck=0

[bigtop360]
name=bigtop360
baseurl=http://192.168.100.103:8081/repository/raw/ambari-env/3.1.0-bigtop-3.6.0/bigtop360/
enabled=1
gpgcheck=0
```

## 7. 排错

| 现象 | 原因 / 处理 |
| --- | --- |
| `无法访问 docker daemon` | agent 需要 `/var/run/docker.sock` 或 dind；检查 `docker info` |
| `WORK_ROOT 不能位于 workspace 内` | 把 `WORK_ROOT` 指到持久盘（如 `/opt/ci-cache/...`），workspace 会被清理 |
| `docker run -v ... : no such file or directory` | `WORK_ROOT` 在容器内与宿主不是同一路径（容器内跑 Jenkins 时必须同路径） |
| publish 阶段 `失败(401)` | 凭据 `nexus-ambari-env` 不存在或口令错误；或 Nexus 无 `raw` 仓库 |
| `ambari-views-package ... views-jars does not exist` | 不能用 `-Pstatic-web`；流水线已固定 `-pl '!contrib/views/ambari-views-package'` |
| `maven-remote-resources-plugin ... Could not acquire lock(s)` | Maven 3.9 + `-T` 并发的已知问题；流水线未开 `-T`，不要手工加 |
| `detected dubious ownership in repository` | 容器内 `git config --global --add safe.directory /workspace/ambari`（`build-all.sh` 已注入 `GIT_CONFIG_*`） |
| `Connect timed out ... maven.aliyun.com` | 已加 `-Dmaven.wagon.http.retryHandler.count=6 -Dmaven.wagon.rto=120000`；原命令重跑可续传 |
| Nexus 返回 `502` 或 `Remote Auto Blocked until ...` | Nexus **主机**到上游不通（宿主 Clash/TUN 没起、或目标域名被墙）。先在 Nexus 主机 `curl -sS -m 8 -o /dev/null -w '%{http_code}\n' https://mirrors.aliyun.com/ubuntu/dists/jammy/Release` 验证出网；出网恢复后等自动阻断窗口（约 15 分钟）过期，或 `nexus-repos.py --check` 重新探测 |
| `zookeeper-rpm: Failed build dependencies: cppunit-devel` | Bigtop 镜像需启用 powertools/CRB（已在 `bigtop360-rpm-builder.Dockerfile` 处理） |
| `Cannot run program "sudo"` | Bigtop toolchain 探测需要 sudo，镜像内已安装 |
| `bigtop-select-deb: cannot read debian/control` | Bigtop 3.6.0 上游缺模板，deb 场景跳过该组件 |
| 矩阵线节点迟迟不 ready | 首次要换源 + 装工具链 + 克隆 5 个仓库；`docker logs -f <节点名>` 观察，或调大 `INIT_TIMEOUT_MIN` |

## 8. 与 `ci-setup`（Bigtop Jenkins）的关系

Jenkins 本体（`http://192.168.100.103:8089`，镜像 `bigtop/ci-jenkins:lts`）来自 `bigtop` 仓库的 `ci-setup/`，
那套作业编的是 Apache Bigtop 本体（`./gradlew <comp>-pkg`）。本目录只新增 **ambari-env 的编译作业**，
复用同一个 Jenkins 与同一个 docker daemon，不改动既有 `Bigtop-trunk-*` 作业。

## 9. Nexus 仓库配置（编译输入侧）

编译链路只通过几个固定入口访问 Nexus，其余 proxy 仓库都挂在组仓库下面，由 Nexus 统一出网：

| 入口 | 使用方 | 形态 |
| --- | --- | --- |
| `maven-public` | `scripts/build/docker/assets/maven-settings-aliyun.xml`、`ci-gradle-mirror.gradle`、`ci-ivysettings.xml`、`common/conf/mvn/settings.xml`、`common/conf/gradle/init.gradle` | maven2 group |
| `yum-public` | CentOS 7 节点 `scripts/system/init/init_env.sh` | yum group |
| `rocky8-mirrors` / `rocky8-epel` | Rocky 8 节点 `common/etc/yum.repos.d/rocky8/yum-public.repo` | yum proxy（节点直接引用） |
| `yum-public-kylinv10` | Kylin V10 节点 `scripts/system/init/kylin10*/init_env.sh` | yum group |
| `ubuntu22-tsinghua` / `ubuntu22-aliyun` / `ubuntu22-official` | Ubuntu 22.04 节点 `scripts/system/init/ubuntu2204/init_env.sh` | apt proxy（节点直接引用） |
| `raw` | `publish-to-nexus.sh` 发布 rpm 仓库 | raw hosted |
| `ambari310-el8` / `bigtop360-el8` | 安装验证 / 二次分发 | yum hosted |

`maven-public` 的成员按"解析顺序"排：hosted 的 releases/snapshots 在最前，后面依次是国内镜像
（aliyun / huawei / jboss / clojars）、Apache、Cloudera/CDH、Confluent/Conjars、Datanucleus、
Impala toolchain、jindodata、Shibboleth。

### 9.1 补齐/检查仓库

```bash
# 补齐（幂等，只增不删）
./scripts/build/host/nexus-repos.py --url http://192.168.100.103:8081

# 只看将要做哪些变更
./scripts/build/host/nexus-repos.py --url http://192.168.100.103:8081 --dry-run

# 只探测已配置仓库能否出网（不写 Nexus）
./scripts/build/host/nexus-repos.py --url http://192.168.100.103:8081 --check
```

账号口令走 `NEXUS_USER` / `NEXUS_PASS`（默认 `admin/admin123`）。

脚本行为约定：

- 只增不删；组仓库只**追加**缺少的成员，不改已有成员顺序，也不动已缓存内容；
- `repository.apache.org` 原先的 remoteUrl 被写成了某个具体 jar 的地址，导致所有 Apache 制品 404，
  脚本会改回 `.../content/repositories/releases/`；Nexus 3.96 对这条历史仓库拒绝 PUT，
  脚本会先确认没有本地产物再删掉重建（proxy 仓库缓存可丢弃）；
- apt 格式在 Nexus 3.96 OSS 里没有 group 路由（`POST .../apt/group` 返回 404），
  Ubuntu 节点直接指向 `ubuntu22-tsinghua`，不要再加 `ubuntu22-group`。

## 10. 构建容器的外网出口与仓库配置（`CI_CONFIG`）

2026-12-06 的一批组件 Job（airflow / alluxio / livy / solr / zeppelin / spark）失败，根因不在组件本身，
而是**构建容器没有任何可用的外网出口**。现场证据：

| 探测 | 结果 |
| --- | --- |
| 主机 `curl https://maven.aliyun.com/...` | `SSL unexpected eof`（DNS 被内网解析到 Clash fake-ip `198.18.0.48`） |
| 容器内 `curl https://repo1.maven.org` / `https://archive.apache.org` | `000`（TCP 能连，TLS 被断开） |
| 内网 Nexus `http://192.168.100.103:8081/...` | 200，但**只返回已缓存制品**；未缓存的 GAV（如 `groovy-all:2.4.17`、`guava:33.4.0-jre`）直接 404 |
| LAN 代理 `http://192.168.100.107:7890`（ClashX，允许 LAN） | 主机与容器均 200 |

因此"内网 Nexus 统一出网"这条假设在当前网络下不成立（Nexus 自己也出不去），构建必须显式走 LAN 代理，
并让 Maven/Ivy/Gradle 优先用 Nexus 缓存、缺失时回退到上游仓库。

### 10.1 CI 配置目录

`scripts/build/docker/assets/ci/` 是唯一事实来源，由
`scripts/build/jenkins/deploy-ci-config.sh` 部署到构建主机的 `/opt/ci-cache/ci-config`（与 Jenkins
容器内的路径一致，构建容器以只读方式挂载）：

| 文件 | 作用 |
| --- | --- |
| `maven-settings.xml` | 仓库顺序 = `ci-nexus` → `central`；`<proxies>` 只对非 `192.168.100.*` 地址生效 |
| `ivysettings.xml` | Ivy 解析链 = `local-m2` → `ci-nexus` → `central`（solr 等 ant+ivy 组件） |
| `zz-ci-gradle-mirror.gradle` | 覆盖镜像内的同名 init 脚本，插件/项目依赖同样是 `本地插件仓库 → Nexus → Central` |
| `docker-ci.sh` | `docker_ci` 包装函数：一次性注入代理、`JAVA_TOOL_OPTIONS`、三个配置文件挂载 |
| `patches/*.patch` | 每次构建前由 `CI patches` stage 用 `git apply` 打到 Bigtop 源码上 |

部署：

```bash
# 默认部署到本机 /opt/ci-cache/ci-config
./scripts/build/jenkins/deploy-ci-config.sh

# 部署到构建主机
./scripts/build/jenkins/deploy-ci-config.sh --ssh fireflyer-0003 \
  --proxy http://192.168.100.107:7890
```

### 10.2 关键实现细节

- **JVM 系工具不认 `http_proxy`**：Maven 用 settings.xml 的 `<proxies>`；Gradle/Ant 用 JVM 系统属性。
- **不要把代理参数塞进 `MAVEN_OPTS` / `GRADLE_OPTS` / `ANT_OPTS`**：这些变量会被各启动脚本
  unquoted 展开，`http.nonProxyHosts` 里的 `|` 会被当成管道，实测报
  `gradle: line 181: localhost: command not found`。统一用 `JAVA_TOOL_OPTIONS`（JVM 自己解析，不经过 shell）。
- **Jenkins 的 `sh` 是 dash**：初始化脚本必须用 `. file`，不能用 `source file`（否则 `exit code 127`）。
- 组件 Job 新增三个参数：`IMAGE`、`CI_CONFIG`、`CI_PROXY`；`airflow` Job 的 `IMAGE` 默认
  `bigtop360-rpm-builder:el8-py311`（airflow 2.11 要求 Python >= 3.8，基础镜像是 3.6.8）。

### 10.3 airflow 的 Python 3.11

- 基础镜像 `bigtop360-rpm-builder:el8` 的 `python3` 是 3.6.8，`python3 -m venv --upgrade-deps` 直接报
  `unrecognized arguments`（该参数 3.9+ 才有），且 airflow 2.11 根本不支持 3.6。
- 派生镜像 `bigtop360-rpm-builder-py311.Dockerfile` 只加装 Rocky 8 AppStream 的 python3.11；
- 源码补丁 `patches/airflow-python311.patch` 把 `bigtop-packages/src/common/airflow/do-component-build`
  里的 `python3` 换成 `python3.11`；
- 主 `bigtop360-rpm-builder.Dockerfile` 的 dnf 安装列表已加入 `python3.11 python3.11-devel python3.11-pip`，
  下次完整重建主镜像后，airflow 的 `IMAGE` 可改回 `bigtop360-rpm-builder:el8`。

### 10.4 排错

```bash
# 1) 主机/容器出口
ssh fireflyer-0003 'curl -sS -m8 -o /dev/null -w "%{http_code}\n" \
  -x http://192.168.100.107:7890 https://repo.maven.apache.org/maven2/'

# 2) 配置是否挂进容器
ssh fireflyer-0003 'source /opt/ci-cache/ci-config/docker-ci.sh; ci_env_summary'

# 3) Maven 能否回退到 Central（Nexus 未缓存的 GAV）
ssh fireflyer-0003 'source /opt/ci-cache/ci-config/docker-ci.sh; \
  docker_ci bigtop360-rpm-builder:el8 /bin/bash -lc \
  "mvn -B -q dependency:get -Dartifact=org.codehaus.groovy:groovy-all:2.4.17:pom && echo OK"'
```

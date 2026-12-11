# Ambari Plus 3.1.0 构建、发布与安装验证环境

<p align="center">
  <a href="https://github.com/itongxiaojun/ambari-env">
    <img src="https://img.shields.io/github/stars/itongxiaojun/ambari-env?color=red&amp;label=GitHub%20Stars" alt="GitHub Stars">
  </a>
  <a href="https://opensource.org/licenses/Apache-2.0">
    <img src="https://img.shields.io/badge/License-Apache%202.0-blue.svg" alt="Apache 2.0 License">
  </a>
  <br>
  <img src="https://img.shields.io/badge/Ambari%20Plus-3.1.0-red" alt="Ambari Plus 3.1.0">
  <img src="https://img.shields.io/badge/Ambari-3.1.0-orange" alt="Ambari 3.1.0">
  <img src="https://img.shields.io/badge/Bigtop-3.6.0-green" alt="Bigtop 3.6.0">
</p>

---

`ambari-env` 是 **Ambari Plus 3.1.0** 的构建、发布与安装验证环境工程，不是大数据平台本体。它把
Apache Ambari 3.1.0、Apache Bigtop 3.6.0 和 Ambari Plus 自研组件，收敛成一条可重复的
**el8 rpm 构建 → Nexus 发布 → 干净容器安装验证** 链路。

当前主线：

- **Ambari Plus 3.1.0**：来自 `itongxiaojun/ambari` 的 `ambari-3.1.0-bigtop-3.6.0` 分支，
  在 Apache Ambari 3.1.0 基础上内置 `stacks/BIGTOP/3.6.0`，并在 stack 侧迁移了 Plus 自研组件
  （Java/pom 侧迁移仍在推进）。
- **Apache Bigtop 3.6.0**：来自 `itongxiaojun/bigtop` 的 `bigtop-3.6.0` 分支，按 19 个组件
  分别构建，每个组件产出独立 rpm，安装到 `/usr/bigtop/3.6.0/...`。
- **交付形态**：Rocky Linux 8.10（el8）rpm，包名带版本后缀（如 `kafka_3_6_0`），支持多版本共装。

> 3.0.1（Ambari 3.0.0 + Bigtop 3.2.0）及更早版本已转为历史线，构建入口保留在仓库中，
> 见文末「历史版本」。

## 适合哪些场景

- 在 Jenkins 上按组件编译、失败重跑、归档 Ambari Plus / Bigtop 的 rpm。
- 在没有 Jenkins 的构建机上，用一条命令复现整条链路。
- 把产物发布到内网 Nexus，并在干净 el8 容器里做 `dnf install` 验收。
- 在离线或内网环境中交付 Ambari Plus 3.1.0 + Bigtop 3.6.0。
- 回看 3.0.1 的多发行版（el7 / el8 / Ubuntu 22.04 / Kylin V10）构建方式。

## 当前版本组合

| 项 | 值 |
| --- | --- |
| Ambari | 3.1.0（pom revision `3.1.0.0-SNAPSHOT`，rpm 版本 `3.1.0.0`） |
| Ambari Metrics | 3.1.0.0（`-Pmetrics-rpm`，随 Ambari rpm 一起发布） |
| Ambari Plus 分支 | `itongxiaojun/ambari`：`ambari-3.1.0-bigtop-3.6.0`（纯上游基线用 `trunk`） |
| Ambari stack | `stacks/BIGTOP/3.6.0` |
| Bigtop | 3.6.0（`itongxiaojun/bigtop`：`bigtop-3.6.0`，基于 `apache/bigtop` 的 `rel/3.6.0`） |
| 目标发行版 | Rocky Linux 8.10（el8） |
| 安装前缀 | `/usr/bigtop/3.6.0/...`（`-PparentDir=/usr/bigtop`） |
| 包名 | `<component>_3_6_0`（`-PpkgSuffix`） |
| 版本清单 | `scripts/build/versions/ambari-3.1.0_bigtop-3.6.0.env` |
| 构建 JDK | Ambari：JDK 17；Bigtop：JDK 8 |
| 构建镜像 | `ambari310-rpm-builder:el8`、`bigtop360-rpm-builder:el8`（airflow 用 `:el8-py311`） |

> 两个 fork 分支会滚动更新，具体提交以版本清单与构建日志为准。fork 与构建镜像中带有
> 构建修复（Hadoop GCC8 `stdc++fs`、Tez bower、SparkR 依赖、Ranger Kylin 插件跳过等），
> 不要直接用上游分支替换。

## 三条构建入口

三条路径共用同一套镜像、版本变量和 Nexus 发布布局；源码目录用 `WORK_ROOT`/`BIGTOP_SRC` 对齐，
差异见下文 `build-components.sh` 说明。

| 入口 | 适用场景 | 入口文件 |
| --- | --- | --- |
| Jenkins 组件流水线 | 生产构建、按组件排队、失败重跑、自动发布 | `scripts/build/jenkins/publish-jobs.sh` |
| 主机脚本 `build-all.sh` | 一次性复现整条链路、无 Jenkins | `scripts/build/host/build-all.sh` |
| 主机脚本 `build-components.sh` | 按 Bigtop 依赖顺序批量编组件 | `scripts/build/host/build-components.sh` |

## 快速开始

### 0. 前置条件

| 项 | 要求 | 说明 |
| --- | --- | --- |
| OS | Ubuntu 22.04 / Rocky 8 | 只需能跑 docker，编包在容器内完成 |
| CPU / 内存 | ≥ 16C / 64G（建议 32C+ / 128G） | Spark、Hive、Alluxio 单容器会吃 4–16G |
| 磁盘 | ≥ 100G 可用 | 单个 Spark/Alluxio 构建目录可达 10–20G |
| docker | 20.10+ | Jenkins agent 需能访问 docker daemon |
| 其他 | git、curl、python3 | 构建工具链都在镜像内，主机不需要 JDK/Maven |
| 网络 | 内网 Nexus + LAN HTTP 代理 | 构建容器没有外网直连，见下文「外网出口」 |

### 1. 构建工具链镜像

```bash
cd scripts/build/docker
./build-images.sh                 # 两个基础镜像
./build-images.sh ambari310       # 只构建 Ambari 镜像
```

airflow 需要 Python 3.11 派生镜像（基础镜像的 `python3` 是 3.6）：

```bash
docker build -f bigtop360-rpm-builder-py311.Dockerfile \
  --build-arg http_proxy=http://<proxy>:7890 \
  --build-arg https_proxy=http://<proxy>:7890 \
  -t bigtop360-rpm-builder:el8-py311 .
```

### 2. 同步源码

```bash
./scripts/build/host/build-all.sh --only sources
```

默认 `WORK_ROOT=$HOME/work/ambari-env-build`，等价于：

```bash
git clone -b ambari-3.1.0-bigtop-3.6.0 \
  https://github.com/itongxiaojun/ambari.git "$HOME/work/ambari-env-build/ambari"
git clone -b bigtop-3.6.0 \
  https://github.com/itongxiaojun/bigtop.git "$HOME/work/ambari-env-build/bigtop"
```

Jenkins 侧组件 Job 不在 workspace 里 clone：`Bigtop-3.6.0-sync-source` 维护
`/opt/ci-cache/src/bigtop`，组件 Job 从缓存同步到 workspace。

### 3. 编译最小集合

```bash
./scripts/build/host/build-all.sh --only images,sources,ambari,metrics,bigtop
```

`build-all.sh` 默认只编轻量组件 `bigtop-utils bigtop-select zookeeper`；hadoop、hive、spark 等
重组件用 `BIGTOP_COMPONENTS` 显式指定，或走 Jenkins 组件 Job。

### 4. 生成仓库、发布、验证

```bash
NEXUS_URL=http://<nexus>:8081 NEXUS_USER=admin NEXUS_PASS=*** \
  ./scripts/build/host/build-all.sh --only repo,publish,verify
```

> `build-all.sh` 的 `docker run` 不注入代理与 CI 配置。无外网环境直接用它会在
> Maven/Gradle 解析阶段失败；生产编排请用 Jenkins，或先给 docker daemon 配代理。

## Jenkins 组件流水线（生产推荐）

Jenkins 只做编排：组件 Job 由 `scripts/build/jenkins/pipelines/` 驱动，整链路流水线调用
`scripts/build/host/build-all.sh`；编译命令本身仍以这两个入口为准。

### Job 清单

**19 个组件 Job**（每个组件一个独立 Job）：

```text
Bigtop-3.6.0-hadoop        Bigtop-3.6.0-hive         Bigtop-3.6.0-hbase
Bigtop-3.6.0-phoenix       Bigtop-3.6.0-tez          Bigtop-3.6.0-spark
Bigtop-3.6.0-ranger        Bigtop-3.6.0-solr         Bigtop-3.6.0-flink
Bigtop-3.6.0-alluxio       Bigtop-3.6.0-zeppelin     Bigtop-3.6.0-livy
Bigtop-3.6.0-airflow       Bigtop-3.6.0-zookeeper    Bigtop-3.6.0-kafka
Bigtop-3.6.0-bigtop-utils  Bigtop-3.6.0-bigtop-select
Bigtop-3.6.0-bigtop-groovy Bigtop-3.6.0-bigtop-jsvc
```

**6 个辅助 Job**：

| Job | 作用 |
| --- | --- |
| `Bigtop-3.6.0-sync-source` | 同步 `/opt/ci-cache/src/bigtop`（组件 Job 的源码来源） |
| `Bigtop-3.6.0-publish-nexus` | 把 `DROP_DIR` 里的 rpm 发布到 Nexus |
| `Bigtop-3.6.0-rpm` | 参数化单组件（19 选 1），临时验证用 |
| `Bigtop-3.6.0-rpm-all` | 批量顺序构建，单组件失败不中断 |
| `Ambari-3.1.0-rpm` | Ambari 3.1.0 + `BIGTOP/3.6.0` stack 的 rpm（含 ambari-web 前端编译） |
| `Ambari-Metrics-3.1.0-rpm` | `-Pmetrics-rpm -pl ambari-metrics` |

根 `Jenkinsfile` 另有一条 S0–S7 整链路流水线，阶段与 `build-all.sh` 一一对应，适合一次性全量构建。

### 依赖顺序

按 `bigtop.bom` 的 `dependencies` 展开：

```text
bigtop-utils ──► bigtop-groovy / bigtop-jsvc ──► zookeeper ──► hadoop
                                                          ├──► hbase ──► hive ──► phoenix
                                                          ├──► tez / ranger / solr / alluxio / kafka
                                                          └──► spark ──► livy / zeppelin
```

组件 Job 会自己“确保依赖已编译”：先在 `DROP_DIR` 里探测依赖——

- `OK`：已有 rpm，且落盘前缀与 `PARENT_DIR` 一致 → 跳过，不重编；
- `MISMATCH`：有 rpm，但是另一种前缀（`/usr/hdp` vs `/usr/bigtop`）→ 按当前前缀重编；
- `MISSING`：没有 rpm → 补编，编完投放 `DROP_DIR` 并清理 `build/<component>`。

目标组件固定用 `-Dbuildwithdeps=false`，不再让 Gradle 顺手重编整条依赖链。

### 部署与触发

```bash
# 1) 部署 CI 构建配置到构建主机（幂等）
./scripts/build/jenkins/deploy-ci-config.sh \
  --ssh <build-host> --proxy http://<proxy>:7890

# 2) 创建/更新 Job
cd scripts/build/jenkins
JENKINS_URL=http://<jenkins>:8089 \
JENKINS_USER=admin \
JENKINS_PASS="$(ssh <build-host> cat /opt/bigtop-ci/jenkins-admin-password)" \
./publish-jobs.sh              # 全部；./publish-jobs.sh component 只发组件 Job

# 3) 触发
./trigger.sh Bigtop-3.6.0-hive
./trigger.sh --all "hive hbase phoenix tez spark ranger"
```

### 关键参数

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `PARENT_DIR` | `/usr/bigtop` | 安装前缀，必须与已编译依赖一致 |
| `WITH_DEPS` | `true` | 先确保依赖已编译 |
| `FORCE_DEPS` | `false` | 依赖即使已编译也强制重编 |
| `SOURCE_CACHE` | `/opt/ci-cache/src/bigtop` | 源码缓存 |
| `DROP_DIR` | `/opt/ci-cache/artifacts/bigtop360` | 产物投放目录 + 依赖判据 |
| `IMAGE` | `bigtop360-rpm-builder:el8`（airflow 为 `:el8-py311`） | 构建镜像 |
| `CI_CONFIG` | `/opt/ci-cache/ci-config` | CI 构建配置目录 |
| `CI_PROXY` | `http://<proxy>:7890` | 构建容器外网出口 |
| `PUBLISH_NEXUS` | `true` | 成功后自动触发发布 Job |

### CI 配置目录

`deploy-ci-config.sh` 部署到 `/opt/ci-cache/ci-config`，构建容器只读挂载：

| 文件 | 作用 |
| --- | --- |
| `maven-settings.xml` | 仓库顺序 Nexus → Central；覆盖 Maven 3.8+ 的 `maven-default-http-blocker`；`<proxies>` 只对非内网地址生效 |
| `ivysettings.xml` | Ivy 链：`ci-seed` → `central` → `ci-nexus`（Ivy 不会为单个 artifact 回退） |
| `zz-ci-gradle-mirror.gradle` | Gradle 插件/依赖：本地插件仓库 → Nexus → Central |
| `docker-ci.sh` | `docker_ci()` 包装：注入代理与 `JAVA_TOOL_OPTIONS`、挂载配置与持久缓存 |
| `m2-seed/` | 预置 Nexus 缺件（groovy-all、spatial4j 含 tests jar、hadoop 3.2.4 等） |
| `dl-seed/` | 预置源码分发包（zeppelin tarball，带 sha256 校验） |
| `patches/` | 构建前应用的补丁（airflow python3.11） |
| `airflow-constraints-3.11.txt` | airflow 2.11 官方 constraints，pin 依赖 |

### 外网出口

构建容器的依赖来自三处，优先级从高到低：

1. **内网 Nexus**：`maven-public`（Maven/Ivy/Gradle）、`apache-archive`（Bigtop 源码包）；
2. **LAN HTTP 代理**：Nexus 未缓存的 GAV / tarball 回退上游；
3. 两者都不可用时构建失败。

Nexus 自身没有外网出口，未缓存的内容一律 404；代理不可用时同样失败。
持久缓存已挂到宿主机：

| 缓存 | 路径 |
| --- | --- |
| Maven 本地仓库 | `/opt/ci-cache/m2/repository` |
| Ivy 缓存 | `/opt/ci-cache/ivy2` |
| 源码缓存 | `/opt/ci-cache/src/bigtop` |
| 产物投放 | `/opt/ci-cache/artifacts/bigtop360` |

Jenkins 容器走 `checkout scm` 的 Job（如 `publish-nexus`）还需要给 Jenkins 用户配 git 代理：

```bash
docker exec -u jenkins bigtop-jenkins git config --global http.proxy  http://<proxy>:7890
docker exec -u jenkins bigtop-jenkins git config --global https.proxy http://<proxy>:7890
```

## 主机脚本

### build-all.sh

```bash
./scripts/build/host/build-all.sh                       # 全流程
./scripts/build/host/build-all.sh --list                # 列出阶段
./scripts/build/host/build-all.sh --only sources,ambari # 指定阶段
./scripts/build/host/build-all.sh --skip verify         # 跳过阶段
FORCE=1 ./scripts/build/host/build-all.sh               # 强制重建镜像/重编
```

阶段：

| 阶段 | 实际动作 | 产物 |
| --- | --- | --- |
| `images` | `scripts/build/docker/build-images.sh` | 两个构建镜像 |
| `sources` | clone/更新 ambari、bigtop fork | `$WORK_ROOT/{ambari,bigtop}` |
| `ambari` | `mvn -B clean install package rpm:rpm -pl '!contrib/views/ambari-views-package'` | `out310/` |
| `metrics` | `mvn -Pmetrics-rpm -pl ambari-metrics …` | `out310/ambari-metrics-*` |
| `bigtop` | `gradle -PparentDir=… -PpkgSuffix <comp>-rpm` | `out360rpm/` |
| `repo` | 容器内 `createrepo_c` | `repo/{ambari310,bigtop360}` |
| `publish` | `publish-to-nexus.sh` | Nexus raw |
| `verify` | `verify-repo-install.sh`（干净 el8 容器 `dnf install`） | 验证日志 |

常用环境变量：`WORK_ROOT`、`AMBARI_GIT_REF`、`BIGTOP_GIT_REF`、`BIGTOP_COMPONENTS`、
`BIGTOP_PARENT_DIR`、`NEXUS_URL/USER/PASS/ROOT_PATH`、`FORCE`。

### build-components.sh

按依赖顺序批量编组件，默认前缀 `/usr/bigtop`：

```bash
COMPONENTS="hadoop hive" ./scripts/build/host/build-components.sh
BIGTOP_PARENT_DIR=/usr/bigtop ./scripts/build/host/build-components.sh
CLEAN_BUILD=0 ./scripts/build/host/build-components.sh   # 保留 build/<c> 便于续编
```

默认组件序列：`bigtop-utils bigtop-groovy bigtop-jsvc zookeeper hadoop hbase hive phoenix tez spark ranger`。
每次构建前会清理 `build/<c>` 与 `output/<c>`，否则 Gradle 看到既有 rpm 会直接 `Nothing to do`，
切换前缀或改补丁后会收集到旧包。

> 注意：`build-components.sh` 默认源码目录是 `$WORK_ROOT/fork-bigtop`，而 `build-all.sh` 是
> `$WORK_ROOT/bigtop`；复用同一份源码时显式传 `BIGTOP_SRC=...`。

## 产物、发布与验证

### 产物

```text
out310/      ambari-*.rpm、ambari-server、ambari-agent、ambari-metrics-*（约 15 个）
out360rpm/   <component>_3_6_0-*.rpm（组件名带版本后缀，可多版本共装）
repo/
  ambari310/repodata/    createrepo_c 生成的 yum 仓库
  bigtop360/repodata/
```

### 发布到 Nexus

```bash
NEXUS_URL=http://<nexus>:8081 NEXUS_USER=admin NEXUS_PASS=*** \
  ./scripts/build/docker/publish-to-nexus.sh
```

发布路径由 `NEXUS_ROOT_PATH` 决定，默认：

```text
http://<nexus>:8081/repository/raw/ambari-env/3.1.0-bigtop-3.6.0/{ambari310,bigtop360}/
```

> `/usr/bigtop` 布局与历史 `/usr/hdp` 包必须隔离：建议把 `NEXUS_ROOT_PATH` 设为
> `ambari-env/3.1.0-bigtop-3.6.0-usr-bigtop`，不要混进旧目录，否则依赖前缀判断会失真。

### 安装验证

```bash
NEXUS_HOST=<nexus>:8081 ./scripts/build/docker/verify-repo-install.sh
```

脚本会起一个干净的 `rockylinux/rockylinux:8.10` 容器，写入 yum 仓库地址后依次
`dnf install ambari-server ambari-agent`、`ambari-metrics`、`kafka_3_6_0 zookeeper_3_6_0`，
全部成功才判定仓库可用。

### 校验清单

- [ ] `ambari-server` 内存在 `stacks/BIGTOP/3.6.0`
- [ ] Bigtop 包路径为 `/usr/bigtop/3.6.0/...`（不是 `/usr/hdp`）
- [ ] `rpm -qpR` 自动依赖没有指向不可用的库（airflow 需 `python3.11`）
- [ ] Nexus 上 `repomd.xml` 可访问、rpm 数量与本地一致

## 已验证状态

以下为 2026-12-05 ~ 12-06 在 Rocky 8.10 构建环境上的实测结果：

| 项 | 状态 | 证据 |
| --- | --- | --- |
| Ambari 3.1.0 | ✅ 15 个 rpm | `BUILD SUCCESS`（约 18 min）；`ambari-server` 含 `stacks/BIGTOP/3.6.0`（60 项） |
| Ambari Metrics | ✅ | `-Pmetrics-rpm -pl ambari-metrics` 产出 `ambari-metrics-*.rpm` |
| bigtop-utils / select / zookeeper / kafka | ✅ | 首轮 10 个 rpm（`/usr/hdp`）；后续按 `/usr/bigtop` 重编 |
| hadoop | ✅ 25 个 rpm | 约 1h20m；`hadoop_3_6_0-client` 干净容器安装通过 |
| spark | ✅ 11 个 rpm | 约 1h54m，主包 255 MB |
| livy | ✅ | Job #9 `SUCCESS`，`livy_3_6_0-0.9.0-1.el8.noarch.rpm`（84 MB） |
| airflow | ✅ | Job #8 `SUCCESS`；使用 `:el8-py311` 镜像 |
| alluxio | ✅ | Job #8 `SUCCESS`，约 1.6 GB |
| solr | ⏳ | `groovy-all`、`spatial4j-0.7-tests.jar` 已从 `ci-seed` 命中，构建继续 |
| hive / hbase / phoenix / tez / ranger / flink / zeppelin | ⏳ | 以 Jenkins 页面与 `DROP_DIR` 为准 |
| 发布与安装验证 | ✅ | `publish-nexus` #21 `SUCCESS`；干净 el8 安装 ambari、metrics、kafka、zookeeper 通过 |

> 组件构建受网络、镜像和磁盘影响，状态会变化；以 Jenkins 最近一次构建结果为准。

## 已知限制与注意事项

| # | 限制 | 处理方式 |
| --- | --- | --- |
| 1 | 外网出口是单点：Nexus 无外网，未缓存内容 404 | 保证 LAN 代理可用；长期把关键 artifact 导入 Nexus |
| 2 | 安装前缀默认值不统一：组件 Job 与主机脚本默认 `/usr/bigtop`，根 `Jenkinsfile` 的 `BIGTOP_PARENT_DIR` 仍默认 `/usr/hdp` | 构建时显式设置 `PARENT_DIR`/`BIGTOP_PARENT_DIR`，并隔离 Nexus 发布路径 |
| 3 | `-Pstatic-web` 与 `rpm:rpm` 不能同时用 | Ambari 打包时去掉 `ambari-views-package` 模块 |
| 4 | Bigtop spec 的 `%{parent_dir}/usr/lib/<x>` 会多一层 `usr/lib` | 与 HDP 原生 `/usr/hdp/<ver>/<x>` 不完全一致，验收时按实际落盘路径检查 |
| 5 | Ivy 不会为单个 artifact 回退到下一个 resolver | 缺 classifier 的件放进 `m2-seed`；不要把 `~/.m2` 当 local-m2 塞进链里 |
| 6 | Zeppelin 依赖 Hive | 先跑 `Bigtop-3.6.0-hive`，避免组件 Job 里补编 hive |
| 7 | airflow 运行时依赖 Python 3.11 | 构建用 `:el8-py311`；目标机需安装 `python3.11`（spec 已加 `Requires`） |
| 8 | 磁盘消耗大 | Spark/Alluxio 单个 build 10–20G；`build/` 由容器 root 写入，清理也要在容器内执行 |
| 9 | Bigtop deb 仍有缺口 | `bigtop-select`、`zookeeper` 的 deb 需要在 fork 上补 `debian/` 或修 sdeb 流程 |
| 10 | Plus Java/pom 侧迁移与部分 Solr 补丁未完成 | 当前以 stack 侧迁移 + rpm 构建为主，后续按 3.1.0 代码重写 |

## 目录结构

```text
scripts/
  build/
    docker/           # 构建镜像、CI 配置、发布与验证脚本
    host/             # build-all.sh / build-components.sh / nexus-repos.py
    jenkins/          # 组件流水线模板、publish-jobs.sh、trigger.sh
    versions/         # 版本清单（ambari-3.1.0_bigtop-3.6.0.env）
    ambari/           # Ambari 2.x/早期构建
    ambari3/          # Ambari 3.x 构建与补丁
    ambari-infra/     # Ambari Infra 构建
    ambari-metrics/   # Ambari Metrics 构建
    bigtop/           # Bigtop 1.x/早期组件构建
    bigtop3/          # Bigtop 3.x 多系统组件构建
  system/             # 系统初始化、构建前置/后置处理
  util/               # 工具脚本
  master_*.sh         # 各发行版容器初始化入口（3.0.1 历史线）

jenkins/              # Jenkins 编排（根 Jenkinsfile、compose 矩阵线、部署脚本）
docs/                 # 编译生产说明
analysis/             # 版本升级、CI 排障与任务关系分析
no_docker_scripts/    # 裸机部署脚本
plugin/               # 可选插件或周边服务
common/               # Maven、Gradle、YUM repo 等公共配置
.docs/                # 3.0.1 历史版本截图与赞赏码
```

## 文档索引

| 文档 | 内容 |
| --- | --- |
| [docs/build-and-release.md](docs/build-and-release.md) | 编译生产手册：环境准备、镜像与源码、Jenkins 组件流水线、`build-all.sh`、发布、验证、排障 SOP、参数速查 |
| [analysis/new-version-3.1.0-3.6.0.md](analysis/new-version-3.1.0-3.6.0.md) | 3.1.0 + 3.6.0 版本升级全过程、组件构建与踩坑记录 |
| [analysis/2026-12-06-ci-fix.md](analysis/2026-12-06-ci-fix.md) | CI 故障根因与修复：外网出口、Maven blocker、Ivy resolver、airflow Python 版本 |
| [jenkins/README.md](jenkins/README.md) | Jenkins 编排：任务映射、部署方式、参数、排错 |
| [analysis/ambari-env-tasks.md](analysis/ambari-env-tasks.md) | 仓库任务分层与依赖关系分析 |
| [docs/2026-12-11-bigtop330-component-requirements.md](docs/2026-12-11-bigtop330-component-requirements.md) | 22 项组件需求与 Bigtop 3.3.0 BOM 的逐项对照、缺口分级与落地路径 |

- 官方文档站：<https://doc.janettr.com>
- GitHub 仓库：<https://github.com/itongxiaojun/ambari-env>
- Gitee 镜像站：<https://gitee.com/tt-bigdata/ambari-env>

## 历史版本

### Ambari Plus 3.0.1

3.0.1 基于 Ambari 3.0.0 + Bigtop 3.2.0，支持 el7 / el8 / Ubuntu 22.04 / Kylin V10 x86_64 /
aarch64，产品侧包含统一控制台、服务详情、Monitor v2、告警中心、权限审计、Knox 网关、
插件市场和离线升级等能力；产品截图在 `.docs/`。

构建入口仍保留在仓库：

- `docker-compose.yaml` + `run.sh`：起 Nexus 私服与 rocky8 / ubuntu22 / kylin10 / kylin10-arm 节点；
- `scripts/master_*.sh`：节点初始化（换源、工具链、源码、sshd）；
- `scripts/build/ambari3/<distro>/build_ambari_all.sh`、`scripts/build/bigtop3/<distro>/build_bigtop_all.sh`：多发行版编译；
- `jenkins/Jenkinsfile.compose`：容器矩阵流水线。

### 版本沿革

| 版本 | 核心定位 | Ambari | Bigtop | 主要环境 |
| --- | --- | --- | --- | --- |
| 3.1.0 | 当前主线：3.1.0 + 3.6.0 组件化构建、Nexus 发布与安装验证 | 3.1.0 | 3.6.0 | Rocky 8.10（el8） |
| 3.0.1 | 控制台、监控、权限、Knox、插件、离线升级完整增强版 | 3.0.0 | 3.2.0 | el7 / el8 / Rocky 8 / Ubuntu 22.04 / Kylin V10 x86 / ARM64 |
| 2.2.3 | i18n、主题、安全链路与企业部署增强 | 3.0.0 | 3.2.0 | el7 / el8 / Ubuntu 22.04 / Kylin V10 |
| 2.2.x | Ambari 3.0.0 与多系统适配增强 | 3.0.0 | 3.2.0 | el7 / el8 / Ubuntu 22.04 / Kylin V10 |
| 2.0.x | Ambari 3.0.0 基础构建版本 | 3.0.0 | 3.2.0 | el7 / el8 |
| 1.0.x | Bigtop 组件持续扩展版本 | 2.8 / 3.0 过渡 | 3.2.0 | 以 el7 为主 |

## 支持本项目

如果这个项目对你有帮助，可以通过这些方式支持：

1. 给项目点一个 Star，让更多人看到它。
2. 分享给正在折腾 Ambari、Bigtop、大数据集群部署的朋友。
3. 请作者喝杯茶，二维码在下面。

| 微信赞赏 | 微信号 | QQ 群 |
| --- | --- | --- |
| <img src=".docs/img_3.png" width="150" /> | <img src=".docs/img_23.png" alt="WeChat QR" width="150" /> | <img src=".docs/img_24.png" alt="QQ QR" width="150" /> |

## 许可证

本项目采用 [Apache 2.0](LICENSE) 许可证。

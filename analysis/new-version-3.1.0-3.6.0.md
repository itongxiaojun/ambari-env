# 新增版本组合：Apache Ambari 3.1.0 + Apache Bigtop 3.6.0

> 构建/测试主机：`fireflyer@192.168.100.103`（Ubuntu 22.04.5，80C / 125G / 源盘 938G）
> 执行时间：2026-12-05
> 结论：**Ambari 3.1.0 与 Bigtop 3.6.0 均编译成功并产出可验证的安装包**，源码改动全部落在团队 fork 仓库。

## 1. 结果总览

| 项目 | 结果 | 证据 |
| --- | --- | --- |
| Ambari 3.1.0 编译 | ✅ BUILD SUCCESS（17:43 min） | `build310-v5.log`，Reactor 16 个模块全部 SUCCESS |
| Ambari 产物 | ✅ 15 个 rpm（557 MB） | `~/work/ambari-env-build/out310/` |
| Ambari Metrics | ✅ `-Pmetrics-rpm -pl ambari-metrics` 打包出 `ambari-metrics-*.rpm` | `build310-metrics.log` |
| ambari-server 内容 | ✅ 604 MB，含 `stacks/BIGTOP/3.6.0` 共 60 个条目 | `rpm -qpl ambari-server-*.rpm \| grep -c stacks/BIGTOP/3.6.0` |
| ambari-agent | ✅ 63 MB x86_64 | `rpm -qip` |
| Bigtop 3.6.0 编译 | ✅ BUILD SUCCESSFUL（rpm，多组件） | `bigtop360-rpm3.log` |
| Bigtop 产物 | ✅ 10 个 rpm（tooling + kafka + zookeeper 全家桶） | `~/work/ambari-env-build/out360rpm/` |
| 安装路径 | ✅ 数据组件装在 `/usr/hdp/3.6.0/...`（kafka 319/322、zookeeper 1652/1653 个文件命中） | `rpm -qpl` |
| rpm 安装测试 | ✅ 纯净 rockylinux:8.10 容器内 `rpm -i` 全部成功 | `rpm -qa` |
| 仓库发布 | ✅ 已发布到 Nexus raw 仓库（ambari310 / bigtop360） | `publish-to-nexus.sh` |
| 仓库安装验证 | ✅ 干净 el8 容器内 `dnf install ambari-server ambari-agent`、`dnf install kafka_3_6_0 zookeeper_3_6_0` 全部成功 | `/tmp/ambari-install.log`、`/tmp/bigtop-install.log` |

## 2. 上游版本事实（先确认"版本组合"确实存在）

| 版本 | 上游 ref | 说明 |
| --- | --- | --- |
| Ambari 3.1.0 | `apache/ambari` 分支 `branch-3.1.0`；**没有 `release-3.1.0` 标签**（截至 2026-12-05） | pom 使用 `${revision}=3.1.0.0-SNAPSHOT`；内置 stack 目录为 `BIGTOP/3.2.0`、`3.3.0`、`3.4.0` |
| Bigtop 3.6.0 | `apache/bigtop` 标签 `rel/3.6.0`（另有分支 `branch-3.6`） | `bigtop.bom` `version = "3.6.0"`；支持 `ubuntu-22.04 / rockylinux-8 / debian-11 / fedora-38` |

注意：上游 Ambari 3.1.0 **自带的是 Bigtop 3.2.0/3.3.0/3.4.0 stack**，并没有 3.6.0；
本仓库的目标组合"Ambari 3.1.0 + Bigtop 3.6.0"依赖团队 fork 中新增的 `BIGTOP/3.6.0` stack。

## 3. 源码来源（修改只落在 fork）

| 仓库 | 分支/提交 | 内容 |
| --- | --- | --- |
| `git@github.com:itongxiaojun/ambari.git` | `trunk` @ `fffc0b8` (`AMBARI-26684: Add BIGTOP 3.6.0 stack support (#4277)`) | Ambari 3.1.0（`revision=3.1.0.0-SNAPSHOT`）+ `stacks/BIGTOP/3.6.0`（31 个文件，`<extends>3.4.0</extends>`，含 cluster-env / hive-site / flink-conf / solr-env / ranger-kms-site / stack_packages.json / repoinfo.xml） |
| `git@github.com:itongxiaojun/bigtop.git` | `bigtop-3.6.0` @ `19670ce`（本次从 `apache/bigtop` 的 `rel/3.6.0` 拉出并推送） | Bigtop 3.6.0 原始发布内容，作为后续打包修复的基线分支 |

本次构建**没有修改 Ambari / Bigtop 源码**，因此 fork 上无需新增提交；`bigtop-3.6.0` 分支是新建基线分支（已 push）。

## 4. 构建环境

| 组件 | 镜像/工具 | 版本 |
| --- | --- | --- |
| Ambari 构建 | `ambari-community-rpm-builder:31`（Rocky 8） | JDK 17 + JDK 8、Maven 3.9.9、Node 22.23.1、Python 3.9/3.11、rpm-build 4.14.3 |
| Bigtop 构建（rpm） | `bigtop360-rpm-builder:el8`（自建，见 Dockerfile） | Rocky 8.10、JDK 8、Gradle 5.6.4、rpm-build 4.14、powertools 仓库 |
| 主机 | Ubuntu 22.04.5 | docker 29.7.2、80 核 / 125G 内存 |

docker 仅做工具链隔离，源码通过 `-v` 挂载，Maven 缓存挂 `~/.m2` 复用。

## 5. 构建命令（已实测）

### 5.0 Ambari Metrics（ambari-metrics 模块）

```bash
docker run --rm -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0="*" \
  -v ~/work/ambari-env-build/ambari:/workspace/ambari -v ~/work/ambari-env-build/.m2:/root/.m2 \
  -w /workspace/ambari ambari310-rpm-builder:el8 /bin/bash -lc '
    mvn -B -Pmetrics-rpm -pl ambari-metrics \
      -Dbuild.os_arch=x86_64 -Dmetrics.package.version=3.1.0.0 \
      -DskipTests -Drat.skip=true -Dcheckstyle.skip=true -Dspotbugs.skip=true package
  '
```

产物：`ambari-metrics/target/rpm/ambari-metrics/RPMS/x86_64/ambari-metrics-3.1.0.0-*.rpm`，构建脚本会收集到
`out310/` 并与 Ambari rpm 一起发布。

### 5.1 Ambari 3.1.0 → rpm

```bash
docker run --rm \
  -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0="*" \
  -v ~/work/ambari-env-build/fork-ambari:/workspace/ambari \
  -v ~/.m2:/root/.m2 \
  -w /workspace/ambari \
  ambari-community-rpm-builder:31 /bin/bash -lc '
    mvn -B clean install package rpm:rpm \
      -pl "!contrib/views/ambari-views-package" \
      -DskipTests -Drat.skip=true -Dcheckstyle.skip=true -Dspotbugs.skip=true \
      -Dmaven.javadoc.skip=true \
      -Dmaven.wagon.http.retryHandler.count=6 -Dmaven.wagon.rto=120000'
```

### 5.2 Bigtop 3.6.0 → rpm（安装前缀 /usr/hdp）

```bash
docker build -t bigtop360-rpm-builder:el8 -f scripts/build/docker/bigtop360-rpm-builder.Dockerfile scripts/build/docker

docker run --rm \
  -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0="*" \
  -v ~/work/ambari-env-build/fork-bigtop:/bigtop -w /bigtop \
  bigtop360-rpm-builder:el8 /bin/bash -lc \
  'gradle --no-daemon -PparentDir=/usr/hdp -PpkgSuffix \
     bigtop-utils-rpm bigtop-select-rpm kafka-rpm zookeeper-rpm'
```

`-PparentDir=/usr/hdp`（旧布局） 会经 `getParentDir()` 拼成 `/usr/hdp/3.6.0` 后作为 `%{parent_dir}` 注入 spec，
因此组件实际落盘为 `/usr/hdp/3.6.0/usr/lib/<component>`、`/usr/hdp/3.6.0/etc/<component>`。

## 6. 产物清单（已校验）

### 6.1 Ambari 3.1.0（`~/work/ambari-env-build/out310`，15 个 rpm）

| 包 | 版本 | 架构 | 大小 |
| --- | --- | --- | --- |
| ambari-server | 3.1.0.0-SNAPSHOT | x86_64 | 604 MB（解包尺寸） |
| ambari-agent | 3.1.0.0-SNAPSHOT | x86_64 | 63 MB |
| ambari-web / ambari-admin / ambari-views / ambari-server-spi | 3.1.0.0-SNAPSHOT | noarch | — |
| ambari-project / ambari-serviceadvisor / ambari-funtest / ambari-contrib-views / ambari-views-{utils,commons} / files / capacity-scheduler | 3.1.0.0-SNAPSHOT | noarch | — |

`ambari-server` 内含 `var/lib/ambari-server/resources/stacks/BIGTOP/3.6.0/`（60 个条目），即 3.1.0 + 3.6.0 组合的关键拼图。

### 6.2 Bigtop 3.6.0（`~/work/ambari-env-build/out360rpm`，10 个 rpm，el8）

| 包 | 版本 | 架构 | /usr/hdp 文件数 |
| --- | --- | --- | --- |
| kafka_3_6_0 | 3.4.1-1.el8 | noarch | 319 / 322 |
| kafka_3_6_0-server | 3.4.1-1.el8 | noarch | init 脚本 |
| zookeeper_3_6_0 | 3.8.4-1.el8 | x86_64 | 1652 / 1653 |
| zookeeper_3_6_0-native | 3.8.4-1.el8 | x86_64 | 24 / 35 |
| zookeeper_3_6_0-server / -rest | 3.8.4-1.el8 | x86_64 | systemd/init 单元 |
| bigtop-utils | 3.6.0-1.el8 | noarch | 辅助包，走 `/usr/lib/bigtop-utils` |
| bigtop-select / bigtop-groovy / bigtop-jsvc | — | — | 辅助包，走 `/usr/lib/bigtop-*` |

安装测试（纯净 `rockylinux:8.10` 容器，`rpm -i --nodeps /out/*.rpm`）：10 个包全部安装成功，
`/usr/hdp/3.6.0/{etc,usr,var}` 目录生成，`/usr/hdp/3.6.0/usr/lib/{kafka,zookeeper,zookeeper-native}` 就位。

> 与 HDP 的差异：Bigtop 的 spec 用 `%{parent_dir}/usr/lib/<component>` 拼路径，
> 所以会多一层 `usr/lib`（`/usr/hdp/3.6.0/usr/lib/kafka`），而原生 HDP 是 `/usr/hdp/3.6.0/kafka`。
> 如需完全对齐 HDP 目录，需要改 spec（属 fork 侧改动）。

## 7. 踩坑与修复（可直接复用到 CI）

| # | 现象 | 原因 | 处理 |
| --- | --- | --- | --- |
| 1 | `ambari-views-package` 打包报 `views-jars does not exist` | `-Pstatic-web` 跳过了 `contrib/views/{files,capacity-scheduler}` 的产物，但 `rpm:rpm` 仍打包 views-package | 不用 `-Pstatic-web`；改用 `-pl '!contrib/views/ambari-views-package'` |
| 2 | `maven-remote-resources-plugin ... Could not acquire lock(s)` | Maven 3.9 + `-T` 并行时该插件并发锁冲突 | 去掉 `-T`，单线程构建 |
| 3 | `Could not transfer artifact ... maven.aliyun.com ... Connect timed out` | 阿里云 Maven 偶发超时（解析到 198.18.x.x 代理地址） | 加 `-Dmaven.wagon.http.retryHandler.count=6 -Dmaven.wagon.rto=120000`，失败后原命令重跑即可续传 |
| 4 | `buildnumber-maven-plugin: ... fatal: detected dubious ownership` | 源码属主是宿主机用户，容器内 root 执行 git 触发 safe.directory 检查 | 容器内 `git config --global --add safe.directory /workspace/ambari`（或注入 `GIT_CONFIG_*` 环境变量） |
| 5 | `bigtop-select-deb` 失败：`cannot read debian/control` | Bigtop 3.6.0 的 `bigtop-packages/src/deb/` 没有 bigtop-select 模板（上游缺口） | 构建脚本自动跳过该 deb；如需 deb 需在 fork 补 `debian/` 模板 |
| 6 | `zookeeper-deb` 失败：`debian/rules build` / `dpkg-source` 启动失败 | 3.6.0 的 zookeeper deb 依赖 C 客户端编译，且 sdeb 状态机在清理不彻底时会跳过 dsc 生成 | 先 `git clean -xdf` 再构建；本次未纳入必选产物 |
| 7 | `flink-deb` 跑了 30+ 分钟未完成 | 该组件走源码编译（flink-table-planner 等），不是简单重打包 | 放弃（已 kill）；重组件建议单独排期 |
| 8 | rpm 配置阶段报 `Cannot run program "sudo"` | Bigtop 的 `toolchain` 任务在配置期执行 `sudo puppet --version` | 镜像内安装 `sudo`（无需 puppet） |
| 9 | `zookeeper-rpm` 报 `Failed build dependencies: cppunit-devel` | cppunit-devel 在 Rocky 8 的 powertools/CRB 仓库 | 镜像内 `dnf config-manager --set-enabled powertools` |
| 10 | spec 的 `BuildRequires: systemd-rpm-macros` 在 el8 无法满足 | 该包名只在 el9 存在，el8 的宏由 systemd 自带 | 镜像内用 assets/systemd-rpm-macros.spec 造 shim 包 |
| 11 | rpm 里 `bigtop-utils`/`bigtop-select` 不在 `/usr/hdp` 下 | 这两个 spec 硬编码 `/usr/lib/bigtop-*`（HDP 同样如此） | 保持现状；如需迁移需改 spec 并同步所有引用 |

## 8. 与 ambari-env 的集成

新增/修改文件：

| 文件 | 作用 |
| --- | --- |
| `scripts/build/versions/ambari-3.1.0_bigtop-3.6.0.env` | 版本组合清单：源码地址/ref、项目目录、产物目录、JDK、Maven 参数 |
| `scripts/build/ambari3/build_3_1_0.sh` | Ambari 3.1.0 构建入口（校验 `BIGTOP/3.6.0` stack、打补丁、mvn rpm/deb、收集产物） |
| `scripts/build/ambari3/common/patches3_1_0.sh` | 3.1.0 线补丁清单（默认空：功能已在 fork） |
| `scripts/build/bigtop3/build_3_6_0.sh` | Bigtop 3.6.0 构建入口（OS→gradle 任务映射、deb/rpm、自动跳过 bigtop-select deb） |
| `scripts/build/bigtop3/common/patches3_6_0.sh` | 3.6.0 线补丁清单（默认空） |
| `scripts/build/docker/ambari310-build-docker.sh` | 宿主机（fireflyer）侧 docker 构建包装，含 safe.directory / wagon 重试 |
| `scripts/build/docker/bigtop360-build-docker.sh` | 宿主机侧 Bigtop 3.6.0 deb/rpm 构建包装 |
| `scripts/build/docker/verify-artifacts.sh` | 产物校验（rpm 元数据、stack 目录、deb 元数据） |
| `scripts/system/init/setup_github_code.sh` | 增加 `/opt/modules/ambari310`（fork trunk）与 `/opt/modules/bigtop360`（fork bigtop-3.6.0）的克隆条目 |
| `README.md` | 增加"上游版本组合"章节与已知限制 |

## 8.5 仓库发布与安装验证（Nexus）

`scripts/build/docker/publish-to-nexus.sh` 会把 rpm 做成 yum 仓库并发布到 Nexus 的 raw 仓库：

- Ambari 3.1.0：`http://192.168.100.103:8081/repository/raw/ambari-env/3.1.0-bigtop-3.6.0/ambari310/`（22 个文件，含 repodata）
- Bigtop 3.6.0：`http://192.168.100.103:8081/repository/raw/ambari-env/3.1.0-bigtop-3.6.0/bigtop360/`（17 个文件，含 repodata）

客户端 repo 配置：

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

`scripts/build/docker/verify-repo-install.sh` 在干净的 `rockylinux:8.10` 容器中验证（已通过）：

```text
ambari: OK        -> ambari-server / ambari-agent 3.1.0.0-SNAPSHOT（依赖自动解析）
bigtop: OK        -> kafka_3_6_0 3.4.1-1.el8、zookeeper_3_6_0 3.8.4-1.el8、bigtop-utils 3.6.0-1.el8
落盘：/usr/lib/ambari-server
      /usr/hdp/3.6.0/{etc,usr,var}
      /var/lib/ambari-server/resources/stacks/BIGTOP/{3.2.0,3.3.0,3.4.0,3.6.0}
```


## 9. 一键复现（build-all.sh）

`scripts/build/host/build-all.sh` 把整条链路代码化，阶段可单独重跑：

```bash
cd ambari-env
./scripts/build/host/build-all.sh              # 全流程
./scripts/build/host/build-all.sh --list       # 列出阶段
./scripts/build/host/build-all.sh --only metrics,bigtop
./scripts/build/host/build-all.sh --skip verify
FORCE=1 ./scripts/build/host/build-all.sh      # 重建镜像/强制重编
```

阶段与产物：

| 阶段 | 动作 | 产物 |
| --- | --- | --- |
| images | 构建 `ambari310-rpm-builder:el8`、`bigtop360-rpm-builder:el8` | 本地 docker 镜像 |
| sources | 克隆 `itongxiaojun/ambari` 的 Plus 分支、`itongxiaojun/bigtop` 的 `bigtop-3.6.0` | `$WORK_ROOT/{ambari,bigtop}` |
| ambari | `mvn install package rpm:rpm`（排除 views-package） | `out310/*.rpm`（15 个） |
| metrics | `mvn -Pmetrics-rpm -pl ambari-metrics ...` | `out310/ambari-metrics-*.rpm` |
| bigtop | `gradle -PparentDir=/usr/hdp -PpkgSuffix ...-rpm` | `out360rpm/*.rpm`（6 个） |
| repo | createrepo_c 生成 repodata | `repo/{ambari310,bigtop360}` |
| publish | 上传 Nexus raw 仓库 | `.../ambari-env/3.1.0-bigtop-3.6.0/` |
| verify | 干净 el8 容器从仓库安装 | `logs/verify.log` |

在 fireflyer 上的实测耗时（m2 缓存已热）：images 3s（层全命中）、sources 80s、ambari 1368s、
metrics 46s、bigtop 17s（产物已存在则跳过）、repo 78s、publish 89s、verify 160s。

`verify` 阶段实测输出：

```text
可用包：ambari-server/ambari-agent 3.1.0.0-SNAPSHOT、ambari-metrics 3.1.0.0-1、
        kafka_3_6_0 3.4.1-1.el8、zookeeper_3_6_0 3.8.4-1.el8
ambari: OK        metrics: OK        bigtop: OK
rpm -qa：ambari-server / ambari-agent / ambari-metrics / bigtop-utils / kafka_3_6_0 / zookeeper_3_6_0
```

### 组件清单注意

默认只构建"从 Apache 二进制包重打包"的组件（`bigtop-utils bigtop-select zookeeper`），保证在干净环境可复现。
`kafka` 在 3.6.0 里是**现场源码编译**（gradle 解析 testRuntimeClasspath 依赖外网 maven），干净环境容易因网络失败；
需要时显式指定并保证外网可达：

```bash
BIGTOP_COMPONENTS="bigtop-utils bigtop-select zookeeper kafka" ./scripts/build/host/build-all.sh --only bigtop
```

## 10. Ambari Plus 补丁移植状态

fork 分支：`itongxiaojun/ambari` 的 `ambari-plus-3.1.0-bigtop-3.6.0`（提交 `e400764`）。
移植脚本：[port_plus_patches_3_6_0.sh](../../scripts/build/ambari3/port_plus_patches_3_6_0.sh)。

| 项 | 结果 |
| --- | --- |
| 补丁在 `release-3.0.0` 上的可应用率 | **23 / 29**（6 个失败均因 `solr_cloud_util_v2.py` 在 3.0.0 与 3.1.0 都不存在） |
| 迁移到 `BIGTOP/3.6.0` 的 stack | 937 个文件 / 36 个服务（含 TRINO、KNOX、ATLAS、OZONE、IMPALA、CELEBORN、HUDI、PAIMON、DOLPHINSCHEDULER、DORIS、REDIS、CLOUDBEAVER、SUPERSET、HUE、NIGHTINGALE 等自研组件） |
| 叠加的 3.6.0 配置 | `cluster-env.xml`、`repoinfo.xml`、`stack_packages.json`、HIVE/FLINK/SOLR/RANGER_KMS 的版本相关配置 |
| Python 资源 | `ambari-common/src/main/python`、`ambari-server/src/main/python`、`stack-hooks`、`custom_actions` 全量搬运 |
| 编译验证 | ✅ BUILD SUCCESS（17:03）；`ambari-server` rpm 内 `stacks/BIGTOP/3.6.0` 共 **1172** 个文件，自研组件全部在包内 |
| 未移植（明确放弃） | Java/pom 核心改动（`ExecutionCommand` / `Configuration` / `AmbariManagementControllerImpl` / `StageUtils` / 多个 pom）：3.1.0 已大幅重构（Jackson 注解、python39 依赖、更新版 rpm 插件），强合并会破坏编译；6 个依赖 `solr_cloud_util_v2.py` 的补丁 |


## 12. 重组件构建（hadoop / hive / hbase / spark ...）

Bigtop 3.6.0 共 19 个组件，按构建代价分三档：

| 档位 | 组件 | 构建方式 | 参考耗时 |
| --- | --- | --- | --- |
| 轻量（默认集） | bigtop-utils、bigtop-select、zookeeper | 二进制包重打包（zookeeper 额外编译 C 客户端） | 1~7 min |
| 中量 | bigtop-groovy、bigtop-jsvc、kafka、flink、livy、zeppelin、airflow | 二进制重打包或源码编译（kafka/flink 需现场编译，依赖外网 maven） | 5~40 min |
| 重量 | hadoop(3.4.3)、hive(4.0.1)、hbase(2.6.5)、spark(3.5.8)、tez(0.10.5)、solr(8.11.4)、phoenix(5.3.0)、alluxio(2.9.6)、ranger(2.8.0) | 完整源码编译（hadoop 含 native 库，需 protobuf/cmake/fuse/lzo/snappy） | hadoop 约 40~90 min，其余 15~60 min |

构建前需要给镜像补齐 Maven 3.8.6 与 Hadoop 依赖（已固化在 `bigtop360-rpm-builder.Dockerfile`）：
el8 自带 maven 3.5.4 太旧；Hadoop 还要 `fuse-devel/snappy-devel/lzo-devel/protobuf/cmake`，
并把 Maven 指向阿里云镜像（`assets/maven-settings-aliyun.xml`）避开 repo.maven.apache.org 的 TLS 抖动。

**Hadoop native 还需要 Boost ≥ 1.72**（libhdfspp 的 `find_package(Boost 1.72 REQUIRED date_time)`），
而 el8 自带 boost 1.66 → 镜像内源码编译 Boost 1.83 到 `/usr/local/boost` 并导出 `BOOST_ROOT`。
缺 Boost 时表现为：

```text
CMake Error ... Could NOT find Boost (missing: Boost_INCLUDE_DIR date_time)
(Required is at least version "1.72.0")
... hadoop-hdfs-native-client: cmake-compile ... CMake failed with error code 1
```

Hadoop 构建实测：**BUILD SUCCESSFUL，1h20m**，产出 25 个主子包（hadoop/hdfs/yarn/mapreduce/libhdfs/libhdfspp/client/kms/…），
`hadoop_3_6_0` 主包 239 个文件落在 `/usr/hdp/3.6.0`；已发布到 Nexus，干净容器 `dnf install hadoop_3_6_0-client` 通过，
落盘 `/usr/hdp/3.6.0/usr/lib/{hadoop,hadoop-hdfs,hadoop-mapreduce,hadoop-yarn}`。

构建过程中修的两个问题（都已固化）：
1. GCC 8 下 libhdfspp 用 `std::filesystem` 未链接 `libstdc++fs` → 在 fork 的
   `bigtop-packages/src/common/hadoop/patch0-hadoop-gcc8-stdcxxfs.diff` 里注入 `link_libraries(stdc++fs)`，
   已提交并推送（`itongxiaojun/bigtop` `bigtop-3.6.0` @ `64c2acc`）。
2. 新增 patch 后必须删掉 `build/<component>` 重建：Gradle 的 tar/SOURCES 任务会命中缓存，
   否则 patch 不会进入 `rpm/SOURCES`（表现为日志里 `Patch #0` 仍是旧补丁）。

Hadoop 构建命令：

```bash
docker run --rm --name bigtop360-hadoop \
  -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0="*" \
  -v ~/work/ambari-env-build/fork-bigtop:/bigtop -w /bigtop \
  bigtop360-rpm-builder:el8 /bin/bash -lc '
    gradle --no-daemon -PparentDir=/usr/hdp -PpkgSuffix -Dbuildwithdeps=true hadoop-rpm
  '
```

或走一键脚本（只跑 bigtop 阶段）：

```bash
BIGTOP_COMPONENTS="hadoop" BIGTOP_BUILD_WITHDEPS=true ./scripts/build/host/build-all.sh --only bigtop
```


## 13. Jenkins 流水线（按组件拆分）

Jenkins：<http://192.168.100.103:8089/>（8080 被 chequ-site 占用，按指南避让到 8089），
用户 `admin`，口令在 `/opt/bigtop-ci/jenkins-admin-password`。

组件 Job 一览（每个组件一个独立 Job，共 19 个）：

```
Bigtop-3.6.0-hadoop      Bigtop-3.6.0-hive       Bigtop-3.6.0-hbase
Bigtop-3.6.0-phoenix     Bigtop-3.6.0-tez        Bigtop-3.6.0-spark
Bigtop-3.6.0-ranger      Bigtop-3.6.0-solr       Bigtop-3.6.0-flink
Bigtop-3.6.0-alluxio     Bigtop-3.6.0-zeppelin   Bigtop-3.6.0-livy
Bigtop-3.6.0-airflow     Bigtop-3.6.0-zookeeper  Bigtop-3.6.0-kafka
Bigtop-3.6.0-bigtop-utils Bigtop-3.6.0-bigtop-select
Bigtop-3.6.0-bigtop-groovy Bigtop-3.6.0-bigtop-jsvc
```

另外 4 个辅助 Job：

| Job | 作用 |
| --- | --- |
| `Bigtop-3.6.0-rpm` | 参数化单组件（COMPONENT 下拉，19 选 1），临时验证用 |
| `Bigtop-3.6.0-rpm-all` | 批量顺序构建（默认 `hive hbase phoenix tez spark ranger`），单组件失败不中断，统一归档 |
| `Ambari-3.1.0-rpm` | Ambari 3.1.0 + BIGTOP/3.6.0 stack 的 rpm |
| `Ambari-Metrics-3.1.0-rpm` | `-Pmetrics-rpm -pl ambari-metrics` |

发布方式（幂等，创建/更新）：

```bash
cd scripts/build/jenkins
./publish-jobs.sh            # 发布全部 Job（含 19 个组件 Job）
./publish-jobs.sh Bigtop-3.6.0-hive   # 只更新匹配的 Job
```

触发方式：

```bash
cd scripts/build/jenkins
./trigger.sh Bigtop-3.6.0-hive                       # 单组件
./trigger.sh --all "hive hbase phoenix tez spark ranger"   # 依次触发
```

关键点（踩过）：Jenkins 容器里 `JENKINS_HOME=/var/jenkins_home`，宿主机上是 `/opt/jenkins_home`；
Job 里 `docker run -v "$WORKSPACE":/bigtop` 会挂到宿主机不存在的路径（空目录），
表现为 `Task 'xxx-rpm' not found in root project 'bigtop'`。流水线里统一做了路径换算：

```sh
WS_HOST=$(echo "$WORKSPACE" | sed 's|^/var/jenkins_home|/opt/jenkins_home|')
docker run ... -v "$WS_HOST":/bigtop ...
```

冒烟验证：`Bigtop-3.6.0-bigtop-utils` #2 **SUCCESS**，归档 `output/bigtop-utils/noarch/bigtop-utils-3.6.0-1.el8.noarch.rpm`。

### 组件 Job 的依赖处理：先编依赖、已编译则跳过（2026-12-06）

原来组件流水线用 `-Dbuildwithdeps=true` 触发 Gradle 的隐式依赖链：`Bigtop-3.6.0-spark` #2
在全新的 workspace 里把 hadoop 整条链重编了一遍（1h50m），最后因为 hadoop `shelldocs`
下载 `archive.apache.org` 的 yetus 失败而红掉；而宿主机上 hadoop/zookeeper 等其实早已编译好。

现在每个组件 Job（`Bigtop-3.6.0-<component>`，模板 `scripts/build/jenkins/pipelines/bigtop-component-rpm.template`）
多了一个 **Ensure dependencies** 阶段：

1. 依赖关系按 `bigtop.bom` 的 `dependencies` 展开成传递闭包，例如
   `spark → bigtop-utils → bigtop-groovy / bigtop-jsvc → zookeeper → hadoop`；
2. 先在 `DROP_DIR`（`/opt/ci-cache/artifacts/bigtop360`）里探测依赖状态，一个容器内一次探完：
   - `OK`：已有主包，且包内落盘前缀与 `PARENT_DIR` 一致 → **跳过，不重编**；
   - `MISMATCH`：有 rpm 但是 `/usr/hdp`、`/usr/bigtop` 另一种前缀编的 → 按当前 `PARENT_DIR` 重编；
   - `MISSING`：没有 rpm → 补编，编完立即投放 `DROP_DIR` 并清掉 `build/<component>`；
3. 目标组件固定用 `-Dbuildwithdeps=false`，不再让 Gradle 顺手把依赖链再编一遍。

新增参数：

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `WITH_DEPS` | `true` | 先确保依赖已编译（已编译则跳过） |
| `FORCE_DEPS` | `false` | 依赖即使已编译也强制重编（切 `PARENT_DIR` 或改依赖补丁后用） |

实测（2026-12-06 15:35，`PARENT_DIR=/usr/bigtop`）：spark 的 5 个依赖全部探测为 `OK` 并跳过，
Job 只会编 spark 本身。

> 顺带修掉同步 Job 的 fetch 写法：`git fetch origin branch:refs/remotes/origin/branch` 在缓存
> remote-tracking ref 损坏时会报 `cannot lock ref ... unable to resolve reference`；改为
> `git fetch --depth=1 --force origin <branch>` + `git reset --hard FETCH_HEAD`。
> 缓存已更新到 `a273dde`（含 SparkR `R CMD build/check --no-manual` 补丁）。

> 备注：`DROP_DIR` 里的 `bigtop-select-3.6.0-1.el8.noarch.rpm` 仍是早期 `/usr/hdp` 前缀编的
> （spark 的 spec 不依赖它，不影响本次 spark 构建）；发布/安装验证前需要单独重编一次
> `Bigtop-3.6.0-bigtop-select`（`FORCE_DEPS=true` 或直接对该 Job 触发）。

**本次结果（2026-12-06 15:36）**：spark 在宿主机容器里按
`-PparentDir=/usr/bigtop -Dbuildwithdeps=false spark-rpm` 编译成功（`BUILD SUCCESSFUL in 1h 54m`），
产出 11 个 rpm（主包 `spark_3_6_0-3.5.8-1.el8.noarch.rpm`，255 MB），已投放到
`/opt/ci-cache/artifacts/bigtop360`；`rpm -qpl` 校验落盘前缀为 `/usr/bigtop/3.6.0/`。
改后的组件流水线也已通过 Jenkins 的 `pipeline-model-converter/validate`（Declarative 语法校验）。

> 发布注意：这批包是 `/usr/bigtop` 布局，`Bigtop-3.6.0-publish-nexus` 的 `NEXUS_ROOT_PATH`
> 应显式指定 `ambari-env/3.1.0-bigtop-3.6.0-usr-bigtop/bigtop360`，不要混进旧的
> `ambari-env/3.1.0-bigtop-3.6.0/bigtop360`（那里面是 `/usr/hdp` 前缀的历史包）。



### 安装前缀统一（默认 /usr/bigtop）

所有 Bigtop 构建入口统一用变量 `BIGTOP_PARENT_DIR`，**默认 `/usr/bigtop`**：

| 位置 | 说明 |
| --- | --- |
| `scripts/build/versions/ambari-3.1.0_bigtop-3.6.0.env` | `BIGTOP_PARENT_DIR` 默认 `/usr/bigtop` |
| `scripts/build/bigtop3/build_3_6_0.sh` | 读 `BIGTOP_PARENT_DIR` |
| `scripts/build/host/build-all.sh` / `build-components.sh` | 同名环境变量 |
| `scripts/build/bigtop{,3}/.../build_bigtop_all.sh` | 原先硬编码 `-PparentDir=/usr/bigtop`，现改为 `${BIGTOP_PARENT_DIR}` |
| Jenkins `Bigtop-3.6.0-*` Job | 参数 `PARENT_DIR` 默认 `/usr/bigtop` |

实测（Jenkins `Bigtop-3.6.0-bigtop-select` #6）：`-PparentDir=/usr/bigtop`，产物包含 `/usr/bigtop/3.6.0`，`/usr/hdp` 计数为 0。

切回 `/usr/hdp` 只需覆盖变量：

```bash
BIGTOP_PARENT_DIR=/usr/hdp ./scripts/build/host/build-components.sh hadoop
# Jenkins：构建时 PARENT_DIR=/usr/hdp
```

> 注意：Nexus 上已发布的 rpm（hadoop/zookeeper/kafka 等）是按 `/usr/hdp` 编的，切到 `/usr/bigtop` 后需要重新编译并重新发布。

仓库里所有 Bigtop 构建入口现在统一用变量 `BIGTOP_PARENT_DIR`，默认 `/usr/hdp`：

| 位置 | 说明 |
| --- | --- |
| `scripts/build/bigtop3/build_3_6_0.sh` | 读 `BIGTOP_PARENT_DIR`（默认 `/usr/hdp`） |
| `scripts/build/host/build-all.sh` | `BIGTOP_PARENT_DIR` 环境变量 |
| `scripts/build/host/build-components.sh` | 同上 |
| `scripts/build/bigtop{,3}/{el7,el8,ub2204,ky10-x86}/build_bigtop_all.sh` | 原先硬编码 `-PparentDir=/usr/bigtop`，已改为 `${BIGTOP_PARENT_DIR}`，默认 `/usr/hdp` |
| Jenkins `Bigtop-3.6.0-*` Job | 参数 `PARENT_DIR` 默认 `/usr/hdp` |

如需改回 Bigtop 原生前缀，只改一个变量即可（无需改代码）：

```bash
BIGTOP_PARENT_DIR=/usr/bigtop ./scripts/build/host/build-components.sh hadoop
# Jenkins：构建时把 PARENT_DIR 设为 /usr/bigtop
```


## 13. 全组件重编（parentDir=/usr/bigtop）

按 Bigtop 依赖顺序逐个编译，安装前缀改为 **/usr/bigtop**（包内路径 `/usr/bigtop/3.6.0/...`）：

```bash
COMPONENTS="bigtop-utils bigtop-groovy bigtop-jsvc zookeeper hadoop hbase hive phoenix tez spark ranger" \
BIGTOP_PARENT_DIR=/usr/bigtop ./scripts/build/host/build-components.sh
```

依赖顺序依据 `bigtop.bom` 的 `dependencies`：

```
bigtop-utils → bigtop-groovy / bigtop-jsvc → zookeeper → hadoop
            → hbase → hive → phoenix → tez → spark → ranger
```

**关键坑（已固化到脚本）**：切换 `parentDir`（或新增 patch/spec）后，`xxx-rpm` 任务看到既有产物会直接
`Nothing to do. Exiting...`，导致收集到旧前缀的包。`build-components.sh` 因此在每个组件构建前先执行
`rm -rf build/<c> output/<c>` 强制重编；否则会出现"编译成功但 rpm 里还是 /usr/hdp 路径"的假象。

产物：`$WORK_ROOT/out360rpm-bigtop/`（默认 `/usr/bigtop` 布局）。
Nexus 统一发布路径：`http://192.168.100.103:8081/repository/raw/ambari-env/3.1.0-bigtop-3.6.0-usr-bigtop/{ambari310,bigtop360}/`


### Nexus 作为统一来源（依赖下载 + 产物发布）

**依赖下载**（Jenkins 里所有 Bigtop rpm 构建）：

| 依赖类型 | 来源 | 验证 |
| --- | --- | --- |
| Maven 依赖/插件 | `http://192.168.100.103:8081/repository/maven-public/`（镜像内置 settings.xml） | zookeeper 构建日志 `Downloading from nexus` 共 1436 次 |
| Apache 源码包（hadoop/hive/zookeeper…） | `http://192.168.100.103:8081/repository/apache-archive/`（Nexus raw 代理 archive.apache.org/dist） | 日志 `Download ... repository/apache-archive//zookeeper/...`，`archive.apache.org` 命中 0 |
| RPM 运行时依赖 | Nexus 上的 `ambari310-el8` / `bigtop360-el8` yum 仓库，或 raw 仓库 repodata | `dnf install` 验证通过 |

实现方式：
- `bigtop.bom` 支持环境变量覆盖（fork 提交 `6fc173a`）：
  `BIGTOP_APACHE_MIRROR` / `BIGTOP_APACHE_ARCHIVE` → 指向 Nexus `apache-archive`。
- Jenkins 流水线在 `docker run` 时注入上述两个环境变量，构建镜像里预置指向 Nexus 的 `settings.xml`。

**产物发布**：

```
组件 Job → 投放 /opt/ci-cache/artifacts/bigtop360 → 触发 Bigtop-3.6.0-publish-nexus
        → createrepo（镜像内置 createrepo_c）→ 上传 Nexus raw → 校验 repomd
```

- 发布 Job：`Bigtop-3.6.0-publish-nexus`（参数 DROP_DIR / NEXUS_URL / NEXUS_ROOT_PATH）
- 仓库地址：`http://192.168.100.103:8081/repository/raw/ambari-env/3.1.0-bigtop-3.6.0/bigtop360/`
- 实测：zookeeper 构建后投放 4 个 rpm，发布 Job #9 **SUCCESS**（上传 13 个文件，repomd 200，仓库内 rpm 6 个）

**期间修掉的问题**：
1. 流水线里 `find ... -exec cp {} DIR/ \;` 在 Groovy 字符串中是非法转义 → 改为 `-print0 | xargs -0 -I{} cp`。
2. `find -exec ... {} DIR/ +` 语法非法（`{}` 必须是 `+` 前最后一个参数）→ 同上改 xargs。
3. 发布时容器内临时 `dnf install createrepo_c` 太慢/依赖外网 → 内置进 `bigtop360-rpm-builder:el8`。
4. 源码缓存 Job 的 fetch refspec 没更新到最新提交 → 改为 `git fetch --depth=1 && git reset --hard FETCH_HEAD`。


### 全组件重编过程中的修复（已固化）

在 `/usr/bigtop` 布局下重编全部组件时，逐个踩到并修掉：

| 组件 | 现象 | 修复 |
| --- | --- | --- |
| hadoop | GCC8 下 libhdfspp `std::filesystem` 链接失败 | bigtop 分支补丁 `patch0-hadoop-gcc8-stdcxxfs.diff`（已推送 `64c2acc`） |
| tez | `tez-ui` 的 bower 报 `bower ESUDO Cannot be run with sudo` | bigtop `tez/do-component-build` 传 `-Dallow-root-build=--allow-root=true`（已推送 `7461207`） |
| spark | enforcer 要求 Maven ≥ 3.9.6；SparkR 需要 R 与 knitr；**只装 knitr 时 `R CMD build` 重建 `sparkr-vignettes.Rmd` 会失败**（`there is no package called 'rmarkdown'`，随后一连串 `object 'EVAL_CHUNK' not found`），`:spark-rpm` 失败并带红依赖它的组件 Job | 镜像内装 Maven 3.9.9 + EPEL 的 R 4.5.3 + CRAN `knitr`/`rmarkdown`/`e1071` + pandoc 3.1.11（见下节） |
| ranger | `plugin-kylin` 依赖的 `org.roaringbitmap:RoaringBitmap:0.7.36-os-kylin-r1` 不在 central/aliyun/Nexus；storm 插件需要 Clojars 的 `ring-cors` | ① bigtop `ranger/do-component-build` 用 `-pl "!plugin-kylin,!ranger-kylin-plugin-shim"` 跳过（已推送 `37f11d4`）② Nexus 新建 `clojars` maven proxy 并加入 `maven-public` 组（`ring-cors` 已可 200 获取） |

### SparkR vignette 依赖缺失：`Bigtop-3.6.0-livy` 失败定位（2026-12-06）

`Bigtop-3.6.0-livy` #2（`http://192.168.100.103:8089/job/Bigtop-3.6.0-livy/2/console`）红在 `gradle :spark-rpm`：
livy 的 rpm 构建依赖 spark，流水线用 `-Dbuildwithdeps=true`，所以先编 spark；失败点是 Spark 源码里
`dev/make-distribution.sh --r` → `R/install-dev.sh` 的 `R CMD build`（重建 SparkR vignette）：

```
+ /usr/bin/R CMD build .../spark-3.5.8/R/pkg
* creating vignettes ... ERROR
--- re-building 'sparkr-vignettes.Rmd' using rmarkdown
Error: processing vignette 'sparkr-vignettes.Rmd' failed with diagnostics:
there is no package called 'rmarkdown'
Error in eval(x, envir = envir) : object 'EVAL_CHUNK' not found     ← 重复 N 次
...
Error: Vignette re-building failed.
RPM build errors: error: Bad exit status from /var/tmp/rpm-tmp.PYP6qw (%build)
> Task :spark-rpm FAILED
```

根因链（逐条实测确认）：

1. `bigtop360-rpm-builder:el8` 只装了 `knitr`（镜像 history 最后一条是 `install.packages("knitr")`），没有 `rmarkdown`；
   SparkR vignette 声明的引擎是 `knitr::rmarkdown`，引擎起不来 `R CMD build` 直接失败。
2. `object 'EVAL_CHUNK' not found` 是**连带症状**：`EVAL_CHUNK` 由 vignette 第一个 chunk 定义，
   引擎跑不通就一路未定义，与 knitr 版本无关（实测 `knitr 1.52 / evaluate 1.0.5` 可以通过）。
3. 补 `rmarkdown` 后还缺 `pandoc`：`rmarkdown::html_vignette` 渲染必需，R 包不自带。
4. 再往后 vignette 真正跑 Spark 时，`e1071::skewness` 会让 R worker 报
   `requireNamespace("e1071", quietly = TRUE) is not TRUE`。

修复：`scripts/build/docker/bigtop360-rpm-builder.Dockerfile` 末尾的 SparkR 段改为安装
`rmarkdown` + `e1071` + `pandoc 3.1.11`，并去掉原来“降级 knitr 1.40 / evaluate 0.20”的错误处理。
重建镜像后核对：`knitr 1.52 / rmarkdown 2.32 / e1071 1.7.17 / pandoc 3.1.11`；在容器内用同一份
`spark-3.5.8/R/pkg` 源码跑 `R CMD build` 已通过（`* creating vignettes ... OK` → `SparkR_3.5.8.tar.gz`）。

验证（2026-12-06 18:15 起）：

- spark 侧：修复后的镜像上 `Bigtop-3.6.0-spark` 已能跑过 `R CMD build`，日志出现
  `* building 'SparkR_3.5.8.tar.gz'`（vignette 重建通过），随后进入 `R CMD check --as-cran`；
  `/opt/ci-cache/artifacts/bigtop360` 中已有 `spark_3_6_0-*.rpm`（含 `spark_3_6_0-sparkr-3.5.8`）。
- livy 侧：`Bigtop-3.6.0-livy`
  [#9](http://192.168.100.103:8089/job/Bigtop-3.6.0-livy/9/console) **SUCCESS**
  （`BUILD SUCCESSFUL in 26m 46s`，产出 `livy_3_6_0-0.9.0-1.el8.noarch.rpm`，84MB）。
  日志显示依赖 `bigtop-utils / zookeeper / hadoop / spark` 全部命中 `DROP_DIR`
  已编译 rpm 后跳过，只编 livy 本身。

流水线随后调整为：目标组件固定 `-Dbuildwithdeps=false`；`WITH_DEPS=true` 时依赖优先复用
`DROP_DIR` 里已编译的 rpm（缺了才补编），因此 livy Job 变绿是两件事共同作用的结果——
本节的 SparkR 镜像依赖修复（spark rpm 能产出）+ `analysis/2026-12-06-ci-fix.md` 里的
网络 / 仓库 / Ivy 配置修复（依赖能下载）。

Nexus 作为统一来源的配置（`http://192.168.100.103:8081/`）：

- maven：`maven-public` 组包含 `maven-central`、`maven-aliyun`、`repository.jboss.org`、`clojars`；镜像里 `/root/.m2/settings.xml` 把 `central` 指向该组
- 组件源码包：`apache-archive` raw proxy（`archive.apache.org/dist`），bigtop 支持 `BIGTOP_APACHE_MIRROR` / `BIGTOP_APACHE_ARCHIVE` 环境变量指向它
- 编译产物：发布到 `raw/ambari-env/3.1.0-bigtop-3.6.0-usr-bigtop/{ambari310,bigtop360}/`

## 11. 后续 TODO

1. **Plus 功能迁移（已完成 stack 侧）**：自研组件已迁到 `BIGTOP/3.6.0`（见第 10 节）；剩余是 Java/pom 侧改动与 6 个 `solr_cloud_util_v2.py` 相关补丁，需按 3.1.0 的重构后代码重写。
2. **Bigtop deb 缺口**：`bigtop-select`、`zookeeper` 的 deb 打包需要在 `itongxiaojun/bigtop` 的 `bigtop-3.6.0` 分支补齐（补 `debian/` 模板或修 sdeb 流程）。
3. **重组件**：hadoop/hive/hbase 等需要专门机器与时间窗口，建议在 CI 侧排队构建。
4. ~~产物发布~~：已完成（见 8.5，Nexus raw 仓库 + 安装验证）；后续可在 Nexus 中改为正式的 yum hosted 仓库并加 gpg 签名。

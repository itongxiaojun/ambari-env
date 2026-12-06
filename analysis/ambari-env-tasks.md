# ambari-env 任务与任务关系分析

> 分析对象：`itongxiaojun/ambari-env`（master @ e8923f9，2026-06-22）
> 代码性质：**不是大数据平台本体，而是 Ambari Plus 3.0.1 的“构建/部署环境工程”**——由 shell 脚本 + docker-compose + 补丁集构成的一条离线构建流水线。

## 1. 分层结构

| 层 | 目录 | 职责 |
| --- | --- | --- |
| L1 容器编排 | `docker-compose.yaml`、`run.sh` | 起 `nexus` 私服 + 5 个构建节点容器 |
| L2 节点初始化 | `scripts/master*.sh`、`scripts/slave.sh`、`scripts/system/init*` | 换源、装工具链、拉源码、起 sshd |
| L3 编译构建 | `scripts/build/*` | Ambari 2.x/3.x、Bigtop 1.x/3.x、Infra、Metrics 编译打包 |
| L4 补丁集 | `scripts/build/**/patch*` | 55+ 个 `.diff`，按发布版本分批 |
| L5 裸机部署 | `no_docker_scripts/`、`scripts/system/init-no-docker/` | 不用 Docker 的集群初始化与 Ambari 安装 |
| L6 周边插件 | `plugin/`、`common/` | IoTDB、FreeIPA、Nexus 用 Maven/Gradle/YUM 配置 |

## 2. 任务清单

### 2.1 L1 — 环境编排任务

| 任务 | 入口 | 说明 |
| --- | --- | --- |
| 启动框架 | `run.sh` | `mkdir common/data/nexus-data` → `chmod 777 common` → `docker-compose up -d` |
| Nexus 缓存私服 | compose `nexus` | nexus3:3.69.0，入口 `add_proxy.sh`，健康检查看 `.lock` 文件 |
| 构建节点 | compose `rocky8 / ubuntu22 / kylin10 / kylin10-arm` | 各挂载 `./scripts:/scripts`、`./common/conf:/opt/modules/conf`，入口为对应 `master_*.sh` |

节点 IP 固定：nexus .2、rocky8 .8、ubuntu22 .9、kylin10 .10、kylin10-arm .11（centos1-4 已注释）。

### 2.2 L2 — 节点初始化任务（以 master.sh 为准，按执行顺序）

| # | 任务 | 脚本 | 产出 |
| --- | --- | --- | --- |
| 1 | 系统换源 + 基础包 | `system/init/init_env.sh` 或 `<distro>/init_env.sh` | `/etc/yum.repos.d/*.repo` 指向 Nexus，`.lock` 标记 `/var/lib/init/.lock` |
| 2 | 装 JDK | `setup_jdk.sh`（kylin 另有 `init_openssl.sh`） | `/opt/modules/jdk1.8.0_202`、`jdk-17.0.2` |
| 3 | 装 Maven + 注入 settings | `setup_mvn.sh` + `before/maven/load_settings.sh` | Maven 3.8.4，settings 镜像改指 Nexus |
| 4 | 装 Gradle + init.gradle | `setup_gradle.sh` + `before/gradle/load_settings.sh` | Gradle 5.6.4，仓库指 `172.20.0.2:8081` |
| 5 | 装 Ant/Ivy | `setup_ivy_ant.sh` | Ant 1.10.12、Ivy 2.5.0 |
| 6 | 拉上游源码 | `setup_github_code.sh` | `/opt/modules/{ambari,ambari3,ambari-metrics,bigtop,ambari-infra}`（经 `ghfast.top` 代理，分支：branch-2.8.0 / branch-3.0.0 / release-3.2.0 / master） |
| 7 | 编译环境 | `setup_build_env.sh` | rpm-build、devtoolset、CMake 3.30 等 |
| 8 | Python 虚拟环境 | `setup_virtual_env.sh` | Python 3.7.12 + `hadoop_py37` |
| 9 | R 环境 | `setup_r_env.sh`（generic/rocky8/ubuntu2204 各一份） | R 4.4.2 + CRAN 包（供 Bigtop 的 R 组件） |
| 10 | 登记主机 | `util/write_ip.sh` | 追加 `hostname@ip` 到 `scripts/.init_done` |
| 11 | 起 ssh 服务 | `/usr/sbin/sshd -D` | 容器常驻 |

`slave.sh` = `init_env + setup_jdk + setup_build_env + write_ip + sshd`，用于从节点（被注释的 centos2/3）。

差异：`master.sh`（CentOS7 基线）、`master_rocky8.sh`、`master_ubuntu22.sh`、`master_kylin10.sh`、`master_kylin10_arm.sh` 只替换第 1/7/8/9 步的发行版专用脚本，顺序一致。

### 2.3 L3 — 编译构建任务

| 任务 | 入口 | 步骤 | 产物 |
| --- | --- | --- | --- |
| Ambari 2.x（1.0.x 线） | `build/ambari/build_ambari_all.sh` | 依次 `build.sh`、`build1_0_1..1_0_7.sh` 只打补丁 → 最后统一 `mvn -T 16 install package rpm:rpm`（devtoolset-7 + `-Preplaceurl`） | `/data/rpm-package/ambari` |
| Ambari 3.x（2.x 线） | `build/ambari3/build.sh` 按 `/etc/os-release` 分发 → `{el7,el8,kylinv10,kylinv10arm,ub2204}/build_ambari_all.sh` | `git checkout .` 重置 → 应用 `ambari3/common/patches.sh`（30 个补丁）→ JDK17 → `mvn ... rpm:rpm` 或 `jdeb:jdeb` | `rpm-package/ambari3` 或 `deb-package/ambari3` |
| Bigtop 1.x | `build/bigtop/build_bigtop_all.sh` | `build.sh`、`build1_0_1..1_0_7.sh` → `gradle` 编译 32 个组件目标 | `rpm-package/bigtop/<component>` |
| Bigtop 3.x | `build/bigtop3/<distro>/build_bigtop_all.sh` | **复用** bigtop 1.0.x 全部补丁脚本 → 再叠 `build2_0_0.sh`、`build2_1_0.sh` → `gradle` 编译同 32 个组件 | 同上 / deb 目录 |
| Ambari Infra | `build/ambari-infra/build.sh` | 4 个补丁（自实现 patch 函数，`patch -p1`）→ 按系统 `make rpm` / `make deb` | infra 包 |
| Ambari Metrics | `build/ambari-metrics/build.sh` | 1 个补丁 → 检查 `ambari-download-tar/*.tar.gz`（缺则报错退出，提示手工下载 hadoop/hbase/grafana/phoenix 包）→ `mvn -Dbuild-rpm` / `-Dbuild-deb` | metrics 包 |
| 一键构建 | `build/onekey_build.sh` | 依次 ambari_all → bigtop_all → infra → metrics | 全量（**当前无调用方，孤儿脚本**） |

### 2.4 L4 — 补丁任务（版本叠加）

| 版本线 | Ambari 补丁 | Bigtop 补丁 | 主题 |
| --- | --- | --- | --- |
| 1.0.0 | 4（含汉化 `patch1-CONVERT-CN` 默认注释） | 7 + child_patch 8 | bower/镜像、编译修复 |
| 1.0.1 | 2 | 2 | 新增 Sqoop、Ranger |
| 1.0.2 | 1 | 2 | Redis 集群、BOM/选择器 |
| 1.0.3 | 4 | 3 | Redis 优化、DolphinScheduler、npm 镜像 |
| 1.0.4 | 2 | 2 | Doris、主题修复 |
| 1.0.5 | 11 | 7 | 监控栈（nightingale/categraf/victoriametrics/cloudbeaver）、Ozone、Impala、Celeborn |
| 1.0.6 | 4 | 2 | Trino、Hudi、Paimon、Redis 修复 |
| 1.0.7 | 5 | 3 | 版本升级、Atlas、Superset |
| 2.0.0（ambari3/bigtop3） | 2 | 1 | 全家桶基线、发行版支持升级 |
| 2.1.0 | 4 | 2 | Debian 支持、Hadoop deb |
| 2.2.0 | 2 | 无 | Kylin V10 适配 |
| 2.2.1 | 12 | 无 | **Kerberos 全面打通**（Kafka/Solr/Hive/HCat/Atlas/Livy/Trino/Hudi/Paimon/Celeborn/Ranger/Doris/ZK/HA）+ Views 编译 |
| 2.2.2 | 6 | 无 | Alluxio、Hue 4.11、Knox 架构优化、Ranger 流水线 |
| 2.2.3 | 3 | 无 | 优化首屏、Knox、**FreeIPA 组件** |

补丁执行统一走 `scripts/util/apply_patch.sh <项目路径> <补丁>`：先 `git apply --reverse --check` 判重（幂等），再 `git apply --check` 正向校验，失败时若报 “does not exist/not found” 视为新增文件而**静默跳过**。

### 2.5 L5 — 裸机部署任务

两条并行路线：

1. `no_docker_scripts/`（手工顺序执行，镜像/验证用）
   - `install_yum_repo.sh`：在最小 IP 节点起 nginx + createrepo 做本地 YUM 源
   - `install_no_pass.sh`：sshpass 互信/免密（`MACHINES` 硬编码 centos1/2/3）
   - `install_mariadb.sh`：在“服务端”装 MariaDB 10.11 并建 ambari 库，客户端只装 client（远端 `ssh "$(declare -f fn); fn"` 执行）
   - `install_ntp_sync.sh`：chrony 对时，服务端/客户端分离
   - `install_ambari.sh`：装 MySQL Connector/J → 建 ambari 用户/库 → `ambari-server setup`（expect 自动应答）→ server 节点装 server，各节点装 agent
   - `file_sync.sh`：按 `.init_done` 主机列表并发 `scp -r` 同步目录
   - `setup_jdk.sh` / `setup_clang_env.sh`：裸机工具链（含 LLVM/Clang 自编译）
   - `aarch64/0..7 + final.sh + ambari-server-build.sh`：Kylin V10 ARM64 单机顺序脚本（分区挂 /data → 依赖 → OpenSSL 限 TLS1.2 → R → JDK → Maven → Gradle → Ambari 编译）
2. `scripts/system/init-no-docker/init_{rocky8,ubuntu22,kylin10_sp3_x86}_no_docker.sh`（1400~1600 行的单文件初始化器，`main()` 顺序固定）
   - 校验 root/发行版 → 建目录 → 配镜像源 → 装依赖 → 系统基线 → JDK/CMake/Clang/Maven/Trino 工具链/Gradle/Ant-Ivy/PhantomJS/Miniconda → Superset 构建缓存 → Doris GCC 工具链/thirdparty/缓存 → Impala 构建环境 → git 代理 → 写 profile → clone 源码 → R → Python3.7 → 复验

### 2.6 L6 — 周边插件任务

| 任务 | 文件 | 说明 |
| --- | --- | --- |
| IoTDB 单机 | `plugin/iotdb/docker-compose.yaml` + `download-docker-compose.sh` | apache/iotdb 1.3.2-standalone，6667/10740/31999，独立网段 172.30.0.0/24 |
| FreeIPA 容器化 | `plugin/freeipa-server-docker/`（compose + `.env`） | host 网络，`ipa-server-install --unattended`，供 Kerberos/LDAP 链路 |
| Metrics OpenAPI | `plugin/ambari-metrics/openapi.json` | 接口契约 |

## 3. 任务之间的关系

### 3.1 主依赖链（Docker 路线）

```mermaid
graph TD
  A[run.sh] --> B[docker-compose up]
  B --> C[nexus 容器<br/>add_proxy.sh]
  C -->|创建 maven/yum/npm/apt 代理仓库<br/>写 .lock = nexus IP| D[节点容器 master_*.sh]
  D --> E[init_env.sh 生成 repo → Nexus]
  E --> F[setup_jdk/mvn/gradle/ant-ivy/cmake]
  F --> G[setup_github_code 克隆 5 个上游仓库]
  G --> H[setup_build_env + virtualenv + R]
  H --> I[write_ip → .init_done]
  I --> J[sshd 常驻<br/>等待人工/后续构建]
  J --> K[build/* 编译任务]
  K --> L[/data/rpm-package<br/>/data/deb-package]
  L --> M[交付 Ambari Plus 仓库/离线包]
```

### 3.2 关系类型

- **前置依赖（硬）**：nexus 健康 → `.lock` 存在 → 各节点 repo/Maven/Gradle 才能指向私服；因此 compose 里所有节点 `depends_on: nexus service_healthy`。
- **数据传递**：`.lock` 传 IP；`.init_done` 传主机清单（`write_ip.sh` 写、`file_sync.sh` / 裸机脚本读）；`MAVEN_HOME/conf/settings.xml`、`~/.gradle/init.d` 传仓库地址。
- **版本叠加（顺序敏感）**：1.0.0 → 1.0.7 → 2.0.0 → 2.1.0 → 2.2.x，后一批补丁假设前一批已应用；`build_bigtop_all.sh` 先跑 `build/bigtop/*`（1.x）再跑 `bigtop3/*`（2.x）即体现该假设。
- **跨代复用**：bigtop3 全量复用 bigtop 1.0.0-1.0.7 的 8 个脚本；ambari3 用统一清单 `patches.sh` 替代 ambari 2.x 的 per-version 脚本，是同一逻辑的两代实现。
- **矩阵分叉**：同一份补丁清单 × 5 个 `ambari3/<distro>` 构建入口（仅 Maven profile、包格式、JDK 路径不同）；Bigtop 侧 × 4（el7/el8/ky10-x86/ub2204）。
- **集群协作**：`install_no_pass`（免密）→ `install_yum_repo`（源）→ `install_mariadb`/`install_ntp_sync`（依赖服务）→ `install_ambari`（server + agent），通过 `ssh "$(declare -f f); f"` 把函数投递到远端执行，属于**主从式**任务编排。
- **重复实现**：`apply_patch` 逻辑存在 5 份（util + ambari 各版本 + bigtop 各版本 + infra/metrics 各自的 `patch -p1` 版）；`setup_jdk`、`file_sync` 在 `scripts/` 与 `no_docker_scripts/aarch64/` 各有一份。

### 3.3 幂等与跳过机制

| 机制 | 位置 | 作用 |
| --- | --- | --- |
| `.lock` / `FLAG_FILE` | nexus、init_env | 首次初始化只做一次 |
| `.setup_jdk.lock` / `_tar.lock` | 工具链脚本 | 多进程互斥下载/解压 |
| 目录存在即跳过 | setup_* 系列 | 避免重复下载 |
| `git apply --reverse --check` | apply_patch.sh | 补丁已打则跳过 |
| `git checkout .` | ambari3/bigtop3 构建前 | 回到干净源码再打补丁 |
| 新增文件报错即跳过 | apply_patch.sh / patch 版函数 | 兼容只新增文件的补丁 |

## 4. 风险与不一致（阅读代码时发现）

1. **孤儿脚本**：`build/onekey_build.sh` 无任何调用方，且调用的是 2.x 的 `build_ambari_all.sh`/`build_bigtop_all.sh`，与当前 3.x 主线（ambari3/bigtop3）不一致。
2. **compose 挂载目录缺失**：`common/etc/yum.repos.d/kylin-v10`、`common/etc/apt/ubuntu2204/sources.list.d` 在仓库中不存在 → 会被 docker 建成空目录，kylin/ubuntu 节点的源完全依赖 `master_*` 里的初始化脚本补偿。
3. **通用 init_env 只认 centos7/rocky8**：`scripts/system/init/init_env.sh` 的 case 没有 ubuntu/kylin 分支（走 `*)` 只告警），所以 ubuntu/kylin 必须用各自的 `master_*.sh`。
4. **Ubuntu22 的 Bigtop 组件列表几乎被注释**：`bigtop3/ub2204/build_bigtop_all.sh` 只剩 `flink-rpm/hbase-rpm/hive-rpm`，且后缀仍是 `-rpm`（deb 场景可疑），变量名也叫 `RPM_PACKAGE`。
5. **Bigtop 补丁停在 2.1.0**，而 Ambari 到 2.2.3；2.2.x 的组件版本升级靠 ambari 侧 `patch0-COMPONENT-VERSION-UPGRADE` 实现，两侧版本节奏不一致。
6. **`/opt/modules` 未持久化**：只有 `common/conf` 被挂载，容器重建后工具链与 5 份源码全丢，必须重跑下载。
7. **凭据/校验弱**：Nexus `admin/admin123` 硬编码在 6+ 处，root 密码 `root`，所有 repo `gpgcheck=0`，`chmod -R 777 common`。
8. **IP 硬编码**：`install_ambari.sh` 的 `SERVER_IP=172.20.0.3`、`CLIENT_IPS=(.4 .5)` 与 `install_yum_repo.sh` 的 `.3 .4 .5`、`install_no_pass.sh` 的 centos1/2/3 映射互相不一致，与 compose 当前 IP（.8/.9/.10/.11）也不同。
9. **补丁静默跳过**：`apply_patch.sh` 把 “does not exist” 一律当新增文件跳过，补丁未生效时构建仍可能通过。
10. **镜像/代理单点**：`ghfast.top`、`mirrors.huaweicloud.com`、`npmmirror.com` 等外网依赖写死在脚本里，离线环境需自行替换。

## 5. 建议的下游动作（可选）

- 用 `scripts/build/ambari3/build.sh` + `bigtop3/<distro>/build_bigtop_all.sh` 作为 3.0.1 的唯一入口，废弃 `onekey_build.sh` 或重写为 3.x 版本。
- 把 5 份 `apply_patch` 收敛到 `scripts/util/apply_patch.sh`，并补 `--3way` 回退。
- 新增 `common/etc/{apt/ubuntu2204,yum.repos.d/kylin-v10}` 占位或用初始化脚本生成，消除空挂载。
- 把 `/opt/modules`、`/data/*-package` 作为 named volume 或宿主机目录挂载，缩短重建时间。
- 主机清单改为从 compose 环境变量注入，去掉脚本内 IP 常量。

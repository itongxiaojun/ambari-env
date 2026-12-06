# 测试工具链：装包 → 建集群 → 组件功能检查

把 `jialiangcai/ambari-community` 那套「固定 RPM → 打运行时镜像 → 摘要固定 → 拉起 N 个节点 →
蓝本建集群 → 留证据」的流程，提炼成本仓库内可复跑、可单测、可机器判定的代码。

适用目标：

1. **安装编译好的软件**：输入是本仓库产出的 rpm（`out310/`、`out360rpm/`），镜像内自带
   本地 yum 仓库，运行期不访问外网。
2. **测试组件功能**：每个服务对应若干检查（znode、HDFS 读写、YARN 节点、Hive `select 1`、
   HBase status、Kafka topic、SparkPi），判定规则是纯函数，结果落 `report.json`。

## 快速开始

```bash
cd scripts/test

# 1) 看计划（不需要 docker、不需要 rpm）
./ambari-test plan --repo tests/fixtures/rpms --nodes 3 --port 18080

# 2) 干跑：走完整编排但不下发命令，用来验证阶段顺序与命令内容
./ambari-test up --dry-run --work-dir /tmp/ambari-test-demo --repo tests/fixtures/rpms

# 3) 真跑（需要 x86_64 el8 docker 主机 + 至少 20G 磁盘）
./ambari-test up \
  --repo ~/work/ambari-env-build/out310:~/work/ambari-env-build/out360rpm \
  --nodes 3 --memory 8g --port 18080 --echo

# 4) 看状态 / 报告 / 清理
./ambari-test status --repo <同上次>
./ambari-test report  --work-dir /tmp/ambari-test-demo
./ambari-test destroy --repo <同上次>
```

> `--repo` 只接受一个目录；把 ambari 与 bigtop 的 rpm 放到同一个目录（脚本按包名前缀自动分组）。
> 也可不传 `--repo`，默认取 `<work-dir>/rpms`。

## 阶段与本仓库既有资产的对应

| 本工具阶段 | 实际动作 | 对应 ambari-community 阶段 |
| --- | --- | --- |
| `preflight` | 校验 docker、磁盘 ≥20G、端口、rpm 数量 | 无（新增） |
| `image` | 用 rpm 目录生成 Dockerfile 并 `docker build` | 镜像构建期（repack） |
| `network` | `docker network create` | `docker_environment` |
| `nodes` | `docker run` × N，`--privileged`、内存上限、node1 映射端口 | `docker_compose/workers` |
| `ambari_server` | 写本地 repo → `dnf install ambari-server` → `setup -s` → `start` | `prepare_nodes + install_ambari` |
| `ambari_agents` | 全节点装 agent、指向 server、启动、等注册 | `configure_ambari` |
| `blueprint` | 生成 blueprint / cluster template 并 POST | `render_artifacts + apply_blueprint` |
| `cluster_install` | 轮询 `provisioning_state` 直到 `COMPLETED` | `apply_blueprint`（等待） |
| `checks` | 逐条执行组件检查并按规则判定 | 无（新增，替换 `post_install`） |
| `report` | 写 `report.json` | `post_install`（记录） |

## 证据产物

```
<work-dir>/<deployment-id>/
  plan.json        # 输入规格 + 阶段列表
  state.json       # 每个阶段的状态/耗时/退出码
  events.jsonl     # 逐事件流水（plan.created / phase.started / phase.completed / phase.failed）
<work-dir>/runtime/image-context/
  Dockerfile       # 本次构建用的镜像定义（可审计）
  redoop-test.repo # 镜像内的本地仓库定义
  rpms/{ambari,bigtop}/
<work-dir>/report.json   # 检查结果汇总
```

设计上刻意对齐 `analysis` 里拆出的 ambari-deploy 状态目录，便于用同一套方式读：
`state.json` 看结果，`events.jsonl` 看过程。

## 设计决策

- **镜像即仓库**：不依赖外部 yum，避免「Nexus 没缓存就装不上」这类环境噪声；
  镜像内容由 `spec.fingerprint()` 决定，tag 取指纹前 12 位，同一输入必然同一 tag。
- **命名可复现**：容器/网络都以 `<deployment-id>-<node>` 命名，`destroy` 能精确回收。
- **只读检查、纯函数判定**：`checks.py` 的 `judge` 不碰 IO，因此判定逻辑可单测；
  命令模板与 `install_prefix` 绑定，`/usr/bigtop` 与 `/usr/hdp` 都能跑。
- **干跑不假装通过**：`--dry-run` 下所有检查显式标记 `skipped`，不会伪造 PASS。
- **失败即证据**：任一阶段异常都会写 `phase.failed` 并停在原地，`state.json` 直接指出失败阶段。


## 离线包验证（`verify-rpms`）

目标机没有外网、或磁盘不足以跑三节点集群时，用这条命令验证「rpm 本身能不能装上、能不能跑」：

```bash
cd scripts/test
PYTHONPATH=. python3 -m ambari_test verify-rpms \
  --repo /path/to/rpms/{ambari,bigtop} \
  --base-image ambari310-rpm-builder:el8
```

- 容器内先 `dnf install`，离线缺系统包时自动降级为 `rpm -ivh --nodeps`，报告里标 `degraded_deps`；
- 检查项：`ambari-server --version`、`stacks/BIGTOP/3.6.0`、`hadoop/hdfs/yarn version`、`zkServer.sh version`；
- 失败时保留输出尾部，`--keep` 可留容器排查。

**2026-12-07 在 `fireflyer-0003` 的实测结果：Ambari/stack/ZooKeeper 通过，Hadoop 启动脚本失败**
（jar 平铺 vs launcher 期望 `share/hadoop/**`）；加 `--hdfs-smoke` 用显式 classpath 绕过 launcher 后，
HDFS 的 format / put / cat / ls **全部通过**，证明 jar 与依赖本身可用。
完整证据与根因见
[findings/2026-12-07-fireflyer-0003-rpm-verify.md](findings/2026-12-07-fireflyer-0003-rpm-verify.md)。

集群级 `up` 在同机**未能执行**：无外网导致 `postgresql-server`/`initscripts`/`nc`/`psmisc`
装不上，且磁盘仅剩 21G。需要一台可联网（或自带离线 payload）且磁盘 ≥50G 的 x86_64 主机。


## 离线基线模式（`--offline`）

目标机无外网时，用 `--base-rpms` 提供系统依赖，组件包在镜像构建期就装好，
运行期不访问任何远端仓库：

```bash
./ambari-test up \
  --repo /opt/ci-cache/redoop-test/rpms \\
  --base-image ambari310-rpm-builder:el8 \\
  --offline --base-rpms /opt/ci-cache/redoop-test/base-rpms \\
  --services zookeeper,hdfs,yarn --nodes 3 --port 18082 --echo
```

需要放进 `--base-rpms` 的 el8 包：

| 包 | 用途 |
| --- | --- |
| `initscripts` | `/sbin/service`（Ambari/Bigtop 服务脚本） |
| `iproute` | `ip`（agent / stack 脚本） |
| `nc` | Hadoop 端口探测 |
| `psmisc` | `killall` / `pstree`（停止脚本） |
| `postgresql-server`、`postgresql` | Ambari 服务端数据库（`setup -s` 默认本地 PG） |

镜像构建期会预装选中服务对应的组件包（`bigtop-utils`、`bigtop-select`、`zookeeper_3_6_0`、
`hadoop_3_6_0` 等），因此 Ambari 后续的 `yum install` 变成 no-op，不会被不可达的远端仓库拖失败。

## 当前验证状态（重要）

| 项 | 状态 | 证据 |
| --- | --- | --- |
| 编排逻辑 / 规格校验 / 蓝本生成 / 状态机 | ✅ 已测 | `./run-unit-tests.sh`：23 个单测通过 |
| 阶段顺序与命令内容 | ✅ 已测 | 干跑断言：`docker build`、`network create`、`dnf -y install ambari-server`、`/blueprints/`、`setup -s` 均被调用 |
| 端到端真跑（真镜像、真集群、真检查） | ❌ **未验证** | 本机 docker 是 arm64，且远端构建机根分区 98%（剩 20G）；需一台 x86_64 el8 且磁盘充足的机器 |

未验证带来的直接风险：`ambari-server setup -s` 的非交互参数、agent 注册等待条件、
`provisioning_state` 字段名这三处是按 Ambari 3.1 的通用行为写的，**第一次真跑大概率需要微调**。
微调点在 `cluster.py` 的 `ambari_server_phase` / `ambari_agents_phase` / `cluster_install_phase`。

## 与 Redoop v10 的关系

这套工具链只做「验证」，不定义发行版：它接收任意一组 rpm，产出可复现的测试证据。
v10 的验收可以挂在它上面——`report.json` 通过即「装得上」，
`events.jsonl` 的阶段耗时可直接用于「构建/发布到底慢在哪」的度量。

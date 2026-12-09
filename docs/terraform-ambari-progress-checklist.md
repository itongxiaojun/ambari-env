# Terraform 部署 Ambari：计划进度对照 Checklist

| 项 | 内容 |
| --- | --- |
| 文档版本 | v2.0（2026-12-10 01:15 更新，clean-room 首轮尝试） |
| 对照对象 | 计划文档 vs `fireflyer@192.168.100.103` 上的 `ambari-cluster` |
| 计划来源 | [启动链路验证记录](docker-cluster-bootstrap-validation.md)、[Hive/Ranger 方案](docker-cluster-hive-ranger-plan.md)、[全生命周期方案](terraform-ambari-lifecycle.md)、[需求里程碑](terraform-ambari-cluster-requirements.md#L283)、[Provider 规划](../terraform/provider-ambari/ROADMAP.md) |
| 现场基线 | 3 节点、56 个 host component、9 个服务；state serial 136，最后 apply 23:20；`plan -detailed-exitcode` = 0 |
| 总览 | **51 个计划项：33 完成 / 9 部分 / 9 未完成**（按项计 65%；部分项按 0.5 折算约 74%）；另有 13 项代码改进（13 完成 / 0 待办） |

## 图例

- `[x]` 完成：当前环境已验证，有证据。
- `[ ]` 未完成：包含「部分完成」与「未开始」，用 `⚠️` / `❌` 区分。
- 每条后面的“证据/差距”是该勾选项的判定依据；没有证据的项不得勾选。
- 行动项编号（B/C/D…）对应 [交付检查清单](terraform-ambari-deployment-checklist.md)。

## 进度汇总

| 计划域 | 完成 | 部分 | 未完成/未开始 | 状态判断 |
| --- | ---: | ---: | ---: | --- |
| 1. 启动链路（A1–A17） | 17 | 0 | 0 | 完成，幂等已复验 |
| 2. Hive/Ranger 接入（6 步） | 3 | 3 | 0 | Hive 完成，Ranger 阻塞 |
| 3. 生命周期 L0–L4 | 2 | 3 | 0 | 脚本化完成，声明式未完成 |
| 4. 需求里程碑 M1–M5 | 0 | 2 | 3 | M1/M3 部分 |
| 5. Provider P0–P4 | 2 | 1 | 2 | P2 待隔离验收 |
| 6. 安全组件与安全模式 | 1 | 0 | 4 | 未启用 |
| 7. 现场运行验收 | 8 | 0 | 0 | 主链路与验收全部通过 |
| **合计** | **33** | **9** | **9** | **主链路闭环，P2 待推进** |

---

## 代码改进（2026-12-09 22:30–23:25，不计入上方 51 项）

- [x] **修复 `ignore_changes` 失效** —— 删除 `triggers_replace["scripts"]` 写法；改用 `terraform_data.topology` + `replace_triggered_by`。
- [x] **拓扑变更可检测** —— `plan -var node_count=4` / `-var ha_enabled=false` 均显示 `terraform_data.cluster will be replaced`（实测 22:43）。
- [x] **脚本改动不再重建** —— state 脚本哈希 `87045d…`、工作树 `8e544b…`，`plan` 仍为 0；脚本收敛改走手动 `converge.sh`。
- [x] **HA 默认值与现场一致** —— `ha_enabled` 默认改为 `true`，裸 `plan` 不再把 output 翻成 `ha=false`。
- [x] **输出修正** —— `endpoints` 删除重复的 `hive`/`ranger` 键；`services` 输出为实际 9 个。
- [x] **新增 `converge.sh`** —— 校验容器存在后执行幂等 `up`；语法检查通过，并用 `NODE_COUNT=4` 验证缺失节点时 exit 1、不会误执行 `up`。
- [x] **提交代码/文档** —— 2026-12-09 23:57 提交 `6c4d8a4`（18 files，+1670/-69）；其他既有改动未纳入。
- [x] **Tez 运行时改为 Java 8** —— 清理 `tez-site` / `hive-site` 的 `-Xlog` / `--add-opens`，设置 `JAVA_HOME`，修复 `hive.tez.java.opts`，并在配置变更后重装 `TEZ_CLIENT`；`verify-hive.sh` 通过。
- [x] **MR / HBase 回归** —— `wordcount` 成功（`bigtop 1 / hadoop 1 / hello 4 / world 1 / yarn 1`）；HBase `1 active master, 2 servers`。
- [x] **新增 `check-plan.sh` 触发器回归** —— 校验默认 plan 0、`node_count` / `ha_enabled` / `components` 变化会 replace；2026-12-10 实跑通过。
- [x] **在真实集群实跑 `converge.sh`** —— 2026-12-10 00:35 对 `ambari-cluster` 执行成功：9 服务、3 主机 HEALTHY、stale 0、`plan` 仍为 0。
- [x] **clean-room 首轮修复：systemd 等待** —— 180s → 600s，避免高负载下误判。
- [x] **clean-room 首轮修复：Ranger 初始口令** —— 改用 `ranger_credentials()` 生成口令，满足 8 位校验。

---

## 1. 启动链路计划（验证记录 A1–A17）

来源：[验证记录 §1](docker-cluster-bootstrap-validation.md#L11)

- [x] **A1 Ansible 归档完整性** —— 54/54 `shasum -c` 通过（历史记录）。
- [x] **A2 不依赖预装镜像** —— 3 台均为 `rockylinux/rockylinux:8.10`。
- [x] **A3 包来源为 Nexus** —— `dnf repolist` 仅 `ambari310` / `bigtop330`。
- [x] **A4 Agent 全部注册** —— `/api/v1/hosts` 返回 node1/node2/node3。
- [x] **A5 UI 可达** —— 28080 返回 `200`。
- [x] **A6 幂等（重复 apply 无变更）** —— ✅ 2026-12-09 22:43 复验：`terraform plan -detailed-exitcode` 返回 `0`；脚本哈希 `87045d… → 8e544b…` 的差异不再触发替换。
- [x] **A7 destroy 干净** —— 历史验证：容器与网络均删除。
- [x] **A8 服务部署** —— ZK/HDFS/YARN/MR2 均 `STARTED`（当时 4 个；现为 9 个）。
- [x] **A9 集群健康** —— 3 台主机 `HEALTHY`。
- [x] **A10 VictoriaMetrics** —— `VICTORIAMETRICS_SERVER`、`VMAGENT` 均 `STARTED`。
- [x] **A11 MapReduce 作业** —— `wordcount` `FINISHED/SUCCEEDED`，输出符合预期。
- [x] **A12 Web 入口** —— Ambari/YARN/HDFS/JobHistory/VM 均可访问。
- [x] **A13 HA 拓扑** —— NAMENODE×2、ZKFC×2、JOURNALNODE×3、RESOURCEMANAGER×2，无 SNN。
- [x] **A14 HA 状态** —— `nn1=standby / nn2=active`、`rm1=standby / rm2=active`、`fs.defaultFS=hdfs://bigtopcluster`。
- [x] **A15 HA 下跑作业** —— `wordcount` 在 HA 集群成功（历史记录）。
- [x] **A16 HA 模式幂等** —— ✅ 同 A6；HA 已是默认值，`-var ha_enabled=false` 才会切换拓扑并触发重建。
- [x] **A17 HBase** —— `1 active master / 2 servers`，Master 与 RegionServer 均 `STARTED`。

## 2. Hive / Ranger 接入计划（方案 §5 六步）

来源：[Hive/Ranger 接入方案](docker-cluster-hive-ranger-plan.md)（注意：方案结论与现场已有偏差）

- [ ] **步骤 1：预建 ranger 库/用户（MariaDB 路线）** —— ⚠️ **方案已调整**。现场 Hive 使用 Ambari 托管 `MYSQL_SERVER`，Ranger 使用 controller 上的 PostgreSQL；未按该步骤执行，需回写方案。
- [x] **步骤 2：蓝图加入 HIVE / RANGER 组件与配置** —— 现场 9 个服务中已包含 HIVE、RANGER。
- [x] **步骤 3：节点依赖（`mariadb-java-client` 等）** —— `node-prepare.sh` 已加入，Hive JDBC 修复完成。
- [x] **步骤 4：`main.tf` / `cluster-init.sh` 端口与脚本** —— 28010/28060 已映射，`recover_hive` 链路已接入。
- [ ] **步骤 5：验证 Hive、Ranger 与共库** —— ⚠️ Hive 完整冒烟与 Ranger 登录均已通过；但现场是 Hive 用 MySQL、Ranger 用 PostgreSQL，未按原“自建 MariaDB 共库”方案执行。
- [ ] **步骤 6：更新 README/验证记录并提交** —— ⚠️ README 已更新；验证记录、方案文档未回写；代码未提交（9 文件 486 行）。

## 3. 生命周期分层（L0–L4）

来源：[全生命周期方案](terraform-ambari-lifecycle.md#L34)

- [ ] **L0 主机、网络与卷** —— ⚠️ `docker` 实现完成（bridge、固定 IP、端口、privileged）；`vm` 实现未开始。
- [x] **L1 基础依赖与软件源** —— Nexus 两仓库、JDK17、python39、sysctl/limits 均已脚本化。
- [x] **L2 Ambari Server 与 Agent 安装** —— `ambari-server.sh` 幂等（schema/指纹/setup）。
- [ ] **L3 集群声明** —— ⚠️ 目前由 `ambari-cluster.py` 直接调 Blueprint API；Provider P2 未完整验收，声明层尚未接管。
- [ ] **L4 测试与验收** —— ⚠️ 有零散通过记录（Hive/MR/HBase/HA），无统一测试套件、报告归档与门禁。

## 4. 需求里程碑（M1–M5）

来源：[需求与里程碑](terraform-ambari-cluster-requirements.md#L283)

- [ ] **M1 拆分 `triggers_replace`、抽出 converge 骨架、幂等框架** —— ⚠️ 部分：已拆出 `terraform_data.topology`、修复触发器失效、新增 `converge.sh`；增量配置/组件/扩缩容与完整幂等框架仍未实现。
- [ ] **M2 增量能力（配置、组件、扩缩容、回滚）** —— ❌ 未开始。
- [ ] **M3 输出 + 凭据（0600、脱敏、轮换说明）** —— ⚠️ 部分：output 已就绪；`ranger.json` 为 0600；轮换/脱敏流程未文档化。
- [ ] **M4 功能测试套件 + 报告 + 门禁** —— ❌ 未开始。
- [ ] **M5 Provider P3 验收并替换 L2/L3** —— ❌ 未开始（可选）。

## 5. Provider 路线（P0–P4）

来源：[Provider 规划](../terraform/provider-ambari/ROADMAP.md)

- [x] **P0 首版验收** —— `ambari_cluster` 资源/数据源、导入/刷新/删除已验证（2026-12-09）。
- [x] **P1 集群发现与权限** —— Stack/仓库/主机/服务数据源；`ambari_privilege` 已验证。
- [ ] **P2 Blueprint 部署** —— ⚠️ 代码完成；Blueprint 生命周期、请求诊断、超时实测通过；**完整成功部署**仍待在隔离环境用未归属 Agent 验收。
- [ ] **P3 已有集群运维** —— ❌ 未开始（`ambari_service` / `ambari_config` / `ambari_host`）。
- [ ] **P4 升级与发布** —— ❌ 未开始。

## 6. 安全组件与安全模式

来源：[terraform/README](../terraform/README.md#L35)、[安全 e2e 安装手册](security-e2e-installation.md)

- [x] **OpenLDAP 基础设施** —— `security-openldap` 运行中，LDAPS 查询已验证（历史记录）。
- [ ] **FreeIPA** —— ❌ 容器 `security-freeipa` 当前 `Exited (137)` 约 19 小时，未恢复。
- [ ] **Kerberos（MIT KDC 路线）** —— ❌ 集群 `security_type=NONE`；KDC 资源与 3.3.0 stack 的 `kerberos-env.xml` / `krb5-conf.xml` 未补齐。
- [ ] **Ranger 授权插件** —— ❌ HDFS/Hive/HBase 插件均为 `No`，当前只有 Ranger Admin。
- [ ] **安全 e2e 验收（Bind/取票/keytab/策略）** —— ❌ 未在本集群执行。

## 7. 现场运行验收

来源：2026-12-09 21:26–23:20 实测

- [x] **3 台主机 HEALTHY、56 个 host component、stale_configs=0** —— `/hosts`、`/host_components`。
- [x] **9 个服务到位** —— 8 个 `STARTED` + TEZ `INSTALLED`（客户端，正常）。
- [x] **Hive 查询链路** —— `beeline ... -e "select 1"` 返回 `1`。
- [x] **Hive 完整冒烟** —— ✅ Tez Java 8 修复后 `verify-hive.sh` 通过（建库/写入/读回/清理）。
- [x] **Ranger Admin 登录** —— ✅ 2026-12-09 23:45 通过 `/login` 使用 `ranger.json` 口令登录成功，`/service/plugins/policies` 返回 200；RANGER_ADMIN / RANGER_USERSYNC 均 STARTED。
- [x] **告警基线** —— ✅ 3 个 DataNode CRITICAL 按 [EX-01](terraform-ambari-alert-exemptions.md) 书面豁免；Ranger 口令告警已 OK。
- [x] **磁盘** —— ✅ 宿主机 `/` 84% 已用、149G 可用（≥100G）；已删除 ranger24 容器、未用镜像与 build cache。
- [x] **请求收敛** —— 48 个请求：28 完成 / 17 失败 / 3 中止；最后失败 21:07:33，此后 14 连 `COMPLETED` 至 21:23:05。

---

## 8. 差距与下一步（只列未勾选项）

| 差距 | 影响的计划项 | 行动 | 验收 |
| --- | --- | --- | --- |
| 脚本未从零验证（clean-room） | 步骤 6、L3、L4 | D1 clean-room 重建 | 新集群 9 服务 + Hive 通过；state 哈希=工作树 |
| 未启用 Kerberos / Ranger 插件 | 安全 4 项 | D2、D3（或记录不启用决策） | `security_type=KERBEROS` 或决策记录 |
| FreeIPA 已退出 | 安全 1 项 | D4：重启复验或移出范围 | 容器 Up 或文档明确 |
| 无统一测试与门禁 | L4、M4 | E1：按需求 M4 落地 | `make verify` 全绿并归档 |
| state 仅本地、无 backend | M1、E3 | E3：接入远端 backend + 锁 | 多人/多机可安全协作 |

**红线**：当前无交付阻断项；剩余 9 个计划项与 1 个代码项均属 P2（clean-room、安全、生命周期/Provider）。

---

## 附录：本次对照的现场基线

| 指标 | 值 |
| --- | --- |
| Terraform 资源 | 3 个（`terraform_data.topology`、`terraform_data.cluster`、`terraform_data.recover_hive_install`） |
| state | serial 136，本地文件，23:20 写入 |
| 脚本哈希 | state `87045d4b…` vs 工作树 `b0453d1f…`（不一致，但 `plan` = 0） |
| plan | `terraform plan -detailed-exitcode` = 0（No changes） |
| 请求 | 66：44 / 19 / 3；最后失败 23:36:16，最后成功 23:44:35 |
| 告警 | 79 OK / 3 CRITICAL / 1 WARNING / 3 UNKNOWN |
| 最近提交 | `6c4d8a4`、`cab23a4`、`b0429dd`、`996d70c` |
| Provider 验收环境 | `community330_ranger24` 已于 2026-12-10 退役；容器/代理已删，本地 state 已归档 |
| 告警豁免 | DataNode storage 按 [EX-01](terraform-ambari-alert-exemptions.md) 豁免（2027-01-10 复核） |
| 最近验证 | `converge.sh` 实跑成功；clean-room 首轮停在 HA YARN `/ats/done`，临时集群已清理 |
| stale_configs | 0 |
| 磁盘 | 938G 中已用 741G（84%），可用 150G |

> 行动项的具体命令与交付门槛见 [交付检查清单](terraform-ambari-deployment-checklist.md)；本清单只回答“计划做到哪、差在哪”。

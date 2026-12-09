# Terraform 部署 Ambari 交付检查清单

| 项 | 内容 |
| --- | --- |
| 文档版本 | v2.0（2026-12-10 01:15 的 clean-room 尝试） |
| 日期 | 2026-12-09 |
| 对象 | [`terraform/lab/docker-cluster`](../terraform/lab/docker-cluster/README.md) |
| 环境 | `fireflyer@192.168.100.103`，集群 `ambari-cluster`，`BIGTOP-3.3.0` |
| 基线 | state serial 136；最后 apply 2026-12-09 23:20；3 节点、56 个 host component、9 个服务 |
| 总体结论 | **主链路已部署并收敛**：基线 8 项完成，待办 7 项（P0 0 / P1 0 / P2 7） |
| 关联文档 | [需求与里程碑](terraform-ambari-cluster-requirements.md)、[全生命周期方案](terraform-ambari-lifecycle.md)、[启动链路验证记录](docker-cluster-bootstrap-validation.md)、[Hive/Ranger 方案](docker-cluster-hive-ranger-plan.md)、[Provider 规划](../terraform/provider-ambari/ROADMAP.md)、[计划进度对照](terraform-ambari-progress-checklist.md) |

## 使用方式

- 本清单是**交付门禁**，不是进度汇报：每一项都必须有可复现的“验收证据”，不能只凭“看起来正常”勾选。
- `[x]` 表示已在当前环境验证并留证；`[ ]` 表示未完成或未验收。
- 每完成一项，在“证据”后追加日期与命令/链接；P0 未清零前，不把环境标记为“交付完成”。
- 时间统一用 `Asia/Shanghai`；凭据、口令不写入本文档。

---

## 0. 状态总览

| 轨道 | 状态 | 说明 |
| --- | --- | --- |
| 部署主链路（容器/Ambari/Agent） | ✅ 完成 | 3 节点 from-scratch 链路已跑通，`plan` exit 0（含 topology 指纹资源） |
| 集群拓扑与 HA | ✅ 完成 | 2NN + 2ZKFC + 3JN + 2RM，active/standby 已验证 |
| 服务集合 | ✅ 完成 | ZK/HDFS/YARN/MR2/VM/HBase/Hive/Ranger 已启动，Tez 已 staging |
| Hive 功能 | ✅ 完成 | Tez 运行时切到 Java 8 后，完整 `verify-hive.sh` 通过 |
| Ranger 功能 | ✅ 完成 | admin 登录与策略读取通过；口令一致性告警已随登录修复转 OK |
| 功能回归 | ✅ 完成 | wordcount `FINISHED/SUCCEEDED`；HBase `1 active master / 2 servers` |
| 安全（Kerberos/Ranger 插件） | ❌ 未开始 | `security_type=NONE`，Ranger 插件均关闭 |
| 代码与文档 | ✅ 本轮完成 | 相关代码/文档已提交 `6c4d8a4`；仓库仍有其他既有未提交改动 |
| 生命周期 M1–M5 / Provider P3–P4 | ⚠️ 部分 | M1 只完成 topology/converge 骨架，其余未开始 |

**当前阻塞项（按优先级）**：

1. clean-room 重建未做。
2. 剩余为 P2：Kerberos、Ranger 插件、FreeIPA、生命周期/Provider。

---

## A. 已完成基线（无需重复执行，引用即可）

- [x] **A1 三节点容器与 Ambari 安装**
  - 证据：`ambari-cluster-node1..3` 均为 `rockylinux/rockylinux:8.10`，已运行约 2 小时；Ambari 3.1.0.0-SNAPSHOT。
- [x] **A2 Agent 注册与主机健康**
  - 证据：`/api/v1/hosts` 返回 node1/node2/node3，`Host/host_state/HEALTHY=3`。
- [x] **A3 HA 拓扑**
  - 证据：NAMENODE×2、ZKFC×2、JOURNALNODE×3、RESOURCEMANAGER×2，无 SECONDARY_NAMENODE；`nn1=standby / nn2=active`、`rm1=standby / rm2=active`。
- [x] **A4 九个服务**
  - 证据：ZK、HDFS、YARN、MAPREDUCE2、VICTORIAMETRICS、HBASE、HIVE、RANGER `STARTED`；TEZ `INSTALLED`（客户端，正常）。
- [x] **A5 Hive 查询链路**
  - 证据：容器内 `beeline -u jdbc:hive2://node1...:10000/default -n hive -e "select 1"` 返回 `1`。
- [x] **A6 访问入口**
  - 证据：28080 `200`、28088 `307`、28070 `302`、28098 `302`、28428 `200`、28016 `200`、28060 `302`；28010 为 thrift，非 HTTP。
- [x] **A7 Terraform apply 收敛**
  - 证据：`terraform plan -detailed-exitcode` = 0；state 于 23:20 写入（serial 136）；新增 `terraform_data.topology`，集群未重建。
- [x] **A8 Ambari 请求收敛**
  - 证据：48 个请求中 28 `COMPLETED` / 17 `FAILED` / 3 `ABORTED`；最后一次失败 21:07:33，此后 14 个请求连续 `COMPLETED`，最后一次 21:23:05。

---

## B. P0：交付前必须完成

### B1 提交当前工作树（含 `.tmp` 忽略）

- [x] **动作**
  - 将 `.tmp/` 加入仓库根 `.gitignore`（当前 `.tmp/` 为未跟踪目录，约 265 个临时文件）。
  - Review 后提交 8 个已跟踪文件（约 530 行改动）与新增的 `converge.sh`、两份 checklist，提交信息写清“触发器修复 + Hive/Ranger/Tez 接入 + 恢复链路”。
- **验收**
  - `git status --short` 无与本轮相关的未提交项；`git log -1` 可追溯到本次修复。
  - 新 clone 后按 README 可复现（与 D1 联动）。
- **证据**
  - 2026-12-09 23:57 提交 `6c4d8a4`（18 files，+1670/-69）；`.tmp/` 已加入 `.gitignore`。
  - 仓库仍有 Jenkins/CI 等其他既有改动未纳入本次提交。

### B2 修复 `triggers_replace` 被整体忽略的缺陷

- [x] **动作**
  - 已删除 `ignore_changes = [triggers_replace["scripts"]]`（Terraform 1.5 会忽略整个 `triggers_replace`）。
  - 新增 `terraform_data.topology` 作为拓扑指纹；`terraform_data.cluster` 使用 `ignore_changes = [triggers_replace]` + `replace_triggered_by = [terraform_data.topology]`，`scripts` 只写入 state 供审计、不再触发替换。
  - 脚本收敛改为手动 `converge.sh`（先校验容器存在，再执行幂等 `up`）。
- **验收**
  - `terraform plan -var node_count=4` 显示 `terraform_data.cluster will be replaced due to changes in replace_triggered_by`；`-var ha_enabled=false` 同理。
  - 脚本哈希差异（state `87045d…` vs 工作树 `8e544b…`）不再触发替换，`plan` 为 0。
- **证据**
  - 2026-12-09 22:43 实测：默认 plan exit 0；`node_count=4` / `ha=false` → `3 to add, 3 to destroy`（topology + cluster + recover）。
  - 2026-12-10：`bash ./check-plan.sh` 通过（默认 0；node_count/ha/components 均触发 replacement）。

### B3 固定 `ha_enabled` 的传入方式，消除 output 漂移

- [x] **动作**
  - `ha_enabled` 默认改为 `true`，与当前验收过的 HA 拓扑一致；单机拓扑显式传 `-var ha_enabled=false`。
  - 同步更新 README 输入表、HA 开关段与 `terraform.tfvars.example`。
- **验收**
  - 裸 `terraform plan` 的 `topology` output 不再翻成 `ha=false`，`-detailed-exitcode` = 0。
- **证据**
  - 2026-12-09 22:43 实测：默认 plan 为 `No changes`。

### B4 修正 output 与服务清单

- [x] **动作**
  - 删除 `endpoints` 中重复的 `hive`/`ranger` 键。
  - `local.services` 更新为实际 9 个；README 同步为“9 个服务项”。
- **验收**
  - `terraform output services` 返回 9 个；`terraform output endpoints` 无重复键。
- **证据**
  - 2026-12-09 22:44 apply 后 output：`ZOOKEEPER/HDFS/YARN/MAPREDUCE2/VICTORIAMETRICS/HBASE/HIVE/RANGER/TEZ`。

### B5 Ranger 管理台登录闭环

- [x] **动作**
  - 核对确认：Ranger 的 admin 哈希是 `SHA-256(password + "{admin}")`，与 Ambari `ranger-env` / `ranger.json` 一致；此前失败是使用了 `/login.jsp` 表单而非 `/login`，且连续失败触发了账号锁定。
  - 清理 `x_auth_sess` 中 admin 的失败/锁定记录（`auth_status` 2/4），未修改口令；用 `/login` 验证成功后，通过 Ambari 重启 RANGER（请求 #77 COMPLETED）。
- **验收**
  - 使用 `ranger.json` 口令登录成功，`/service/plugins/policies` 返回 200；`RANGER_ADMIN`、`RANGER_USERSYNC` 均 `STARTED`。
  - 口令只保存在 `0600` 凭据文件，不进入仓库。
- **证据**
  - 2026-12-09 23:45：`{"statusCode":200,"msgDesc":"Login Successful"}`，策略接口 200。

---

## C. P1：验收与现场治理

### C1 跑完整的 Hive 冒烟脚本

- [x] **动作**
  - 在能访问 28010 的客户端网络执行：
    `HIVE_JDBC_URL=jdbc:hive2://192.168.100.103:28010/default bash scripts/verify-hive.sh`
  - 该脚本会建临时库、写入并读回 `ambari-hive-smoke-ok`、再清理。
- **验收**
  - 输出 `Hive smoke test passed`；失败时保留 beeline 输出与 HiveServer2/Metastore 日志。
- **证据**
  - 2026-12-09 23:20：Tez Java 8 修复后 `verify-hive.sh` 输出 `Hive smoke test passed`。

### C2 MapReduce wordcount 回归

- [x] **动作**
  - 按 [README 的 MR 冒烟测试](../terraform/lab/docker-cluster/README.md#L155) 重新提交 `wordcount`（Hive/Tez 配置变更后至少跑一次）。
- **验收**
  - 作业成功，输出 `bigtop 1 / hadoop 1 / hello 4 / world 1 / yarn 1`（与本次 4 行输入一致）。

### C3 HBase 回归

- [x] **动作**
  - 在 node1 执行 `hbase shell` 的 `status` 与建表/删表探测（或沿用历史脚本）。
- **验收**
  - `1 active master, 2 servers`（2026-12-09 22:58 实测）。

### C4 Tez 与 stale config 收尾

- [x] **动作**
  - 确认 Tez service check 在最终配置后仍通过（历史请求 #50 已通过）。
  - 处理 3 台主机上的 `TEZ_CLIENT` stale config：确认是 `hive-env` 的 `HIVE_AUX_JARS_PATH` 变更导致；必要时重装客户端或执行 Ambari 的“Refresh configs”。
- **验收**
  - `/host_components` 中 `stale_configs=true` 归零，或文档说明为何可忽略（纯客户端）。
- **证据**
  - 2026-12-09 23:30：重装 3 台 `TEZ_CLIENT` 后 `stale_configs` 归零；Tez service check 请求 #73 `COMPLETED`。

### C5 清理磁盘并让 DataNode 告警归零

- [x] **动作**
  - 现状：宿主机 `/` 938G 已用 741G（84%），可用 150G；已删除 ranger24 容器、未用镜像与 build cache，累计释放约 78G。
  - 先 `docker builder prune`，再 review 后清理停止的容器/旧镜像；不要直接 `docker system prune -a --volumes`。
  - 清理后观察 `datanode_storage`、`datanode_storage_percent` 是否转 OK；不行再评估扩容或调整阈值（YARN 已临时放宽到 95%，只是绕过）。
- **验收**
  - `df -h /` 可用 ≥ 100G；残留 DataNode CRITICAL 按 [EX-01 书面豁免](terraform-ambari-alert-exemptions.md) 管理。
- **证据**
  - 2026-12-10：84% 已用、149G 可用；DataNode 侧 84% 仍超 critical 80%，但 HDFS 自身使用率约 0.15%，按 EX-01 豁免并设 2027-01-10 复核。

### C6 文档口径同步

- [x] **动作**
  - [验证记录 3.1 节](docker-cluster-bootstrap-validation.md#L96) 已加 2026-12-09 晚更新注记：Hive/Ranger 已启用，Tez 切 Java 8。
  - [Hive/Ranger 方案](docker-cluster-hive-ranger-plan.md) 顶部已标注“实施已调整”：Hive 用 `MYSQL_SERVER`、Ranger 用 PostgreSQL。
  - README 的服务数、HA 默认值、Tez Java 8 口径已同步；Ranger 口令位置仍以 `ranger.json`（0600）为准。
  - Provider 文档维持“P2 代码完成，隔离环境完整部署待验收”。
- **证据**
  - 2026-12-09 23:30 完成回写；`grep` 不再出现“8 个服务 / Java 17 Tez”等矛盾表述（历史章节保留注记）。

### C7 归档当前请求/告警基线

- [x] **动作**
  - 已归档 62 个请求（42 完成 / 17 失败 / 3 中止）、告警分布、磁盘与关键命令。
- **验收**
  - 归档文件进入 `analysis/`，包含采集命令与时间戳。
- **证据**
  - [2026-12-09 Terraform Ambari 基线快照](../analysis/2026-12-09-terraform-ambari-baseline.md)。

---

## D. P2：可复现与安全

### D1 用当前工作树做一次 clean-room 重建

- [ ] **动作**
  - 2026-12-10 00:35 在 `.tmp/docker-cluster-cleanroom` 以 `ambari-cleanroom` / `192.168.49.0/24` / `29080` 起了一套独立 3 节点集群。
  - 发现并修复：systemd 等待 180s → 600s（宿主机负载高）；Ranger 初始口令改为生成口令（原 `admin` 不满足 8 位校验）。
  - 仍阻塞：HA 初始创建时 YARN RM 报 `DFS directory '/ats/done/' does not exist`，请求停在 85%；clean-room 已销毁，现场集群未动。
- **验收**
  - 新集群 3 节点 HEALTHY、9 服务、Hive 查询通过；`state` 中的 `scripts` 哈希与工作树一致；`plan` 再跑为 `No changes`。
- **证据**
  - 2026-12-10 01:10 clean-room apply 在 85% 停滞，任务 `resourcemanager.py` 报 `/ats/done` 缺失；已 `destroy` 并手动清理容器/网络。
  - 下一步：在 HA 初始创建阶段先确保 HDFS nameservice 就绪/预建 `/ats/done`，或调整 YARN 启动顺序，再重试。

### D2 启用 Kerberos（或明确不做）

- [ ] **动作**
  - 按 [terraform/README 的 MIT KDC 路线](../terraform/README.md#L35) 补齐 KDC 资源与 3.3.0 stack 缺失的 `kerberos-env.xml` / `krb5-conf.xml`，再通过 Ambari 启用。
  - 若本期不做，在需求文档中记录决策与风险，不留在“默认安全”的模糊状态。
- **验收**
  - `security_type=KERBEROS`；`kinit`、服务 keytab、HDFS/YARN 重启后可用；或已有签字的“不启用”决策记录。

### D3 Ranger 插件与策略（按需）

- [ ] **动作**
  - 当前 HDFS/Hive 插件均 `No`，Ranger 只有 Admin；若目标是“安全可用”，需启用插件并预置最小策略，避免默认拒绝导致作业失败。
- **验收**
  - 一条 Hive 查询在“允许/拒绝/撤销”三种策略下行为正确，审计事件可见；否则明确标注“仅 Admin，不做授权”。

### D4 处理 FreeIPA 容器状态

- [ ] **动作**
  - `security-freeipa` 当前 `Exited (137)` 约 19 小时（`security-openldap` 仍 Up）。重启并复验，或从当前范围移除并更新 `terraform/README`。
- **验收**
  - 容器 `Up` 且 `apply`/就绪检查通过；或文档明确“FreeIPA 不在本期范围”。

---

## E. 生命周期与 Provider（后续版本）

- [ ] **E1 落地 M1–M5**
  - 依据 [需求文档 §7](terraform-ambari-cluster-requirements.md#L283)：拆分 `triggers_replace`、`converge` 命令、增量配置/组件/扩缩容、凭据与功能测试门禁。
- [ ] **E2 Provider P3/P4**
  - 依据 [Provider 规划](../terraform/provider-ambari/ROADMAP.md)：`ambari_service`、`ambari_config`、`ambari_host`、升级能力；先把 P2 在隔离环境完整验收。
- [ ] **E3 远端 state 与锁定**
  - 当前 state 为本地文件、无 backend；至少明确“单操作员”约束，或接入对象存储 backend + 锁。

---

## F. 交付定义（Definition of Done）

只有以下全部勾选，才可对外称“Terraform 部署 Ambari 完成”：

- [x] P0 五项全部完成（B1–B5）。
- [ ] `git status` 干净；从新 clone 能按 README 复现（本轮相关文件已提交，其他既有改动仍在）。
- [x] `plan` 在文档化参数下稳定为 `No changes`；改 `node_count` 能正确触发 replacement（2026-12-09 22:43）。
- [x] 9 个服务 `STARTED`（TEZ 客户端 `INSTALLED` 可接受），3 台主机 HEALTHY。
- [x] Hive 冒烟脚本通过；MR wordcount 通过；HBase status 正常（2026-12-09 23:20）。
- [x] Ranger Admin 可登录；如启用插件，允许/拒绝用例通过（本期插件未启用）。
- [x] 无 CRITICAL 告警（或逐条有书面豁免与负责人）；DataNode 告警见 [EX-01](terraform-ambari-alert-exemptions.md)。
- [ ] 当前工作树完成一次 clean-room 重建验证。
- [x] 文档与现场一致（服务数、数据库选型、Ranger 凭据位置、Provider 状态）。
- [ ] 安全模式（Kerberos）要么启用并验收，要么有明确的不启用决策记录。

---

## 附录 A：当前基线数据（2026-12-09 22:45）

| 指标 | 值 |
| --- | --- |
| Terraform 资源 | 3 个：`terraform_data.topology`、`terraform_data.cluster`、`terraform_data.recover_hive_install` |
| state serial | 136（本地文件，23:20 写入） |
| 脚本哈希 | state `87045d4b…` vs 工作树 `b0453d1f…`（不一致，但不再触发替换） |
| plan | `terraform plan -detailed-exitcode` = 0（No changes） |
| 主机 | 3 台，全部 HEALTHY；56 个 host component |
| 服务 | 9 个（8 STARTED + TEZ INSTALLED） |
| 请求 | 66：44 COMPLETED / 19 FAILED / 3 ABORTED |
| 最后失败 | 2026-12-09 21:07:33（Ranger Usersync，keytool 口令 <6 字符） |
| 最后成功 | 2026-12-09 21:23:05 |
| 告警 | 79 OK / 3 CRITICAL / 1 WARNING / 3 UNKNOWN |
| 磁盘 | `/` 938G，已用 741G（84%），可用 150G |
| 安全 | `security_type=NONE`；Ranger HDFS/Hive 插件 `No` |
| Provider 验收环境 | `community330_ranger24` 已于 2026-12-10 退役（容器/代理已删，state 已归档） |

## 附录 B：常用复核命令

```bash
# 1) Terraform 基线（ha=true 已是默认值；标准拓扑传 false）
cd terraform/lab/docker-cluster
terraform plan -detailed-exitcode
terraform output

# 2) 服务/组件/告警
curl -s -u admin:admin 'http://192.168.100.103:28080/api/v1/clusters/ambari-cluster/services?fields=ServiceInfo/service_name,ServiceInfo/state'
curl -s -u admin:admin 'http://192.168.100.103:28080/api/v1/clusters/ambari-cluster/host_components?fields=HostRoles/component_name,HostRoles/host_name,HostRoles/state,HostRoles/stale_configs'
curl -s -u admin:admin 'http://192.168.100.103:28080/api/v1/clusters/ambari-cluster/alerts?fields=Alert/state,Alert/definition_name,Alert/service_name,Alert/host_name'

# 3) HA 状态
ssh fireflyer@192.168.100.103 'docker exec ambari-cluster-node1 hdfs haadmin -getServiceState nn1; docker exec ambari-cluster-node1 hdfs haadmin -getServiceState nn2'

# 4) 磁盘
ssh fireflyer@192.168.100.103 'df -h /; docker system df'

# 5) 工作树脚本哈希（与 state 对比）
python3 - <<'PY'
import hashlib
files=['cluster-init.sh','scripts/node-prepare.sh','scripts/ambari-server.sh','scripts/ambari-agent.sh','scripts/ambari-cluster.py']
hexes=[hashlib.sha256(open(f,'rb').read()).hexdigest() for f in files]
print(hashlib.sha256(''.join(hexes).encode()).hexdigest())
PY
```

## 附录 C：变更记录

| 日期 | 版本 | 变更 |
| --- | --- | --- |
| 2026-12-09 | v1.0 | 基于当日 21:40 现场状态建立清单；基线 8 项完成，待办 19 项 |
| 2026-12-09 | v1.1 | 完成 B2/B3/B4（触发器拆分、HA 默认值、output 修正）；state serial 133，`plan` exit 0；待办降至 16 项 |
| 2026-12-09 | v1.2 | Tez 运行时切到 Java 8，Hive 冒烟、MR、HBase 回归通过；state serial 136；待办降至 13 项 |
| 2026-12-09 | v1.3 | TEZ_CLIENT stale 清零并跑 Tez service check；文档口径同步；新增基线快照；待办降至 10 项 |
| 2026-12-09 | v1.4 | Ranger 登录闭环（清理锁定会话、`/login` 验证、服务 STARTED）；待办降至 9 项 |
| 2026-12-09 | v1.5 | 提交相关代码/文档 `6c4d8a4`，B1 闭环；待办降至 8 项（C5 + P2） |

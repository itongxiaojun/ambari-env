# Terraform 化 Ambari 集群交付与增量运维需求

| 项 | 内容 |
| --- | --- |
| 文档版本 | v0.1（需求梳理，待评审） |
| 日期 | 2026-12-09 |
| 对象 | `terraform/lab/docker-cluster`（启动链路）、`terraform/provider-ambari`（声明层）、`terraform/lab/community330`（接管样例） |
| 需求来源 | 用户 2026-12-09 提出的 5 条诉求（见 1.3） |
| 关联文档 | [Terraform 全生命周期方案](terraform-ambari-lifecycle.md)、[容器集群启动链路需求](docker-cluster-bootstrap-requirements.md)、[Provider 规划](../terraform/provider-ambari/ROADMAP.md)、[Provider 验收记录](../terraform/provider-ambari/ACCEPTANCE.md) |
| 状态 | 待确认（第 9 节 Q1–Q7） |

---

## 1. 背景与现状

### 1.1 当前链路

```
terraform apply
  └─ terraform_data.cluster（唯一资源，local-exec）
       ├─ cluster-init.sh up        建网络、起 3 台节点容器、装 Ambari、注册 Agent
       └─ ambari-cluster.py         注册仓库版本 → 建蓝图 → 建集群 → 补 core-site → 拉服务
```

- 基础设施、安装、集群声明全部塞在一个 `terraform_data` 里，Terraform 只看到「1 个资源」，看不到集群内部对象。
- `triggers_replace` 包含 `script_hash`（`main.tf:58`），任何脚本改动都会触发 `terraform_data.cluster` 替换。
- 替换 = 先 `cluster-init.sh down` 删集群，再 `up` 全量重建。

### 1.2 现状问题（与本次需求直接相关）

| 编号 | 问题 | 证据 |
| --- | --- | --- |
| P1 | 改一行脚本就重建集群 | `main.tf:46-59` 的 `triggers_replace` 含 `scripts` 哈希；2026-12-09 的 HBase、Hive/Ranger 两轮迭代都触发了全量重建（`/tmp/hbase-run3.log`、`/tmp/hive-ranger.log`） |
| P2 | `plan` 粒度是「整个集群」，不是「一个服务/一个配置」 | `plan` 只有 `terraform_data.cluster` 的 `-/+`；集群内对象不在 state 里 |
| P3 | 存量集群无漂移检测 | 手工删服务/改配置后，`terraform plan` 无差异；`terraform.tfstate` 里真实资源数为 0 |
| P4 | 增量能力缺失 | `ambari-cluster.py` 的 `main()` 只在集群不存在时创建；已存在时只补 HA core-site、拉 YARN/MAPREDUCE2 |
| P5 | 访问地址不可直接用 | 输出用 `<docker-host>` 占位符（`main.tf:131,138-147`），未输出真实可达地址 |
| P6 | 数据库凭据散落在脚本里 | `db_password = "ambari"`（`main.tf:11`）、postgres 口令 `postgres`（`ambari-server.sh`）、Ranger `rangeradmin/rangeradmin`（`ambari-cluster.py`）；无统一保存与输出 |
| P7 | 集群建好后没有功能验收 | 只汇总 Ambari 服务状态，没有「HDFS 能写、YARN 能跑作业、HBase 能建表、Hive 能查询」这类可用性测试 |

### 1.3 需求来源（用户原话拆条）

| 编号 | 原话 | 需求含义 |
| --- | --- | --- |
| N1 | 要充分发挥 Terraform 的优势 | 集群要有状态、有计划、有生命周期；声明与日常变更交给 provider 或独立 converge，而不是「一个脚本包住整条命令」 |
| N2 | 每次修改配置、新增组件、新增节点不需要重建集群 | 三类变更必须是增量操作，集群 ID、已有主机、已有服务保持不变 |
| N3 | 能输出大数据平台访问地址 | `apply` 后直接得到 Ambari/YARN/HDFS/HBase/Hive/Ranger/Metrics 等真实地址 |
| N4 | 能保存输出相关数据库的用户名和密码 | 统一收集、保存、输出各类数据库与管理员凭据，且不明文入库 |
| N5 | 建设好集群后需要做组件功能可用性测试 | 可重复执行的冒烟/功能测试，作为集群交付的验收门禁 |

---

## 2. 目标与非目标

### 2.1 目标

- **G1**：Terraform 管理边界内，集群/服务/配置/节点在 state 中有真实对象，`plan` 能表达单对象级变更与漂移。
- **G2**：修改配置、新增组件、新增节点三类操作均不重建集群，且可重复执行（幂等）。
- **G3**：`apply` 完成后自动输出真实可达的访问地址（结构化 + 人类可读）。
- **G4**：集群相关数据库与管理员凭据被统一保存、可输出、可轮换，且不进入 Git 与日志。
- **G5**：集群建成后自动执行组件功能可用性测试，产出机器可读报告，失败可定位、可重跑。

### 2.2 非目标（本期不做）

- 不做 Ambari 版本升级（ROADMAP P4）与升级资格预检查。
- 不做 Kerberos 启用/停用的声明式管理（保留现有手工流程）。
- 不做多集群并行管理、不做生产级高可用调度与容量规划。
- 不重写 RPM 构建与 Nexus 发布链路。
- 不把 Ambari Server/Agent 的安装过程改写成 Go provider（仍由脚本负责）。

---

## 3. 分层与所有权

| 层 | 范围 | 归属工具 | 说明 |
| --- | --- | --- | --- |
| L0 基础设施 | Docker 网络、节点容器、端口映射、数据卷 | Terraform + 脚本（现状） | 变化频率低；重建仅限本层 |
| L1 安装 | OS 基线、仓库、Ambari Server/Agent、数据库 | 脚本（幂等） | 一次性安装；由 L0 触发 |
| L2 集群声明 | 仓库版本、蓝图、集群、服务、组件、初始配置 | **provider 或 converge** | 本期重点；必须增量、幂等 |
| L3 day-2 运维 | 服务启停、配置版本、扩缩容、维护模式 | **provider 或 converge** | 不重建；有状态、可回滚 |
| L4 验收 | 功能可用性测试 | 独立测试套件 | apply 后执行，报告可归档 |
| L5 交付 | 访问地址、凭据 | Terraform outputs + 凭据文件 | 对使用者可见，但不泄露 |

**所有权约束**：同一对象同一时刻只能由一种机制管理（Terraform 资源 / converge 脚本 / 手工）。切换管理方式必须先清空原所有权，禁止双写。

---

## 4. 需求条目

### R1 充分发挥 Terraform 优势（状态、计划、生命周期）

#### R1.1 变更粒度

- `plan`（或等价的 `converge --check`）必须能表达「新增一个服务」「修改一个配置类型」「增加一台节点」这一级的变更。
- **不得**退化为「整个集群 `-/+`」。
- 验收：改一个服务配置后，计划输出只涉及该资源（in-place），不出现集群替换。

#### R1.2 状态与漂移

- 集群、服务、配置版本、主机**必须**在 Terraform state（或 converge 状态快照）中有真实对象。
- 手工删除服务、改配置、下线主机后，检查命令必须能报出差异（`terraform plan -detailed-exitcode` 返回 2，或 `converge --check` 返回非 0 并列出差异）。
- 重复 `apply` / `converge` **必须**无变更。

#### R1.3 生命周期

- 创建、更新、销毁语义明确；集群级资源**必须**支持防误删（`prevent_destroy` 或等价开关）。
- `destroy` 前输出影响清单（集群、主机、服务、卷），并要求显式确认变量。
- 销毁顺序必须满足依赖（先停服务、再删主机、最后删网络/卷）。

#### R1.4 实现路线（二选一或分期组合）

| 路线 | 做法 | 状态粒度 | 增量能力 | 成本 | 风险 |
| --- | --- | --- | --- | --- | --- |
| A · provider P3 | 实现 `ambari_service` / `ambari_config` / `ambari_host`，集群声明全部资源化 | 真实资源，`plan` 可读 | 配置/服务/节点可 in-place | 2–3 周 + 验收 | P2 成功部署未验收；deployment 全 ForceNew |
| B · converge 脚本 | Terraform 只管 L0/L1 包络；L2/L3 由幂等 `ensure_*` 收敛，提供 `--check` 差异输出 | 脚本维护快照 | 覆盖 R2 全部场景 | 3–5 天 | 无常驻 state，漂移靠检查命令 |

**建议**：本期走 **B**（覆盖 N2 全部），A 作为二期补齐「`plan` 级漂移检测」。两条路线**不得**同时管理同一对象。

#### R1.5 输入契约与变量校验

- 输入面保持最小（登录信息、两个仓库、镜像、节点数、组件、HA、端口），新增变量必须带类型与校验。
- 输出 schema 稳定，`terraform output -json` 可被脚本消费。

#### R1.6 变更可审计

- `plan` / `converge --check` 作为变更前的评审产物。
- 变更记录（谁、何时、改了什么、请求 ID）写入执行日志，供事后追溯。

---

### R2 增量变更（不重建集群）

**总原则**：变更前后集群 ID 不变、已有主机不重建、未涉及的服务不中断（明确声明维护窗口的除外）。

#### R2.1 修改配置

- 只提交目标配置类型的新版本（`PUT desired_config`，新 tag），**不得覆盖**同集群其他配置类型。
- 变更后按需重启受影响服务，并等待请求终态；失败保留 request ID 便于诊断。
- HA 场景的 `core-site/fs.defaultFS`、`hdfs-site`、`yarn-site` 属于「创建后修正」类配置，必须纳入同一套幂等逻辑。
- 验收：改 1 个服务的 1 个配置项，集群 ID/主机不变，耗时 ≤ 5 分钟（不含重启大服务）。

#### R2.2 新增组件

- **服务内加组件**（如给 master 加 `RANGER_ADMIN`、`MYSQL_SERVER`）：通过 host_components 接口追加，组件安装由 Ambari 编排。
- **新增服务**（如给已有集群加 `HIVE`、`RANGER`）：按依赖顺序执行「建服务 → 组件落位 → 配置 → 启动」，依赖服务必须已健康。
- 幂等：先查询现状再决定是否提交；重复执行不产生新请求。
- 验收：向已有集群加入一个新服务，已有服务保持 STARTED，失败可单独重试。

#### R2.3 新增/移除节点

- **扩容**：创建新节点容器并接入同一网络 → Agent 注册 → 加入集群 → 分配组件 → 等待组件健康。不得改动已有节点。
- **缩容**：先 decommission（HDFS/YARN）→ 摘除组件 → 删除主机 → 删除容器；过程不可逆，需显式确认。
- 节点数量变化**不得**再触发 `terraform_data` 替换（`node_count` 从 `triggers_replace` 中移除，改为扩容操作）。
- 验收：3 节点扩到 4 节点，原 3 台容器与数据保留，新节点组件健康；缩容后集群恢复正常。

#### R2.4 幂等、并发与失败处理

- 所有操作「先读后写」，保证重复执行无副作用。
- 异步请求统一轮询至终态；超时保留 request ID；重试前先读对象现状。
- 同一集群的变更串行执行（锁或队列），禁止并发写。

#### R2.5 回滚

- 配置变更可回滚到上一版本 tag；组件/节点变更失败时可回退到变更前快照（服务状态、配置版本、主机清单）。

---

### R3 访问地址输出

`apply` 完成后**必须**输出真实可达地址（不得出现 `<docker-host>` 占位符），并满足：

- 结构化输出（URL、端口、协议、用途），`terraform output -json` 稳定可用；
- 人类可读摘要（`terraform output` 直接可看）；
- 主机名来自变量（如 `public_host` / `ssh_target` 解析），内网/宿主机映射分别标注。

| 输出项 | 内容 | 当前端口（lab） |
| --- | --- | --- |
| Ambari | UI 与 API 地址、admin 用户 | 28080 |
| YARN | ResourceManager UI（HA 时 rm1/rm2/active） | 28088 / 28078 |
| HDFS | NameNode UI（HA 时 nn1/nn2） | 28070 |
| MapReduce | JobHistory UI | 28098 |
| HBase | Master UI | 28016 |
| Hive | HiveServer2（thrift / JDBC） | 28010 / 10000 |
| Ranger | Admin UI | 28060 |
| VictoriaMetrics | 查询入口 | 28428 |
| ZooKeeper | 连接串（内部） | 2181（未映射） |

验收：输出中的每个 URL 从目标网络可访问（`curl` 200/302，需认证的返回 401/403 亦视为可达）。

---

### R4 数据库凭据的保存与输出

#### R4.1 凭据清单

| 凭据 | 用途 | 现状 |
| --- | --- | --- |
| Ambari admin 口令 | UI/API 管理 | 固定 `admin/admin` |
| Ambari PostgreSQL（`ambari` 库） | Ambari Server 元数据 | `main.tf` 常量 `ambari` |
| Ranger PostgreSQL（`ranger` 库） | Ranger Admin 元数据 | 脚本内 `rangeradmin/rangeradmin` + postgres 超级用户 |
| Hive 元数据库（Ambari 托管 `MYSQL_SERVER`） | Hive Metastore | **由 Ambari 内部生成，无法从蓝图注入**（已知限制） |
| 服务账号（hive/hbase/ranger 等） | 组件运行 | 分散在配置与脚本 |

#### R4.2 保存要求

- 明文凭据**禁止**进入 Git、Terraform state 的明文输出、CI 日志。
- 凭据统一写入本地凭据文件（如 `.credentials/<cluster>.json`，权限 `0600`，目录加入 `.gitignore`），或外部密钥存储（Vault / K8s Secret），二选一并写明。
- Terraform 侧对敏感字段使用 `sensitive = true`；若使用远程 backend，state 必须加密。
- 支持轮换：轮换后集群可用，且旧凭据失效有记录。

#### R4.3 输出要求

- `terraform output -json` 可导出凭据（标记 sensitive），或提供 `credentials` 输出指向凭据文件路径。
- 输出内容包含：对象、用户名、口令、所在主机/库、用途、生成时间。
- Ambari 托管数据库的 root 凭据**必须**能取到（从 Ambari API 读取或改用外部数据库），否则 R4 不成立。

验收：新集群 `apply` 后生成凭据文件；`git grep` 与构建日志中无明文口令；凭据可被测试套件直接使用。

---

### R5 组件功能可用性测试

#### R5.1 触发与执行

- 集群声明完成后自动执行（`apply` 收尾或独立 `make verify`），可重复运行。
- 测试使用独立命名空间（目录/库/表/队列），结束后清理，不污染业务数据。

#### R5.2 用例矩阵（最小集）

| ID | 组件 | 操作与预期 | 证据 |
| --- | --- | --- | --- |
| SMK-AMB | Ambari | API 200；所有已声明服务 `STARTED`/健康；无 `INSTALL_FAILED` | 请求 ID、服务状态 |
| SMK-ZK | ZooKeeper | `ruok` 返回 `imok`；四字命令可用 | 返回内容 |
| SMK-HDFS | HDFS | 写入/读取测试文件；`fsck` 无缺失块；HA 时校验 active/standby | 命令输出、文件内容 |
| SMK-YARN | YARN | 提交短作业（wordcount/pi）至成功；RM UI 可访问 | application ID、最终状态 |
| SMK-MR | MapReduce | JobHistory 有记录；作业日志可查 | 作业 ID、日志 |
| SMK-HBASE | HBase | 建表 → put → get/scan → 删表 | shell 输出 |
| SMK-HIVE | Hive | beeline 建库建表 → 插入 → 查询 → 删除 | 查询结果 |
| SMK-RANGER | Ranger | Admin 登录；策略列表可读；插件健康（如启用） | API 响应、策略数 |
| SMK-VM | VictoriaMetrics | 写入/查询返回数据点 | 查询结果 |
| SMK-NET | 基础 | 三节点 FQDN 正反向解析、时间同步、端口连通 | 命令输出 |

#### R5.3 报告与门禁

- 输出机器可读报告（JSON/JUnit），包含用例、结果、耗时、证据位置。
- 失败时整体返回非 0 并指向失败组件；可作为 `apply` 后置门禁（`postcondition` 或 CI step）。
- 失败可在修复后单独重跑，不影响已建集群。

验收：新建集群后一次运行产出全绿报告；人为制造一个故障（如停 HBase）时，对应用例失败且定位准确。

---

## 5. 方案对比与推荐

| 维度 | A · provider P3 | B · converge 脚本 |
| --- | --- | --- |
| 状态与 `plan` | 真实资源，`plan` 可表达单对象变更 | 无 Terraform state，靠 `--check` 输出差异 |
| 增量能力 | 配置/服务/节点可 in-place（P3 完成后） | 全部场景可覆盖 |
| 首次部署 | 受 `ambari_cluster_deployment` 全 ForceNew 限制 | 不受限 |
| 交付周期 | 2–3 周 + 真实验收 | 3–5 天 |
| 维护成本 | 高（Go、SDK v2、版本兼容、发布分发） | 低（脚本，随链路演进） |
| 风险 | P2 成功部署未验收；provider 未发布 registry | 漂移需主动检查；与 Terraform 状态分离 |

**推荐**：本期以 **B** 落地 R2/R3/R4/R5，Terraform 负责 L0/L1 与输出；A 作为二期，先将 provider 的 `ambari_service`/`ambari_config` 补验收，再决定是否替换 B 的 L2/L3。

---

## 6. 验收标准

| ID | 验收项 | 判定方式 |
| --- | --- | --- |
| A1 | 变更粒度 | 改一个配置类型，计划只涉及该对象，无集群替换 |
| A2 | 增量耗时 | 配置 ≤ 5 min、加组件 ≤ 15 min、扩容 ≤ 10 min（不含服务重启） |
| A3 | 集群不重建 | 变更前后集群 ID、主机清单、已有服务状态不变 |
| A4 | 地址可用 | 输出中每个 URL 从目标网络可达（200/302/401/403） |
| A5 | 凭据安全 | 凭据文件存在且 `0600`；`git grep`/日志无明文口令；可轮换 |
| A6 | 功能测试 | `make verify` 全绿，报告归档；故障注入时定位准确 |
| A7 | 幂等 | 重复 `converge` / `apply` 无变更 |
| A8 | 漂移检测 | 手工删服务/改配置后，`converge --check` 或 `plan` 报差异 |

---

## 7. 里程碑

| 里程碑 | 内容 | 估时 |
| --- | --- | --- |
| M1 | 拆分 `triggers_replace`、抽出 `converge` 命令骨架、幂等框架 | 1–2 天 |
| M2 | R2 增量能力（配置、组件、扩缩容、回滚） | 3–5 天 |
| M3 | R3 输出 + R4 凭据（文件 0600、脱敏、轮换说明） | 1 天 |
| M4 | R5 功能测试套件 + 报告 + 门禁 | 2–3 天 |
| M5（可选） | provider P3 验收与替换 L2/L3 | 2–3 周 |

---

## 8. 风险与依赖

- **Ambari 配置版本语义**：配置是「类型 + tag」的版本模型，PUT 新 tag 后需要重启才生效；脚本必须跟踪 restart-required 状态。
- **Hive 元数据库凭据**：Ambari 托管 `MYSQL_SERVER` 的 root 口令内部生成、无法从蓝图注入；R4 需要额外方案（读取 Ambari 或改用外部 MySQL）。
- **扩缩容**：新增节点依赖 IP/FQDN 预分配与 Agent 注册；缩容 decommission 不可逆且耗时。
- **网络可达性**：从开发机到宿主机 28080 当前不通（仅 22/8081 开放），输出地址需以目标网络为准，必要时在宿主机执行或建隧道。
- **测试污染**：功能测试必须清理测试资源，避免残留库/表/队列影响下一轮。
- **provider 未发布**：若选择路线 A，需解决 dev_overrides/私有 registry 分发与版本锁定。

---

## 9. 待确认

| 编号 | 问题 | 默认建议 |
| --- | --- | --- |
| Q1 | 路线选 A（provider P3）、B（converge）还是先 B 后 A？ | 先 B 后 A |
| Q2 | 凭据保存位置：本地文件 / Vault / K8s Secret？ | 本地 `.credentials/`（0600）+ 后续接 Vault |
| Q3 | 功能测试深度：仅冒烟，还是包含 HA failover、Ranger 策略？ | 本期冒烟；HA failover 单独用例 |
| Q4 | 节点上限与缩容策略？ | 上限 10，缩容需显式确认 |
| Q5 | Hive/Ranger 是否列入本期（当前正在调试）？ | 列入，但作为增量场景的验证对象 |
| Q6 | 输出地址的 host 取值：复用 `ssh_target` 主机名，还是新增 `public_host` 变量？ | 新增 `public_host`，缺省取 `ssh_target` 的 host 部分 |

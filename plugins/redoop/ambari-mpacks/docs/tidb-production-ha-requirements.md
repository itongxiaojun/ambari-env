# TiDB 生产级高可用分布式集群与在线横向扩缩容需求说明书

- 文档版本：v1.0
- 日期：2026-12-20
- 适用仓库：`plugins/redoop/ambari-mpacks`
- 适用组件：`tidb` mpack（`TIDB`、`TIDB_PD`、`TIKV`、`TIDB`）
- 关联材料：
  - [TiDB mpack README](../mpacks/tidb/README.md)
  - [TiDB 验收记录](tidb-acceptance.md)
  - [组件测试记录](redoop-9.2.0-mpack-component-testing.md)
- 文档状态：Draft，待评审确认

## 1. 背景与现状

### 1.1 当前实现

当前 `tidb` mpack 版本为 `1.0.0.4`，安装 TiDB/TiKV/PD `8.5.0` 官方二进制，以 systemd 直接运行。

当前已验证和已实现的范围：

| 项目 | 当前情况 |
|---|---|
| 组件 | `TIDB_PD`、`TIKV`、`TIDB`，cardinality 均为 `1+` |
| PD 成员数 | 代码支持 `1`、`3`、`5` 个成员，拒绝偶数及其他数量 |
| TiKV/TiDB 实例数 | 代码支持一个或多个；按 Ambari 分配主机生成拓扑 |
| 初始多节点 | 代码按排序后的 PD 主机生成确定性 `initial-cluster` |
| 现场验证 | 只验证过 `1 PD + 1 TiKV + 1 TiDB` 单实例拓扑 |
| 当前 `redoop92` 状态 | PD node1、TiKV node2 已 `STARTED`；TiDB node3 仍为 `INSTALLED`；TiDB 启动时访问 TiKV 出现 `context deadline exceeded`，Service Check 失败 |
| 高可用 | 无多副本、无 PD quorum、无 TiDB 负载均衡 |
| 安全 | 内部 HTTP/gRPC 明文；只管理 root 密码 |
| 备份恢复 | 不支持 |
| 监控 | 不集成 TiDB/TiKV/PD 监控与告警 |
| 在线扩缩容 | 未实现、未验证；当前只有初始拓扑配置能力 |
| 升级 | 无滚动升级编排；未验证在线升级 |
| 支持范围 | Rocky Linux 8 x86_64、REDOOP/9.2.0；不含 TiFlash、TiCDC、TiUP 编排、跨区域 DR、ARM64 |

### 1.2 现状结论

当前 `redoop92` 上的 TiDB 是“三进程、单实例、功能验证形态”的部署：

- PD、TiKV、TiDB 分布在不同节点，但每个角色只有一个实例；
- 三个角色都运行在同一台物理主机的容器中，故障域相同；
- PD 是单点，TiKV 只有一个 store，TiDB 只有一个 SQL 入口；
- 当前 TiDB 启动失败，尚未形成可用集群。

因此，当前实现**不符合生产上线标准**，不能作为生产级高可用分布式集群对外承诺。

## 2. 目标

建设一个可在 `REDOOP/9.2.0` 上通过 Ambari mpack 部署和运维的 **TiDB 生产级高可用分布式集群**，并支持 **在线横向扩容和缩容**。

完成目标必须同时满足：

1. 至少 `3 PD + 3 TiKV + 2 TiDB` 的生产拓扑，并具备至少 3 个独立故障域；
2. PD、TiKV、TiDB 均具备节点级故障容忍能力；
3. 支持 TiDB、TiKV、PD 的在线扩容与缩容，扩容/缩容过程不丢数据、不破坏 quorum、不产生不可恢复的 under-replicated 状态；
4. 具备 TLS、RBAC/密码轮换、备份恢复、监控告警、滚动升级能力；
5. 通过干净生产集群的完整验收矩阵，并有可重复的证据；
6. 所有生产运维操作通过 Ambari mpack 的受控入口完成，禁止依赖未记录的手工命令。

## 3. 非目标

以下内容不在本需求第一阶段范围内，除非另行立项：

- TiFlash、TiCDC、TiMonitor、TiUP 集群编排；
- 跨区域容灾/多活、异地双活；
- Kubernetes TiDB Operator 或 TiDB Cloud；
- ARM64 平台；
- BIGTOP/3.3.0 之外的栈；
- 以本需求替代业务侧的应用改造、SQL 兼容性改造或容量评估；
- 用单机单副本拓扑冒充生产高可用。

## 4. 术语

| 术语 | 含义 |
|---|---|
| PD | Placement Driver，TiDB 集群的元数据、调度和 TSO 服务 |
| TiKV | 分布式事务型 Key-Value 存储层 |
| TiDB | 无状态 SQL 计算层 |
| Store | PD 中注册的一个 TiKV 实例 |
| Region | TiKV 数据分片和复制单位 |
| Replica | 一个 Region 的副本 |
| Quorum | PD 多数派；3 个 PD 需要至少 2 个存活 |
| 故障域 | 独立的主机、机架、可用区或物理服务器 |
| 扩容（scale-out） | 增加 TiDB/TiKV/PD 实例并纳入集群 |
| 缩容（scale-in） | 安全摘除 TiDB/TiKV/PD 实例并回收资源 |
| 生产可用 | 在约定故障模型下不丢数据、可恢复、可监控、可审计 |

## 5. 生产目标架构

### 5.1 最小生产拓扑

| 角色 | 最小实例数 | 说明 |
|---|---:|---|
| PD | 3 | 必须为奇数；生产禁止 1 个 PD |
| TiKV | 3 | 满足 `max-replicas=3`；每个 store 位于不同故障域 |
| TiDB | 2 | 无状态 SQL 层，前置负载均衡/HAProxy |
| 负载均衡 | 2 或外部高可用 LB | 提供 TiDB MySQL 端口统一入口 |

推荐规模：

- 3 PD + 3 TiKV + 2 TiDB：最小生产高可用配置；
- 5 PD + 5 TiKV + 3 TiDB：更大规模或更高容错要求；
- PD 数量必须是奇数，支持 3 或 5；生产不允许从 3 缩到 1。

### 5.2 故障域和主机

- 至少 3 个独立故障域；PD、TiKV、TiDB 不能全部落在同一台物理主机或同一个容器宿主机；
- 最小 6 台主机：3 台 TiKV，另 3 台承载 PD/TiDB；如要求角色严格分离，建议 8 台主机；
- 当前 `redoop92` 的 4 个节点全部位于同一物理主机，不能作为生产验收集群；
- PD/TiKV/TiDB 之间不得因同机 CPU、内存、磁盘 I/O 故障同时失效；
- 每台主机独立系统盘与数据盘，TiKV 使用独立 NVMe/SSD 数据盘。

### 5.3 参考资源基线

| 角色 | CPU | 内存 | 数据盘 | 备注 |
|---|---:|---:|---|---|
| PD | 8C+ | 16GB+ | 200GB SSD | 独立数据目录 |
| TiKV | 16C+ | 64GB+ | 1TB NVMe SSD | 单盘/多盘按容量评估；禁止与系统盘混用 |
| TiDB | 16C+ | 32GB+ | 200GB SSD | 无状态；日志盘可独立 |
| LB | 4C+ | 8GB+ | — | HAProxy/LVS/F5 或等价方案 |

资源基线需结合业务 QPS、数据量、压缩比、副本数和峰值延迟进行容量复核，不能直接按最低配置上线。

### 5.4 网络、操作系统和依赖

- Rocky Linux 8 x86_64；systemd；NTP 时间同步；
- 10GbE 或更高网络；PD/TiKV/TiDB 之间低延迟、无丢包；
- 主机名稳定、可双向解析；防火墙只开放所需端口；
- 关闭 swap；设置 `vm.max_map_count`、文件句柄、进程数限制；
- 独立数据盘、容量水位告警、磁盘健康检查；
- 所有组件使用固定版本 8.5.0，禁止混用未验证版本。

### 5.5 副本与调度

- PD `max-replicas=3`；
- 配置 `location-labels`（如 `zone,rack,host`）和 `strictly-match-label`，确保同一 Region 的 3 个副本分布在不同故障域；
- TiKV store 标签与主机故障域一致；
- 不允许单 store、双 store 或所有副本位于同一主机；
- 扩容后 PD 自动进行 Region 调度，缩容前必须完成 Region 迁移。

## 6. 功能需求

### FR-01 生产拓扑部署

mpack 必须支持在干净集群上声明并部署至少 `3 PD + 3 TiKV + 2 TiDB` 的生产拓扑，并校验：

- PD 数量为 3 或 5；
- TiKV 数量不少于 3，TiDB 数量不少于 2；
- 各角色主机、端口、数据目录不冲突；
- 故障域标签与主机分配满足要求；
- 所有组件版本为 8.5.0。

### FR-02 组件生命周期

mpack 必须提供幂等的 `INSTALL`、`CONFIGURE`、`START`、`STOP`、`RESTART`、`STATUS`、`VERSION_CHECK`、`SERVICE_CHECK` 能力；生产拓扑下 Service Check 必须覆盖所有已分配的 PD、TiKV、TiDB 主机。

### FR-03 高可用与故障切换

- PD 必须支持 3/5 成员 quorum，允许任一 PD 成员故障后继续选主；
- TiKV 必须支持 3 副本，允许任一 TiKV store 故障后 Region 自动恢复；
- TiDB 必须支持多实例和负载均衡，允许任一 TiDB 节点故障后 SQL 仍可用；
- 不得因单节点、单进程、单磁盘或单故障域故障导致整个集群不可用或数据丢失；
- 故障恢复后自动恢复成员、store、Region 和副本健康。

### FR-04 TiDB 在线扩容

支持在不停机情况下增加 TiDB 实例：

1. 预检查当前 TiDB/PD/TiKV 健康、容量、端口、版本、LB；
2. 添加 `TIDB` host component，安装/配置/启动；
3. 将新 TiDB 注册到负载均衡并等待健康检查通过；
4. 验证 SQL 连接、查询、事务、连接分发；
5. 操作完成后所有已分配 TiDB 主机均通过 Service Check。

### FR-05 TiKV 在线扩容

支持在不停机情况下增加 TiKV store：

1. 预检查磁盘、CPU、内存、网络、PD/TiKV 健康、副本状态；
2. 添加 `TIKV` host component，安装/配置/启动；
3. 等待 PD 中 store 状态为 `Up`；
4. 观察 Region 自动调度，确认没有 under-replicated/pending peer；
5. 验证数据读写、Region 分布、SQL 探测；
6. 扩容期间不得出现数据丢失或 PD quorum 丢失。

### FR-06 PD 在线扩容

支持在不停机情况下将 PD 从 3 扩容到 5：

1. 预检查当前 PD leader、quorum、成员列表、网络；
2. 通过 PD 成员加入流程增加新成员，不能只修改 `initial-cluster` 后直接启动；
3. 等待新成员加入、leader 选举稳定、所有成员互相可见；
4. 验证 quorum、leader、成员版本、成员地址；
5. 不允许产生偶数成员或超过 5 个成员。

### FR-07 TiDB 在线缩容

支持安全移除 TiDB 实例：

1. 从负载均衡摘除目标 TiDB，停止新连接；
2. 等待现有连接和事务结束，设置合理的 drain 超时；
3. 停止并移除 `TIDB` host component；
4. 确认剩余 TiDB 满足生产最小数量（至少 2）；
5. 验证 SQL 可用、LB 健康、Service Check 通过；
6. 缩容不得删除数据目录之外的业务数据；默认保留数据目录供审计/回滚。

### FR-08 TiKV 在线缩容

支持安全移除 TiKV store：

1. 预检查 Region 健康、副本数、剩余 store 数、容量；
2. 禁止在剩余 store 少于 3 或无法满足 `max-replicas=3` 时执行；
3. 通过 PD store offline/delete 流程让 Region 迁移；
4. 等待所有 Region 迁移完成、无 under-replicated/pending peer；
5. 停止并移除 `TIKV` host component；
6. 验证数据一致性、SQL 探测、PD store 列表；
7. 缩容失败必须能够中止或恢复，不能直接删除数据。

### FR-09 PD 在线缩容

支持从 5 个 PD 缩容到 3 个：

1. 预检查 quorum、leader、成员健康、Region 健康；
2. 通过 PD 成员移除流程移除目标成员；
3. 确保移除后剩余成员仍为奇数且不少于 3；
4. 验证 quorum、leader、成员列表、Service Check；
5. 禁止生产环境将 PD 缩容到 1 个或产生偶数成员。

### FR-10 扩缩容预检查与后检查

每次扩缩容必须执行结构化预检查和后检查，至少覆盖：

- PD leader、quorum、成员列表、版本；
- TiKV store Up 状态、Region 健康、副本数、under-replicated/pending peer；
- TiDB 实例状态、SQL 可用性、LB 健康；
- 主机 CPU/内存/磁盘/网络/端口/文件句柄；
- 故障域标签、版本兼容性、TLS 证书有效期；
- 目标操作是否会破坏最小实例数、quorum 或副本数。

预检查失败必须拒绝执行；后检查失败必须明确标记操作失败并给出恢复动作。

### FR-11 幂等、回滚和失败恢复

- 所有扩缩容命令必须幂等，重复执行不产生重复成员/store/主机组件；
- 扩容失败必须能清理未加入的实例，不得留下半加入成员；
- 缩容失败必须保持原集群可用，不得删除数据；
- 操作必须记录开始/结束、目标主机、执行人、结果、错误码、审计 ID；
- 失败后不得自动执行不可逆数据删除。

### FR-12 Ambari 集成入口

生产操作必须通过 Ambari mpack 的受控入口完成，至少提供：

- `SCALE_OUT_TIDB` / `SCALE_IN_TIDB`
- `SCALE_OUT_TIKV` / `SCALE_IN_TIKV`
- `SCALE_OUT_PD` / `SCALE_IN_PD`
- `SCALE_PRECHECK`、`SCALE_STATUS`
- 统一的 `SERVICE_CHECK` 和 `VERSION_CHECK`

命令必须支持结构化结果、超时、幂等键、操作审计，且不得在命令行、日志或 Ambari 输出中泄露 root 密码、TLS 私钥或备份凭据。

### FR-13 备份与恢复

- 支持 BR 全量备份、增量备份和 PITR（按业务 RPO 确认）；
- 支持 PD 元数据快照/备份；
- 支持备份到外部对象存储或受控备份目录；
- 提供恢复演练：恢复到干净集群并验证表结构、数据量、一致性和业务 SQL；
- 备份失败、备份窗口、保留周期、恢复 RPO/RTO 必须有监控和文档。

### FR-14 监控与告警

- 集成 TiDB Dashboard、Prometheus/Grafana 或集群现有监控；
- 至少监控：PD leader/quorum、TiKV store 状态、Region 健康、under-replicated/pending peer、TiDB QPS/延迟/连接数、磁盘/内存/CPU、slow query、备份状态、TLS 证书过期；
- 告警必须能通知到运维值班；
- 监控配置和仪表板需随 mpack 交付并可重复部署。

### FR-15 安全

- PD/TiKV/TiDB 内部通信、客户端连接支持 TLS；
- 证书签发、分发、轮换、过期监控；
- 支持 RBAC 和应用账号；root 密码支持轮换；
- 凭据存放在 Ambari PASSWORD/credential store，禁止写入配置文件、命令行、日志和 Git；
- 网络隔离、防火墙白名单、审计日志；
- 生产环境禁止明文 HTTP/gRPC。

### FR-16 滚动升级与迁移

- 支持 TiDB/TiKV/PD 的滚动升级，升级前备份，升级过程不中断 SQL；
- 支持从当前 `tidb` mpack `1.0.0.4` 单实例拓扑迁移到生产拓扑；
- 明确 mpack 版本升级/组件模型变更的迁移步骤，不能静默覆盖旧 release；
- 升级失败可回滚到上一版本，数据和配置不丢失。

### FR-17 文档与运维手册

必须交付：

- 生产部署手册；
- 扩容/缩容手册；
- PD/TiKV/TiDB 故障处理手册；
- 备份恢复手册；
- 监控告警说明；
- TLS/证书轮换手册；
- 滚动升级与回滚手册；
- 已知限制和容量规划说明。

## 7. 非功能需求

| 类别 | 要求 |
|---|---|
| 可用性 | 允许任一 PD、任一 TiKV、任一 TiDB 节点故障；不得单点；目标可用性由业务确认，建议不低于 99.95% |
| 数据可靠性 | 3 副本；故障切换后无数据丢失；Region 恢复完成前不得继续缩容 |
| 可恢复性 | RPO/RTO 需业务确认；建议 RPO ≤ 5 分钟、RTO ≤ 1 小时，并通过恢复演练验证 |
| 可扩展性 | TiDB/TiKV 在线扩容；PD 支持 3→5；扩缩容期间 SQL 不中断 |
| 性能 | 上线前完成业务基准测试；扩容后吞吐/延迟不退化；缩容前确认剩余容量 |
| 安全性 | TLS、RBAC、密码轮换、审计、最小权限、凭据不落盘明文 |
| 可观测性 | 指标、日志、告警、Dashboard、备份状态可观测 |
| 可维护性 | 操作幂等、可审计、可回滚；错误信息定位到组件/主机/阶段 |
| 兼容性 | REDOOP/9.2.0、Rocky Linux 8 x86_64；其他栈/ARM64 需另行验证 |
| 容量 | TiKV 磁盘水位、PD/TiDB 资源、网络带宽有阈值告警和扩容触发策略 |

## 8. 验收标准

生产上线前必须完成以下验收，缺一不可：

### 8.1 干净集群部署

- [ ] 新建至少 6 节点（或满足故障域要求的 8 节点）生产验收集群；
- [ ] 部署 3 PD + 3 TiKV + 2 TiDB，全部 `STARTED`；
- [ ] PD 有且仅有一个 leader，quorum 健康；
- [ ] 3 个 TiKV store 全部 `Up`，3 副本正常；
- [ ] 2 个 TiDB 均可通过 LB 提供 SQL；
- [ ] Service Check、Version Check 全部通过。

### 8.2 高可用故障矩阵

- [ ] 停止/杀死 PD leader：自动选主，SQL 继续可用，无数据丢失；
- [ ] 停止一个 PD follower：quorum 保持，集群正常；
- [ ] 停止一个 TiKV store：Region 自动恢复，SQL 可读可写，无数据丢失；
- [ ] 停止一个 TiDB：LB 将流量切到剩余 TiDB，SQL 不中断；
- [ ] 单台主机/网络/磁盘故障演练：满足 RTO/RPO；
- [ ] 故障恢复后成员/store/Region/副本全部恢复正常。

### 8.3 在线扩容

- [ ] TiDB 2→3：在线加入、LB 注册、Service Check 通过；
- [ ] TiKV 3→4：在线加入、store Up、Region 重新平衡、无 under-replicated；
- [ ] PD 3→5：在线加入、quorum/leader 正常、成员列表一致；
- [ ] 扩容全过程 SQL 不中断、数据不丢失。

### 8.4 在线缩容

- [ ] TiDB 3→2：摘除 LB、等待连接结束、Service Check 通过；
- [ ] TiKV 4→3：store offline、Region 迁移完成、无 under-replicated；
- [ ] PD 5→3：成员移除、quorum/leader 正常；
- [ ] 拒绝缩容到 3 PD 以下、3 TiKV 以下或 2 TiDB 以下；
- [ ] 缩容失败可中止/恢复，不删除数据。

### 8.5 安全、备份、监控、升级

- [ ] TLS 全链路启用并完成证书轮换；
- [ ] RBAC、root 密码轮换、凭据管理验证；
- [ ] BR 全量/增量/PITR 备份和恢复演练通过；
- [ ] PD 快照/元数据备份验证；
- [ ] Prometheus/Grafana/TiDB Dashboard 与告警验证；
- [ ] 滚动升级、升级失败回滚验证；
- [ ] 当前 `1.0.0.4` 单实例迁移到生产拓扑验证。

### 8.6 证据

- [ ] 所有操作保留 Ambari request/task ID、mpack operation ID、快照 ID；
- [ ] 关键指标、SQL 验证、Region/store/成员状态、故障注入日志和恢复记录落盘；
- [ ] 结果可被独立复核。

## 9. 交付物

1. 新版本 `tidb` mpack（不覆盖旧版本）；
2. 多节点/多副本安装、配置、Service Check 代码；
3. 在线扩缩容 custom commands 和预检/后检/回滚脚本；
4. TLS、备份恢复、监控告警集成配置；
5. 生产部署/扩缩容/故障处理/备份恢复/升级手册；
6. 单元测试、静态校验、构建产物和干净集群验收证据；
7. 更新后的 CheckList 和验收报告。

## 10. 风险、依赖和待确认项

| 项 | 说明 | 需要确认 |
|---|---|---|
| 生产集群 | 当前 4 节点、同物理主机的容器集群不满足生产故障域要求 | 新建 6/8 节点生产验收集群 |
| 当前故障 | 现有 `1.0.0.4` TiDB 启动失败，TiKV 请求超时 | 先定位磁盘/I/O/网络/版本问题，不能在生产基线带病上线 |
| RPO/RTO | 备份策略和恢复目标未确认 | 业务确认 RPO/RTO 与备份保留周期 |
| 负载均衡 | 当前没有 TiDB SQL 负载均衡 | 选择 HAProxy/LVS/F5/现有 LB 方案 |
| TLS | 当前无 TLS | 确认 CA、证书签发、轮换周期 |
| 备份目标 | 未指定对象存储/备份目录 | 确认备份介质和权限 |
| 监控 | 当前无 TiDB 监控 | 确认 Prometheus/Grafana/TiDB Dashboard 接入方式 |
| 容量 | 当前磁盘占用高，无法作为生产容量基线 | 完成容量评估和磁盘规划 |
| mpack 迁移 | 直接 UPDATE 已部署组件模型可能被 Ambari 拒绝 | 设计显式迁移/回滚流程，禁止静默覆盖 |
| TiFlash/TiCDC | 不在本阶段范围 | 如业务需要另行立项 |

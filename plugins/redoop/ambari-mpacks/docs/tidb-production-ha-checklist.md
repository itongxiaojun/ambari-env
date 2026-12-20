# TiDB 生产级高可用分布式集群与在线横向扩缩容 CheckList

- 需求：[tidb-production-ha-requirements.md](tidb-production-ha-requirements.md)
- 日期：2026-12-20
- 适用：`plugins/redoop/ambari-mpacks` / `tidb` mpack
- 状态口径：`TODO` / `IN_PROGRESS` / `BLOCKED` / `DONE` / `N/A`
- 证据目录建议：`docs/evidence/tidb-production-ha/`

## 当前基线

| 项目 | 当前状态 |
|---|---|
| mpack 版本 | `1.0.0.4` |
| 组件 | `TIDB_PD`、`TIKV`、`TIDB`，cardinality `1+` |
| 当前 `redoop92` 拓扑 | 1 PD（node1）+ 1 TiKV（node2）+ 1 TiDB（node3） |
| 当前 TiDB 状态 | PD/TiKV `STARTED`，TiDB 组件 `INSTALLED`；Service Check 失败 |
| 已现场验证拓扑 | 仅 `1 PD + 1 TiKV + 1 TiDB` |
| 多 PD / 多 TiKV | 代码有初始拓扑实现，未现场验证 |
| 在线扩缩容 | 未实现、未验证 |
| TLS / 备份 / 监控 / 滚动升级 | 不支持或未验证 |

## 阶段 0：基线与决策

| ID | 阶段 | 检查项 | 优先级 | 状态 | 证据/备注 |
|---|---|---|---|---|---|
| P0-1 | P0 | 记录当前 `1.0.0.4` 能力、限制、当前 `redoop92` 状态和失败证据 | P0 | DONE | `tidb-acceptance.md`、`redoop-9.2.0-mpack-component-testing.md` |
| P0-2 | P0 | 定位并修复当前 TiDB 启动失败（TiKV `context deadline exceeded`）；不得带病进入生产验收 | P0 | BLOCKED | 当前 TiDB 组件 `INSTALLED`，Service Check 失败 |
| P0-3 | P0 | 确认生产拓扑、最小实例数、故障域、RPO/RTO、可用性目标 | P0 | TODO | 需求第 5/7 节 |
| P0-4 | P0 | 规划生产验收集群：至少 6 台（严格角色隔离 8 台）、独立故障域、独立数据盘 | P0 | TODO | 当前 4 节点同物理主机不满足 |
| P0-5 | P0 | 确认从 `1.0.0.4` 迁移到生产拓扑的方案、回滚方案和不丢数据要求 | P0 | TODO | Ambari 组件模型变更需显式迁移 |

## 阶段 1：目标架构和平台

| ID | 阶段 | 检查项 | 优先级 | 状态 | 证据/备注 |
|---|---|---|---|---|---|
| P1-1 | P1 | 设计 `3 PD + 3 TiKV + 2 TiDB` 最小生产拓扑和主机反亲和布局 | P0 | TODO | 至少 3 个故障域 |
| P1-2 | P1 | 设计 PD/TiKV/TiDB 端口、数据目录、日志目录和系统参数基线 | P0 | TODO | 参考需求第 5.3/5.4 节 |
| P1-3 | P1 | 配置 PD `max-replicas=3`、`location-labels`、`strictly-match-label` | P0 | TODO | Region 三副本跨故障域 |
| P1-4 | P1 | 设计 TiDB SQL 负载均衡/HAProxy 方案和健康检查、摘除/恢复流程 | P0 | TODO | 至少 2 个 TiDB |
| P1-5 | P1 | 完成容量、磁盘水位、网络带宽、CPU/内存基线评估和扩容阈值定义 | P1 | TODO | 不能以当前 96% 磁盘作为生产基线 |

## 阶段 2：mpack 实现

| ID | 阶段 | 检查项 | 优先级 | 状态 | 证据/备注 |
|---|---|---|---|---|---|
| P2-1 | P2 | 新版本 mpack 支持生产组件模型：PD 3/5、TiKV 3+、TiDB 2+，并校验最小数量 | P0 | TODO | 不覆盖旧 release |
| P2-2 | P2 | 实现多 PD 初始集群、多 TiKV store、多 TiDB 的安装/配置/启动 | P0 | TODO | 现有代码仅初始多节点实现，未验证 |
| P2-3 | P2 | Service Check 覆盖所有已分配 PD/TiKV/TiDB 主机、成员、store、Region、SQL | P0 | TODO | 当前单实例检查已存在 |
| P2-4 | P2 | 实现幂等的 INSTALL/CONFIGURE/START/STOP/RESTART/STATUS/VERSION_CHECK | P0 | TODO | 生产拓扑下重复执行不产生副作用 |
| P2-5 | P2 | 实现扩缩容受控命令：`SCALE_OUT_TIDB/TIKV/PD`、`SCALE_IN_TIDB/TIKV/PD`、`SCALE_PRECHECK`、`SCALE_STATUS` | P0 | TODO | 需求 FR-12 |
| P2-6 | P2 | 实现统一预检查/后检查：PD leader/quorum、store Up、Region 健康、副本、容量、端口、版本、故障域 | P0 | TODO | 预检失败必须拒绝 |
| P2-7 | P2 | 实现结构化结果、操作审计、超时、幂等键、错误码和脱敏 | P0 | TODO | 禁止泄露密码/私钥 |
| P2-8 | P2 | 实现扩容失败清理、缩容失败中止/恢复、不可逆删除保护 | P0 | TODO | 需求 FR-11 |
| P2-9 | P2 | 设计并实现从 `1.0.0.4` 单实例到生产拓扑的显式迁移路径 | P0 | TODO | 禁止静默覆盖或丢数据 |
| P2-10 | P2 | 补齐单元测试、静态校验、构建和重复构建一致性验证 | P1 | TODO | 新版本归档/摘要记录 |

## 阶段 3：安全

| ID | 阶段 | 检查项 | 优先级 | 状态 | 证据/备注 |
|---|---|---|---|---|---|
| P3-1 | P3 | 启用 PD/TiKV/TiDB 内部和客户端 TLS | P0 | TODO | 当前为明文 HTTP/gRPC |
| P3-2 | P3 | 实现证书签发/分发/轮换/过期告警 | P0 | TODO | 不能只验证首次签发 |
| P3-3 | P3 | 实现 RBAC、应用账号、root 密码轮换和凭据托管 | P0 | TODO | 密码不得写入文件/命令行/日志 |
| P3-4 | P3 | 配置网络隔离、防火墙白名单、审计日志 | P1 | TODO | 生产环境禁止明文 |
| P3-5 | P3 | 验证 TLS 故障、证书过期、错误证书和轮换流程 | P1 | TODO | 负向测试 |

## 阶段 4：高可用与故障恢复

| ID | 阶段 | 检查项 | 优先级 | 状态 | 证据/备注 |
|---|---|---|---|---|---|
| P4-1 | P4 | 故障注入：停止 PD leader，验证自动选主、SQL 可用、无数据丢失 | P0 | TODO | 记录 RTO |
| P4-2 | P4 | 故障注入：停止 PD follower，验证 quorum 保持 | P0 | TODO | 3 PD 场景 |
| P4-3 | P4 | 故障注入：停止一个 TiKV store，验证 Region 自动恢复和 3 副本健康 | P0 | TODO | 不得 under-replicated |
| P4-4 | P4 | 故障注入：停止一个 TiDB，验证 LB 切换和 SQL 连续性 | P0 | TODO | 2 TiDB 场景 |
| P4-5 | P4 | 主机、网络、磁盘故障演练；验证故障域隔离 | P0 | TODO | 不能只在同一物理主机内测试 |
| P4-6 | P4 | 记录故障恢复时间、RPO/RTO、数据一致性和恢复后 Service Check | P0 | TODO | 需求第 8.2 节 |

## 阶段 5：在线扩容

| ID | 阶段 | 检查项 | 优先级 | 状态 | 证据/备注 |
|---|---|---|---|---|---|
| P5-1 | P5 | 扩容预检查：PD/TiKV/TiDB 健康、quorum、Region、容量、端口、版本、LB | P0 | TODO | 预检失败拒绝 |
| P5-2 | P5 | TiDB 2→3：在线加入、LB 注册、SQL 验证、Service Check | P0 | TODO | 不中断 SQL |
| P5-3 | P5 | TiKV 3→4：在线加入、store Up、Region 自动平衡、无 under-replicated | P0 | TODO | 观察 Region 迁移完成 |
| P5-4 | P5 | PD 3→5：通过 PD 成员加入流程扩容，验证 quorum/leader/成员列表 | P0 | TODO | 不能只改 initial-cluster |
| P5-5 | P5 | 扩容全过程数据不丢失、SQL 不中断、监控/审计记录完整 | P0 | TODO | 需求 FR-04~06 |
| P5-6 | P5 | 扩容失败回滚/清理：不留下半加入成员/store/主机组件 | P0 | TODO | 需求 FR-11 |
| P5-7 | P5 | 扩容后检查：所有成员/store/Region/副本/SQL 通过 | P0 | TODO | 记录操作 ID |

## 阶段 6：在线缩容

| ID | 阶段 | 检查项 | 优先级 | 状态 | 证据/备注 |
|---|---|---|---|---|---|
| P6-1 | P6 | 缩容预检查：最小实例数、PD quorum、副本、Region 健康、容量 | P0 | TODO | 不允许低于生产最小值 |
| P6-2 | P6 | TiDB 3→2：LB 摘除、连接 drain、停止/移除、SQL 验证 | P0 | TODO | 不中断现有事务 |
| P6-3 | P6 | TiKV 4→3：store offline/delete、Region 迁移完成、无 under-replicated | P0 | TODO | 不丢数据 |
| P6-4 | P6 | PD 5→3：成员移除、quorum/leader 验证 | P0 | TODO | 禁止 5→偶数或 3→1 |
| P6-5 | P6 | 拒绝危险操作：低于 3 PD、3 TiKV、2 TiDB，或副本不足 | P0 | TODO | 负向测试 |
| P6-6 | P6 | 缩容失败中止/恢复；不删除数据目录和业务数据 | P0 | TODO | 需求 FR-08/09 |
| P6-7 | P6 | 缩容后检查：PD/TiKV/TiDB/Region/SQL/LB 全部正常 | P0 | TODO | 记录操作 ID |

## 阶段 7：备份、监控与升级

| ID | 阶段 | 检查项 | 优先级 | 状态 | 证据/备注 |
|---|---|---|---|---|---|
| P7-1 | P7 | 实现 BR 全量/增量备份和 PITR，配置备份周期、保留策略和监控 | P0 | TODO | RPO 按业务确认 |
| P7-2 | P7 | 实现 PD 元数据快照/备份和恢复 | P0 | TODO | 与 BR 分开验证 |
| P7-3 | P7 | 恢复演练：恢复到干净集群，校验表结构、数据量、一致性和业务 SQL | P0 | TODO | 记录 RTO |
| P7-4 | P7 | 集成 Prometheus/Grafana/TiDB Dashboard，覆盖 PD/TiKV/TiDB 指标 | P0 | TODO | 当前无 |
| P7-5 | P7 | 配置告警：PD leader/quorum、store down、Region 异常、磁盘、延迟、备份失败、证书过期 | P0 | TODO | 告警到达验证 |
| P7-6 | P7 | 实现滚动升级和失败回滚，验证升级期间 SQL 不中断 | P0 | TODO | 备份先行 |
| P7-7 | P7 | 验证备份恢复、监控、升级、回滚的负向路径 | P1 | TODO | 记录失败处理 |

## 阶段 8：验收与交付

| ID | 阶段 | 检查项 | 优先级 | 状态 | 证据/备注 |
|---|---|---|---|---|---|
| P8-1 | P8 | 在干净生产验收集群部署 3 PD + 3 TiKV + 2 TiDB，全部 STARTED | P0 | TODO | 至少 6 台/3 故障域 |
| P8-2 | P8 | 执行第 8 节完整验收矩阵：HA、扩容、缩容、TLS、备份、监控、升级 | P0 | TODO | 需求第 8 节 |
| P8-3 | P8 | 保存 Ambari request/task、mpack operation、快照、SQL/指标/故障日志证据 | P0 | TODO | `docs/evidence/tidb-production-ha/` |
| P8-4 | P8 | 交付生产部署、扩缩容、故障处理、备份恢复、升级手册 | P0 | TODO | 需求 FR-17 |
| P8-5 | P8 | 构建并发布新版本 mpack，不覆盖旧版本，记录归档/摘要/Nexus 路径 | P1 | TODO | 待用户确认发布目标 |
| P8-6 | P8 | 更新 CheckList、验收报告和已知限制；完成用户验收 | P0 | TODO | 缺一项不得宣称生产可用 |

## 完成定义

只有以下条件全部满足，才可标记为“生产可用”：

- [ ] `3 PD + 3 TiKV + 2 TiDB` 生产拓扑在干净集群部署成功；
- [ ] 单 PD、单 TiKV、单 TiDB 故障均不导致数据丢失或服务永久不可用；
- [ ] TiDB/TiKV/PD 在线扩容和缩容全部通过，且危险缩容被拒绝；
- [ ] TLS、RBAC、备份恢复、监控告警、滚动升级均通过验证；
- [ ] 当前 TiDB 启动失败已解决，且不存在未说明的单点；
- [ ] 验收证据、运维手册和新版本 mpack 已交付。

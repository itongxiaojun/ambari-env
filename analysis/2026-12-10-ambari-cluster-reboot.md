# 2026-12-10 Ambari 集群重启后异常分析

## 结论

宿主机在 **2026-12-10 11:33（Asia/Shanghai）** 重启。Docker 容器随重启自动拉起，但 Ambari 集群内的组件进程没有自动启动，导致 56 个 HostComponent 全部变为 `INSTALLED`，告警从少量容量告警扩大为 37 CRITICAL / 33 UNKNOWN。

已执行恢复：按 ZK → HDFS → YARN/MR2 → HBASE → RANGER → HIVE 顺序启动服务，并处理 Ranger PID 目录、HDFS checkpoint。当前 9 个服务均为 `STARTED`，Hive 查询恢复；仍有 4 个 CRITICAL 属于容量/时间线读取器问题。

## 时间线

| 时间（CST） | 事件 |
| --- | --- |
| 11:33 | 宿主机重启；3 个 `ambari-cluster-node*` 容器自动启动 |
| 11:33:38 | 容器内 `ambari-server` 启动脚本开始执行 |
| 11:35:16 | 启动脚本等待 HTTP 8080 超过 90s，systemd 标记 `ambari-server.service` failed；但 Java 进程 370 继续运行，随后 API 可用 |
| 11:33–12:20 | 56 个组件保持 `INSTALLED`；所有守护进程端口拒绝连接 |
| 12:20–12:27 | 执行 `cluster-init.sh recover-hive`，启动服务 |
| 12:28 | Hive Metastore/HiveServer2 进程起来，10000/9083 开始监听，Hive 告警转 OK |
| 12:29 | 进入 HDFS safemode 执行 `saveNamespace`，checkpoint 告警转 OK |

## 根因

1. **宿主机重启后组件未自动恢复**
   - 容器 restart policy 只保证容器启动，不保证 Ambari 管理的守护进程启动。
   - Agent 起来后上报组件为 `INSTALLED`；Ambari DB 的 desired state 仍是 `STARTED`，但没有自动触发启动。
   - 因此 56 个组件全部显示 `INSTALLED`，所有端口拒绝连接，告警级联放大。

2. **Ambari Server 启动脚本超时**
   - `/etc/rc.d/init.d/ambari-server start` 等待 HTTP 8080 只有 90s；本次启动（DB 检查/加载）超过 90s。
   - systemd 记录 `failed`，但 Java 进程没有被杀，Ambari API 实际可用；这是“UI 正常但 systemd 显示 failed”的原因。

3. **Ranger PID 目录丢失**
   - 重启后 `/run` tmpfs 清空，`/var/run/ranger` 不存在。
   - Ranger 组件的 status 脚本报 `Ranger PID directory must be a real directory`，导致 Ranger 状态检查失败。
   - 已手工创建 `/var/run/ranger`（ranger:hadoop），Ranger Admin 进程和 6080 端口随后恢复。

4. **Timeline Reader 启动失败**
   - TIMELINE_READER 启动时会拉起内嵌 ATS HBase；本次启动脚本在 `hbase_service.py` 的进程身份检查处失败：
     `Refusing process 80494: command line does not match expected service identity`。
   - 进程 80494 实际是 ATS HBase RegionServer，已运行；TIMELINE_READER 仍保持 `INSTALLED`，8198 未监听。

5. **HDFS checkpoint 过期**
   - 重启前最后一次 checkpoint 约 15h57m；HA 自动 checkpoint 未及时完成。
   - 已在 active NameNode 上执行 safemode + `saveNamespace`，告警清除。

## 当前状态（2026-12-10 12:30）

| 项 | 状态 |
| --- | --- |
| Ambari Web | `http://192.168.100.103:28080/` HTTP 200 |
| 服务 | 9 个服务 `STARTED`（TEZ `INSTALLED`） |
| HostComponent | 31 `STARTED` / 25 `INSTALLED`（客户端 + TIMELINE_READER） |
| Hive | Metastore 9083、HiveServer2 10000 监听；`select 1` 成功 |
| HDFS | HA active=`nn2`；checkpoint 已刷新 |
| Ranger | 6080 监听，首页 302；`ranger_admin_password_check` 仍 WARNING |
| 告警 | 77 OK / 2 WARNING / 4 CRITICAL / 3 UNKNOWN |
| 剩余 CRITICAL | DataNode storage ×2、datanode_storage_percent ×1（84%，EX-01 已豁免）、TIMELINE_READER webui ×1 |

## 建议

1. 给 `ambari-server` 启动脚本增加超时（>180s）并等待 PostgreSQL 就绪；启动失败时不要留下“systemd failed 但进程仍在”的状态。
2. 容器/主机启动后增加一次性 `start services` 编排（按依赖顺序），或把 Ambari 组件纳入 systemd 自启。
3. 在容器镜像/ tmpfiles.d 中预创建 `/var/run/ranger`，避免重启后 Ranger 状态检查失败。
4. 复核 TIMELINE_READER 与 ATS HBase 的 PID/身份检查；必要时改为通过 YARN 服务重启触发。
5. 复核 Ranger 告警脚本与 DB 中 admin 口令是否一致。
6. DataNode 84% 告警仍按 [EX-01](../docs/terraform-ambari-alert-exemptions.md) 管理，扩容或清理后再复核。

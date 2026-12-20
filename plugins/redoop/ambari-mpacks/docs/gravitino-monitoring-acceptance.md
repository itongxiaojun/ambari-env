<!--
Licensed to the Apache Software Foundation (ASF) under one or more
contributor license agreements. See the NOTICE file distributed with
this work for additional information regarding copyright ownership.
The ASF licenses this file to You under the Apache License, Version 2.0
(the "License"); you may not use this file except in compliance with
the License. You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
-->

# Gravitino 1.0.0.5 Ambari 监控集成验收

- 日期：2026-12-19（Asia/Shanghai；运行日志时间另注 UTC）
- 管理包：`gravitino` **1.0.0.5**
- 服务：`GRAVITINO` / `GRAVITINO/1.0`，组件 `GRAVITINO_SERVER`，node1
- 集群：`ambari-cluster`（id 2），Ambari 3.1.0，BIGTOP/3.3.0
- 实现与安装说明：[gravitino-monitoring-install.md](gravitino-monitoring-install.md)、
  [gravitino README](../mpacks/gravitino/README.md)
- 状态：**DEPLOYED；SkyWalking 端到端已验证；Pinpoint 端到端验收被既有 HBase/HDFS
  故障阻塞，按验收决定停止并记录**

## 1. 结论

本次变更在 `gravitino` mpack 中增加了 17 个 Ambari 可配置字段（11 个
`pinpoint_*`、6 个 `skywalking_*`），由配置渲染路径生成 Gravitino 的
`/etc/gravitino/ambari/gravitino-env.sh`，并在下一个服务启动周期同时挂载
Pinpoint 4.0.1 和 SkyWalking 9.8.0 两个 Java Agent。1.0.0.5 已在 node1 的
`GRAVITINO` 服务上更新生效；代码与字段定义测试、mpack UPDATE、配置保存、
重启、SERVICE_CHECK 和 VERSION_CHECK 均已完成。

SkyWalking 验证闭环成功：OAP 能查到 `GRAVITINO` 服务，并能查询到该 Agent 产生的
HTTP、H2/JDBC 和 DBCP trace。

Pinpoint Agent 已按配置挂载到 Gravitino JVM，Collector 的 PingStream 也保持连接，
但新 Agent 的 `AgentInfo` 注册与 metadata RPC 持续超时，`/api/applications` 也
超时。阻塞来自既有依赖服务：HBase 的存储服务不可用，根因是宿主根文件系统被占满后
非 root 可用空间为 0，HDFS NameNode 因此处于 resource safe mode，HBase Master
无法完成初始化。为恢复 Pinpoint，已按批准启动 HBase 并定位到 HDFS/宿主磁盘根因；
根据用户决定，不再修改磁盘或删除数据，Pinpoint 端到端验证保留为阻塞项。

## 2. 代码和包变更

- 版本：`gravitino/1.0.0.5`，`GRAVITINO/1.0`，软件仍为 Apache Gravitino 1.3.0。
- `extensions/GRAVITINO/1.0/services/GRAVITINO/configuration/gravitino-env.xml`
  新增 17 个监控字段及其默认值，全部带 `on-ambari-upgrade add="true"`；布尔字段为
  `boolean`，Pinpoint 四个端口为 1–65535 的 `int`。
- `.../themes/theme.json` 新增这些字段的 placement/widgets；启用开关使用
  `checkbox`。
- `.../package/scripts/runtime.py` 新增 Agent 配置解析、文件校验、环境渲染和解析结果
  校验。渲染结果写入 `GRAVITINO_DEBUG_OPTS`（始终写出，包括空值）和
  `SW_AGENT_*` / `SW_LOGGING_DIR`；同时不再需要主机级 systemd drop-in。
- `README.md` 新增 Monitoring Agents 说明；`tests/test_gravitino.py` 增加 7 项
  监控测试，最终共 **21 项**。本地和临时目标仓库测试均通过；目标静态校验为 16 个
  文件。
- `source.json` 仍保留历史 `IMPLEMENTED_PENDING_ACCEPTANCE` 标记；该标记由既有测试
  断言，不改动。本页记录的是 1.0.0.5 部署验收。

制品（构建于目标主机，未上传 Nexus）：

| 文件 | SHA-256 |
| --- | --- |
| `/tmp/gravitino-build-1.0.0.5-a/gravitino-1.0.0.5.tar.gz` | `e73fa0165b72c47d3abb5a936b567fdcb94840c350c9acd895b8ad8ce0914b7e` |
| `/tmp/gravitino-build-1.0.0.5-a/gravitino-bundle.bundle.tar.gz` | `80e4e662fa86fcd8d2fc178050370937a94563f2e7ec52d454e722b51817c133` |

SkyWalking Agent 9.8.0 安装于 `/opt/skywalking-agent/9.8.0`，主 jar 为
`/opt/skywalking-agent/9.8.0/skywalking-agent.jar`（SHA-256
`b3773aee2eeb9bcffaf6cac8183a111c71c2092207151b7e5f9e5f18bfe4593a`）；Pinpoint
Agent 4.0.1 使用既有
`/opt/pinpoint-agent/4.0.1/pinpoint-bootstrap-4.0.1.jar`。两个 Agent 发行包都是主机
前置条件，管理包不下载也不升级它们。

## 3. 部署记录

### 3.1 mpack 更新

本次开始前，磁盘上的 mpack 内置定义快照
`62c107968e0d4dd7d3ee109566ca473f7fc0433a86d33e6cf345b81da8568a1a` 缺失，导致
计划生成报 `Definition snapshot is unavailable`。在
`/var/lib/ambari-server/mpack-store/snapshots-ram` 中存在完整副本，已复制回
`snapshots`，未重置或修改 mpack 控制记录。

随后生成并提交 UPDATE：

| 项 | 值 |
| --- | --- |
| 变更 | `gravitino/1.0.0.4` → `gravitino/1.0.0.5`（UPDATE，maintenance=true，activate=true） |
| 计划 | `5bce6ae9-27aa-4925-990a-e6dffe749d85`，digest `6f55299b3283dcb1325803bea08532b05ae2eea17d3fd508af060b77289808c8` |
| catalog revision | 896 |
| plan 要求 | maintenance required=true，restart required=false |
| 操作 | `fce4f9ed-3436-4904-b1ec-f055e56c994b` |
| 结果 | generation **300**，`SUCCEEDED` |
| 生效快照 | `b5b5c98dc7d81bb498f1f9baeaa728314bf2238a248b595b096414ea0b07a473` |
| previous snapshot | `8ef481bac17a07041f6aecdb85a45fb50a32276a27cf39212619f754799a5c32` |

生效快照内
`resources/extensions/GRAVITINO/1.0/services/GRAVITINO/configuration/gravitino-env.xml`
可检出 17 个监控属性；同服务的 `themes/theme.json` 可检出 34 处
`pinpoint_*`/`skywalking_*` 引用，说明部署后的定义已包含前端字段和映射。

### 3.2 前端配置保存

通过 Ambari desired-config/service-config API 保存 `gravitino-env`（与配置页面同一
路径）：

- 新 tag：`GRAVITINO_MONITORING_1797652965`
- 旧 tag：`ADD_SERVICE_1797600796260`
- 保存后属性总数：**31**，其中新增监控属性 **17**
- note：`Enable Ambari-managed Pinpoint and SkyWalking Java Agent monitoring for GRAVITINO`
- 显式保存的 agent id / instance name 均为 `node1-gravitino`

验证脚本在保存后重新读取 desired config，确认旧属性保留、全部 17 个监控字段为预期
值；服务配置版本由此创建。脚本和结果保存在目标主机
`/home/fireflyer/gravitino-monitoring-deploy-20261219/gravitino_agent_config.py`
和 `agent-config-result.json`。

### 3.3 服务重启与旧 drop-in 移除

| 步骤 | Ambari 请求/任务 | 结果 |
| --- | --- | --- |
| 首次停止 | 请求 1263，task 3362 | `ABORTED`：Ambari Agent 在命令下发窗口丢失心跳，STOP 未执行 |
| 重试停止 | 请求 1266，task 3365 | `COMPLETED`；systemd unit 变为 `inactive (dead)` |
| 移除旧 drop-in | `/etc/systemd/system/ambari-gravitino.service.d/pinpoint.conf` | 已删除；`DropInPaths` 为空；已执行 `systemctl daemon-reload` |
| 启动 | 请求 1267，task 3366 | `COMPLETED`；`GRAVITINO` / `GRAVITINO_SERVER` 为 `STARTED` |
| 服务检查 | 请求 1268，task 3367 | `COMPLETED`（`GRAVITINO_SERVICE_CHECK`） |
| 版本检查 | 请求 1269，task 3368 | `COMPLETED`（`VERSION_CHECK`） |

旧 drop-in 备份在
`/home/fireflyer/gravitino-monitoring-backup-20261219/pinpoint.conf`。启动后验证：

- `/etc/gravitino/ambari/gravitino-env.sh` 中存在
  `GRAVITINO_DEBUG_OPTS`、`SW_AGENT_NAME=GRAVITINO`、
  `SW_AGENT_INSTANCE_NAME=node1-gravitino`、
  `SW_AGENT_COLLECTOR_BACKEND_SERVICES=node1.ambari-cluster.local:11800`、
  `SW_LOGGING_DIR=/var/log/gravitino/skywalking-agent`。
- Gravitino JVM PID 778443 的启动命令行同时含
  `-javaagent:/opt/skywalking-agent/9.8.0/skywalking-agent.jar` 和
  `-javaagent:/opt/pinpoint-agent/4.0.1/pinpoint-bootstrap-4.0.1.jar`，并带
  `-Dpinpoint.serviceName=GRAVITINO`、`-Dpinpoint.applicationName=GRAVITINO`、
  `-Dpinpoint.agentId=node1-gravitino` 及四个 Pinpoint gRPC 参数。
- 进程环境中存在 `SW_AGENT_*` 和 `SW_LOGGING_DIR`；SkyWalking 日志目录
  `/var/log/gravitino/skywalking-agent` 存在。
- `http://node1.ambari-cluster.local:8090/api/version` 返回 HTTP 200，Gravitino
  版本 1.3.0。
- 旧 drop-in 已失效，服务控制完全由 Ambari `gravitino-env` 字段生成的环境文件驱动。

## 4. SkyWalking 验证（成功）

- OAP：`/healthcheck` HTTP 200。
- OAP `listServices` 返回 `GRAVITINO`，service id
  `R1JBVklUSU5P.1`（同时有 SkyWalking 自身的 `localhost:-1`）。
- 查询 `queryBasicTraces`（最近 20 分钟窗口、step `MINUTE`、serviceId 如上）第一页
  返回 100 条 trace；端点包含 `/ui/`、`DBCP/Connection/close`、
  `H2/JDBC/Connection/commit`、`H2/JDBC/PreparedStatement/execute`。
- 查询为 2026-12-19 05:06 UTC 左右生成；证据摘要保存在目标主机
  `skywalking-evidence.json`。
- 日志中可见 Jetty 12 与 Jersey 3 插件的 witness 方法不匹配告警；与 Pinpoint
  同时加载时还出现
  `Enhance class org.apache.commons.dbcp2.BasicDataSource error`，其中引用
  `com.navercorp.pinpoint.plugin.commons.dbcp2.DataSourceMonitorAccessor`。这是两个
  Agent 的类加载/字节码增强交叉产生的非致命告警；SkyWalking 仍产生上述 HTTP 和
  JDBC trace，未观察到服务启动或 trace 采集因此失败。

## 5. Pinpoint 验证（阻塞）

已确认的事实：

- Pinpoint Agent 已加载，`-Dpinpoint.*` 与四个 gRPC 端口配置均出现在 JVM 命令行。
- Agent 到 Collector 的 PingStream 在每次检查时都有响应。
- `GET /api/v2/services` 返回
  `["AMBARI_PINPOINT_SMOKE","GRAVITINO"]`（历史登记仍在）。
- 新 Agent（`agentName=AaKMhmIXfQibXd0r8AhDiQ`、pid 778443、application/service
  `GRAVITINO`）从 2026-12-19 04:19 UTC 开始反复发送 `AgentInfo`，均失败：
  `Failed to send agentInfo`；metadata RPC 报
  `DEADLINE_EXCEEDED`（`node1.ambari-cluster.local:9991`）。
- `GET /api/applications?serviceName=GRAVITINO` 多次以 25–40 秒超时，无法确认当前
  Agent 已成功注册或当前 trace 已写入。Pinpoint 端到端验证因此**未完成**。

### 5.1 HBase 服务故障与恢复操作

为排除 Agent 侧问题，按用户批准启动 HBase。相关 Ambari 操作如下（请求时间均为
2026-12-19 UTC）：

| 请求 | 结果 |
| --- | --- |
| 1270（HBase start） | `ABORTED`；三个 `HBASE_CLIENT INSTALL` 任务中断，`HBASE_MASTER` 与两个 `HBASE_REGIONSERVER` START 任务未执行 |
| 1273（重置 desired=INSTALLED 后再次 start） | `COMPLETED`；三个 `HBASE_CLIENT INSTALL` 与 node2 `HBASE_REGIONSERVER` START 完成 |
| 1277（对 node1 `HBASE_MASTER` 的 host component PUT STARTED） | `ABORTED`；Ambari 日志为 `Invalid event: HOST_SVCCOMP_START at UNKNOWN`；任务从未执行 |
| 直接状态转换 `DISABLED` → `INSTALLED` | HTTP 200；`HostRoles` 返回 `state=INSTALLED`；未创建任务 |
| 1280（再次启动 `HBASE_MASTER`） | `COMPLETED`；task 3387 |
| 1281（node3 `HBASE_REGIONSERVER` START） | 请求 `FAILED`；但随后 node3:16020 观测到监听 |

HBase 的三个服务组件随后在 Ambari 中显示 `STARTED`，node1:16000/16010、node2:16020、
node3:16020 也陆续监听。但 HBase Master 从 05:02 UTC 到 12:32 UTC 一直在日志中
`Waiting for dfs to exit safe mode...`，无法完成初始化，导致 Pinpoint 的 HBase
后端仍不可用。

### 5.2 根因：HDFS safe mode 与宿主磁盘

- HDFS NameNode（node1）为 active，DataNode 为 4 live、0 dead；NameNode 日志持续
  记录：
  - `NameNode low on available disk space. Already in safe mode.`
  - `Space available on volume 'overlay' is 0, which is below the configured reserved amount 104857600`
  - 安全模式状态：`Safe mode is ON. Resources are low on NN...`
- node2 NameNode 的 50070 UI 当时连接被拒绝（Ambari 组件状态仍显示 STARTED），
  这是 HDFS HA 的附加异常，未在本轮继续处理。
- 根文件系统为 `/dev/nvme0n1p2`（ext4）。在 20:17 CST 检查时：
  - 主机和 4 个 node 容器均显示 `df -h /` 为 100%，非 root 可用 0；
  - `tune2fs` 显示总块 249,919,744、预留块 12,495,987（5%）、空闲块 11,026,753，
    即空闲块全部落在 5% 的 root-reserved 区内，非 root 看到可用 0；
  - 因此让 HDFS NameNode 达到 100MiB 非 root 可用阈值，还需要释放约 6GiB。
- 曾执行 `journalctl --vacuum-size=100M`，释放了 688MiB 归档 systemd journal；由于
  仍低于预留门槛，`df` 对非 root 的可用空间仍为 0。
- 用户最终选择“停止并记录阻塞”：不再修改宿主磁盘、不降低 ext4 预留块、不清理
  业务数据。用户同时允许在资源充足后执行 `hdfs dfsadmin -safemode leave`；但当时
  可用空间仍不足，故未执行该命令，也未强制退出安全模式。

### 5.3 停止后的只读复核

在用户作出停止决定后，未再修改任何服务或磁盘。2026-12-19 21:37 CST 的只读检查
观察到环境又被外部操作改变：

- 宿主根文件系统显示约 122GiB 可用（87%）；
- HDFS NameNode 的 50070/JMX 与 Pinpoint Web 的 28082 连接被拒绝；
- Ambari 服务级状态显示 `GRAVITINO`、`HBASE`、`HDFS`、`PINPOINT` 均为
  `INSTALLED`，而组件级状态仍显示 `STARTED`。

这些变化不是本任务在停止后执行的操作；由于服务端点不可用，Pinpoint 端到端验证
未能重新执行。若后续环境恢复，应先确认 HDFS 已退出 safe mode、HBase Master 已完成
初始化且 Pinpoint Web 可用，再按 [gravitino-monitoring-install.md](gravitino-monitoring-install.md)
第 5 节重新验证。

## 6. 交付物与证据

- 配置指南：[gravitino-monitoring-install.md](gravitino-monitoring-install.md)
- 管理包代码说明：[gravitino README](../mpacks/gravitino/README.md)
- 基线 1.0.0.4 验收：[gravitino-acceptance.md](gravitino-acceptance.md)
- 结构化证据：[gravitino-monitoring-evidence.json](gravitino-monitoring-evidence.json)
- 旧 Pinpoint drop-in 文档（已标记为历史）：[gravitino-pinpoint-monitoring.md](../../pinpoint/docs/gravitino-pinpoint-monitoring.md)
- 变更记录：[CHECKLIST.md](../../docs/CHECKLIST.md)
- 证据脚本：
  - [mpack_update.py](evidence/gravitino-1.0.0.5/scripts/mpack_update.py)
  - [mpack_submit_plan.py](evidence/gravitino-1.0.0.5/scripts/mpack_submit_plan.py)
  - [gravitino_agent_config.py](evidence/gravitino-1.0.0.5/scripts/gravitino_agent_config.py)
- 目标主机证据目录：
  `/home/fireflyer/gravitino-monitoring-deploy-20261219/`（包含
  `update-plan.json`、`update-operation-final.json`、`agent-config-result.json`、
  `skywalking-evidence.json`、各请求响应和 HBase 启动结果）。

## 7. 限制

- Pinpoint 端到端注册、metadata 与 trace 写入未验证；这是本轮验收的阻塞项，不是
  Ambari 字段或 Agent 启动参数错误。
- SkyWalking Java Agent 已产生 trace；但 Jetty 12/Jersey 3 插件 witness 告警和与
  Pinpoint 的 DBCP2 增强交互日志需在后续 Agent 版本升级时继续观察。
- 两个 Agent 发行包仍是主机前置条件，不由 mpack 安装或升级。
- 未执行浏览器逐字段点击验收；验证覆盖了 Ambari 配置 API、服务配置值、生效快照
  中的字段/主题、重启后的运行进程和 monitoring 后端查询。
- 本版本未发布到 Nexus；只保留目标主机构建制品。
- `source.json` 保留 `IMPLEMENTED_PENDING_ACCEPTANCE` 历史标记；正式发布前需按仓库
  流程更新。

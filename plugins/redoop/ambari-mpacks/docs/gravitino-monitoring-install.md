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

# Gravitino 监控 Agent 配置

- 适用管理包：`gravitino` **1.0.0.5+**（`GRAVITINO` / `GRAVITINO/1.0`）
- 服务组件：`GRAVITINO_SERVER`
- 已验证 Agent：Pinpoint Java Agent **4.0.1**、SkyWalking Java Agent **9.8.0**
- 主机：`node1.ambari-cluster.local`

本文说明如何在 Ambari 前端按服务配置 Pinpoint 和 SkyWalking Java Agent。
管理包只负责字段、JVM 参数和启动环境；Agent 发行包及其插件是主机前置条件，不由
管理包下载或升级。包内监控实现和测试见
[gravitino README](../mpacks/gravitino/README.md)，实际 1.0.0.5 上线验收见
[gravitino-monitoring-acceptance.md](gravitino-monitoring-acceptance.md)。

## 1. 前置条件

1. `GRAVITINO` 服务已部署，组件 `GRAVITINO_SERVER` 主机满足 JDK 17 和端口 8090 的要求。
2. 在 `GRAVITINO_SERVER` 主机安装 Agent 发行包，并确保 `gravitino` 账号可读取：

   - Pinpoint 4.0.1：默认 bootstrap jar 为
     `/opt/pinpoint-agent/4.0.1/pinpoint-bootstrap-4.0.1.jar`。整个
     `/opt/pinpoint-agent/4.0.1` 发行包应存在；Agent 的 `logs/` 由 `gravitino`
     账号可写。
   - SkyWalking 9.8.0：默认 jar 为
     `/opt/skywalking-agent/9.8.0/skywalking-agent.jar`，同目录的 `plugins/`
     等插件目录也必须存在。默认将 Agent 日志写入
     `<log_directory>/skywalking-agent`，该目录在 `CONFIGURE` 时创建。

3. 网络可达：
   - Pinpoint Collector gRPC：`9991`（agent/metadata）、`9992`（stat）、`9993`（span）。
   - SkyWalking OAP gRPC：默认 `11800`。OAP REST/GraphQL 的默认端口为 `12800`，仅用于查询。
4. 后端健康：
   - Pinpoint 的注册、元数据和 trace 存储依赖 HBase；HBase RegionServer 不可用时，
     Collector 仍可能响应 PingStream，但 `AgentInfo` / metadata RPC 会超时，新的
     Agent 注册和 trace 写入无法验证。此情况不是 Gravitino 字段配置错误。
   - SkyWalking OAP 应处于健康状态，gRPC 端口可被 Gravitino 主机访问。

SkyWalking Agent 的官方发行版可从
<https://skywalking.apache.org/downloads/> 获取；本文验收使用的 `9.8.0` 归档为
`apache-skywalking-java-agent-9.8.0.tgz`，主 jar SHA-256 为
`b3773aee2eeb9bcffaf6cac8183a111c71c2092207151b7e5f9e5f18bfe4593a`。Pinpoint 使用
既有 `4.0.1` 发行包，bootstrap jar 路径由 `pinpoint_agent_jar` 配置。

## 2. Ambari 前端字段

在 Ambari 中选择 `GRAVITINO` → `Configs`，通过搜索 `pinpoint_` 或 `skywalking_`
找到以下字段。它们属于 `gravitino-env` 配置类型；保存后创建新的服务配置版本，重启
`GRAVITINO` 服务后生效。

### Pinpoint

| 字段 | 类型 | 默认值 | 含义 |
| --- | --- | --- | --- |
| `pinpoint_enabled` | boolean | `true` | 是否把 Pinpoint Agent 加入 Gravitino JVM。关闭后不会校验 Jar，也不会生成 Pinpoint 参数。 |
| `pinpoint_agent_jar` | string | `/opt/pinpoint-agent/4.0.1/pinpoint-bootstrap-4.0.1.jar` | Pinpoint bootstrap jar 的绝对路径。启用时必须存在。 |
| `pinpoint_service_name` | string | `GRAVITINO` | `-Dpinpoint.serviceName`。 |
| `pinpoint_application_name` | string | `GRAVITINO` | `-Dpinpoint.applicationName`。 |
| `pinpoint_agent_id` | string | 空 | `-Dpinpoint.agentId`；为空时使用节点短主机名加 `-gravitino`。 |
| `pinpoint_collector_host` | string | `node1.ambari-cluster.local` | Collector gRPC 主机名或 IP。 |
| `pinpoint_agent_port` | int | `9991` | Agent gRPC 端口。 |
| `pinpoint_metadata_port` | int | `9991` | Metadata gRPC 端口。 |
| `pinpoint_stat_port` | int | `9992` | Stat gRPC 端口。 |
| `pinpoint_span_port` | int | `9993` | Span gRPC 端口。 |
| `pinpoint_profile` | string | `release` | `-Dprofiler.transport.profiles.active` 对应的 profiler profile 名称。 |

### SkyWalking

| 字段 | 类型 | 默认值 | 含义 |
| --- | --- | --- | --- |
| `skywalking_enabled` | boolean | `true` | 是否把 SkyWalking Agent 加入 Gravitino JVM。关闭后不会校验 Jar，也不会生成 SkyWalking 环境变量。 |
| `skywalking_agent_jar` | string | `/opt/skywalking-agent/9.8.0/skywalking-agent.jar` | SkyWalking Agent jar 的绝对路径。启用时必须存在。 |
| `skywalking_service_name` | string | `GRAVITINO` | 对应 `SW_AGENT_NAME`。 |
| `skywalking_collector_backend_services` | string | `node1.ambari-cluster.local:11800` | 对应 `SW_AGENT_COLLECTOR_BACKEND_SERVICES`；可用逗号分隔多个 `host:port`。 |
| `skywalking_instance_name` | string | 空 | 对应 `SW_AGENT_INSTANCE_NAME`；为空时使用节点短主机名加 `-gravitino`。 |
| `skywalking_namespace` | string | 空 | 对应 `SW_AGENT_NAMESPACE`；空值表示不设置显式 namespace。 |

两个 `*_enabled` 开关相互独立，可以单独启用，也可以同时启用。启用时，
Gravitino 的 `bin/common.sh` 会读取 `/etc/gravitino/ambari/gravitino-env.sh` 中
生成的 `GRAVITINO_DEBUG_OPTS`，并把其中的 `-javaagent` 和 Pinpoint `-D` 参数
附加到 JVM 启动命令行。SkyWalking 的 service、instance、backend、namespace 和
日志目录通过 `SW_AGENT_*` / `SW_LOGGING_DIR` 环境变量传入 Agent。

字段默认值面向当前 `node1.ambari-cluster.local` 环境；部署到其他主机时，请修改
Collector/OAP 地址、agent id 或 instance name。

## 3. 应用配置

1. 启动 `GRAVITINO` 服务前，先确认 Agent 发行包已经位于 `GRAVITINO_SERVER` 主机。
   启用状态下如果配置的 JAR 不存在，`CONFIGURE`、`START` 或检查动作会以
   `Gravitino Pinpoint agent jar is missing` / `Gravitino SkyWalking agent jar is
   missing` 这类错误失败，而不是静默启动一个没有监控的进程。
2. 在 Ambari 配置页修改所需字段并保存。Ambari 会生成新的服务配置版本；单独保存
   不会改变正在运行的 Gravitino JVM。
3. 重启 `GRAVITINO` 服务。重启会重新生成
   `/etc/gravitino/ambari/gravitino-env.sh`，并在启动前重新写 unit 文件；服务
   应保持 `GRAVITINO_SERVER=STARTED`。
4. 如需关闭其中一个 Agent，把对应 `*_enabled` 设为 `false` 并保存、重启。另一
   Agent 的配置保持独立，不需要同时关闭。

## 4. 从旧 Pinpoint drop-in 迁移

旧方案在主机上手工创建
`/etc/systemd/system/ambari-gravitino.service.d/pinpoint.conf`，通过 systemd
`Environment` 注入 `GRAVITINO_DEBUG_OPTS`。该文件的内容已由 1.0.0.5 的
`pinpoint_*` 字段和 `gravitino-env.sh` 覆盖，因此采用新方案后必须移除，否则同一
变量存在两个来源，排查和变更会失去单一事实来源。

迁移顺序建议：

1. 备份 drop-in，例如复制到
   `/home/fireflyer/gravitino-monitoring-backup-20261219/pinpoint.conf`。
2. 停止 `GRAVITINO` 服务。
3. 删除 `/etc/systemd/system/ambari-gravitino.service.d/pinpoint.conf`，如目录为空
   可删除空目录；执行 `systemctl daemon-reload`。
4. 用 `systemctl show -p DropInPaths -n 0 ambari-gravitino.service` 确认没有遗留
   drop-in。
5. 启动 `GRAVITINO` 服务并验证生成的 `gravitino-env.sh` 与进程参数。

本仓库的 [Pinpoint Gravitino 旧文档](../../pinpoint/docs/gravitino-pinpoint-monitoring.md)
保留为历史说明，不再作为新部署的操作依据。

## 5. 验证

保存配置并重启后，至少检查以下内容：

1. Ambari 中 `GRAVITINO` 服务和 `GRAVITINO_SERVER` 为 `STARTED`，`gravitino-env`
   的 desired config tag 是保存时生成的新 tag，且首选配置中包含所有新字段。
2. 生成的环境文件和运行进程：

   ```bash
   docker exec ambari-cluster-node1 sh -c \
     'grep -E "^(export )?(GRAVITINO_DEBUG_OPTS|SW_AGENT_|SW_LOGGING_DIR)" \
       /etc/gravitino/ambari/gravitino-env.sh'
   docker exec ambari-cluster-node1 sh -c \
     'ps -eo args | grep "[G]ravitinoServer" | head -1'
   ```

   启用的 Pinpoint/SkyWalking 应分别出现在 JVM 命令行中；SkyWalking 的
   `SW_AGENT_*` 应出现在进程环境中（`/proc/<pid>/environ`），日志目录应存在。

3. SkyWalking OAP：`GET http://node1.ambari-cluster.local:12800/healthcheck` 返回
   200；向 `http://node1.ambari-cluster.local:12800/graphql` 查询
   `{ listServices { id name } }` 应包含 `GRAVITINO`。进一步可用
   `queryBasicTraces` 查询最近窗口内的 trace；验收记录见
   [gravitino-monitoring-acceptance.md](gravitino-monitoring-acceptance.md)。
   Agent 日志默认位于 `/var/log/gravitino/skywalking-agent/`。

4. Pinpoint：Gravitino 主机到 Collector 的 9991/9992/9993 应连通；Agent 启动日志
   位于 `/opt/pinpoint-agent/4.0.1/logs/<agentName>/`。成功注册后 Pinpoint Web
   `GET /api/v2/services` 应包含 `GRAVITINO`，且 Agent 日志中不应持续出现
   `Failed to send agentInfo` 或 metadata RPC 的 `DEADLINE_EXCEEDED`。
   如 Agent 日志出现 metadata 超时，先检查 Pinpoint 依赖的 HBase RegionServer
   与 Pinpoint Web 的 `/api/applications` 是否可正常响应，再检查 Agent 配置。

5. 向 Gravitino 发起一次真实请求（例如访问
   `http://node1.ambari-cluster.local:8090/api/version`）后再查询监控数据，可避免
   在 Agent 刚启动、还没有流量时误判没有 trace。

同时启用两个 Agent 时，SkyWalking Agent 可能在启动日志中记录
`Enhance class org.apache.commons.dbcp2.BasicDataSource error`，异常中会引用
Pinpoint 的性能监控访问器类。这是两个 Agent 的类加载/字节码增强交叉产生的非致命
告警；在已验证的 Pinpoint 4.0.1 + SkyWalking 9.8.0 组合中，SkyWalking 仍能产生
Gravitino 的 HTTP、H2/JDBC 与 DBCP trace。若未来 Agent 升级后出现启动失败，应按
Agent 版本兼容性单独排查。

## 6. 限制

- 管理包不负责下载、解压或升级 Pinpoint / SkyWalking Agent；Agent 版本及其插件
  与 Gravitino/JDK 的兼容性由部署者确认。
- 只有本文列出的字段和 JVM 参数可配置。没有 TLS、Kerberos、采样率、Agent 资源
  限制或自定义 Agent 插件配置字段。
- Pinpoint 和 SkyWalking 的采集后端需要独立维护。Pinpoint 的 HBase 故障为例：
  Agent 进程和 Collector 连接可以正常，但注册、metadata 与 trace 存储仍可能失败，
  直到 HBase 恢复。
- 浏览器逐字段点击验收不由管理包自动完成；发布前应分别验证 Ambari UI、配置
  API、生效定义快照和真实监控数据。本仓库 1.0.0.5 的验收结果见
  [gravitino-monitoring-acceptance.md](gravitino-monitoring-acceptance.md)。

## 7. 参考

- [Gravitino 管理包 README](../mpacks/gravitino/README.md)
- [Gravitino 1.0.0.5 监控验收](gravitino-monitoring-acceptance.md)
- [SkyWalking 安装](skywalking-install.md)
- [SkyWalking 验收](skywalking-acceptance.md)
- [Pinpoint 验收](../../pinpoint/docs/pinpoint-acceptance.md)
- [SkyWalking Query Protocol](https://skywalking.apache.org/docs/main/latest/en/api/query-protocol/)

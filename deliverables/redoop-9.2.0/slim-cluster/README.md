# hubeiit-bigdata 精简三节点集群（HDFS HA + Ranger）

本工作区来自 `acceptance-cluster`，把 lab 集群精简为 **3 节点、只有 HDFS 与 RANGER 两个业务服务**的拓扑；HDFS 采用 HA，因此按依赖额外部署 `ZOOKEEPER`（3 节点）。集群名字、容器名、网络、域名均使用 `hubeiit-bigdata`，Ambari 入口沿用端口 `28200`。

> 原有 4 节点、70 组件的验收集群 `redoop92` 已由相邻的 `acceptance-cluster` 工作区创建并整体删除（其工作区 state 现为空）。两个工作区都使用 `192.168.50.0/24` 子网与 `28200` 端口，因此**不能同时 apply**。

## 拓扑

| 节点 | 容器 | IP | Ambari 组件 |
| --- | --- | --- | --- |
| node1 (`node1.hubeiit-bigdata.local`) | `hubeiit-bigdata-node1` | 192.168.50.3 | Ambari Server；NameNode(nn1)、ZKFC、JournalNode、DataNode、ZooKeeper Server、Ranger Admin、Ranger Usersync、HDFS/ZK Client |
| node2 | `hubeiit-bigdata-node2` | 192.168.50.4 | NameNode(nn2)、ZKFC、JournalNode、DataNode、ZooKeeper Server、HDFS/ZK Client |
| node3 | `hubeiit-bigdata-node3` | 192.168.50.5 | JournalNode、DataNode、ZooKeeper Server、HDFS/ZK Client |

- 服务：`HDFS`、`RANGER`，以及 HDFS HA 的依赖 `ZOOKEEPER`。
- HDFS HA：nameservice `bigtopcluster`，`nn1=node1`、`nn2=node2`，3 个 JournalNode、3 个 ZooKeeper、2 个 ZKFC。
- 默认 `ha_enabled = true`；显式传 `-var ha_enabled=false` 时降级为标准 HDFS（1 NN + 1 SNN），此时不再部署 ZOOKEEPER，只保留 HDFS 与 RANGER。
- Ranger 使用 node1 上 Ambari 自带的 PostgreSQL 实例（`ranger` 库，脚本会生成并保存口令到 SSH 用户的 `~/.local/state/ambari-lab/hubeiit-bigdata/ranger.json`）。

## 访问入口

| 服务 | 地址 |
| --- | --- |
| Ambari | http://192.168.100.103:28200（admin/admin） |
| HDFS NameNode(node1) | http://192.168.100.103:28270 |
| Ranger Admin | http://192.168.100.103:28260（admin，口令见 `ranger.json`） |
| NameNode(node2) | 仅容器内 `node2:50070`（HA 的 active NN 可能是 node2；推荐通过 Ambari 或 `hdfs` 命令） |

## 执行

```bash
cd deliverables/redoop-9.2.0/slim-cluster
terraform init
terraform plan -out=slim.tfplan
terraform apply slim.tfplan
```

`apply` 完成后，`recover_services` 资源会按 `ZOOKEEPER → RANGER → HDFS` 的顺序启动服务并设置 HDFS HA 的初始 NameNode（`dfs_ha_initial_namenode_active=node2`、`dfs_ha_initial_namenode_standby=node1`）。全新集群会自动启用 Ranger HDFS 插件：蓝图在 HDFS 安装阶段就带上插件配置（Ambari 据此安装插件 RPM），RANGER 先于 HDFS 启动，NameNode 启动时由 `setup_ranger_hdfs` 注册 Ranger 仓库，结束后脚本会校验仓库存在。

## 验证

```bash
# Ambari 可访问与主机注册
curl -s -o /dev/null -w '%{http_code}\n' http://192.168.100.103:28200/
curl -s -u admin:admin http://192.168.100.103:28200/api/v1/hosts \
  | grep -o '"host_name" *: *"[^"]*"'

# 服务与组件状态
curl -s -u admin:admin \
  'http://192.168.100.103:28200/api/v1/clusters/hubeiit-bigdata/services?fields=ServiceInfo/service_name,ServiceInfo/state'
curl -s -u admin:admin \
  'http://192.168.100.103:28200/api/v1/clusters/hubeiit-bigdata/components?fields=ServiceComponentInfo/component_name,ServiceComponentInfo/total_count,ServiceComponentInfo/started_count'

# HDFS HA 状态
docker exec hubeiit-bigdata-node1 hdfs haadmin -ns bigtopcluster -getServiceState nn1
docker exec hubeiit-bigdata-node1 hdfs haadmin -ns bigtopcluster -getServiceState nn2
docker exec hubeiit-bigdata-node1 hdfs dfsadmin -report | head -20
```

## 本次部署结果（2026-12-26）

以下为 slim-cluster 初始部署结果；Kerberos 启用后的当前状态见文末“Kerberos 与 Ranger HDFS 访问”章节。

- `terraform apply` 完成：3 个资源（topology / cluster / recover_services）创建成功，再次 `plan` 为 `No changes`。
- 集群：`hubeiit-bigdata`；主机 3/3 `HEALTHY`；服务 `HDFS=STARTED`、`RANGER=STARTED`、`ZOOKEEPER=STARTED`。
- 21 个 HostComponent 全部就绪：7 个非客户端组件（DATANODE、JOURNALNODE、NAMENODE、RANGER_ADMIN、RANGER_USERSYNC、ZKFC、ZOOKEEPER_SERVER）`STARTED`，客户端组件 `INSTALLED`。
- HDFS HA：`nn1`（node1）`standby`、`nn2`（node2）`active`，safe mode OFF，3 个 live DataNode。
- ZooKeeper：3 个节点的 `QuorumPeerMain` 均运行。
- Ranger：UI 初始为 `302`（跳转登录）；Kerberos 启用后当前根路径返回 `401 Negotiate`，登录页 `/login.jsp` 可访问；Ranger HDFS 仓库 `hubeiit-bigdata_hadoop` 已由插件自动注册（见下节及 Kerberos 章节）。
- 旧 `redoop92` 集群的 4 个容器和网络已删除；新容器为 `hubeiit-bigdata-node1..3`，网络 `hubeiit-bigdata-net`。

## Ranger HDFS 插件（2026-12-26 启用，已固化到部署脚本）

Ranger HDFS 插件已通过 Ambari 的 Ranger/HDFS 配置启用，并由 NameNode 启动时的
`setup_ranger_hdfs` 在 Ranger Admin 中自动创建仓库 `hubeiit-bigdata_hadoop`（类型 hdfs，
仓库配置用户 `hdfs`）。插件包 `ranger_9_2_0-hdfs-plugin-2.5.0-2.el8.x86_64` 由 Nexus 仓库安装到
3 个节点。

**新集群自动启用**：`scripts/ambari-cluster.py` 的蓝图已包含
`ranger-hdfs-plugin-properties`、`ranger-env`、`ranger-hdfs-security`、`ranger-hdfs-audit`、
`ranger-hdfs-policymgr-ssl` 和 `hdfs-site` 的插件配置（含随机生成的仓库配置口令），
因此 HDFS 组件安装时 Ambari 的 `should_install_ranger_hdfs_plugin` 包条件会安装插件 RPM；
`recover_services` 会先收敛插件配置（`ensure_ranger_hdfs_plugin_configs`）、按
`ZOOKEEPER → RANGER → HDFS` 启动服务，最后用 Ranger Admin API 校验仓库
`<cluster>_hadoop` 已存在。现有集群的 `recover-services` 重跑已验证幂等：输出
`Ranger HDFS 插件配置已就绪` 且仓库已注册。

当前集群是在运行中启用插件后再把逻辑固化到脚本；两者使用相同的配置键。

关键配置（Ambari 当前版本）：

| 配置类型 | 属性 | 值 |
| --- | --- | --- |
| `ranger-env` | `ranger-hdfs-plugin-enabled` | `Yes` |
| `ranger-env` | `xasecure.audit.destination.hdfs` / `...hdfs.dir` | `true` / `hdfs://bigtopcluster/ranger/audit` |
| `ranger-hdfs-plugin-properties` | `ranger-hdfs-plugin-enabled` | `Yes` |
| `ranger-hdfs-plugin-properties` | `REPOSITORY_CONFIG_USERNAME` | `hdfs` |
| `ranger-hdfs-plugin-properties` | `REPOSITORY_CONFIG_PASSWORD` | 随机生成，保存在 `ranger-hdfs-repo.json` |
| `hdfs-site` | `dfs.namenode.inode.attributes.provider.class` | `org.apache.ranger.authorization.hadoop.RangerHdfsAuthorizer` |
| `ranger-hdfs-security` | `ranger.plugin.hdfs.service.name` | `hubeiit-bigdata_hadoop` |
| `ranger-hdfs-security` | `ranger.plugin.hdfs.policy.rest.url` | `http://node1.hubeiit-bigdata.local:6080` |
| `ranger-hdfs-security` | `xasecure.add-hadoop-authorization` | `false`（Ranger 为唯一授权源） |
| `ranger-hdfs-audit` | `xasecure.audit.destination.hdfs.dir` | `hdfs://bigtopcluster/ranger/audit` |

- 仓库配置用户口令文件：`~/.local/state/ambari-lab/hubeiit-bigdata/ranger-hdfs-repo.json`（`0600`）。
- 验证：Ambari 中 HDFS 3 个节点全部 `STARTED`、21 个 HostComponent 无 stale；NameNode 日志出现
  `RangerHdfsAuthorizer`、`PolicyRefresher(serviceName=hubeiit-bigdata_hadoop)`；Ranger API 返回仓库
  `hubeiit-bigdata_hadoop`；审计文件已写入 HDFS `/ranger/audit/hdfs/20261226/`。
- 全新集群自动启用已验证：使用临时集群 `hubeiit-plugin-test`（3 节点 HA、独立子网/端口）做了一次完整
  `apply`，插件 RPM 由 HDFS 安装阶段自动装入 3 个节点，RANGER 先于 HDFS 启动，仓库
  `hubeiit-plugin-test_hadoop` 正常注册；验证后已 `destroy` 并清理临时工作区与凭据。
- 详细的启用与验证记录见 [evidence-ranger-hdfs-plugin-2026-12-26.txt](evidence-ranger-hdfs-plugin-2026-12-26.txt)
  和 [evidence-ranger-hdfs-plugin-auto-2026-12-26.txt](evidence-ranger-hdfs-plugin-auto-2026-12-26.txt)。

## Kerberos 与 Ranger HDFS 访问（2026-12-26 启用）

- 集群安全类型：`KERBEROS`；KDC（KRB5 mpack）`KRB5=STARTED`，realm `HUBEIIT-BIGDATA.LOCAL`，
  KDC 主机 `node1.hubeiit-bigdata.local`；`KERBEROS` 客户端服务安装完成（状态 `INSTALLED`，无守护进程）。
- 服务状态：`HDFS=STARTED`、`RANGER=STARTED`、`ZOOKEEPER=STARTED`、`HAPROXY=STARTED`。
  验证时 HDFS HA active=`nn2`（node2）、standby=`nn1`（node1），3 个 DataNode live。
- Ambari Kerberos 工作流已生成并分发 keytab 到各节点 `/etc/security/keytabs/`（NameNode/DataNode/
  JournalNode/ZKFC、Ranger Admin/Usersync/Lookup、Ambari server、smokeuser 等）。
- Ranger HDFS 插件改为 Ranger 独占授权：`ranger-hdfs-security` 的
  `xasecure.add-hadoop-authorization=false`（`scripts/ambari-cluster.py` 已固化）。该值为 `true` 时，
  Ranger 拒绝后 HDFS 原生 rwx 权限仍会放行，无法做到真正的 Ranger 拒绝。
- 验证用户：KDC 主体 `hdfstest@HUBEIIT-BIGDATA.LOCAL`，keytab
  `/etc/security/keytabs/hdfstest.keytab`；本地用户 `hdfstest` 已创建并在 `RANGER_USERSYNC` 重启后同步进 Ranger。
- 策略：`kerberos-hdfstest-allow`（id 6，允许 `/kerberos-ranger-test/allow`）和
  `kerberos-hdfstest-deny`（id 7，拒绝 `/kerberos-ranger-test/deny`）。已验证：
  - `hdfs dfs -ls /kerberos-ranger-test/allow` 成功，Ranger 审计 `result=1, policy=6`；
  - `hdfs dfs -ls /kerberos-ranger-test/deny` 失败并抛出 `RangerAccessControlException`，审计
    `result=0, policy=7`。
  - 审计文件：`/ranger/audit/hdfs/20261226/hdfs_ranger_audit_node2.log`。
- 启用过程中发现并修复了一个 Ambari 服务器缺陷：启用 mpack 执行快照后，server-side Kerberos action 的
  `serviceName` 为空字符串，`MpackExecutionResources` 会把空串当服务名查询并抛出
  `Task definition context is unavailable`。源码修复在
  `.work-redoop-9.2.0/ambari/ambari-server/src/main/java/org/apache/ambari/server/mpack/MpackExecutionResources.java`；
  运行中的 Ambari 已替换为该修复后的 class（`ambari-server-3.1.0.0-5.jar` 已备份），
  `KERBEROS_SERVICE_CHECK` 与集群安全类型切换均已 COMPLETED。**后续重建 Ambari RPM 必须包含此修复**，
  否则 KERBEROS_SERVICE_CHECK 和启用 request 仍会失败；运行中 JAR 的补丁不会自动进入 RPM。
- KDC 管理员凭据当前保存在 Ambari 临时凭据库（`kdc.admin.credential`），Ambari 重启后会丢失；
  再次执行 Kerberos 操作前需要从 `/etc/ambari-kdc/admin.secret` 重新写入，不要回显口令。
- UI/代理现状：HDFS Web 认证为 `hadoop.http.authentication.type=kerberos`，直接访问 NameNode UI
  返回 `401 Negotiate`；HAProxy 的 HDFS 路由 `http://192.168.100.103:18300/` 由于健康检查
  不带 SPNEGO，当前返回 `503`。Ranger Admin 的 `/login.jsp` 登录页返回 `200`（可访问），根路径返回
  `401 Negotiate`，Ranger REST API 仍可用 admin 基本认证；门户
  `http://192.168.100.103:18280/` 正常。保持 Kerberos 安全边界时未把 HDFS Web 改为 `simple`；
  如需恢复 HAProxy 的 HDFS UI 点击访问，需要单独决定（改为 simple 会同时影响 WebHDFS，或为 HAProxy
  设计 Kerberos/SPNEGO 访问方式）。

## 清理与重建

```bash
cd deliverables/redoop-9.2.0/slim-cluster
terraform destroy
```

`destroy` 会删除 `hubeiit-bigdata-node1..3` 容器和 `hubeiit-bigdata-net` 网络；Ambari、Ranger 数据库等都在容器内，随容器一并删除，不会保留数据。

## 与 acceptance-cluster 的关系

- `acceptance-cluster`：原 4 节点、HA、全量服务的验收集群 `redoop92`，已销毁；历史验收证据仍保留。
- `slim-cluster`：本工作区，独立 Terraform state，集群 `hubeiit-bigdata`，精简为 HDFS + RANGER（HA 时含 ZOOKEEPER）。
- 需要恢复完整验收集群时，先 `destroy` 本工作区，再回到 `acceptance-cluster` `terraform apply`（其 `terraform.tfvars` 仍是 `node_count=4`）。

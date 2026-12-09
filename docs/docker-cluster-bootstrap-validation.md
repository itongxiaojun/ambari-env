# 容器集群启动链路：验证记录

| 项 | 内容 |
| --- | --- |
| 日期 | 2026-12-09 |
| 目标机 | `fireflyer@192.168.100.103`（Docker 27.x，Terraform 1.5.7，125 GiB 内存） |
| 被测对象 | [`terraform/lab/docker-cluster`](../terraform/lab/docker-cluster/README.md) |
| 输入 | 6 个：`ssh_target`、`repos`（ambari310/bigtop330）、`image=rockylinux/rockylinux:8.10`、`node_count=3`、`ha_enabled`、`components=["bigtop-utils"]`（`ha_enabled` 为后续新增） |
| 结论 | 通过：3 节点集群从**官方镜像 + 两个 Nexus 仓库**启动成功，Ambari UI 200、3 台 Agent 注册，`plan` 幂等、`destroy` 干净 |

## 1. 验收结果

| 编号 | 检查 | 结果 |
| --- | --- | --- |
| A1 | Ansible 归档完整性（54 文件） | 通过：`shasum -a 256 -c MANIFEST.sha256` → 54/54 OK |
| A2 | 不依赖预装镜像 | 通过：运行中容器镜像均为 `rockylinux/rockylinux:8.10` |
| A3 | 包来源为 Nexus | 通过：`dnf repolist --enabled` 含 `ambari310`、`bigtop330`；无 `file:///opt/ambari` |
| A4 | Agent 全部注册 | 通过：`/api/v1/hosts` 返回 node1/node2/node3 |
| A5 | UI 可达 | 通过：`http://192.168.100.103:28080/` → 200 |
| A6 | 幂等 | 通过：`terraform plan -detailed-exitcode` → 0（No changes） |
| A7 | 可销毁 | 通过：`terraform destroy` 后无 `ambari-cluster*` 容器、网络已删除 |
| A8 | 服务部署 | 通过：`ZOOKEEPER`、`HDFS`、`YARN`、`MAPREDUCE2` 全部 `STARTED` |
| A9 | 集群健康 | 通过：3 台主机 `HEALTHY` |
| A10 | VictoriaMetrics | 通过：`VICTORIAMETRICS_SERVER`、`VMAGENT` 均 `STARTED`（single 模式） |
| A11 | MapReduce 作业 | 通过：`wordcount` 作业 `FINISHED/SUCCEEDED`，输出 `bigtop 2 / hadoop 2 / hello 4 / world 1 / yarn 2` |
| A12 | Web 入口 | 通过：Ambari `28080`、YARN `28088`、HDFS `28070`、JobHistory `28098`、VM `28428` 均可访问 |
| A13 | HA 拓扑（`ha_enabled=true`） | 通过：NAMENODE 2、ZKFC 2、JOURNALNODE 3、RESOURCEMANAGER 2，无 SECONDARY_NAMENODE |
| A14 | HA 状态 | 通过：`nn1=standby / nn2=active`、`rm1=standby / rm2=active`、`fs.defaultFS=hdfs://bigtopcluster` |
| A15 | HA 下跑作业 | 通过：`wordcount` 在 HA 集群 `FINISHED/SUCCEEDED` |
| A16 | HA 模式幂等 | 通过：`terraform plan -detailed-exitcode -var ha_enabled=true` → 0 |
| A17 | HBase | 通过：`HBASE_MASTER 1/1`、`HBASE_REGIONSERVER 2/2` STARTED；`hbase shell status` = 1 active master / 2 servers |

## 2. 关键证据

```text
# A2
$ docker ps --filter name=ambari-cluster --format '{{.Names}} {{.Image}}'
ambari-cluster-node3 rockylinux/rockylinux:8.10
ambari-cluster-node2 rockylinux/rockylinux:8.10
ambari-cluster-node1 rockylinux/rockylinux:8.10

# A3
$ docker exec ambari-cluster-node3 dnf repolist --enabled | grep -E 'ambari310|bigtop330'
ambari310   Ambari 3.1.0 (Nexus, bigtop-3.3.0)
bigtop330   Bigtop 3.3.0 (Nexus, ambari-3.1.0)

# A4
$ curl -s -u admin:admin http://127.0.0.1:28080/api/v1/hosts
"host_name" : "node1.ambari-cluster.local"
"host_name" : "node2.ambari-cluster.local"
"host_name" : "node3.ambari-cluster.local"

# A5
$ curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:28080/
200

# 包与 JDK
$ docker exec ambari-cluster-node1 rpm -q ambari-server java-17-openjdk-headless
ambari-server-3.1.0.0-SNAPSHOT.x86_64
java-17-openjdk-headless-17.0.21.1.2-2.1.el8_10.x86_64
$ docker exec ambari-cluster-node2 rpm -q ambari-agent
ambari-agent-3.1.0.0-SNAPSHOT.x86_64

# A8/A9
$ curl -s -u admin:admin "…/clusters/ambari-cluster/services?fields=ServiceInfo/service_name,ServiceInfo/state"
HDFS=STARTED  MAPREDUCE2=STARTED  YARN=STARTED  ZOOKEEPER=STARTED
$ curl -s -u admin:admin "…/clusters/ambari-cluster/hosts?fields=Hosts/host_name,Hosts/host_state"
node1.ambari-cluster.local=HEALTHY  node2.ambari-cluster.local=HEALTHY  node3.ambari-cluster.local=HEALTHY

# A10（VictoriaMetrics 组件）
$ curl -s -u admin:admin "…/clusters/ambari-cluster/services/VICTORIAMETRICS/components?fields=ServiceComponentInfo/component_name,ServiceComponentInfo/state"
VICTORIAMETRICS_SERVER=STARTED  VMAGENT=STARTED

# A10（VictoriaMetrics 可用）
$ curl -s http://127.0.0.1:8428/health          # node1 内
OK
$ curl -s --get --data-urlencode 'query=count by (host) (up)' http://127.0.0.1:8428/api/v1/query
node1.ambari-cluster.local=3  node2.ambari-cluster.local=3  node3.ambari-cluster.local=3

# schema（与 playbook 一致，落在 ambari schema）
$ runuser -u postgres -- psql -tAc "select table_schema, count(*) from information_schema.tables where table_name in ('clusters','hosts') group by 1" ambari
ambari|2
$ grep postgres.schema /etc/ambari-server/conf/ambari.properties
server.jdbc.postgres.schema=ambari
```

## 3. 时间

| 项 | 数值 |
| --- | --- |
| 3 节点全量 apply（含拉包、装 PostgreSQL、初始化 schema、启动 Server、3 台 Agent 注册） | **6 分 59 秒** |
| 旧方式（`ambari-community up --nodes 3`）参考值 | 11 分 36 秒 |
| 整机重建（`destroy` + `apply`，含 4 个服务部署） | 约 15–17 分钟 |
| 二次 `plan` | 无变更 |

## 3.1 Hive / Ranger 的早期限制与后续实施

把 HIVE、RANGER 加入蓝图时被 Ambari 拓扑校验拒绝：

```text
400 Topology validation failed: Component [MYSQL_SERVER] must explicitly be set
in the blueprint when hive database is configured with the current settings.
HIVE service validation failed.
```

根因是栈约束而不是配置遗漏：`hive-env/hive_database` 在 BIGTOP 栈里是 `overridable=false`（默认 `New MySQL Database`），蓝图无法改成「已有 MySQL」，于是 Ambari 要求蓝图必须包含 `MYSQL_SERVER` 组件；而该组件的 root 凭据由 Ambari 内部生成、不可注入，Ranger 的 `db_root_user/db_root_password` 也就拿不到（且会与自建 MariaDB 抢 3306）。

当时评估的路径：① 接受 `MYSQL_SERVER` 托管 MySQL，Hive 用它，Ranger 复用同实例（需改 Ranger 建库方式）；② 深度定制栈定义后复用外部 MySQL。HBase 不受影响（只依赖 HDFS + ZooKeeper），已纳入默认部署。

> **2026-12-09 晚更新**：最终采用路径 ① 的变体——Hive 使用 Ambari 托管的 `MYSQL_SERVER`，Ranger 使用 controller 上的 PostgreSQL；两者均已 `STARTED`。Tez 运行时切到 Java 8 后，完整 Hive 冒烟、`wordcount`、HBase 检查均通过，详见 [进度 checklist](terraform-ambari-progress-checklist.md)。

## 4. 过程中发现并修复的问题

| # | 现象 | 根因 | 修复 |
| --- | --- | --- | --- |
| 1 | `node-prepare.sh` 在断言处“假失败” | `set -o pipefail` + `dnf repolist \| grep -q`：`grep -q` 提前退出使 dnf 收到 SIGPIPE(141) | 先取变量再 `grep -q <<<"$repolist"` |
| 2 | controller 上 `rpm -q ambari-agent` 失败 | 只给非 controller 节点装 agent；server 包并未真正拉起 agent | 所有节点统一 `dnf install ambari-agent`，controller 再加 server |
| 3 | `ambari-server setup` 静默失败 | `command -v java` 命中 JDK 8（server 依赖带入），3.1.0 要求 JDK 17 | 显式选择 `/usr/lib/jvm/java-17-*`，`--ambari-java-home/--stack-java-home`，并校验 `java -version` |
| 4 | `ambari-agent` 启动失败：`ambari-sudo.sh: command not found`、`diff: command not found` | 镜像缺 `diffutils`；`ambari-sudo.sh` 位于 `/var/lib/ambari-agent` 不在 PATH | 安装 `diffutils`；软链到 `/usr/sbin/ambari-sudo.sh` |
| 5 | Ambari 找不到表（schema 不匹配） | Ambari 默认 `server.jdbc.postgres.schema=<database_name>`（即 `ambari`），DDL 却落在 `public` | 建 `ambari` schema、以 `search_path=ambari` 载入 DDL、setup 传 `--postgresschema=ambari` |
| 6 | 服务部署卡在 INSTALL / 8% | 仓库版本名写成 `3.3.0-nexus`，Ambari 用它拼包名得到 `hadoop_3_3_0_nexus`，Nexus 仓库里只有 `hadoop_3_3_0` | 仓库版本必须是数字形式 `3.3.0` |
| 7 | 集群创建请求停在 PENDING、`total_hosts=0` | 删除集群后 Agent 仍绑定旧 cluster id，新集群看不到主机 | 重建环境（或先等 `/api/v1/hosts` 全部注册）再创建集群；入口脚本已加 `wait_agents` |
| 8 | `ambari-cluster-node3 的 systemd 未就绪` | 容器内 systemd 首次启动在负载高时会超过 60s | 等待上限从 60s 提到 180s |
| 10 | `wordcount` 报 `Permission denied: user=root ... inode="/user"` | 作业 staging 目录在 `/user/<user>`，root 无写权限 | 以 `HADOOP_USER_NAME=hdfs` 建 `/user/root` 并 `chown root` 后再提交 |
| 11 | NodeManager `UNHEALTHY`（`yarn node -list` 为 0） | 宿主机磁盘使用率 92%，超过 YARN 默认 90% 阈值 | 蓝图加 `yarn-site`：`max-disk-utilization-per-disk-percentage=95` |
| 12 | HA 下 ZKFC 不启动：`Fencing is not configured for NameNode` | `dfs.ha.fencing.methods` 未配置，ZKFC 拒绝接管 | 蓝图加 `dfs.ha.fencing.methods=shell(/bin/true)`（lab 占位） |
| 13 | HA 下 ResourceManager 起不来：`DFS directory '/ats/done/' does not exist` | Ambari 建 HA 集群时 `core-site.fs.defaultFS` 仍写 `hdfs://localhost:8020`，YARN 找不到 HDFS | 创建后把 `fs.defaultFS` 改为 `hdfs://bigtopcluster` 再拉起 YARN（脚本已自动化） |
| 9 | 加 VictoriaMetrics 后创建集群 400：`Missing required properties` | 栈把 VM 的路径类配置标成 `require-input`，栈默认值不会被沿用，必须在蓝图 `configurations` 里显式给出 | 蓝图补 `victoriametrics` / `victoriametrics-scrape` / `victoriametrics-env` 三组路径配置 |

## 5. 复现

```bash
cd terraform/lab/docker-cluster
terraform init
terraform apply -auto-approve -var 'node_count=3'

curl -s -o /dev/null -w '%{http_code}\n' http://192.168.100.103:28080/
curl -s -u admin:admin http://192.168.100.103:28080/api/v1/hosts

curl -s -u admin:admin "http://192.168.100.103:28080/api/v1/clusters/ambari-cluster/services?fields=ServiceInfo/service_name,ServiceInfo/state"

terraform plan -detailed-exitcode -var 'node_count=3'   # 0
terraform destroy -auto-approve -var 'node_count=3'     # 清理容器与网络
```

## 6. 未覆盖（本期边界）

- 服务集合已扩展为 9 个（含 HBASE/HIVE/RANGER/TEZ）；Kerberos、Ranger 授权插件等 day-2 场景仍未覆盖。
- VictoriaMetrics 为 single 模式；分布式模式（VMSTORAGE/VMINSERT/VMSELECT + VMAUTH）未覆盖。
- HA 模式未做故障注入演练（kill active NN/RM 观察自动切换），只验证了 active/standby 状态与作业可跑。
- 归档 Ansible 直接运行（3a）：变量契约（`group_vars`、`conf/platforms.yml`）尚未生成，见原理分析 5.4。
- Kerberos / Ranger 授权插件 / 升级等 day-2 场景。

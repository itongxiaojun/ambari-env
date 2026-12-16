# 容器化 Ambari 集群：官方镜像 + Nexus 仓库启动

用 6 个输入，在一台装了 Docker 的 Linux 主机上启动一个 N 节点 Ambari 集群：

- 节点镜像只用**公开官方 Linux 镜像**（默认 `rockylinux/rockylinux:8.10`），不依赖任何“预装安装包”的镜像；
- 所有软件只来自 **`ambari310` / `bigtop330`** 两个 Nexus `.repo`；
- Terraform 管拓扑与顺序，`scripts/` 管节点内动作，动作与归档 playbook 一一对应（见 [原理分析](../../../docs/docker-cluster-bootstrap-analysis.md)）。

## 输入（6 个）

| 输入 | 默认值 | 说明 |
| --- | --- | --- |
| `ssh_target` | `fireflyer@192.168.100.103` | 宿主机登录信息；需免密钥 SSH，可执行 `docker` 与 `curl` |
| `repos` | 现场 Nexus 的 `ambari310.repo` / `bigtop330.repo` | 唯一软件来源 |
| `image` | `rockylinux/rockylinux:8.10` | 需自带 `systemd`（`/sbin/init`）与 `dnf` |
| `node_count` | `3` | 第 1 台为 Ambari Server，其余为 Agent 节点 |
| `ha_enabled` | `true` | **HA 开关**：默认部署 HDFS HA（2 NN + 2 ZKFC + 3 JN，nameservice `bigtopcluster`）与 YARN HA（2 RM），需要 `node_count >= 3`；单机拓扑传 `false` |
| `components` | `["bigtop-utils"]` | 启动时预装的 Bigtop RPM；空列表表示只准备仓库与 Ambari |

以下值由配置推导，不占输入位（改 `main.tf` 的 `locals` 即可）：集群名 `ambari-cluster`、子网 `192.168.48.0/24`、域名 `<cluster>.local`、Ambari 端口 `28080`、DB 口令 `ambari`、容器名与节点 IP。

## 访问入口（宿主机端口已映射）

| 服务 | 地址 |
| --- | --- |
| Ambari | `http://<docker-host>:28080` |
| YARN ResourceManager | `http://<docker-host>:28088/cluster` |
| HDFS NameNode | `http://<docker-host>:28070` |
| MapReduce JobHistory | `http://<docker-host>:28098` |
| VictoriaMetrics | `http://<docker-host>:28428`（`/health`、`/vmui`） |
| HBase Master | `http://<docker-host>:28016` |
| HiveServer2 | `thrift://<docker-host>:28010` |
| Ranger Admin | `http://<docker-host>:28060`（admin/admin） |

## 执行

```bash
cd terraform/lab/docker-cluster
terraform init
terraform plan  -out=cluster.tfplan
terraform apply cluster.tfplan
```

成功后：

```bash
terraform output cluster     # 节点、IP、FQDN
terraform output ambari      # UI 端口与账号（admin/admin）
```

## 启动阶段

| 阶段 | 执行位置 | 内容 |
| --- | --- | --- |
| 网络 | 宿主机 | 创建 bridge 网络（固定子网） |
| 节点 | 宿主机 | 用官方镜像创建容器：`--hostname nodeN`、`--domainname`、固定 IP、`/etc/hosts` 短名 + FQDN、`--privileged`、`/sbin/init` 作 PID 1、第 1 台发布 8080 |
| 主机名同步 | 容器内 | `scripts/ensure-node-hosts.sh`：Docker 只在创建容器时注入 `--add-host`；`NODE_COUNT` 增长后旧容器的 `/etc/hosts` 不含新节点。每次 `up` 都在每台节点写入全部节点的 IP/短名/FQDN 列表，并安装 `ambari-cluster-hosts.service` 在容器重启后重新补齐，无需重建容器 |
| 节点准备 | 容器内 | `scripts/node-prepare.sh`：写入两个 `.repo`、装 `python39`/JDK17、sysctl 与 limits、`ambari-server`（controller）或 `ambari-agent`、可选组件；断言来源只有 Nexus |
| Ambari Server | 容器内 | `scripts/ambari-server.sh`：PostgreSQL 初始化与 pg_hba、角色/库、`Ambari-DDL-Postgres-CREATE.sql`、`ambari-server setup --silent`、启动并等待 API |
| Agent 入网 | 容器内 | `scripts/ambari-agent.sh`：写 `hostname`、下发 `ca.crt` 与 `AMBARI_PASSPHRASE`、启动 |
| 服务部署 | 宿主机 | `scripts/ambari-cluster.py`：注册 Nexus 仓库版本（ambari310/bigtop330）、导入 3 节点蓝图、创建集群并轮询到完成 |
| 校验 | 宿主机 | 轮询 `/api/v1/hosts` 直到全部注册并输出主机名 |

## 验证

```bash
# UI
curl -s -o /dev/null -w '%{http_code}\n' http://192.168.100.103:28080/
# 已注册主机
curl -s -u admin:admin http://192.168.100.103:28080/api/v1/hosts | grep -o '"host_name" *: *"[^"]*"'
# 包来源（任选一个节点）
docker exec ambari-cluster-node1 dnf repolist --enabled
docker exec ambari-cluster-node1 rpm -qi ambari-server | head -5
```

## 幂等与清理

- 重复 `apply`：已存在的网络/容器复用；`dnf install`、schema 判定、`setup` 指纹与 `systemctl restart` 都做了幂等处理，第二次 `plan` 无变更。
- 拓扑变化（`node_count`、`ha_enabled`、`components`、镜像、仓库）由独立的 `terraform_data.topology` 触发集群重建；脚本哈希只记录、不触发重建。
- 从旧版本升级：首次 `apply` 只新增 `terraform_data.topology` 指纹，不会重建已有集群；之后拓扑参数变化才会触发重建。
- 触发器回归：`bash ./check-plan.sh` 校验默认 `plan` 无变更，`node_count` / `ha_enabled` / `components` 变化会触发 replacement。
- `terraform destroy`：删除本次创建的容器与网络，不动宿主机其他对象。

## 脚本变更后的收敛

`scripts/` 下的脚本改动不会触发 `terraform_data.cluster` 重建（脚本哈希只用于审计）。
改完脚本后，对已有集群执行：

```bash
SSH_TARGET=fireflyer@192.168.100.103 \
AMBARI_REPO=http://192.168.100.103:8081/repository/raw/ambari-env/3.1.0-bigtop-3.3.0/ambari310.repo \
BIGTOP_REPO=http://192.168.100.103:8081/repository/raw/ambari-env/3.1.0-bigtop-3.3.0/bigtop330.repo \
NODE_IMAGE=rockylinux/rockylinux:8.10 NODE_COUNT=3 HA_ENABLED=true \
bash ./converge.sh
```

`converge.sh` 先校验节点容器存在，再执行幂等的 `cluster-init.sh up`；不会主动删除容器/网络，
变量需与 `terraform apply` 时一致。若集群不存在，直接执行 `up`。

## 原地恢复 Hive 安装

已有集群的计划应保留 `terraform_data.cluster`，仅创建或重试
`terraform_data.recover_hive_install`。使用与原集群相同的变量（HA 为默认值，
标准拓扑需保持 `-var ha_enabled=false`）。如果首次安装失败将集群资源标为 tainted，
先核实容器和 Ambari 集群仍在，再执行 `terraform untaint terraform_data.cluster`，
然后审查计划并应用。

恢复资源补齐 Hive JDBC JAR 路径，修正过期的 Bigtop 快照仓库，并通过
Ambari 重新安装失败组件及启动服务。安装脚本哈希变化本身不会重建集群。

Hive 3.1.3 使用节点上的 OpenJDK 8，并在 MariaDB JDBC URL 中启用
`useMysqlMetadata=true`。Ranger 使用控制节点上仅监听回环地址的 PostgreSQL，
并在 SSH 目标机的 `~/.local/state/ambari-lab/<cluster>/ranger.json` 保存
生成的口令（权限 `0600`）。

蓝图在每个节点声明 `TEZ_CLIENT`。存量集群通过恢复资源增量安装
Tez，Ambari 服务检查将 Tez 运行包放入 HDFS 并提交 YARN 作业，随后
HiveServer2 切换到 Tez。Tez AM/任务与 HiveServer2 一样使用 Java 8：
Hive 3.1.3 的 `SerializationUtilities` 仍反射 Java 8 的
`ArrayList$SubList.parentOffset`，在 Java 17 下会 `NoSuchFieldException`；
同时去掉 `tez-site` / `hive-site` 中 Java 9+ 的 `-Xlog` / `--add-opens`，
并在配置变更后重装 `TEZ_CLIENT`。可使用 `scripts/verify-hive.sh -n hive`
验证写入和读回。

## 本次恢复使用的 Nexus 软件包

| 仓库配置 | 在 Nexus 元数据和目标节点核对的主要软件包 |
| --- | --- |
| [ambari310.repo](http://192.168.100.103:8081/repository/raw/ambari-env/3.1.0-bigtop-3.3.0/ambari310.repo) | Ambari Server / Agent 3.1.0.0-SNAPSHOT，Ambari Metrics 3.1.0.0-1 |
| [bigtop330.repo](http://192.168.100.103:8081/repository/raw/ambari-env/3.1.0-bigtop-3.3.0/bigtop330.repo) | Bigtop Utils 3.3.0、Hadoop 3.3.6、HBase 2.6.3、[Tez 0.10.2 RPM](http://192.168.100.103:8081/repository/raw/ambari-env/3.1.0-bigtop-3.3.0/bigtop330/tez_3_3_0-0.10.2-1.el8.noarch.rpm)、Hive 3.1.3（含 HCatalog、JDBC、WebHCat）、Ranger 2.4.0（Admin、UserSync）、ZooKeeper 3.7.2 |

Hive 使用的 `mariadb-java-client-2.7.1-2.el8.noarch` 是节点 OS 依赖，由节点准备脚本安装。

## HA 开关

```bash
# HA 拓扑（默认）：2 NameNode + 2 ZKFC + 3 JournalNode（去 SecondaryNameNode）+ 2 ResourceManager
terraform apply -var 'node_count=3'

# 标准拓扑：1 NameNode + 1 SecondaryNameNode + 1 ResourceManager
terraform apply -var 'node_count=3' -var 'ha_enabled=false'
```

两种模式的差异（由 `scripts/ambari-cluster.py` 生成蓝图与配置）：

| 项 | 标准（false） | HA（true） |
| --- | --- | --- |
| host_groups | master、worker | master、secondary-master、worker |
| NameNode | 1 | 2（node1=nn1、node2=nn2） |
| ZKFC / JournalNode | 无 | ZKFC×2（与 NN 同机）、JN×3 |
| SecondaryNameNode | 1 | 无 |
| ResourceManager | 1 | 2（rm1/rm2） |
| `fs.defaultFS` | `hdfs://<node1>:8020` | `hdfs://bigtopcluster` |

HA 校验：

```bash
docker exec ambari-cluster-node1 hdfs haadmin -getServiceState nn1   # standby
docker exec ambari-cluster-node1 hdfs haadmin -getServiceState nn2   # active
docker exec ambari-cluster-node1 bash -c 'HADOOP_USER_NAME=yarn yarn rmadmin -getServiceState rm1'  # standby
docker exec ambari-cluster-node1 bash -c 'HADOOP_USER_NAME=yarn yarn rmadmin -getServiceState rm2'  # active

# 通过 nameservice 访问（HA 的关键）
docker exec ambari-cluster-node1 hdfs getconf -confKey fs.defaultFS   # hdfs://bigtopcluster
```

HA 模式下 YARN 有两个 ResourceManager，`8088` 分别映射到宿主 `28088`（rm1，standby）与 `28078`（rm2，active，等于 `ambari_port - 2`）；访问 active 用 `http://<docker-host>:28078/cluster`。

> 两个已知的栈行为（脚本已处理）：`dfs.ha.fencing.methods` 不配会导致 ZKFC 拒绝启动；Ambari 建集群时 `core-site.fs.defaultFS` 仍写 `localhost`，脚本在创建后自动改为 `hdfs://bigtopcluster` 再拉起 YARN。

切换开关会触发集群重建（蓝图的组件与配置是创建期参数）；仅修改 `scripts/` 不会重建，需按上文执行 `converge.sh`。

## 服务部署

默认部署 9 个服务项：`ZOOKEEPER`、`HDFS`、`YARN`、`MAPREDUCE2`、`VICTORIAMETRICS`、`HBASE`、`HIVE`、`RANGER` 八个常驻服务，外加由恢复资源补装的 `TEZ` 客户端（master 组 1 台、worker 组 N-1 台，ZK 与 VMAGENT 全节点）。组件与配置使用 BIGTOP-3.3.0 栈默认值；安装包由 Ambari 从已注册的 Nexus 仓库版本下发。

VictoriaMetrics 走栈默认的 **single 模式**：`VICTORIAMETRICS_SERVER`（全功能单机进程）在 master，`VMAGENT` 在全部节点做抓取；分布式模式的 `VMSTORAGE/VMINSERT/VMSELECT` 在 single 模式下不允许出现。

## MR 冒烟测试

```bash
# 1) 准备输入（HDFS）
docker exec ambari-cluster-node1 bash -c '
  printf "hello world\nhello hadoop\nhello bigtop\nhello yarn\n" > /tmp/input.txt
  hadoop fs -mkdir -p /tmp/mr/input && hadoop fs -put -f /tmp/input.txt /tmp/mr/input/input.txt
  # 提交作业的 staging 目录在 /user/<user>，root 用户需要先建好并 chown
  HADOOP_USER_NAME=hdfs hadoop fs -mkdir -p /user/root
  HADOOP_USER_NAME=hdfs hadoop fs -chown -R root:root /user/root
'

# 2) 跑 wordcount（Bigtop 3.3.0 自带 examples jar）
docker exec ambari-cluster-node1 bash -c '
  hadoop fs -rm -r -f /tmp/mr/output
  yarn jar /usr/bigtop/3.3.0/usr/lib/hadoop-mapreduce/hadoop-mapreduce-examples.jar \
    wordcount /tmp/mr/input /tmp/mr/output
  hadoop fs -cat /tmp/mr/output/part-r-00000
'
```

实测输出：`bigtop 2 / hadoop 2 / hello 4 / world 1 / yarn 2`，作业 `job_…_0001` 状态 `FINISHED/SUCCEEDED`。

## 服务说明

| 服务 | 组件 | 备注 |
| --- | --- | --- |
| HBASE | `HBASE_MASTER`（master）+ `HBASE_REGIONSERVER`（worker） | `hbase.rootdir` 指向 HDFS（HA 时用 nameservice） |
| HIVE | `HIVE_METASTORE`、`HIVE_SERVER`、`WEBHCAT_SERVER` + 客户端 | 元数据库由 Ambari 的 `MYSQL_SERVER` 托管 |
| RANGER | `RANGER_ADMIN` | 库在现有 PostgreSQL；usersync/tagsync 需要外部目录服务，未启用 |


## Hive / Ranger 的数据库选择

| 服务 | 数据库 | 说明 |
| --- | --- | --- |
| Hive | Ambari 托管的 `MYSQL_SERVER`（controller，3306） | 栈把 `hive_database` 标成 `overridable=false`，只能由 Ambari 托管 MySQL；它会自动建 `hive` 库与用户 |
| Ranger | controller 上已有的 PostgreSQL（5432） | `ambari-server.sh` 给 `postgres` 角色设了密码；Ranger setup 用它建 `ranger` 库与 `rangeradmin` 用户 |

这样两者各自拿到足够的建库权限，避免共用 MySQL 时「root 无密码 + hive 用户只有 `hive.*` 权限」导致的 Ranger 初始化失败。

## 已知边界

- 服务集合目前为 ZOOKEEPER/HDFS/YARN/MAPREDUCE2/VICTORIAMETRICS/HBASE/HIVE/RANGER/TEZ；Kerberos、Ranger 授权插件与其他 Bigtop 服务仍需额外配置（KDC、策略、证书），见 [需求文档](../../../docs/docker-cluster-bootstrap-requirements.md) Q4。
- 归档 Ansible（[deployer/ambari-community](../../../deployer/ambari-community/README.md)）是本目录脚本的逻辑参照；运行时未直接调用 Ansible，原因见 [原理分析](../../../docs/docker-cluster-bootstrap-analysis.md) 第 5.4 节。

## 故障排查

```bash
docker logs ambari-cluster-node1 | tail -50
docker exec ambari-cluster-node1 systemctl status ambari-server --no-pager -l
docker exec ambari-cluster-node1 tail -50 /var/log/ambari-server/ambari-server.log
docker exec ambari-cluster-node2 systemctl status ambari-agent --no-pager -l
```

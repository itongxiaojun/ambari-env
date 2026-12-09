# 容器化 Ambari 集群：官方镜像 + Nexus 仓库启动

用 5 个输入，在一台装了 Docker 的 Linux 主机上启动一个 N 节点 Ambari 集群：

- 节点镜像只用**公开官方 Linux 镜像**（默认 `rockylinux/rockylinux:8.10`），不依赖任何“预装安装包”的镜像；
- 所有软件只来自 **`ambari310` / `bigtop330`** 两个 Nexus `.repo`；
- Terraform 管拓扑与顺序，`scripts/` 管节点内动作，动作与归档 playbook 一一对应（见 [原理分析](../../../docs/docker-cluster-bootstrap-analysis.md)）。

## 输入（5 个）

| 输入 | 默认值 | 说明 |
| --- | --- | --- |
| `ssh_target` | `fireflyer@192.168.100.103` | 宿主机登录信息；需免密钥 SSH，可执行 `docker` 与 `curl` |
| `repos` | 现场 Nexus 的 `ambari310.repo` / `bigtop330.repo` | 唯一软件来源 |
| `image` | `rockylinux/rockylinux:8.10` | 需自带 `systemd`（`/sbin/init`）与 `dnf` |
| `node_count` | `3` | 第 1 台为 Ambari Server，其余为 Agent 节点 |
| `components` | `["bigtop-utils"]` | 启动时预装的 Bigtop RPM；空列表表示只准备仓库与 Ambari |
| `ha_enabled` | `false` | **HA 开关**：`true` 时部署 HDFS HA（2 NN + 2 ZKFC + 3 JN，nameservice `bigtopcluster`）与 YARN HA（2 RM），需要 `node_count >= 3` |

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
- `terraform destroy`：删除本次创建的容器与网络，不动宿主机其他对象。

## HA 开关

```bash
# 标准拓扑（默认）：1 NameNode + 1 SecondaryNameNode + 1 ResourceManager
terraform apply -var 'node_count=3'

# HA 拓扑：2 NameNode + 2 ZKFC + 3 JournalNode（去 SecondaryNameNode）+ 2 ResourceManager
terraform apply -var 'node_count=3' -var 'ha_enabled=true'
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

HA 模式下 YARN 有两个 ResourceManager，`8088` 分别映射到宿主 `28088`（rm1，standby）与 `28078`（rm2，active）；访问 active 用 `http://<docker-host>:28078/cluster`。

> 两个已知的栈行为（脚本已处理）：`dfs.ha.fencing.methods` 不配会导致 ZKFC 拒绝启动；Ambari 建集群时 `core-site.fs.defaultFS` 仍写 `localhost`，脚本在创建后自动改为 `hdfs://bigtopcluster` 再拉起 YARN。

切换开关会触发集群重建（蓝图的组件与配置是创建期参数）。

## 服务部署

默认部署 `ZOOKEEPER`、`HDFS`、`YARN`、`MAPREDUCE2`、`VICTORIAMETRICS`、`HBASE` 六个服务（master 组 1 台、worker 组 N-1 台，ZK 与 VMAGENT 全节点），组件与配置使用 BIGTOP-3.3.0 栈默认值；安装包由 Ambari 从已注册的 Nexus 仓库版本下发。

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


## Hive / Ranger 的限制（未启用）

尝试把 HIVE、RANGER 加入蓝图时被 Ambari 的拓扑校验拦住，原因不是我们的配置，而是栈的约束：

```text
400 Topology validation failed: Component [MYSQL_SERVER] must explicitly be set
in the blueprint when hive database is configured with the current settings.
HIVE service validation failed.
```

- `hive-env/hive_database` 在栈里是 `overridable=false`（默认 `New MySQL Database`），蓝图无法改成「使用已有 MySQL」；因此 Ambari 要求蓝图里必须有 `MYSQL_SERVER` 组件，由它托管 MySQL 并自动建 `hive` 库。
- 但 `MYSQL_SERVER` 的 root 凭据由 Ambari 内部生成、不暴露成可注入配置，Ranger 的 `db_root_user/db_root_password` 拿不到；同时它与自建 MariaDB 会争 3306。
- 可行的两条路：① 走 `MYSQL_SERVER`（Hive 用它，Ranger 复用同实例，需要额外改 Ranger 的 DB 初始化方式）；② 修改栈定义（放开 `hive_database` 的 `overridable`）后复用外部 MySQL——本目录已带 `scripts/mariadb-setup.sh`（装库 + 建 `dba/hive/rangeradmin`），但 Ambari 校验仍按栈默认值判断，需要更彻底的栈定制或自定义服务。

HBase 没有这个问题（只依赖 HDFS + ZooKeeper），已默认部署。

## 已知边界

- 服务集合目前固定为 ZOOKEEPER/HDFS/YARN/MAPREDUCE2；HIVE/HBASE/Ranger/Kerberos 需要额外配置（数据库、元数据、证书），见 [需求文档](../../../docs/docker-cluster-bootstrap-requirements.md) Q4。
- 归档 Ansible（[deployer/ambari-community](../../../deployer/ambari-community/README.md)）是本目录脚本的逻辑参照；运行时未直接调用 Ansible，原因见 [原理分析](../../../docs/docker-cluster-bootstrap-analysis.md) 第 5.4 节。

## 故障排查

```bash
docker logs ambari-cluster-node1 | tail -50
docker exec ambari-cluster-node1 systemctl status ambari-server --no-pager -l
docker exec ambari-cluster-node1 tail -50 /var/log/ambari-server/ambari-server.log
docker exec ambari-cluster-node2 systemctl status ambari-agent --no-pager -l
```

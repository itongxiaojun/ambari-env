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

以下值由配置推导，不占输入位（改 `main.tf` 的 `locals` 即可）：集群名 `ambari-cluster`、子网 `192.168.48.0/24`、域名 `<cluster>.local`、Ambari 端口 `28080`、DB 口令 `ambari`、容器名与节点 IP。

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

## 服务部署

默认部署 `ZOOKEEPER`、`HDFS`、`YARN`、`MAPREDUCE2`、`VICTORIAMETRICS` 五个服务（master 组 1 台、worker 组 N-1 台，ZK 与 VMAGENT 全节点），组件与配置使用 BIGTOP-3.3.0 栈默认值；安装包由 Ambari 从已注册的 Nexus 仓库版本下发。

VictoriaMetrics 走栈默认的 **single 模式**：`VICTORIAMETRICS_SERVER`（全功能单机进程）在 master，`VMAGENT` 在全部节点做抓取；分布式模式的 `VMSTORAGE/VMINSERT/VMSELECT` 在 single 模式下不允许出现。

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

# P0/P1 真实验收记录（2026-12-09）

> **环境状态（2026-12-10）**：`community330_ranger24` 已退役，3 个容器与两个 UI 代理已删除；本地 state 已重命名为 `terraform.tfstate.retired-20261210`。以下为历史验收记录，重建后需重新 `terraform import`。

## 环境

| 项目 | 值 |
| --- | --- |
| Ambari Server | `http://192.168.100.103:28083`（Ambari 3.1.0 构建） |
| 集群 | `community330_ranger24`，集群 ID `2`，Stack `BIGTOP-3.3.0` |
| 主机 | `worker1/worker2/worker3.bigtop.apache.org`，均 `HEALTHY` |
| 服务 | HBASE、HDFS、HIVE、MAPREDUCE2、RANGER、TEZ、VICTORIAMETRICS、YARN、ZOOKEEPER |
| Terraform | v1.5.7（darwin_arm64） |
| Provider | 本地开发覆盖 `itongxiaojun/ambari`，Plugin SDK v2 |
| 认证 | `AMBARI_URL`、`AMBARI_LOGIN`、`AMBARI_PASSWORD` 环境变量，密码未写入仓库 |

## P0：集群查询、导入与空集群生命周期

1. `data "ambari_cluster"` 读取 `community330_ranger24`，返回 `cluster_id = "2"`、`version = "BIGTOP-3.3.0"`。
2. 以 `terraform import ambari_cluster.managed community330_ranger24` 纳管已有集群；导入后 `terraform plan` 为 `No changes`。
3. 创建空集群 `tf-p0-20261209`（Stack `BIGTOP-3.3.0`），Ambari 分配集群 ID `52`；再次 `plan` 为 `No changes`。
4. `terraform destroy` 删除该空集群后，`GET /clusters/tf-p0-20261209` 返回 HTTP 404。
5. 验收前确认 `tf-p0-20261209` 不存在；验收后环境只保留原有 `community330_ranger24`。

## P1：发现数据源

五个数据源均对真实 Ambari 完成读取：

| 数据源 | 结果 |
| --- | --- |
| `ambari_stacks` | `BIGTOP`，版本 `3.2.0`、`3.3.0`、`3.4.0`、`3.6.0` |
| `ambari_repository_versions` | `BIGTOP-3.3.0`，仓库版本 ID `1`，版本 `3.3.0` |
| `ambari_stack_versions` | ID `1`，`repository_version = 1`，状态 `OUT_OF_SYNC`；`CURRENT` 含 worker2、worker3，`OUT_OF_SYNC` 含 worker1 |
| `ambari_hosts` | 3 台主机，IP `192.168.32.3-5`，`/default-rack`，`HEALTHY`/`HEALTHY`，维护状态 `OFF` |
| `ambari_services` | 9 个服务；TEZ 为 `INSTALLED`，其余为 `STARTED` |

首次读取时发现 Ambari 集合接口默认只返回部分字段；Provider 已改为显式请求 `Hosts/*`、`ServiceInfo/*`、`ClusterStackVersions/*` 所需字段后复验通过。

## P1：权限绑定生命周期

1. 通过 Ambari API 创建临时用户 `tf-provider-20261209`（验收后删除）。
2. `ambari_privilege.test` 授予 `CLUSTER.USER`；Ambari 返回 201 空响应体且无 `Location` 头。Provider 在创建后反查绑定，状态 ID 为 `community330_ranger24/54`，`permission_label = "Cluster User"`。
3. 第二次 `plan` 为 `No changes`。
4. `terraform state rm` 后以 `terraform import ambari_privilege.test community330_ranger24/54` 重新导入，`plan` 仍为 `No changes`。
5. `terraform destroy` 撤销绑定；Ambari 中仅剩原有的 `ambari-metrics-sd-2` 权限（`privilege_id = 2`）。
6. 删除临时用户，`GET /users/tf-provider-20261209` 返回 HTTP 404。
7. 另以既有组 `security-hdfs-read` 验证 `principal_type = "GROUP"`：创建绑定（ID `55`），二次 `plan` 无变更，`destroy` 后该组的权限列表恢复为空。

首次创建曾因创建响应为空且回查未请求 `PrivilegeInfo/*` 字段而失败；Provider 增加字段请求和短轮询后复验通过，测试环境中的残留权限已清理。

## 兼容性发现

- 该 Ambari 3.1.0 构建对裸 `Accept: application/json` 返回 HTTP 406；`Accept: application/json, */*` 返回正常。Provider 已统一使用后者。
- `POST /clusters/<name>/privileges` 成功时不返回权限 ID，也没有 `Location` 头；权限资源通过列表反查确认新 ID。
- `POST /clusters/<name>` 创建空集群返回 201，随后读取立即生效，无需等待异步请求。

## 复验命令

以下命令在 Provider 目录执行，验收配置位于临时目录。真实环境操作需自行设置连接变量。

```bash
go test ./...
go build -o "$DEV_DIR/terraform-provider-ambari" .

cd terraform/examples
TF_CLI_CONFIG_FILE="$DEV_CONFIG" terraform plan -var='cluster_name=community330_ranger24'
```

权限导入：

```bash
terraform import ambari_privilege.alice community330_ranger24/54
```

没有保存或提交任何测试密码、临时用户凭据和 Terraform 状态。

## P2：Blueprint 与异步部署

### Blueprint 生命周期

1. Provider 创建 `tf-p2-edge`（`BIGTOP-3.3.0`，主机组 `edge`，组件 `ZOOKEEPER_SERVER`、`ZOOKEEPER_CLIENT`，含 `zoo.cfg` 与 `cluster-env` 配置）；Ambari 返回 201 空响应体。
2. 首次 `plan` 发现组件顺序差异。Provider 将组件、主机组和配置改为集合语义后，`plan` 为 `No changes`。
3. `terraform state rm` 后以 `tf-p2-edge` 导入，`plan` 仍为 `No changes`。
4. `terraform destroy` 删除 Blueprint，`GET /blueprints/tf-p2-edge` 返回 HTTP 404。

### 请求诊断数据源

| 读取对象 | 结果 |
| --- | --- |
| `ambari_request`（`tf-p2-drill2`，请求 `48`） | `PENDING`，`terminal = false`，上下文 `Provision Cluster 'tf-p2-drill2'` |
| `ambari_request`（`community330_ranger24`，请求 `1`） | `COMPLETED`，进度 100%，82 个任务全部完成 |
| `ambari_requests`（最近 5 条） | 4–8 号请求均为 `COMPLETED` |
| `ambari_requests`（`FAILED`，最近 5 条） | `23`、`22`、`13`、`12`、`11` |

### Blueprint 部署异步诊断

- 使用已有集群的仓库版本 ID `1` 部署新集群时，Ambari 返回 500：`Could not identify repository version with stack BIGTOP-3.3.0 and version 1`，未创建集群。部署资源因此将 `repository_version` 设为可选，通常省略。
- 不带 `repository_version` 提交部署返回 202 和请求 `45`，随后请求长期 `PENDING`。原因是目标主机 `worker1` 已归属 `community330_ranger24`；新集群只创建了 ZOOKEEPER 服务，没有主机。删除该测试集群后请求返回 404。
- Provider 以 `timeouts.create = "30s"` 复测 `tf-p2-drill2`，返回：
  `timed out waiting for cluster deployment request 48 (last status PENDING, progress 0%)`，诊断中包含请求 ID 和排查地址。测试集群随后通过 Ambari API 删除，`worker1-3` 仍健康归属原集群。
- 上述两次探测的集群与请求均已清理，环境恢复为仅 `community330_ranger24`。

### 未完成项

成功的 Blueprint 部署（安装服务并到达 `COMPLETED`）尚未实测：当前三台 Agent 均属于现有集群，无法作为新集群的目标主机。需要一台未归属任何集群的 Agent，或在隔离 Ambari 实例中重复验收。`ambari_repository_version` 资源（注册完整仓库定义）也尚未实现，当前部署由 Ambari 在省略 `repository_version` 时自动选择仓库。

## 现场集群接管：community330_ranger24

在 [接管工作区](../lab/community330/README.md) 中完成：

1. 以 `terraform import ambari_cluster.cluster community330_ranger24` 导入集群记录，资源配置为 `version = "BIGTOP-3.3.0"`，并设置 `prevent_destroy`。
2. 导入后 `terraform plan` 为 `No changes`。
3. `terraform apply` 保存主机、服务、Stack 版本、仓库版本、Stack 目录和权限快照；再次 `plan` 仍为 `No changes`。
4. 状态中包含 1 个资源（`ambari_cluster.cluster`）和 6 个只读数据源；输出列出 3 台健康主机、9 个服务、集群 `OUT_OF_SYNC` 的 Stack 版本和 `ambari-metrics-sd-2` 的权限绑定。
5. 接管不修改 Ambari。服务启停、配置、主机分配和权限变更仍由 Ambari 侧执行；数据源在每次计划时刷新，变更体现为输出变化。

# Ambari 3.1.0 Terraform Provider

通过 Ambari REST API v1 接管已有集群、发现集群拓扑、绑定集群级权限，并用 Blueprint 声明新集群部署。使用 Terraform Plugin SDK v2，保留参考实现的 `api_url`、`login`、`password`、`ambari_cluster` 命名。已交付的 P0、P1、P2 功能与真实验收范围见 [功能规划](ROADMAP.md) 和 [验收记录](ACCEPTANCE.md)。

已支持：

- 资源：`ambari_cluster`、`ambari_privilege`、`ambari_blueprint`、`ambari_cluster_deployment`
- 数据源：`ambari_cluster`、`ambari_stacks`、`ambari_repository_versions`、`ambari_stack_versions`、`ambari_hosts`、`ambari_services`、`ambari_request`、`ambari_requests`

参考实现：[disaster37/terraform-provider-ambari](https://github.com/disaster37/terraform-provider-ambari) · [集群 API](https://github.com/apache/ambari/blob/trunk/ambari-server/docs/api/v1/cluster-resources.md)

## 数据源

| 数据源 | 输入 | 读取内容 |
| --- | --- | --- |
| `ambari_cluster` | `cluster_name` | 数字集群 ID、Stack 标识、`provisioning_state`、`security_type` |
| `ambari_stacks` | 无 | 所有已注册 Stack 及各版本 |
| `ambari_repository_versions` | `stack_name`、`stack_version` | 仓库版本 ID、显示名、版本 |
| `ambari_stack_versions` | `cluster_name` | 集群 Stack 版本、状态、仓库版本、各主机状态分组 |
| `ambari_hosts` | `cluster_name` | 主机名、IP、机架、健康状态、维护状态 |
| `ambari_services` | `cluster_name` | 服务名、状态 |
| `ambari_privileges` | `cluster_name` | 权限 ID、主体、主体类型、权限名和标签 |
| `ambari_request` | `cluster_name`、`request_id` | 单个 Ambari 请求的状态、进度、上下文、时间、任务计数 |
| `ambari_requests` | `cluster_name`，可选 `status`、`limit` | 最近请求列表，可按状态过滤 |

```hcl
data "ambari_cluster" "lab" {
  cluster_name = "lab"
}

data "ambari_hosts" "lab" {
  cluster_name = "lab"
}

data "ambari_stack_versions" "lab" {
  cluster_name = "lab"
}

output "host_names" {
  value = [for host in data.ambari_hosts.lab.hosts : host.host_name]
}
```

`ambari_stack_versions` 的 `host_states` 为对象列表，每项包含 `state`（如 `CURRENT`、`OUT_OF_SYNC`）和 `hosts`。`repository_version` 是仓库版本 ID，可用 `ambari_repository_versions` 解析显示名。完整样例见 [发现样例](examples/discovery/main.tf)。

### 请求诊断

`ambari_request` 和 `ambari_requests` 用于在部署失败或超时后确认请求终态、进度和失败任务数。`terminal` 在 `COMPLETED`、`FAILED`、`ABORTED`、`TIMEDOUT` 时为 `true`。

```hcl
data "ambari_requests" "failed" {
  cluster_name = "lab"
  status       = "FAILED"
  limit        = 10
}

output "failed_requests" {
  value = [for request in data.ambari_requests.failed.requests : request.request_id]
}
```

## 创建和导入集群

在使用相同 provider 声明的 Terraform 配置中添加资源。将 `version` 替换为服务器上可用的 Stack 标识，例如 `BIGTOP-3.3.0`。

```hcl
resource "ambari_cluster" "lab" {
  cluster_name = "lab"
  version      = "BIGTOP-3.3.0"

  lifecycle {
    prevent_destroy = true
  }
}
```

`cluster_id` 是 Ambari 返回的数字 ID，在 Terraform 中以字符串表示。Terraform 导入键为集群名。在资源配置所在目录使用相同的开发覆盖执行导入。

```bash
terraform import ambari_cluster.lab lab
```

资源的集群名或 Stack 标识变更会触发替换。删除资源会向 Ambari 发出集群删除请求。接管已有集群时先核对配置中的 Stack 标识，保留示例中的 `prevent_destroy` 可阻止意外删除或替换。

`ambari_cluster` 只创建或接管集群记录。使用 Blueprint 部署集群时必须改用 `ambari_cluster_deployment`，不要对同一集群同时声明两个资源。

## 集群级权限绑定

`ambari_privilege` 向已存在的用户或组授予集群级权限。用户和组本身不由本 Provider 创建。

```hcl
resource "ambari_privilege" "alice" {
  cluster_name    = "lab"
  principal_name  = "alice"
  principal_type  = "USER"
  permission_name = "CLUSTER.USER"
}
```

- `principal_type` 取 `USER` 或 `GROUP`。
- `permission_name` 仅接受该集群资源类型支持的权限：`CLUSTER.USER`、`CLUSTER.ADMINISTRATOR`、`CLUSTER.OPERATOR`、`SERVICE.ADMINISTRATOR`、`SERVICE.OPERATOR`。
- 绑定不可原地修改，字段变更会撤销旧绑定并创建新绑定。
- Terraform ID 形式为 `<cluster_name>/<privilege_id>`，可直接导入。删除资源只撤销其管理的这一条绑定。

```bash
terraform import ambari_privilege.alice lab/54
```

完整样例见 [权限样例](examples/privilege/main.tf)。Ambari 创建权限成功时返回 201、空响应体且不带 `Location` 头，Provider 会在创建后按主体和权限名反查新绑定的 ID。

## Blueprint 定义

`ambari_blueprint` 管理全局 Blueprint 定义。主机组和配置在 Provider 内按集合处理：组件与配置的书写顺序不影响计划结果。

```hcl
resource "ambari_blueprint" "edge" {
  blueprint_name = "edge-lab"
  stack_name     = "BIGTOP"
  stack_version  = "3.3.0"

  host_groups {
    name       = "edge"
    components = ["ZOOKEEPER_SERVER", "ZOOKEEPER_CLIENT"]

    configurations {
      type = "zoo.cfg"
      properties = {
        tickTime = "2000"
      }
    }
  }

  configurations {
    type = "cluster-env"
    properties = {
      stack_name = "BIGTOP"
    }
  }
}
```

Terraform ID 为 `blueprint_name`，导入键相同：

```bash
terraform import ambari_blueprint.edge edge-lab
```

删除 Blueprint 前必须先删除引用它的部署，否则 Ambari 会拒绝删除。完整样例见 [Blueprint 样例](examples/blueprint/main.tf)。

## Blueprint 部署

`ambari_cluster_deployment` 将 Blueprint 和主机组映射提交给 Ambari，创建并部署新集群。所有配置字段均为替换字段。

```hcl
resource "ambari_cluster_deployment" "edge" {
  cluster_name   = "edge-lab"
  blueprint_name = ambari_blueprint.edge.blueprint_name

  host_groups {
    name  = "edge"
    hosts = ["worker4.bigtop.apache.org"]
  }

  timeouts {
    create = "90m"
  }
}

output "deployment_request_id" {
  value = ambari_cluster_deployment.edge.request_id
}
```

- `host_groups.name` 必须与 Blueprint 中的主机组名称一致；`hosts` 为目标 Agent 的 FQDN。目标主机必须是已安装并运行 Agent、且尚未归属其他集群的节点。
- `repository_version` 可选，通常省略，由 Ambari 从 Stack 选择可用仓库。该环境会拒绝使用已有集群的仓库版本 ID 部署新集群。
- 创建时 Provider 解析 Ambari 返回的请求 ID，轮询至 `COMPLETED`。`FAILED`、`ABORTED`、`TIMEDOUT` 或等待超时会返回包含请求 ID 的诊断，并提示用 `ambari_request` 数据源或 Ambari UI 排查。
- 超时由 `timeouts.create` 控制，默认 60 分钟。超时不代表部署已停止；集群可能仍在 `PENDING` 或 `IN_PROGRESS`。
- 应用失败时 Terraform 不保留资源状态。若 Ambari 已创建集群但请求失败，先用 `ambari_cluster` 数据源确认状态，再通过 Ambari API/UI 删除，或导入为 `ambari_cluster` 后执行 `destroy`。
- 该资源不提供导入。删除资源会向 Ambari 发出集群删除请求，并同时清理相关请求。
- 该资源与 `ambari_cluster` 互斥，同一集群只能由一个资源配置管理。

完整样例见 [部署样例](examples/deployment/main.tf)。

## 本地构建与查询

从本目录运行以下命令。将环境变量设置为目标 Ambari Server 的连接参数。

```bash
go test ./...
dev_dir=$(mktemp -d)
go build -o "$dev_dir/terraform-provider-ambari" .

dev_config="$dev_dir/terraform.rc"
cat > "$dev_config" <<EOF_CONFIG
provider_installation {
  dev_overrides {
    "itongxiaojun/ambari" = "$dev_dir"
  }
  direct {}
}
EOF_CONFIG

export AMBARI_URL=https://ambari.example.org
export AMBARI_LOGIN=admin
# 通过本地安全方式设置 AMBARI_PASSWORD。
TF_CLI_CONFIG_FILE="$dev_config" terraform -chdir=examples plan -var='cluster_name=lab'
```

开发覆盖直接加载本地二进制，运行示例时跳过 `terraform init`。URL 可带反向代理路径与 `/api/v1` 后缀。密码也可通过 provider 的敏感字段传入。

## 兼容性说明

- 当前部署的 Ambari 3.1.0 构建对裸 `Accept: application/json` 返回 HTTP 406；Provider 使用 `application/json, */*` 进行内容协商。
- 部分集合接口默认只返回少量字段。Provider 对主机、服务、集群 Stack 版本和请求显式请求所需字段。
- 主机、服务、权限和请求列表当前一次性读取，未实现自动分页；超大集群的收敛时间需要另行评估。
- 部署的异步轮询间隔为 5 秒；请求缺少 ID 时会按 `Provision Cluster '<name>'` 上下文反查。

## 验收与后续

2026-12-09 已在 `192.168.100.103:28083` 的 `community330_ranger24`（`BIGTOP-3.3.0`）完成（该环境已于 2026-12-10 退役，记录保留为历史）：

- P0：查询、导入、空集群创建/删除、二次计划无差异。
- P1：五类发现数据源；用户和组的权限绑定创建、导入、撤销。
- P2：Blueprint 创建、导入、删除；请求数据源读取；Blueprint 部署的异步超时诊断与清理。

P2 的完整成功部署需要一台未归属现有集群的 Agent，当前三台主机均属于已有集群。隔离环境部署验收仍待执行。细节见 [验收记录](ACCEPTANCE.md)。

现场集群 `community330_ranger24` 已通过 [接管工作区](../lab/community330/README.md) 导入：集群记录由 `ambari_cluster` 管理，主机、服务、Stack 版本、仓库版本和权限作为只读快照随计划刷新。

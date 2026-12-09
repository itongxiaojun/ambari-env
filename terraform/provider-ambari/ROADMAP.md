# Ambari 3.1.0 Terraform Provider 功能规划

## 目标与现状

Provider 通过 Ambari REST API v1 接管已有集群，逐步支持用 Terraform 声明集群拓扑、服务配置和访问权限。部署 Ambari Server、安装 Agent 和准备软件仓库由 Terraform 基础设施模块负责，不由本 Provider 承担。完整生命周期分层见 [用 Terraform 管理 Ambari 完整生命周期](../../docs/terraform-ambari-lifecycle.md)。以仓库实际部署的 Ambari 3.1.0 构建为验收基线，记录构建版本或提交、Stack 标识及仓库版本。

当前代码使用 Terraform Plugin SDK v2，已交付 P0、P1 和 P2 代码：

- 连接配置、`ambari_cluster` 资源与同名数据源。
- 集群发现数据源：Stack 目录、仓库版本、集群 Stack 版本、注册主机、已有服务。
- `ambari_privilege` 资源：向已有用户或组授予、导入和撤销集群级权限。
- `ambari_blueprint` 资源：管理 Blueprint 定义，支持导入。
- `ambari_cluster_deployment` 资源：提交 Blueprint 部署，跟踪 Ambari 请求至终态并报告超时。
- `ambari_request`、`ambari_requests` 数据源：读取单次请求和最近请求列表，用于失败诊断。

2026-12-09 在 `192.168.100.103:28083` 的 `community330_ranger24`（`BIGTOP-3.3.0`，3 台主机）完成 P0、P1 实测（该环境已于 2026-12-10 退役）；P2 完成 Blueprint 生命周期、请求诊断和部署异步超时实测。P2 的完整成功部署需要未归属现有集群的 Agent，仍待隔离环境验收。验收环境、命令与结果见 [验收记录](ACCEPTANCE.md)。实现与运行说明见 [README](README.md)。

## 开发阶段

| 阶段 | 功能范围 | 状态与完成条件 |
| --- | --- | --- |
| P0 · 首版验收 | 连接配置、`ambari_cluster` 资源与同名数据源、Terraform 开发覆盖 | **已完成（2026-12-09）**。真实环境完成查询、空集群创建、导入、刷新和删除；第二次 `plan` 无变更。 |
| P1 · 集群发现与权限 | 查询 Stack、仓库版本、已注册主机和已有服务；实现集群级权限绑定，先支持向已有用户或组授予角色 | **已完成（2026-12-09）**。数据源可填充部署输入；权限绑定可创建、导入和撤销，重复执行无变更，撤销仅影响当前绑定。 |
| P2 · Blueprint 部署 | 管理 Blueprint 定义和主机组映射，从已注册 Agent 中选择目标主机，提交一次集群部署。实现异步请求跟踪和超时诊断。 | **代码已完成（2026-12-09）**。Blueprint 创建、导入、删除与请求诊断已实测；部署请求的异步超时诊断和清理已实测。完整成功部署仍待在隔离环境用未归属 Agent 的小型拓扑验证。 |
| P3 · 已有集群运维 | 逐步接管主机分配、服务声明和配置版本。定义服务安装与启停的异步行为，区分 Terraform 管理的字段和 Ambari 返回的运行时字段。 | 导入后可生成无变更计划。配置漂移可检测，服务操作能报告终态，更新单个配置类型时保留同一集群的其他配置。 |
| P4 · 升级与发布 | 先查询升级资格、可用路径和预检查结果，再评估受支持的升级操作。建立版本兼容矩阵、变更日志和发布产物。 | 用文档化的测试矩阵验证支持范围。升级流程覆盖预检查失败、中断和恢复，能够区分执行中、成功和失败状态。 |

P1 的发现能力与权限管理已分别交付。P2 依赖目前的 Stack、仓库版本和主机查询结果。`ambari_cluster` 与 `ambari_cluster_deployment` 互斥，同一集群只能由一个资源配置管理。P3 和 P4 的资源名、导入键和更新语义会在相关 API 验证后确定。

按生命周期分层，P2 交付 `ambari_repository_version`、`ambari_blueprint`、`ambari_cluster_deployment`；P3 交付 `ambari_service`、`ambari_config`、`ambari_host`、`ambari_kerberos`，可选 `ambari_user`/`ambari_group`。所有返回请求 ID 的操作共用异步跟踪，超时保留请求 ID，重试前先读取现有对象状态。

## 使用样例

### 查询集群并在计划中读取 ID

在配置好 `itongxiaojun/ambari` 后，设置 `AMBARI_URL`、`AMBARI_LOGIN` 和 `AMBARI_PASSWORD`，按现有集群名执行以下配置。可以直接使用仓库中的完整示例。[查询样例](examples/main.tf)

```hcl
data "ambari_cluster" "existing" {
  cluster_name = "lab"
}

output "cluster_id" {
  value = data.ambari_cluster.existing.cluster_id
}
```

### 发现部署输入

主机、服务和 Stack 版本数据源可为后续 Blueprint 部署提供输入。[发现样例](examples/discovery/main.tf)

```hcl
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

### 纳管已有集群

当前可声明 `ambari_cluster`，以集群名执行 `terraform import ambari_cluster.lab lab`。将资源配置中的 `version` 填为服务器当前 Stack 标识，并在导入后通过 `terraform plan` 检查差异。接管时可用 `prevent_destroy` 防止执行计划中的集群替换。[资源与导入样例](README.md#创建和导入集群)

### 绑定集群权限

```hcl
resource "ambari_privilege" "alice" {
  cluster_name    = "lab"
  principal_name  = "alice"
  principal_type  = "USER"
  permission_name = "CLUSTER.USER"
}
```

导入键为 `<cluster_name>/<privilege_id>`。用户在创建绑定前必须已存在。[权限样例](examples/privilege/main.tf)

### 用 Blueprint 部署小型集群

P2 的验收样例从未归属现有集群的 Agent 开始。Terraform 先声明 Blueprint，再提交主机组映射并等待安装终态。[部署样例](examples/deployment/main.tf)

```hcl
resource "ambari_blueprint" "edge" {
  blueprint_name = "edge-lab"
  stack_name     = "BIGTOP"
  stack_version  = "3.3.0"

  host_groups {
    name       = "edge"
    components = ["ZOOKEEPER_SERVER", "ZOOKEEPER_CLIENT"]
  }
}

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
```

失败或超时后，用 `request_id` 输出和 `ambari_request` 数据源查看终态、进度和失败任务数，再用 `ambari_cluster` 数据源核对集群状态。

## 生命周期与验收

- **读取和导入**。读取区分对象缺失、认证失败和服务端失败。导入尽可能从 API 补齐 Terraform 所需字段，并验证既有对象在下一次计划中保持稳定。
- **异步操作**。对返回请求 ID 的操作，追踪 Ambari 请求至终态。超时诊断保留请求 ID；再次执行前先读取现有对象和请求状态，避免重复提交。
- **删除与替换**。每种资源明确删除的实际 API 行为和依赖关系。在隔离环境验证空集群删除及对象已被外部删除后的行为；已有服务和数据的集群单独验证。
- **测试分层**。模拟 API 覆盖请求格式、认证错误、404、冲突和异步失败；Terraform CLI 验证 Provider 加载，以及计划、应用、导入和刷新；真实 Ambari 环境验证 Stack、权限、服务状态和配置语义。

## 下一阶段交付

1. 在隔离 Ambari 环境准备至少一台未归属集群的 Agent，用小型 Blueprint（单主机组、单服务）完成 P2 成功部署验收，记录请求终态、服务状态和集群清理过程。
2. 明确仓库版本来源：实现 `ambari_repository_version` 资源（含 OS 与仓库定义、唯一 URL 校验），或在基础设施流程中注册仓库。当前 `ambari_cluster_deployment` 省略 `repository_version` 时由 Ambari 自动选择。
3. 随后推进 P3：接管主机分配、服务声明和配置版本，定义安装/启停的异步行为与运行时字段边界。
4. 评估 P4 的升级资格、路径和预检查 API；资源名、导入键和更新语义在验证后确定。

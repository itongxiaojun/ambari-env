# community330_ranger24 Terraform 接管工作区

> **环境状态（2026-12-10）**：`community330_ranger24` 已退役，3 个容器与两个 UI 代理已删除；本地 state 已重命名为 `terraform.tfstate.retired-20261210`。以下为历史验收记录，重建后需重新 `terraform import`。

本目录曾把现场集群 `community330_ranger24` 的集群记录导入 Terraform 状态，并用只读数据源同步主机、服务、Stack 版本、仓库版本和权限。导入后 `terraform plan` 无变更，后续每次计划都会从 Ambari 刷新状态。

## 接管范围

| 对象 | 管理方式 | 说明 |
| --- | --- | --- |
| 集群记录（名称、数字 ID、Stack 标识） | `ambari_cluster` 资源 | 已导入，`prevent_destroy` 保护；名称或 Stack 标识变更会触发替换 |
| 主机、服务、Stack 版本、仓库版本、权限 | 只读数据源 | 快照保存到 Terraform state，每次计划刷新；变更体现为输出变化，不是资源漂移 |
| 服务启停、配置版本、主机分配、权限绑定 | 暂未纳管 | 需要 P3 资源；当前不要通过 Terraform 修改 |

权限目前是只读快照。若要纳管某一条现有绑定，可另加 `ambari_privilege` 资源并以 `<cluster_name>/<privilege_id>` 导入，同时加 `prevent_destroy`。现有 `ambari-metrics-sd-2` 的绑定属于 Metrics 服务账号，默认不纳管。

## 前置条件

1. Provider 已构建并配置开发覆盖（Provider 尚未发布到 Registry）：

```bash
cd ../../provider-ambari
go build -o /tmp/ambari-provider/terraform-provider-ambari .

cat > /tmp/ambari-provider/dev.tfrc <<'EOF_CONFIG'
provider_installation {
  dev_overrides {
    "itongxiaojun/ambari" = "/tmp/ambari-provider"
  }
  direct {}
}
EOF_CONFIG
```

2. 设置 Ambari 连接参数并保留密码在本地安全位置：

```bash
export TF_CLI_CONFIG_FILE=/tmp/ambari-provider/dev.tfrc
export AMBARI_URL=http://192.168.100.103:28083
export AMBARI_LOGIN=admin
export AMBARI_PASSWORD='...'
```

## 首次接管

工作区已导入并保存了快照；重新执行时先确认计划无变更：

```bash
cd terraform/lab/community330
terraform plan
```

如果状态丢失，重新导入集群记录，再让数据源刷新：

```bash
terraform import ambari_cluster.cluster community330_ranger24
terraform apply
```

`terraform import` 只读取 Ambari，不修改集群。导入后 `plan` 应为 `No changes`。

## 日常同步

```bash
# 只刷新数据源并查看差异，不保存
terraform plan

# 把最新快照写回 state（不修改 Ambari）
terraform apply -refresh-only

# 用于自动化的漂移检查：0=无变化，2=有变化，1=错误
terraform plan -detailed-exitcode
```

主机、服务、Stack 版本、仓库版本和权限的变化会显示为输出变化。若需要机器可读快照：

```bash
terraform output -json > snapshot-$(date +%Y%m%d-%H%M).json
```

快照文件包含主机 IP、权限主体等信息，按需保存，不要提交到公开仓库。

## 状态与保护

- 状态文件为本目录的 `terraform.tfstate`，已被上层 `.gitignore` 忽略；不要提交。请按团队策略备份，丢失后按上面的导入步骤重建。
- 资源带 `prevent_destroy`。不要执行 `terraform destroy`、删除资源块或 `terraform state rm ambari_cluster.cluster`。
- `version` 必须保持 `BIGTOP-3.3.0`；如需升级 Stack，按 P4 流程单独评估，不要在共享集群上直接改。
- 本工作区只读现有对象。服务启停、配置修改、主机维护模式请继续走 Ambari UI/API，等待 P3 资源交付后再迁入 Terraform。
- 不要在共享集群上使用 `-target` 绕过依赖；不要用本工作区做 Blueprint 部署（`ambari_cluster_deployment` 与 `ambari_cluster` 互斥）。

## 输出说明

| 输出 | 内容 |
| --- | --- |
| `cluster` | 名称、集群 ID、版本、`provisioning_state`、`security_type` |
| `hosts` | 主机名、IP、机架、健康状态、维护状态 |
| `services` | 服务名到状态的映射 |
| `stack_versions` | 集群 Stack 版本、仓库版本 ID、状态、主机状态分组 |
| `repository_versions` | 仓库版本 ID、显示名、版本 |
| `stacks` | Stack 目录及版本 |
| `privileges` | 权限 ID、主体、类型、权限名和标签 |

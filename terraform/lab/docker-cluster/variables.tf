# 最小输入面：6 个变量。其余（集群名、子网、域名、端口、口令、容器名、IP）
# 都是推导值或本文件内的常量，改一处即可，不占用输入位。

variable "ssh_target" {
  description = "宿主机登录信息，形如 user@host；该账户需免密钥 SSH，且能执行 docker 与 curl。"
  type        = string
  default     = "fireflyer@192.168.100.103"

  validation {
    condition     = can(regex("^[a-zA-Z0-9_][a-zA-Z0-9_.-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*$", var.ssh_target))
    error_message = "ssh_target 必须是 user@host 形式。"
  }
}

variable "repos" {
  description = "Ambari 与 Bigtop 的 dnf 仓库定义文件地址；文件名取 URL 最后一段，写入节点 /etc/yum.repos.d/。"
  type = object({
    ambari = string
    bigtop = string
  })
  default = {
    ambari = "http://192.168.100.103:8081/repository/raw/ambari-env/3.1.0-bigtop-3.3.0/ambari310.repo"
    bigtop = "http://192.168.100.103:8081/repository/raw/ambari-env/3.1.0-bigtop-3.3.0/bigtop330.repo"
  }

  validation {
    condition     = alltrue([for url in values(var.repos) : can(regex("^https?://[^[:space:]]+$", url))])
    error_message = "仓库地址必须是 http(s) URL。"
  }

  validation {
    condition     = alltrue([for url in values(var.repos) : can(regex("^[a-z0-9][a-z0-9._-]*\\.repo$", basename(url)))])
    error_message = "仓库地址最后一段必须是 <name>.repo，例如 .../ambari310.repo。"
  }
}

variable "image" {
  description = "节点使用的公开官方 Linux 镜像；需自带 systemd（/sbin/init）与 dnf，例如 rockylinux/rockylinux:8.10。"
  type        = string
  default     = "rockylinux/rockylinux:8.10"

  validation {
    condition     = can(regex("^[^[:space:]]+$", var.image))
    error_message = "image 不能为空且不能包含空白字符。"
  }
}

variable "node_count" {
  description = "节点数量；第 1 台为 Ambari Server，其余为 Agent 节点。"
  type        = number
  default     = 3

  validation {
    condition     = var.node_count >= 1 && var.node_count <= 10 && floor(var.node_count) == var.node_count
    error_message = "node_count 必须是 1-10 之间的整数。"
  }
}

variable "ha_enabled" {
  description = "是否部署 HDFS/YARN 高可用：2 NameNode + 2 ZKFC + 3 JournalNode、2 ResourceManager（需要 node_count >= 3）。默认 true，与当前验收过的 lab 拓扑一致；单机拓扑显式传 -var ha_enabled=false。"
  type        = bool
  default     = true
}

variable "components" {
  description = "启动时预装的 Bigtop 组件 RPM 名（来自 bigtop330 仓库）；空列表表示只准备仓库与 Ambari。"
  type        = list(string)
  default     = ["bigtop-utils"]

  validation {
    condition     = alltrue([for name in var.components : can(regex("^[A-Za-z0-9][A-Za-z0-9+._-]*$", name))])
    error_message = "组件名必须是合法的 RPM 包名，只允许字母、数字和 + . _ -。"
  }
}

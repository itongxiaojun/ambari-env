terraform {
  required_version = ">= 1.4.0"
}

locals {
  # 推导常量：同一宿主机跑多套时改这里（容器名、网络、IP、域名、端口随之变化）。
  name        = "ambari-cluster"
  subnet      = "192.168.48.0/24"
  domain      = "${local.name}.local"
  ambari_port = 28080
  db_password = "ambari"

  # 由 scripts/ambari-cluster.py 的蓝图部署；两处需保持一致。
  services = ["ZOOKEEPER", "HDFS", "YARN", "MAPREDUCE2", "VICTORIAMETRICS"]

  # 宿主机端口映射（只在 master 节点）：宿主端口 -> 容器端口
  published_ports = [
    "28088:8088",  # YARN ResourceManager UI / REST
    "28070:50070", # HDFS NameNode UI
    "28098:19888", # MapReduce JobHistory UI
    "28428:8428",  # VictoriaMetrics
    "28016:16010", # HBase Master UI
  ]

  nodes = [for index in range(var.node_count) : {
    name      = "node${index + 1}"
    container = "${local.name}-node${index + 1}"
    ip        = cidrhost(local.subnet, index + 3)
    fqdn      = "node${index + 1}.${local.domain}"
  }]

  # 脚本改动会触发重新执行，避免“改了脚本 plan 却无变化”。
  scripts = [
    "cluster-init.sh",
    "scripts/node-prepare.sh",
    "scripts/ambari-server.sh",
    "scripts/ambari-agent.sh",
    "scripts/ambari-cluster.py",
    "scripts/mariadb-setup.sh",
  ]
  script_hash = sha256(join("", [for file in local.scripts : filesha256("${path.module}/${file}")]))
}

resource "terraform_data" "cluster" {
  triggers_replace = {
    ssh_target = var.ssh_target
    ambari     = var.repos.ambari
    bigtop     = var.repos.bigtop
    image      = var.image
    node_count = var.node_count
    components = join(",", var.components)
    ha         = tostring(var.ha_enabled)
    cluster    = local.name
    subnet     = local.subnet
    domain     = local.domain
    port       = tostring(local.ambari_port)
    scripts    = local.script_hash
  }

  lifecycle {
    precondition {
      condition     = !var.ha_enabled || var.node_count >= 3
      error_message = "ha_enabled = true 至少需要 node_count = 3（2 个 NameNode + 至少 1 个 worker）。"
    }
  }

  provisioner "local-exec" {
    working_dir = path.module
    command     = "bash ./cluster-init.sh up"
    environment = {
      SSH_TARGET         = var.ssh_target
      AMBARI_REPO        = var.repos.ambari
      BIGTOP_REPO        = var.repos.bigtop
      NODE_IMAGE         = var.image
      NODE_COUNT         = tostring(var.node_count)
      COMPONENTS         = join(" ", var.components)
      CLUSTER_NAME       = local.name
      CLUSTER_SUBNET     = local.subnet
      CLUSTER_DOMAIN     = local.domain
      AMBARI_PORT        = tostring(local.ambari_port)
      AMBARI_DB_PASSWORD = local.db_password
      EXTRA_PORTS        = join(" ", local.published_ports)
      HA_ENABLED         = tostring(var.ha_enabled)
    }
  }

  # destroy 只读状态里的值，避免重建时用新参数删旧集群。
  provisioner "local-exec" {
    when        = destroy
    working_dir = path.module
    command     = "bash ./cluster-init.sh down"
    environment = {
      SSH_TARGET         = self.triggers_replace.ssh_target
      AMBARI_REPO        = self.triggers_replace.ambari
      BIGTOP_REPO        = self.triggers_replace.bigtop
      NODE_IMAGE         = self.triggers_replace.image
      NODE_COUNT         = tostring(self.triggers_replace.node_count)
      COMPONENTS         = self.triggers_replace.components
      CLUSTER_NAME       = self.triggers_replace.cluster
      CLUSTER_SUBNET     = self.triggers_replace.subnet
      CLUSTER_DOMAIN     = self.triggers_replace.domain
      AMBARI_PORT        = self.triggers_replace.port
      AMBARI_DB_PASSWORD = ""
      EXTRA_PORTS        = ""
      # 旧状态可能没有 ha 这个 trigger，用 lookup 兼容
      HA_ENABLED = lookup(self.triggers_replace, "ha", "false")
    }
  }
}

output "cluster" {
  description = "集群拓扑：网络、子网、域名与节点（第 1 台为 Ambari Server）。"
  value = {
    name    = local.name
    network = "${local.name}-net"
    subnet  = local.subnet
    domain  = local.domain
    nodes = [for node in local.nodes : {
      hostname  = node.name
      container = node.container
      ip        = node.ip
      fqdn      = node.fqdn
    }]
  }
}

output "ambari" {
  description = "Ambari Server 访问入口与默认账号。"
  value = {
    url  = "http://<docker-host>:${local.ambari_port}"
    port = local.ambari_port
    user = "admin"
  }
}

output "endpoints" {
  description = "宿主机上可直接访问的 Web 入口。"
  value = {
    ambari          = "http://<docker-host>:${local.ambari_port}"
    yarn            = "http://<docker-host>:28088"
    hdfs            = "http://<docker-host>:28070"
    jobhistory      = "http://<docker-host>:28098"
    victoriametrics = "http://<docker-host>:28428"
    hbase           = "http://<docker-host>:28016"
    hive            = "thrift://<docker-host>:28010（HiveServer2）"
    ranger          = "http://<docker-host>:28060"
  }
}

output "topology" {
  description = "HDFS/YARN 拓扑：是否 HA 及对应组件。"
  value = {
    ha   = var.ha_enabled
    hdfs = var.ha_enabled ? "2 NameNode + 2 ZKFC + 3 JournalNode（nameservice=bigtopcluster）" : "1 NameNode + 1 SecondaryNameNode"
    yarn = var.ha_enabled ? "2 ResourceManager（rm1/rm2）" : "1 ResourceManager"
  }
}

output "services" {
  description = "集群部署的服务（含 VictoriaMetrics 单机模式）。"
  value       = local.services
}

output "sources" {
  description = "软件来源：只有 Nexus 的两个仓库与官方基础镜像。"
  value = {
    image  = var.image
    ambari = var.repos.ambari
    bigtop = var.repos.bigtop
  }
}

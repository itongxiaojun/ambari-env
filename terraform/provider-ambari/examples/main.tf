terraform {
  required_providers {
    ambari = {
      source = "itongxiaojun/ambari"
    }
  }
}

provider "ambari" {}

variable "cluster_name" {
  type = string
}

data "ambari_cluster" "existing" {
  cluster_name = var.cluster_name
}

output "cluster_id" {
  value = data.ambari_cluster.existing.cluster_id
}

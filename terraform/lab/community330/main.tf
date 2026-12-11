terraform {
  required_version = ">= 1.4.0"

  required_providers {
    ambari = {
      source = "itongxiaojun/ambari"
    }
  }
}

provider "ambari" {}

variable "cluster_name" {
  type    = string
  default = "community330_ranger24"
}

variable "stack_name" {
  type    = string
  default = "BIGTOP"
}

variable "stack_version" {
  type    = string
  default = "3.3.0"
}

# The cluster record is imported and owned by Terraform. The stack version must
# match Ambari's cluster version, otherwise the plan proposes a replacement.
resource "ambari_cluster" "cluster" {
  cluster_name = var.cluster_name
  version      = "${var.stack_name}-${var.stack_version}"

  lifecycle {
    prevent_destroy = true
  }
}

data "ambari_hosts" "cluster" {
  cluster_name = ambari_cluster.cluster.cluster_name
}

data "ambari_services" "cluster" {
  cluster_name = ambari_cluster.cluster.cluster_name
}

data "ambari_stack_versions" "cluster" {
  cluster_name = ambari_cluster.cluster.cluster_name
}

data "ambari_repository_versions" "cluster" {
  stack_name    = var.stack_name
  stack_version = var.stack_version
}

data "ambari_stacks" "catalog" {}

data "ambari_privileges" "cluster" {
  cluster_name = ambari_cluster.cluster.cluster_name
}

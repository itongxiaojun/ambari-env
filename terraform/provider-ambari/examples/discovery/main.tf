terraform {
  required_providers {
    ambari = {
      source = "itongxiaojun/ambari"
    }
  }
}

provider "ambari" {}

variable "cluster_name" {
  type    = string
  default = "lab"
}

variable "stack_name" {
  type    = string
  default = "BIGTOP"
}

variable "stack_version" {
  type    = string
  default = "3.3.0"
}

data "ambari_cluster" "existing" {
  cluster_name = var.cluster_name
}

data "ambari_stacks" "all" {}

data "ambari_repository_versions" "selected" {
  stack_name    = var.stack_name
  stack_version = var.stack_version
}

data "ambari_stack_versions" "existing" {
  cluster_name = var.cluster_name
}

data "ambari_hosts" "existing" {
  cluster_name = var.cluster_name
}

data "ambari_services" "existing" {
  cluster_name = var.cluster_name
}

output "cluster" {
  value = {
    id      = data.ambari_cluster.existing.cluster_id
    version = data.ambari_cluster.existing.version
  }
}

output "stack_catalog" {
  value = data.ambari_stacks.all.stacks
}

output "repository_versions" {
  value = data.ambari_repository_versions.selected.repository_versions
}

output "stack_versions" {
  value = data.ambari_stack_versions.existing.stack_versions
}

output "host_names" {
  value = [for host in data.ambari_hosts.existing.hosts : host.host_name]
}

output "service_states" {
  value = { for service in data.ambari_services.existing.services : service.service_name => service.state }
}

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
  default = "edge-lab"
}

variable "target_host" {
  type        = string
  description = "FQDN of an agent that is running and not assigned to another cluster."
  default     = "worker4.bigtop.apache.org"
}

resource "ambari_blueprint" "edge" {
  blueprint_name = "${var.cluster_name}-blueprint"
  stack_name     = "BIGTOP"
  stack_version  = "3.3.0"

  host_groups {
    name       = "edge"
    components = ["ZOOKEEPER_SERVER", "ZOOKEEPER_CLIENT"]
  }
}

resource "ambari_cluster_deployment" "edge" {
  cluster_name   = var.cluster_name
  blueprint_name = ambari_blueprint.edge.blueprint_name

  host_groups {
    name  = "edge"
    hosts = [var.target_host]
  }

  timeouts {
    create = "90m"
  }
}

data "ambari_request" "deployment" {
  cluster_name = var.cluster_name
  request_id   = ambari_cluster_deployment.edge.request_id
}

output "request_status" {
  value = data.ambari_request.deployment.status
}

output "provisioning_state" {
  value = ambari_cluster_deployment.edge.provisioning_state
}

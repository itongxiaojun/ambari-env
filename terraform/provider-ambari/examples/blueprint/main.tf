terraform {
  required_providers {
    ambari = {
      source = "itongxiaojun/ambari"
    }
  }
}

provider "ambari" {}

variable "blueprint_name" {
  type    = string
  default = "edge-lab"
}

variable "stack_name" {
  type    = string
  default = "BIGTOP"
}

variable "stack_version" {
  type    = string
  default = "3.3.0"
}

resource "ambari_blueprint" "edge" {
  blueprint_name = var.blueprint_name
  stack_name     = var.stack_name
  stack_version  = var.stack_version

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
      stack_name = var.stack_name
    }
  }
}

output "blueprint_name" {
  value = ambari_blueprint.edge.blueprint_name
}

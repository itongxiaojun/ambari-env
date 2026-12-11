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

variable "principal_name" {
  type        = string
  description = "Existing Ambari user or group name."
  default     = "alice"
}

variable "principal_type" {
  type    = string
  default = "USER"

  validation {
    condition     = contains(["USER", "GROUP"], var.principal_type)
    error_message = "principal_type must be USER or GROUP."
  }
}

variable "permission_name" {
  type    = string
  default = "CLUSTER.USER"

  validation {
    condition = contains([
      "CLUSTER.USER",
      "CLUSTER.ADMINISTRATOR",
      "CLUSTER.OPERATOR",
      "SERVICE.ADMINISTRATOR",
      "SERVICE.OPERATOR",
    ], var.permission_name)
    error_message = "permission_name must be a cluster-scoped Ambari permission."
  }
}

resource "ambari_privilege" "binding" {
  cluster_name    = var.cluster_name
  principal_name  = var.principal_name
  principal_type  = var.principal_type
  permission_name = var.permission_name
}

output "privilege_id" {
  value = ambari_privilege.binding.privilege_id
}

output "permission_label" {
  value = ambari_privilege.binding.permission_label
}

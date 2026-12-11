terraform {
  required_version = ">= 1.4.0"
}

variable "ssh_target" {
  type    = string
  default = "fireflyer@192.168.100.103"

  validation {
    condition     = can(regex("^[a-zA-Z0-9_][a-zA-Z0-9_.-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*$", var.ssh_target))
    error_message = "Use an SSH target in user@hostname form."
  }
}

variable "openldap_enabled" {
  type    = bool
  default = true
}

variable "freeipa_enabled" {
  type    = bool
  default = true
}

variable "openldap_image" {
  type    = string
  default = "osixia/openldap:1.5.0"
}

variable "freeipa_image" {
  type    = string
  default = "quay.io/freeipa/freeipa-server:almalinux-10"
}

variable "external_freeipa_fqdn" {
  type        = string
  default     = ""
  description = "Existing FreeIPA DNS name. When set, validate reachability instead of deploying FreeIPA in Docker."

  validation {
    condition     = var.external_freeipa_fqdn == "" || can(regex("^[a-zA-Z0-9][a-zA-Z0-9.-]*[.][a-zA-Z0-9-]+$", var.external_freeipa_fqdn))
    error_message = "Supply an empty string or a DNS hostname."
  }
}

variable "external_freeipa_realm" {
  type        = string
  default     = ""
  description = "Realm of the external FreeIPA service."
}

locals {
  services = merge(
    var.openldap_enabled ? { openldap = var.openldap_image } : {},
    var.freeipa_enabled ? { freeipa = var.external_freeipa_fqdn == "" ? var.freeipa_image : var.external_freeipa_fqdn } : {},
  )
}

resource "terraform_data" "directory" {
  for_each = local.services

  lifecycle {
    precondition {
      condition     = each.key != "freeipa" || var.external_freeipa_fqdn == "" || length(trimspace(var.external_freeipa_realm)) > 0
      error_message = "Set external_freeipa_realm when using an external FreeIPA server."
    }
  }

  triggers_replace = {
    ssh_target       = var.ssh_target
    endpoint         = each.value
    external_freeipa = each.key == "freeipa" ? var.external_freeipa_fqdn : ""
    wrapper_sha256   = filesha256("${path.module}/deploy.sh")
    installer_sha256 = filesha256("${path.module}/../scripts/ops/security-onboard.sh")
  }

  provisioner "local-exec" {
    working_dir = path.module
    command     = "bash ./deploy.sh"
    environment = {
      SSH_TARGET      = var.ssh_target
      DIRECTORY       = each.key
      DIRECTORY_IMAGE = each.value
      EXTERNAL_IPA    = each.key == "freeipa" ? var.external_freeipa_fqdn : ""
    }
  }
}

output "directory_endpoints" {
  value = merge(
    var.openldap_enabled ? { openldap = "ldaps://ldap.security.lab.test:636" } : {},
    var.freeipa_enabled ? {
      freeipa = var.external_freeipa_fqdn == "" ? "ipa.security.lab.test" : var.external_freeipa_fqdn
      realm   = var.external_freeipa_fqdn == "" ? "SECURITY.LAB.TEST" : var.external_freeipa_realm
    } : {},
  )
  description = "Internal DNS names on the Ambari Docker network."
}

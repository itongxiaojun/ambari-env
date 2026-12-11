output "cluster" {
  value = {
    name               = ambari_cluster.cluster.cluster_name
    id                 = ambari_cluster.cluster.cluster_id
    version            = ambari_cluster.cluster.version
    provisioning_state = ambari_cluster.cluster.provisioning_state
    security_type      = ambari_cluster.cluster.security_type
  }
}

output "hosts" {
  value = [for host in data.ambari_hosts.cluster.hosts : {
    host_name         = host.host_name
    ip                = host.ip
    rack_info         = host.rack_info
    host_state        = host.host_state
    host_status       = host.host_status
    maintenance_state = host.maintenance_state
  }]
}

output "services" {
  value = { for service in data.ambari_services.cluster.services : service.service_name => service.state }
}

output "stack_versions" {
  value = data.ambari_stack_versions.cluster.stack_versions
}

output "repository_versions" {
  value = data.ambari_repository_versions.cluster.repository_versions
}

output "stacks" {
  value = data.ambari_stacks.catalog.stacks
}

output "privileges" {
  value = [for privilege in data.ambari_privileges.cluster.privileges : {
    privilege_id     = privilege.privilege_id
    principal_name   = privilege.principal_name
    principal_type   = privilege.principal_type
    permission_name  = privilege.permission_name
    permission_label = privilege.permission_label
  }]
}

output "network_id" {
  description = "Isolated Network UUID"
  value       = cloudstack_network.modelport.id
}

output "source_nat_ip" {
  description = "Virtual Router public/VPN-reachable Source NAT IP"
  value       = data.cloudstack_ipaddress.source_nat.ip_address
}

output "vip_address" {
  description = "Internal Keepalived VRRP Virtual IP"
  value       = var.vip_address
}

output "edge_app_ips" {
  description = "Private IPs of edge-app-1 and edge-app-2"
  value       = module.edge_app.ips
}

output "data_core_ip" {
  description = "Private IP of data-core-1 (PostgreSQL 16 Primary + Redis 7)"
  value       = module.data_core.ips[0]
}

output "data_core_standby_ip" {
  description = "Private IP of data-core-2 (PostgreSQL 16 Hot Streaming Standby)"
  value       = module.data_core.ips[1]
}

output "data_core_ips" {
  description = "Private IPs of data-core-1 (Primary) and data-core-2 (Standby)"
  value       = module.data_core.ips
}

output "model_ops_ip" {
  description = "Private IP of model-ops (Mock LLMs + Prometheus + Grafana)"
  value       = module.model_ops.ips[0]
}

output "ssh_commands" {
  description = "SSH access commands via VR port-forwarding (requires DKU OpenVPN)"
  value = {
    edge_app_1        = "ssh -p 2201 ubuntu@${data.cloudstack_ipaddress.source_nat.ip_address}"
    edge_app_2        = "ssh -p 2202 ubuntu@${data.cloudstack_ipaddress.source_nat.ip_address}"
    data_core_primary = "ssh -p 2203 ubuntu@${data.cloudstack_ipaddress.source_nat.ip_address}"
    model_ops         = "ssh -p 2204 ubuntu@${data.cloudstack_ipaddress.source_nat.ip_address}"
    data_core_standby = "ssh -p 2205 ubuntu@${data.cloudstack_ipaddress.source_nat.ip_address}"
  }
}

output "service_urls" {
  description = "Entry URLs through VR (requires DKU OpenVPN)"
  value = {
    gateway_https = "https://${data.cloudstack_ipaddress.source_nat.ip_address}"
    grafana_ax    = "http://${data.cloudstack_ipaddress.source_nat.ip_address}:3000"
  }
}

output "ansible_inventory" {
  description = "Generated Ansible-compatible host inventory (5-VM HA topology)"
  value       = <<-EOT
    [edge_app]
    edge-app-1 ansible_host=${data.cloudstack_ipaddress.source_nat.ip_address} ansible_port=2201 private_ip=${module.edge_app.ips[0]}
    edge-app-2 ansible_host=${data.cloudstack_ipaddress.source_nat.ip_address} ansible_port=2202 private_ip=${module.edge_app.ips[1]}

    [data_core]
    data-core-1 ansible_host=${data.cloudstack_ipaddress.source_nat.ip_address} ansible_port=2203 private_ip=${module.data_core.ips[0]} role=primary
    data-core-2 ansible_host=${data.cloudstack_ipaddress.source_nat.ip_address} ansible_port=2205 private_ip=${module.data_core.ips[1]} role=standby

    [model_ops]
    model-ops-1 ansible_host=${data.cloudstack_ipaddress.source_nat.ip_address} ansible_port=2204 private_ip=${module.model_ops.ips[0]}

    [all:vars]
    ansible_user=ubuntu
  EOT
}

# ModelPort Lite 5-VM 3-Tier HA Solid Cloud Topology (OPA R4 cap <= 5 VMs)
#   Default Quota Profile (8 vCPU / 16 GiB): edge=medium(2C/4G)x2 + data=small(1C/2G)x2 + ops=medium(2C/4G)x1
#   Upgraded Quota Profile (10 vCPU / 20 GiB): -var="data_offering=medium" -> ALL 5 VMs Medium(2C/4G)
#   - edge_app  x2 (192.168.10.10, .11): Nginx TLS + FastAPI Gateway + Keepalived VIP (.100)
#   - data_core x2 (192.168.10.20, .21): PostgreSQL 16 Primary (+ Redis 7) -> Hot Streaming Standby
#   - model_ops x1 (192.168.10.30):      Mock LLMs + Prometheus + Grafana AX Portal + k6

locals {
  offerings = {
    small  = data.cloudstack_service_offering.small.id
    medium = data.cloudstack_service_offering.medium.id
  }

  common_cloudinit = {
    vip_address         = var.vip_address
    subnet_cidr         = var.network_cidr
    vpn_cidr            = var.ssh_allowed_cidr
    vpn_nat_cidr        = var.vpn_nat_cidr
    edge1_ip            = var.edge_app_ips[0]
    edge2_ip            = var.edge_app_ips[1]
    data1_ip            = var.data_core_ips[0]
    data2_ip            = var.data_core_ips[1]
    ops_ip              = var.model_ops_ip
    vm_password         = var.vm_password
    ssh_authorized_keys = var.ssh_authorized_keys
  }

  edge_user_data = [
    for idx, ip in var.edge_app_ips : templatefile("${path.module}/templates/cloud-init.tftpl", merge(local.common_cloudinit, {
      role           = "edge-app"
      node_name      = "edge-app-${idx + 1}"
      self_ip        = ip
      extra_packages = ["keepalived", "openssl"]
    }))
  ]

  data_user_data = [
    for idx, ip in var.data_core_ips : templatefile("${path.module}/templates/cloud-init.tftpl", merge(local.common_cloudinit, {
      role           = "data-core"
      node_name      = "data-core-${idx + 1}"
      self_ip        = ip
      extra_packages = ["postgresql-client"]
    }))
  ]

  ops_user_data = [
    templatefile("${path.module}/templates/cloud-init.tftpl", merge(local.common_cloudinit, {
      role           = "model-ops"
      node_name      = "model-ops-1"
      self_ip        = var.model_ops_ip
      extra_packages = ["python3-pip"]
    }))
  ]
}

module "edge_app" {
  source = "./modules/vm"

  role_name        = "edge-app"
  name_prefix      = var.name_prefix
  offering_id      = local.offerings[var.edge_offering]
  network_id       = cloudstack_network.modelport.id
  ip_addresses     = var.edge_app_ips
  template_id      = data.cloudstack_template.ubuntu.id
  zone_name        = data.cloudstack_zone.dku.name
  root_disk_size   = var.root_disk_size
  ssh_keypair_name = var.ssh_keypair_name
  user_data_list   = local.edge_user_data
}

module "data_core" {
  source = "./modules/vm"

  role_name        = "data-core"
  name_prefix      = var.name_prefix
  offering_id      = local.offerings[var.data_offering]
  network_id       = cloudstack_network.modelport.id
  ip_addresses     = var.data_core_ips
  template_id      = data.cloudstack_template.ubuntu.id
  zone_name        = data.cloudstack_zone.dku.name
  root_disk_size   = var.root_disk_size
  ssh_keypair_name = var.ssh_keypair_name
  user_data_list   = local.data_user_data
}

module "model_ops" {
  source = "./modules/vm"

  role_name        = "model-ops"
  name_prefix      = var.name_prefix
  offering_id      = local.offerings[var.ops_offering]
  network_id       = cloudstack_network.modelport.id
  ip_addresses     = [var.model_ops_ip]
  template_id      = data.cloudstack_template.ubuntu.id
  zone_name        = data.cloudstack_zone.dku.name
  root_disk_size   = var.root_disk_size
  ssh_keypair_name = var.ssh_keypair_name
  user_data_list   = local.ops_user_data
}

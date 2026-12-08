# ModelPort Lite 4-VM 3-Tier Solid Cloud Topology (Total: 5 vCPU / 10 GiB <= 6 vCPU / 12 GiB quota)
#   - edge_app  x2 (Small:  1 vCPU / 2 GiB each) -> 2 vCPU / 4 GiB
#   - data_core x1 (Small:  1 vCPU / 2 GiB)      -> 1 vCPU / 2 GiB
#   - model_ops x1 (Medium: 2 vCPU / 4 GiB)      -> 2 vCPU / 4 GiB

locals {
  common_cloudinit = {
    vip_address         = var.vip_address
    subnet_cidr         = var.network_cidr
    vpn_cidr            = var.ssh_allowed_cidr
    vpn_nat_cidr        = var.vpn_nat_cidr
    edge1_ip            = var.edge_app_ips[0]
    edge2_ip            = var.edge_app_ips[1]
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
    templatefile("${path.module}/templates/cloud-init.tftpl", merge(local.common_cloudinit, {
      role           = "data-core"
      node_name      = "data-core-1"
      self_ip        = var.data_core_ip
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
  offering_id      = data.cloudstack_service_offering.small.id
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
  offering_id      = data.cloudstack_service_offering.small.id
  network_id       = cloudstack_network.modelport.id
  ip_addresses     = [var.data_core_ip]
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
  offering_id      = data.cloudstack_service_offering.medium.id
  network_id       = cloudstack_network.modelport.id
  ip_addresses     = [var.model_ops_ip]
  template_id      = data.cloudstack_template.ubuntu.id
  zone_name        = data.cloudstack_zone.dku.name
  root_disk_size   = var.root_disk_size
  ssh_keypair_name = var.ssh_keypair_name
  user_data_list   = local.ops_user_data
}

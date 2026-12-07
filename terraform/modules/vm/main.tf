terraform {
  required_version = ">= 1.5.0"

  required_providers {
    cloudstack = {
      source  = "cloudstack/cloudstack"
      version = "~> 0.5.0"
    }
  }
}

resource "cloudstack_instance" "this" {
  count = length(var.ip_addresses)

  name             = "${var.role_name}-${count.index + 1}-${var.name_prefix}"
  display_name     = "${var.role_name}-${count.index + 1}-${var.name_prefix}"
  service_offering = var.offering_id
  network_id       = var.network_id
  ip_address       = var.ip_addresses[count.index]
  template         = var.template_id
  zone             = var.zone_name
  root_disk_size   = var.root_disk_size
  keypair          = var.ssh_keypair_name != "" ? var.ssh_keypair_name : null
  expunge          = true
  user_data        = var.user_data_list[count.index]
}

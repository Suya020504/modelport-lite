# ModelPort Lite Isolated Network (Pretest-verified VRRP multicast & VR firewall on DKU Solid Cloud)
# Static internal IPs keep Nginx upstream, Keepalived VIP, Prometheus targets, and UFW rules
# 100% deterministic across `terraform destroy -> apply`.

resource "cloudstack_network" "modelport" {
  name             = "${var.name_prefix}-net"
  display_text     = "ModelPort Lite Isolated 3-Tier Network"
  cidr             = var.network_cidr
  network_offering = var.network_offering
  zone             = data.cloudstack_zone.dku.name
}

# CloudStack provider 0.5.0 workaround: source_nat_ip_id is null on cloudstack_network,
# so resolve the VR Source NAT IP via data source after network implements via first VM.
data "cloudstack_ipaddress" "source_nat" {
  filter {
    name  = "zone_name"
    value = var.zone_name
  }

  filter {
    name  = "is_source_nat"
    value = "true"
  }

  dynamic "filter" {
    for_each = var.source_nat_ip_filter != "" ? [var.source_nat_ip_filter] : []
    content {
      name  = "ip_address"
      value = filter.value
    }
  }

  depends_on = [
    module.edge_app,
    module.data_core,
    module.model_ops,
  ]
}

# North-South Ingress Firewall (least privilege: VPN + VPN-NAT CIDRs only, zero DB/Redis exposure)
resource "cloudstack_firewall" "ingress_admin_ssh" {
  ip_address_id = data.cloudstack_ipaddress.source_nat.id

  rule {
    cidr_list = distinct([var.ssh_allowed_cidr, var.vpn_nat_cidr])
    protocol  = "tcp"
    ports     = ["2201-2205"]
  }
}

resource "cloudstack_firewall" "ingress_https_portal" {
  ip_address_id = data.cloudstack_ipaddress.source_nat.id

  rule {
    cidr_list = distinct([var.https_allowed_cidr, var.vpn_nat_cidr])
    protocol  = "tcp"
    ports     = ["443", "8443", "3000"]
  }
}

# Port Forwarding: ONLY HTTPS gateway (edge-app-1/2), Grafana (model-ops), and mapped SSH ports.
# PostgreSQL(5432) and Redis(6379) on data-core are NEVER forwarded (enforced by OPA policy).
resource "cloudstack_port_forward" "ssh_admin" {
  ip_address_id = data.cloudstack_ipaddress.source_nat.id

  forward {
    protocol           = "tcp"
    private_port       = 22
    public_port        = 2201
    virtual_machine_id = module.edge_app.ids[0]
  }

  forward {
    protocol           = "tcp"
    private_port       = 22
    public_port        = 2202
    virtual_machine_id = module.edge_app.ids[1]
  }

  forward {
    protocol           = "tcp"
    private_port       = 22
    public_port        = 2203
    virtual_machine_id = module.data_core.ids[0]
  }

  forward {
    protocol           = "tcp"
    private_port       = 22
    public_port        = 2204
    virtual_machine_id = module.model_ops.ids[0]
  }

  forward {
    protocol           = "tcp"
    private_port       = 22
    public_port        = 2205
    virtual_machine_id = module.data_core.ids[1]
  }
}

resource "cloudstack_port_forward" "service_entry" {
  ip_address_id = data.cloudstack_ipaddress.source_nat.id

  forward {
    protocol           = "tcp"
    private_port       = 443
    public_port        = 443
    virtual_machine_id = module.edge_app.ids[0]
  }

  forward {
    protocol           = "tcp"
    private_port       = 443
    public_port        = 8443
    virtual_machine_id = module.edge_app.ids[1]
  }

  forward {
    protocol           = "tcp"
    private_port       = 3000
    public_port        = 3000
    virtual_machine_id = module.model_ops.ids[0]
  }
}

# Egress Firewall (S4 Security Baseline: ONLY apt/Docker HTTPS 80/443, DNS 53, ICMP allowed)
# Note: CloudStack egress firewall cidr_list specifies the SOURCE guest subnet CIDR
# and requires the Virtual Router to be implemented (after VM deployment).
resource "cloudstack_egress_firewall" "egress_restricted" {
  network_id = cloudstack_network.modelport.id

  rule {
    cidr_list = [var.network_cidr]
    protocol  = "tcp"
    ports     = ["80", "443"]
  }

  rule {
    cidr_list = [var.network_cidr]
    protocol  = "udp"
    ports     = ["53"]
  }

  rule {
    cidr_list = [var.network_cidr]
    protocol  = "icmp"
    icmp_type = -1
    icmp_code = -1
  }

  depends_on = [
    module.edge_app,
    module.data_core,
    module.model_ops,
  ]
}

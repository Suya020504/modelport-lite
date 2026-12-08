package main

# Policy as Code (OPA / Conftest) — Whitelist-Hardened for ModelPort Lite Solid Cloud IaC
# Run:
#   terraform plan -out=tf.plan && terraform show -json tf.plan > tfplan.json
#   conftest test tfplan.json -p policy/

# Rule 1 (Strict Whitelist): NO ingress firewall rule may open any port to 0.0.0.0/0
# (Prevents SSH 22/2201-2204, port-range 1-65535 bypasses, and public Grafana 3000 exposure.)
deny[msg] {
  rc := input.resource_changes[_]
  rc.type == "cloudstack_firewall"
  rule := rc.change.after.rule[_]
  cidr := rule.cidr_list[_]
  cidr == "0.0.0.0/0"
  msg := sprintf("POLICY VIOLATION [R1]: Firewall %s exposes ingress to 0.0.0.0/0 (ports: %v). Restrict to VPN CIDRs.", [rc.address, rule.ports])
}

# Rule 2 (Strict Whitelist): External port-forwarding is restricted ONLY to approved edge/admin ports
# Automatically blocks private data/internal ports (5432, 6379, 8000, 8001, 8002, 9090, 9100).
allowed_private_port := {22, 443, 8443, 3000}

deny[msg] {
  rc := input.resource_changes[_]
  rc.type == "cloudstack_port_forward"
  fwd := rc.change.after.forward[_]
  not allowed_private_port[fwd.private_port]
  msg := sprintf("POLICY VIOLATION [R2]: Port forward %s exposes unapproved private port %d (allowed: 22, 443, 8443, 3000).", [rc.address, fwd.private_port])
}

# Rule 3: Every CloudStack VM must set expunge = true (prevent quota leak on destroy->apply) and root_disk_size <= 40 GB
deny[msg] {
  rc := input.resource_changes[_]
  rc.type == "cloudstack_instance"
  rc.change.after.expunge != true
  msg := sprintf("POLICY VIOLATION [R3a]: Instance %s must set expunge = true to release Solid Cloud quota cleanly.", [rc.address])
}

deny[msg] {
  rc := input.resource_changes[_]
  rc.type == "cloudstack_instance"
  rc.change.after.root_disk_size > 40
  msg := sprintf("POLICY VIOLATION [R3b]: Instance %s root_disk_size (%d GB) exceeds 40 GB cap.", [rc.address, rc.change.after.root_disk_size])
}

# Rule 4: Total CloudStack VM count must not exceed student quota safety cap (max 5 VMs)
deny[msg] {
  instances := [rc | rc := input.resource_changes[_]; rc.type == "cloudstack_instance"; rc.change.actions[_] != "delete"]
  count(instances) > 5
  msg := sprintf("POLICY VIOLATION [R4]: Planned VM count (%d) exceeds safety cap of 5 VMs.", [count(instances)])
}

# Rule 5 (Strict Whitelist): Egress firewall forbids protocol 'all' AND restricts TCP/UDP ports
# to approved outbound destinations (80, 443, 53) — blocks TCP 25 SMTP / 1-65535 exfiltration bypasses.
allowed_egress_tcp := {"80", "443", "53"}
allowed_egress_udp := {"53"}

deny[msg] {
  rc := input.resource_changes[_]
  rc.type == "cloudstack_egress_firewall"
  rule := rc.change.after.rule[_]
  lower(rule.protocol) == "all"
  msg := sprintf("POLICY VIOLATION [R5a]: Egress firewall %s allows protocol 'all'. Restrict to explicit ports (80, 443, 53).", [rc.address])
}

deny[msg] {
  rc := input.resource_changes[_]
  rc.type == "cloudstack_egress_firewall"
  rule := rc.change.after.rule[_]
  lower(rule.protocol) == "tcp"
  port := rule.ports[_]
  not allowed_egress_tcp[port]
  msg := sprintf("POLICY VIOLATION [R5b]: Egress firewall %s allows unapproved TCP port '%s' (allowed: 80, 443, 53).", [rc.address, port])
}

deny[msg] {
  rc := input.resource_changes[_]
  rc.type == "cloudstack_egress_firewall"
  rule := rc.change.after.rule[_]
  lower(rule.protocol) == "udp"
  port := rule.ports[_]
  not allowed_egress_udp[port]
  msg := sprintf("POLICY VIOLATION [R5c]: Egress firewall %s allows unapproved UDP port '%s' (allowed: 53).", [rc.address, port])
}

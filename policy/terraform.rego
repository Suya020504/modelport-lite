package main

# Policy as Code (OPA / Conftest) for ModelPort Lite Solid Cloud Terraform Plan
# Run:
#   terraform plan -out=tf.plan && terraform show -json tf.plan > tfplan.json
#   conftest test tfplan.json -p policy/

# Rule 1: SSH ports (22 or 2201-2204) must NEVER be open to 0.0.0.0/0
deny[msg] {
  rc := input.resource_changes[_]
  rc.type == "cloudstack_firewall"
  rule := rc.change.after.rule[_]
  cidr := rule.cidr_list[_]
  cidr == "0.0.0.0/0"
  port := rule.ports[_]
  is_ssh_port(port)
  msg := sprintf("POLICY VIOLATION [R1]: Firewall %s exposes SSH port '%s' to 0.0.0.0/0. Restrict to VPN CIDR (10.8.0.0/24).", [rc.address, port])
}

is_ssh_port(p) {
  p == "22"
}

is_ssh_port(p) {
  startswith(p, "220")
}

# Rule 2: Private data tier ports (PostgreSQL 5432, Redis 6379) must NEVER be port-forwarded externally
deny[msg] {
  rc := input.resource_changes[_]
  rc.type == "cloudstack_port_forward"
  fwd := rc.change.after.forward[_]
  forbidden_data_port(fwd.private_port)
  msg := sprintf("POLICY VIOLATION [R2]: Port forward %s exposes private data port %d publicly.", [rc.address, fwd.private_port])
}

forbidden_data_port(5432)
forbidden_data_port(6379)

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

# Rule 5: Egress firewall must NOT allow unrestricted 'all' protocol outbound (S4 data exfiltration defense)
deny[msg] {
  rc := input.resource_changes[_]
  rc.type == "cloudstack_egress_firewall"
  rule := rc.change.after.rule[_]
  lower(rule.protocol) == "all"
  msg := sprintf("POLICY VIOLATION [R5]: Egress firewall %s allows protocol 'all'. Restrict to explicit ports (80, 443, 53).", [rc.address])
}

# Offline lifecycle check only. The mock never provisions cloud resources.
mock_provider "cloudstack" {}

variables {
  api_url     = "https://example.invalid/client/api"
  api_key     = "mock"
  secret_key  = "mock"
  name_prefix = "demo"
  vm_password = "mock"
}

run "five_vm_apply" {
  command = apply

  assert {
    condition = (
      length(module.edge_app.names) == 2 &&
      length(module.data_core.names) == 2 &&
      length(module.model_ops.names) == 1
    )
    error_message = "Expected two gateways, two database nodes and one monitoring node."
  }

  assert {
    condition = (
      var.edge_offering == "medium" && var.ops_offering == "medium" &&
      var.data_offering == "small" && var.root_disk_size == 20
    )
    error_message = "Expected three Medium and two Small instances with 20 GB each."
  }

  assert {
    condition = length(distinct(concat(
      module.edge_app.ips, module.data_core.ips, module.model_ops.ips, [var.vip_address]
    ))) == 6
    error_message = "Each of the five machines and the virtual IP must use a distinct address."
  }

  assert {
    condition = (
      length(distinct(concat(module.edge_app.ids, module.data_core.ids, module.model_ops.ids))) == 5 &&
      length(cloudstack_port_forward.ssh_admin.forward) == 5 &&
      length(cloudstack_port_forward.service_entry.forward) == 3
    )
    error_message = "Expected five distinct mocked instances and eight port mappings."
  }
}

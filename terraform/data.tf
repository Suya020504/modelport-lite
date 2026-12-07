data "cloudstack_zone" "dku" {
  filter {
    name  = "name"
    value = var.zone_name
  }
}

data "cloudstack_template" "ubuntu" {
  template_filter = "featured"

  filter {
    name  = "name"
    value = var.template_name_regex
  }
}

data "cloudstack_service_offering" "small" {
  filter {
    name  = "name"
    value = "^Small$"
  }
}

data "cloudstack_service_offering" "medium" {
  filter {
    name  = "name"
    value = "^Medium$"
  }
}

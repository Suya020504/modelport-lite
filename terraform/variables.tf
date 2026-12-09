variable "api_url" {
  description = "Solid Cloud (Apache CloudStack) API endpoint"
  type        = string
  default     = "https://dku.kloud.zone/client/api"
}

variable "api_key" {
  description = "Solid Cloud API Key (provide via terraform.tfvars or TF_VAR_api_key, never commit)"
  type        = string
  sensitive   = true
}

variable "secret_key" {
  description = "Solid Cloud Secret Key (provide via terraform.tfvars or TF_VAR_secret_key, never commit)"
  type        = string
  sensitive   = true
}

variable "name_prefix" {
  description = "Student ID or short project prefix used in resource names (e.g. mp-32220000)"
  type        = string
}

variable "zone_name" {
  description = "Solid Cloud Zone name"
  type        = string
  default     = "DKU"
}

variable "template_name_regex" {
  description = "Anchored regex for Ubuntu 24.04 featured template"
  type        = string
  default     = "^Ubuntu_24.04$"
}

variable "network_cidr" {
  description = "Isolated Network CIDR for ModelPort Lite 3-tier subnet"
  type        = string
  default     = "192.168.10.0/24"
}

variable "network_offering" {
  description = "Solid Cloud Isolated Network Offering"
  type        = string
  default     = "DefaultIsolatedNetworkOfferingWithSourceNatService"
}

variable "edge_app_ips" {
  description = "Static private IPs for edge-app-1 (MASTER) and edge-app-2 (BACKUP)"
  type        = list(string)
  default     = ["192.168.10.10", "192.168.10.11"]
}

variable "vip_address" {
  description = "Keepalived VRRP Virtual IP shared by edge-app-1 and edge-app-2"
  type        = string
  default     = "192.168.10.100"
}

variable "data_core_ips" {
  description = "Static private IPs for data-core-1 (PostgreSQL 16 Primary + Redis) and data-core-2 (PG16 Hot Streaming Standby)"
  type        = list(string)
  default     = ["192.168.10.20", "192.168.10.21"]
}

variable "model_ops_ip" {
  description = "Static private IP for model-ops VM (Mock LLMs + Prometheus + Grafana + k6)"
  type        = string
  default     = "192.168.10.30"
}

variable "edge_offering" {
  description = "Solid Cloud service offering for edge-app VMs (small: 1C/2G, medium: 2C/4G)"
  type        = string
  default     = "medium"

  validation {
    condition     = contains(["small", "medium"], var.edge_offering)
    error_message = "edge_offering must be 'small' or 'medium'."
  }
}

variable "data_offering" {
  description = "Solid Cloud service offering for data-core VMs (small fits default 8C/16G quota; set medium with upgraded quota for 10C/20G)"
  type        = string
  default     = "small"

  validation {
    condition     = contains(["small", "medium"], var.data_offering)
    error_message = "data_offering must be 'small' or 'medium'."
  }
}

variable "ops_offering" {
  description = "Solid Cloud service offering for model-ops VM (small: 1C/2G, medium: 2C/4G)"
  type        = string
  default     = "medium"

  validation {
    condition     = contains(["small", "medium"], var.ops_offering)
    error_message = "ops_offering must be 'small' or 'medium'."
  }
}

variable "root_disk_size" {
  description = "Root disk size in GB (must stay <= 40 GB per OPA policy)"
  type        = number
  default     = 20
}

variable "ssh_allowed_cidr" {
  description = "Primary DKU OpenVPN client CIDR (10.8.0.0/24; NEVER 0.0.0.0/0)"
  type        = string
  default     = "10.8.0.0/24"
}

variable "vpn_nat_cidr" {
  description = "DKU Solid Cloud VPN gateway SNAT subnet (10.0.0.0/24 per W01 lab firewall capture)"
  type        = string
  default     = "10.0.0.0/24"
}

variable "https_allowed_cidr" {
  description = "Allowed source CIDR for HTTPS gateway ingress (default VPN subnet for lab safety)"
  type        = string
  default     = "10.8.0.0/24"
}

variable "ssh_keypair_name" {
  description = "Optional CloudStack registered SSH keypair name"
  type        = string
  default     = ""
}

variable "ssh_authorized_keys" {
  description = "SSH public keys injected via cloud-init into ubuntu account (enables passwordless SSH hardening)"
  type        = list(string)
  default     = []
}

variable "vm_password" {
  description = "Fallback ubuntu console password (disabled for SSH when ssh_authorized_keys is non-empty)"
  type        = string
  sensitive   = true
  default     = "change-me-in-tfvars"
}

variable "source_nat_ip_filter" {
  description = "Optional exact Source NAT IP if account has multiple public IPs"
  type        = string
  default     = ""
}

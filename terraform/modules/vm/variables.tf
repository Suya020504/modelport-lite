variable "role_name" {
  type = string
}

variable "name_prefix" {
  type = string
}

variable "offering_id" {
  type = string
}

variable "network_id" {
  type = string
}

variable "ip_addresses" {
  type = list(string)
}

variable "template_id" {
  type = string
}

variable "zone_name" {
  type = string
}

variable "root_disk_size" {
  type    = number
  default = 20
}

variable "ssh_keypair_name" {
  type    = string
  default = ""
}

variable "user_data_list" {
  type = list(string)
}

variable "project" { type = string }
variable "environment" { type = string }
variable "resource_group_name" { type = string }
variable "location" { type = string }

variable "audit_retention_days" {
  type    = number
  default = 30
}

variable "lock_immutability" {
  type    = bool
  default = false
  description = "Set to true in prod to lock the immutability policy"
}

variable "public_network_access_enabled" {
  type    = bool
  default = true
}

variable "tags" {
  type    = map(string)
  default = {}
}

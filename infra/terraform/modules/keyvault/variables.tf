variable "project" { type = string }
variable "environment" { type = string }
variable "resource_group_name" { type = string }
variable "location" { type = string }

variable "purge_protection_enabled" {
  type    = bool
  default = false
}

variable "public_network_access_enabled" {
  type    = bool
  default = true
}

variable "network_default_action" {
  type    = string
  default = "Allow"
}

variable "ip_rules" {
  type    = list(string)
  default = []
}

variable "secrets_user_principal_ids" {
  description = "Principal IDs (User-Assigned MIs) granted Key Vault Secrets User"
  type        = list(string)
  default     = []
}

variable "grant_current_user_admin" {
  type    = bool
  default = true
}

variable "tags" {
  type    = map(string)
  default = {}
}

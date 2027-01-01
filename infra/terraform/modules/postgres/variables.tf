variable "project" { type = string }
variable "environment" { type = string }
variable "resource_group_name" { type = string }
variable "location" { type = string }
variable "tenant_id" { type = string }

variable "postgres_version" {
  type    = string
  default = "15"
}

variable "sku_name" {
  type        = string
  description = "Flexible server SKU (e.g. B_Standard_B1ms, GP_Standard_D2s_v3)"
}

variable "storage_mb" {
  type    = number
  default = 32768
}

variable "storage_tier" {
  type    = string
  default = "P10"
}

variable "backup_retention_days" {
  type    = number
  default = 7
}

variable "geo_redundant_backup" {
  type    = bool
  default = false
}

variable "high_availability_enabled" {
  type    = bool
  default = false
}

variable "primary_zone" {
  type    = string
  default = "1"
}

variable "standby_zone" {
  type    = string
  default = "2"
}

variable "delegated_subnet_id" {
  type    = string
  default = null
}

variable "private_dns_zone_id" {
  type    = string
  default = null
}

variable "admin_login" {
  type    = string
  default = "pgadmin"
}

variable "admin_password" {
  type      = string
  sensitive = true
}

variable "database_name" {
  type    = string
  default = "surveillance"
}

variable "tags" {
  type    = map(string)
  default = {}
}

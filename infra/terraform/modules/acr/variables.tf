variable "project" { type = string }
variable "environment" { type = string }
variable "resource_group_name" { type = string }
variable "location" { type = string }

variable "sku" {
  type    = string
  default = "Premium"
  validation {
    condition     = contains(["Basic", "Standard", "Premium"], var.sku)
    error_message = "ACR sku must be Basic, Standard, or Premium."
  }
}

variable "retention_days" {
  type    = number
  default = 30
}

variable "zone_redundant" {
  type    = bool
  default = false
}

variable "public_network_access_enabled" {
  type    = bool
  default = true
}

variable "georeplication_locations" {
  type    = list(string)
  default = []
}

variable "aks_kubelet_identity_object_ids" {
  type    = list(string)
  default = []
}

variable "tags" {
  type    = map(string)
  default = {}
}

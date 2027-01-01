variable "project" { type = string }
variable "environment" { type = string }
variable "resource_group_name" { type = string }
variable "location" { type = string }
variable "tenant_id" { type = string }

variable "kubernetes_version" {
  type    = string
  default = "1.29"
}

variable "aks_nodes_subnet_id" { type = string }

variable "system_vm_size" {
  type    = string
  default = "Standard_D4s_v5"
}

variable "system_node_count" {
  type    = number
  default = 3
}

variable "user_vm_size" {
  type    = string
  default = "Standard_D8s_v5"
}

variable "user_min_count" {
  type    = number
  default = 2
}

variable "user_max_count" {
  type    = number
  default = 6
}

variable "availability_zones" {
  type    = list(string)
  default = ["1", "2", "3"]
}

variable "pod_cidr" {
  type    = string
  default = "10.244.0.0/16"
}

variable "service_cidr" {
  type    = string
  default = "10.0.0.0/16"
}

variable "dns_service_ip" {
  type    = string
  default = "10.0.0.10"
}

variable "private_cluster" {
  type    = bool
  default = false
}

variable "api_server_authorized_ip_ranges" {
  type    = list(string)
  default = []
}

variable "admin_group_object_ids" {
  type        = list(string)
  description = "AAD group object IDs granted cluster-admin"
  default     = []
}

variable "log_retention_days" {
  type    = number
  default = 30
}

variable "tags" {
  type    = map(string)
  default = {}
}

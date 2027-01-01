variable "project" {
  type    = string
  default = "capmkts"
}

variable "environment" {
  type    = string
  default = "dev"
}

variable "location" {
  type    = string
  default = "westeurope"
}

variable "subscription_id" {
  type        = string
  description = "Azure subscription to deploy into"
}

variable "kubernetes_version" {
  type    = string
  default = "1.29"
}

variable "vnet_cidr" {
  type    = string
  default = "10.10.0.0/16"
}

variable "aks_nodes_subnet_cidr" {
  type    = string
  default = "10.10.1.0/24"
}

variable "pe_subnet_cidr" {
  type    = string
  default = "10.10.2.0/24"
}

variable "aks_admin_group_object_ids" {
  type    = list(string)
  default = []
}

variable "pg_admin_password" {
  type      = string
  sensitive = true
}

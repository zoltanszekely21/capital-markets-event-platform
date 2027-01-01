variable "project" {
  type        = string
  description = "Project name slug"
}

variable "environment" {
  type        = string
  description = "Environment name (dev/uat/prod)"
}

variable "location" {
  type        = string
  description = "Azure region"
  default     = "westeurope"
}

variable "vnet_cidr" {
  type        = string
  description = "VNet CIDR"
}

variable "aks_nodes_subnet_cidr" {
  type        = string
  description = "Subnet CIDR for AKS node pools"
}

variable "pe_subnet_cidr" {
  type        = string
  description = "Subnet CIDR for private endpoints"
}

variable "tags" {
  type        = map(string)
  description = "Common tags"
  default     = {}
}

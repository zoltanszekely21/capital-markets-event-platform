variable "project" {
  description = "Project name slug (lowercase, no dashes; max 14 chars to fit Azure naming)"
  type        = string
  default     = "capmkts"
}

variable "location" {
  description = "Azure region"
  type        = string
  default     = "westeurope"
}

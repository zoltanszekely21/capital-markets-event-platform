output "resource_group_name" {
  description = "Resource group holding the tfstate storage account"
  value       = azurerm_resource_group.tfstate.name
}

output "storage_account_name" {
  description = "Storage account name to put in backend.tf"
  value       = azurerm_storage_account.tfstate.name
}

output "container_name" {
  description = "Container name to put in backend.tf"
  value       = azurerm_storage_container.tfstate.name
}

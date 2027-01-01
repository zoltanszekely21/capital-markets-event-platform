output "audit_storage_account_id" {
  value = azurerm_storage_account.audit.id
}

output "audit_storage_account_name" {
  value = azurerm_storage_account.audit.name
}

output "audit_container_name" {
  value = azurerm_storage_container.audit.name
}

# Immutable storage for audit / compliance logs.
# Container has a legal hold-style immutability policy.

resource "random_string" "suffix" {
  length  = 6
  upper   = false
  special = false
}

resource "azurerm_storage_account" "audit" {
  name                     = "${replace(var.project, "-", "")}${var.environment}audit${random_string.suffix.result}"
  resource_group_name      = var.resource_group_name
  location                 = var.location
  account_tier             = "Standard"
  account_replication_type = "GRS"
  min_tls_version          = "TLS1_2"

  blob_properties {
    versioning_enabled = true
    delete_retention_policy {
      days = var.audit_retention_days
    }
    container_delete_retention_policy {
      days = var.audit_retention_days
    }
  }

  shared_access_key_enabled = false
  public_network_access_enabled = var.public_network_access_enabled

  tags = var.tags
}

resource "azurerm_storage_container" "audit" {
  name                  = "audit-logs"
  storage_account_id    = azurerm_storage_account.audit.id
  container_access_type = "private"
}

resource "azurerm_storage_container_immutability_policy" "audit" {
  storage_container_resource_manager_id = azurerm_storage_container.audit.resource_manager_id
  immutability_period_in_days           = var.audit_retention_days
  protected_append_writes_all_enabled   = true
  locked                                = var.lock_immutability
}

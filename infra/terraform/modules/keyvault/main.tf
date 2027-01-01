data "azurerm_client_config" "current" {}

resource "azurerm_key_vault" "this" {
  name                = substr("${var.project}-${var.environment}-kv", 0, 24)
  resource_group_name = var.resource_group_name
  location            = var.location
  tenant_id           = data.azurerm_client_config.current.tenant_id
  sku_name            = "standard"

  # Modern model: AAD RBAC, not access policies.
  rbac_authorization_enabled = true

  soft_delete_retention_days  = 30
  purge_protection_enabled    = var.purge_protection_enabled
  enabled_for_disk_encryption = false
  enabled_for_deployment      = false

  public_network_access_enabled = var.public_network_access_enabled

  network_acls {
    bypass         = "AzureServices"
    default_action = var.network_default_action
    ip_rules       = var.ip_rules
  }

  tags = var.tags
}

# Grant the AKS Workload Identity service accounts permission to read secrets.
# Caller passes principal IDs (one per service identity).
resource "azurerm_role_assignment" "secrets_user" {
  count                = length(var.secrets_user_principal_ids)
  scope                = azurerm_key_vault.this.id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = var.secrets_user_principal_ids[count.index]
}

# The principal running terraform also needs Officer role to seed secrets.
resource "azurerm_role_assignment" "current_user_admin" {
  count                = var.grant_current_user_admin ? 1 : 0
  scope                = azurerm_key_vault.this.id
  role_definition_name = "Key Vault Administrator"
  principal_id         = data.azurerm_client_config.current.object_id
}

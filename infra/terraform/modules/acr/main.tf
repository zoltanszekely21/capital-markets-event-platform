resource "azurerm_container_registry" "this" {
  name                = "${replace(var.project, "-", "")}${var.environment}acr"
  resource_group_name = var.resource_group_name
  location            = var.location
  sku                 = var.sku
  admin_enabled       = false  # AAD-only access

  # Content trust + scan-on-push (Defender for Containers) are tied to Premium.
  trust_policy_enabled  = var.sku == "Premium"
  retention_policy_in_days = var.retention_days
  zone_redundancy_enabled  = var.zone_redundant
  public_network_access_enabled = var.public_network_access_enabled

  identity {
    type = "SystemAssigned"
  }

  dynamic "georeplications" {
    for_each = var.georeplication_locations
    content {
      location                = georeplications.value
      zone_redundancy_enabled = true
      tags                    = var.tags
    }
  }

  tags = var.tags
}

# Grant AKS kubelet identity AcrPull on this registry.
resource "azurerm_role_assignment" "aks_acr_pull" {
  count                = length(var.aks_kubelet_identity_object_ids)
  scope                = azurerm_container_registry.this.id
  role_definition_name = "AcrPull"
  principal_id         = var.aks_kubelet_identity_object_ids[count.index]
}

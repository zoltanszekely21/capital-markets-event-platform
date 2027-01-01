provider "azurerm" {
  features {
    key_vault {
      purge_soft_delete_on_destroy    = true
      recover_soft_deleted_key_vaults = true
    }
    resource_group {
      prevent_deletion_if_contains_resources = false
    }
  }
  subscription_id = var.subscription_id
}

data "azurerm_client_config" "current" {}

locals {
  project     = var.project
  environment = var.environment
  common_tags = {
    Project     = var.project
    Environment = var.environment
    ManagedBy   = "terraform"
    Team        = "platform-engineering"
    CostCenter  = "platform-dev"
  }
}

module "networking" {
  source = "../../modules/networking"

  project              = local.project
  environment          = local.environment
  location             = var.location
  vnet_cidr            = var.vnet_cidr
  aks_nodes_subnet_cidr = var.aks_nodes_subnet_cidr
  pe_subnet_cidr       = var.pe_subnet_cidr
  tags                 = local.common_tags
}

module "aks" {
  source = "../../modules/aks"

  project             = local.project
  environment         = local.environment
  resource_group_name = module.networking.resource_group_name
  location            = module.networking.resource_group_location
  tenant_id           = data.azurerm_client_config.current.tenant_id

  kubernetes_version  = var.kubernetes_version
  aks_nodes_subnet_id = module.networking.aks_nodes_subnet_id

  system_vm_size    = "Standard_D4s_v5"
  system_node_count = 2  # cost saving in dev

  user_vm_size   = "Standard_D4s_v5"
  user_min_count = 1
  user_max_count = 3

  availability_zones = ["1", "2"]  # 2 zones in dev for cost
  private_cluster    = false
  log_retention_days = 30

  admin_group_object_ids = var.aks_admin_group_object_ids
  tags                   = local.common_tags
}

module "acr" {
  source = "../../modules/acr"

  project             = local.project
  environment         = local.environment
  resource_group_name = module.networking.resource_group_name
  location            = module.networking.resource_group_location

  sku                              = "Standard"  # Premium not needed in dev
  retention_days                   = 7
  zone_redundant                   = false
  public_network_access_enabled    = true
  aks_kubelet_identity_object_ids  = [module.aks.kubelet_identity_object_id]
  tags                             = local.common_tags
}

module "postgres" {
  source = "../../modules/postgres"

  project             = local.project
  environment         = local.environment
  resource_group_name = module.networking.resource_group_name
  location            = module.networking.resource_group_location
  tenant_id           = data.azurerm_client_config.current.tenant_id

  sku_name                  = "B_Standard_B1ms"
  storage_mb                = 32768
  high_availability_enabled = false
  geo_redundant_backup      = false
  backup_retention_days     = 7

  admin_password = var.pg_admin_password
  tags           = local.common_tags
}

module "redis" {
  source = "../../modules/redis"

  project             = local.project
  environment         = local.environment
  resource_group_name = module.networking.resource_group_name
  location            = module.networking.resource_group_location

  sku_name = "Basic"
  capacity = 0  # C0
  tags     = local.common_tags
}

module "keyvault" {
  source = "../../modules/keyvault"

  project             = local.project
  environment         = local.environment
  resource_group_name = module.networking.resource_group_name
  location            = module.networking.resource_group_location

  purge_protection_enabled    = false
  public_network_access_enabled = true
  tags                        = local.common_tags
}

module "monitoring" {
  source = "../../modules/monitoring"

  project             = local.project
  environment         = local.environment
  resource_group_name = module.networking.resource_group_name
  location            = module.networking.resource_group_location

  audit_retention_days = 30
  lock_immutability    = false
  tags                 = local.common_tags
}

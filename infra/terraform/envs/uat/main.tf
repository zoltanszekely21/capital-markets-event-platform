provider "azurerm" {
  features {
    key_vault {
      purge_soft_delete_on_destroy    = false
      recover_soft_deleted_key_vaults = true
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
    CostCenter  = "platform-uat"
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
  system_node_count = 3

  user_vm_size   = "Standard_D8s_v5"
  user_min_count = 2
  user_max_count = 6

  availability_zones = ["1", "2", "3"]
  private_cluster    = false
  log_retention_days = 60

  admin_group_object_ids = var.aks_admin_group_object_ids
  tags                   = local.common_tags
}

module "acr" {
  source = "../../modules/acr"

  project             = local.project
  environment         = local.environment
  resource_group_name = module.networking.resource_group_name
  location            = module.networking.resource_group_location

  sku                              = "Premium"
  retention_days                   = 30
  zone_redundant                   = true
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

  sku_name                  = "GP_Standard_D2s_v3"
  storage_mb                = 65536
  high_availability_enabled = false
  geo_redundant_backup      = false
  backup_retention_days     = 14

  admin_password = var.pg_admin_password
  tags           = local.common_tags
}

module "redis" {
  source = "../../modules/redis"

  project             = local.project
  environment         = local.environment
  resource_group_name = module.networking.resource_group_name
  location            = module.networking.resource_group_location

  sku_name = "Standard"
  capacity = 1  # C1
  tags     = local.common_tags
}

module "keyvault" {
  source = "../../modules/keyvault"

  project             = local.project
  environment         = local.environment
  resource_group_name = module.networking.resource_group_name
  location            = module.networking.resource_group_location

  purge_protection_enabled      = true
  public_network_access_enabled = true
  tags                          = local.common_tags
}

module "monitoring" {
  source = "../../modules/monitoring"

  project             = local.project
  environment         = local.environment
  resource_group_name = module.networking.resource_group_name
  location            = module.networking.resource_group_location

  audit_retention_days = 180
  lock_immutability    = false
  tags                 = local.common_tags
}

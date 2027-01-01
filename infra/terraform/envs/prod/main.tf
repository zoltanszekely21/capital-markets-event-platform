provider "azurerm" {
  features {
    key_vault {
      purge_soft_delete_on_destroy    = false
      recover_soft_deleted_key_vaults = true
    }
    resource_group {
      prevent_deletion_if_contains_resources = true
    }
  }
  subscription_id = var.subscription_id
}

data "azurerm_client_config" "current" {}

locals {
  project     = var.project
  environment = var.environment
  common_tags = {
    Project         = var.project
    Environment     = var.environment
    ManagedBy       = "terraform"
    Team            = "platform-engineering"
    CostCenter      = "platform-prod"
    DataClassification = "internal-restricted"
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
  user_min_count = 3
  user_max_count = 12

  availability_zones = ["1", "2", "3"]
  private_cluster    = true  # private API server in prod
  log_retention_days = 90

  api_server_authorized_ip_ranges = []  # ignored when private_cluster=true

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
  retention_days                   = 90
  zone_redundant                   = true
  public_network_access_enabled    = false  # private endpoint in prod
  georeplication_locations         = ["northeurope"]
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

  sku_name                  = "GP_Standard_D4s_v3"
  storage_mb                = 131072
  high_availability_enabled = true
  primary_zone              = "1"
  standby_zone              = "2"
  geo_redundant_backup      = true
  backup_retention_days     = 35

  admin_password = var.pg_admin_password
  tags           = local.common_tags
}

module "redis" {
  source = "../../modules/redis"

  project             = local.project
  environment         = local.environment
  resource_group_name = module.networking.resource_group_name
  location            = module.networking.resource_group_location

  sku_name                      = "Premium"
  family                        = "P"
  capacity                      = 1  # P1
  public_network_access_enabled = false
  tags                          = local.common_tags
}

module "keyvault" {
  source = "../../modules/keyvault"

  project             = local.project
  environment         = local.environment
  resource_group_name = module.networking.resource_group_name
  location            = module.networking.resource_group_location

  purge_protection_enabled      = true
  public_network_access_enabled = false
  network_default_action        = "Deny"
  tags                          = local.common_tags
}

module "monitoring" {
  source = "../../modules/monitoring"

  project             = local.project
  environment         = local.environment
  resource_group_name = module.networking.resource_group_name
  location            = module.networking.resource_group_location

  audit_retention_days = 365
  lock_immutability    = true  # locked immutability policy in prod
  public_network_access_enabled = false
  tags                 = local.common_tags
}

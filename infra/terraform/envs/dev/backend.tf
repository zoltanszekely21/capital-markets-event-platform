terraform {
  required_version = ">= 1.6.0"

  backend "azurerm" {
    # Fill in from global/remote-state outputs:
    # resource_group_name  = "capmkts-tfstate-rg"
    # storage_account_name = "capmktstfstate<suffix>"
    # container_name       = "tfstate"
    key                  = "dev.tfstate"
    use_azuread_auth     = true
  }
}

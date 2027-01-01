terraform {
  required_version = ">= 1.6.0"

  backend "azurerm" {
    key              = "uat.tfstate"
    use_azuread_auth = true
  }
}

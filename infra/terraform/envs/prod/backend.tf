terraform {
  required_version = ">= 1.6.0"

  backend "azurerm" {
    key              = "prod.tfstate"
    use_azuread_auth = true
  }
}

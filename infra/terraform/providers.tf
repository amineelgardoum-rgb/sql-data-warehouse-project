provider "azurerm" {
  features {}

  # ARM_SUBSCRIPTION_ID selects the subscription. Plans must not register providers.
  resource_provider_registrations = "none"
  storage_use_azuread             = true
}

data "azurerm_client_config" "current" {}

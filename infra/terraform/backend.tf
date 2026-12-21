terraform {
  backend "azurerm" {
    use_azuread_auth = true
    container_name   = "tfstate"
    # Supply storage_account_name and the environment-specific key at init.
  }
}

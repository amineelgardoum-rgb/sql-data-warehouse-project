terraform {
  backend "azurerm" {
    use_azuread_auth = true
    container_name   = "tfstate"
    key              = "bootstrap/terraform.tfstate"
  }
}

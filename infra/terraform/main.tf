locals {
  suffix = substr(sha256("dwh-${data.azurerm_client_config.current.subscription_id}"), 0, 10)
  name   = "dwh-${var.environment}-${local.suffix}"
  tags   = { project = "dwh", managed_by = "terraform", environment = var.environment }
}

resource "azurerm_resource_group" "platform" {
  name     = "rg-${local.name}"
  location = var.location
  tags     = local.tags

  lifecycle {
    prevent_destroy = true
  }
}

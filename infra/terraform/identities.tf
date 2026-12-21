# This identity can later be attached to the ingestion job independently of ADF.
resource "azurerm_user_assigned_identity" "uploader" {
  name                = "id-${local.name}-uploader"
  resource_group_name = azurerm_resource_group.platform.name
  location            = azurerm_resource_group.platform.location
  tags                = local.tags
}

resource "azurerm_role_assignment" "upload_landing" {
  scope                = azurerm_storage_container.layer["landing"].id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = azurerm_user_assigned_identity.uploader.principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_role_assignment" "adf_read_landing" {
  scope                = azurerm_storage_container.layer["landing"].id
  role_definition_name = "Storage Blob Data Reader"
  principal_id         = azurerm_data_factory.ingestion.identity[0].principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_role_assignment" "adf_write_bronze" {
  scope                = azurerm_storage_container.layer["bronze"].id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = azurerm_data_factory.ingestion.identity[0].principal_id
  principal_type       = "ServicePrincipal"
}

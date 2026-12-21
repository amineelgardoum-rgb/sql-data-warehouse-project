output "resource_group_name" {
  value = azurerm_resource_group.platform.name
}

output "storage_account_name" {
  value = azurerm_storage_account.lake.name
}

output "dfs_endpoint" {
  value = azurerm_storage_account.lake.primary_dfs_endpoint
}

output "blob_endpoint" {
  value = azurerm_storage_account.lake.primary_blob_endpoint
}

output "containers" {
  value = { for layer, container in azurerm_storage_container.layer : layer => container.name }
}

output "data_factory_name" {
  value = azurerm_data_factory.ingestion.name
}

output "data_factory_id" {
  value = azurerm_data_factory.ingestion.id
}

output "data_factory_principal_id" {
  value = azurerm_data_factory.ingestion.identity[0].principal_id
}

output "uploader_identity_id" {
  value = azurerm_user_assigned_identity.uploader.id
}

output "uploader_client_id" {
  value = azurerm_user_assigned_identity.uploader.client_id
}

output "uploader_principal_id" {
  value = azurerm_user_assigned_identity.uploader.principal_id
}

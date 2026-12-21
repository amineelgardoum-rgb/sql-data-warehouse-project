mock_provider "azurerm" {
  mock_data "azurerm_client_config" {
    defaults = { subscription_id = "00000000-0000-0000-0000-000000000001" }
  }
}

variables {
  environment = "dev"
  location    = "germanywestcentral"
}

run "lake_and_factory" {
  command = plan

  override_resource {
    target          = azurerm_storage_container.layer["landing"]
    override_during = plan
    values = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/test/providers/Microsoft.Storage/storageAccounts/testlake/blobServices/default/containers/landing"
    }
  }

  override_resource {
    target          = azurerm_storage_container.layer["bronze"]
    override_during = plan
    values = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/test/providers/Microsoft.Storage/storageAccounts/testlake/blobServices/default/containers/bronze"
    }
  }

  assert {
    condition = (
      azurerm_role_assignment.adf_read_landing.scope == azurerm_storage_container.layer["landing"].id &&
      azurerm_role_assignment.adf_write_bronze.scope == azurerm_storage_container.layer["bronze"].id &&
      azurerm_role_assignment.upload_landing.scope == azurerm_storage_container.layer["landing"].id
    )
    error_message = "Limit permissions to the appropriate container for each assignment."
  }

  assert {
    condition = (
      azurerm_storage_account.lake.is_hns_enabled &&
      !azurerm_storage_account.lake.allow_nested_items_to_be_public &&
      !azurerm_storage_account.lake.shared_access_key_enabled &&
      azurerm_storage_account.lake.https_traffic_only_enabled &&
      azurerm_storage_account.lake.min_tls_version == "TLS1_2" &&
      toset(keys(output.containers)) == toset(["landing", "bronze", "silver", "gold"]) &&
      alltrue([for k, v in azurerm_storage_container.layer : v.name == k && v.container_access_type == "private"])
    )
    error_message = "Expected four private ADLS Gen2 layers, HTTPS, TLS 1.2 and Entra authentication."
  }

  assert {
    condition = (
      azurerm_data_factory.ingestion.identity[0].type == "SystemAssigned" &&
      azurerm_role_assignment.adf_read_landing.role_definition_name == "Storage Blob Data Reader" &&
      azurerm_role_assignment.adf_write_bronze.role_definition_name == "Storage Blob Data Contributor" &&
      azurerm_role_assignment.upload_landing.role_definition_name == "Storage Blob Data Contributor"
    )
    error_message = "Check the factory identity and the three ingestion permissions."
  }
}

run "reject_unknown_environment" {
  command = plan

  variables {
    environment = "production"
  }

  expect_failures = [var.environment]
}

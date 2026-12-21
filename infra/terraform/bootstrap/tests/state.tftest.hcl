mock_provider "azurerm" {
  mock_data "azurerm_client_config" {
    defaults = { subscription_id = "00000000-0000-0000-0000-000000000001" }
  }
}

run "state_protection" {
  command = plan

  variables {
    state_principal_id = "00000000-0000-0000-0000-000000000002"
  }

  assert {
    condition = (
      !azurerm_storage_account.state.shared_access_key_enabled &&
      !azurerm_storage_account.state.allow_nested_items_to_be_public &&
      azurerm_storage_account.state.blob_properties[0].versioning_enabled &&
      azurerm_storage_account.state.blob_properties[0].delete_retention_policy[0].days >= 14 &&
      azurerm_storage_account.state.blob_properties[0].container_delete_retention_policy[0].days >= 14 &&
      azurerm_storage_container.state.container_access_type == "private" &&
      output.container_name == "tfstate"
    )
    error_message = "State requires a private container, Entra authentication, versioning and recovery."
  }

  assert {
    condition = (
      azurerm_role_assignment.state_operator.principal_id == var.state_principal_id &&
      azurerm_role_assignment.state_operator.role_definition_name == "Storage Blob Data Contributor"
    )
    error_message = "Check the state operator and role."
  }
}

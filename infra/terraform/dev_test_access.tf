# Opt in for a local integration test only. Omit the input to revoke these two grants.
variable "dev_test_user_object_id" {
  type        = string
  default     = null
  description = "Entra object ID of a temporary development tester."

  validation {
    condition     = var.dev_test_user_object_id == null || (var.environment == "dev" && can(regex("^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$", var.dev_test_user_object_id)))
    error_message = "Test access requires a valid user object ID and the dev environment."
  }
}

resource "azurerm_role_assignment" "dev_test" {
  for_each = var.dev_test_user_object_id == null ? {} : {
    landing = "Storage Blob Data Contributor"
    bronze  = "Storage Blob Data Reader"
  }

  scope                = azurerm_storage_container.layer[each.key].id
  role_definition_name = each.value
  principal_id         = var.dev_test_user_object_id
  principal_type       = "User"
}

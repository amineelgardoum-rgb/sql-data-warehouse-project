variable "location" {
  type        = string
  description = "Azure region for the state resource group and storage."
  default     = "germanywestcentral"
}

variable "state_principal_id" {
  type        = string
  description = "Stable Entra object ID of the operator or group that manages this state."

  validation {
    condition     = can(regex("^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$", var.state_principal_id))
    error_message = "Use the Entra object ID in UUID format."
  }
}

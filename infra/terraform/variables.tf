variable "environment" {
  description = "Select the matching environment state key when initializing the backend."
  type        = string

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "Choose dev, staging or prod."
  }
}

variable "location" {
  description = "Region shared by the ingestion resources."
  type        = string
}

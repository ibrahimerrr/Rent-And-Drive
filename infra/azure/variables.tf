variable "project_name" {
  description = "Short lowercase project prefix for Azure resources"
  type        = string
  default     = "rentdrive"
}

variable "location" {
  description = "Azure region for primary resources"
  type        = string
  default     = "westeurope"
}

variable "static_web_app_location" {
  description = "Azure region supported by Static Web Apps (e.g. westeurope, eastus2)"
  type        = string
  default     = "westeurope"
}

variable "backend_image" {
  description = "Container image URI for the FastAPI backend (e.g. ghcr.io/<user>/rent-and-drive-backend:latest)"
  type        = string
}

variable "entra_tenant_id" {
  description = "Microsoft Entra ID Tenant ID (or 'common')"
  type        = string
}

variable "entra_client_id" {
  description = "Microsoft Entra ID Application (Client) ID"
  type        = string
}

variable "gcs_bucket_name" {
  description = "Private Google Cloud Storage bucket name created by the GCP Terraform stack"
  type        = string
  default     = ""
}

variable "gcp_sa_key_json" {
  description = "GCP uploader Service Account JSON key stored securely in Azure Key Vault"
  type        = string
  sensitive   = true
  default     = "{}"
}

variable "webhook_secret" {
  description = "Shared secret authenticating webhooks from GCP Cloud Run Function, stored in Azure Key Vault"
  type        = string
  sensitive   = true
}

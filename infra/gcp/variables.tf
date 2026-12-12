variable "gcp_project_id" {
  description = "Google Cloud Project ID"
  type        = string
}

variable "region" {
  description = "GCP region for bucket and Cloud Run Function (must match for Eventarc GCS trigger)"
  type        = string
  default     = "europe-west1"
}

variable "project_name" {
  description = "Short lowercase project prefix for GCP resources"
  type        = string
  default     = "rentdrive"
}

variable "azure_backend_url" {
  description = "Public HTTPS base URL of the Azure Container Apps backend"
  type        = string
  default     = "https://placeholder.azurecontainerapps.io"
}

variable "webhook_secret" {
  description = "Shared secret stored in Google Secret Manager to authenticate webhooks to Azure"
  type        = string
  sensitive   = true
}

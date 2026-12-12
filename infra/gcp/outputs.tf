output "documents_bucket_name" {
  description = "Private GCS bucket name for driver's license & selfie uploads"
  value       = google_storage_bucket.documents.name
}

output "azure_uploader_sa_key_json" {
  description = "Decoded Service Account JSON key to store in Azure Key Vault"
  value       = base64decode(google_service_account_key.azure_uploader_key.private_key)
  sensitive   = true
}

output "function_name" {
  value = google_cloudfunctions2_function.verify_document.name
}

output "secret_manager_secret_id" {
  value = google_secret_manager_secret.webhook_secret.secret_id
}

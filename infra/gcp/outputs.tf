output "documents_bucket_name" {
  description = "Private GCS bucket name for driver's license & selfie uploads"
  value       = google_storage_bucket.documents.name
}

output "upload_function_url" {
  description = "Authenticated HTTPS URL for keyless Azure-to-GCP private bucket uploads"
  value       = google_cloudfunctions2_function.upload_document.service_config[0].uri
}

output "function_name" {
  value = google_cloudfunctions2_function.verify_document.name
}

output "secret_manager_secret_id" {
  value = google_secret_manager_secret.webhook_secret.secret_id
}

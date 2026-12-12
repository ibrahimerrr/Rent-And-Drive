resource "random_string" "suffix" {
  length  = 6
  special = false
  upper   = false
}

locals {
  required_apis = toset([
    "cloudfunctions.googleapis.com",
    "run.googleapis.com",
    "eventarc.googleapis.com",
    "cloudbuild.googleapis.com",
    "artifactregistry.googleapis.com",
    "secretmanager.googleapis.com",
    "storage.googleapis.com",
    "pubsub.googleapis.com",
    "iam.googleapis.com",
  ])
}

resource "google_project_service" "apis" {
  for_each           = local.required_apis
  project            = var.gcp_project_id
  service            = each.value
  disable_on_destroy = false
}

# ---------------- Private Object Storage Bucket (Driver's Licenses & Selfies) ----------------
resource "google_storage_bucket" "documents" {
  name                        = "${var.project_name}-docs-${random_string.suffix.result}"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = true

  depends_on = [google_project_service.apis]
}

# Dedicated Service Account used by Azure Backend (key stored in Azure Key Vault)
resource "google_service_account" "azure_uploader" {
  account_id   = "${var.project_name}-az-up-${random_string.suffix.result}"
  display_name = "Rent & Drive Azure Backend GCS Uploader"
  depends_on   = [google_project_service.apis]
}

resource "google_storage_bucket_iam_member" "azure_uploader_admin" {
  bucket = google_storage_bucket.documents.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${google_service_account.azure_uploader.email}"
}

resource "google_service_account_key" "azure_uploader_key" {
  service_account_id = google_service_account.azure_uploader.name
}

# ---------------- Google Secret Manager ----------------
resource "google_secret_manager_secret" "webhook_secret" {
  secret_id = "${var.project_name}-webhook-secret-${random_string.suffix.result}"

  replication {
    auto {}
  }

  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_version" "webhook_secret_v1" {
  secret      = google_secret_manager_secret.webhook_secret.id
  secret_data = var.webhook_secret
}

# ---------------- Event-Triggered Cloud Run Function (2nd Gen) ----------------
resource "google_storage_bucket" "function_source" {
  name                        = "${var.project_name}-fnsrc-${random_string.suffix.result}"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = true

  depends_on = [google_project_service.apis]
}

data "archive_file" "function_zip" {
  type        = "zip"
  source_dir  = "${path.module}/../../gcp-function"
  output_path = "${path.module}/function-source.zip"
  excludes    = ["tests", "tests/*", "__pycache__", "**/__pycache__"]
}

resource "google_storage_bucket_object" "function_zip" {
  name   = "verify-doc-${data.archive_file.function_zip.output_md5}.zip"
  bucket = google_storage_bucket.function_source.name
  source = data.archive_file.function_zip.output_path
}

resource "google_service_account" "function_sa" {
  account_id   = "${var.project_name}-fn-sa-${random_string.suffix.result}"
  display_name = "Rent & Drive Document Verifier Function SA"
  depends_on   = [google_project_service.apis]
}

resource "google_storage_bucket_iam_member" "function_read_docs" {
  bucket = google_storage_bucket.documents.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.function_sa.email}"
}

resource "google_secret_manager_secret_iam_member" "function_secret_access" {
  secret_id = google_secret_manager_secret.webhook_secret.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.function_sa.email}"
}

resource "google_project_iam_member" "function_eventarc_receiver" {
  project = var.gcp_project_id
  role    = "roles/eventarc.eventReceiver"
  member  = "serviceAccount:${google_service_account.function_sa.email}"
}

resource "google_project_iam_member" "function_run_invoker" {
  project = var.gcp_project_id
  role    = "roles/run.invoker"
  member  = "serviceAccount:${google_service_account.function_sa.email}"
}

# Required for GCS to publish Eventarc notifications to Pub/Sub
data "google_storage_project_service_account" "gcs_account" {
  depends_on = [google_project_service.apis]
}

resource "google_project_iam_member" "gcs_pubsub_publisher" {
  project = var.gcp_project_id
  role    = "roles/pubsub.publisher"
  member  = "serviceAccount:${data.google_storage_project_service_account.gcs_account.email_address}"
}

resource "google_cloudfunctions2_function" "verify_document" {
  name        = "${var.project_name}-verify-doc"
  location    = var.region
  description = "Verifies uploaded driver's license & selfie in private GCS bucket and notifies Azure backend"

  build_config {
    runtime     = "python312"
    entry_point = "verify_uploaded_document"
    source {
      storage_source {
        bucket = google_storage_bucket.function_source.name
        object = google_storage_bucket_object.function_zip.name
      }
    }
  }

  service_config {
    max_instance_count    = 3
    min_instance_count    = 0
    available_memory      = "256M"
    timeout_seconds       = 60
    service_account_email = google_service_account.function_sa.email

    environment_variables = {
      AZURE_BACKEND_URL = var.azure_backend_url
    }

    secret_environment_variables {
      key        = "WEBHOOK_SECRET"
      project_id = var.gcp_project_id
      secret     = google_secret_manager_secret.webhook_secret.secret_id
      version    = "latest"
    }
  }

  event_trigger {
    trigger_region        = var.region
    event_type            = "google.cloud.storage.object.v1.finalized"
    retry_policy          = "RETRY_POLICY_DO_NOT_RETRY"
    service_account_email = google_service_account.function_sa.email

    event_filters {
      attribute = "bucket"
      value     = google_storage_bucket.documents.name
    }
  }

  depends_on = [
    google_project_iam_member.gcs_pubsub_publisher,
    google_project_iam_member.function_eventarc_receiver,
    google_project_iam_member.function_run_invoker,
    google_secret_manager_secret_iam_member.function_secret_access,
    google_secret_manager_secret_version.webhook_secret_v1,
  ]
}

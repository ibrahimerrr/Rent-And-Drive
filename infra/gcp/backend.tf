terraform {
  required_version = ">= 1.7.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.12"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.6"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }

  # Remote state in Google Cloud Storage (configured via -backend-config in CI/CD)
  backend "gcs" {}
}

provider "google" {
  project = var.gcp_project_id
  region  = var.region
}

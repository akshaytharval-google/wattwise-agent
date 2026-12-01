terraform {
  required_version = ">= 1.5.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 5.40"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

locals {
  required_apis = [
    "run.googleapis.com",
    "artifactregistry.googleapis.com",
    "secretmanager.googleapis.com",
    "cloudtrace.googleapis.com",
    "logging.googleapis.com",
    "dlp.googleapis.com",
    "aiplatform.googleapis.com",
  ]
}

resource "google_project_service" "apis" {
  for_each           = toset(local.required_apis)
  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

resource "google_artifact_registry_repository" "wattwise_repo" {
  location      = var.region
  repository_id = "wattwise-agents"
  description   = "Container images for the WattWise ADK multi-agent service"
  format        = "DOCKER"

  depends_on = [google_project_service.apis]
}

resource "google_service_account" "wattwise_sa" {
  account_id   = "wattwise-agent-sa"
  display_name = "WattWise ADK Agent Runtime Service Account"
}

resource "google_secret_manager_secret" "gemini_api_key" {
  secret_id = var.gemini_api_key_secret_name

  replication {
    auto {}
  }

  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_iam_member" "sa_secret_accessor" {
  secret_id = google_secret_manager_secret.gemini_api_key.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.wattwise_sa.email}"
}

resource "google_project_iam_member" "sa_roles" {
  for_each = toset([
    "roles/logging.logWriter",
    "roles/cloudtrace.agent",
    "roles/dlp.user",
    "roles/aiplatform.user",
  ])
  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.wattwise_sa.email}"
}

resource "google_cloud_run_v2_service" "wattwise_service" {
  name     = "wattwise-agent"
  location = var.region

  template {
    service_account = google_service_account.wattwise_sa.email

    containers {
      image = var.container_image

      env {
        name  = "USE_SECRET_MANAGER"
        value = "true"
      }
      env {
        name  = "GCP_PROJECT_ID"
        value = var.project_id
      }
      env {
        name  = "GOOGLE_API_KEY_SECRET_NAME"
        value = var.gemini_api_key_secret_name
      }
      env {
        name  = "USE_CLOUD_DLP"
        value = "true"
      }
      env {
        name  = "WATTWISE_FAST_MODEL"
        value = var.fast_model
      }
      env {
        name  = "WATTWISE_REASONING_MODEL"
        value = var.reasoning_model
      }
    }
  }

  depends_on = [
    google_project_service.apis,
    google_secret_manager_secret_iam_member.sa_secret_accessor,
  ]
}

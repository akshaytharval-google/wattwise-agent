output "cloud_run_url" {
  description = "Deployed WattWise ADK API Server URL."
  value       = google_cloud_run_v2_service.wattwise_service.uri
}

output "artifact_registry_repo" {
  description = "Artifact Registry Docker repository path."
  value       = google_artifact_registry_repository.wattwise_repo.id
}

output "service_account_email" {
  description = "Least-privilege runtime service account email."
  value       = google_service_account.wattwise_sa.email
}

resource "google_project_service" "registry" {
  project            = var.project_id
  service            = "artifactregistry.googleapis.com"
  disable_on_destroy = false
}

resource "google_artifact_registry_repository" "images" {
  project         = var.project_id
  location        = var.region
  repository_id   = module.names.prefix
  description     = "Release images shared by the Suscine viewer and worker"
  format          = "DOCKER"
  mode            = "STANDARD_REPOSITORY"
  deletion_policy = "PREVENT"

  docker_config {
    immutable_tags = true
  }

  depends_on = [google_project_service.registry]
}

resource "google_artifact_registry_repository_iam_member" "deployer" {
  project    = google_artifact_registry_repository.images.project
  location   = google_artifact_registry_repository.images.location
  repository = google_artifact_registry_repository.images.repository_id
  role       = "roles/artifactregistry.writer"
  member     = "serviceAccount:${module.names.identity}-deployer@${var.project_id}.iam.gserviceaccount.com"
}

locals {
  image = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.images.repository_id}/app"
}

output "image" {
  description = "Shared Docker image path without a tag or digest."
  value       = local.image
}

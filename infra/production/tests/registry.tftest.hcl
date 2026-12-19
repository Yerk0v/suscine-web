mock_provider "google" {}

variables {
  project_id = "demo-cinema"
}

run "protected_release_images" {
  command = plan

  assert {
    condition = (
      google_project_service.registry.service == "artifactregistry.googleapis.com" &&
      !google_project_service.registry.disable_on_destroy &&
      google_artifact_registry_repository.images.format == "DOCKER" &&
      google_artifact_registry_repository.images.mode == "STANDARD_REPOSITORY" &&
      google_artifact_registry_repository.images.docker_config[0].immutable_tags &&
      google_artifact_registry_repository.images.deletion_policy == "PREVENT"
    )
    error_message = "Protect the shared Docker repository and its release tags."
  }

  assert {
    condition     = output.image == "southamerica-west1-docker.pkg.dev/demo-cinema/scin-prod/app"
    error_message = "Use the Santiago repository by default."
  }
}

run "writer_follows_repository" {
  command = plan

  variables {
    project_id = "other-cinema"
    region     = "us-central1"
  }

  assert {
    condition = (
      google_artifact_registry_repository_iam_member.deployer.project == "other-cinema" &&
      google_artifact_registry_repository_iam_member.deployer.location == "us-central1" &&
      google_artifact_registry_repository_iam_member.deployer.repository == "scin-prod" &&
      google_artifact_registry_repository_iam_member.deployer.role == "roles/artifactregistry.writer" &&
      google_artifact_registry_repository_iam_member.deployer.member == "serviceAccount:scin-prod-deployer@other-cinema.iam.gserviceaccount.com" &&
      output.image == "us-central1-docker.pkg.dev/other-cinema/scin-prod/app"
    )
    error_message = "Keep the deployer, repository and image in the selected project and region."
  }
}

run "reject_project_number" {
  command = plan
  variables {
    project_id = "123456789012"
  }
  expect_failures = [var.project_id]
}

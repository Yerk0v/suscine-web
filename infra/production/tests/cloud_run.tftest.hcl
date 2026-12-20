mock_provider "google" {}

variables {
  project_id = "demo-cinema"
}

run "skip_cloud_run_before_publication" {
  command = plan
  variables {
    image_digest = null
  }

  assert {
    condition = (
      length(google_project_service.run) == 0 &&
      length(google_cloud_run_v2_service.viewer) == 0 &&
      length(google_cloud_run_v2_job.worker) == 0
    )
    error_message = "The first production plan must work without an image."
  }
}

run "reject_tag" {
  command = plan
  variables {
    image_digest = "v0.4.0"
  }
  expect_failures = [var.image_digest]
}

run "deploy_same_release" {
  command = plan

  variables {
    region       = "us-central1"
    image_digest = "sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
  }

  assert {
    condition = (
      google_project_service.run[0].service == "run.googleapis.com" &&
      !google_project_service.run[0].disable_on_destroy &&
      google_cloud_run_v2_service.viewer[0].location == var.region &&
      google_cloud_run_v2_job.worker[0].location == var.region &&
      google_cloud_run_v2_service.viewer[0].template[0].containers[0].image == "${output.image}@${var.image_digest}" &&
      google_cloud_run_v2_job.worker[0].template[0].template[0].containers[0].image == "${output.image}@${var.image_digest}"
    )
    error_message = "Use one immutable Suscine release in the selected region."
  }

  assert {
    condition = (
      !google_cloud_run_v2_service.viewer[0].invoker_iam_disabled &&
      google_cloud_run_v2_service.viewer[0].scaling[0].min_instance_count == 0 &&
      google_cloud_run_v2_service.viewer[0].scaling[0].max_instance_count == 2 &&
      google_cloud_run_v2_service.viewer[0].template[0].service_account == "scin-prod-web@demo-cinema.iam.gserviceaccount.com" &&
      google_cloud_run_v2_service.viewer[0].template[0].containers[0].command == tolist(["suscine"]) &&
      google_cloud_run_v2_service.viewer[0].template[0].containers[0].args == tolist(["serve", "--cloud", "--bind", "0.0.0.0", "--firestore-project", var.project_id]) &&
      google_cloud_run_v2_service.viewer[0].template[0].containers[0].startup_probe[0].http_get[0].path == "/readyz"
    )
    error_message = "Keep the viewer authenticated, bounded and connected to Firestore without email."
  }

  assert {
    condition = (
      google_cloud_run_v2_job.worker[0].template[0].task_count == 1 &&
      google_cloud_run_v2_job.worker[0].template[0].parallelism == 1 &&
      google_cloud_run_v2_job.worker[0].template[0].template[0].max_retries == 0 &&
      google_cloud_run_v2_job.worker[0].template[0].template[0].timeout == "900s" &&
      google_cloud_run_v2_job.worker[0].template[0].template[0].service_account == "scin-prod-worker@demo-cinema.iam.gserviceaccount.com" &&
      google_cloud_run_v2_job.worker[0].template[0].template[0].containers[0].args == tolist(["worker", "--plan", "--firestore-project", var.project_id])
    )
    error_message = "Keep the initial worker in plan mode without automatic retries or email."
  }
}

run "development_names" {
  command = plan
  variables {
    environment  = "dev"
    image_digest = "sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
  }
  assert {
    condition = (
      output.image == "southamerica-west1-docker.pkg.dev/demo-cinema/scin-dev/app" &&
      google_cloud_run_v2_service.viewer[0].name == "scin-dev-web" &&
      google_cloud_run_v2_job.worker[0].name == "scin-dev-worker" &&
      google_cloud_scheduler_job.worker[0].name == "scin-dev-hourly" &&
      google_secret_manager_secret.smtp["SMTP_PASSWORD"].secret_id == "scin-dev-smtp-password" &&
      google_project_iam_member.runtime["web"].member == "serviceAccount:scin-dev-web@demo-cinema.iam.gserviceaccount.com"
    )
    error_message = "Use the development prefix throughout the application."
  }
}

run "existing_production_grants" {
  command = plan
  variables {
    project_id = "suscine-side-project"
  }
  assert {
    condition = (
      google_artifact_registry_repository_iam_member.deployer.member == "serviceAccount:suscine-deployer@suscine-side-project.iam.gserviceaccount.com" &&
      google_project_iam_member.runtime["worker"].member == "serviceAccount:suscine-worker@suscine-side-project.iam.gserviceaccount.com"
    )
    error_message = "Use the existing production identities."
  }
}

run "public_catalog_only" {
  command = plan
  variables {
    image_digest  = "sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
    public_viewer = true
  }
  assert {
    condition = (
      google_cloud_run_v2_service.viewer[0].invoker_iam_disabled &&
      contains(google_cloud_run_v2_service.viewer[0].template[0].containers[0].args, "--cloud") &&
      !contains(google_cloud_run_v2_service.viewer[0].template[0].containers[0].args, "--email") &&
      !contains(google_cloud_run_v2_job.worker[0].template[0].template[0].containers[0].args, "--send")
    )
    error_message = "Public access must only open the viewer and keep delivery opt-in."
  }
}

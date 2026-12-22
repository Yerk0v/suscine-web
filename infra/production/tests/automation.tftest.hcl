mock_provider "google" {}

variables {
  project_id   = "demo-cinema"
  image_digest = "sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
}

run "before_publication" {
  command = plan
  variables {
    image_digest = null
  }
  assert {
    condition = (
      length(google_project_service.scheduler) == 0 &&
      length(google_project_service.secrets) == 0 &&
      length(google_cloud_scheduler_job.worker) == 0 &&
      length(google_secret_manager_secret.smtp) == 0
    )
    error_message = "Skip automation resources before the first image."
  }
}

run "manual_trial" {
  command = plan
  assert {
    condition = (
      google_cloud_scheduler_job.worker[0].paused &&
      length(google_cloud_run_v2_job_iam_member.scheduler) == 0 &&
      length(google_secret_manager_secret.smtp) == 2 &&
      alltrue([for secret in google_secret_manager_secret.smtp : secret.deletion_protection]) &&
      length(google_secret_manager_secret_iam_member.viewer) == 0 &&
      length(google_secret_manager_secret_iam_member.worker) == 0
    )
    error_message = "Start paused without invocation or credential grants."
  }
}

run "hourly_preview" {
  command = plan
  variables {
    enable_worker_egress = true
    enable_schedule      = true
  }
  assert {
    condition = (
      !google_cloud_scheduler_job.worker[0].paused &&
      google_cloud_scheduler_job.worker[0].region == "southamerica-east1" &&
      google_cloud_scheduler_job.worker[0].schedule == "0 * * * *" &&
      google_cloud_scheduler_job.worker[0].time_zone == "Etc/UTC" &&
      length(google_cloud_scheduler_job.worker[0].retry_config) == 0 &&
      google_cloud_scheduler_job.worker[0].http_target[0].http_method == "POST" &&
      google_cloud_scheduler_job.worker[0].http_target[0].uri == "https://run.googleapis.com/v2/projects/demo-cinema/locations/southamerica-west1/jobs/scin-prod-worker:run" &&
      google_cloud_scheduler_job.worker[0].http_target[0].oauth_token[0].service_account_email == "scin-prod-scheduler@demo-cinema.iam.gserviceaccount.com" &&
      google_cloud_run_v2_job_iam_member.scheduler[0].member == "serviceAccount:scin-prod-scheduler@demo-cinema.iam.gserviceaccount.com" &&
      google_cloud_run_v2_job_iam_member.scheduler[0].role == "roles/run.invoker" &&
      google_cloud_run_v2_job_iam_member.scheduler[0].name == "scin-prod-worker" &&
      !contains(google_cloud_run_v2_job.worker[0].template[0].template[0].containers[0].args, "--send")
    )
    error_message = "Invoke only the worker hourly through OAuth without enabling email."
  }
}

run "manual_email" {
  command = plan
  variables {
    enable_worker_egress = true
    mail                 = { public_url = "https://alerts.example.org", username_version = "2", password_version = "7" }
  }
  assert {
    condition = (
      google_cloud_scheduler_job.worker[0].paused &&
      contains(google_cloud_run_v2_service.viewer[0].template[0].containers[0].args, "--email") &&
      contains(google_cloud_run_v2_job.worker[0].template[0].template[0].containers[0].args, "--send") &&
      alltrue([for container in [
        google_cloud_run_v2_service.viewer[0].template[0].containers[0],
        google_cloud_run_v2_job.worker[0].template[0].template[0].containers[0]
        ] : {
        for env in container.env : env.name => try(
          "${env.value_source[0].secret_key_ref[0].secret}:${env.value_source[0].secret_key_ref[0].version}",
          env.value
        )
        } == {
        SUSCINE_ENABLE_CINEMARK  = "true"
        SUSCINE_ENABLE_CINEPOLIS = "false"
        SMTP_USERNAME            = "scin-prod-smtp-username:2"
        SMTP_PASSWORD            = "scin-prod-smtp-password:7"
        SMTP_HOST                = "smtp.gmail.com"
        SMTP_PORT                = "587"
        SUSCINE_PUBLIC_URL       = var.mail.public_url
        }
      ])
    )
    error_message = "Use the same pinned secrets and trusted origin for both senders."
  }
  assert {
    condition = alltrue([for account, grants in {
      web    = google_secret_manager_secret_iam_member.viewer
      worker = google_secret_manager_secret_iam_member.worker
      } : length(grants) == 2 && alltrue([for key, grant in grants :
        grant.role == "roles/secretmanager.secretAccessor" &&
        grant.member == "serviceAccount:scin-prod-${account}@demo-cinema.iam.gserviceaccount.com" &&
        grant.secret_id == google_secret_manager_secret.smtp[key].secret_id
    ])])
    error_message = "Limit each runtime grant to one SMTP secret."
  }
}

run "reject_missing_worker" {
  command = plan
  variables {
    image_digest    = null
    enable_schedule = true
  }
  expect_failures = [var.enable_schedule]
}

run "reject_latest" {
  command = plan
  variables {
    mail = { public_url = "https://alerts.example.org", username_version = "2", password_version = "latest" }
  }
  expect_failures = [var.mail]
}

run "reject_untrusted_origin" {
  command = plan
  variables {
    mail = { public_url = "http://example.org/path", username_version = "2", password_version = "7" }
  }
  expect_failures = [var.mail]
}

run "cinepolis_only" {
  command = plan
  variables {
    enable_cinemark  = false
    enable_cinepolis = true
  }
  assert {
    condition = alltrue([for container in [
      google_cloud_run_v2_service.viewer[0].template[0].containers[0],
      google_cloud_run_v2_job.worker[0].template[0].template[0].containers[0]
      ] : { for env in container.env : env.name => env.value } == {
      SUSCINE_ENABLE_CINEMARK  = "false"
      SUSCINE_ENABLE_CINEPOLIS = "true"
      }
    ])
    error_message = "The viewer and worker must use the same chain flags without email."
  }
}

run "every_half_hour" {
  command = plan
  variables {
    enable_worker_egress    = true
    enable_schedule         = true
    worker_interval_minutes = 30
  }
  assert {
    condition = (
      google_cloud_scheduler_job.worker[0].schedule == "0,30 * * * *" &&
      google_cloud_scheduler_job.worker[0].name == "scin-prod-hourly" &&
      !google_cloud_scheduler_job.worker[0].paused &&
      google_cloud_run_v2_job.worker[0].template[0].template[0].containers[0].args == tolist(["worker", "--once", "--firestore-project", var.project_id])
    )
    error_message = "Start the same single-cycle worker at minutes 00 and 30."
  }
}

run "two_hours_while_paused" {
  command = plan
  variables {
    worker_interval_minutes = 120
  }
  assert {
    condition = (
      google_cloud_scheduler_job.worker[0].schedule == "0 */2 * * *" &&
      google_cloud_scheduler_job.worker[0].paused &&
      length(google_cloud_run_v2_job_iam_member.scheduler) == 0
    )
    error_message = "Changing the interval must leave a paused schedule paused."
  }
}

run "once_daily" {
  command = plan
  variables {
    worker_interval_minutes = 1440
  }
  assert {
    condition     = google_cloud_scheduler_job.worker[0].schedule == "0 0 * * *"
    error_message = "Run daily at midnight UTC."
  }
}

run "reject_short_interval" {
  command = plan
  variables {
    worker_interval_minutes = 5
  }
  expect_failures = [var.worker_interval_minutes]
}

run "reject_uneven_interval" {
  command = plan
  variables {
    worker_interval_minutes = 90
  }
  expect_failures = [var.worker_interval_minutes]
}

run "custom_worker_limits" {
  command = plan
  variables {
    enable_worker_egress  = true
    worker_max_requests   = 350
    worker_lookahead_days = 3
  }
  assert {
    condition = google_cloud_run_v2_job.worker[0].template[0].template[0].containers[0].args == tolist([
      "worker", "--once", "--firestore-project", var.project_id, "--max-requests", "350", "--days", "3"
    ])
    error_message = "Set both limits on the worker only."
  }
}

run "reject_invalid_limits" {
  command = plan
  variables {
    worker_max_requests   = 0
    worker_lookahead_days = 15
  }
  expect_failures = [var.worker_max_requests, var.worker_lookahead_days]
}

run "reject_fractional_limits" {
  command = plan
  variables {
    worker_max_requests   = 3.5
    worker_lookahead_days = 1.5
  }
  expect_failures = [var.worker_max_requests, var.worker_lookahead_days]
}

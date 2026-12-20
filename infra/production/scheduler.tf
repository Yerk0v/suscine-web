variable "enable_schedule" {
  description = "Allow hourly collection after the manual trial."
  type        = bool
  default     = false
  nullable    = false

  validation {
    condition     = !var.enable_schedule || (var.image_digest != null && var.enable_worker_egress)
    error_message = "Scheduled collection requires a worker image and dedicated egress."
  }
}

locals {
  scheduler_account = "${module.names.identity}-scheduler@${var.project_id}.iam.gserviceaccount.com"
}

resource "google_project_service" "scheduler" {
  count              = var.image_digest == null ? 0 : 1
  project            = var.project_id
  service            = "cloudscheduler.googleapis.com"
  disable_on_destroy = false
}

resource "google_cloud_run_v2_job_iam_member" "scheduler" {
  count    = var.enable_schedule && var.image_digest != null ? 1 : 0
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_job.worker[0].name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${local.scheduler_account}"
}

resource "google_cloud_scheduler_job" "worker" {
  count   = var.image_digest == null ? 0 : 1
  project = var.project_id
  name    = "${module.names.prefix}-hourly"
  # Scheduler is available in São Paulo. The target job stays in the app region.
  region    = "southamerica-east1"
  schedule  = "0 * * * *"
  time_zone = "Etc/UTC"
  paused    = !var.enable_schedule

  # Scheduler omits a zero-only retry_config on read. Its default is no retries.
  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/projects/${var.project_id}/locations/${var.region}/jobs/${google_cloud_run_v2_job.worker[0].name}:run"
    headers     = { "Content-Type" = "application/json" }
    body        = base64encode("{}")

    oauth_token {
      service_account_email = local.scheduler_account
    }
  }

  depends_on = [google_project_service.scheduler, google_cloud_run_v2_job_iam_member.scheduler]
}

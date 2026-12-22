variable "public_viewer" {
  description = "Allow unauthenticated HTTPS access to the viewer after a private rollout."
  type        = bool
  default     = false
  nullable    = false
}

variable "image_digest" {
  description = "Published Suscine image digest. Leave unset until the first image exists."
  type        = string
  default     = null

  validation {
    condition     = var.image_digest == null || can(regex("^sha256:[0-9a-f]{64}$", var.image_digest))
    error_message = "Use the sha256 digest only, without an image name or tag."
  }
}

variable "enable_cinemark" {
  description = "Offer Cinemark alerts and check confirmed subscriptions."
  type        = bool
  default     = true
  nullable    = false
}

variable "enable_cinepolis" {
  description = "Offer Cinépolis alerts and check confirmed subscriptions."
  type        = bool
  default     = false
  nullable    = false
}

variable "worker_max_requests" {
  description = "Browser request budget per chain per worker cycle."
  type        = number
  default     = 1000
  nullable    = false

  validation {
    condition     = var.worker_max_requests >= 1 && floor(var.worker_max_requests) == var.worker_max_requests
    error_message = "Use a positive whole number for the request budget."
  }
}

variable "worker_lookahead_days" {
  description = "Days including today for any-date subscriptions."
  type        = number
  default     = 7
  nullable    = false

  validation {
    condition     = contains(range(1, 15), var.worker_lookahead_days)
    error_message = "Choose a lookahead of 1 to 14 days."
  }
}

locals {
  runtime_settings = merge(local.mail_settings, {
    SUSCINE_ENABLE_CINEMARK  = tostring(var.enable_cinemark)
    SUSCINE_ENABLE_CINEPOLIS = tostring(var.enable_cinepolis)
  })
  release_image = var.image_digest == null ? null : "${local.image}@${var.image_digest}"
}

resource "google_project_service" "run" {
  count              = var.image_digest == null ? 0 : 1
  project            = var.project_id
  service            = "run.googleapis.com"
  disable_on_destroy = false
}

resource "google_cloud_run_v2_service" "viewer" {
  count                = var.image_digest == null ? 0 : 1
  project              = var.project_id
  location             = var.region
  name                 = "${module.names.prefix}-web"
  invoker_iam_disabled = var.public_viewer
  deletion_protection  = true

  scaling {
    min_instance_count = 0
    max_instance_count = 2
  }

  template {
    service_account = "${module.names.identity}-web@${var.project_id}.iam.gserviceaccount.com"

    containers {
      image   = local.release_image
      command = ["suscine"]
      args    = concat(["serve", "--cloud", "--bind", "0.0.0.0", "--firestore-project", var.project_id], var.mail == null ? [] : ["--email"])

      dynamic "env" {
        for_each = local.runtime_settings
        content {
          name  = env.key
          value = env.value
        }
      }

      dynamic "env" {
        for_each = local.mail_versions
        content {
          name = env.key
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.smtp[env.key].secret_id
              version = env.value
            }
          }
        }
      }

      ports {
        container_port = 8080
      }

      resources {
        limits   = { cpu = "1", memory = "512Mi" }
        cpu_idle = true
      }

      startup_probe {
        period_seconds    = 5
        timeout_seconds   = 4
        failure_threshold = 12
        http_get {
          path = "/readyz"
          port = 8080
        }
      }
    }
  }

  depends_on = [
    google_project_service.run,
    google_project_iam_member.runtime["web"],
    google_secret_manager_secret_iam_member.viewer,
  ]
}

resource "google_cloud_run_v2_job" "worker" {
  count               = var.image_digest == null ? 0 : 1
  project             = var.project_id
  location            = var.region
  name                = "${module.names.prefix}-worker"
  deletion_protection = true

  template {
    task_count  = 1
    parallelism = 1

    template {
      service_account = "${module.names.identity}-worker@${var.project_id}.iam.gserviceaccount.com"
      max_retries     = 0
      timeout         = "900s"

      dynamic "vpc_access" {
        for_each = google_compute_subnetwork.worker
        content {
          egress = "ALL_TRAFFIC"
          network_interfaces {
            network    = google_compute_network.worker[0].name
            subnetwork = vpc_access.value.name
          }
        }
      }

      # Keep the image entrypoint so Chromium has a virtual display.
      containers {
        image = local.release_image
        args = concat(
          ["worker", var.enable_worker_egress ? "--once" : "--plan", "--firestore-project", var.project_id],
          # Preserve the existing job when the CLI defaults are selected.
          var.worker_max_requests == 1000 ? [] : ["--max-requests", tostring(var.worker_max_requests)],
          var.worker_lookahead_days == 7 ? [] : ["--days", tostring(var.worker_lookahead_days)],
          var.enable_worker_egress && var.mail != null ? ["--send"] : []
        )

        dynamic "env" {
          for_each = local.runtime_settings
          content {
            name  = env.key
            value = env.value
          }
        }

        dynamic "env" {
          for_each = local.mail_versions
          content {
            name = env.key
            value_source {
              secret_key_ref {
                secret  = google_secret_manager_secret.smtp[env.key].secret_id
                version = env.value
              }
            }
          }
        }

        resources {
          limits = { cpu = "1", memory = "2Gi" }
        }
      }
    }
  }

  depends_on = [
    google_project_service.run,
    google_compute_router_nat.worker,
    google_project_iam_member.runtime["worker"],
    google_secret_manager_secret_iam_member.worker,
  ]
}

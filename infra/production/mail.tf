variable "mail" {
  description = "Opt into Gmail with a trusted HTTPS origin and existing Secret Manager version numbers."
  type = object({
    public_url       = string
    username_version = string
    password_version = string
  })
  default = null

  validation {
    condition = var.mail == null ? true : (
      var.image_digest != null &&
      can(regex("^https://([a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\\.)+[a-zA-Z]{2,63}/?$", var.mail.public_url)) &&
      can(regex("^[1-9][0-9]*$", var.mail.username_version)) &&
      can(regex("^[1-9][0-9]*$", var.mail.password_version))
    )
    error_message = "Mail requires an image, an HTTPS origin without a path and positive numeric secret versions."
  }
}

resource "google_project_service" "secrets" {
  count              = var.image_digest == null ? 0 : 1
  project            = var.project_id
  service            = "secretmanager.googleapis.com"
  disable_on_destroy = false
}

resource "google_secret_manager_secret" "smtp" {
  for_each = var.image_digest == null ? {} : {
    SMTP_USERNAME = "${module.names.prefix}-smtp-username"
    SMTP_PASSWORD = "${module.names.prefix}-smtp-password"
  }
  project             = var.project_id
  secret_id           = each.value
  deletion_protection = true

  replication {
    auto {}
  }

  depends_on = [google_project_service.secrets]
}

locals {
  mail_settings = var.mail == null ? {} : {
    SMTP_HOST          = "smtp.gmail.com"
    SMTP_PORT          = "587"
    SUSCINE_PUBLIC_URL = var.mail.public_url
  }
  mail_versions = var.mail == null || var.image_digest == null ? {} : {
    SMTP_USERNAME = var.mail.username_version
    SMTP_PASSWORD = var.mail.password_version
  }
}

resource "google_secret_manager_secret_iam_member" "viewer" {
  for_each  = local.mail_versions
  project   = var.project_id
  secret_id = google_secret_manager_secret.smtp[each.key].secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${module.names.identity}-web@${var.project_id}.iam.gserviceaccount.com"
}

resource "google_secret_manager_secret_iam_member" "worker" {
  for_each  = local.mail_versions
  project   = var.project_id
  secret_id = google_secret_manager_secret.smtp[each.key].secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${module.names.identity}-worker@${var.project_id}.iam.gserviceaccount.com"
}

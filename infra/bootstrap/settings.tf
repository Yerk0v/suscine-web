# Separate from the release pool so publishing an image never grants Terraform access.
variable "enable_github_settings" {
  type        = bool
  default     = false
  nullable    = false
  description = "Allow owner-approved settings changes for the existing production deployment."

  validation {
    condition     = !var.enable_github_settings || (var.environment == "prod" && var.project_id == "suscine-side-project" && var.enable_github_deployments)
    error_message = "Configure the protected Suscine production release workflow first."
  }
}

resource "google_service_account" "settings" {
  count        = var.enable_github_settings ? 1 : 0
  project      = var.project_id
  account_id   = "suscine-settings"
  display_name = "Suscine production settings"
  depends_on   = [google_project_service.identity]
}

resource "google_iam_workload_identity_pool" "settings" {
  count                     = var.enable_github_settings ? 1 : 0
  project                   = var.project_id
  workload_identity_pool_id = "suscine-settings"
  depends_on                = [google_project_service.identity]
}

resource "google_iam_workload_identity_pool_provider" "settings" {
  count                              = var.enable_github_settings ? 1 : 0
  project                            = var.project_id
  workload_identity_pool_id          = google_iam_workload_identity_pool.settings[0].workload_identity_pool_id
  workload_identity_pool_provider_id = "github-actions"
  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }
  attribute_mapping = {
    "google.subject"          = "assertion.sub"
    "attribute.repository_id" = "assertion.repository_id"
  }
  attribute_condition = join(" && ", [
    "assertion.repository_owner_id == '${local.owner_id}'",
    "assertion.repository_id == '${local.repository_id}'",
    "assertion.actor_id == '${local.owner_id}'",
    "assertion.event_name == 'workflow_dispatch'",
    "assertion.environment == 'production'",
    "assertion.ref.matches('^refs/tags/v[0-9]+[.][0-9]+[.][0-9]+$')",
    "assertion.workflow_ref == 'Yerk0v/suscine-web/.github/workflows/configure.yml@' + assertion.ref",
  ])
}

resource "google_service_account_iam_member" "settings" {
  count              = var.enable_github_settings ? 1 : 0
  service_account_id = google_service_account.settings[0].name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.settings[0].name}/attribute.repository_id/${local.repository_id}"
  depends_on         = [google_iam_workload_identity_pool_provider.settings]
}

locals {
  settings_member = var.enable_github_settings ? "serviceAccount:${google_service_account.settings[0].email}" : null
  settings_permissions = {
    # Cloud Scheduler only supports project-level grants.
    Project = [
      "cloudscheduler.jobs.pause", "cloudscheduler.jobs.update",
      "artifactregistry.repositories.get", "artifactregistry.repositories.getIamPolicy",
      "cloudscheduler.jobs.get", "compute.addresses.get", "compute.networks.get",
      "compute.routers.get", "compute.subnetworks.get",
      # Firestore uses databases.get for transactions. Terraform reads metadata.
      "datastore.databases.getMetadata",
      "resourcemanager.projects.get", "resourcemanager.projects.getIamPolicy",
      "run.jobs.get", "run.jobs.getIamPolicy", "run.operations.get", "run.services.get",
      "secretmanager.secrets.get", "secretmanager.secrets.getIamPolicy",
      "serviceusage.services.get", "serviceusage.services.list", "serviceusage.services.use",
    ]
    Runtime = [
      "run.jobs.setIamPolicy", "run.jobs.update", "run.services.update",
      "secretmanager.secrets.setIamPolicy", "artifactregistry.repositories.downloadArtifacts",
      "compute.subnetworks.use",
    ]
  }
}

resource "google_project_iam_custom_role" "settings" {
  for_each    = var.enable_github_settings ? local.settings_permissions : {}
  project     = var.project_id
  role_id     = "suscineSettings${each.key}"
  title       = "Suscine settings ${each.key}"
  permissions = each.value
}

resource "google_project_iam_member" "settings" {
  count   = var.enable_github_settings ? 1 : 0
  project = var.project_id
  role    = google_project_iam_custom_role.settings["Project"].name
  member  = local.settings_member
}

# Bind the runtime role to individual resources, never at project level.
resource "google_cloud_run_v2_service_iam_member" "settings" {
  count    = var.enable_github_settings ? 1 : 0
  project  = var.project_id
  location = var.region
  name     = "scin-prod-web"
  role     = google_project_iam_custom_role.settings["Runtime"].name
  member   = local.settings_member
}

resource "google_cloud_run_v2_job_iam_member" "settings" {
  count    = var.enable_github_settings ? 1 : 0
  project  = var.project_id
  location = var.region
  name     = "scin-prod-worker"
  role     = google_project_iam_custom_role.settings["Runtime"].name
  member   = local.settings_member
}

resource "google_secret_manager_secret_iam_member" "settings" {
  for_each  = var.enable_github_settings ? toset(["scin-prod-smtp-username", "scin-prod-smtp-password"]) : toset([])
  project   = var.project_id
  secret_id = each.key
  role      = google_project_iam_custom_role.settings["Runtime"].name
  member    = local.settings_member
}

resource "google_artifact_registry_repository_iam_member" "settings" {
  count      = var.enable_github_settings ? 1 : 0
  project    = var.project_id
  location   = var.region
  repository = "scin-prod"
  role       = google_project_iam_custom_role.settings["Runtime"].name
  member     = local.settings_member
}

resource "google_compute_subnetwork_iam_member" "settings" {
  count      = var.enable_github_settings ? 1 : 0
  project    = var.project_id
  region     = var.region
  subnetwork = "scin-prod-worker"
  role       = google_project_iam_custom_role.settings["Runtime"].name
  member     = local.settings_member
}

resource "google_service_account_iam_member" "settings_act_as" {
  for_each           = var.enable_github_settings ? toset(["web", "worker", "scheduler"]) : toset([])
  service_account_id = google_service_account.suscine[each.key].name
  role               = "roles/iam.serviceAccountUser"
  member             = local.settings_member
}

resource "google_storage_bucket_iam_member" "settings" {
  count  = var.enable_github_settings ? 1 : 0
  bucket = google_storage_bucket.state["current"].name
  role   = "roles/storage.objectAdmin"
  member = local.settings_member
  condition {
    title      = "production-state-and-lock"
    expression = "resource.name == 'projects/_/buckets/scin-prod-tfstate' || resource.name.startsWith('projects/_/buckets/scin-prod-tfstate/objects/suscine/production/')"
  }
}

output "settings_provider" {
  value = one(google_iam_workload_identity_pool_provider.settings[*].name)
}

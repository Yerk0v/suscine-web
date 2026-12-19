variable "enable_github_deployments" {
  description = "Enable only after protecting the GitHub production environment and release tags."
  type        = bool
  default     = false
  nullable    = false

  validation {
    condition     = !var.enable_github_deployments || var.environment == "prod"
    error_message = "The release workflow is production only."
  }
}

locals {
  # Immutable GitHub IDs for Yerk0v/suscine-web. Review trust after a transfer.
  repository_id = "1495682712"
  owner_id      = "71664180"
  accounts = {
    deployer  = "Suscine release deployment"
    web       = "Suscine web service"
    worker    = "Suscine collection worker"
    scheduler = "Suscine scheduled invocation"
  }
}

resource "google_project_service" "identity" {
  for_each = toset([
    "cloudresourcemanager.googleapis.com",
    "iam.googleapis.com",
    "iamcredentials.googleapis.com",
    "sts.googleapis.com",
  ])

  project            = var.project_id
  service            = each.key
  disable_on_destroy = false
}

resource "google_service_account" "suscine" {
  for_each = local.accounts

  project      = var.project_id
  account_id   = "${module.names.identity}-${each.key}"
  display_name = each.value

  depends_on = [google_project_service.identity]
}

resource "google_iam_workload_identity_pool" "github" {
  project                   = var.project_id
  workload_identity_pool_id = "${module.names.identity}-releases"
  display_name              = "Suscine GitHub releases"

  depends_on = [google_project_service.identity]
}

resource "google_iam_workload_identity_pool_provider" "github" {
  project                            = var.project_id
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "github-actions"
  disabled                           = !var.enable_github_deployments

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
    "assertion.event_name == 'release'",
    "assertion.environment == 'production'",
    "assertion.ref.matches('^refs/tags/v[0-9]+[.][0-9]+[.][0-9]+$')",
    "assertion.workflow_ref == 'Yerk0v/suscine-web/.github/workflows/deploy.yml@' + assertion.ref",
  ])
}

resource "google_service_account_iam_member" "github_deployer" {
  count = var.enable_github_deployments ? 1 : 0

  service_account_id = google_service_account.suscine["deployer"].name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.github.name}/attribute.repository_id/${local.repository_id}"

  depends_on = [google_iam_workload_identity_pool_provider.github]
}

output "github_provider" {
  description = "Full workload identity provider name for the future release workflow."
  value       = google_iam_workload_identity_pool_provider.github.name
}

output "service_accounts" {
  description = "Service account emails for resource-level grants and release configuration."
  value       = { for role, account in google_service_account.suscine : role => account.email }
}

variable "project_id" {
  type = string
}

variable "environment" {
  type = string

  validation {
    condition     = contains(["dev", "prod"], var.environment)
    error_message = "Choose dev or prod."
  }

  validation {
    condition     = var.project_id != "suscine-side-project" || var.environment == "prod"
    error_message = "Use a separate project for development."
  }
}

locals {
  prefix = "scin-${var.environment}"
  # The first production bootstrap already owns these identities and state.
  original = var.project_id == "suscine-side-project"
}

output "prefix" {
  value = local.prefix
}

output "identity" {
  value = local.original ? "suscine" : local.prefix
}

output "buckets" {
  value = merge(
    { current = "${local.prefix}-tfstate" },
    local.original ? { previous = "${var.project_id}-suscine-tfstate" } : {}
  )
}

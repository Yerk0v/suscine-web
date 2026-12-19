terraform {
  required_version = ">= 1.11, < 2.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 8.0"
    }
  }

  backend "gcs" {
    prefix = "suscine/bootstrap"
  }
}

variable "project_id" {
  description = "Existing Google Cloud project that owns the state bucket."
  type        = string
  nullable    = false

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{4,28}[a-z0-9]$", var.project_id))
    error_message = "Enter a project ID with 6 to 30 lowercase letters, digits or hyphens. Start with a letter and end with a letter or digit."
  }
}

variable "region" {
  description = "Location for the state bucket. Choose before creating it."
  type        = string
  default     = "southamerica-west1"
  nullable    = false
}

variable "environment" {
  description = "Use a separate project and backend for each environment."
  type        = string
  default     = "prod"
  nullable    = false
}

module "names" {
  source      = "../names"
  project_id  = var.project_id
  environment = var.environment
}

provider "google" {
  project = var.project_id
  region  = var.region
}

# Preserve the live bucket while both Terraform backends move to the short name.
moved {
  from = google_storage_bucket.state
  to   = google_storage_bucket.state["previous"]
}

resource "google_storage_bucket" "state" {
  for_each = module.names.buckets

  name                        = each.value
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = false

  versioning {
    enabled = true
  }

  lifecycle {
    prevent_destroy = true
  }
}

output "state_bucket" {
  description = "GCS backend bucket shared by the bootstrap and production roots."
  value       = google_storage_bucket.state["current"].name
}

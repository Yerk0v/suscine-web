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

provider "google" {
  project = var.project_id
  region  = var.region
}

resource "google_storage_bucket" "state" {
  name                        = "${var.project_id}-suscine-tfstate"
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
  value       = google_storage_bucket.state.name
}

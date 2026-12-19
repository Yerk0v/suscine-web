variable "project_id" {
  description = "Google Cloud project containing the Suscine bootstrap accounts."
  type        = string
  nullable    = false

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{4,28}[a-z0-9]$", var.project_id))
    error_message = "Enter the project ID used for bootstrap."
  }
}

variable "region" {
  description = "Region for Artifact Registry, Firestore and Cloud Run."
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

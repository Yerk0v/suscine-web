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
  description = "Region for the Docker repository and future Cloud Run resources."
  type        = string
  default     = "southamerica-west1"
  nullable    = false
}

provider "google" {
  project = var.project_id
  region  = var.region
}

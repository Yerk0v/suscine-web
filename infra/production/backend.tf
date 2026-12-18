terraform {
  required_version = ">= 1.11, < 2.0"

  backend "gcs" {
    prefix = "suscine/production"
  }
}

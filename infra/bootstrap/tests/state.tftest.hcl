mock_provider "google" {}

variables {
  project_id = "demo-cinema"
}

run "private_versioned_bucket" {
  command = plan

  assert {
    condition     = output.state_bucket == "demo-cinema-suscine-tfstate"
    error_message = "The bucket name must be scoped to the selected project."
  }

  assert {
    condition     = lower(google_storage_bucket.state.location) == "southamerica-west1"
    error_message = "Use Santiago by default."
  }

  assert {
    condition = (
      google_storage_bucket.state.public_access_prevention == "enforced" &&
      google_storage_bucket.state.uniform_bucket_level_access &&
      google_storage_bucket.state.versioning[0].enabled &&
      !google_storage_bucket.state.force_destroy
    )
    error_message = "Require private, versioned state and protect nonempty buckets."
  }
}

run "reject_project_number" {
  command = plan
  variables {
    project_id = "123456789012"
  }
  expect_failures = [var.project_id]
}

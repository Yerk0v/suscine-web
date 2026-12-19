mock_provider "google" {}

variables {
  project_id = "demo-cinema"
}

run "private_versioned_bucket" {
  command = plan

  assert {
    condition     = output.state_bucket == "scin-prod-tfstate"
    error_message = "The bucket name must be scoped to the selected environment."
  }

  assert {
    condition     = lower(google_storage_bucket.state["current"].location) == "southamerica-west1"
    error_message = "Use Santiago by default."
  }

  assert {
    condition = (
      google_storage_bucket.state["current"].public_access_prevention == "enforced" &&
      google_storage_bucket.state["current"].uniform_bucket_level_access &&
      google_storage_bucket.state["current"].versioning[0].enabled &&
      !google_storage_bucket.state["current"].force_destroy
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

run "preserve_existing_production" {
  command = plan
  variables {
    project_id = "suscine-side-project"
  }
  assert {
    condition = (
      google_storage_bucket.state["previous"].name == "suscine-side-project-suscine-tfstate" &&
      output.state_bucket == "scin-prod-tfstate" &&
      google_iam_workload_identity_pool.github.workload_identity_pool_id == "suscine-releases" &&
      alltrue([for role, account in google_service_account.suscine : account.account_id == "suscine-${role}"])
    )
    error_message = "Preserve the original production bucket and identities during migration."
  }
}

run "development" {
  command = plan
  variables {
    environment = "dev"
  }
  assert {
    condition = (
      length(google_storage_bucket.state) == 1 &&
      output.state_bucket == "scin-dev-tfstate" &&
      google_service_account.suscine["worker"].account_id == "scin-dev-worker"
    )
    error_message = "Keep development resources separate."
  }
}

run "reject_development_release" {
  command = plan
  variables {
    environment               = "dev"
    enable_github_deployments = true
  }
  expect_failures = [var.enable_github_deployments]
}

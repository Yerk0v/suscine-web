mock_provider "google" {}

variables {
  project_id                = "suscine-side-project"
  enable_github_deployments = true
}

run "opt_in_only" {
  command = plan
  assert {
    condition = (
      length(google_iam_workload_identity_pool.settings) == 0 &&
      length(google_service_account.settings) == 0 &&
      length(google_project_iam_custom_role.settings) == 0
    )
    error_message = "Publishing images alone must grant no settings access."
  }
}

run "production_settings" {
  command = plan
  variables {
    enable_github_settings = true
  }
  assert {
    condition = toset([
      for permission in google_project_iam_custom_role.settings["Project"].permissions :
      permission if startswith(permission, "datastore.")
    ]) == toset(["datastore.databases.getMetadata"])
    error_message = "Terraform needs Firestore database metadata only, without transaction or document permissions."
  }
  assert {
    condition = (
      google_iam_workload_identity_pool.settings[0].workload_identity_pool_id != google_iam_workload_identity_pool.github.workload_identity_pool_id &&
      google_iam_workload_identity_pool_provider.settings[0].attribute_condition == join(" && ", [
        "assertion.repository_owner_id == '71664180'",
        "assertion.repository_id == '1495682712'",
        "assertion.actor_id == '71664180'",
        "assertion.event_name == 'workflow_dispatch'",
        "assertion.environment == 'production'",
        "assertion.ref.matches('^refs/tags/v[0-9]+[.][0-9]+[.][0-9]+$')",
        "assertion.workflow_ref == 'Yerk0v/suscine-web/.github/workflows/configure.yml@' + assertion.ref",
      ]) &&
      !contains(keys(google_service_account_iam_member.settings_act_as), "deployer") &&
      !contains(google_project_iam_custom_role.settings["Project"].permissions, "run.jobs.update") &&
      !contains(google_project_iam_custom_role.settings["Runtime"].permissions, "secretmanager.versions.access") &&
      strcontains(google_storage_bucket_iam_member.settings[0].condition[0].expression, "/objects/suscine/production/")
    )
    error_message = "Isolate settings from image deployment, bootstrap state and secret payloads."
  }
}

run "reject_other_projects" {
  command = plan
  variables {
    project_id             = "demo-cinema"
    enable_github_settings = true
  }
  expect_failures = [var.enable_github_settings]
}

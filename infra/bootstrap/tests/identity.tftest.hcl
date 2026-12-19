mock_provider "google" {}

variables {
  project_id = "demo-cinema"
}

run "disabled_until_review" {
  command = plan

  assert {
    condition = (
      google_iam_workload_identity_pool_provider.github.disabled &&
      length(google_service_account_iam_member.github_deployer) == 0
    )
    error_message = "A default bootstrap must leave GitHub federation disabled and unbound."
  }

  assert {
    condition = toset([for account in google_service_account.suscine : account.account_id]) == toset([
      "scin-prod-deployer", "scin-prod-scheduler", "scin-prod-web", "scin-prod-worker"
    ])
    error_message = "Use separate deployer, scheduler, web and worker accounts."
  }

  assert {
    condition     = alltrue([for api in google_project_service.identity : !api.disable_on_destroy])
    error_message = "Removing bootstrap resources must not turn off shared APIs."
  }
}

run "only_release_workflow_can_impersonate_deployer" {
  command = plan

  variables {
    enable_github_deployments = true
  }

  override_resource {
    target          = google_iam_workload_identity_pool.github
    override_during = plan
    values = {
      name = "projects/123456789012/locations/global/workloadIdentityPools/scin-prod-releases"
    }
  }

  override_resource {
    target          = google_service_account.suscine["deployer"]
    override_during = plan
    values = {
      name = "projects/demo-cinema/serviceAccounts/scin-prod-deployer@demo-cinema.iam.gserviceaccount.com"
    }
  }

  assert {
    condition = (
      !google_iam_workload_identity_pool_provider.github.disabled &&
      google_iam_workload_identity_pool_provider.github.oidc[0].issuer_uri == "https://token.actions.githubusercontent.com" &&
      google_iam_workload_identity_pool_provider.github.attribute_mapping["attribute.repository_id"] == "assertion.repository_id" &&
      google_iam_workload_identity_pool_provider.github.attribute_condition == join(" && ", [
        "assertion.repository_owner_id == '71664180'",
        "assertion.repository_id == '1495682712'",
        "assertion.event_name == 'release'",
        "assertion.environment == 'production'",
        "assertion.ref.matches('^refs/tags/v[0-9]+[.][0-9]+[.][0-9]+$')",
        "assertion.workflow_ref == 'Yerk0v/suscine-web/.github/workflows/deploy.yml@' + assertion.ref",
      ])
    )
    error_message = "Require the reviewed GitHub issuer, repository, environment, event, tag and workflow."
  }

  assert {
    condition = (
      length(google_service_account_iam_member.github_deployer) == 1 &&
      google_service_account_iam_member.github_deployer[0].role == "roles/iam.workloadIdentityUser" &&
      google_service_account_iam_member.github_deployer[0].service_account_id == "projects/demo-cinema/serviceAccounts/scin-prod-deployer@demo-cinema.iam.gserviceaccount.com" &&
      google_service_account_iam_member.github_deployer[0].member == "principalSet://iam.googleapis.com/projects/123456789012/locations/global/workloadIdentityPools/scin-prod-releases/attribute.repository_id/1495682712"
    )
    error_message = "Bind only the Suscine repository to the deployer."
  }
}

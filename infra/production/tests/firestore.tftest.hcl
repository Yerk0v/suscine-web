mock_provider "google" {}

variables {
  project_id = "demo-cinema"
}

run "protected_database" {
  command = plan

  assert {
    condition = (
      google_project_service.firestore.service == "firestore.googleapis.com" &&
      !google_project_service.firestore.disable_on_destroy &&
      google_firestore_database.app.name == "(default)" &&
      google_firestore_database.app.type == "FIRESTORE_NATIVE" &&
      google_firestore_database.app.location_id == "southamerica-west1" &&
      google_firestore_database.app.delete_protection_state == "DELETE_PROTECTION_ENABLED" &&
      google_firestore_database.app.deletion_policy == "PREVENT"
    )
    error_message = "Protect the default Native database in Santiago."
  }
}

run "limit_database_access" {
  command = plan

  variables {
    project_id = "other-cinema"
    region     = "us-central1"
  }

  assert {
    condition = (
      google_firestore_database.app.location_id == "us-central1" &&
      google_firestore_database.app.project == "other-cinema" &&
      toset(keys(google_project_iam_member.runtime)) == toset(["web", "worker"]) &&
      alltrue([for name, grant in google_project_iam_member.runtime :
        grant.project == "other-cinema" &&
        grant.member == "serviceAccount:scin-prod-${name}@other-cinema.iam.gserviceaccount.com" &&
        grant.role == "roles/datastore.user" &&
        one(grant.condition).expression == "resource.name == 'projects/other-cinema/databases/(default)'"
      ])
    )
    error_message = "Restrict runtime grants to the application's database."
  }
}

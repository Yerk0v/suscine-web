resource "google_project_service" "firestore" {
  project            = var.project_id
  service            = "firestore.googleapis.com"
  disable_on_destroy = false
}

resource "google_firestore_database" "app" {
  project                 = var.project_id
  name                    = "(default)"
  location_id             = var.region
  type                    = "FIRESTORE_NATIVE"
  delete_protection_state = "DELETE_PROTECTION_ENABLED"
  deletion_policy         = "PREVENT"

  depends_on = [google_project_service.firestore]
}

resource "google_project_iam_member" "runtime" {
  for_each = toset(["web", "worker"])
  project  = var.project_id
  role     = "roles/datastore.user"
  member   = "serviceAccount:${module.names.identity}-${each.key}@${var.project_id}.iam.gserviceaccount.com"

  condition {
    title      = "${module.names.prefix}-database"
    expression = "resource.name == 'projects/${var.project_id}/databases/${google_firestore_database.app.name}'"
  }
}

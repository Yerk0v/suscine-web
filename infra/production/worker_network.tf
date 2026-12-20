variable "enable_worker_egress" {
  description = "Reserve a regional IPv4 address for the worker and allow collection."
  type        = bool
  default     = false
  nullable    = false

  validation {
    condition     = !var.enable_worker_egress || var.image_digest != null
    error_message = "Publish and select a worker image before provisioning its network."
  }
}

resource "google_project_service" "compute" {
  count              = var.enable_worker_egress ? 1 : 0
  project            = var.project_id
  service            = "compute.googleapis.com"
  disable_on_destroy = false
}

resource "google_compute_network" "worker" {
  count                   = var.enable_worker_egress ? 1 : 0
  project                 = var.project_id
  name                    = "${module.names.prefix}-worker"
  auto_create_subnetworks = false

  depends_on = [google_project_service.compute]
}

resource "google_compute_subnetwork" "worker" {
  count         = var.enable_worker_egress ? 1 : 0
  project       = var.project_id
  name          = "${module.names.prefix}-worker"
  region        = var.region
  network       = google_compute_network.worker[0].id
  ip_cidr_range = "10.190.20.0/26"
}

resource "google_compute_router" "worker" {
  count   = var.enable_worker_egress ? 1 : 0
  project = var.project_id
  name    = "${module.names.prefix}-worker"
  region  = var.region
  network = google_compute_network.worker[0].id
}

resource "google_compute_address" "worker" {
  count        = var.enable_worker_egress ? 1 : 0
  project      = var.project_id
  name         = "${module.names.prefix}-worker"
  region       = var.region
  address_type = "EXTERNAL"
  ip_version   = "IPV4"

  depends_on = [google_project_service.compute]
}

resource "google_compute_router_nat" "worker" {
  count                              = var.enable_worker_egress ? 1 : 0
  project                            = var.project_id
  name                               = "${module.names.prefix}-worker"
  region                             = var.region
  router                             = google_compute_router.worker[0].name
  nat_ip_allocate_option             = "MANUAL_ONLY"
  nat_ips                            = [google_compute_address.worker[0].self_link]
  source_subnetwork_ip_ranges_to_nat = "LIST_OF_SUBNETWORKS"

  subnetwork {
    name                    = google_compute_subnetwork.worker[0].id
    source_ip_ranges_to_nat = ["PRIMARY_IP_RANGE"]
  }
}

output "worker_egress_ip" {
  description = "Reserved outbound IPv4 address for the Cloud Run job."
  value       = one(google_compute_address.worker[*].address)
}

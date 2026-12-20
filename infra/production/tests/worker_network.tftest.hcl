mock_provider "google" {}

variables {
  project_id   = "demo-cinema"
  image_digest = "sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
}

run "plan_only_without_egress" {
  command = plan
  variables {
    mail = { public_url = "https://alerts.example.org", username_version = "2", password_version = "7" }
  }

  assert {
    condition = (
      length(google_project_service.compute) == 0 &&
      length(google_compute_network.worker) == 0 &&
      length(google_compute_router_nat.worker) == 0 &&
      length(google_compute_address.worker) == 0 &&
      output.worker_egress_ip == null &&
      length(google_cloud_run_v2_job.worker[0].template[0].template[0].vpc_access) == 0 &&
      google_cloud_run_v2_job.worker[0].template[0].template[0].containers[0].args == tolist(["worker", "--plan", "--firestore-project", var.project_id])
    )
    error_message = "No network costs or collection by default, even with mail configured."
  }
}

run "worker_only" {
  command = plan
  variables {
    enable_worker_egress = true
    environment          = "dev"
  }

  assert {
    condition = (
      !google_compute_network.worker[0].auto_create_subnetworks &&
      google_compute_subnetwork.worker[0].ip_cidr_range == "10.190.20.0/26" &&
      google_compute_subnetwork.worker[0].region == var.region &&
      google_compute_address.worker[0].region == var.region &&
      google_compute_address.worker[0].address_type == "EXTERNAL" &&
      google_compute_router_nat.worker[0].nat_ip_allocate_option == "MANUAL_ONLY" &&
      google_compute_router_nat.worker[0].source_subnetwork_ip_ranges_to_nat == "LIST_OF_SUBNETWORKS" &&
      google_compute_router_nat.worker[0].router == "scin-dev-worker"
    )
    error_message = "Reserve one regional address and scope NAT to the worker subnet."
  }
  assert {
    condition = (
      length(google_cloud_run_v2_service.viewer[0].template[0].vpc_access) == 0 &&
      google_cloud_run_v2_job.worker[0].template[0].template[0].vpc_access[0].egress == "ALL_TRAFFIC" &&
      google_cloud_run_v2_job.worker[0].template[0].template[0].vpc_access[0].network_interfaces[0].subnetwork == "scin-dev-worker" &&
      google_cloud_run_v2_job.worker[0].template[0].template[0].containers[0].args == tolist(["worker", "--once", "--firestore-project", var.project_id]) &&
      google_cloud_scheduler_job.worker[0].paused
    )
    error_message = "Attach only the manual worker and keep delivery and scheduling off."
  }
}

run "reject_shared_egress_schedule" {
  command = plan
  variables {
    enable_schedule = true
  }
  expect_failures = [var.enable_schedule]
}

run "reject_egress_before_publication" {
  command = plan
  variables {
    image_digest         = null
    enable_worker_egress = true
  }
  expect_failures = [var.enable_worker_egress]
}

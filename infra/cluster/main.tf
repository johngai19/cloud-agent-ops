# GKE 集群（第 8 章）：单区 Standard 集群，版本走通道不写死小版本，
# 节点运行时为 containerd 2.x。节点池开自动扩缩与自动修复。
terraform {
  required_version = ">= 1.17, < 2.0"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 7.0"
    }
  }
}

variable "project_id" {
  type = string
}

variable "location" {
  type    = string
  default = "asia-east2-a"
}

variable "network_id" {
  type = string
}

variable "subnetwork_id" {
  type = string
}

resource "google_container_cluster" "this" {
  project  = var.project_id
  name     = "cloud-ops-gke"
  location = var.location

  network    = var.network_id
  subnetwork = var.subnetwork_id

  release_channel {
    channel = "REGULAR"
  }

  remove_default_node_pool = true
  initial_node_count       = 1

  workload_identity_config {
    workload_pool = "${var.project_id}.svc.id.goog"
  }

  ip_allocation_policy {
    cluster_secondary_range_name  = "pods"
    services_secondary_range_name = "services"
  }

  resource_labels = {
    team     = "platform"
    env      = "prod"
    workload = "agent"
    book     = "cloud-agent-ops"
  }
}

resource "google_container_node_pool" "default" {
  project  = var.project_id
  cluster  = google_container_cluster.this.name
  location = var.location
  name     = "default-pool"

  autoscaling {
    min_node_count = 1
    max_node_count = 3
  }

  management {
    auto_repair  = true
    auto_upgrade = true
  }

  node_config {
    machine_type = "e2-small"
    disk_size_gb = 30
    disk_type    = "pd-balanced"
    oauth_scopes = ["https://www.googleapis.com/auth/cloud-platform"]
    labels = {
      team     = "platform"
      env      = "prod"
      workload = "agent"
    }
    workload_metadata_config {
      mode = "GKE_METADATA"
    }
  }
}

output "cluster_name" {
  value = google_container_cluster.this.name
}

output "endpoint" {
  value = google_container_cluster.this.endpoint
}

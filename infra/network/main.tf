# 网络（第 5 章）：自定义 VPC、单区域子网、最小入站规则。
# 工具调用的出口目的地在应用层以白名单控制（agent/tools.py），
# 网络层只给出网的默认路径与云内服务的私网接入。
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

variable "region" {
  type    = string
  default = "asia-east2"
}

resource "google_compute_network" "this" {
  project                 = var.project_id
  name                    = "cloud-ops-vpc"
  auto_create_subnetworks = false
  routing_mode            = "REGIONAL"
}

resource "google_compute_subnetwork" "this" {
  project       = var.project_id
  name          = "cloud-ops-asia-east2"
  region        = var.region
  network       = google_compute_network.this.id
  ip_cidr_range = "10.10.0.0/24"

  private_ip_google_access = true

  secondary_ip_range {
    range_name    = "pods"
    ip_cidr_range = "10.11.0.0/16"
  }
  secondary_ip_range {
    range_name    = "services"
    ip_cidr_range = "10.12.0.0/20"
  }
}

resource "google_compute_firewall" "deny_all_ingress" {
  project     = var.project_id
  name        = "cloud-ops-deny-all-ingress"
  network     = google_compute_network.this.name
  priority    = 65534
  direction   = "INGRESS"
  source_ranges = ["0.0.0.0/0"]
  deny {
    protocol = "all"
  }
}

resource "google_compute_firewall" "allow_iap_ssh" {
  project       = var.project_id
  name          = "cloud-ops-allow-iap-ssh"
  network       = google_compute_network.this.name
  priority      = 1000
  direction     = "INGRESS"
  source_ranges = ["35.235.240.0/20"] # IAP TCP 转发段
  target_tags   = ["cloud-ops-vm"]
  allow {
    protocol = "tcp"
    ports    = ["22"]
  }
}

output "network_id" {
  value = google_compute_network.this.id
}

output "subnetwork_id" {
  value = google_compute_subnetwork.this.id
}

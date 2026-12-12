# 虚拟机形态的实例（第 6 章）：机型由变量给出，三档对照共用本模块，
# 档位与价格口径见实测清单 G-05。默认档为成本档 e2-small。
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

variable "zone" {
  type    = string
  default = "asia-east2-a"
}

variable "machine_type" {
  type        = string
  default     = "e2-small"
  description = "实测三档：e2-medium、n4-standard-2、c4-standard-2。"
}

variable "network_id" {
  type = string
}

variable "subnetwork_id" {
  type = string
}

variable "service_account_email" {
  type = string
}

resource "google_compute_address" "this" {
  project = var.project_id
  name    = "cloud-ops-vm-ip"
  region  = trimsuffix(var.zone, "-a")
}

resource "google_compute_instance" "this" {
  project      = var.project_id
  name         = "cloud-ops-agent-vm"
  zone         = var.zone
  machine_type = var.machine_type
  tags         = ["cloud-ops-vm"]

  labels = {
    team     = "platform"
    env      = "prod"
    workload = "agent"
    book     = "cloud-agent-ops"
  }

  boot_disk {
    initialize_params {
      image = "debian-cloud/debian-13"
      size  = 30
      type  = "pd-balanced"
    }
  }

  network_interface {
    network    = var.network_id
    subnetwork = var.subnetwork_id
    access_config {
      nat_ip = google_compute_address.this.address
    }
  }

  service_account {
    email  = var.service_account_email
    scopes = ["cloud-platform"]
  }

  metadata = {
    enable-oslogin = "TRUE"
  }

  scheduling {
    automatic_restart   = true
    on_host_maintenance = "MIGRATE"
  }
}

output "instance_name" {
  value = google_compute_instance.this.name
}

output "nat_ip" {
  value = google_compute_address.this.address
}

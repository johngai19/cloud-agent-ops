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

variable "node_service_account" {
  type        = string
  default     = null
  description = "节点服务账号邮箱，角色取 roles/container.defaultNodeServiceAccount 与镜像仓库只读；留空时落到 Compute 默认账号，只用于实验集群。"
}

variable "maintenance_window" {
  type = object({
    start      = string
    end        = string
    recurrence = string
  })
  description = "升级窗口，UTC 时刻加 RRULE 重复规则。默认为香港时间每日 02:00 至 06:00。"
  default = {
    start      = "2026-12-15T18:00:00Z"
    end        = "2026-12-15T22:00:00Z"
    recurrence = "FREQ=DAILY"
  }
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

  # 平台自动升级只在窗口内开始，手动升级不受窗口约束。
  maintenance_policy {
    recurring_window {
      start_time = var.maintenance_window.start
      end_time   = var.maintenance_window.end
      recurrence = var.maintenance_window.recurrence
    }
  }

  remove_default_node_pool = true
  initial_node_count       = 1

  workload_identity_config {
    workload_pool = "${var.project_id}.svc.id.goog"
  }

  # 把 Secret Manager 的密钥同步成 Kubernetes Secret，见 deploy/gke/platform。
  secret_sync_config {
    enabled = true
    rotation_config {
      enabled = true
    }
  }

  # 账单导出按命名空间与 Pod 标签拆分节点费用（第 15 章）。
  cost_management_config {
    enabled = true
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

  # 节点升级逐台执行，先起新节点再排空旧节点。
  upgrade_settings {
    max_surge       = 1
    max_unavailable = 0
  }

  node_config {
    service_account = var.node_service_account
    machine_type    = "e2-small"
    disk_size_gb    = 30
    disk_type       = "pd-balanced"
    oauth_scopes    = ["https://www.googleapis.com/auth/cloud-platform"]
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

# Pod 访问虚拟机上的网关（第 5 章的入站默认拒绝之上逐条放行）。
resource "google_compute_firewall" "pods_to_gateway" {
  project       = var.project_id
  name          = "cloud-ops-allow-gke-pods-gateway"
  network       = var.network_id
  priority      = 1000
  direction     = "INGRESS"
  source_ranges = [google_container_cluster.this.cluster_ipv4_cidr]
  target_tags   = ["cloud-ops-vm"]
  allow {
    protocol = "tcp"
    ports    = ["4000"]
  }
}

output "cluster_name" {
  value = google_container_cluster.this.name
}

output "endpoint" {
  value = google_container_cluster.this.endpoint
}

# 项目与标签（第 2 章）：一个工作负载一个项目，标签在建项目时统一打好，
# 成本报表按标签汇总，口径见 ops/cost_report.py。
terraform {
  required_version = ">= 1.17, < 2.0"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 7.0"
    }
  }
}

variable "billing_account" {
  type        = string
  description = "计费账号 ID。赠金归属在 G-01 当场核对后填入，不写进代码仓的示例值。"
}

variable "folder_id" {
  type        = string
  description = "上级文件夹 ID；无组织时留空并改用 organization 或不设父级。"
  default     = ""
}

variable "project_id" {
  type    = string
  default = "cloud-agent-ops"
}

variable "labels" {
  type = map(string)
  default = {
    team     = "platform"
    env      = "prod"
    workload = "agent"
    book     = "cloud-agent-ops"
  }
}

resource "google_project" "this" {
  name            = var.project_id
  project_id      = var.project_id
  folder_id       = var.folder_id != "" ? var.folder_id : null
  billing_account = var.billing_account
  labels          = var.labels
}

resource "google_project_service" "apis" {
  for_each = toset([
    "run.googleapis.com",
    "container.googleapis.com",
    "aiplatform.googleapis.com",
    "artifactregistry.googleapis.com",
    "cloudbuild.googleapis.com",
    "secretmanager.googleapis.com",
    "logging.googleapis.com",
    "monitoring.googleapis.com",
  ])
  project            = google_project.this.project_id
  service            = each.value
  disable_on_destroy = false
}

output "project_id" {
  value = google_project.this.project_id
}

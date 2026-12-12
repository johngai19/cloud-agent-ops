# 预算与告警（第 4 章）：预算只产生告警，不自动停止计费。
# 停工动作由告警触发的处置流程执行，档位与 ops/cost_report.py 的
# BudgetLine 保持同一组数值。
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
  type = string
}

variable "project_id" {
  type = string
}

variable "amount_hkd" {
  type        = number
  default     = 470
  description = "预算总额（港币），与实测清单 G-02 的口径一致。"
}

resource "google_billing_budget" "this" {
  billing_account = var.billing_account
  display_name    = "cloud-agent-ops-book-budget"

  budget_filter {
    projects = ["projects/${var.project_id}"]
    labels = {
      book = "cloud-agent-ops"
    }
  }

  amount {
    specified_amount {
      currency_code = "HKD"
      units         = tostring(var.amount_hkd)
    }
  }

  # 实际支出三档：约 21%、53%、85%，对应 HK$100、HK$250、HK$400。
  threshold_rules {
    threshold_percent = 0.21
    spend_basis       = "CURRENT_SPEND"
  }
  threshold_rules {
    threshold_percent = 0.53
    spend_basis       = "CURRENT_SPEND"
  }
  threshold_rules {
    threshold_percent = 0.85
    spend_basis       = "CURRENT_SPEND"
  }
  # 预测支出达 100% 时提前告警，给停工处置留时间。
  threshold_rules {
    threshold_percent = 1.0
    spend_basis       = "FORECASTED_SPEND"
  }

  all_updates_rule {
    disable_default_iam_recipients = false
  }
}

-- 单任务成本报表的账单输入（第 15 章）。
-- 数据源：Cloud Billing 标准用量成本导出到 BigQuery 的表
--   `<项目>.<数据集>.gcp_billing_export_v1_<计费账号ID>`
-- labels 是键值数组，按 workload 键展开；credits 为数组，赠金与折扣
-- 合并计入净额。导出数据有延迟，报表按已完整出账的自然日取数。
-- 运行：
--   bq query --use_legacy_sql=false --format=csv --max_rows=1000000 \
--     --parameter=start_day:DATE:2026-12-01 --parameter=end_day:DATE:2026-12-31 \
--     < ops/sql/billing_for_task_cost.sql > billing-export-2026-12.csv
SELECT
  billing_account_id,
  project.id AS project_id,
  service.description AS service_description,
  sku.description AS sku_description,
  usage_start_time,
  ROUND(cost + IFNULL((SELECT SUM(c.amount) FROM UNNEST(credits) AS c), 0), 6) AS cost,
  currency,
  (SELECT l.value FROM UNNEST(labels) AS l WHERE l.key = 'workload') AS labels_workload,
  (SELECT l.value FROM UNNEST(labels) AS l WHERE l.key = 'env') AS labels_env
FROM `PROJECT.DATASET.gcp_billing_export_v1_XXXXXX_XXXXXX_XXXXXX`
WHERE DATE(usage_start_time) BETWEEN @start_day AND @end_day
  AND cost_type = 'regular'
ORDER BY usage_start_time

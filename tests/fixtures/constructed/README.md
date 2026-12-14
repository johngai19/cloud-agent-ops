# 构造数据（constructed）

本目录全部文件是为单元测试与报表演示手工构造的数据，形状仿 BigQuery
标准账单导出与 agent/task_ledger.py 的账本格式，数值为构造值：

- 不来自任何真实账单、真实项目或真实租户；
- 价目表 prices.yaml 中的单价是构造值，不是任何供应商的官方定价；
- 项目 ID、租户名、任务 ID 均为虚构。

真实账单数据不入仓（见仓根 .gitignore 的 billing-export*.csv 规则）。

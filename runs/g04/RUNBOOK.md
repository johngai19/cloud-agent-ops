# G-04 Runbook：e2-small 部署贯穿实例 Agent 与网关

- 波次：第 1 波｜费用：预估 HK$10，上限 HK$12（40 小时包络，含 G-12 复用）｜John 在场：仅需已登录会话
- 脚本：本目录 `run.sh`；实例内启动用仓内 `deploy/vm/start.sh`，健康检查用 `ops/healthcheck.py`

## 前置条件

- 第 0 波完成；agent/ 与 gateway/ 已入仓且 pytest 全过（建仓清单第 1 波启动条件）。
- infra/network 已 apply；静态地址名 cloud-ops-vm-ip 未被占用。
- 按演示启停累计 40 小时包络记时：每次启停在 output/ 记起止时刻，超包络即停。

## 执行命令

```bash
PROJECT_ID=<专用项目> DRY_RUN=0 ./run.sh setup    # 预留静态地址 + 建 e2-small（20 GB 盘）
# 同步 deploy/vm、gateway 到实例，实例上执行 deploy/vm/start.sh
PROJECT_ID=<专用项目> DRY_RUN=0 ./run.sh verify   # 健康检查 + Agent 往返一次
PROJECT_ID=<专用项目> DRY_RUN=0 ./run.sh cleanup  # 第 1 波收尾、G-11/G-12 完成后
```

## 预期产物（存本目录 output/）

- 部署截图；网关健康检查输出；Agent 往返一次记录；启停时刻表；账单导出 CSV 与任务账本（供第 14/15 章）。

## 回填落点

- 第 6 章 6.5 贯穿实例的虚拟机部署。
- 第 14 章两处回填标记（首条评估基线、线上抽样窗口序列）。
- 第 15 章一处回填标记（真实账单的单任务成本报表运行结果与分类规则命中情况）。

## 清理与释放

- 先完成 G-11（快照验证）与 G-12（故障演练），再删实例与启动盘、释放静态地址；三表核对留档。

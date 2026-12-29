# G-06 Runbook：Cloud Run 部署与压测

- 波次：第 2 波｜费用：预估 HK$0，上限 HK$2（1,000 次请求预期落在每月免费额度内）｜John 在场：不需要
- 脚本：本目录 `run.sh` + 仓内 `deploy/cloudrun/deploy.sh` 与 `deploy/cloudrun/service.yaml`

## 前置条件

- 第 1 波释放核对完成（第 2 波启动条件）。
- Artifact Registry、Cloud Build、Cloud Run 三个 API 已在 infra/project 的启用清单内。
- 压测工具执行时定版（hey 或自写脚本），版本记入 output/。

## 执行命令

```bash
PROJECT_ID=<专用项目> DRY_RUN=0 ./run.sh setup    # 建镜像仓库 + 调 deploy/cloudrun/deploy.sh
PROJECT_ID=<专用项目> DRY_RUN=0 ./run.sh verify   # 回读 URL/修订号 + 1,000 次压测
PROJECT_ID=<专用项目> DRY_RUN=0 ./run.sh cleanup  # 删服务与仓库
```

## 预期产物（存本目录 output/）

- 部署截图与修订号；请求延迟分布 latency.csv；费用页截图。

## 回填落点

- 第 7 章 7.2 Cloud Run 部署与计费形态、7.3 扩缩与冷启动（压测延迟分布含冷启动样本）。

## 清理与释放

- 删 Cloud Run 服务、删 Artifact Registry 仓库（含镜像）；两表核对为空。

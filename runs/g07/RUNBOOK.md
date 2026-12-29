# G-07 Runbook：GKE 小集群与滚动更新回滚

- 波次：第 2 波｜费用：预估 HK$4，上限 HK$11（管理费预期由免费额度抵扣；额度被占时按上限口径）｜John 在场：仅需已登录会话
- 脚本：本目录 `run.sh`；集群 Terraform 侧见 `infra/cluster`，工作负载见 `deploy/gke/`

## 前置条件

- 第 1 波释放核对完成；GKE API 已启用；节点数写死 2 台 e2-small，不开自动扩缩（控额纪律）。
- 执行前确认本计费账号当月 GKE 免费额度是否已被其他集群占用，记入 output/。
- 集群限运行 8 小时，计时表存 output/。

## 执行命令

```bash
PROJECT_ID=<专用项目> DRY_RUN=0 ./run.sh setup    # 建集群 + 取凭据 + apply 清单
PROJECT_ID=<专用项目> DRY_RUN=0 ./run.sh verify   # 滚动更新一次 + 回滚一次，留 rollout 输出
PROJECT_ID=<专用项目> DRY_RUN=0 ./run.sh cleanup  # 删工作负载与集群
```

## 预期产物（存本目录 output/）

- 集群截图；kubectl 输出（nodes、rollout history）；更新与回滚记录；费用页截图。

## 回填落点

- 第 8 章 8.1 版本通道与升级窗口、8.2 节点池、8.4 GitOps 与渐进发布、8.5 回滚（更新/回滚实测记录）。

## 清理与释放

- 先删工作负载再删集群；clusters list 与 instances list 双查，确认无残留节点池与节点实例。

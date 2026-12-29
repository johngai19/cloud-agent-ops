# cloud-agent-ops

《云平台/AI Agent 运维》配套代码仓。贯穿全书的实例是一组相互配合的
组件：一个自研 Agent 服务与一个 LiteLLM 模型调用网关，两者先后部署到
虚拟机、Cloud Run、GKE 与 Agent Runtime 四种形态，后续的健康检查、
评估、成本核算与故障演练都作用在这组实例上。

本仓只放代码与配置，不放书稿。任何密钥、凭据与账单数据不入仓，推送
前须做敏感信息扫描（见文末）。

## 目录与章节对应

| 目录 | 内容 | 对应章节 |
|------|------|----------|
| `agent/` | Agent 服务：模型调用层、限流重试、工具注册表、回合循环、会话存储、沙箱运行器、价目表、成本护栏（单任务预算与租户支出熔断）、任务账本、HTTP 入口与 ADK 入口 | 第 6 至 12、15 章 |
| `gateway/` | LiteLLM 网关配置与单机部署 | 第 10 章 |
| `deploy/inference/` | 自建推理的单机部署（vLLM）与端点冒烟检查 | 第 10 章 |
| `deploy/vm/` | 虚拟机形态：镜像、Compose、启停与健康检查脚本 | 第 6 章 |
| `deploy/cloudrun/` | Cloud Run 服务定义与部署脚本 | 第 7 章 |
| `deploy/gke/` | GKE 部署清单与渲染脚本、Helm 4 图表、密钥同步定义、Argo CD 应用定义 | 第 8 章 |
| `deploy/agent-runtime/` | Agent Runtime 部署与会话清理脚本 | 第 9 章 |
| `infra/` | Terraform 模块：项目、预算、网络、虚拟机、集群（含升级窗口与密钥同步开关） | 第 2、4、5、6、8 章 |
| `ops/` | 运维脚本：健康检查、账单报表、单任务成本报表、评估集登记核对、发布门禁、线上抽样与漂移判定、资源释放核对、MCP 登记审计、集群部署登记审计 | 第 4、8、13 至 17 章 |
| `evals/` | promptfoo 评估配置、按版本管理的离线评估集与登记表、裁判模型登记、门禁基线、Inspect AI 对照任务 | 第 14 章 |
| `tests/` | 单元测试与冒烟测试 | 全书 |

## 运行环境

- Python 3.11 及以上（开发与 CI 使用 3.13）
- Docker Engine 29 线（虚拟机形态与网关单机形态）
- Terraform 1.17 线（`infra/`；模块语法与 OpenTofu 1.13 线兼容，本仓
  只维护一份）
- gcloud CLI、kubectl、Helm 4（云上部署时）

## 本地运行

```bash
python -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest -q

# 起网关（需要 GOOGLE_CLOUD_PROJECT 与 LITELLM_MASTER_KEY）
cd gateway && docker compose up -d

# 起 Agent 服务
MODEL_BASE_URL=http://localhost:4000/v1 MODEL_API_KEY=$LITELLM_MASTER_KEY \
  .venv/bin/python -m agent.app
curl localhost:8080/healthz
curl -X POST localhost:8080/tasks -H 'content-type: application/json' \
  -d '{"prompt": "现在协调世界时几点？"}'
```

## 配置口径

模型调用只经 `agent/model_client.py` 一处。切换供应商时改三个环境
变量：`MODEL_BASE_URL`、`MODEL_API_KEY`、`MODEL_NAME`，代码不分叉。
工具的出网目的地由 `TOOL_ALLOWED_HOSTS` 给出（逗号分隔的主机名），
不在名单内的目标在工具层直接拒绝。

网关镜像锁定 LiteLLM 主线版本，`gateway/config.yaml` 头部注有避用
版本清单，升级前先核对。

## 评估与成本核算

```bash
# 评估集登记一致性（摘要、用例数、结构）
python -m ops.eval_registry evals/datasets/registry.yaml evals/judges.yaml

# 离线评估与发布门禁（promptfoo 0.128 线，Node.js 24）
npx promptfoo@0.128.0 eval -c evals/promptfooconfig.yaml -o out/eval.json
python -m ops.eval_gate out/eval.json --baselines evals/baselines.yaml --release <线上版本>

# 单任务成本报表（tests/fixtures/constructed/ 为构造数据，仅供演示与测试）
python -m ops.task_cost --ledger <账本.jsonl> --billing <账单导出.csv> \
  --prices <价目表.yaml> --rules ops/cost_categories.yaml --workload agent
```

Agent 服务的成本护栏由环境变量启用：`PRICE_TABLE_PATH`（价目表，结构见
`ops/prices.example.yaml`）、`TASK_MAX_COST`（单任务费用上限）、
`TENANT_MAX_WINDOW_SPEND` 与 `TENANT_SPEND_WINDOW_SECONDS`（租户窗口支出
熔断）、`TASK_LEDGER_PATH`（任务账本文件路径；设为 `-` 时写标准输出，由
Cloud Logging 按结构化日志收集）。租户由请求头 `X-Tenant-Id` 给出。

账单输入由 `ops/sql/billing_for_task_cost.sql` 从 BigQuery 账单导出查询
得到；线上抽样的漂移判定用 `python -m ops.online_eval <打分记录.jsonl>`。

## 推送前检查

```bash
ruff check agent ops tests deploy evals
pytest -q
grep -RInE 'sk-[A-Za-z0-9]|api_key: [^o]|password: [^$]' agent gateway deploy infra ops evals || true
```

扫描命中须逐条确认是环境变量引用或测试值后才可推送。

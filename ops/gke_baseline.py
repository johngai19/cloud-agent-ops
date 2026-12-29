"""GKE 集群基线审计（第 8 章配套）。

审计对象是集群配置的字典形状，字段与 infra/cluster 模块及 deploy/gke
清单对应。审计内容为八类基线，版本走发布通道、默认节点池移除、
工作负载身份启用、节点池自动扩缩在登记范围内、自动修复与自动升级
开启、机型在登记档位内且启动盘为 pd-balanced、工作负载滚动更新
maxUnavailable 为零、副本与 HPA 范围一致、密钥类环境变量只许以
Secret Manager 引用形式出现、资源标签四项齐备。任一项不合规即记入
违规清单。

滚动记录汇总函数处理更新与回滚事件（每条含 revision、action 与
ready），给出事件计数、更新与回滚次数和就绪结论，供更新与回滚
读数回填时使用。

命令行入口读取一个集群配置 JSON，输出审计结论与违规项，
存在违规时退出码为 1。
"""
from __future__ import annotations

import json
import sys

# 登记值与 infra/cluster/main.tf、deploy/gke 清单及实测清单 G-07 一致。
ALLOWED_RELEASE_CHANNELS = {"RAPID", "REGULAR", "STABLE"}
REGISTERED_MACHINE_TYPES = {"e2-micro", "e2-small", "e2-medium", "n4-standard-2", "c4-standard-2"}
NODE_POOL_MAX_LIMIT = 3
EXPECTED_DISK_TYPE = "pd-balanced"
MIN_DISK_SIZE_GB = 30
REQUIRED_LABELS = {"team", "env", "workload", "book"}
SECRET_ENV_NAMES = {"MODEL_API_KEY"}


def audit_cluster(cluster: dict) -> dict:
    """对一个集群配置执行八类基线审计，返回结论与违规项清单。"""
    violations: list[str] = []

    channel = cluster.get("release_channel")
    if channel not in ALLOWED_RELEASE_CHANNELS:
        violations.append(
            f"release_channel 为 {channel!r}，基线为通道值 {'/'.join(sorted(ALLOWED_RELEASE_CHANNELS))}"
        )

    if cluster.get("remove_default_node_pool") is not True:
        violations.append("remove_default_node_pool 未启用，默认节点池须移除后另建登记节点池")

    if cluster.get("workload_identity_enabled") is not True:
        violations.append("workload_identity 未启用，工作负载身份须经工作负载池换入")

    pool = cluster.get("node_pool") or {}
    max_nodes = pool.get("max_nodes") or 0
    min_nodes = pool.get("min_nodes") or 0
    if not (0 <= min_nodes <= max_nodes <= NODE_POOL_MAX_LIMIT):
        violations.append(
            f"node_pool min_nodes/max_nodes 为 {min_nodes}/{max_nodes}，超出登记范围上限 {NODE_POOL_MAX_LIMIT}"
        )
    if pool.get("auto_repair") is not True:
        violations.append("auto_repair 未开启，节点池须启用自动修复")
    if pool.get("auto_upgrade") is not True:
        violations.append("auto_upgrade 未开启，节点池须随通道自动升级")
    if pool.get("machine_type") not in REGISTERED_MACHINE_TYPES:
        violations.append(
            f"machine_type 为 {pool.get('machine_type')!r}，不在登记档位内"
        )
    if pool.get("disk_type") != EXPECTED_DISK_TYPE or (pool.get("disk_size_gb") or 0) < MIN_DISK_SIZE_GB:
        violations.append(
            f"disk 为 {pool.get('disk_type')!r}/{pool.get('disk_size_gb')}GB，基线为 {EXPECTED_DISK_TYPE} 且不低于 {MIN_DISK_SIZE_GB}GB"
        )

    deployment = cluster.get("deployment") or {}
    if deployment.get("strategy") != "RollingUpdate":
        violations.append(f"strategy 为 {deployment.get('strategy')!r}，基线为 RollingUpdate")
    if deployment.get("max_unavailable") != 0:
        violations.append(
            f"max_unavailable 为 {deployment.get('max_unavailable')!r}，基线为 0（更新期间保持全部副本可用）"
        )
    if not deployment.get("service_account_name"):
        violations.append("service_account 未指定专用服务账号")

    for entry in deployment.get("env") or []:
        if entry.get("name") in SECRET_ENV_NAMES and not entry.get("secret_ref"):
            violations.append(
                f"{entry.get('name')} 未以 secret_ref 引用 Secret Manager，禁止明文写入工作负载定义"
            )

    hpa = cluster.get("hpa") or {}
    replicas = deployment.get("replicas") or 0
    if hpa:
        if hpa.get("min_replicas") != replicas:
            violations.append(
                f"hpa min_replicas {hpa.get('min_replicas')} 与 deployment replicas {replicas} 不一致"
            )
        if not (1 <= (hpa.get("max_replicas") or 0) <= 10):
            violations.append(f"hpa max_replicas {hpa.get('max_replicas')} 超出登记范围 1-10")

    labels = cluster.get("labels") or {}
    for key in sorted(REQUIRED_LABELS - set(labels)):
        violations.append(f"labels 缺 {key} 项")

    return {"ok": not violations, "violations": violations}


def summarize_rollout(events: list[dict]) -> dict:
    """汇总滚动更新与回滚事件的计数与就绪结论。"""
    return {
        "count": len(events),
        "updates": sum(1 for e in events if e.get("action") == "update"),
        "rollbacks": sum(1 for e in events if e.get("action") == "undo"),
        "all_ready": all(e.get("ready") for e in events) if events else False,
    }


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("用法: python -m ops.gke_baseline <cluster.json>", file=sys.stderr)
        return 2
    with open(argv[1], encoding="utf-8") as fh:
        cluster = json.load(fh)
    report = audit_cluster(cluster)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

"""集群部署登记审计（第 8 章配套）。

审计对象是集群部署登记的字典形状，字段依据为第 8 章 8.1 节的版本
与升级窗口口径、8.2 节的节点池登记值、8.4 节的发布与同步口径与
8.7 节的登记总装口径。与 ops/gke_baseline.py 的分工如下，gke_baseline
审计集群配置与工作负载定义本身，本模块审计部署之后的登记层，版本
回读、升级窗口、节点池、镜像、发布、同步与清理各项是否齐备与自洽。

审计内容为十类约定。
一、集群名、位置、发布通道与四项标签齐备。
二、控制面与节点版本为平台回读的完整形状（X.Y.Z-gke.N）。
三、节点池清单非空、字段齐备且节点数范围成立。
四、节点版本不高于控制面，落后不超过两个小版本。
五、升级窗口三项齐备，单次时长不少于四小时。
六、升级排除项写明范围、截止时刻与原因。
七、镜像清单非空，摘要形状合规且带代码提交号。
八、发布记录非空，字段齐备，修订号递增，引用的摘要已登记，健康
检查三项为真，回滚写明触发条件，现行与上一次发布的镜像登记为保留。
九、同步记录与现行发布的配置提交一致且差异为零。
十、清理记录的工作负载、集群与节点实例三项全部为真。

汇总函数给出节点池、发布与回滚计数、最大版本差、现行修订与同步
结论。命令行入口读取一个登记 JSON，存在违规时退出码为 1。
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime

REQUIRED_LABELS = {"team", "env", "workload", "book"}
CLUSTER_FIELDS = ("cluster", "location", "release_channel")
NODE_POOL_FIELDS = ("name", "machine_type", "node_version", "min_nodes", "max_nodes")
RELEASE_FIELDS = ("revision", "deployed_at", "config_commit", "image_digest")
RELEASE_ACTIONS = {"apply", "update", "undo"}
HEALTH_ITEMS = ("rollout_complete", "healthz_passed", "agent_roundtrip")
ROLLBACK_TRIGGERS = {"readiness_failed", "error_rate", "smoke_failed", "drill"}
EXCLUSION_SCOPES = {"no_upgrades", "no_minor_upgrades", "no_minor_or_node_upgrades"}
CLEANUP_ITEMS = ("workload_deleted", "cluster_deleted", "nodes_cleared")
MAX_MINOR_SKEW = 2
MIN_WINDOW_HOURS = 4

DIGEST_PATTERN = re.compile(r"^sha256:[0-9a-f]{64}$")
VERSION_PATTERN = re.compile(r"^(\d+)\.(\d+)\.(\d+)-gke\.(\d+)$")


def parse_gke_version(text: str | None) -> tuple[int, int, int, int] | None:
    """把 X.Y.Z-gke.N 拆成可比较的四元组，形状不符时返回 None。"""
    match = VERSION_PATTERN.match(text or "")
    return tuple(int(part) for part in match.groups()) if match else None  # type: ignore[return-value]


def _missing(entry: dict, fields: tuple[str, ...]) -> list[str]:
    """返回缺失字段名；数值零是有效取值，不算缺失。"""
    return [name for name in fields if entry.get(name) in (None, "")]


def _audit_cluster(register: dict) -> list[str]:
    found = [f"{name} 未登记，集群名、位置与发布通道三项须齐备" for name in _missing(register, CLUSTER_FIELDS)]
    for key in sorted(REQUIRED_LABELS - set(register.get("labels") or {})):
        found.append(f"labels 缺 {key} 项，集群标签须齐备四项")
    version = register.get("control_plane_version")
    if parse_gke_version(version) is None:
        found.append(f"control_plane_version 为 {version!r}，须取平台回读的完整版本号（X.Y.Z-gke.N）")
    return found


def _audit_node_pools(register: dict) -> list[str]:
    pools = register.get("node_pools") or []
    if not pools:
        return ["node_pools 为空，节点池须逐项登记"]
    found: list[str] = []
    control_plane = parse_gke_version(register.get("control_plane_version"))
    for pool in pools:
        label = pool.get("name") or "(未登记池名)"
        missing = _missing(pool, NODE_POOL_FIELDS)
        found.extend(f"节点池 {label} 缺 {name}" for name in missing)
        if not {"min_nodes", "max_nodes"} & set(missing) and not 0 <= pool["min_nodes"] <= pool["max_nodes"]:
            found.append(f"节点池 {label} 的 min_nodes {pool['min_nodes']} 与 max_nodes {pool['max_nodes']} 范围不成立")
        if "node_version" in missing:
            continue
        node = parse_gke_version(pool["node_version"])
        if node is None:
            found.append(f"节点池 {label} 的 node_version 为 {pool['node_version']!r}，须取平台回读的完整版本号")
        elif control_plane is not None:
            if node > control_plane:
                found.append(f"节点池 {label} 的版本 {pool['node_version']} 高于控制面，控制面须先行升级")
            skew = control_plane[1] - node[1]
            if skew > MAX_MINOR_SKEW:
                found.append(f"节点池 {label} 落后控制面 {skew} 个小版本，上限为 {MAX_MINOR_SKEW} 个")
    return found


def _window_hours(window: dict) -> float | None:
    """窗口单次时长（小时）；时刻不可解析时返回 None。"""
    try:
        start = datetime.fromisoformat(window["start"])
        end = datetime.fromisoformat(window["end"])
        return (end - start).total_seconds() / 3600
    except (KeyError, TypeError, ValueError):
        return None


def _audit_maintenance(register: dict) -> list[str]:
    window = register.get("maintenance") or {}
    missing = _missing(window, ("start", "end", "recurrence"))
    if missing:
        return [f"maintenance 缺 {'、'.join(missing)}，升级窗口须登记起止时刻与重复规则"]
    found: list[str] = []
    hours = _window_hours(window)
    if hours is None or hours < MIN_WINDOW_HOURS:
        found.append(f"maintenance 窗口时长为 {hours} 小时，单次不得少于 {MIN_WINDOW_HOURS} 小时")
    for item in window.get("exclusions") or []:
        label = item.get("name") or "(未登记名称)"
        found.extend(f"升级排除项 {label} 缺 {name}" for name in _missing(item, ("end", "reason")))
        if item.get("scope") not in EXCLUSION_SCOPES:
            found.append(f"升级排除项 {label} 的 scope 为 {item.get('scope')!r}，不在登记范围内")
    return found


def _audit_images(register: dict) -> list[str]:
    images = register.get("images") or []
    if not images:
        return ["images 为空，镜像须逐项登记"]
    found: list[str] = []
    for image in images:
        digest = image.get("digest")
        if not DIGEST_PATTERN.match(digest or ""):
            found.append(f"镜像摘要 {digest!r} 形状不合规，须为 sha256 前缀加 64 位十六进制字符")
        if not image.get("commit"):
            found.append(f"镜像 {digest!r} 缺代码提交号")
    return found


def _audit_releases(register: dict) -> list[str]:
    releases = register.get("releases") or []
    if not releases:
        return ["releases 为空，发布须逐次登记"]
    found: list[str] = []
    images = {image.get("digest"): image for image in register.get("images") or []}
    previous = 0
    for index, release in enumerate(releases):
        label = f"发布 {release.get('revision')}"
        found.extend(f"{label} 缺 {name}" for name in _missing(release, RELEASE_FIELDS))
        revision = release.get("revision") or 0
        if revision <= previous:
            found.append(f"{label} 的修订号未递增，回滚同样产生新的修订号，历史行不得改写")
        previous = max(previous, revision)
        action = release.get("action")
        if action not in RELEASE_ACTIONS:
            found.append(f"{label} 的 action 为 {action!r}，取值须为 apply、update 或 undo")
        if action == "undo" and release.get("trigger") not in ROLLBACK_TRIGGERS:
            found.append(f"{label} 为回滚，trigger 须写明登记范围内的触发条件")
        digest = release.get("image_digest")
        if digest and digest not in images:
            found.append(f"{label} 引用的镜像摘要 {digest} 未登记")
        # 检查失败的发布在紧接着的回滚之后视为已处置，失败结果保留在原行。
        rolled_back = index + 1 < len(releases) and releases[index + 1].get("action") == "undo"
        health = release.get("health") or {}
        if not rolled_back:
            found.extend(
                f"{label} 的健康检查项 {item} 未通过且其后没有回滚记录"
                for item in HEALTH_ITEMS if health.get(item) is not True
            )
    for release in releases[-2:]:
        image = images.get(release.get("image_digest"))
        if image is not None and image.get("retained") is not True:
            found.append(f"发布 {release.get('revision')} 的镜像未登记为保留，现行与上一次发布的镜像须保留")
    return found


def _audit_sync(register: dict) -> list[str]:
    sync = register.get("sync") or {}
    if not sync:
        return ["sync 未登记，须记录最近一次同步的配置提交、状态与差异数"]
    found: list[str] = []
    releases = register.get("releases") or []
    expected = releases[-1].get("config_commit") if releases else None
    if expected and sync.get("config_commit") != expected:
        found.append(f"sync 的配置提交 {sync.get('config_commit')} 与现行发布的 {expected} 不一致")
    if sync.get("status") != "Synced" or sync.get("drift_count") != 0:
        found.append(f"sync 状态为 {sync.get('status')}，差异数 {sync.get('drift_count')}，差异须为零")
    return found


def _audit_cleanups(register: dict) -> list[str]:
    return [
        f"清理记录的 {name} 不为真，工作负载、集群与节点实例三项须全部核对为空"
        for entry in register.get("cleanups") or [] for name in CLEANUP_ITEMS if entry.get(name) is not True
    ]


AUDITS = (
    _audit_cluster, _audit_node_pools, _audit_maintenance, _audit_images,
    _audit_releases, _audit_sync, _audit_cleanups,
)


def audit_gke_register(register: dict) -> dict:
    """对一个集群部署登记执行十类约定审计，返回结论与违规项。"""
    violations = [item for audit in AUDITS for item in audit(register)]
    return {"ok": not violations, "violations": violations}


def summarize_gke_register(register: dict) -> dict:
    """汇总登记，给出计数、最大版本差、现行修订与同步结论。"""
    pools = register.get("node_pools") or []
    releases = register.get("releases") or []
    sync = register.get("sync") or {}
    current = releases[-1] if releases else {}
    control_plane = parse_gke_version(register.get("control_plane_version"))
    nodes = [version for version in (parse_gke_version(pool.get("node_version")) for pool in pools) if version]
    skews = [control_plane[1] - node[1] for node in nodes] if control_plane else []
    return {
        "node_pool_count": len(pools),
        "max_node_total": sum(pool.get("max_nodes") or 0 for pool in pools),
        "max_minor_skew": max(skews) if skews else None,
        "release_count": len(releases),
        "update_count": sum(1 for release in releases if release.get("action") == "update"),
        "rollback_count": sum(1 for release in releases if release.get("action") == "undo"),
        "current_revision": current.get("revision"),
        "current_digest": current.get("image_digest"),
        "in_sync": bool(releases) and not _audit_sync({"releases": releases, "sync": sync}),
        "cleanup_count": len(register.get("cleanups") or []),
    }


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("用法: python -m ops.gke_deployment_register <register.json>", file=sys.stderr)
        return 2
    with open(argv[1], encoding="utf-8") as fh:
        register = json.load(fh)
    report = audit_gke_register(register)
    report["summary"] = summarize_gke_register(register)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

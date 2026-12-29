"""容器部署与修订登记审计（第 7 章配套）。

审计对象是容器部署登记的字典形状，字段依据为第 7 章 7.1 节的
镜像登记口径、7.2 节的服务登记值、7.4 节的部署四步与 7.6 节的
登记总装口径。本模块审计部署登记层，与 ops/cloudrun_baseline.py
的分工不同，cloudrun_baseline 审计单个服务定义本身的扩缩、并
发、超时、资源、服务账号、密钥引用与标签基线，本模块审计镜像、
修订、流量、健康检查、清理与标签六类登记是否齐备与自洽。

审计内容为十类约定。镜像登记每条须齐备仓库、摘要与代码提交
号三项，镜像清单不得为空。镜像摘要须为 sha256 前缀加 64 位十
六进制字符的形状。镜像登记的仓库须与登记头部的仓库一致。修
订登记每条须齐备修订号、部署时刻、镜像摘要与流量占比四项。
修订引用的镜像摘要须落在已登记的镜像清单内。全部修订的流量
占比合计须为 100。修订的健康检查三项结果须全部为真。承载流
量的修订所引用的镜像须登记为保留，清理记录每条的服务删除与
仓库删除两项须全部为真。服务标签三项须齐备。

汇总函数给出镜像数、修订数、流量占比合计、流量是否配平、保
留镜像数、清理记录数与当前修订名。命令行入口读取一个部署登
记 JSON，输出审计结论、违规项与汇总计数，存在违规时退出码
为 1。
"""
from __future__ import annotations

import json
import re
import sys

REQUIRED_LABELS = {"team", "env", "workload"}
HEALTH_ITEMS = ("revision_ready", "healthz_passed", "agent_roundtrip")
DIGEST_PATTERN = re.compile(r"^sha256:[0-9a-f]{64}$")


def audit_cloudrun_register(register: dict) -> dict:
    """对一个容器部署登记执行十类约定审计，返回结论与违规项。"""
    violations: list[str] = []

    labels = register.get("labels") or {}
    for key in sorted(REQUIRED_LABELS - set(labels)):
        violations.append(f"labels 缺 {key} 项，服务标签须齐备 team、env、workload 三项")

    repository = register.get("repository")
    images = register.get("images") or []
    if not images:
        violations.append("images 为空，镜像须逐项登记")
    image_by_digest: dict[str, dict] = {}
    for entry in images:
        label = entry.get("name") or "(未登记镜像名)"
        digest = entry.get("digest")
        if not entry.get("repository"):
            violations.append(
                f"镜像 {label} 缺仓库，镜像登记须齐备仓库、摘要与代码提交号三项"
            )
        elif repository and entry["repository"] != repository:
            violations.append(
                f"镜像 {label} 的仓库 {entry['repository']} 与登记仓库 "
                f"{repository} 不一致，镜像仓库须与登记仓库一致"
            )
        if not digest:
            violations.append(
                f"镜像 {label} 缺摘要，镜像登记须齐备仓库、摘要与代码提交号三项"
            )
        elif not DIGEST_PATTERN.match(digest):
            violations.append(
                f"镜像 {label} 的摘要 {digest} 形状不合规，"
                "镜像摘要须为 sha256 前缀加 64 位十六进制字符"
            )
        if not entry.get("commit"):
            violations.append(
                f"镜像 {label} 缺代码提交号，镜像登记须齐备仓库、摘要与代码提交号三项"
            )
        if digest:
            image_by_digest[digest] = entry

    revisions = register.get("revisions") or []
    if not revisions:
        violations.append("revisions 为空，修订须逐项登记")
    traffic_total = 0
    traffic_seen = bool(revisions)
    for entry in revisions:
        label = entry.get("name") or "(未登记修订号)"
        if not entry.get("name"):
            violations.append(
                "修订记录有一条缺修订号，修订登记须齐备修订号、部署时刻、镜像摘要与流量占比四项"
            )
        if not entry.get("deployed_at"):
            violations.append(
                f"修订 {label} 缺部署时刻，修订登记须齐备修订号、部署时刻、镜像摘要与流量占比四项"
            )
        digest = entry.get("image_digest")
        if not digest:
            violations.append(
                f"修订 {label} 缺镜像摘要，修订登记须齐备修订号、部署时刻、镜像摘要与流量占比四项"
            )
        elif digest not in image_by_digest:
            violations.append(
                f"修订 {label} 引用的镜像摘要 {digest} 未登记，"
                "修订引用的镜像摘要须落在已登记的镜像清单内"
            )
        traffic = entry.get("traffic_percent")
        if traffic is None:
            traffic_seen = False
            violations.append(
                f"修订 {label} 缺流量占比，修订登记须齐备修订号、部署时刻、镜像摘要与流量占比四项"
            )
        else:
            traffic_total += traffic
            if (
                traffic > 0
                and digest in image_by_digest
                and image_by_digest[digest].get("retained") is not True
            ):
                violations.append(
                    f"修订 {label} 承载流量而其镜像 {digest} 未登记为保留，"
                    "承载流量的修订所引用的镜像须登记为保留"
                )
        health = entry.get("health") or {}
        for item in HEALTH_ITEMS:
            if health.get(item) is not True:
                violations.append(
                    f"修订 {label} 的健康检查项 {item} 未通过，"
                    "健康检查三项结果须全部为真"
                )
    if traffic_seen and traffic_total != 100:
        violations.append(
            f"修订流量占比合计 {traffic_total} 不为 100，全部修订的流量占比合计须为 100"
        )

    for entry in register.get("cleanups") or []:
        if entry.get("service_deleted") is not True or entry.get("repository_deleted") is not True:
            violations.append(
                "清理记录有一条未齐备，清理记录的服务删除与仓库删除两项须全部为真"
            )

    return {"ok": not violations, "violations": violations}


def summarize_cloudrun_register(register: dict) -> dict:
    """汇总容器部署登记，给出计数与流量结论。"""
    revisions = register.get("revisions") or []
    traffic_total = sum(
        entry.get("traffic_percent") or 0 for entry in revisions
    )
    current = None
    best = -1
    for entry in revisions:
        traffic = entry.get("traffic_percent") or 0
        if traffic >= best:
            best = traffic
            current = entry.get("name")
    images = register.get("images") or []
    return {
        "image_count": len(images),
        "revision_count": len(revisions),
        "traffic_total_percent": traffic_total,
        "traffic_balanced": traffic_total == 100,
        "retained_image_count": sum(
            1 for entry in images if entry.get("retained") is True
        ),
        "cleanup_count": len(register.get("cleanups") or []),
        "current_revision": current,
    }


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("用法: python -m ops.cloudrun_deployment_register <register.json>", file=sys.stderr)
        return 2
    with open(argv[1], encoding="utf-8") as fh:
        register = json.load(fh)
    report = audit_cloudrun_register(register)
    report["summary"] = summarize_cloudrun_register(register)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

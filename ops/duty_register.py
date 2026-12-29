"""运维职责登记审计（第 1 章配套）。

审计对象是运维职责登记的字典形状，字段依据为第 1 章 1.2 节的
八项职责清单与 1.4 节的成本四部分构成。职责部分逐项登记职责
编号、责任人、现有流程与复核周期，八项职责为 deployment、
identity、quota_entry、observability、evaluation、
cost_accounting、incident_response 与 model_change，编号取
值以这八项为限，同一编号只许登记一次。成本部分逐项登记部分
编号与计量来源，四部分为 model_tokens、runtime_compute、
tool_calls 与 storage，编号取值以这四部分为限，同一编号只
许登记一次。

审计内容为两类基线。职责登记齐备，八项职责逐项在位，每项的
责任人、现有流程与复核周期均已登记，复核周期为正整数天数，
缺责任人单独判违规。成本登记完整，四部分逐项在位，每部分已
登记计量来源。任一项不合规即记入违规清单。

职责登记汇总函数处理一份完整登记，给出职责条数、无责任人的
职责编号清单、成本部分条数与缺失的成本部分清单，供上线前按
1.2 节的逐项核对口径复核登记完整性。

命令行入口读取一个运维职责登记 JSON，输出审计结论、违规项
与汇总计数，存在违规时退出码为 1。
"""
from __future__ import annotations

import json
import sys

# 八项职责与成本四部分的编号口径与第 1 章 1.2 节、1.4 节一致。
EXPECTED_DUTY_IDS = (
    "deployment",
    "identity",
    "quota_entry",
    "observability",
    "evaluation",
    "cost_accounting",
    "incident_response",
    "model_change",
)
EXPECTED_COST_PART_IDS = ("model_tokens", "runtime_compute", "tool_calls", "storage")


def audit_duty_register(register: dict) -> dict:
    """对一个运维职责登记执行两类基线审计，返回结论与违规项清单。"""
    violations: list[str] = []

    duties = register.get("duties") or []
    if not duties:
        violations.append("duties 为空，运维职责登记须登记 1.2 节的八项职责")
    seen_duty_ids: set[str] = set()
    for duty in duties:
        duty_id = duty.get("duty_id") or ""
        label = duty_id or "(未登记编号)"
        if not duty_id:
            violations.append("duties 中存在未登记 duty_id 的条目")
        elif duty_id not in EXPECTED_DUTY_IDS:
            violations.append(
                f"duties 中 {duty_id} 不在八项职责编号内，编号取值为 "
                "deployment、identity、quota_entry、observability、evaluation、"
                "cost_accounting、incident_response、model_change"
            )
        if duty_id:
            if duty_id in seen_duty_ids:
                violations.append(f"duties 中编号 {duty_id} 重复登记，同一编号只许登记一次")
            seen_duty_ids.add(duty_id)
        if not duty.get("owner"):
            violations.append(f"duties 中 {label} 未登记 owner，职责缺责任人判违规")
        if not duty.get("process"):
            violations.append(f"duties 中 {label} 未登记 process，现有流程须登记")
        cadence = duty.get("review_cadence_days")
        if not isinstance(cadence, int) or isinstance(cadence, bool) or cadence <= 0:
            violations.append(
                f"duties 中 {label} 未登记有效的 review_cadence_days，复核周期须为正整数天数"
            )
    for duty_id in EXPECTED_DUTY_IDS:
        if duty_id not in seen_duty_ids:
            violations.append(f"duties 未登记 {duty_id}，八项职责须逐项登记")

    cost_parts = register.get("cost_parts") or []
    if not cost_parts:
        violations.append("cost_parts 为空，成本登记须登记 1.4 节的四部分")
    seen_part_ids: set[str] = set()
    for part in cost_parts:
        part_id = part.get("part_id") or ""
        label = part_id or "(未登记编号)"
        if not part_id:
            violations.append("cost_parts 中存在未登记 part_id 的条目")
        elif part_id not in EXPECTED_COST_PART_IDS:
            violations.append(
                f"cost_parts 中 {part_id} 不在成本四部分编号内，编号取值为 "
                "model_tokens、runtime_compute、tool_calls、storage"
            )
        if part_id:
            if part_id in seen_part_ids:
                violations.append(f"cost_parts 中编号 {part_id} 重复登记，同一编号只许登记一次")
            seen_part_ids.add(part_id)
        if not part.get("metering_source"):
            violations.append(f"cost_parts 中 {label} 未登记 metering_source，计量来源须登记")
    for part_id in EXPECTED_COST_PART_IDS:
        if part_id not in seen_part_ids:
            violations.append(f"cost_parts 未登记 {part_id}，成本四部分须逐项登记")

    return {"ok": not violations, "violations": violations}


def summarize_duty_register(register: dict) -> dict:
    """汇总职责登记，给出职责计数、无责任人清单与成本缺失清单。"""
    duties = register.get("duties") or []
    cost_parts = register.get("cost_parts") or []
    without_owner_ids: list[str] = []
    registered_duty_ids: set[str] = set()
    for duty in duties:
        duty_id = duty.get("duty_id")
        if not duty_id:
            continue
        registered_duty_ids.add(duty_id)
        if not duty.get("owner"):
            without_owner_ids.append(duty_id)
    registered_part_ids = {part.get("part_id") for part in cost_parts if part.get("part_id")}
    return {
        "duty_count": len(duties),
        "missing_duty_ids": [d for d in EXPECTED_DUTY_IDS if d not in registered_duty_ids],
        "duties_without_owner_count": len(without_owner_ids),
        "duties_without_owner_ids": without_owner_ids,
        "cost_part_count": len(cost_parts),
        "missing_cost_parts": [p for p in EXPECTED_COST_PART_IDS if p not in registered_part_ids],
    }


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("用法: python -m ops.duty_register <register.json>", file=sys.stderr)
        return 2
    with open(argv[1], encoding="utf-8") as fh:
        register = json.load(fh)
    if isinstance(register, list):
        register = {"duties": register}
    report = audit_duty_register(register)
    report["summary"] = summarize_duty_register(register)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

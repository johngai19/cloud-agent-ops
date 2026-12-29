"""账号结构与计费绑定基线审计（第 2 章配套）。

审计对象是账号结构登记的字典形状，字段依据为第 2 章 2.2 节的
项目命名规则、2.4 节的标签约定、2.3 节的计费绑定与管理员分离
要求，以及 2.1 节的组织层高权绑定约束。项目逐项登记项目 ID、
是否收费、计费账号、计费管理员、项目管理员与标签；组织层绑
定逐项登记成员、角色与作用域。

审计内容为四类基线。项目命名为团队、用途、环境三段，全段小
写英文与连字符，环境段取值限于 prod、staging、dev、eval，同
一项目 ID 只许登记一次。标签含 team、env、workload、book 四
键，取值用小写英文与连字符，env 与 workload 的取值集合封闭。
收费项目须绑定计费账号，计费管理员与项目管理员不得为同一人。
组织层绑定超出账号管理与审计白名单的角色记入告警清单，白名
单为 organization_admin、organization_viewer、billing_admin 与
audit_viewer。

账号结构汇总函数处理一份完整登记，给出项目条数、无计费绑定
的收费项目清单、组织层绑定条数与超出白名单的绑定清单，供按
2.6 节的总装口径复核账号结构完整性。

命令行入口读取一个账号结构登记 JSON，输出审计结论、违规项、
告警项与汇总计数，存在违规时退出码为 1。
"""
from __future__ import annotations

import json
import re
import sys

# 命名、标签与白名单口径与第 2 章 2.1、2.2、2.4 节一致。
ENV_VALUES = ("prod", "staging", "dev", "eval")
WORKLOAD_VALUES = ("agent", "gateway", "evals", "infra")
REQUIRED_LABEL_KEYS = ("team", "env", "workload", "book")
ALLOWED_ORG_ROLES = (
    "organization_admin",
    "organization_viewer",
    "billing_admin",
    "audit_viewer",
)
_SEGMENT = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def _check_project_id(project_id: str, violations: list[str]) -> None:
    if not project_id:
        violations.append("projects 中存在未登记 project_id 的条目")
        return
    if project_id != project_id.lower() or not _SEGMENT.match(project_id):
        violations.append(
            f"projects 中 {project_id} 含大写或非法字符，项目命名须全段小写英文与连字符"
        )
        return
    segments = project_id.split("-")
    if len(segments) < 3:
        violations.append(
            f"projects 中 {project_id} 不足三段，项目命名须为团队、用途、环境三段"
        )
        return
    if segments[-1] not in ENV_VALUES:
        violations.append(
            f"projects 中 {project_id} 的环境段 {segments[-1]} 不在取值内，"
            "环境段取值为 prod、staging、dev、eval"
        )


def _check_labels(project_id: str, labels: dict, violations: list[str]) -> None:
    label = project_id or "(未登记编号)"
    for key in REQUIRED_LABEL_KEYS:
        if key not in labels:
            violations.append(f"projects 中 {label} 缺标签键 {key}，四键须齐备")
    for key, value in labels.items():
        if not isinstance(value, str) or not _SEGMENT.match(value):
            violations.append(
                f"projects 中 {label} 的标签 {key} 取值 {value} 不合规，"
                "取值须用小写英文与连字符"
            )
    env = labels.get("env")
    if env and env not in ENV_VALUES:
        violations.append(
            f"projects 中 {label} 的标签 env 取值 {env} 不在封闭集合内，"
            "取值为 prod、staging、dev、eval"
        )
    workload = labels.get("workload")
    if workload and workload not in WORKLOAD_VALUES:
        violations.append(
            f"projects 中 {label} 的标签 workload 取值 {workload} 不在封闭集合内，"
            "取值为 agent、gateway、evals、infra"
        )


def audit_account_baseline(register: dict) -> dict:
    """对一个账号结构登记执行四类基线审计，返回结论、违规项与告警项。"""
    violations: list[str] = []
    warnings: list[str] = []

    projects = register.get("projects") or []
    if not projects:
        violations.append("projects 为空，账号结构登记须逐项登记项目")
    seen_ids: set[str] = set()
    for project in projects:
        project_id = project.get("project_id") or ""
        _check_project_id(project_id, violations)
        if project_id:
            if project_id in seen_ids:
                violations.append(
                    f"projects 中编号 {project_id} 重复登记，同一项目只许登记一次"
                )
            seen_ids.add(project_id)
        _check_labels(project_id, project.get("labels") or {}, violations)
        if project.get("billable", True) and not project.get("billing_account"):
            violations.append(
                f"projects 中 {project_id or '(未登记编号)'} 为收费项目但未绑定计费账号，"
                "收费项目须绑计费账号"
            )
        overlap = set(project.get("billing_admins") or []) & set(
            project.get("project_admins") or []
        )
        if overlap:
            violations.append(
                f"projects 中 {project_id or '(未登记编号)'} 的计费管理员与项目管理员"
                f"重合（{', '.join(sorted(overlap))}），两类管理员须分离登记"
            )

    for binding in register.get("org_bindings") or []:
        if binding.get("scope") != "organization":
            continue
        role = binding.get("role") or ""
        if role not in ALLOWED_ORG_ROLES:
            warnings.append(
                f"org_bindings 中 {binding.get('member') or '(未登记成员)'} 在组织层"
                f"持有 {role or '(未登记角色)'}，超出账号管理与审计白名单"
            )

    return {"ok": not violations, "violations": violations, "warnings": warnings}


def summarize_account_baseline(register: dict) -> dict:
    """汇总账号结构登记，给出项目计数、无计费绑定清单与组织层告警清单。"""
    projects = register.get("projects") or []
    org_bindings = register.get("org_bindings") or []
    without_billing = [
        project.get("project_id")
        for project in projects
        if project.get("billable", True) and not project.get("billing_account")
    ]
    beyond = [
        f"{binding.get('member')}:{binding.get('role')}"
        for binding in org_bindings
        if binding.get("scope") == "organization"
        and (binding.get("role") or "") not in ALLOWED_ORG_ROLES
    ]
    return {
        "project_count": len(projects),
        "projects_without_billing": without_billing,
        "org_binding_count": len(org_bindings),
        "org_bindings_beyond_whitelist": beyond,
    }


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("用法: python -m ops.account_baseline <register.json>", file=sys.stderr)
        return 2
    with open(argv[1], encoding="utf-8") as fh:
        register = json.load(fh)
    if isinstance(register, list):
        register = {"projects": register}
    report = audit_account_baseline(register)
    report["summary"] = summarize_account_baseline(register)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

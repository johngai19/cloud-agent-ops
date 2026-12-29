"""IAM 与身份基线审计（第 3 章配套）。

审计对象是身份登记的字典形状，字段依据为第 3 章 3.1 节的最
小权限要求、3.2 节的服务账号与工作负载身份口径、3.3 节的密
钥发放与轮换口径、3.5 节的 Agent 独立身份登记、3.6 节的工具
作用域授予与 3.7 节的短时凭据口径。登记逐项记服务账号及其
负责人与评审周期、服务账号密钥的所属账号与年龄、项目层绑
定、Agent 身份登记、Agent 令牌有效期、工具作用域条目、模拟
授权与模拟名单、工作负载身份绑定。

审计内容为七类基线。服务账号密钥年龄上限为 90 天，单个账
号的密钥数量上限为 2 把。基本角色 owner、editor、viewer 在
项目层禁用，项目层绑定只许预定义角色与自定义角色。服务账
号登记须有负责人与正整数评审周期。Agent 身份登记须有身份
标识、所属 Agent、负责人与评审周期，同一身份被第二个
Agent 登记判违规。Agent 令牌有效期上限为 3600 秒。工具作
用域条目须逐项登记工具与模式，模式只许 read 与 write。模
拟授权须逐项出现在模拟名单内。登记为需要工作负载身份绑定
的服务账号须有对应的绑定条目。

身份汇总函数处理一份完整登记，给出服务账号条数、Agent 身
份条数、密钥条数、超龄密钥清单、基本角色绑定清单、超期令
牌清单与名单外模拟授权清单，供按 3.9 节的总装口径复核身份
登记完整性。

命令行入口读取一个身份登记 JSON，输出审计结论、违规项与
汇总计数，存在违规时退出码为 1。
"""
from __future__ import annotations

import json
import sys
from collections import Counter

# 上限与取值口径与第 3 章 3.1、3.3、3.6、3.7 节一致。
MAX_KEY_AGE_DAYS = 90
MAX_KEYS_PER_ACCOUNT = 2
MAX_AGENT_TOKEN_TTL_SECONDS = 3600
BASIC_ROLES = ("owner", "editor", "viewer")
VALID_SCOPE_MODES = ("read", "write")


def _is_basic_role(role: str) -> bool:
    return role in BASIC_ROLES or role in tuple(f"roles/{r}" for r in BASIC_ROLES)


def _check_registered_identity(
    kind: str, entry: dict, violations: list[str]
) -> None:
    label = entry.get("account_id") or entry.get("identity") or "(未登记标识)"
    if not entry.get("owner"):
        violations.append(
            f"{kind} 中 {label} 缺负责人，身份登记须逐项登记负责人"
        )
    cycle = entry.get("review_cycle_days")
    if not isinstance(cycle, int) or isinstance(cycle, bool) or cycle <= 0:
        violations.append(
            f"{kind} 中 {label} 的评审周期缺失或不是正整数，"
            "身份登记须逐项登记评审周期"
        )


def audit_iam_baseline(register: dict) -> dict:
    """对一个身份登记执行七类基线审计，返回结论与违规项。"""
    violations: list[str] = []
    warnings: list[str] = []

    service_accounts = register.get("service_accounts") or []
    if not service_accounts:
        violations.append(
            "service_accounts 为空，身份登记须逐项登记服务账号"
        )
    for account in service_accounts:
        _check_registered_identity("service_accounts", account, violations)

    keys = register.get("service_account_keys") or []
    for key in keys:
        age = key.get("age_days")
        if not isinstance(age, int) or isinstance(age, bool) or age < 0:
            violations.append(
                f"service_account_keys 中 {key.get('key_id') or '(未登记密钥)'} "
                "的年龄缺失或不是非负整数，密钥登记须逐项登记年龄"
            )
        elif age > MAX_KEY_AGE_DAYS:
            violations.append(
                f"service_account_keys 中 {key.get('key_id') or '(未登记密钥)'} "
                f"的年龄 {age} 天超过上限 {MAX_KEY_AGE_DAYS} 天，"
                "超龄密钥须轮换或吊销"
            )
    for account_id, count in Counter(
        key.get("account_id") for key in keys
    ).items():
        if count > MAX_KEYS_PER_ACCOUNT:
            violations.append(
                f"service_account_keys 中账号 {account_id or '(未登记账号)'} "
                f"的密钥数量 {count} 把超过上限 {MAX_KEYS_PER_ACCOUNT} 把，"
                "单账号密钥数量须收敛到上限内"
            )

    for binding in register.get("project_bindings") or []:
        if binding.get("scope") != "project":
            continue
        role = binding.get("role") or ""
        if _is_basic_role(role):
            violations.append(
                f"project_bindings 中 {binding.get('member') or '(未登记成员)'} "
                f"在项目层持有基本角色 {role}，基本角色在项目层禁用，"
                "项目层绑定只许预定义角色与自定义角色"
            )

    identities = register.get("agent_identities") or []
    if not identities:
        violations.append(
            "agent_identities 为空，身份登记须逐项登记 Agent 身份"
        )
    owner_by_identity: dict[str, str] = {}
    for entry in identities:
        _check_registered_identity("agent_identities", entry, violations)
        identity = entry.get("identity") or ""
        agent = entry.get("agent") or ""
        if identity and identity in owner_by_identity and owner_by_identity[identity] != agent:
            violations.append(
                f"agent_identities 中身份 {identity} 同时登记给 "
                f"{owner_by_identity[identity]} 与 {agent}，"
                "同一身份只许登记给一个 Agent，共用身份判违规"
            )
        if identity:
            owner_by_identity.setdefault(identity, agent)

    for token in register.get("agent_tokens") or []:
        ttl = token.get("ttl_seconds")
        if not isinstance(ttl, int) or isinstance(ttl, bool) or ttl <= 0:
            violations.append(
                f"agent_tokens 中 {token.get('identity') or '(未登记身份)'} "
                "的令牌有效期缺失或不是正整数，令牌登记须逐项登记有效期"
            )
        elif ttl > MAX_AGENT_TOKEN_TTL_SECONDS:
            violations.append(
                f"agent_tokens 中 {token.get('identity') or '(未登记身份)'} "
                f"的令牌有效期 {ttl} 秒超过上限 {MAX_AGENT_TOKEN_TTL_SECONDS} 秒，"
                "Agent 令牌有效期上限为一小时"
            )

    for scope in register.get("tool_scopes") or []:
        identity = scope.get("identity") or "(未登记身份)"
        if not scope.get("tool"):
            violations.append(
                f"tool_scopes 中身份 {identity} 的条目缺工具名，"
                "作用域条目须逐项登记工具与模式"
            )
        if scope.get("mode") not in VALID_SCOPE_MODES:
            violations.append(
                f"tool_scopes 中身份 {identity} 的工具 "
                f"{scope.get('tool') or '(未登记工具)'} 模式 "
                f"{scope.get('mode') or '(未登记模式)'} 不在取值内，"
                "作用域模式只许 read 与 write"
            )

    allowlist = {
        (grant.get("principal"), grant.get("target"))
        for grant in register.get("impersonation_allowlist") or []
    }
    for grant in register.get("impersonation_grants") or []:
        if (grant.get("principal"), grant.get("target")) not in allowlist:
            violations.append(
                f"impersonation_grants 中 {grant.get('principal') or '(未登记主体)'} "
                f"对 {grant.get('target') or '(未登记账号)'} 的模拟授权不在模拟名单内，"
                "模拟授权须逐项登记进模拟名单后才许授予"
            )

    bound_accounts = {
        binding.get("service_account")
        for binding in register.get("workload_identity_bindings") or []
    }
    for account in service_accounts:
        if account.get("workload_identity_required") and (
            account.get("account_id") not in bound_accounts
        ):
            violations.append(
                f"service_accounts 中 {account.get('account_id') or '(未登记账号)'} "
                "登记为需要工作负载身份绑定但无对应绑定条目，"
                "工作负载身份绑定须逐项齐备"
            )

    return {"ok": not violations, "violations": violations, "warnings": warnings}


def summarize_iam_baseline(register: dict) -> dict:
    """汇总身份登记，给出计数与四类缺口清单。"""
    keys = register.get("service_account_keys") or []
    bindings = register.get("project_bindings") or []
    tokens = register.get("agent_tokens") or []
    allowlist = {
        (grant.get("principal"), grant.get("target"))
        for grant in register.get("impersonation_allowlist") or []
    }
    return {
        "service_account_count": len(register.get("service_accounts") or []),
        "agent_identity_count": len(register.get("agent_identities") or []),
        "key_count": len(keys),
        "keys_over_age_limit": [
            key.get("key_id")
            for key in keys
            if isinstance(key.get("age_days"), int)
            and key["age_days"] > MAX_KEY_AGE_DAYS
        ],
        "basic_role_bindings": [
            f"{binding.get('member')}:{binding.get('role')}"
            for binding in bindings
            if binding.get("scope") == "project"
            and _is_basic_role(binding.get("role") or "")
        ],
        "tokens_over_ttl": [
            token.get("identity")
            for token in tokens
            if isinstance(token.get("ttl_seconds"), int)
            and token["ttl_seconds"] > MAX_AGENT_TOKEN_TTL_SECONDS
        ],
        "impersonation_grants_not_allowlisted": [
            f"{grant.get('principal')}:{grant.get('target')}"
            for grant in register.get("impersonation_grants") or []
            if (grant.get("principal"), grant.get("target")) not in allowlist
        ],
    }


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("用法: python -m ops.iam_baseline <register.json>", file=sys.stderr)
        return 2
    with open(argv[1], encoding="utf-8") as fh:
        register = json.load(fh)
    if isinstance(register, list):
        register = {"service_accounts": register}
    report = audit_iam_baseline(register)
    report["summary"] = summarize_iam_baseline(register)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

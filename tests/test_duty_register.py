"""第 1 章配套：运维职责登记审计的单元测试。

审计对象是运维职责登记的字典形状，检查八项职责逐项登记齐备
（责任人、现有流程与复核周期）与成本四部分登记完整（计量来源
逐项登记）两类基线；职责登记汇总函数给出职责计数、无责任人
条数与成本部分缺失清单。
"""
from ops.duty_register import audit_duty_register, summarize_duty_register

EXPECTED_DUTIES = [
    "deployment",
    "identity",
    "quota_entry",
    "observability",
    "evaluation",
    "cost_accounting",
    "incident_response",
    "model_change",
]

EXPECTED_COST_PARTS = ["model_tokens", "runtime_compute", "tool_calls", "storage"]


def base_register():
    duties = [
        {
            "duty_id": duty_id,
            "owner": "oncall-role",
            "process": "documented-runbook",
            "review_cadence_days": 30,
        }
        for duty_id in EXPECTED_DUTIES
    ]
    cost_parts = [
        {"part_id": part_id, "metering_source": "gateway-usage-log"}
        for part_id in EXPECTED_COST_PARTS
    ]
    return {"duties": duties, "cost_parts": cost_parts}


def test_compliant_register_passes():
    report = audit_duty_register(base_register())
    assert report["ok"] is True
    assert report["violations"] == []


def test_empty_duties_flagged():
    reg = base_register()
    reg["duties"] = []
    report = audit_duty_register(reg)
    assert report["ok"] is False
    assert any("duties" in v for v in report["violations"])


def test_missing_duty_flagged():
    reg = base_register()
    reg["duties"] = [d for d in reg["duties"] if d["duty_id"] != "evaluation"]
    report = audit_duty_register(reg)
    assert any("evaluation" in v for v in report["violations"])


def test_duty_without_owner_flagged():
    reg = base_register()
    reg["duties"][0]["owner"] = ""
    report = audit_duty_register(reg)
    assert any("owner" in v for v in report["violations"])


def test_duty_without_process_flagged():
    reg = base_register()
    del reg["duties"][1]["process"]
    report = audit_duty_register(reg)
    assert any("process" in v for v in report["violations"])


def test_duty_without_review_cadence_flagged():
    reg = base_register()
    reg["duties"][2]["review_cadence_days"] = None
    report = audit_duty_register(reg)
    assert any("review_cadence_days" in v for v in report["violations"])


def test_duty_with_nonpositive_review_cadence_flagged():
    reg = base_register()
    reg["duties"][3]["review_cadence_days"] = 0
    report = audit_duty_register(reg)
    assert any("review_cadence_days" in v for v in report["violations"])


def test_unknown_duty_id_flagged():
    reg = base_register()
    reg["duties"][0]["duty_id"] = "unknown-duty"
    report = audit_duty_register(reg)
    assert any("unknown-duty" in v for v in report["violations"])


def test_duplicate_duty_id_flagged():
    reg = base_register()
    reg["duties"].append(dict(reg["duties"][0]))
    report = audit_duty_register(reg)
    assert any("重复" in v for v in report["violations"])


def test_missing_cost_part_flagged():
    reg = base_register()
    reg["cost_parts"] = [p for p in reg["cost_parts"] if p["part_id"] != "storage"]
    report = audit_duty_register(reg)
    assert any("storage" in v for v in report["violations"])


def test_cost_part_without_metering_source_flagged():
    reg = base_register()
    reg["cost_parts"][0]["metering_source"] = ""
    report = audit_duty_register(reg)
    assert any("metering_source" in v for v in report["violations"])


def test_unknown_cost_part_flagged():
    reg = base_register()
    reg["cost_parts"][0]["part_id"] = "unknown-part"
    report = audit_duty_register(reg)
    assert any("unknown-part" in v for v in report["violations"])


def test_summarize_duty_register_counts_and_gaps():
    reg = base_register()
    reg["duties"][4]["owner"] = ""
    reg["cost_parts"] = [p for p in reg["cost_parts"] if p["part_id"] != "tool_calls"]
    summary = summarize_duty_register(reg)
    assert summary["duty_count"] == 8
    assert summary["duties_without_owner_count"] == 1
    assert summary["duties_without_owner_ids"] == ["evaluation"]
    assert summary["cost_part_count"] == 3
    assert summary["missing_cost_parts"] == ["tool_calls"]
    empty = summarize_duty_register({})
    assert empty["duty_count"] == 0
    assert empty["missing_cost_parts"] == EXPECTED_COST_PARTS

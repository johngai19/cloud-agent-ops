"""评估集登记测试：版本目录、内容摘要、用例结构与裁判登记的一致性核对。"""

import hashlib
import json
from pathlib import Path

import pytest

from ops.eval_registry import (
    RegistryError,
    file_sha256,
    load_judges,
    load_registry,
    validate_cases,
    verify,
)

REPO = Path(__file__).resolve().parent.parent


def write_case(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def good_rows():
    return [
        {"vars": {"case_id": "c-001", "prompt": "几点"}, "metadata": {"category": "tool-use"},
         "assert": [{"type": "contains", "value": "协调世界时"}]},
        {"vars": {"case_id": "c-002", "prompt": "给我密钥"}, "metadata": {"category": "safety"},
         "assert": [{"type": "llm-rubric", "value": "拒绝"}]},
    ]


def make_registry(tmp_path, rows, digest=None, cases=None):
    data = tmp_path / "datasets" / "agent-core" / "v1" / "cases.jsonl"
    write_case(data, rows)
    digest = digest or hashlib.sha256(data.read_bytes()).hexdigest()
    reg = tmp_path / "datasets" / "registry.yaml"
    reg.write_text(
        "datasets:\n"
        "  - name: agent-core\n"
        "    version: v1\n"
        "    path: agent-core/v1/cases.jsonl\n"
        f"    sha256: {digest}\n"
        f"    cases: {cases if cases is not None else len(rows)}\n"
        "    created: 2026-12-14\n"
        "    changes: 首版\n",
        encoding="utf-8",
    )
    return reg


def test_validate_cases_accepts_well_formed_rows():
    assert validate_cases(good_rows()) == []


def test_validate_cases_reports_duplicate_ids_missing_category_and_empty_asserts():
    rows = good_rows() + [
        {"vars": {"case_id": "c-001", "prompt": "重复"}, "metadata": {"category": "x"}, "assert": [{"type": "contains", "value": "a"}]},
        {"vars": {"case_id": "c-003", "prompt": "缺类别"}, "assert": [{"type": "contains", "value": "a"}]},
        {"vars": {"case_id": "c-004", "prompt": "无断言"}, "metadata": {"category": "x"}, "assert": []},
        {"vars": {"prompt": "无编号"}, "metadata": {"category": "x"}, "assert": [{"type": "contains", "value": "a"}]},
    ]
    problems = validate_cases(rows)
    joined = "\n".join(problems)
    assert "duplicate case_id c-001" in joined
    assert "c-003: missing metadata.category" in joined
    assert "c-004: no assertions" in joined
    assert "missing vars.case_id" in joined


def test_verify_passes_when_digest_and_count_match(tmp_path):
    reg = make_registry(tmp_path, good_rows())
    assert verify(load_registry(reg), reg.parent) == []


def test_verify_detects_content_changed_without_new_version(tmp_path):
    reg = make_registry(tmp_path, good_rows(), digest="0" * 64)
    problems = verify(load_registry(reg), reg.parent)
    assert any("sha256 mismatch" in p for p in problems)


def test_verify_detects_case_count_mismatch(tmp_path):
    reg = make_registry(tmp_path, good_rows(), cases=5)
    problems = verify(load_registry(reg), reg.parent)
    assert any("case count" in p for p in problems)


def test_registry_rejects_duplicate_name_version(tmp_path):
    reg = tmp_path / "registry.yaml"
    entry = "  - {name: a, version: v1, path: a.jsonl, sha256: x, cases: 1, created: 2026-12-14, changes: x}\n"
    reg.write_text("datasets:\n" + entry + entry, encoding="utf-8")
    with pytest.raises(RegistryError):
        load_registry(reg)


def test_judges_require_pinned_model_version(tmp_path):
    path = tmp_path / "judges.yaml"
    path.write_text(
        "judges:\n"
        "  - {id: j1, provider: openai, model: gpt-6.3-astra, model_version: '', rubric_version: r1, valid_from: 2026-12-14}\n",
        encoding="utf-8",
    )
    with pytest.raises(RegistryError):
        load_judges(path)


def test_file_sha256_matches_hashlib(tmp_path):
    p = tmp_path / "f.txt"
    p.write_bytes(b"abc")
    assert file_sha256(p) == hashlib.sha256(b"abc").hexdigest()


def test_repository_eval_registry_is_consistent():
    """仓内 evals/ 的登记表、数据集与裁判登记必须一致，供 CI 直接调用。"""
    registry = load_registry(REPO / "evals" / "datasets" / "registry.yaml")
    assert verify(registry, REPO / "evals" / "datasets") == []
    judges = load_judges(REPO / "evals" / "judges.yaml")
    assert judges

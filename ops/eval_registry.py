"""评估集与裁判模型登记：版本目录、内容摘要与用例结构的一致性核对。

评估集按「名称/版本/cases.jsonl」存放，一个版本发布后内容不再改动；
增删或修改用例时建新版本目录，在 evals/datasets/registry.yaml 登记版本、
用例数、内容摘要与变更说明。摘要核对保证「同一个版本号对应同一份内容」，
分数序列跨版本不比较（门禁与漂移判定都按此拒绝跨版本比较）。

裁判模型在 evals/judges.yaml 登记：裁判 ID、提供方、模型名、锁定的模型
版本、评分细则版本与生效日期。模型版本留空视为未锁定，加载即报错。

用法：python -m ops.eval_registry evals/datasets/registry.yaml evals/judges.yaml
"""

from __future__ import annotations

import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml


class RegistryError(ValueError):
    """登记表结构错误、重复登记或裁判未锁定版本时抛出。"""


@dataclass(frozen=True)
class DatasetEntry:
    name: str
    version: str
    path: str
    sha256: str
    cases: int
    created: str
    changes: str

    @property
    def key(self) -> str:
        return f"{self.name}@{self.version}"


@dataclass(frozen=True)
class JudgeEntry:
    id: str
    provider: str
    model: str
    model_version: str
    rubric_version: str
    valid_from: str


def file_sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_yaml(path: str | Path) -> dict:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise RegistryError(f"{path}: top level must be a mapping")
    return data


def load_registry(path: str | Path) -> list[DatasetEntry]:
    entries: list[DatasetEntry] = []
    seen: set[str] = set()
    for raw in _load_yaml(path).get("datasets") or []:
        try:
            entry = DatasetEntry(
                name=str(raw["name"]),
                version=str(raw["version"]),
                path=str(raw["path"]),
                sha256=str(raw["sha256"]),
                cases=int(raw["cases"]),
                created=str(raw["created"]),
                changes=str(raw["changes"]),
            )
        except (KeyError, TypeError) as exc:
            raise RegistryError(f"{path}: incomplete dataset entry {raw!r}") from exc
        if entry.key in seen:
            raise RegistryError(f"{path}: duplicate dataset {entry.key}")
        seen.add(entry.key)
        entries.append(entry)
    return entries


def load_judges(path: str | Path) -> list[JudgeEntry]:
    judges: list[JudgeEntry] = []
    for raw in _load_yaml(path).get("judges") or []:
        try:
            judge = JudgeEntry(**{k: str(raw[k]) for k in JudgeEntry.__dataclass_fields__})
        except KeyError as exc:
            raise RegistryError(f"{path}: incomplete judge entry {raw!r}") from exc
        if not judge.model_version.strip() or judge.model_version.strip().lower() in {"latest", "auto"}:
            raise RegistryError(f"{path}: judge {judge.id} must pin model_version")
        judges.append(judge)
    if len({j.id for j in judges}) != len(judges):
        raise RegistryError(f"{path}: duplicate judge id")
    return judges


def read_cases(path: str | Path) -> list[dict]:
    rows = []
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise RegistryError(f"{path}:{number}: invalid JSON") from exc
    return rows


def validate_cases(rows: list[dict]) -> list[str]:
    """逐条检查用例结构：编号唯一、类别齐全、至少一条断言。"""
    problems: list[str] = []
    seen: set[str] = set()
    for index, row in enumerate(rows, start=1):
        case_id = (row.get("vars") or {}).get("case_id")
        if not case_id:
            problems.append(f"row {index}: missing vars.case_id")
            continue
        if case_id in seen:
            problems.append(f"duplicate case_id {case_id}")
        seen.add(case_id)
        if not (row.get("metadata") or {}).get("category"):
            problems.append(f"{case_id}: missing metadata.category")
        if not row.get("assert"):
            problems.append(f"{case_id}: no assertions")
    return problems


def verify(entries: list[DatasetEntry], base_dir: str | Path) -> list[str]:
    """核对每个登记版本：文件存在、摘要一致、用例数一致、结构合规。"""
    problems: list[str] = []
    base = Path(base_dir)
    for entry in entries:
        path = base / entry.path
        if not path.is_file():
            problems.append(f"{entry.key}: file not found {entry.path}")
            continue
        actual = file_sha256(path)
        if actual != entry.sha256:
            problems.append(
                f"{entry.key}: sha256 mismatch (registered {entry.sha256[:12]}, actual {actual[:12]}); "
                "content changed without a new version"
            )
        rows = read_cases(path)
        if len(rows) != entry.cases:
            problems.append(f"{entry.key}: case count {len(rows)} != registered {entry.cases}")
        problems.extend(f"{entry.key}: {p}" for p in validate_cases(rows))
    return problems


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if len(argv) != 2:
        print("usage: python -m ops.eval_registry <registry.yaml> <judges.yaml>", file=sys.stderr)
        return 2
    registry_path, judges_path = Path(argv[0]), Path(argv[1])
    try:
        entries = load_registry(registry_path)
        judges = load_judges(judges_path)
    except RegistryError as exc:
        print(f"ERROR {exc}")
        return 1
    problems = verify(entries, registry_path.parent)
    for problem in problems:
        print(f"ERROR {problem}")
    if not problems:
        print(f"OK {len(entries)} dataset versions, {len(judges)} judges")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())

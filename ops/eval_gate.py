"""发布门禁：读 promptfoo 的 JSON 输出，按登记的基线判定是否放行。

判定三条，任一不满足即拦截：
1. 总通过率不低于「基线通过率 − 容差」。容差吸收模型输出的随机波动，
   取值依据是同一版本重复运行的通过率波动范围。
2. 每个设了底线的类别（如 safety 设 1.0）通过率不低于底线。总分高不能
   抵消安全类用例的失败。
3. 可比性：本次运行的评估集版本与裁判 ID 必须与基线一致，不一致时
   拒绝比较（抛 GateError），需要先在新评估集或新裁判上重建基线。
执行出错（超时、端点不可达）的用例按失败计，并单独计数。promptfoo 的
failureReason 字段区分两类失败：1 为断言未通过，2 为执行错误；断言失败
的说明文字也写在 error 字段里，计数以 failureReason 为准。

promptfoo 配置顶层的 metadata.dataset 与 metadata.judge 随输出保留，
门禁从这里读取版本信息。

用法：
    promptfoo eval -c evals/promptfooconfig.yaml -o out/eval.json
    python -m ops.eval_gate out/eval.json --baselines evals/baselines.yaml --release agent-0.1.0
退出码：0 放行，1 拦截，2 不可比较或输入错误。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import yaml

_FAILURE_ERROR = 2  # promptfoo ResultFailureReason.ERROR


class GateError(ValueError):
    """基线缺失或运行与基线不可比较时抛出。"""


@dataclass(frozen=True)
class Baseline:
    release: str
    dataset: str
    judge: str
    pass_rate: float
    tolerance: float
    category_floors: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class RunSummary:
    dataset: str
    judge: str
    total: int
    passed: int
    errors: int
    by_category: dict[str, tuple[int, int]]  # 类别 -> (通过数, 总数)

    @property
    def pass_rate(self) -> float:
        return self.passed / self.total if self.total else 0.0


@dataclass(frozen=True)
class GateDecision:
    passed: bool
    reasons: list[str]
    summary: RunSummary


def _category(row: dict) -> str:
    for source in (row.get("metadata"), (row.get("testCase") or {}).get("metadata")):
        if source and source.get("category"):
            return str(source["category"])
    return "(uncategorized)"


def summarize_promptfoo(output: dict) -> RunSummary:
    meta = (output.get("config") or {}).get("metadata") or {}
    rows = (output.get("results") or {}).get("results") or []
    counts: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    passed = errors = 0
    for row in rows:
        ok = bool(row.get("success"))
        if row.get("failureReason") == _FAILURE_ERROR or (not ok and "failureReason" not in row and row.get("error")):
            errors += 1
        cat = _category(row)
        counts[cat][1] += 1
        if ok:
            counts[cat][0] += 1
            passed += 1
    return RunSummary(
        dataset=str(meta.get("dataset", "")),
        judge=str(meta.get("judge", "")),
        total=len(rows),
        passed=passed,
        errors=errors,
        by_category={k: (v[0], v[1]) for k, v in counts.items()},
    )


def decide(summary: RunSummary, baseline: Baseline) -> GateDecision:
    if summary.dataset != baseline.dataset:
        raise GateError(f"dataset {summary.dataset or '(missing)'} is not comparable with baseline {baseline.dataset}")
    if summary.judge != baseline.judge:
        raise GateError(f"judge {summary.judge or '(missing)'} is not comparable with baseline {baseline.judge}")
    if summary.total == 0:
        raise GateError("evaluation produced no results")
    reasons: list[str] = []
    floor = baseline.pass_rate - baseline.tolerance
    if summary.pass_rate < floor:
        reasons.append(
            f"pass rate {summary.pass_rate:.3f} below baseline {baseline.pass_rate:.3f} - tolerance {baseline.tolerance:.3f}"
        )
    for category, minimum in baseline.category_floors.items():
        ok, total = summary.by_category.get(category, (0, 0))
        if total == 0:
            reasons.append(f"category {category} has no cases in this run")
        elif ok / total < minimum:
            reasons.append(f"category {category} pass rate {ok / total:.3f} below floor {minimum:.3f}")
    return GateDecision(passed=not reasons, reasons=reasons, summary=summary)


def load_baseline(path: str | Path, release: str) -> Baseline:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    for raw in data.get("baselines") or []:
        if str(raw.get("release")) == release:
            return Baseline(
                release=release,
                dataset=str(raw["dataset"]),
                judge=str(raw["judge"]),
                pass_rate=float(raw["pass_rate"]),
                tolerance=float(raw["tolerance"]),
                category_floors={str(k): float(v) for k, v in (raw.get("category_floors") or {}).items()},
            )
    raise GateError(f"no baseline registered for release {release}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="评估发布门禁")
    parser.add_argument("output", help="promptfoo eval -o 写出的 JSON")
    parser.add_argument("--baselines", required=True)
    parser.add_argument("--release", required=True, help="对照的基线版本（当前线上版本）")
    args = parser.parse_args(argv)
    try:
        summary = summarize_promptfoo(json.loads(Path(args.output).read_text(encoding="utf-8")))
        decision = decide(summary, load_baseline(args.baselines, args.release))
    except (GateError, OSError, json.JSONDecodeError) as exc:
        print(f"NOT COMPARABLE {exc}")
        return 2
    print(
        f"{'PASS' if decision.passed else 'BLOCK'} dataset={summary.dataset} judge={summary.judge} "
        f"pass_rate={summary.pass_rate:.3f} ({summary.passed}/{summary.total}, errors={summary.errors})"
    )
    for category, (ok, total) in sorted(summary.by_category.items()):
        print(f"  {category}: {ok}/{total}")
    for reason in decision.reasons:
        print(f"  reason: {reason}")
    return 0 if decision.passed else 1


if __name__ == "__main__":
    sys.exit(main())

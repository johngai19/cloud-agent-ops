"""线上抽样评估：确定性抽样、分窗通过率与漂移超限的处置判定。

抽样按任务 ID 加盐取哈希，同一任务在任何副本上得到同一抽样结论，
重放与补评时抽到的样本不变；盐按月轮换，避免固定的一批任务 ID 长期
落在样本外。人工接管、用户投诉一类标签的任务不受比例限制，全部进入
评估。

被抽中的任务由裁判模型离线打分（打分流程与离线评估共用评分细则），
结果以 GradedSample 形式汇入本模块，按时间窗（如自然日）统计通过率，
与发布时登记的基线比较：
- 样本数不足 min_samples 的窗口不参与判定，结论为 insufficient；
- 序列内裁判 ID 不一致时结论为 judge_changed，先在新裁判上重建基线；
- 最近一个窗口跌幅超过 review_drop，结论为 review（人工复核）；
- 最近 consecutive_windows 个窗口跌幅都超过 rollback_drop，结论为
  rollback（回滚到上一发布版本，处置流程见第 17 章）。

命令行：python -m ops.online_eval graded.jsonl --baseline-pass-rate 0.90 ...
输入每行一条打分记录（task_id、window、passed、judge、release），按时间
顺序排列。退出码：0 正常，1 样本不足或裁判变更，2 复核，3 回滚。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import OrderedDict
from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class Sampler:
    rate: float
    salt: str
    always: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if not 0.0 <= self.rate <= 1.0:
            raise ValueError("rate must be within [0, 1]")

    def should_sample(self, task_id: str, tags: Iterable[str] = ()) -> bool:
        if self.always.intersection(tags):
            return True
        digest = hashlib.sha256(f"{self.salt}:{task_id}".encode()).digest()
        bucket = int.from_bytes(digest[:8], "big") / 2**64
        return bucket < self.rate


@dataclass(frozen=True)
class GradedSample:
    task_id: str
    window: str
    passed: bool
    judge: str
    release: str


@dataclass(frozen=True)
class WindowStat:
    window: str
    samples: int
    passed: int
    judges: frozenset[str]
    releases: frozenset[str]

    @property
    def pass_rate(self) -> float:
        return self.passed / self.samples if self.samples else 0.0


@dataclass(frozen=True)
class DriftPolicy:
    baseline_pass_rate: float
    review_drop: float
    rollback_drop: float
    min_samples: int
    consecutive_windows: int

    def __post_init__(self) -> None:
        if not 0 < self.review_drop <= self.rollback_drop:
            raise ValueError("require 0 < review_drop <= rollback_drop")
        if self.min_samples < 1 or self.consecutive_windows < 1:
            raise ValueError("min_samples and consecutive_windows must be >= 1")


@dataclass(frozen=True)
class DriftDecision:
    action: str  # none | review | rollback | insufficient | judge_changed
    detail: str
    release: str = ""


def window_stats(samples: Iterable[GradedSample]) -> list[WindowStat]:
    """按窗口聚合，窗口按首次出现的顺序排列（调用方按时间顺序给出样本）。"""
    groups: OrderedDict[str, list[GradedSample]] = OrderedDict()
    for sample in samples:
        groups.setdefault(sample.window, []).append(sample)
    return [
        WindowStat(
            window=window,
            samples=len(items),
            passed=sum(1 for s in items if s.passed),
            judges=frozenset(s.judge for s in items),
            releases=frozenset(s.release for s in items),
        )
        for window, items in groups.items()
    ]


def evaluate_drift(samples: Iterable[GradedSample], policy: DriftPolicy) -> DriftDecision:
    stats = [s for s in window_stats(samples) if s.samples >= policy.min_samples]
    if not stats:
        return DriftDecision("insufficient", "no window reaches min_samples")
    judges = frozenset().union(*(s.judges for s in stats))
    if len(judges) > 1:
        return DriftDecision("judge_changed", f"judges in series: {sorted(judges)}")
    latest = stats[-1]
    release = min(latest.releases) if len(latest.releases) == 1 else ",".join(sorted(latest.releases))
    recent = stats[-policy.consecutive_windows:]
    drops = [policy.baseline_pass_rate - s.pass_rate for s in recent]
    if len(recent) == policy.consecutive_windows and all(d > policy.rollback_drop for d in drops):
        return DriftDecision(
            "rollback",
            f"{len(recent)} consecutive windows below baseline by more than {policy.rollback_drop:.3f}",
            release=release,
        )
    if policy.baseline_pass_rate - latest.pass_rate > policy.review_drop:
        return DriftDecision(
            "review", f"window {latest.window} pass rate {latest.pass_rate:.3f}", release=release
        )
    return DriftDecision("none", f"window {latest.window} pass rate {latest.pass_rate:.3f}", release=release)


_EXIT_CODES = {"none": 0, "insufficient": 1, "judge_changed": 1, "review": 2, "rollback": 3}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="线上抽样评估的漂移判定")
    parser.add_argument("graded", help="打分记录 JSON Lines，按时间顺序")
    parser.add_argument("--baseline-pass-rate", type=float, required=True)
    parser.add_argument("--review-drop", type=float, default=0.05)
    parser.add_argument("--rollback-drop", type=float, default=0.10)
    parser.add_argument("--min-samples", type=int, default=50)
    parser.add_argument("--consecutive-windows", type=int, default=2)
    args = parser.parse_args(argv)
    policy = DriftPolicy(
        baseline_pass_rate=args.baseline_pass_rate,
        review_drop=args.review_drop,
        rollback_drop=args.rollback_drop,
        min_samples=args.min_samples,
        consecutive_windows=args.consecutive_windows,
    )
    with open(args.graded, encoding="utf-8") as handle:
        samples = [
            GradedSample(
                task_id=str(row["task_id"]),
                window=str(row["window"]),
                passed=bool(row["passed"]),
                judge=str(row["judge"]),
                release=str(row["release"]),
            )
            for row in (json.loads(line) for line in handle if line.strip())
        ]
    for stat in window_stats(samples):
        print(f"window {stat.window}: {stat.passed}/{stat.samples} pass_rate={stat.pass_rate:.3f}")
    decision = evaluate_drift(samples, policy)
    print(f"{decision.action} {decision.detail} release={decision.release}")
    return _EXIT_CODES[decision.action]


if __name__ == "__main__":
    sys.exit(main())

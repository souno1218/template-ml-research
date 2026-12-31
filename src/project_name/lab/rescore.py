"""過去の施策を、別の指標で計算し直す (再学習も再推論もしない)。

物差しを変える前に、順位と判定がどう変わるかを人間に見せるために使う。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from project_name.lab.judge import Verdict, Yardstick, classify
from project_name.lab.results import Result, by_variant
from project_name.lab.samples import Samples
from project_name.lab.stats import paired_difference

KEPT_STATES = ("adopted", "provisional")


@dataclass(frozen=True)
class Subject:
    """計算し直す施策。base は基準線の案の名前。"""

    experiment: str
    state: str
    base: str


@dataclass(frozen=True)
class Row:
    """1 つの案の、前の物差しと新しい物差しでの結果。値と順位は (前, 新)。"""

    experiment: str
    state: str
    variant: str
    values: tuple[float, float]
    ranks: tuple[int, int]
    verdicts: tuple[Verdict, Verdict] | None  # 基準線は None

    @property
    def is_changed(self) -> bool:
        return self.verdicts is not None and self.verdicts[0] is not self.verdicts[1]


@dataclass
class Rescored:
    rows: list[Row] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)  # 計算し直せなかった run と、その理由


def rescore(subject: Subject, results: list[Result], old: Yardstick, new: Yardstick) -> Rescored:
    """1 つの施策を計算し直す。"""
    experiment, base = subject.experiment, subject.base
    out = Rescored()
    samples: dict[str, dict[int, Samples]] = {}
    for variant, runs in by_variant(results).items():
        for seed, result in runs.items():
            try:
                samples.setdefault(variant, {})[seed] = _readable(result, old, new)
            except (KeyError, ValueError) as e:
                out.skipped.append(f"{experiment} {variant} seed {seed}: {e.args[0]}")
    values = {v: _values(runs, old, new) for v, runs in samples.items()}
    ranks = {v: _ranks(values, v, old, new) for v in values}
    for variant, runs in samples.items():
        verdicts = None
        if variant != base and base in samples:
            try:
                verdicts = _verdicts(samples[base], runs, old, new)
            except ValueError as e:
                out.skipped.append(f"{experiment} {variant}: {e}")
        out.rows.append(
            Row(experiment, subject.state, variant, values[variant], ranks[variant], verdicts)
        )
    return out


def render(rescored: Rescored, old_name: str, new_name: str) -> str:
    lines = [
        f"# {new_name} での計算し直し",
        "",
        "`uv run scripts/rescore.py` が作る (再学習・再推論なし)。順位は施策の中での順位。",
        "",
        f"| 施策 | 状態 | 案 | {old_name} | {new_name} | 順位 | 判定 |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in rescored.rows:
        verdict = "基準線" if r.verdicts is None else _arrow(*r.verdicts)
        lines.append(
            f"| {r.experiment} | {r.state} | {r.variant} | {r.values[0]:.4g} | {r.values[1]:.4g} | "
            f"{_arrow(*r.ranks)} | {verdict} |"
        )
    affected = [r for r in rescored.rows if r.is_changed and r.state in KEPT_STATES]
    lines += ["", "## 判定が変わる、採用・仮採用の施策", ""]
    lines += [
        f"- {r.experiment} {r.variant}: {_arrow(*r.verdicts)}" for r in affected if r.verdicts
    ] or ["なし"]
    if rescored.skipped:
        lines += ["", "## 計算し直せなかったもの (要るなら測り直す)", ""]
        lines += [f"- {s}" for s in rescored.skipped]
    return "\n".join(lines) + "\n"


def _arrow(old: object, new: object) -> str:
    return f"{old}" if old == new else f"{old} → **{new}**"


def _readable(result: Result, old: Yardstick, new: Yardstick) -> Samples:
    """両方の指標を計算できる記録。できなければ理由つきのエラー。"""
    samples = result.samples()
    if samples is None:
        raise ValueError("1 件ごとの記録がない")
    for y in (old, new):
        y.metric.value(samples)
    return samples


def _values(runs: dict[int, Samples], old: Yardstick, new: Yardstick) -> tuple[float, float]:
    def mean(y: Yardstick) -> float:
        return sum(y.metric.value(s) for s in runs.values()) / len(runs)

    return mean(old), mean(new)


def _ranks(
    values: dict[str, tuple[float, float]], variant: str, old: Yardstick, new: Yardstick
) -> tuple[int, int]:
    def rank(position: int, y: Yardstick) -> int:
        goodness = {v: y.metric.sign * pair[position] for v, pair in values.items()}
        return 1 + sum(g > goodness[variant] for g in goodness.values())

    return rank(0, old), rank(1, new)


def _verdicts(
    base: dict[int, Samples], cand: dict[int, Samples], old: Yardstick, new: Yardstick
) -> tuple[Verdict, Verdict]:
    def verdict(y: Yardstick) -> Verdict:
        return classify(paired_difference(y.metric, base, cand).interval, y.tolerance)

    return verdict(old), verdict(new)

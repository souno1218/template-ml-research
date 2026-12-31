"""比較の 1 枚 (results/card.md): 人間が採否を選ぶための材料。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from project_name.lab.judge import Verdict, Yardstick, advise, classify, cost_ratios, weigh
from project_name.lab.results import Result
from project_name.lab.samples import Samples
from project_name.lab.splits import CHECKED
from project_name.lab.stats import (
    Difference,
    Interval,
    detectable_difference,
    metric_interval,
    paired_difference,
    units_needed,
)

CHOICES = "採用 / 仮採用 / 計算を足す / 不採用 / 保留"
MIN_SEEDS, MIN_UNITS = 3, 30
COST_LABELS = {
    "params": "パラメータ",
    "train_sec": "学習時間",
    "infer_sec": "推論時間",
    "peak_mem_mb": "最大メモリ",
}


@dataclass(frozen=True)
class Comparison:
    """基準線と 1 つの案の比較。"""

    variant: str
    yardstick: Yardstick
    base_value: Interval
    value: Interval
    difference: Difference
    watch: dict[str, Difference]
    cost: dict[str, float]
    config_changes: list[str]
    notes: list[str]

    @property
    def verdict(self) -> Verdict:
        return classify(self.difference.interval, self.yardstick.tolerance)


def compare(
    yardstick: Yardstick, variant: str, base: Mapping[int, Result], cand: Mapping[int, Result]
) -> Comparison:
    """基準線と案を比べる。base、cand: {seed: 結果}。比べられないときは ValueError。"""
    _require_same_data([*base.values(), *cand.values()])
    base_samples, cand_samples = _samples(base), _samples(cand)
    difference = paired_difference(yardstick.metric, base_samples, cand_samples)
    seeds = list(difference.per_seed)
    pairs = [(base[s], cand[s]) for s in seeds]
    return Comparison(
        variant=variant,
        yardstick=yardstick,
        base_value=metric_interval(yardstick.metric, {s: base_samples[s] for s in seeds}),
        value=metric_interval(yardstick.metric, {s: cand_samples[s] for s in seeds}),
        difference=difference,
        watch={m.name: paired_difference(m, base_samples, cand_samples) for m in yardstick.watch},
        cost=cost_ratios(_mean_cost([b for b, _ in pairs]), _mean_cost([c for _, c in pairs])),
        config_changes=config_changes(pairs[0][0].config, pairs[0][1].config),
        notes=[
            *_exploration_notes(yardstick, pairs),
            *_direction_notes(difference.interval, yardstick.tolerance),
            *_reliability_notes(difference, base.keys() ^ cand.keys()),
            *_split_notes(pairs),
            *_machine_notes(pairs),
        ],
    )


def config_changes(base: dict[str, Any], cand: dict[str, Any], prefix: str = "") -> list[str]:
    """設定の違い (「キー: 前 → 後」)。"""
    out = []
    for key in sorted(base.keys() | cand.keys()):
        old, new = base.get(key), cand.get(key)
        name = f"{prefix}{key}"
        if isinstance(old, dict) or isinstance(new, dict):
            out += config_changes(
                old if isinstance(old, dict) else {},
                new if isinstance(new, dict) else {},
                f"{name}.",
            )
        elif old != new:
            shown = ["なし" if v is None else repr(v) for v in (old, new)]
            out.append(f"{name}: {shown[0]} → {shown[1]}")
    return out


def render_card(exp_id: str, title: str, base: str, comparisons: Sequence[Comparison]) -> str:
    lines = [
        f"# {exp_id} の比較: {title}",
        "",
        "`uv run scripts/compare.py` が作る (手で編集しない)。"
        "差は、正なら案が良い向きに揃えてある。"
        "おすすめは機械的な分類で、決めるのは人間。",
        "",
        f"基準線: `{base}`",
    ]
    for c in comparisons:
        lines += ["", *_render_comparison(c)]
    return "\n".join(lines) + "\n"


def render_plan(comparisons: Sequence[Comparison]) -> str:
    """この件数でどこまで見分けられるか。次の施策の予算を決めるのに使う。"""
    lines = [
        "| 案 | 今の件数 (まとまり) | 見分けられる差 | 許す幅 | 「ほぼ同じ」と言うのに要る件数 |",
        "|---|---|---|---|---|",
    ]
    for c in comparisons:
        d, m = c.difference.interval, c.yardstick.tolerance
        needed = f"{units_needed(d, m):,}" if m > 0 else "—"
        lines.append(
            f"| {c.variant} | {d.units:,} | {detectable_difference(d):.3g} | {m:g} | {needed} |"
        )
    return "\n".join(lines) + "\n\n8 割の確率で言えるための目安。seed は今と同じ数とする。\n"


def format_interval(i: Interval, *, signed: bool = False) -> str:
    f = "+.4g" if signed else ".4g"
    return f"{i.mean:{f}} ({i.lo:{f}} 〜 {i.hi:{f}})"


def _render_comparison(c: Comparison) -> list[str]:
    y, per_seed = c.yardstick, c.difference.per_seed
    is_higher_better = y.metric.better == "higher"
    direction = "大きいほど良い" if is_higher_better else "小さいほど良い"
    seeds = " / ".join(f"{v:+.4g}" for v in per_seed.values())
    cost = "、".join(f"{COST_LABELS.get(k, k)} {r - 1:+.0%}" for k, r in c.cost.items())
    rows = [
        ("判定", f"**{c.verdict}**"),
        ("主の指標", f"{y.metric.name} ({direction})、許す悪化の幅 {y.tolerance:g}"),
        ("差 (95% 区間)", format_interval(c.difference.interval, signed=True)),
        ("seed ごとの差", f"{seeds} (seed {', '.join(map(str, per_seed))})"),
        ("値", f"基準線 {format_interval(c.base_value)} → 案 {format_interval(c.value)}"),
        *(
            (f"参考: {name} の差", format_interval(d.interval, signed=True))
            for name, d in c.watch.items()
        ),
        ("重さ", f"{weigh(c.cost)}{f' ({cost})' if cost else ''}"),
        ("設定の違い", "<br>".join(f"`{x}`" for x in c.config_changes) or "なし"),
        ("おすすめの基本", advise(c.verdict, weigh(c.cost))),
        ("選べること", CHOICES),
    ]
    notes = [f"- {n}" for n in c.notes]
    return [
        f"## {c.variant}",
        "",
        "| 項目 | 内容 |",
        "|---|---|",
        *(f"| {k} | {v} |" for k, v in rows),
        *(["", "気をつけること:", "", *notes] if notes else []),
    ]


def _samples(results: Mapping[int, Result]) -> dict[int, Samples]:
    out = {}
    for seed, r in results.items():
        samples = r.samples()
        if samples is None:
            raise ValueError(
                f"{r.variant} seed {seed} の 1 件ごとの記録がない "
                f"(scripts/fetch.py で取り出すか、測り直す)"
            )
        out[seed] = samples
    return out


def _require_same_data(results: Sequence[Result]) -> None:
    used = {
        (d.get("version"), d.get("split"), d.get("sha256"))
        for d in ((r.meta.get("data") or {}) for r in results)
    }
    if len(used) > 1:
        raise ValueError(f"評価データが違う run は比べられない: {sorted(map(str, used))}")


def _mean_cost(results: Sequence[Result]) -> dict[str, float]:
    keys = set.intersection(*(set(r.cost) for r in results))
    return {
        k: sum(r.cost[k] for r in results) / len(results)
        for k in sorted(
            keys, key=lambda k: (list(COST_LABELS).index(k) if k in COST_LABELS else 99, k)
        )
    }


def _exploration_notes(y: Yardstick, pairs: Sequence[tuple[Result, Result]]) -> list[str]:
    """計算の前に決めた物差しと違うなら、探索の結果だと書く。"""
    for r in (r for pair in pairs for r in pair):
        planned = r.meta.get("ruler")
        if not planned:
            return ["**探索**: 計算の前に決めた物差しの記録がない。採用の前に確かめ直す"]
        if (planned["metric"], planned["tolerance"]) != (y.metric.name, y.tolerance):
            return [
                f"**探索**: 計算の前に決めた物差し"
                f" ({planned['metric']}、幅 {planned['tolerance']:g})"
                " と違う。採用の前に、新しい seed かまだ見ていないデータで確かめ直す"
            ]
    return []


def _direction_notes(difference: Interval, tolerance: float) -> list[str]:
    if difference.hi < 0 and classify(difference, tolerance) is Verdict.SIMILAR:
        return ["差は許す幅の中だが、わずかに悪いことははっきりしている (区間が 0 より下)"]
    return []


def _reliability_notes(difference: Difference, unpaired_seeds: set[int]) -> list[str]:
    out = []
    if unpaired_seeds:
        out.append(f"片方にしかない seed {sorted(unpaired_seeds)} は使っていない")
    if len(difference.per_seed) < MIN_SEEDS:
        out.append(
            f"seed が {len(difference.per_seed)} 個。学習の乱数による揺れは、区間に入っていない"
        )
    if difference.interval.units < MIN_UNITS:
        out.append(f"独立な単位が {difference.interval.units} 個しかない。区間は狭すぎることがある")
    return out


def _split_notes(pairs: Sequence[tuple[Result, Result]]) -> list[str]:
    checks = {
        str(data["split_check"])
        for pair in pairs
        for r in pair
        if (data := r.meta.get("data") or {}).get("split_check", CHECKED) != CHECKED
    }
    return [f"分割の検査が済んでいない: {c}" for c in sorted(checks)]


def _machine_notes(pairs: Sequence[tuple[Result, Result]]) -> list[str]:
    devices = {str(r.meta.get("device")) for pair in pairs for r in pair}
    if len(devices) == 1:
        return []
    return [f"計算したデバイスが違う ({', '.join(sorted(devices))})。重さと値の差に混ざる"]

"""案と基準線を比べた結果の呼び方と、おすすめの基本。

決めるのは人間。ここで出すのは、判断の材料を同じ言葉で揃えるための分類だけ。
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from project_name.eval.metrics import Metric
from project_name.lab.stats import Interval

SAME_COST = 0.02  # 重さの差がこの割合以内なら、同じとみなす


@dataclass(frozen=True)
class Yardstick:
    """1 つの比較で使う物差し。"""

    metric: Metric
    tolerance: float
    watch: tuple[Metric, ...] = ()


class Verdict(StrEnum):
    BETTER = "上回る"
    SIMILAR = "ほぼ同じ"
    WORSE = "劣る"
    UNKNOWN = "まだ分からない"


class Weight(StrEnum):
    """重さ (パラメータ数・時間・メモリ) を基準線と比べた結果。"""

    LIGHTER = "軽い"
    SAME = "同じ"
    HEAVIER = "重い"
    MIXED = "一長一短"
    UNKNOWN = "記録がない"


def classify(difference: Interval, tolerance: float) -> Verdict:
    """差 (正なら案が良い) の 95% 区間と、許す悪化の幅から、呼び方を決める。"""
    if math.isnan(difference.lo) or math.isnan(difference.hi):
        return Verdict.UNKNOWN
    if difference.lo > 0:
        return Verdict.BETTER
    if difference.lo > -tolerance:
        return Verdict.SIMILAR
    if difference.hi < -tolerance:
        return Verdict.WORSE
    return Verdict.UNKNOWN


def cost_ratios(base: Mapping[str, float], cand: Mapping[str, float]) -> dict[str, float]:
    """両方に記録がある重さの項目の、基準線に対する比 (1 より小さければ案が軽い)。"""
    return {k: cand[k] / base[k] for k in base if k in cand and base[k] > 0}


def weigh(ratios: Mapping[str, float]) -> Weight:
    if not ratios:
        return Weight.UNKNOWN
    has_lighter = any(r < 1 - SAME_COST for r in ratios.values())
    has_heavier = any(r > 1 + SAME_COST for r in ratios.values())
    if has_lighter and has_heavier:
        return Weight.MIXED
    if has_lighter:
        return Weight.LIGHTER
    return Weight.HEAVIER if has_heavier else Weight.SAME


_SIMILAR_ADVICE = {
    Weight.LIGHTER: "採用 (同じ性能で、軽い)",
    Weight.HEAVIER: "不採用 (同じ性能なら、軽い基準線のほうがよい)",
    Weight.SAME: "部品の少ないほうを選ぶ (性能も重さも同じ)",
    Weight.MIXED: "部品の少ないほうを選ぶ (重さは一長一短)",
    Weight.UNKNOWN: "部品の少ないほうを選ぶ (重さの記録がない)",
}


def advise(verdict: Verdict, weight: Weight) -> str:
    """おすすめの基本。AI は、これと違うおすすめをするとき理由を書く。"""
    if verdict is Verdict.BETTER:
        if weight in (Weight.HEAVIER, Weight.MIXED):
            return "採用 (重くなる分に見合うかを確かめる)"
        return "採用"
    if verdict is Verdict.SIMILAR:
        return _SIMILAR_ADVICE[weight]
    if verdict is Verdict.WORSE:
        return "不採用"
    return "計算を足すか、保留にする"

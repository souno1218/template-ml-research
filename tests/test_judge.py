"""比較の呼び方と、おすすめの基本。"""

from __future__ import annotations

import pytest

from project_name.lab.judge import Verdict, Weight, advise, classify, cost_ratios, weigh
from project_name.lab.stats import Interval

NAN = float("nan")


@pytest.mark.parametrize(
    ("lo", "hi", "tolerance", "expected"),
    [
        (0.1, 0.5, 0.3, Verdict.BETTER),
        (0.0, 0.5, 0.3, Verdict.SIMILAR),
        (-0.2, 0.1, 0.3, Verdict.SIMILAR),
        (-0.2, -0.1, 0.3, Verdict.SIMILAR),  # はっきり悪いが、許す幅の中
        (-0.3, 0.1, 0.3, Verdict.UNKNOWN),
        (-0.5, -0.4, 0.3, Verdict.WORSE),
        (-0.5, -0.3, 0.3, Verdict.UNKNOWN),
        (-0.1, 0.1, 0.0, Verdict.UNKNOWN),
        (-0.2, -0.1, 0.0, Verdict.WORSE),
        (NAN, NAN, 0.3, Verdict.UNKNOWN),
    ],
)
def test_classify(lo: float, hi: float, tolerance: float, expected: Verdict) -> None:
    assert classify(Interval((lo + hi) / 2, lo, hi, 0.1, 10), tolerance) is expected


@pytest.mark.parametrize(
    ("ratios", "expected"),
    [
        ({}, Weight.UNKNOWN),
        ({"params": 1.0, "train_sec": 1.01}, Weight.SAME),
        ({"params": 0.6, "train_sec": 1.0}, Weight.LIGHTER),
        ({"params": 1.5, "train_sec": 1.0}, Weight.HEAVIER),
        ({"params": 0.6, "train_sec": 1.5}, Weight.MIXED),
    ],
)
def test_weigh(ratios: dict[str, float], expected: Weight) -> None:
    assert weigh(ratios) is expected


def test_cost_ratios_use_items_recorded_on_both_sides() -> None:
    base = {"params": 10, "infer_sec": 0.02, "train_sec": 0, "x": 1}
    cand = {"params": 5, "infer_sec": 0.04, "train_sec": 1}
    assert cost_ratios(base, cand) == {"params": 0.5, "infer_sec": 2.0}


@pytest.mark.parametrize(
    ("verdict", "weight", "word"),
    [
        (Verdict.BETTER, Weight.LIGHTER, "採用"),
        (Verdict.BETTER, Weight.HEAVIER, "見合うか"),
        (Verdict.SIMILAR, Weight.LIGHTER, "採用 (同じ性能で、軽い)"),
        (Verdict.SIMILAR, Weight.HEAVIER, "不採用"),
        (Verdict.SIMILAR, Weight.SAME, "部品の少ないほう"),
        (Verdict.WORSE, Weight.LIGHTER, "不採用"),
        (Verdict.UNKNOWN, Weight.LIGHTER, "計算を足す"),
    ],
)
def test_advise(verdict: Verdict, weight: Weight, word: str) -> None:
    assert advise(verdict, weight).startswith(word) or word in advise(verdict, weight)

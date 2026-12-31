"""指標: 手で計算できる値と、成り立つはずの性質。"""

from __future__ import annotations

import math

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from project_name.eval.metrics import Metric, get_metric, metric
from project_name.lab.samples import Samples


def samples(**columns: object) -> Samples:
    arrays = {k: np.asarray(v) for k, v in columns.items()}
    return Samples({"id": np.arange(len(next(iter(arrays.values())))), **arrays})


@pytest.mark.parametrize(
    ("name", "columns", "expected"),
    [
        ("squared_error", {"y": [1.0, 2.0], "pred": [1.0, 4.0]}, 2.0),
        ("accuracy", {"y": [1, 0, 1, 0], "prob": [0.5, 0.4, 0.1, 0.9]}, 0.5),
        ("accuracy", {"y": [2, 0], "prob": [[0.1, 0.2, 0.7], [0.3, 0.4, 0.3]]}, 0.5),
        ("logloss", {"y": [1, 0], "prob": [0.5, 0.75]}, (math.log(2) + math.log(4)) / 2),
        ("logloss", {"y": [2, 0], "prob": [[0.0, 0.5, 0.5], [0.25, 0.5, 0.25]]}, 1.5 * math.log(2)),
        ("auc", {"y": [0, 0, 1, 1], "prob": [0.1, 0.4, 0.35, 0.8]}, 0.75),
        ("auc", {"y": [0, 1, 1], "prob": [0.5, 0.5, 0.5]}, 0.5),
    ],
)
def test_known_values(name: str, columns: dict, expected: float) -> None:
    assert get_metric(name).value(samples(**columns)) == pytest.approx(expected)


def test_logloss_of_impossible_answer_is_finite() -> None:
    assert math.isfinite(get_metric("logloss").value(samples(y=[1], prob=[0.0])))


def test_auc_needs_both_classes() -> None:
    assert math.isnan(get_metric("auc").value(samples(y=[1, 1], prob=[0.1, 0.2])))


@given(
    st.lists(st.tuples(st.booleans(), st.integers(0, 4)), min_size=2, max_size=20).filter(
        lambda rows: len({y for y, _ in rows}) == 2
    )
)
def test_auc_equals_pair_counting(rows: list[tuple[bool, int]]) -> None:
    pos = [p for y, p in rows if y]
    neg = [p for y, p in rows if not y]
    wins = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    got = get_metric("auc").value(samples(y=[int(y) for y, _ in rows], prob=[p for _, p in rows]))
    assert got == pytest.approx(wins / (len(pos) * len(neg)))


def test_per_sample_metric_must_return_one_value_each() -> None:
    broken = Metric("broken", "higher", True, lambda _: np.zeros(1))
    with pytest.raises(ValueError, match="1 件ごとの値を返さない"):
        broken.value(samples(y=[1, 2]))


def test_metric_rejects_unknown_direction() -> None:
    with pytest.raises(ValueError, match="higher か lower"):
        metric("x", better="up")  # ty: ignore[invalid-argument-type] -- 間違った値を渡すテスト


def test_metric_in_plugin_is_loaded_when_needed(tmp_path) -> None:
    (tmp_path / "m.py").write_text(
        "from project_name.eval.metrics import metric\n"
        "@metric('plugin_metric', better='higher')\ndef f(s): return 3.0\n"
    )
    assert get_metric("plugin_metric", [tmp_path]).value(samples(y=[1])) == 3.0

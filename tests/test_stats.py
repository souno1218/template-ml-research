"""区間と、同じサンプルどうしの差。答えの分かっている作り物のデータで確かめる。"""

from __future__ import annotations

import numpy as np
import pytest

from project_name.eval.metrics import Metric, get_metric
from project_name.lab import stats
from project_name.lab.judge import Verdict, classify
from project_name.lab.samples import Samples
from project_name.lab.stats import (
    Interval,
    Z,
    detectable_difference,
    metric_interval,
    paired_difference,
    t_quantile,
    units_needed,
)

SCORE = Metric("score", "higher", True, lambda s: s["score"])
MEAN_SCORE = Metric("mean_score", "higher", False, lambda s: s["score"].mean())
LOSS = Metric("loss", "lower", True, lambda s: s["score"])


def scores(values: np.ndarray, group: np.ndarray | None = None) -> Samples:
    columns = {"id": np.arange(len(values)), "score": np.asarray(values, dtype=float)}
    return Samples(columns if group is None else {**columns, "group": group})


def test_difference_is_positive_when_candidate_is_better() -> None:
    base, cand = scores(np.array([1.0, 2.0])), scores(np.array([2.0, 4.0]))
    d = paired_difference(SCORE, {0: base}, {0: cand})
    assert d.interval.mean == pytest.approx(1.5)
    assert d.per_seed == {0: pytest.approx(1.5)}
    assert paired_difference(LOSS, {0: base}, {0: cand}).interval.mean == pytest.approx(-1.5)


def test_pairing_removes_shared_difficulty() -> None:
    """サンプルの難しさが共通なら、差の区間は、値の区間よりずっと狭い。"""
    rng = np.random.default_rng(0)
    difficulty = rng.normal(0, 1, 200)
    base, cand = scores(difficulty), scores(difficulty + 0.1 + rng.normal(0, 0.1, 200))
    d = paired_difference(SCORE, {0: base}, {0: cand}).interval
    v = metric_interval(SCORE, {0: base})
    assert d.lo > 0
    assert (v.hi - v.lo) > 5 * (d.hi - d.lo)


def test_order_of_samples_does_not_matter() -> None:
    values = np.random.default_rng(0).normal(size=20)
    shuffled = np.random.default_rng(1).permutation(20)
    base = scores(values)
    cand = Samples({"id": shuffled, "score": values[shuffled]})
    assert paired_difference(SCORE, {0: base}, {0: cand}).interval.hi == 0


def test_only_common_seeds_are_used() -> None:
    a, b = scores(np.zeros(3)), scores(np.ones(3))
    d = paired_difference(SCORE, {0: a, 1: a}, {1: b, 2: b})
    assert list(d.per_seed) == [1]
    with pytest.raises(ValueError, match="共通の seed"):
        paired_difference(SCORE, {0: a}, {1: b})


def test_groups_widen_interval_when_members_are_alike() -> None:
    """同じまとまりの中が似ているデータでは、まとまりを使うと区間が広がる。"""
    rng = np.random.default_rng(0)
    group = np.repeat(np.arange(40), 10)
    values = np.repeat(rng.normal(0, 1, 40), 10) + rng.normal(0, 0.1, 400)
    alone = metric_interval(SCORE, {0: scores(values)})
    grouped = metric_interval(SCORE, {0: scores(values, group)})
    assert (alone.units, grouped.units) == (400, 40)
    assert (grouped.hi - grouped.lo) > 2 * (alone.hi - alone.lo)
    assert grouped.mean == pytest.approx(alone.mean)


def test_whole_metric_gives_same_interval_as_per_sample_one() -> None:
    """全体で計算する指標でも、平均なら 1 件ごとの指標とほぼ同じ区間になる (まとまりあり)。"""
    rng = np.random.default_rng(0)
    s = {0: scores(rng.normal(size=90), np.repeat(np.arange(30), 3))}
    a, b = metric_interval(SCORE, s), metric_interval(MEAN_SCORE, s)
    assert b.mean == pytest.approx(a.mean)
    assert b.se == pytest.approx(a.se, rel=0.1)


def test_groups_must_match_between_runs() -> None:
    a = scores(np.zeros(2), np.array([0, 1]))
    for other in (scores(np.zeros(2)), scores(np.zeros(2), np.array([0, 0]))):
        with pytest.raises(ValueError, match="group"):
            paired_difference(SCORE, {0: a}, {0: other})


def test_undefined_metric_has_no_interval() -> None:
    s = Samples({"id": np.arange(3), "y": np.ones(3), "prob": np.ones(3)})
    assert np.isnan(metric_interval(get_metric("auc"), {0: s}).lo)


def test_interval_uses_fewer_draws_for_many_units(monkeypatch: pytest.MonkeyPatch) -> None:
    """乱数を小分けに引いても、単位が多いときも、区間は正規分布の近似と合う。"""
    monkeypatch.setattr(stats, "MAX_DRAWS", 100_000)
    values = np.random.default_rng(0).normal(size=stats.LARGE_UNITS + 1)
    i = metric_interval(SCORE, {0: scores(values)})
    assert i.se == pytest.approx(values.std() / np.sqrt(len(values)), rel=0.1)


def test_no_difference_is_rarely_called_better(monkeypatch: pytest.MonkeyPatch) -> None:
    """差のないデータを 1,000 回作り、「上回る」と言う割合が 5% 以下。"""
    monkeypatch.setattr(stats, "N_BOOT", 1_000)
    rng = np.random.default_rng(0)
    verdicts = []
    for _ in range(1_000):
        base, cand = scores(rng.normal(size=100)), scores(rng.normal(size=100))
        d = paired_difference(SCORE, {0: base}, {0: cand}).interval
        verdicts.append(classify(d, tolerance=0.1))
    assert verdicts.count(Verdict.BETTER) / len(verdicts) <= 0.05


def test_units_needed_makes_similar_likely(monkeypatch: pytest.MonkeyPatch) -> None:
    """見積もった件数を集めると、差のない案を、約 8 割の確率で「ほぼ同じ」以上と言える。"""
    monkeypatch.setattr(stats, "N_BOOT", 1_000)
    rng = np.random.default_rng(0)
    pilot = paired_difference(
        SCORE, {0: scores(rng.normal(size=2_000))}, {0: scores(rng.normal(size=2_000))}
    ).interval
    n = units_needed(pilot, tolerance=0.3)
    hits = 0
    for _ in range(500):
        d = paired_difference(
            SCORE, {0: scores(rng.normal(size=n))}, {0: scores(rng.normal(size=n))}
        )
        hits += d.interval.lo > -0.3
    assert 0.72 <= hits / 500 <= 0.88


def test_detectable_difference_scales_with_error() -> None:
    i = Interval(0.0, -0.2, 0.2, 0.1, 50)
    assert detectable_difference(i) == pytest.approx(0.28)
    assert units_needed(i, 0.28) == 50
    assert units_needed(i, 0.14) == 200
    with pytest.raises(ValueError, match="正の数"):
        units_needed(i, 0.0)


def test_same_input_gives_same_interval() -> None:
    """比較の 1 枚を作り直しても、数字が揺れない。"""
    rng = np.random.default_rng(0)
    a, b = {0: scores(rng.normal(size=30))}, {0: scores(rng.normal(size=30))}
    assert paired_difference(SCORE, a, b) == paired_difference(SCORE, a, b)
    assert metric_interval(MEAN_SCORE, a) == metric_interval(MEAN_SCORE, a)


@pytest.mark.parametrize("metric", [SCORE, MEAN_SCORE])
@pytest.mark.parametrize("position", [0, 1, 2])
def test_every_unit_can_be_drawn(metric: Metric, position: int) -> None:
    """3 件のうちどの 1 件が 1 でも、引き直しの平均は 0 から 1 まで動く。"""
    i = metric_interval(metric, {0: scores(np.eye(3)[position])})
    widen = np.sqrt(3 / 2) * t_quantile(2) / Z
    assert i.lo == pytest.approx((1 - widen) / 3)
    assert i.hi == pytest.approx((1 + 2 * widen) / 3)


@pytest.mark.parametrize(
    ("df", "expected"), [(1, 12.7062), (2, 4.30265), (3, 3.18245), (30, 2.04227)]
)
def test_t_quantile_matches_table(df: int, expected: float) -> None:
    assert t_quantile(df) == pytest.approx(expected, rel=2e-3)


def test_t_quantile_is_precise_from_five_units() -> None:
    assert [t_quantile(df) for df in (5, 9)] == pytest.approx([2.57058, 2.26216], rel=2e-4)


def test_standard_error_matches_the_textbook() -> None:
    """平均の標準誤差は、標本標準偏差 (n - 1 で割る) / √n。"""
    values = np.random.default_rng(0).normal(size=5)
    i = metric_interval(SCORE, {0: scores(values)})
    assert i.se == pytest.approx(values.std(ddof=1) / np.sqrt(5), rel=0.03)


def test_two_units_still_give_an_interval() -> None:
    i = metric_interval(SCORE, {0: scores(np.array([0.0, 1.0]))})
    assert i.lo < 0
    assert i.hi > 1


def test_one_unit_gives_no_interval() -> None:
    i = metric_interval(SCORE, {0: scores(np.arange(5.0), group=np.zeros(5))})
    assert i.units == 1
    assert np.isnan([i.lo, i.hi, i.se]).all()


def test_few_groups_rarely_claim_a_false_difference() -> None:
    """まとまりが 5 つでも、差がないのに「上回る」と言う割合は 5% 以下 (広げなければ約 8%)。"""
    rng = np.random.default_rng(0)
    n_trials, group = 400, np.repeat(np.arange(5), 10)
    zero = {0: scores(np.zeros(50), group=group)}
    n_better = 0
    for _ in range(n_trials):
        noise = rng.normal(size=5)[group] + rng.normal(size=50)
        n_better += paired_difference(SCORE, zero, {0: scores(noise, group=group)}).interval.lo > 0
    assert n_better / n_trials <= 0.05


def test_group_drawn_twice_counts_as_two_groups() -> None:
    """まとまりごとに数える指標 (順位など) で、2 回引いたまとまりが 1 つに混ざらない。"""
    n_groups = Metric("n_groups", "higher", False, lambda s: len(np.unique(s["group"])))
    group = np.repeat(["a", "b", "c", "d"], [1, 2, 3, 4])
    samples = Samples({"id": np.arange(10), "group": group})
    i = metric_interval(n_groups, {0: samples})
    assert (i.mean, i.lo, i.hi) == (4, 4, 4)


def test_resampling_keeps_rows_together() -> None:
    samples = Samples({"id": np.array(["p", "q"]), "y": np.array([5, 6]), "z": np.array([50, 60])})
    drawn = samples.resampled(np.array([1, 1, 0]), np.array([0, 0, 1]))
    assert drawn["y"].tolist() == [6, 6, 5]
    assert drawn["z"].tolist() == [60, 60, 50]
    assert drawn["id"].tolist() == [0, 1, 2]
    assert drawn.group is None  # もとの記録にまとまりがなければ、付けない

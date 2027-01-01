"""集計の統計: 区間と、同じサンプルどうしの差。

区間はブートストラップの 95% 区間。まとまり (group) があれば、まとまりごと引き直す
(同じまとまりの中のサンプルは互いに似ていて、独立ではないため)。
単位が少ないときは、t 分布に合わせて区間を広げる。偏りの強い値では、それでも少し狭い。
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

from project_name.lab.samples import Samples

if TYPE_CHECKING:
    from project_name.eval.metrics import Metric

N_BOOT = 10_000
N_BOOT_LARGE = 2_000  # 単位の数が多いときは、区間の端が揺れにくいので少なくする
LARGE_UNITS = 10_000
N_BOOT_WHOLE = 1_000  # 全体で計算し直す指標は遅いので少なくする
MAX_DRAWS = 20_000_000  # 一度に引く乱数の数 (メモリの上限)
QUANTILES = (0.025, 0.975)
# 両側 5% の判定で、本当の差を 8 割の確率で見つけるのに要る、標準誤差の倍数 (1.96 + 0.84)
DETECTABLE_SE = 2.8
Z = 1.959964  # 正規分布の 97.5% 点
MIN_UNITS = 2  # これより少なければ、ばらつきが分からない


@dataclass(frozen=True)
class Interval:
    """値と 95% 区間。units は引き直しの単位 (サンプルかまとまり) の数。"""

    mean: float
    lo: float
    hi: float
    se: float
    units: int


@dataclass(frozen=True)
class Difference:
    """案と基準線の差。正なら案が良い (向きは指標の better に合わせて揃える)。"""

    interval: Interval
    per_seed: dict[int, float]


def metric_interval(metric: Metric, runs: Mapping[int, Samples], seed: int = 0) -> Interval:
    """指標の値 (seed の平均) と区間。runs: {seed: 記録}"""
    aligned = _align(list(runs.values()))
    return _interval(metric, lambda f: np.mean([f(s) for s in aligned], axis=0), aligned[0], seed)


def paired_difference(
    metric: Metric, base: Mapping[int, Samples], cand: Mapping[int, Samples], seed: int = 0
) -> Difference:
    """同じ seed・同じサンプルどうしの差。共通の seed だけを使う。

    base、cand: {seed: 記録}。seed が 1 つも共通でない、サンプルが違うときはエラー。
    """
    seeds = sorted(base.keys() & cand.keys())
    if not seeds:
        raise ValueError("基準線と案に、共通の seed がない")
    aligned = _align([runs[s] for runs in (base, cand) for s in seeds])
    pairs = list(zip(aligned[: len(seeds)], aligned[len(seeds) :], strict=True))
    per_seed = {
        s: metric.sign * (metric.value(c) - metric.value(b))
        for s, (b, c) in zip(seeds, pairs, strict=True)
    }

    def difference(f: Callable[[Samples], np.ndarray]) -> np.ndarray:
        return metric.sign * np.mean([f(c) - f(b) for b, c in pairs], axis=0)

    return Difference(_interval(metric, difference, aligned[0], seed), per_seed)


def detectable_difference(interval: Interval) -> float:
    """今の件数で、8 割の確率で見つけられる差の大きさ。"""
    return DETECTABLE_SE * interval.se


def units_needed(interval: Interval, tolerance: float) -> int:
    """本当に差がないとき、「tolerance より悪くない」と 8 割の確率で言うのに要る件数。

    件数は、サンプル (まとまりがあればまとまり) の数。
    """
    if tolerance <= 0:
        raise ValueError(f"許す悪化の幅は正の数 ({tolerance})")
    return int(np.ceil(interval.units * (DETECTABLE_SE * interval.se / tolerance) ** 2))


def _align(runs: list[Samples]) -> list[Samples]:
    ids = runs[0]["id"]
    aligned = [r.aligned_to(ids) for r in runs]
    first = aligned[0].group
    for r in aligned[1:]:
        if (r.group is None) != (first is None) or not np.array_equal(
            [] if r.group is None else r.group, [] if first is None else first
        ):
            raise ValueError("run によって、サンプルのまとまり (group) が違う")
    return aligned


def _interval(
    metric: Metric,
    statistic: Callable[[Callable[[Samples], np.ndarray]], np.ndarray],
    reference: Samples,
    seed: int,
) -> Interval:
    """statistic(f) は、run ごとの f(記録) を 1 つの値 (または 1 件ごとの値) にまとめる関数。"""
    rng = np.random.default_rng(seed)
    unit = _unit_index(reference)
    n_units = int(unit.max()) + 1
    if metric.per_sample:
        values = np.asarray(statistic(metric.per_sample_values))  # (n,)
        mean = float(values.mean())
        boots = _bootstrap_means(values, unit, n_units, rng)
    else:
        mean = float(statistic(lambda s: np.asarray(metric.value(s))))
        boots = _bootstrap_whole(metric, statistic, unit, rng)
    boots = boots[np.isfinite(boots)]
    if boots.size == 0 or n_units < MIN_UNITS:
        return Interval(mean, float("nan"), float("nan"), float("nan"), n_units)
    # ブートストラップの区間は、単位が少ないと狭すぎる。2 つの原因を分けて直す
    spread = math.sqrt(n_units / (n_units - 1))  # 平均を同じデータから出した分
    tail = t_quantile(n_units - 1) / Z  # ばらつきを少ない単位から見積もった分
    lo, hi = mean + (np.quantile(boots, QUANTILES) - mean) * spread * tail
    return Interval(mean, float(lo), float(hi), float(boots.std()) * spread, n_units)


def t_quantile(df: int) -> float:
    """自由度 df の t 分布の 97.5% 点。

    3 以上は正規分布からの展開 (Abramowitz & Stegun 26.7.5) で、誤差は 0.2% より小さい。
    """
    exact = {1: 12.7062, 2: 4.30265}
    if df in exact:
        return exact[df]
    z = Z
    terms = (
        (z**3 + z) / 4,
        (5 * z**5 + 16 * z**3 + 3 * z) / 96,
        (3 * z**7 + 19 * z**5 + 17 * z**3 - 15 * z) / 384,
        (79 * z**9 + 776 * z**7 + 1482 * z**5 - 1920 * z**3 - 945 * z) / 92160,
    )
    return z + sum(term / df**k for k, term in enumerate(terms, start=1))


def _unit_index(samples: Samples) -> np.ndarray:
    """サンプルごとの、引き直しの単位の番号 (n,)。"""
    if samples.group is None:
        return np.arange(len(samples))
    return np.unique(samples.group, return_inverse=True)[1]


def _bootstrap_means(
    values: np.ndarray, unit: np.ndarray, n_units: int, rng: np.random.Generator
) -> np.ndarray:
    """単位ごと引き直した平均 (n_boot,)。

    values: (n,)、unit: (n,)
    """
    sums = np.bincount(unit, weights=values, minlength=n_units)  # (n_units,)
    counts = np.bincount(unit, minlength=n_units)  # (n_units,)
    n_boot = N_BOOT if n_units <= LARGE_UNITS else N_BOOT_LARGE
    chunk = max(1, min(n_boot, MAX_DRAWS // n_units))
    out = []
    for start in range(0, n_boot, chunk):
        idx = rng.integers(0, n_units, size=(min(chunk, n_boot - start), n_units))
        out.append(sums[idx].sum(axis=1) / counts[idx].sum(axis=1))
    return np.concatenate(out)


def _bootstrap_whole(
    metric: Metric,
    statistic: Callable[[Callable[[Samples], np.ndarray]], np.ndarray],
    unit: np.ndarray,
    rng: np.random.Generator,
) -> np.ndarray:
    """単位ごと引き直し、そのたびに指標を計算し直した値 (N_BOOT_WHOLE,)。

    unit: (n,)。同じまとまりを 2 回引いたら、別々のまとまりとして数える。
    """
    order = np.argsort(unit, kind="stable")
    sizes = np.bincount(unit)
    rows_by_unit = np.split(order, np.cumsum(sizes)[:-1])
    out = np.empty(N_BOOT_WHOLE)
    for b in range(N_BOOT_WHOLE):
        picked = rng.integers(0, len(rows_by_unit), size=len(rows_by_unit))
        rows = np.concatenate([rows_by_unit[i] for i in picked])
        group = np.repeat(np.arange(len(picked)), sizes[picked])
        out[b] = float(
            statistic(lambda s, r=rows, g=group: np.asarray(metric.value(s.resampled(r, g))))
        )
    return out

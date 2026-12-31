"""指標: 1 件ごとの記録 (lab/samples.py) を受け取り、値を返す関数。

    @metric("logloss", better="lower", per_sample=True)
    def logloss(s: Samples) -> np.ndarray: ...   # (n,)  1 件ごとの値

    @metric("auc", better="higher")              # 1 件ごとに分けられない指標は、全体の値
    def auc(s: Samples) -> float: ...

いつでも足してよい。施策だけで使う指標は、施策の code/ に同じ形で書く。
ここにあるものは次の列を使う: 正解 y、値の予測 pred、確率 prob (二値は (n,)、多クラスは (n, C))。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import numpy as np

from project_name.lab.samples import Samples
from project_name.registry import get, load_plugins, names, register

EPS = 1e-12  # 確率 0 の対数を避ける
BINARY_THRESHOLD = 0.5


@dataclass(frozen=True)
class Metric:
    name: str
    better: Literal["higher", "lower"]
    per_sample: bool
    fn: Callable[[Samples], Any]

    @property
    def sign(self) -> int:
        """掛けると「大きいほど良い」向きになる符号。"""
        return 1 if self.better == "higher" else -1

    def per_sample_values(self, samples: Samples) -> np.ndarray:
        """1 件ごとの値 (n,)。per_sample の指標だけが持つ。"""
        values = np.asarray(self.fn(samples), dtype=np.float64)
        if values.shape != (len(samples),):
            raise ValueError(
                f"指標 {self.name} が 1 件ごとの値を返さない "
                f"(形 {values.shape}、件数 {len(samples)})"
            )
        return values

    def value(self, samples: Samples) -> float:
        """全体の値。"""
        if self.per_sample:
            return float(self.per_sample_values(samples).mean())
        return float(self.fn(samples))


def metric(
    name: str, *, better: Literal["higher", "lower"], per_sample: bool = False
) -> Callable[[Callable[[Samples], Any]], Callable[[Samples], Any]]:
    """関数を指標として登録するデコレータ。関数はそのまま返す。"""
    if better not in ("higher", "lower"):
        raise ValueError(f"better は higher か lower ({better!r})")

    def deco(fn: Callable[[Samples], Any]) -> Callable[[Samples], Any]:
        register("metric", name)(Metric(name, better, per_sample, fn))
        return fn

    return deco


def get_metric(name: str, plugins: Iterable[Path] = ()) -> Metric:
    """登録された指標。本体になければ、plugins (施策の code/) を読み込んで探す。

    施策どうしで部品の名前が重なることがあるので、要るときだけ読み込む。
    """
    if name not in names("metric"):
        load_plugins(plugins)
    return get("metric", name)


@metric("squared_error", better="lower", per_sample=True)
def squared_error(s: Samples) -> np.ndarray:
    """二乗誤差 (n,)。"""
    return (s["pred"] - s["y"]) ** 2


@metric("accuracy", better="higher", per_sample=True)
def accuracy(s: Samples) -> np.ndarray:
    """最も確率の高いクラスが正解か (n,)。"""
    prob = s["prob"]
    is_binary = prob.ndim == 1
    predicted = prob >= BINARY_THRESHOLD if is_binary else prob.argmax(axis=1)
    return predicted.astype(np.int64) == s["y"]


@metric("logloss", better="lower", per_sample=True)
def logloss(s: Samples) -> np.ndarray:
    """正解のクラスの確率の、負の対数 (n,)。"""
    prob, y = s["prob"], s["y"].astype(np.int64)
    is_binary = prob.ndim == 1
    p_true = np.where(y == 1, prob, 1 - prob) if is_binary else prob[np.arange(len(y)), y]
    return -np.log(np.clip(p_true, EPS, 1.0))


@metric("auc", better="higher")
def auc(s: Samples) -> float:
    """二値分類の ROC AUC。同じ確率は順位の平均で数える。片方のクラスしかなければ nan。"""
    is_positive = s["y"].astype(np.int64) == 1
    n_pos, n_neg = int(is_positive.sum()), int((~is_positive).sum())
    if n_pos == 0 or n_neg == 0:
        return float("nan")
    _, inverse, counts = np.unique(s["prob"], return_inverse=True, return_counts=True)
    ranks = (np.cumsum(counts) - (counts - 1) / 2)[inverse]  # (n,)
    return float((ranks[is_positive].sum() - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg))

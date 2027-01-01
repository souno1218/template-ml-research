"""本体のジョブ。scripts/run.py は設定の [run] job の名前でここ (またはプラグイン) から選ぶ。

ジョブの形: job(cfg: dict, run_dir: Path, seed: int) -> None
    metrics.json (集計) を run_dir に必ず書く。重さ (パラメータ数・時間) は "cost" に入れる。
    評価をするジョブは、正解とモデルの出力を 1 件ずつ write_samples で残す
    (指標は、あとからこの記録だけで計算する)。

example は、仕組みが端から端まで動くことを確かめるための小さな例。実際の研究のジョブに置き換える。
PyTorch を使う例は torch_jobs.py。
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

from project_name.lab.curves import log_metrics
from project_name.lab.progress import ProgressWriter
from project_name.lab.samples import write_samples
from project_name.registry import register

CURVE_ROWS = 200  # 学習曲線に残す行の数の目安


def _synthetic(
    n_groups: int, per_group: int, d_in: int, rng: np.random.Generator
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """表のデータの二値分類。同じまとまりの行は、特徴の一部を共有する。

    戻り値: x (n, d_in)、y (n,) 0 か 1、group (n,)。n = n_groups * per_group
    """
    group = np.repeat(np.arange(n_groups), per_group)  # (n,)
    shared = rng.normal(size=(n_groups, d_in))[group]  # (n, d_in)
    x = shared + rng.normal(size=(len(group), d_in))  # (n, d_in)
    w = np.arange(1, d_in + 1) / d_in  # (d_in,)
    y = (rng.random(len(group)) < _sigmoid(x @ w)).astype(np.int64)  # (n,)
    return x, y, group


@register("job", "example")
def example(cfg: dict, run_dir: Path, seed: int) -> None:
    """表のデータでロジスティック回帰を学習し、テストデータで評価する (numpy だけ)。"""
    data, train = cfg["data"], cfg["train"]
    # データは data_seed で固定し、学習の乱数だけを seed で変える (案の比較で同じデータを使うため)
    data_rng = np.random.default_rng(int(data.get("data_seed", 0)))
    per_group, d_in = int(data["per_group"]), int(data["d_in"])
    x, y, _ = _synthetic(int(data["n_train_groups"]), per_group, d_in, data_rng)
    xt, yt, group = _synthetic(int(data["n_test_groups"]), per_group, d_in, data_rng)

    w = np.random.default_rng(seed).normal(scale=0.1, size=d_in)  # (d_in,)
    bias = 0.0
    lr, l2, steps = float(train["lr"]), float(train["l2"]), int(train["steps"])
    log_every = max(1, steps // CURVE_ROWS)
    progress = ProgressWriter(run_dir)
    started = time.perf_counter()
    for step in range(steps):
        fitted = _sigmoid(x @ w + bias)  # (n,)
        error = fitted - y  # (n,)
        w -= lr * (x.T @ error / len(y) + l2 * w)
        bias -= lr * error.mean()
        progress.update(step=step + 1, total=steps, phase="train")
        if (step + 1) % log_every == 0:
            log_metrics(run_dir, step + 1, loss=_log_loss(y, fitted))
    train_sec = time.perf_counter() - started

    started = time.perf_counter()
    prob = _sigmoid(xt @ w + bias)  # (n_test,)
    infer_sec = time.perf_counter() - started
    write_samples(run_dir, {"id": np.arange(len(yt)), "group": group, "y": yt, "prob": prob})
    metrics = {
        "steps": steps,
        "cost": {"params": d_in + 1, "train_sec": train_sec, "infer_sec": infer_sec},
    }
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=1))
    progress.update(force=True, step=steps, total=steps, phase="done")
    print(f"{len(yt)} 件を評価した")


def _sigmoid(z: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-z))


def _log_loss(y: np.ndarray, prob: np.ndarray) -> float:
    """y、prob: (n,)"""
    hit = np.where(y == 1, prob, 1 - prob)  # (n,)
    return float(-np.log(np.clip(hit, 1e-12, None)).mean())

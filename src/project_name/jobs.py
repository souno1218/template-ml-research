"""本体のジョブ。scripts/run.py は設定の [run] job の名前でここ (またはプラグイン) から選ぶ。

ジョブの形: job(cfg: dict, run_dir: Path, seed: int) -> None
    metrics.json (集計) を run_dir に必ず書く。重さ (パラメータ数・時間) は "cost" に入れる。
    評価をするジョブは、正解とモデルの出力を 1 件ずつ write_samples で残す
    (指標は、あとからこの記録だけで計算する)。

example は、仕組みが端から端まで動くことを確かめるための小さな例。実際の研究のジョブに置き換える。
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import torch
from torch import nn

from project_name.lab.progress import ProgressWriter
from project_name.lab.samples import write_samples
from project_name.registry import register
from project_name.utils import get_device, set_seed


def _synthetic(
    n: int, d_in: int, noise: float, gen: torch.Generator
) -> tuple[torch.Tensor, torch.Tensor]:
    """y = x w + noise の合成データ。

    x: (n, d_in)、y: (n,)
    """
    w = torch.arange(1, d_in + 1, dtype=torch.float32) / d_in  # (d_in,)
    x = torch.randn(n, d_in, generator=gen)  # (n, d_in)
    y = x @ w + noise * torch.randn(n, generator=gen)  # (n,)
    return x, y


@register("job", "example")
def example(cfg: dict, run_dir: Path, seed: int) -> None:
    """合成データで線形回帰を学習し、テストデータで評価する。"""
    data, train = cfg["data"], cfg["train"]
    # データは data_seed で固定し、学習の乱数だけを seed で変える (案の比較で同じデータを使うため)
    gen = torch.Generator().manual_seed(int(data.get("data_seed", 0)))
    x, y = _synthetic(int(data["n_train"]), int(data["d_in"]), float(data["noise"]), gen)
    xt, yt = _synthetic(int(data["n_test"]), int(data["d_in"]), float(data["noise"]), gen)

    set_seed(seed, deterministic=bool(cfg.get("run", {}).get("deterministic", True)))
    device = (
        get_device() if cfg.get("run", {}).get("device", "cpu") == "auto" else torch.device("cpu")
    )
    model = nn.Linear(int(data["d_in"]), 1).to(device)
    opt = torch.optim.SGD(model.parameters(), lr=float(train["lr"]))
    progress = ProgressWriter(run_dir)
    steps = int(train["steps"])
    started = time.perf_counter()
    for step in range(steps):
        loss = nn.functional.mse_loss(model(x.to(device)).squeeze(-1), y.to(device))
        opt.zero_grad()
        loss.backward()
        opt.step()
        progress.update(step=step + 1, total=steps, phase="train")
    train_sec = time.perf_counter() - started

    started = time.perf_counter()
    with torch.no_grad():
        pred = model(xt.to(device)).squeeze(-1).cpu()  # (n_test,)
    infer_sec = time.perf_counter() - started
    write_samples(run_dir, {"id": range(len(yt)), "y": yt.tolist(), "pred": pred.tolist()})
    metrics = {
        "train_loss": float(loss.item()),
        "steps": steps,
        "cost": {
            "params": sum(p.numel() for p in model.parameters()),
            "train_sec": train_sec,
            "infer_sec": infer_sec,
        },
    }
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=1))
    progress.update(force=True, step=steps, total=steps, phase="done")
    print(f"train_loss {metrics['train_loss']:.4f}")

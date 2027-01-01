"""実行 (runs/<run_id>/) の記録と検索。"""

from __future__ import annotations

import contextlib
import datetime as dt
import importlib
import importlib.metadata
import importlib.util
import json
import os
import platform
import socket
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

THREAD_VARIABLES = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")

# meta.json に版を記録するライブラリ (入っていなければ飛ばす)
TRACKED_PACKAGES = ("project-name", "numpy", "torch")


def make_run_id(experiment: str, variant: str, seed: int, now: dt.datetime | None = None) -> str:
    now = now or dt.datetime.now()
    return f"{now:%Y%m%d-%H%M%S}-{experiment}-{variant}-s{seed}"


def environment() -> dict[str, Any]:
    """マシン名、OS、Python とライブラリの版、計算デバイス。"""
    pkgs = {}
    for name in TRACKED_PACKAGES:
        with contextlib.suppress(importlib.metadata.PackageNotFoundError):
            pkgs[name] = importlib.metadata.version(name)
    env: dict[str, Any] = {
        "machine": socket.gethostname(),
        "os": platform.platform(),
        "python": sys.version.split()[0],
        "packages": pkgs,
    }
    env["device"] = _device()
    return env


def _device() -> str:
    if importlib.util.find_spec("torch") is None:
        return "cpu"
    # 読み込みが遅く、入れていないプロジェクトもあるので、環境を記録するときだけ読む
    torch = importlib.import_module("torch")
    if torch.cuda.is_available():
        return torch.cuda.get_device_name(0)
    return "mps" if torch.backends.mps.is_available() else "cpu"


def thread_env(parallel: int, env: Mapping[str, str], n_cpu: int | None) -> dict[str, str]:
    """同時に回す計算が CPU を取り合わないように、1 本あたりのスレッド数を決める環境変数。

    分けないと、どの計算も全部の CPU を使おうとして、何十倍も遅くなることがある。
    すでに決めてあるものは変えない。
    """
    if parallel <= 1 or n_cpu is None:
        return {}
    share = str(max(1, n_cpu // parallel))
    return {name: share for name in THREAD_VARIABLES if name not in env}


def write_json(path: Path, data: dict[str, Any]) -> None:
    """置き換えで書く。同時に回っている別の run が、書きかけを読まないように。"""
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    os.replace(tmp, path)


@dataclass
class RunInfo:
    dir: Path
    meta: dict[str, Any]

    @property
    def run_id(self) -> str:
        return self.meta["run_id"]


def find_runs(runs_dir: Path, experiment: str, finished_only: bool = True) -> list[RunInfo]:
    """その施策の run を古い順に返す。dev の run (runs/dev/) は含めない。"""
    out: list[RunInfo] = []
    if not runs_dir.is_dir():
        return out
    for d in sorted(runs_dir.iterdir()):
        mf = d / "meta.json"
        if d.name == "dev" or not mf.exists():
            continue
        meta = json.loads(mf.read_text())
        if meta.get("experiment") != experiment:
            continue
        if finished_only and meta.get("status") != "ok":
            continue
        out.append(RunInfo(d, meta))
    return out


def latest_by_variant_seed(runs: list[RunInfo]) -> dict[tuple[str, int], RunInfo]:
    """(案, seed) ごとに最も新しい run。"""
    out: dict[tuple[str, int], RunInfo] = {}
    for r in runs:  # 古い順なので、後のもので上書きされる
        out[(r.meta["variant"], int(r.meta["seed"]))] = r
    return out

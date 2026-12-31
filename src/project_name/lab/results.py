"""施策の結果 (experiments/Exxxx-*/results/<案>/s<seed>/) の読み込み。

1 件ごとの記録が大きくて results/ に入れていないときは、runs/<run_id>/ から読む
(なければ scripts/fetch.py で取り出す)。
"""

from __future__ import annotations

import contextlib
import json
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from project_name.lab.data import DataError, load_data, open_holdout
from project_name.lab.private import attach_private
from project_name.lab.samples import Samples, find_samples, read_samples


@dataclass(frozen=True)
class Result:
    """1 本の run の結果。"""

    variant: str
    seed: int
    meta: dict[str, Any]
    metrics: dict[str, Any]
    config: dict[str, Any]
    samples_path: Path | None
    root: Path | None = None  # リポジトリの根 (評価データを引くとき。省くと今いる場所から探す)

    @property
    def holdout_reason(self) -> str | None:
        """封印した分割を開けた run なら、その理由。"""
        return self.meta.get("holdout")

    @property
    def cost(self) -> dict[str, float]:
        """重さ。ジョブが metrics.json の cost に書く。"""
        return {k: float(v) for k, v in self.metrics.get("cost", {}).items()}

    def samples(self) -> Samples | None:
        """1 件ごとの記録。結果に残せない列は、手元の評価データから足す (なければ DataError)。"""
        if self.samples_path is None:
            return None
        samples = read_samples(self.samples_path)
        info = self.meta.get("data") or {}
        if not info.get("private"):
            return samples
        data = load_data(info["version"], self.root)
        if data.fingerprint() != info["sha256"]:
            raise DataError(f"評価データ {data.version} が、計算したときの内容と違う")
        with open_holdout() if self.holdout_reason else contextlib.nullcontext():
            return attach_private(samples, data, info["split"])


def load_results(results_dir: Path, runs_dir: Path, root: Path | None = None) -> list[Result]:
    """results/ にある結果を、案の名前と seed の順に返す。root はリポジトリの根。"""
    out = []
    for d in results_dir.glob("*/s*"):
        if not d.name[1:].isdigit() or not (d / "metrics.json").exists():
            continue
        meta = json.loads((d / "meta.json").read_text())
        config_path = d / "config.toml"
        out.append(
            Result(
                variant=d.parent.name,
                seed=int(d.name[1:]),
                meta=meta,
                metrics=json.loads((d / "metrics.json").read_text()),
                config=tomllib.loads(config_path.read_text()) if config_path.exists() else {},
                samples_path=find_samples(d) or find_samples(runs_dir / meta["run_id"]),
                root=root,
            )
        )
    return sorted(out, key=lambda r: (r.variant, r.seed))


def plugin_dirs(root: Path, results: Iterable[Result]) -> list[Path]:
    """run の設定に書かれた、試作のコードのディレクトリ。"""
    dirs = {d for r in results for d in r.config.get("run", {}).get("plugins", [])}
    return [root / d for d in sorted(dirs)]


def by_variant(results: Iterable[Result]) -> dict[str, dict[int, Result]]:
    """{案: {seed: 結果}}"""
    out: dict[str, dict[int, Result]] = {}
    for r in results:
        out.setdefault(r.variant, {})[r.seed] = r
    return out


def split_holdout(results: Iterable[Result]) -> tuple[list[Result], list[Result]]:
    """(普通の結果, 封印した分割の結果)。"""
    normal, sealed = [], []
    for r in results:
        (sealed if r.holdout_reason else normal).append(r)
    return normal, sealed

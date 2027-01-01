"""1 件ごとの記録 (per_sample.jsonl / per_sample.npz) の読み書き。

指標は、あとからこの記録だけで計算し直す。だからジョブは、成否や指標の値ではなく、
正解とモデルの生の出力を残す (docs/rules/evaluation.md)。

列: id (必須、重複なし)、group (同じまとまりの番号。あれば)、time (あれば)、
そのほかは指標が使う列 (例: 正解 y、予測 pred、確率 prob)。
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

JSONL, NPZ = "per_sample.jsonl", "per_sample.npz"
FILES = (JSONL, NPZ)


@dataclass(frozen=True)
class Samples:
    """1 件ごとの記録。どの列も先頭の次元が件数 n。"""

    columns: dict[str, np.ndarray]

    def __post_init__(self) -> None:
        if "id" not in self.columns:
            raise ValueError("1 件ごとの記録に id の列がない")
        sizes = {k: len(v) for k, v in self.columns.items()}
        if len(set(sizes.values())) != 1:
            raise ValueError(f"1 件ごとの記録の、列の長さが揃っていない: {sizes}")
        if len(np.unique(self.columns["id"])) != len(self):
            raise ValueError("1 件ごとの記録の id が重複している")

    def __len__(self) -> int:
        return len(self.columns["id"])

    def __getitem__(self, name: str) -> np.ndarray:
        """列 (n, ...)。"""
        try:
            return self.columns[name]
        except KeyError:
            raise KeyError(
                f"1 件ごとの記録に {name} の列がない (あるのは {sorted(self.columns)})"
            ) from None

    @property
    def group(self) -> np.ndarray | None:
        """まとまりの番号 (n,)。なければ None (1 件ずつ独立とみなす)。"""
        return self.columns.get("group")

    def aligned_to(self, ids: np.ndarray) -> Samples:
        """ids と同じ順に並べ替える。含むサンプルが違えばエラー。

        ids: (n,)
        """
        order = np.argsort(self["id"], kind="stable")
        target = np.argsort(np.argsort(ids, kind="stable"), kind="stable")
        if len(ids) != len(self) or not np.array_equal(self["id"][order[target]], ids):
            raise ValueError("評価したサンプルが違うので、同じサンプルどうしの差を取れない")
        return self._rows(order[target])

    def resampled(self, rows: np.ndarray, group: np.ndarray) -> Samples:
        """rows 行目を (重複を許して) 取り出す。id は振り直し、group は渡した番号にする。

        rows、group: (m,)。何千回も呼ぶので、使わない id と group の中身は写さず、検査もしない。
        """
        picked = {k: v[rows] for k, v in self.columns.items() if k not in ("id", "group")}
        picked["id"] = np.arange(len(rows))
        if self.group is not None:
            picked["group"] = group
        out = object.__new__(Samples)
        object.__setattr__(out, "columns", picked)
        return out

    def _rows(self, rows: np.ndarray) -> Samples:
        return Samples({k: v[rows] for k, v in self.columns.items()})


def write_samples(run_dir: Path, columns: Mapping[str, Any], *, compact: bool = False) -> Path:
    """1 件ごとの記録を書く。件数が多く数字だけなら compact=True (npz) が小さい。"""
    samples = Samples({k: np.asarray(v) for k, v in columns.items()})
    if compact:
        path = run_dir / NPZ
        arrays: dict[str, Any] = dict(samples.columns)
        np.savez_compressed(path, **arrays)
        return path
    path = run_dir / JSONL
    lists = {k: v.tolist() for k, v in samples.columns.items()}
    with open(path, "w") as f:
        for row in zip(*lists.values(), strict=True):
            f.write(json.dumps(dict(zip(lists, row, strict=True)), ensure_ascii=False) + "\n")
    return path


def find_samples(run_dir: Path) -> Path | None:
    return next((run_dir / name for name in FILES if (run_dir / name).exists()), None)


def read_samples(path: Path) -> Samples:
    if path.suffix == ".npz":
        with np.load(path, allow_pickle=False) as z:
            return Samples({k: z[k] for k in z.files})
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    if not rows:
        raise ValueError(f"{path} が空")
    names = rows[0].keys()
    if any(r.keys() != names for r in rows):
        raise ValueError(f"{path} の、行ごとの列が揃っていない")
    return Samples({k: _column([r[k] for r in rows]) for k in names})


def _column(values: list[Any]) -> np.ndarray:
    try:
        return np.asarray(values)
    except ValueError:  # 長さの違うリストなど
        out = np.empty(len(values), dtype=object)
        out[:] = values
        return out

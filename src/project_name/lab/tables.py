"""評価データのファイルから、列を読む。

分割の検査 (lab/splits.py) と、結果に残せない列を引くこと (lab/private.py) に使う。
ファイルの拡張子ごとに読み方を登録する。ほかの形式は、本体に同じ形で足す:

    @register("reader", ".parquet")
    def read_parquet(path: Path, names: Sequence[str]) -> dict[str, np.ndarray]: ...
"""

from __future__ import annotations

import csv
import json
import re
from collections.abc import Sequence
from pathlib import Path

import numpy as np

from project_name.registry import get, register

LEADING_ZERO = re.compile(r"-?0\d")


def read_columns(path: Path, names: Sequence[str]) -> dict[str, np.ndarray]:
    """names の列を読む。どれも (n, ...)。"""
    columns = get("reader", path.suffix)(path, names)
    absent = [n for n in names if n not in columns]
    if absent:
        raise ValueError(f"{path.name} に列 {absent} がない")
    return {n: np.asarray(columns[n]) for n in names}


@register("reader", ".npz")
def read_npz(path: Path, names: Sequence[str]) -> dict[str, np.ndarray]:
    with np.load(path, allow_pickle=False) as z:
        return {n: z[n] for n in names if n in z.files}


@register("reader", ".csv")
def read_csv(path: Path, names: Sequence[str]) -> dict[str, np.ndarray]:
    """全部の値が数字なら数字、そうでなければ文字列の列にする。"""
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = csv.reader(f)
        header = next(rows, [])
        places = {n: header.index(n) for n in names if n in header}
        cells: dict[str, list[str]] = {n: [] for n in places}
        for row in rows:
            for n, i in places.items():
                cells[n].append(row[i])
    return {n: _parse(values) for n, values in cells.items()}


@register("reader", ".jsonl")
def read_jsonl(path: Path, names: Sequence[str]) -> dict[str, np.ndarray]:
    with open(path, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    return {n: np.asarray([r[n] for r in rows]) for n in names if all(n in r for r in rows)}


def _parse(values: list[str]) -> np.ndarray:
    """数字の列なら整数か小数に直す。空のセルは nan にする。

    "007" のように、直すと元に戻せない値があれば、文字列のまま残す (別の id と混ざらないように)。
    """
    if any(LEADING_ZERO.match(v) for v in values) or not any(values):
        return np.asarray(values)
    try:
        return np.asarray([int(v) for v in values], dtype=np.int64)
    except OverflowError:  # 小数に直すと、桁が落ちて別の id と区別できなくなる
        return np.asarray(values)
    except ValueError:
        pass
    try:
        return np.asarray([float(v) if v else np.nan for v in values])
    except ValueError:
        return np.asarray(values)

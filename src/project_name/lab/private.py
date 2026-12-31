"""結果に残せない列 (data.toml の private) の扱い。

利用規約などで正解や元の値を公開できないデータでは、run.py が計算の後に、1 件ごとの記録から
private の列を外す。指標を計算するときは、id を手がかりに手元のデータから引く。
だから指標の計算は、データのあるマシンでしかできない。
"""

from __future__ import annotations

import functools
from pathlib import Path

import numpy as np

from project_name.lab.data import DataError, EvalData, load_data
from project_name.lab.samples import NPZ, Samples, find_samples, read_samples, write_samples
from project_name.lab.tables import read_columns


def drop_private(run_dir: Path, data: EvalData, split: str) -> list[str]:
    """1 件ごとの記録から private の列を外し、外した列を返す。

    外す前に、手元のデータから同じ値を引けることを確かめる。引けなければ、記録はそのままでエラー。
    """
    path = find_samples(run_dir)
    if path is None:
        return []
    samples = read_samples(path)
    kept = Samples({k: v for k, v in samples.columns.items() if k not in data.private})
    restored = attach_private(kept, data, split)
    dropped = [k for k in samples.columns if k in data.private]
    for name in dropped:
        if not _is_same(samples[name], restored[name]):
            raise DataError(
                f"記録の {name} が、評価データの {data.columns[name]} と違う。"
                "指標は評価データの値で計算するので、ジョブか [columns] を直す"
            )
    if dropped:
        write_samples(run_dir, kept.columns, compact=path.name == NPZ)
    return dropped


def attach_private(samples: Samples, data: EvalData, split: str) -> Samples:
    """記録にない private の列を、id を手がかりに評価データから足す。"""
    names = tuple(n for n in data.private if n not in samples.columns)
    if not names:
        return samples
    data.require_open(split)
    source = data.columns
    table = _table(data.version, data.repo, split, tuple(source[n] for n in ("id", *names)))
    rows = _find_rows(table[source["id"]], samples["id"])
    return Samples({**samples.columns, **{n: table[source[n]][rows] for n in names}})


def _find_rows(ids: np.ndarray, wanted: np.ndarray) -> np.ndarray:
    """wanted のそれぞれが ids の何行目か (m,)。

    ids: (n,)、wanted: (m,)
    """
    if (ids.dtype.kind in "US") != (wanted.dtype.kind in "US"):
        ids, wanted = ids.astype(str), wanted.astype(str)
    order = np.argsort(ids, kind="stable")
    places = np.minimum(np.searchsorted(ids, wanted, sorter=order), len(ids) - 1)
    rows = order[places]
    n_absent = int((ids[rows] != wanted).sum())
    if n_absent:
        raise DataError(f"記録の id のうち {n_absent} 個が、評価データにない")
    return rows


def _is_same(a: np.ndarray, b: np.ndarray) -> bool:
    is_number = a.dtype.kind in "biuf" and b.dtype.kind in "biuf"
    if a.shape != b.shape:
        return False
    if is_number:
        return bool(np.allclose(a.astype(float), b.astype(float), equal_nan=True))
    return bool(np.array_equal(a.astype(str), b.astype(str)))


@functools.lru_cache(maxsize=4)
def _table(version: str, root: Path, split: str, columns: tuple[str, ...]) -> dict[str, np.ndarray]:
    """run の数だけ同じファイルを照合して読むのを避ける。"""
    return read_columns(load_data(version, root).path(split), columns)

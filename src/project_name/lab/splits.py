"""分割の検査: 学習と評価のデータが重なっていないか、学習が評価より前にあるか。

data.toml に列の名前を書くと、run.py が計算の前に調べる。

    [columns]            # 記録での列の名前 = データでの列の名前
    id = "entry_id"      # 必須。どの分割でも重ならない
    group = "race_id"    # 互いに似たサンプルのまとまり (あれば)。2 つの分割にまたがらない
    time = "start_at"    # 数字か ISO 8601 の日時 (あれば)。学習の分割は、評価の分割より前にある

    [splits.train]
    role = "train"

    [splits.dev]
    train = ["train"]             # この評価で使う学習の分割。省くと role = "train" の全部
    may_overlap = ["train_all"]   # 重なってよい分割 (期間をずらして何度も評価するときなど)
    may_share_group = ["train"]   # まとまりだけは、またがってよい分割

封印した分割も、ここでは id・group・time だけを読む。
特徴量に未来の情報が入っていないかは、ここでは分からない (版の README.md に書いて確かめる)。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path
from typing import Any

import numpy as np

from project_name.lab.data import HOLDOUT, TRAIN, DataError, EvalData, load_data
from project_name.lab.tables import read_columns

KEYS = ("id", "group", "time")
RELATIONS = ("train", "may_overlap", "may_share_group")
SPLIT_KEYS = {"file", "sha256", "n", "role", "description", *RELATIONS}
N_EXAMPLES = 3
CHECKED = "ok"


@dataclass
class Report:
    """errors があれば計算を始めない。notes は、調べていないこと。"""

    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def check_splits(data: EvalData) -> Report:
    """このマシンにある分割を調べる。"""
    report = Report(errors=_config_errors(data))
    if report.errors:
        return report
    if not data.columns:
        report.notes.append("data.toml に [columns] がないので、分割の漏れを調べていない")
        return report
    missing = data.missing()
    if missing:
        report.notes.append(f"このマシンにない分割は調べていない: {', '.join(missing)}")
    tables = {}
    for name in data.split_names():
        if name in missing:
            continue
        try:
            tables[name] = _read_keys(data, name)
        except (KeyError, ValueError) as e:
            report.errors.append(f"{name}: {e.args[0]}")
    for a, b in combinations(tables, 2):
        report.errors += _overlap_errors(data, tables, a, b)
    for name in tables:
        report.errors += _time_errors(data, tables, name)
    return report


def data_for_run(version: str, split: str, root: Path, *, is_open: bool) -> dict[str, Any]:
    """計算の前に評価データを確かめ、run に記録する内容を返す。使えなければ DataError。"""
    data = load_data(version, root)
    data.verify()
    if data.is_holdout(split) and not is_open:
        raise DataError(
            f"分割 {split} は封印されている。人間の了承を得て "
            '--open-holdout "<理由>" を付ける (docs/rules/evaluation.md)'
        )
    data.file_path(split)
    report = check_splits(data)
    if report.errors:
        raise DataError("分割の検査に通らない:\n" + "\n".join(f"  - {e}" for e in report.errors))
    return {
        "version": data.version,
        "split": split,
        "sha256": data.fingerprint(),
        "split_check": "; ".join(report.notes) or CHECKED,
        "private": list(data.private),
    }


def _config_errors(data: EvalData) -> list[str]:
    names, columns = data.split_names(), data.columns
    out = []
    for name in names:
        spec = data.split(name)
        unknown = sorted(spec.keys() - SPLIT_KEYS)
        if unknown:
            out.append(f"{name}: 知らない項目 {unknown} (使えるのは {sorted(SPLIT_KEYS)})")
        if spec.get("role") not in (None, TRAIN, HOLDOUT):
            out.append(f"{name}: role は {TRAIN} か {HOLDOUT} ({spec['role']!r})")
        for key in RELATIONS:
            absent = [other for other in spec.get(key, []) if other not in names]
            if absent:
                out.append(f"{name}: {key} に、ない分割 {absent} が書かれている")
    needed = {"id", *data.private} if columns or data.private else set()
    absent = sorted(needed - columns.keys())
    if absent:
        out.append(f"[columns] に {absent} がない")
    return out


def _read_keys(data: EvalData, split: str) -> dict[str, np.ndarray]:
    """分割の id・group・time (n,)。空の値、重複、件数の違いがあればエラー。"""
    names = {k: data.columns[k] for k in KEYS if k in data.columns}
    raw = read_columns(data.file_path(split), list(names.values()))
    table = {k: raw[column] for k, column in names.items()}
    if "time" in table:
        table["time"] = _as_time(table["time"])
    for key, values in table.items():
        if _is_blank(values).any():
            raise ValueError(f"{key} ({names[key]}) に空の値がある")
    n = len(table["id"])
    if len(np.unique(table["id"])) != n:
        raise ValueError(f"id ({names['id']}) が重複している")
    expected = data.split(split).get("n", n)
    if n != expected:
        raise ValueError(f"件数が {n} (data.toml の n は {expected})")
    return table


def _as_time(values: np.ndarray) -> np.ndarray:
    if values.dtype.kind not in "UO":
        return values
    try:
        return values.astype("datetime64[us]")
    except ValueError:
        raise ValueError("time は、数字か ISO 8601 の日時 (2026-01-31T09:00) で書く") from None


def _is_blank(values: np.ndarray) -> np.ndarray:
    """空の値か (n,)。"""
    if values.dtype.kind == "f":
        return np.isnan(values)
    if values.dtype.kind == "M":
        return np.isnat(values)
    return np.isin(values.astype(str), ("", "None", "nan"))


def _overlap_errors(
    data: EvalData, tables: dict[str, dict[str, np.ndarray]], a: str, b: str
) -> list[str]:
    if _is_allowed(data, "may_overlap", a, b):
        return []
    out = []
    for key in ("id", "group"):
        if key not in tables[a] or (key == "group" and _is_allowed(data, "may_share_group", a, b)):
            continue
        shared = np.intersect1d(tables[a][key], tables[b][key])
        if len(shared):
            examples = ", ".join(str(v) for v in shared[:N_EXAMPLES])
            out.append(f"{a} と {b} に、同じ {key} が {len(shared)} 個ある (例: {examples})")
    return out


def _is_allowed(data: EvalData, key: str, a: str, b: str) -> bool:
    return b in data.split(a).get(key, []) or a in data.split(b).get(key, [])


def _time_errors(data: EvalData, tables: dict[str, dict[str, np.ndarray]], name: str) -> list[str]:
    spec = data.split(name)
    if "time" not in tables[name] or spec.get("role") == TRAIN:
        return []
    default = [s for s in data.split_names() if data.split(s).get("role") == TRAIN]
    first = tables[name]["time"].min()
    out = []
    for train in spec.get("train", default):
        if train in tables and tables[train]["time"].max() >= first:
            last = tables[train]["time"].max()
            out.append(
                f"学習の {train} が、評価の {name} より前で終わっていない ({last} ≥ {first})"
            )
    return out

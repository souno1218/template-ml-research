"""GitHub に置けないデータが、commit に混ざっていないかの検査。

リポジトリの外に置く版 (data.toml に store がある) が 1 つでもあれば、次を止める。

1. その版のディレクトリに、data.toml と README.md 以外のファイルがある
2. 評価データと中身が同じファイルがある (名前や場所を変えたもの)
3. データの拡張子のファイルが、決まった場所の外にある (一部を切り出したもの)

git の索引 (これから commit するものを含む) と、まだ push していない commit を見る。
後の commit で消しても、push すれば履歴に残るため。
"""

from __future__ import annotations

import fnmatch
import hashlib
import subprocess
from pathlib import Path, PurePosixPath

from project_name.lab.data import EvalData, list_data, load_data

DESCRIPTION_FILES = ("data.toml", "README.md")
DATA_SUFFIXES = {
    *(".csv", ".tsv", ".jsonl", ".parquet", ".feather", ".arrow", ".xls", ".xlsx"),
    *(".npz", ".npy", ".pkl", ".pickle", ".h5", ".hdf5"),
    *(".db", ".sqlite", ".sqlite3", ".duckdb", ".zip", ".gz", ".zst"),
}
# データの拡張子のファイルを置いてよい場所 (1 件ごとの記録は、run.py が出せない列を外している)
ALLOWED = ("experiments/*/results/*/s*/per_sample.*", "tests/*")


def find_leaks(root: Path) -> list[str]:
    """見つけたものの説明。リポジトリの外に置く版がなければ、何も調べない。"""
    versions = [load_data(v, root) for v in list_data(root)]
    outside = [v for v in versions if v.store is not None]
    if not outside:
        return []
    inside = [f"bench/data/{v.version}/*" for v in versions if v.store is None]
    known = {s["sha256"]: f"{v.version} の {n}" for v in outside for n, s in _splits(v)}
    out = []
    for path, blob in sorted(_blobs(root)):
        reason = _reason(path, outside, inside)
        if reason is None:
            content = subprocess.run(
                ["git", "cat-file", "blob", blob], cwd=root, check=True, capture_output=True
            ).stdout
            source = known.get(hashlib.sha256(content).hexdigest())
            reason = source and f"評価データ {source} と中身が同じ"
        if reason:
            out.append(f"{path}: {reason}")
    return out


def _splits(data: EvalData) -> list[tuple[str, dict]]:
    return [(name, data.split(name)) for name in data.split_names()]


def _reason(path: str, outside: list[EvalData], inside: list[str]) -> str | None:
    p = PurePosixPath(path)
    for v in outside:
        if path.startswith(f"bench/data/{v.version}/") and p.name not in DESCRIPTION_FILES:
            return f"版 {v.version} のデータはリポジトリに入れない (置き場所は {v.store})"
    is_allowed = any(fnmatch.fnmatchcase(path, a) for a in (*ALLOWED, *inside))
    if p.suffix.lower() in DATA_SUFFIXES and not is_allowed:
        return "データの形式のファイル。GitHub に置けないデータの一部でないことが分からない"
    return None


def _blobs(root: Path) -> set[tuple[str, str]]:
    """索引と、まだ push していない commit にあるファイルの (パス, blob)。"""
    out = set()
    for line in _git(root, "ls-files", "-s", "-z").split("\0"):
        if line:
            info, path = line.split("\t", 1)
            mode, blob, _ = info.split()
            if mode != "160000":  # submodule には blob がない
                out.add((path, blob))
    has_head = subprocess.run(
        ["git", "rev-parse", "-q", "--verify", "HEAD"], cwd=root, check=False, capture_output=True
    )
    if has_head.returncode == 0:
        log = ["log", "--no-renames", "--diff-filter=d", "--raw", "--no-abbrev", "-m", "-z"]
        fields = _git(root, *log, "--format=", "HEAD", "--not", "--remotes").split("\0")
        for info, path in zip(fields[::2], fields[1::2], strict=False):
            out.add((path, info.split()[3]))
    return out


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True
    ).stdout

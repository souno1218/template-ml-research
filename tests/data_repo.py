"""テスト用の評価データを作る道具。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from project_name.lab.data import EvalData, load_data, sha256

COLUMNS = '[columns]\nid = "key"\ngroup = "race"\ntime = "at"\ny = "won"\n'
HEADER = "key,race,at,won\n"


def table(keys: Sequence[int], *, race: int, at: str) -> str:
    """1 つのまとまりの行を持つ CSV。won は key が偶数なら 1。"""
    return HEADER + "".join(f"{k},{race},{at},{1 - k % 2}\n" for k in keys)


CLEAN = {
    "train": table([1, 2, 3], race=1, at="2026-01-01"),
    "dev": table([4, 5], race=2, at="2026-02-01"),
    "final": table([6, 7], race=3, at="2026-03-01"),
}
ROLES = {"train": 'role = "train"\n', "final": 'role = "holdout"\n'}


def make_data(
    root: Path,
    files: Mapping[str, str] | None = None,
    *,
    extra: Mapping[str, str] | None = None,
    head: str = COLUMNS,
    files_dir: Path | None = None,
) -> EvalData:
    """bench/data/v1 を作る。

    files: {分割: CSV の中身}、extra: {分割: 足す項目}、head: [splits] より前の項目
    """
    d = root / "bench" / "data" / "v1"
    d.mkdir(parents=True, exist_ok=True)
    text = f'version = "v1"\n{head}'
    for name, content in (CLEAN if files is None else files).items():
        path = (files_dir or d) / f"{name}.csv"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        text += f'[splits.{name}]\nfile = "{name}.csv"\nsha256 = "{sha256(path)}"\n'
        text += ROLES.get(name, "") + (extra or {}).get(name, "")
    (d / "data.toml").write_text(text)
    return load_data("v1", root)

"""評価データ (bench/data/<版>/) の読み込みと照合、封印した分割の扱い。

data.toml に分割ごとのファイルと sha256 を書き、読み込むたびに照合する。
一度使い始めた版 (data.toml を commit した版) は変更しない。データを足すときは次の版を作る。
指標はここに書かない (eval/metrics.py と bench/ruler.toml)。

    version = "v1"
    description = "..."

    [splits.dev]
    file = "dev.npz"
    sha256 = "..."
    n = 1000            # サンプル数 (任意)

    [splits.holdout]
    file = "holdout.npz"
    sha256 = "..."
    role = "holdout"    # 封印。run.py --open-holdout "<理由>" のときだけ読める

データの中身の読み方はプロジェクトによって違うので、ここでは場所と照合だけを扱う。
封印は手違いを防ぐ仕組みで、ファイルを直接読むことまでは防げない。
"""

from __future__ import annotations

import contextlib
import contextvars
import hashlib
import tomllib
from collections.abc import Generator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from project_name.lab.gitstate import repo_root

HOLDOUT = "holdout"
_is_holdout_open = contextvars.ContextVar("is_holdout_open", default=False)


class HoldoutSealedError(PermissionError):
    """封印した分割を、了承の印なしで読もうとした。"""


@contextlib.contextmanager
def open_holdout() -> Generator[None]:
    """この中でだけ、封印した分割を読める。run.py が --open-holdout のときに使う。"""
    token = _is_holdout_open.set(True)
    try:
        yield
    finally:
        _is_holdout_open.reset(token)


@dataclass
class EvalData:
    """評価データの 1 つの版。"""

    version: str
    root: Path
    spec: dict[str, Any]

    def split_names(self) -> list[str]:
        return list(self.spec.get("splits", {}))

    def is_holdout(self, split: str) -> bool:
        return self._split(split).get("role") == HOLDOUT

    def path(self, split: str) -> Path:
        """分割のファイルの場所。照合してから返す。封印した分割は、開けていなければエラー。"""
        if self.is_holdout(split) and not _is_holdout_open.get():
            raise HoldoutSealedError(
                f"評価データ {self.version} の {split} は封印されている。"
                '人間の了承を得て run.py --open-holdout "<理由>" で開ける '
                "(docs/rules/evaluation.md)"
            )
        self.verify(split)
        return self.root / self._split(split)["file"]

    def verify(self, split: str | None = None) -> None:
        """ファイルのハッシュを data.toml と照合する。合わなければエラー。"""
        for name in [split] if split is not None else self.split_names():
            s = self._split(name)
            digest = sha256(self.root / s["file"])
            if digest != s["sha256"]:
                raise ValueError(
                    f"評価データ {self.version} の {name} が変更されている "
                    f"(sha256 {digest[:12]}…、記録は {s['sha256'][:12]}…)。"
                    "版は変更せず、次の版を作る"
                )

    def fingerprint(self) -> str:
        """この版を表すハッシュ (data.toml の sha256)。data.toml は各ファイルのハッシュを含む。"""
        return sha256(self.root / "data.toml")

    def _split(self, name: str) -> dict[str, Any]:
        try:
            return self.spec["splits"][name]
        except KeyError:
            raise KeyError(
                f"評価データ {self.version} に分割 {name} がない (あるのは {self.split_names()})"
            ) from None


def load_data(version: str, root: str | Path | None = None) -> EvalData:
    """bench/data/<version>/data.toml を読む。

    root はリポジトリの根 (省略すると今いる場所から探す)。
    """
    base = Path(root) if root is not None else repo_root()
    d = base / "bench" / "data" / version
    with open(d / "data.toml", "rb") as f:
        spec = tomllib.load(f)
    if spec.get("version") != version:
        raise ValueError(
            f"{d}/data.toml の version が {spec.get('version')!r} (ディレクトリは {version})"
        )
    return EvalData(version, d, spec)


def list_data(root: Path) -> list[str]:
    """評価データの版の一覧 (v2 の次が v10 になる順)。"""
    d = root / "bench" / "data"
    if not d.is_dir():
        return []
    found = [p.name for p in d.iterdir() if (p / "data.toml").exists()]
    return sorted(found, key=lambda v: (len(v), v))


def sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

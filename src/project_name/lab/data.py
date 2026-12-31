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

GitHub に置けないデータは、version の下に次を足す。リポジトリに残るのは data.toml だけになる。

    store = "my-store"            # 置き場所の名前。実際の場所は、マシンごとに STORES_FILE に書く
    fetch = "scripts/get_x.py"    # 取得の台本 (任意)
    terms = "研究目的のみ"         # 使える範囲 (任意)
    private = ["y"]               # 結果に残してはいけない列 (lab/private.py)

列の名前 ([columns]) と分割どうしの関係は lab/splits.py。
データの中身の読み方はプロジェクトによって違うので、ここでは場所と照合だけを扱う。
封印は手違いを防ぐ仕組みで、ファイルを直接読むことまでは防げない。
"""

from __future__ import annotations

import contextlib
import contextvars
import hashlib
import os
import tomllib
from collections.abc import Generator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from project_name.lab.gitstate import repo_root

HOLDOUT, TRAIN = "holdout", "train"
# 置き場所の名前 → このマシンでのパス (例: my-store = "/mnt/d/data")。リポジトリの外に置く
STORES_FILE = Path("~/.config/ml-research/stores.toml")
STORES_ENV = "ML_RESEARCH_STORES"  # STORES_FILE と違う場所に置くときの環境変数
_is_holdout_open = contextvars.ContextVar("is_holdout_open", default=False)


class DataError(ValueError):
    """評価データを使えない。"""


class DataMissingError(DataError):
    """評価データのファイルが、このマシンにない。"""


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

    @property
    def repo(self) -> Path:
        """リポジトリの根 (root は bench/data/<版>)。"""
        return self.root.parents[2]

    def split_names(self) -> list[str]:
        return list(self.spec.get("splits", {}))

    @property
    def store(self) -> str | None:
        """リポジトリの外の置き場所の名前。リポジトリの中にあれば None。"""
        return self.spec.get("store")

    @property
    def columns(self) -> dict[str, str]:
        """記録での列の名前 → データでの列の名前。"""
        return self.spec.get("columns", {})

    @property
    def private(self) -> tuple[str, ...]:
        """結果に残してはいけない列 (記録での名前)。"""
        return tuple(self.spec.get("private", ()))

    def is_holdout(self, split: str) -> bool:
        return self.split(split).get("role") == HOLDOUT

    def path(self, split: str) -> Path:
        """分割のファイルの場所。照合してから返す。封印した分割は、開けていなければエラー。"""
        self.require_open(split)
        self.verify(split)
        return self.file_path(split)

    def require_open(self, split: str) -> None:
        """封印した分割を、開けていないのに使おうとしたらエラー。"""
        if self.is_holdout(split) and not _is_holdout_open.get():
            raise HoldoutSealedError(
                f"評価データ {self.version} の {split} は封印されている。"
                '人間の了承を得て run.py --open-holdout "<理由>" で開ける '
                "(docs/rules/evaluation.md)"
            )

    def file_path(self, split: str) -> Path:
        """分割のファイルの場所 (照合も、封印の確認もしない)。このマシンになければエラー。"""
        path = self._base_dir() / self.split(split)["file"]
        if not path.exists():
            raise DataMissingError(
                f"評価データ {self.version} の {split} がこのマシンにない ({path})。"
                f"{self._how_to_get()}"
            )
        return path

    def missing(self) -> list[str]:
        """このマシンにない分割。リポジトリの中のデータがないのは誤りなので、ここには含めない。"""
        if self.store is None:
            return []
        return [name for name in self.split_names() if not self._is_present(name)]

    def verify(self, split: str | None = None) -> None:
        """ファイルのハッシュを data.toml と照合する。合わなければエラー。

        split を省くと、このマシンにある分割を全部照合する (ないものは missing() で分かる)。
        """
        missing = self.missing()
        names = [name for name in self.split_names() if name not in missing]
        for name in [split] if split is not None else names:
            s = self.split(name)
            digest = sha256(self.file_path(name))
            if digest != s["sha256"]:
                raise DataError(
                    f"評価データ {self.version} の {name} が変更されている "
                    f"(sha256 {digest[:12]}…、記録は {s['sha256'][:12]}…)。"
                    "版は変更せず、次の版を作る"
                )

    def fingerprint(self) -> str:
        """この版を表すハッシュ (data.toml の sha256)。data.toml は各ファイルのハッシュを含む。"""
        return sha256(self.root / "data.toml")

    def _base_dir(self) -> Path:
        if self.store is None:
            return self.root
        stores = Path(os.environ.get(STORES_ENV) or STORES_FILE).expanduser()
        known = tomllib.loads(stores.read_text()) if stores.exists() else {}
        if self.store not in known:
            raise DataMissingError(
                f"評価データ {self.version} の置き場所 {self.store} が、"
                "このマシンで決まっていない。"
                f'{stores} に {self.store} = "<ディレクトリ>" と書く。{self._how_to_get()}'
            )
        return Path(known[self.store]).expanduser()

    def _is_present(self, split: str) -> bool:
        try:
            self.file_path(split)
        except DataMissingError:
            return False
        return True

    def _how_to_get(self) -> str:
        fetch = self.spec.get("fetch")
        return f"取得の台本: {fetch}" if fetch else f"{self.root.name}/README.md を見る"

    def split(self, name: str) -> dict[str, Any]:
        """data.toml の [splits.<name>]。"""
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

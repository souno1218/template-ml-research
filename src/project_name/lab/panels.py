"""途中経過の画面の部品。問題ごとの画面と警告は、これを使って src/project_name/watch.py に書く。

    @panel("月ごとの当たりやすさ", when="eval")
    def by_month(run: Run) -> Block | None:
        return bars(x=months, y={"今回": now, "基準線": base}, unit="%")

    @alert("検証の loss が上がり続けている")
    def overfit(run: Run) -> bool: ...

画面の中身は計算する側で作り、見る側 (tools/monitor/) は受け取った部品を並べるだけにする。
1 つの画面や警告が失敗しても、その部分に理由が出るだけで、ほかの画面と計算は続く。
"""

from __future__ import annotations

import base64
import io
import json
import math
import statistics
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

import numpy as np

from project_name.lab.curves import Row, read_curve
from project_name.lab.results import Result
from project_name.lab.runs import find_runs
from project_name.lab.samples import Samples, find_samples

MAX_SERIES = 4  # これより多い系列は、色で見分けられない
MAX_POINTS = 1000  # 1 本の線の点の数。多ければ間引く
MAX_ITEMS = 500  # 表の行・例・棒の数。多ければ後ろを省く
MAX_BYTES = 2_000_000  # 1 つの画面の大きさ
PNG_HEAD = b"\x89PNG\r\n\x1a\n"

Values = Sequence[float] | np.ndarray  # (n,)


# ---- 部品


@dataclass(frozen=True)
class Block:
    """画面の部品 1 つ。下の関数で作る。"""

    kind: str
    data: dict[str, Any]

    def to_json(self) -> dict[str, Any]:
        return {"kind": self.kind, **self.data}


@runtime_checkable
class Figure(Protocol):
    """matplotlib の図のように、savefig で PNG を書けるもの。"""

    def savefig(self, fname: Any, *, format: str) -> None: ...


def line(x: Values, y: Mapping[str, Values], *, unit: str = "") -> Block:
    """折れ線。x は数。点が多ければ間引く。"""
    _check_series(x, y)
    every = max(1, -(-len(x) // MAX_POINTS))
    data = {"x": _plain(x[::every]), "y": {k: _plain(v[::every]) for k, v in y.items()}}
    return Block("line", {**data, "unit": unit})


def bars(x: Sequence[Any], y: Mapping[str, Values], *, unit: str = "") -> Block:
    """分類ごとの棒。値はそのまま出るので、割合は 100 を掛けて unit="%" にする。"""
    return _grouped("bars", x, y, unit)


def stack(x: Sequence[Any], y: Mapping[str, Values], *, unit: str = "") -> Block:
    """内訳。x ごとに 1 本の帯を、系列の値で分ける。値は 0 以上。"""
    if any(v < 0 for values in y.values() for v in values):
        raise ValueError("stack の値は 0 以上にする")
    return _grouped("stack", x, y, unit)


def table(head: Sequence[str], rows: Sequence[Sequence[Any]]) -> Block:
    """表。"""
    if any(len(r) != len(head) for r in rows):
        raise ValueError("表の行の長さが、見出しと違う")
    return Block("table", {"head": _plain(head), **_limited("rows", rows)})


def stat(values: Mapping[str, float], *, unit: str = "") -> Block:
    """大きく出す数字。"""
    return Block("stat", {"values": {k: _plain(v) for k, v in values.items()}, "unit": unit})


def card(
    title: str,
    fields: Mapping[str, Any],
    *,
    tag: str = "",
    note: str = "",
    block: Block | None = None,
) -> dict[str, Any]:
    """cards に渡す 1 件。tag は絞り込みのボタンになる。block には図などを 1 つ入れられる。"""
    return {
        "title": title,
        "tag": tag,
        "note": note,
        "fields": {k: str(v) for k, v in fields.items()},
        "block": None if block is None else block.to_json(),
    }


def cards(items: Sequence[dict[str, Any]]) -> Block:
    """1 件ごとの例。card で作ったものを並べる。絞り込みとページ送りは画面が付ける。"""
    return Block("cards", _limited("items", items))


def image(source: bytes | Path | Figure, *, alt: str = "図") -> Block:
    """PNG の画像。バイト列・ファイル・matplotlib の図を渡せる。"""
    if isinstance(source, Path):
        data = source.read_bytes()
    elif isinstance(source, Figure):
        buffer = io.BytesIO()
        source.savefig(buffer, format="png")
        data = buffer.getvalue()
    else:
        data = source
    if not data.startswith(PNG_HEAD):
        raise ValueError("画像は PNG にする")
    return Block("image", {"png": base64.b64encode(data).decode(), "alt": alt})


def text(body: str) -> Block:
    """文章。改行はそのまま出る。"""
    return Block("text", {"text": body})


def _check_series(x: Sequence[Any] | np.ndarray, y: Mapping[str, Values]) -> None:
    if not 1 <= len(y) <= MAX_SERIES:
        raise ValueError(f"系列は 1 〜 {MAX_SERIES} 個にする (今は {len(y)} 個)")
    for name, values in y.items():
        if len(values) != len(x):
            raise ValueError(f"{name} の長さが x と違う: {len(values)} と {len(x)}")


def _grouped(kind: str, x: Sequence[Any], y: Mapping[str, Values], unit: str) -> Block:
    _check_series(x, y)
    data = {
        "x": [str(v) for v in x[:MAX_ITEMS]],
        "y": {k: _plain(v[:MAX_ITEMS]) for k, v in y.items()},
        "unit": unit,
        "omitted": max(0, len(x) - MAX_ITEMS),
    }
    return Block(kind, data)


def _limited(name: str, items: Sequence[Any]) -> dict[str, Any]:
    return {name: _plain(items[:MAX_ITEMS]), "omitted": max(0, len(items) - MAX_ITEMS)}


def _plain(value: Any) -> Any:
    """JSON に書ける形にする。numpy の値は Python の値に、NaN と無限大は None に直す。"""
    if isinstance(value, np.ndarray | np.generic):
        value = value.tolist()
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple | range):
        return [_plain(v) for v in value]
    return value


# ---- 画面と警告に渡す run


class Curve(dict[str, list[float]]):
    """学習曲線の値: 名前 → 書いた順の値。まだ書いていない名前は空のリスト。"""

    def __missing__(self, name: str) -> list[float]:
        return []


@dataclass(frozen=True)
class Run:
    """画面と警告に渡す、1 本の run。計算の途中でも呼ばれるので、まだない値は空になる。"""

    dir: Path
    root: Path  # リポジトリの根

    @cached_property
    def meta(self) -> dict[str, Any]:
        """施策 (experiment)、案 (variant)、seed、commit、状態 (status) など。"""
        return json.loads((self.dir / "meta.json").read_text())

    @cached_property
    def metrics(self) -> dict[str, Any]:
        """ジョブが書いた metrics.json。まだなければ空。"""
        path = self.dir / "metrics.json"
        return json.loads(path.read_text()) if path.exists() else {}

    @cached_property
    def rows(self) -> list[Row]:
        """学習曲線の行 (step と、そのとき書いた値)。"""
        return read_curve(self.dir)

    @cached_property
    def curve(self) -> Curve:
        """学習曲線の、名前ごとの値。"""
        out = Curve()
        for row in self.rows:
            for name, value in row.items():
                out.setdefault(name, []).append(value)
        return out

    @property
    def has_evaluation(self) -> bool:
        """評価まで終わったか。封印した分割の run では、中身を画面に出さないので False。"""
        is_ok = self.meta.get("status") == "ok" and not self.meta.get("holdout")
        return is_ok and find_samples(self.dir) is not None

    @cached_property
    def samples(self) -> Samples:
        """1 件ごとの記録。when="eval" の画面で使う。"""
        result = Result(
            variant=self.meta["variant"],
            seed=int(self.meta["seed"]),
            meta=self.meta,
            metrics=self.metrics,
            config={},
            samples_path=find_samples(self.dir) if self.has_evaluation else None,
            root=self.root,
        )
        samples = result.samples()
        if samples is None:
            raise ValueError('1 件ごとの記録がない。画面に when="eval" を付ける')
        return samples

    def other(self, variant: str) -> Run | None:
        """同じ施策・同じ seed の、別の案の終わった run (比べる相手)。なければ None。"""
        runs = find_runs(self.dir.parent, self.meta["experiment"])
        same = [
            r for r in runs if (r.meta["variant"], r.meta["seed"]) == (variant, self.meta["seed"])
        ]
        return Run(same[-1].dir, self.root) if same else None


# ---- 登録と実行

When = Literal["train", "eval"]
PanelFunction = Callable[[Run], Block | None]
AlertFunction = Callable[[Run], bool | str]


@dataclass(frozen=True)
class Panel:
    function: PanelFunction
    when: When


PANELS: dict[str, Panel] = {}
ALERTS: dict[str, AlertFunction] = {}


def panel(title: str, *, when: When = "train") -> Callable[[PanelFunction], PanelFunction]:
    """画面を登録する。when: "train" は計算の途中から、"eval" は評価が終わってから作る。

    関数が None を返したら、その画面は出さない。
    """

    def register(function: PanelFunction) -> PanelFunction:
        _check_new(title, PANELS)
        PANELS[title] = Panel(function, when)
        return function

    return register


def alert(name: str) -> Callable[[AlertFunction], AlertFunction]:
    """警告を登録する。関数が True か文を返したら、画面に出し、1 回だけ通知する。"""

    def register(function: AlertFunction) -> AlertFunction:
        _check_new(name, ALERTS)
        ALERTS[name] = function
        return function

    return register


def _check_new(name: str, registered: Mapping[str, Any]) -> None:
    if name in registered:
        raise ValueError(f"同じ名前が 2 つある: {name}")


def render(
    run: Run, panels: Mapping[str, Panel], alerts: Mapping[str, AlertFunction]
) -> dict[str, Any]:
    """画面と警告を全部作る。失敗したものは、理由を入れて続ける。"""
    made, warnings = [], []
    for title, p in panels.items():
        if p.when == "eval" and not run.has_evaluation:
            continue
        try:
            block = p.function(run)
            if block is not None:
                made.append({"title": title, "block": _checked(block)})
        except Exception as e:
            made.append({"title": title, "error": describe(e)})
    for name, function in alerts.items():
        try:
            result = function(run)
        except Exception as e:
            made.append({"title": f"警告「{name}」", "error": describe(e)})
            continue
        if result:
            warnings.append({"name": name, "text": result if isinstance(result, str) else name})
    return {"panels": made, "alerts": warnings}


def describe(error: BaseException) -> str:
    """画面に出す、失敗の理由。"""
    return f"{type(error).__name__}: {error}"[:500]


def _checked(block: Block) -> dict[str, Any]:
    if not isinstance(block, Block):
        raise TypeError(f"部品 (bars や table など) を返す。今は {type(block).__name__}")
    data = block.to_json()
    size = len(json.dumps(data, ensure_ascii=False, allow_nan=False).encode())
    if size > MAX_BYTES:
        raise ValueError(f"画面が大きすぎる: {size:,} バイト (上限 {MAX_BYTES:,})")
    return data


# ---- 最初から入っている警告

MIN_HISTORY = 8  # 跳ね上がりを見るのに要る点の数


@alert("loss が NaN か無限大になった")
def broken_loss(run: Run) -> bool | str:
    for name, values in _losses(run):
        if not all(math.isfinite(v) for v in values):
            return f"{name} が NaN か無限大になった"
    return False


@alert("loss が急に跳ね上がった")
def loss_jump(run: Run) -> bool | str:
    """直前より 2 割以上、ふだんの動きの 10 倍以上、上がったところ。"""
    for name, values in _losses(run):
        if len(values) < MIN_HISTORY or not all(math.isfinite(v) for v in values):
            continue
        rises = np.diff(values)
        usual = statistics.median(np.abs(rises).tolist())
        for before, rise in zip(values, rises, strict=False):
            if rise > max(10 * usual, 0.2 * abs(before)):
                return f"{name} が {before:.4g} から {before + rise:.4g} に跳ね上がった"
    return False


def _losses(run: Run) -> list[tuple[str, list[float]]]:
    return [(k, v) for k, v in run.curve.items() if "loss" in k.lower()]

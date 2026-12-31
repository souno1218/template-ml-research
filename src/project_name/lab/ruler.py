"""物差し (bench/ruler.toml): 今どの指標で選ぶか。

[goal] は最後に達成したいこと、[now] は今の段階の物差し。人間の了承で変える
(docs/rules/evaluation.md)。施策は、提案のときに [now] を Proposal に写して使う。
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

RULER_PATH = Path("bench") / "ruler.toml"
REQUIRED = {
    "goal": ("text", "metric", "data", "split"),
    "now": ("name", "metric", "data", "split", "tolerance", "why", "gap", "decision"),
}


@dataclass(frozen=True)
class Ruler:
    """今の段階の物差し。tolerance は、ほぼ同じとみなす悪化の幅 (指標の単位)。"""

    metric: str
    tolerance: float
    data: str
    split: str
    watch: tuple[str, ...] = ()
    spec: dict[str, Any] = field(default_factory=dict, compare=False)


def load_ruler(root: Path) -> Ruler | None:
    """物差し。まだ決めていなければ (metric が空なら) None。書き漏れがあればエラー。"""
    path = root / RULER_PATH
    if not path.exists():
        return None
    spec = tomllib.loads(path.read_text())
    now = spec.get("now", {})
    if not now.get("metric"):
        return None
    missing = [
        f"{table}.{key}"
        for table, keys in REQUIRED.items()
        for key in keys
        if spec.get(table, {}).get(key) in (None, "")
    ]
    if missing:
        raise ValueError(f"{RULER_PATH} に書いていない項目がある: {', '.join(missing)}")
    if not (root / now["decision"]).exists():
        raise ValueError(f"{RULER_PATH} の now.decision ({now['decision']}) がない")
    return Ruler(
        metric=now["metric"],
        tolerance=float(now["tolerance"]),
        data=now["data"],
        split=now["split"],
        watch=tuple(now.get("watch", ())),
        spec=spec,
    )

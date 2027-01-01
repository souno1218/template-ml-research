"""受け取ったファイルの保存と読み出し。送られてきたファイルは、元と同じ中身のまま置く。

<data>/<プロジェクト>/runs/<run_id>/meta.json など
<data>/<プロジェクト>/launch/<名前>.json (launch.py の状態)、.machine.jsonl (マシンの状態)
<data>/<プロジェクト>/cards/<施策>/card.md (比較の 1 枚)
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

PROJECT = r"[A-Za-z0-9][\w.-]*"
NAME = re.compile(
    rf"{PROJECT}/(?:"
    r"runs/\d[\w.-]*/(?:meta\.json|progress\.json|curve\.jsonl|metrics\.json|panels\.json|log\.txt)"
    r"|launch/\d[\w.-]*\.(?:json|machine\.jsonl)"
    r"|cards/E\d+/card[\w.-]*\.md)"
)
APPEND_ONLY = ("log.txt", ".jsonl")  # 後ろに足されるだけのファイル。足りない分だけを受け取る
ACTIVITY_FILES = ("progress.json", "curve.jsonl", "log.txt", "meta.json")
MAX_FILE_BYTES = 256 * 1024 * 1024
MAX_CACHED = 400
MAX_CURVE_ROWS = 600
MAX_MACHINE_ROWS = 240
LOG_TAIL_CHARS = 6000


def read_json(path: Path) -> dict[str, Any]:
    """なければ、または壊れていれば空。"""
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(errors="replace").splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:  # 書いている途中だった行
            continue
    return rows


def thin(rows: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """等しい間隔で limit 行以下に減らす。最後の行は残す。"""
    every = max(1, -(-len(rows) // limit))
    return rows[::-1][::every][::-1]


class Store:
    def __init__(self, data: Path):
        self.data, self.lock = data, threading.Lock()
        self.cache: dict[tuple[Path, str], tuple[tuple[int, int], Any]] = {}
        data.mkdir(parents=True, exist_ok=True)

    def path(self, name: str) -> Path:
        if not NAME.fullmatch(name) or ".." in name:
            raise ValueError(f"受け取らない名前: {name[:80]}")
        return self.data / name

    def _cached(self, path: Path, make: Callable[[Path], Any]) -> Any:
        """ファイルが変わるまで、読んだ結果を使い回す。"""
        st = path.stat()
        key = (st.st_size, st.st_mtime_ns)
        hit = self.cache.get((path, make.__name__))
        if hit is None or hit[0] != key:
            if len(self.cache) >= MAX_CACHED:
                self.cache.clear()
            hit = self.cache[path, make.__name__] = (key, make(path))
        return hit[1]

    # ---- 受け取り

    def sync(self, launch: str, files: dict[str, list]) -> dict[str, int]:
        """足りないファイルと、送り始める場所。launch から連絡があった時刻も残す。

        知らない名前は、頼まずに飛ばす (送る側だけが新しい版でも、ほかのファイルは届くように)。
        """
        need = {}
        with self.lock:
            for name, (size, digest) in files.items():
                if not NAME.fullmatch(name) or ".." in name:
                    continue
                p = self.path(name)
                have = p.stat().st_size if p.exists() else -1
                if have != size or self._cached(p, sha256) != digest:
                    need[name] = have if name.endswith(APPEND_ONLY) and 0 < have < size else 0
            if launch:
                seen = self.path(launch).with_suffix(".seen")
                seen.parent.mkdir(parents=True, exist_ok=True)
                seen.touch()
                os.utime(seen)
        return need

    def write(self, name: str, offset: int, body: bytes, digest: str) -> None:
        """offset から body を書く。

        digest は最後の分だけに付く。全体が合わなければ捨てて、次の回に全部を送り直させる。
        """
        p = self.path(name)
        if not 0 <= offset <= MAX_FILE_BYTES:
            raise ValueError("offset が範囲の外")
        part = p.with_name(p.name + ".part")
        with self.lock:
            p.parent.mkdir(parents=True, exist_ok=True)
            if offset == 0:
                part.write_bytes(body)
            else:
                if not part.exists() and p.exists():
                    part.write_bytes(p.read_bytes())
                if not part.exists() or part.stat().st_size != offset:
                    part.unlink(missing_ok=True)
                    raise ValueError("続きの場所が合わない")
                with open(part, "ab") as f:
                    f.write(body)
            if not digest:
                return
            if sha256(part) != digest:
                part.unlink()
                p.unlink(missing_ok=True)
                raise ValueError("中身が合わない (次の回に全部を送り直す)")
            os.replace(part, p)

    # ---- 読み出し

    def launches(self) -> list[dict[str, Any]]:
        """launch.py の記録。新しい順。"""
        out = []
        for p in self.data.glob("*/launch/*.json"):
            # 最後に連絡があった時刻 (この計算の送信が動いた間だけ進む)。順番待ちの間は None
            seen = p.with_suffix(".seen")
            at = seen.stat().st_mtime if seen.exists() else None
            project = p.parents[1].name
            out.append({**read_json(p), "project": project, "name": p.stem, "seen": at, "path": p})
        return sorted(out, key=lambda x: x["name"], reverse=True)

    def runs(self) -> list[dict[str, Any]]:
        """run の一覧。新しい順。"""
        keep = (
            "experiment",
            "variant",
            "seed",
            "status",
            "commit",
            "started",
            "finished",
            "machine",
        )
        out = []
        for p in self.data.glob("*/runs/*/meta.json"):
            meta = self._cached(p, read_json)
            project, run_id = p.parents[2].name, p.parent.name
            out.append(
                {
                    "id": f"{project}/{run_id}",
                    "project": project,
                    "run_id": run_id,
                    **{k: meta.get(k) for k in keep},
                }
            )
        return sorted(out, key=lambda r: r["run_id"], reverse=True)

    def run_dir(self, run: str) -> Path:
        """run: <プロジェクト>/<run_id>"""
        project, _, run_id = run.partition("/")
        return self.path(f"{project}/runs/{run_id}/meta.json").parent

    def last_activity(self, run: str) -> float:
        """計算が最後に何かを書いた時刻。届いた時刻で見る (2 台の時計がずれていてもよいように)。"""
        d = self.run_dir(run)
        files = (d / n for n in ACTIVITY_FILES)
        return max((p.stat().st_mtime for p in files if p.exists()), default=0.0)

    def has_progress(self, run: str) -> bool:
        return (self.run_dir(run) / "progress.json").exists()

    def curve(self, run: str) -> list[dict[str, Any]]:
        """学習曲線。同じ step はまとめ、続きから再開して戻った分は後のほうを残す。"""
        rows: list[dict[str, Any]] = []
        for row in read_jsonl(self.run_dir(run) / "curve.jsonl"):
            while rows and rows[-1]["step"] > row["step"]:
                rows.pop()
            if rows and rows[-1]["step"] == row["step"]:
                rows[-1] |= row
            else:
                rows.append(row)
        return thin(rows, MAX_CURVE_ROWS)

    def alerts(self, run: str) -> list[dict[str, str]]:
        """watch.py の警告のうち、今出ているもの。"""
        path = self.run_dir(run) / "panels.json"
        return self._cached(path, read_json).get("alerts", []) if path.exists() else []

    def detail(self, run: str, known_panels: str = "") -> dict[str, Any]:
        """1 本の run の、画面に出すもの全部。

        known_panels: 画面がもう持っている panels の版。同じなら、大きいので送り直さない。
        """
        d = self.run_dir(run)
        info = next((r for r in self.runs() if r["id"] == run), None)
        if info is None:
            raise KeyError(f"run がない: {run}")
        mine = [
            x
            for x in self.launches()
            if x["seen"] is not None
            and (x["project"], x.get("experiment"), x.get("commit"))
            == (info["project"], info["experiment"], info["commit"])
        ]
        machine = [
            row
            for x in reversed(mine)
            for row in read_jsonl(x["path"].with_suffix(".machine.jsonl"))
        ]
        log, panels = d / "log.txt", d / "panels.json"
        version = self._cached(panels, sha256) if panels.exists() else ""
        newest = {k: v for k, v in mine[0].items() if k != "path"} if mine else None
        return {
            **info,
            "launch": newest,
            "progress": read_json(d / "progress.json"),
            "curve": self.curve(run),
            "machine_state": thin(machine, MAX_MACHINE_ROWS),
            "metrics": flat(read_json(d / "metrics.json")),
            "alerts": self.alerts(run),
            "panels_version": version,
            "panels": None
            if version == known_panels
            else self._cached(panels, read_json).get("panels", []),
            "cards": self.cards(info["project"], str(info["experiment"])),
            "log": log.read_text(errors="replace")[-LOG_TAIL_CHARS:] if log.exists() else "",
            "activity": self.last_activity(run),
            "now": time.time(),
        }

    def cards(self, project: str, experiment: str) -> dict[str, str]:
        """比較の 1 枚: ファイル名 → 中身。"""
        directory = self.data / project / "cards" / experiment
        return {p.stem: p.read_text() for p in sorted(directory.glob("card*.md"))}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def flat(metrics: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    """入れ子の数字を「cost.params」の形に平らにする。数と文字だけを残す。"""
    out = {}
    for k, v in metrics.items():
        if isinstance(v, dict):
            out |= flat(v, f"{prefix}{k}.")
        elif isinstance(v, int | float | str):
            out[prefix + k] = v
    return out

"""学習曲線 runs/<run_id>/curve.jsonl の読み書き。

ジョブが log_metrics で書く。途中経過の画面 (tools/monitor/) と、画面の部品 (lab/panels.py) が読む。
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

CURVE = "curve.jsonl"

Row = dict[str, float]


def log_metrics(run_dir: Path | None, step: int, **values: float) -> None:
    """step 回目の値を 1 行足す。名前は自由に付けてよく、どれも画面に出る (日本語でもよい)。

    毎回ではなく、全体で数百行になる間隔で呼ぶ。run_dir が None なら何もしない。
    """
    if run_dir is None:
        return
    row = {"step": int(step), **{k: float(v) for k, v in values.items()}}
    with open(Path(run_dir) / CURVE, "a") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def read_curve(run_dir: Path) -> list[Row]:
    """書いた順の行。まだなければ空。

    最後の行は書いている途中のことがあるので、読めない行は飛ばす。同じ step の行は 1 つにまとめる。
    続きから再開して step が戻ったら、戻った分は後から書いたほうを残す。
    """
    path = Path(run_dir) / CURVE
    rows: list[Row] = []
    if not path.exists():
        return rows
    for line in path.read_text(errors="replace").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        while rows and rows[-1]["step"] > row["step"]:
            rows.pop()
        if rows and rows[-1]["step"] == row["step"]:
            rows[-1] |= row
        else:
            rows.append(row)
    return rows


def thin(rows: Sequence[Row], limit: int) -> list[Row]:
    """多すぎる行を、等しい間隔で limit 行以下に減らす。最後の行は必ず残す。"""
    every = -(-len(rows) // limit)
    return list(rows[::-1][:: max(1, every)][::-1])

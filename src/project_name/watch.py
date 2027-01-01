"""途中経過の画面に出す、この問題だけの画面と警告。**問題に合わせて、自由に書き換える。**

学習曲線・進み具合・マシンの状態・ログは、ここに何も書かなくても出る。ここに足すのは、それ以外に見たいもの。
関数を 1 つ書けば、画面か警告が 1 つ増える (HTML は触らない)。使える部品は lab/panels.py の関数。

    uv run scripts/panels.py runs/<run_id>      # 画面を作ってみる (失敗したら理由が出る)

施策だけで使うものは、施策の code/ に同じ形で書く。作った画面の中身は、見る側のマシンに送られる。
下の例は、確率 prob を出す二値分類 (jobs.py の example) のもの。
"""

from __future__ import annotations

from itertools import pairwise

import numpy as np

from project_name.eval.metrics import get_metric
from project_name.lab.panels import Block, Run, alert, bars, card, cards, panel, stat

N_BINS = 5
N_WORST = 24


@panel("成績", when="eval")
def scores(run: Run) -> Block | None:
    if not _is_binary(run):
        return None
    return stat(
        {name: get_metric(name).value(run.samples) for name in ("auc", "logloss", "accuracy")}
    )


@panel("確率の当たり方", when="eval")
def calibration(run: Run) -> Block | None:
    """確率の小さい順に同じ件数ずつ分け、予測の平均と、実際に 1 だった割合を並べる。"""
    if not _is_binary(run):
        return None
    y, prob = run.samples["y"], run.samples["prob"]  # どちらも (n,)
    bins = np.array_split(np.argsort(prob), min(N_BINS, len(prob)))
    return bars(
        x=[f"{prob[b].min():.0%} 〜 {prob[b].max():.0%}" for b in bins],
        y={
            "予測": [100 * prob[b].mean() for b in bins],
            "実際": [100 * y[b].mean() for b in bins],
        },
        unit="%",
    )


@panel("大きく外した例", when="eval")
def worst(run: Run) -> Block | None:
    if not _is_binary(run):
        return None
    s = run.samples
    gap = np.abs(s["y"] - s["prob"])  # (n,)
    return cards(
        [
            card(
                f"id {s['id'][i]}",
                {"正解": s["y"][i], "予測した確率": f"{s['prob'][i]:.1%}"},
                tag=f"正解が {s['y'][i]}",
            )
            for i in np.argsort(-gap)[:N_WORST]
        ]
    )


@alert("検証の loss が上がり続けている")
def overfit(run: Run) -> bool:
    recent = run.curve["val_loss"][-5:]
    return len(recent) == 5 and all(after > before for before, after in pairwise(recent))  # noqa: PLR2004 -- 最近の 5 回


def _is_binary(run: Run) -> bool:
    s = run.samples
    return {"y", "prob"} <= s.columns.keys() and s["prob"].ndim == 1

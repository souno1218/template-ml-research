"""施策の run の結果を experiments/Exxxx-*/results/ に写し、summary.md を作る。

(案, seed) ごとに、終わった run のうち最も新しいものを使う。モデルのファイルと、
大きな 1 件ごとの記録は写さない (publish.py で GitHub Releases に保管する)。
封印した分割を開けた run があれば、bench/holdout-log.md に書き足す。

  uv run scripts/collect.py E0001
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from project_name.eval.metrics import Metric, get_metric
from project_name.lab import gitstate
from project_name.lab.card import format_interval
from project_name.lab.curves import CURVE, read_curve, thin
from project_name.lab.data import DataError
from project_name.lab.proposals import exp_dir, find, planned_ruler
from project_name.lab.results import Result, load_results, plugin_dirs
from project_name.lab.ruler import load_ruler
from project_name.lab.runs import find_runs, latest_by_variant_seed
from project_name.lab.samples import FILES, find_samples
from project_name.lab.stats import metric_interval

COPY_FILES = ("meta.json", "config.toml", "metrics.json")
MAX_CURVE_ROWS = 400
MAX_SAMPLES_BYTES = 5_000_000  # これを超える 1 件ごとの記録は git に入れない

# 表で先に並べる metrics.json の項目 (あるものだけ、この順)。残りの数値は名前順に後ろへ並べる
KEY_METRICS: tuple[str, ...] = ()

HOLDOUT_LOG_HEAD = """# 封印した分割を開けた記録

`uv run scripts/collect.py` が書き足す (手で編集しない)。
開けた回数も、結果と一緒に報告する (docs/rules/evaluation.md)。

| 日時 | run | commit | 状態 | 分割 | 理由 |
|---|---|---|---|---|---|
"""


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("experiment", help="施策の ID (E0001 など)")
    ap.add_argument("--runs-dir", default="runs")
    args = ap.parse_args()

    root = gitstate.repo_root()
    runs_dir = root / args.runs_dir
    proposal = find(root, args.experiment)
    results = exp_dir(root, proposal) / "results"
    log_holdout(root, runs_dir, args.experiment)
    runs = latest_by_variant_seed(find_runs(runs_dir, args.experiment))
    if not runs:
        print(f"{args.experiment} の終わった run が {args.runs_dir}/ にない", file=sys.stderr)
        return 1

    for (variant, seed), r in sorted(runs.items()):
        dest = results / variant / f"s{seed}"
        dest.mkdir(parents=True, exist_ok=True)
        for name in COPY_FILES:
            if (r.dir / name).exists():
                shutil.copy2(r.dir / name, dest / name)
        copy_samples(r.dir, dest, args.experiment)
        copy_curve(r.dir, dest)
        print(f"写した: {variant} seed {seed} ← {r.run_id}")

    # 集計は results/ にあるもの全部から作る (別のマシンで写して push された結果も含める)
    rows = load_results(results, runs_dir, root)
    metrics = summary_metrics(root, planned_ruler(proposal), rows)
    try:
        text = summary(args.experiment, rows, metrics)
    except DataError as e:
        print(f"summary.md は書き直さない (前のものを残す): {e}", file=sys.stderr)
        return 1
    (results / "summary.md").write_text(text)
    print(f"書いた: {(results / 'summary.md').relative_to(root)}")
    return 0


def copy_samples(run_dir: Path, dest: Path, exp_id: str) -> None:
    """1 件ごとの記録を写す。前に写したものは、形式が違っても残さない。"""
    for name in FILES:
        (dest / name).unlink(missing_ok=True)
    src = find_samples(run_dir)
    if src is None:
        return
    if src.stat().st_size > MAX_SAMPLES_BYTES:
        print(
            f"  {src.name} は {src.stat().st_size:,} B あるので写さない。"
            f"uv run scripts/publish.py {exp_id} で保管する"
        )
        return
    shutil.copy2(src, dest / src.name)


def copy_curve(run_dir: Path, dest: Path) -> None:
    """学習曲線を、間引いて写す。"""
    rows = thin(read_curve(run_dir), MAX_CURVE_ROWS)
    if rows:
        text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
        (dest / CURVE).write_text(text)


def log_holdout(root: Path, runs_dir: Path, exp_id: str) -> None:
    """封印した分割を開けた run を、失敗したものも含めて記録する。"""
    path = root / "bench" / "holdout-log.md"
    text = path.read_text() if path.exists() else HOLDOUT_LOG_HEAD
    added = ""
    for r in find_runs(runs_dir, exp_id, finished_only=False):
        if not r.meta.get("holdout") or r.run_id in text:
            continue
        data = r.meta.get("data") or {}
        reason = str(r.meta["holdout"]).replace("|", "\\|").replace("\n", " ")
        added += (
            f"| {r.meta['started']} | {r.run_id} | {r.meta['commit'][:7]} | {r.meta['status']} | "
            f"{data.get('version')}/{data.get('split')} | {reason} |\n"
        )
    if added:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + added)
        print(f"書いた: {path.relative_to(root)} (封印した分割を開けた記録)")


def summary_metrics(root: Path, planned: dict | None, rows: list[Result]) -> list[Metric]:
    """表に区間つきで出す指標: 施策の物差しと、一緒に見る指標。"""
    ruler = load_ruler(root)
    names = [planned["metric"]] if planned else []
    names += [m for m in (ruler.watch if ruler else ()) if m not in names]
    return [get_metric(n, plugin_dirs(root, rows)) for n in names]


def summary(exp_id: str, rows: list[Result], metrics: list[Metric]) -> str:
    present = {k for r in rows for k, v in r.metrics.items() if isinstance(v, int | float)}
    keys = [k for k in KEY_METRICS if k in present] + sorted(present - set(KEY_METRICS))
    head = ["案", "seed", "run_id", "commit", "マシン", "評価データ"]
    head += [f"{m.name} (95% 区間)" for m in metrics] + keys
    lines = [
        f"# {exp_id} の結果の集計",
        "",
        "`uv run scripts/collect.py` が作る (手で編集しない)。",
        "",
        "| " + " | ".join(head) + " |",
        "|" + "---|" * len(head),
    ]
    for r in rows:
        data = r.meta.get("data") or {}
        cells = [
            r.variant,
            str(r.seed),
            r.meta["run_id"],
            r.meta["commit"][:7],
            r.meta.get("machine", ""),
            f"{data['version']}/{data['split']} ({data['sha256'][:8]})" if data else "—",
            *_metric_cells(r, metrics),
            *(_fmt(r.metrics.get(k)) for k in keys),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def _metric_cells(r: Result, metrics: list[Metric]) -> list[str]:
    samples = r.samples()
    if samples is None:
        return ["—"] * len(metrics)
    return [format_interval(metric_interval(m, {r.seed: samples})) for m in metrics]


def _fmt(v: object) -> str:
    if v is None:
        return "—"
    return f"{v:.4g}" if isinstance(v, float) else str(v)


if __name__ == "__main__":
    sys.exit(main())

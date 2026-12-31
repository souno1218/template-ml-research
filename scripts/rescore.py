"""過去の施策を別の指標で計算し直し、順位と判定がどう変わるかを表にする (再学習・再推論なし)。

物差し (bench/ruler.toml) を変える前に、人間に見せる。

  uv run scripts/rescore.py --metric auc --tolerance 0.002
  uv run scripts/rescore.py --metric mine --tolerance 0.01 --plugin experiments/E0009-x/code
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from project_name.eval.metrics import get_metric
from project_name.lab import gitstate
from project_name.lab.judge import Yardstick
from project_name.lab.proposals import baseline_variant, exp_dir, list_proposals, planned_ruler
from project_name.lab.rescore import Rescored, Subject, render, rescore
from project_name.lab.results import load_results, plugin_dirs, split_holdout


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("experiments", nargs="*", help="施策の ID (省略すると全部)")
    ap.add_argument("--metric", required=True, help="新しい指標")
    ap.add_argument("--tolerance", type=float, required=True, help="新しい、許す悪化の幅")
    ap.add_argument("--plugin", action="append", default=[], help="指標を書いたディレクトリ")
    ap.add_argument("--out", help="表を書くファイル")
    ap.add_argument("--runs-dir", default="runs")
    args = ap.parse_args()

    root = gitstate.repo_root()
    new = Yardstick(get_metric(args.metric, [root / p for p in args.plugin]), args.tolerance)
    total = Rescored()
    old_names = set()
    for p in list_proposals(root):
        planned = planned_ruler(p)
        if planned is None or (args.experiments and p.id not in args.experiments):
            continue
        # 封印した分割の結果は、物差しを選ぶのに使わない
        found = load_results(exp_dir(root, p) / "results", root / args.runs_dir, root)
        results, _ = split_holdout(found)
        if not results:
            continue
        old = Yardstick(
            get_metric(planned["metric"], plugin_dirs(root, results)), planned["tolerance"]
        )
        old_names.add(planned["metric"])
        subject = Subject(p.id, str(p.meta.get("state")), baseline_variant(p))
        one = rescore(subject, results, old, new)
        total.rows += one.rows
        total.skipped += one.skipped
    if not total.rows and not total.skipped:
        print("計算し直せる結果がない", file=sys.stderr)
        return 1
    old_name = old_names.pop() if len(old_names) == 1 else "施策ごとの指標"
    text = render(total, old_name, args.metric)
    print(text)
    if args.out:
        Path(args.out).write_text(text)
        print(f"書いた: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

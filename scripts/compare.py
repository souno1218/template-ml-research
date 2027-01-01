"""基準線と案を比べ、人間が採否を選ぶための 1 枚 (results/card.md) を作る。

同じ seed・同じサンプルどうしの差で比べる。物差しは Proposal に書いたもの (metric と tolerance)。

  uv run scripts/compare.py E0001
  uv run scripts/compare.py E0001 --plan           # この件数でどこまで見分けられるか
  uv run scripts/compare.py E0001 --metric auc     # 別の指標で見る (「探索」と書かれる)
  uv run scripts/compare.py E0001 --base a         # 別の案を基準にして見る (card-base-a.md)
"""

from __future__ import annotations

import argparse
import sys

from project_name.eval.metrics import get_metric
from project_name.lab import gitstate
from project_name.lab.card import compare, render_card, render_plan
from project_name.lab.judge import Yardstick
from project_name.lab.proposals import baseline_variant, exp_dir, find, planned_ruler
from project_name.lab.results import by_variant, load_results, plugin_dirs, split_holdout
from project_name.lab.ruler import load_ruler


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("experiment", help="施策の ID (E0001 など)")
    ap.add_argument("--base", help="基準線の案 (省略すると Proposal の baseline)")
    ap.add_argument("--variants", nargs="+", help="比べる案 (省略すると基準線以外の全部)")
    ap.add_argument("--metric", help="Proposal と違う指標で見る")
    ap.add_argument("--tolerance", type=float, help="Proposal と違う、許す悪化の幅で見る")
    ap.add_argument("--plan", action="store_true", help="見分けられる差と、要る件数だけを出す")
    ap.add_argument(
        "--open-holdout",
        action="store_true",
        help="封印した分割の結果で比べる (人間の了承を得て開けた run だけがある)",
    )
    ap.add_argument("--runs-dir", default="runs")
    args = ap.parse_args()

    root = gitstate.repo_root()
    proposal = find(root, args.experiment)
    results_dir = exp_dir(root, proposal) / "results"
    normal, sealed = split_holdout(load_results(results_dir, root / args.runs_dir, root))
    if sealed and not args.open_holdout:
        print(f"封印した分割の結果 {len(sealed)} 件は使わない (見るには --open-holdout)")
    results = sealed if args.open_holdout else normal
    runs = by_variant(results)
    base = args.base or baseline_variant(proposal)
    if base not in runs:
        print(f"基準線 {base} の結果がない (あるのは {sorted(runs)})", file=sys.stderr)
        return 1

    planned = planned_ruler(proposal) or {}
    metric = args.metric or planned.get("metric")
    # 指標を変えたら、前の指標の単位で決めた幅は使えない
    tolerance = args.tolerance
    if tolerance is None:
        tolerance = planned.get("tolerance", 0.0) if metric == planned.get("metric") else 0.0
    if metric is None:
        print("Proposal に metric がない。--metric で指定する", file=sys.stderr)
        return 1
    ruler = load_ruler(root)
    plugins = plugin_dirs(root, results)
    watch = tuple(get_metric(n, plugins) for n in (ruler.watch if ruler else ()) if n != metric)
    yardstick = Yardstick(get_metric(metric, plugins), tolerance, watch)

    comparisons, failed = [], []
    for variant in args.variants or sorted(runs.keys() - {base}):
        try:
            comparisons.append(compare(yardstick, variant, runs[base], runs[variant]))
        except (KeyError, ValueError) as e:  # DataError (評価データがない) も含む
            failed.append(f"{variant}: {e.args[0]}")
    for f in failed:
        print(f"比べられない: {f}", file=sys.stderr)
    if not comparisons:
        print("比べられる案がない", file=sys.stderr)
        return 1

    if args.plan:
        print(render_plan(comparisons))
        return 0
    card = render_card(args.experiment, str(proposal.meta.get("title", "")), base, comparisons)
    # 計算の前に決めた物差しの 1 枚を、別の見方で上書きしない
    suffix = "-holdout" if args.open_holdout else ""
    if args.metric or args.tolerance is not None:
        suffix += f"-{metric}-explore"
    if base != baseline_variant(proposal) and not args.open_holdout:  # 封印した分割では必ず指定する
        suffix += f"-base-{base}"
    if args.variants:
        suffix += "-selected"
    path = results_dir / f"card{suffix}.md"
    path.write_text(card)
    print(card)
    print(f"書いた: {path.relative_to(root)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

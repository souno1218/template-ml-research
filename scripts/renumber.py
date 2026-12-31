"""施策の番号を振り直す (別のブランチの施策と番号が重なったとき)。

ファイルの名前と中の番号を直す。計算を始めた施策は、run の記録に番号が残っているので振り直さない。
ブランチの名前は変えない (Proposal の branch が実際の名前を指していればよい)。

  git fetch origin && uv run scripts/renumber.py E0005-larger-lr
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

from project_name.lab import gitstate
from project_name.lab.proposals import STEM_RE, next_id, okf, render_indexes
from project_name.lab.runs import find_runs


def renumber_text(text: str, old: str, new: str) -> str:
    """old の番号を new に直す。branch の行は、実際のブランチの名前なのでそのまま。"""
    lines = text.split("\n")
    return "\n".join(x if x.startswith("branch:") else re.sub(rf"\b{old}\b", new, x) for x in lines)


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("stem", help="施策の名前 (E0005-larger-lr)")
    ap.add_argument("--runs-dir", default="runs")
    args = ap.parse_args()
    root = gitstate.repo_root()
    old_stem = args.stem
    m = STEM_RE.match(old_stem)
    if m is None or not (okf(root) / "proposals" / f"{old_stem}.md").exists():
        print(f"施策 {old_stem} がない (E0005-larger-lr の形で指定する)", file=sys.stderr)
        return 2
    old = m.group(1)
    has_results = (root / "experiments" / old_stem / "results").exists()
    if has_results or find_runs(root / args.runs_dir, old, finished_only=False):
        print(f"{old} は計算を始めているので振り直さない。相手の施策を振り直す", file=sys.stderr)
        return 1

    new = next_id(root)
    new_stem = new + old_stem[len(old) :]
    subs = ("proposals", "experiments", "decisions")
    moves = [(okf(root) / s / f"{old_stem}.md", okf(root) / s / f"{new_stem}.md") for s in subs]
    moves.append((root / "experiments" / old_stem, root / "experiments" / new_stem))
    for src, dst in moves:
        if src.exists():
            subprocess.run(["git", "add", "-A", str(src)], cwd=root, check=True)
            subprocess.run(["git", "mv", str(src), str(dst)], cwd=root, check=True)
    edited = [dst for _, dst in moves[:-1] if dst.exists()]
    edited += [p for p in _text_files(root / "experiments" / new_stem)]
    for path in edited:
        path.write_text(renumber_text(path.read_text(), old, new))
    for path, text in render_indexes(root).items():
        path.write_text(text)
    print(f"{old_stem} → {new_stem}")
    print(f"ほかの文書に {old_stem} が残っていれば直し、commit・push する:")
    subprocess.run(["git", "grep", "-l", old_stem], cwd=root, check=False)
    return 0


def _text_files(directory: Path) -> list[Path]:
    suffixes = (".toml", ".md", ".py")
    return [p for p in sorted(directory.rglob("*")) if p.suffix in suffixes]


if __name__ == "__main__":
    sys.exit(main())

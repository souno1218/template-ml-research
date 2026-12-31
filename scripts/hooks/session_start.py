"""SessionStart: 今どこにいるかを Claude に読ませる。

ブランチ、未コミットの変更、今の施策、進行中の施策 (全部のブランチから集める)、
前の棚卸しからの件数、.okf/status.md を表示する。
標準出力に書いたものが、セッションの最初の文脈に入る。
hooks のない道具では、手で動かす: python3 scripts/hooks/session_start.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from _common import current_proposal, frontmatter_value, git, read_input, repo_root

from project_name.lab.branches import active_proposals

MAX_STATUS_LINES = 120
REVIEW_EVERY = 5  # 計算をした施策が、この数だけ判定されたら棚卸しをする
NEXT_STEP = {
    "proposed": "人間の承認を待つ",
    "approved": "実装して計算を始める",
    "running": "計算が終わったら集計・比較・判定",
}


def show_active(root: Path) -> None:
    proposals = active_proposals(root)
    print()
    print("進行中の施策 (手元と origin の全部のブランチから):")
    print()
    if not proposals:
        print("- なし")
    for p in proposals:
        state = p.fields.get("state", "?")
        print(
            f"- {p.stem[:5]} {p.fields.get('title', '')} — {state} ({NEXT_STEP.get(state, '')})、"
            f"ブランチ {p.fields.get('branch', '?')}"
        )


def judged_since_review(root: Path) -> list[str]:
    """最後の棚卸し (.okf/decisions/review-*.md の reviewed_until) より後に判定された施策。"""
    okf = root / ".okf"
    reviewed = ""
    for path in okf.glob("decisions/review-*.md"):
        reviewed = max(reviewed, frontmatter_value(path.read_text(), "reviewed_until") or "")
    out = []
    for path in sorted(okf.glob("proposals/E*.md")):
        text = path.read_text()
        is_judged = frontmatter_value(text, "state") not in NEXT_STEP
        if is_judged and frontmatter_value(text, "kind") != "infra" and path.stem[:5] > reviewed:
            out.append(path.stem[:5])
    return out


def main() -> int:
    data = read_input()
    root = repo_root(data.get("cwd"))
    if root is None:
        return 0
    branch = git(root, "rev-parse", "--abbrev-ref", "HEAD")
    commit = git(root, "rev-parse", "--short", "HEAD")
    dirty = git(root, "status", "--porcelain")
    version_file = root / "docs" / "rules" / "VERSION"
    version = version_file.read_text().strip() if version_file.exists() else "?"

    print("# 今どこにいるか (SessionStart hook が自動で表示)")
    print()
    print(f"- ルール v{version}。作業の前に AGENTS.md に書かれた順に読む")
    print(
        f"- ブランチ {branch} / commit {commit} / 未コミットの変更: {'あり' if dirty else 'なし'}"
    )
    found = current_proposal(root)
    if found is not None:
        path, text = found
        fields = ("id", "title", "state", "kind", "tier")
        info = ", ".join(f"{k}: {frontmatter_value(text, k)}" for k in fields)
        print(f"- 今の施策: {info} ({path.relative_to(root)})")
    else:
        print("- 施策のブランチではない")
    pending = judged_since_review(root)
    if pending:
        due = "。棚卸しをする (docs/rules/lifecycle.md)" if len(pending) >= REVIEW_EVERY else ""
        print(f"- 前の棚卸しから判定した施策: {len(pending)} 件 ({', '.join(pending)}){due}")
    show_active(root)
    status = root / ".okf" / "status.md"
    if status.exists():
        body = re.sub(r"^---\n.*?\n---\n?", "", status.read_text(), count=1, flags=re.S)
        lines = body.strip().splitlines()
        print()
        print(".okf/status.md:")
        print()
        print("\n".join(lines[:MAX_STATUS_LINES]))
        if len(lines) > MAX_STATUS_LINES:
            print(f"(以下 {len(lines) - MAX_STATUS_LINES} 行は省略。ファイルを読む)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""PreToolUse (Edit / Write / MultiEdit / NotebookEdit)。

施策の中で変えてはいけないファイルの編集を止める。

- 使い始めた評価データ (bench/data/<版>/ で data.toml が commit 済み) は、いつでも変えない
  (説明の README.md は直してよい)。
- ルール (docs/rules/、CLAUDE.md、AGENTS.md) と hooks (.claude/、scripts/hooks/) は、
  kind: infra の施策でだけ変える。

施策のブランチ (Proposal の branch に書かれたもの) でないときは、評価データの凍結だけを守らせる。
新しい版の評価データ、指標、物差し (bench/ruler.toml) は止めない (人間の了承は文章のルールで守る)。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _common import block, current_proposal, frontmatter_value, git, read_input, repo_root

RULE_PATHS = ("docs/rules/", "CLAUDE.md", "AGENTS.md", ".claude/", "scripts/hooks/")


def main() -> int:
    data = read_input()
    tool_input = data.get("tool_input") or {}
    target = tool_input.get("file_path") or tool_input.get("notebook_path")
    root = repo_root(data.get("cwd"))
    if not target or root is None:
        return 0
    path = Path(target)
    if not path.is_absolute():
        path = Path(data.get("cwd") or ".") / path
    try:
        rel = path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return 0

    parts = rel.split("/")
    is_in_version = rel.startswith("bench/data/") and len(parts) > len(("bench", "data", "v1"))
    is_frozen = is_in_version and rel != f"bench/data/{parts[2]}/README.md"  # 説明は直してよい
    if is_frozen and git(root, "ls-files", f"bench/data/{parts[2]}/data.toml"):
        block(
            f"{rel} は使い始めた評価データ {parts[2]} のファイル。版は変更しない。"
            "データを足すときは次の版を作る (docs/rules/evaluation.md)"
        )

    found = current_proposal(root)
    if found is None:
        return 0  # 施策のブランチでない
    kind = frontmatter_value(found[1], "kind")
    if rel.startswith(RULE_PATHS) and kind != "infra":
        block(
            f"{rel}: ルールと hooks は kind: infra の施策でだけ変える (今の施策は kind: {kind})。"
            "別のブランチの PR で変える (docs/rules/lifecycle.md)"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())

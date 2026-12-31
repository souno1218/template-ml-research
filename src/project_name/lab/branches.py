"""ほかのブランチにある施策を調べる (番号の重なりと、進行中の施策の一覧)。

hooks からも使うので、標準ライブラリだけで書く。
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

ACTIVE_STATES = ("proposed", "approved", "running")
REFS = ("refs/heads", "refs/remotes/origin")
MAIN_REFS = ("refs/remotes/origin/main", "refs/heads/main")
FIELDS = "id|title|state|branch|generated"
LINE_RE = re.compile(
    rf"^(?P<ref>refs/[^:]+):\.okf/proposals/(?P<stem>E\d{{4}}-[^/]+)\.md:"
    rf"(?P<key>{FIELDS}):\s*(?P<value>.*)$"
)
WRITTEN_AT_RE = re.compile(r"\bat:\s*[\"']?([^\"'\s}]+)")


@dataclass(frozen=True)
class BranchProposal:
    """あるブランチにある施策。"""

    ref: str
    stem: str
    fields: dict[str, str]

    @property
    def number(self) -> int:
        return int(self.stem[1:5])

    @property
    def written_at(self) -> str:
        """提案を書いた日時 (ISO 8601)。なければ空。"""
        m = WRITTEN_AT_RE.search(self.fields.get("generated", ""))
        return m.group(1) if m else ""

    @property
    def is_home_branch(self) -> bool:
        """施策を進めているブランチ自身か。"""
        branch = self.fields.get("branch", "")
        return self.ref in (f"refs/heads/{branch}", f"refs/remotes/origin/{branch}")


def list_branch_proposals(root: Path) -> list[BranchProposal]:
    """手元と origin の全部のブランチにある施策。新しく commit されたブランチから順に返す。"""
    refs = _git(root, "for-each-ref", "--sort=-committerdate", "--format=%(refname)", *REFS)
    names = [r for r in refs if r != "refs/remotes/origin/HEAD"]
    if not names:
        return []
    lines = _git(root, "grep", "-E", f"^({FIELDS}):", *names, "--", ".okf/proposals/E[0-9]*.md")
    found: dict[tuple[str, str], dict[str, str]] = {}
    for line in lines:
        m = LINE_RE.match(line)
        if m:
            fields = found.setdefault((m["ref"], m["stem"]), {})
            fields.setdefault(m["key"], m["value"].strip().strip("\"'"))
    out = [BranchProposal(ref, stem, fields) for (ref, stem), fields in found.items()]
    return sorted(out, key=lambda p: names.index(p.ref))


def active_proposals(root: Path) -> list[BranchProposal]:
    """進行中の施策 (番号順)。main で判定が済んだものは除く。"""
    chosen: dict[str, BranchProposal] = {}
    for p in list_branch_proposals(root):
        prev = chosen.get(p.stem)
        if prev is None or (p.is_home_branch and not prev.is_home_branch):
            chosen[p.stem] = p
    judged = {
        p.stem
        for p in list_branch_proposals(root)
        if p.ref in MAIN_REFS and p.fields.get("state") not in ACTIVE_STATES
    }
    return sorted(
        (
            p
            for p in chosen.values()
            if p.fields.get("state") in ACTIVE_STATES and p.stem not in judged
        ),
        key=lambda p: p.stem,
    )


def id_conflicts(root: Path, stems: dict[str, str]) -> list[str]:
    """番号が別の施策と重なり、振り直すべき施策の説明。

    stems: {手元の施策の名前: 提案を書いた日時}。main にあるほうと、先に書いたほうを残す。
    """
    others = list_branch_proposals(root)
    on_main = {p.stem for p in others if p.ref in MAIN_REFS}
    out = []
    for stem, written_at in stems.items():
        for p in others:
            if p.stem[:5] != stem[:5] or p.stem == stem or stem in on_main:
                continue
            if p.stem in on_main or (p.written_at, p.stem) < (written_at, stem):
                out.append(
                    f"{stem} の番号は {p.stem} ({p.ref}) と重なっている。"
                    f"uv run scripts/renumber.py {stem} で振り直す"
                )
                break
    return out


def _git(root: Path, *args: str) -> list[str]:
    out = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=False)
    return out.stdout.splitlines() if out.returncode == 0 else []

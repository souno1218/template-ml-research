"""ほかのブランチにある施策: 次の番号、番号の重なり、進行中の一覧、振り直し。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from project_name.lab.branches import active_proposals, id_conflicts, list_branch_proposals
from project_name.lab.proposals import next_id

ROOT = Path(__file__).resolve().parents[1]


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True
    ).stdout


def commit(
    root: Path,
    stem: str,
    at: str = "2026-01-01T00:00:00Z",
    state: str = "running",
    branch: str | None = None,
) -> None:
    path = root / ".okf" / "proposals" / f"{stem}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    branch = branch or git(root, "branch", "--show-current").strip()
    path.write_text(
        f'---\nid: {stem[:5]}\ntitle: "題 {stem}"\nstate: {state}\nbranch: {branch}\n'
        f'generated: {{ by: "x", at: "{at}" }}\n---\n\nstate: 本文の行\n'
    )
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", stem)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "config", "user.email", "t@example.com")
    git(tmp_path, "config", "user.name", "t")
    (tmp_path / "docs" / "rules").mkdir(parents=True)
    (tmp_path / "docs" / "rules" / "VERSION").write_text("1\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "init")
    return tmp_path


def test_next_id_sees_every_branch_whatever_its_name(repo: Path) -> None:
    assert next_id(repo) == "E0001"
    git(repo, "switch", "-q", "-c", "claude/some-session")
    commit(repo, "E0007-a")
    git(repo, "switch", "-q", "main")
    assert next_id(repo) == "E0008"


def test_later_proposal_loses_the_number(repo: Path) -> None:
    git(repo, "switch", "-q", "-c", "first")
    commit(repo, "E0001-first", at="2026-01-01T00:00:00Z")
    git(repo, "switch", "-q", "-c", "second", "main")
    commit(repo, "E0001-second", at="2026-01-02T00:00:00Z")
    commit(repo, "E0002-other")  # 番号の違う施策が間にあっても見落とさない
    assert id_conflicts(repo, {"E0001-first": "2026-01-01T00:00:00Z"}) == []
    (message,) = id_conflicts(repo, {"E0001-second": "2026-01-02T00:00:00Z"})
    assert "renumber.py E0001-second" in message


def test_proposal_on_main_keeps_the_number(repo: Path) -> None:
    git(repo, "switch", "-q", "-c", "early")
    commit(repo, "E0001-early", at="2026-01-01T00:00:00Z")
    git(repo, "switch", "-q", "main")
    commit(repo, "E0001-merged", at="2026-01-05T00:00:00Z")
    assert id_conflicts(repo, {"E0001-merged": "2026-01-05T00:00:00Z"}) == []
    assert len(id_conflicts(repo, {"E0001-early": "2026-01-01T00:00:00Z"})) == 1


def test_active_proposals_use_state_of_their_own_branch(repo: Path) -> None:
    git(repo, "switch", "-q", "-c", "work")
    commit(repo, "E0001-a", state="proposed")
    git(repo, "branch", "copy")  # 古い状態のまま枝分かれしたブランチ
    commit(repo, "E0001-a", state="running")
    git(repo, "switch", "-q", "copy")
    commit(repo, "E0002-b", state="adopted")
    (found,) = active_proposals(repo)
    assert (found.stem, found.fields["state"]) == ("E0001-a", "running")
    assert found.fields["title"] == "題 E0001-a"

    git(repo, "switch", "-q", "main")
    # main で判定が済めば、消し忘れたブランチに古い状態が残っていても出さない
    commit(repo, "E0001-a", state="adopted", branch="work")
    assert active_proposals(repo) == []


def test_outside_git_there_are_no_proposals(tmp_path: Path) -> None:
    assert list_branch_proposals(tmp_path) == []


def test_renumber_moves_files_and_keeps_branch(repo: Path) -> None:
    git(repo, "switch", "-q", "-c", "exp/E0001-a")
    commit(repo, "E0001-a")
    configs = repo / "experiments" / "E0001-a" / "configs"
    configs.mkdir(parents=True)
    (configs / "a.toml").write_text('plugins = ["experiments/E0001-a/code"]\n')
    command = [sys.executable, str(ROOT / "scripts" / "renumber.py"), "E0001-a"]
    r = subprocess.run(command, cwd=repo, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    text = (repo / ".okf" / "proposals" / "E0002-a.md").read_text()
    assert "id: E0002" in text
    assert "branch: exp/E0001-a" in text
    assert not (repo / ".okf" / "proposals" / "E0001-a.md").exists()
    moved = repo / "experiments" / "E0002-a" / "configs" / "a.toml"
    assert "experiments/E0002-a/code" in moved.read_text()

    (repo / "experiments" / "E0002-a" / "results").mkdir()
    command[-1] = "E0002-a"
    r = subprocess.run(command, cwd=repo, capture_output=True, text=True, check=False)
    assert r.returncode == 1
    assert "振り直さない" in r.stderr

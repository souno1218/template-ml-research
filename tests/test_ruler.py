"""物差し (bench/ruler.toml) と、それを使う施策の作成。"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import tomli_w

from project_name.lab.proposals import list_proposals, read_doc
from project_name.lab.ruler import load_ruler

ROOT = Path(__file__).resolve().parents[1]
GOAL = {"text": "当てる", "metric": "auc", "data": "v1", "split": "final"}
NOW = {
    "name": "small",
    "metric": "logloss",
    "data": "v1",
    "split": "dev",
    "tolerance": 0.003,
    "watch": ["auc"],
    "why": "w",
    "gap": "g",
    "decision": "d.md",
}


def write_ruler(root: Path, **now: object) -> None:
    (root / "bench").mkdir(exist_ok=True)
    (root / "d.md").write_text("理由")
    spec = {"goal": GOAL, "now": {**NOW, **now}}
    (root / "bench" / "ruler.toml").write_text(tomli_w.dumps(spec))


def test_ruler_is_read(tmp_path: Path) -> None:
    write_ruler(tmp_path)
    ruler = load_ruler(tmp_path)
    assert ruler is not None
    assert (ruler.metric, ruler.tolerance, ruler.watch) == ("logloss", 0.003, ("auc",))
    assert (ruler.data, ruler.split) == ("v1", "dev")
    assert ruler.spec["goal"]["metric"] == "auc"


def test_undecided_ruler_is_none(tmp_path: Path) -> None:
    assert load_ruler(tmp_path) is None
    write_ruler(tmp_path, metric="", why="")
    assert load_ruler(tmp_path) is None


@pytest.mark.parametrize(
    ("now", "message"),
    [({"why": "", "gap": ""}, r"now\.why, now\.gap"), ({"decision": "x.md"}, "x.md")],
)
def test_half_written_ruler_is_rejected(tmp_path: Path, now: dict, message: str) -> None:
    write_ruler(tmp_path, **now)
    with pytest.raises(ValueError, match=message):
        load_ruler(tmp_path)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "t")
    shutil.copytree(ROOT / "experiments" / "_template", tmp_path / "experiments" / "_template")
    (tmp_path / "docs" / "rules").mkdir(parents=True)
    (tmp_path / "docs" / "rules" / "VERSION").write_text("5\n")
    git("add", ".")
    git("commit", "-q", "-m", "init")
    return tmp_path


def new_experiment(root: Path, *args: str) -> subprocess.CompletedProcess:
    command = [sys.executable, str(ROOT / "scripts" / "new_experiment.py")]
    command += ["--title", "t", "--slug", "x", "--by", "a/b", *args]
    return subprocess.run(command, cwd=root, capture_output=True, text=True, check=False)


def test_new_experiment_copies_ruler(repo: Path) -> None:
    r = new_experiment(repo, "--kind", "model", "--question", "Q1")
    assert r.returncode == 2
    assert "ruler.toml" in r.stderr
    write_ruler(repo)
    r = new_experiment(repo, "--kind", "model", "--question", "Q1", "--metric", "auc")
    assert r.returncode == 2  # 指標を変えたら、物差しの幅は使えない
    r = new_experiment(repo, "--kind", "model", "--question", "Q1")
    assert r.returncode == 0, r.stderr
    (p,) = list_proposals(repo)
    assert not p.errors
    assert (p.meta["metric"], p.meta["tolerance"], p.meta["data"]) == ("logloss", 0.003, "v1")
    assert p.meta["branch"] == "exp/E0001-x"


def test_new_experiment_can_stay_on_current_branch(repo: Path) -> None:
    args = ("--kind", "infra", "--no-branch")
    assert new_experiment(repo, *args).returncode == 2  # main では進めない
    subprocess.run(["git", "switch", "-q", "-c", "claude/session"], cwd=repo, check=True)
    r = new_experiment(repo, *args)
    assert r.returncode == 0, r.stderr
    meta = read_doc(repo / ".okf" / "proposals" / "E0001-x.md").meta
    assert (meta["branch"], meta["metric"], meta["tolerance"]) == ("claude/session", "-", "-")

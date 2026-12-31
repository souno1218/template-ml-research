"""GitHub に置けないデータの混入の検査。"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from data_repo import CLEAN, COLUMNS, make_data
from project_name.lab.leaks import find_leaks

RECORD = "experiments/E0001-a/results/base/s0/per_sample.jsonl"


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "t@example.com")
    git(root, "config", "user.name", "t")
    make_data(root, head=f'store = "shelf"\n{COLUMNS}', files_dir=tmp_path / "shelf")
    add(root, "bench/data/v1/README.md", "説明")
    git(root, "add", ".")
    return root


def add(root: Path, path: str, text: str) -> None:
    (root / path).parent.mkdir(parents=True, exist_ok=True)
    (root / path).write_text(text)
    git(root, "add", "-f", path)


def test_description_code_and_records_are_allowed(repo: Path) -> None:
    add(repo, RECORD, "{}")
    add(repo, "tests/fixtures/a.csv", "x\n")
    add(repo, "src/a.py", "x = 1\n")
    assert find_leaks(repo) == []


@pytest.mark.parametrize(
    ("path", "text", "expected"),
    [
        ("bench/data/v1/notes.txt", "x", "版 v1 のデータはリポジトリに入れない"),
        ("docs/memo.md", CLEAN["dev"], "評価データ v1 の dev と中身が同じ"),
        (RECORD, CLEAN["final"], "評価データ v1 の final と中身が同じ"),
        ("experiments/E0001-a/part.CSV", "x\n", "データの形式のファイル"),
    ],
)
def test_leak_is_found_before_and_after_commit(
    repo: Path, path: str, text: str, expected: str
) -> None:
    git(repo, "commit", "-q", "-m", "init")
    add(repo, path, text)
    (leak,) = find_leaks(repo)  # commit の前
    assert leak.startswith(path)
    assert expected in leak
    git(repo, "commit", "-q", "-m", "leak")
    git(repo, "rm", "-q", path)
    git(repo, "commit", "-q", "-m", "remove")
    assert find_leaks(repo) == [leak]  # 消しても、push していない履歴に残っている


def test_pushed_history_is_not_reported_again(repo: Path, tmp_path: Path) -> None:
    git(tmp_path, "init", "-q", "--bare", "remote.git")
    git(repo, "remote", "add", "origin", str(tmp_path / "remote.git"))
    add(repo, "a.csv", "x\n")
    git(repo, "commit", "-q", "-m", "leak")
    git(repo, "rm", "-q", "a.csv")
    git(repo, "commit", "-q", "-m", "remove")
    assert len(find_leaks(repo)) == 1
    git(repo, "push", "-q", "-u", "origin", "main")
    assert find_leaks(repo) == []


def test_nothing_is_checked_without_a_private_store(repo: Path) -> None:
    make_data(repo)
    git(repo, "add", "-f", ".")
    add(repo, "a.csv", "x\n")
    assert find_leaks(repo) == []


def test_versions_kept_in_the_repo_are_allowed(repo: Path) -> None:
    d = repo / "bench" / "data" / "v0"
    d.mkdir()
    (d / "data.toml").write_text('version = "v0"\n')
    add(repo, "bench/data/v0/dev.csv", "x\n")
    assert find_leaks(repo) == []

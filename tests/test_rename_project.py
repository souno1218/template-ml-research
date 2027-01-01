"""最初に 1 回だけ使う、名前の付け替え。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "rename_project.py"
FILES = {
    "README.md": "# プロジェクト名\n\nsrc/project_name/ を見る\n",
    "pyproject.toml": 'name = "project-name"\npackages = ["src/project_name"]\n',
    "src/project_name/a.py": "from project_name.b import project_names\n",
    "tools/quality/x.toml": "# src/project_name/\n",
}


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    for name, text in FILES.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    (tmp_path / "x.bin").write_bytes(b"\xff\xfeproject_name")
    for args in (["init", "-q"], ["add", "-A"]):
        subprocess.run(["git", *args], cwd=tmp_path, check=True)
    return tmp_path


def rename(repo: Path, name: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), name], cwd=repo, check=False, capture_output=True, text=True
    )


def test_every_mention_is_renamed_except_the_checking_tools(repo: Path) -> None:
    done = rename(repo, "my-project")
    assert done.returncode == 0, done.stderr
    assert "3 個のファイル" in done.stdout
    assert (repo / "README.md").read_text() == "# my-project\n\nsrc/my_project/ を見る\n"
    assert (repo / "pyproject.toml").read_text() == (
        'name = "my-project"\npackages = ["src/my_project"]\n'
    )
    # 名前を含むだけの別の語は変えない
    moved = (repo / "src" / "my_project" / "a.py").read_text()
    assert moved == "from my_project.b import project_names\n"
    assert (repo / "tools/quality/x.toml").read_text() == FILES["tools/quality/x.toml"]
    assert (repo / "x.bin").read_bytes() == b"\xff\xfeproject_name"


def test_second_rename_is_refused(repo: Path) -> None:
    assert rename(repo, "my-project").returncode == 0
    again = rename(repo, "other")
    assert again.returncode == 1
    assert "もう付け替えてある" in again.stderr


@pytest.mark.parametrize("name", ["My-Project", "my_project", "1st", "a--b", "../x"])
def test_bad_names_change_nothing(repo: Path, name: str) -> None:
    assert rename(repo, name).returncode == 2
    assert (repo / "src" / "project_name" / "a.py").exists()

"""ミューテーションテスト (tools/quality/mutation.py と mutmut) が、弱いテストを見つけるか。

一時ディレクトリに小さなプロジェクトを作り、比べる branch から足したコードについて回す。
mutmut の設定 ([tool.mutmut]) や mutation.py を壊すと、このテストが落ちる。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

CODE = '''\
def total_price(unit_price: int, count: int) -> int:
    """10 個以上なら 1 割引く。"""
    total = unit_price * count
    if count >= 10:
        return total * 9 // 10
    return total
'''
WEAK_TEST = """\
from qualitysample.pricing import total_price


def test_total_price() -> None:
    assert total_price(100, 3) == 300
"""
STRONG_TEST = (
    WEAK_TEST
    + """

def test_discount_starts_at_ten() -> None:
    assert total_price(100, 9) == 900
    assert total_price(100, 10) == 900
    assert total_price(7, 11) == 69
"""
)

pytestmark = pytest.mark.skipif(
    os.name == "nt", reason="mutmut は Windows で動かない -- WSL で回す"
)


def git(project: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=project, check=True, capture_output=True)


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def mutate_with(tmp_path: Path, test: str) -> subprocess.CompletedProcess[str]:
    """設定だけのプロジェクトを main として commit し、コードとテストを足して回す。"""
    project = tmp_path / "project"
    shutil.copytree(
        ROOT / "tools" / "quality",
        project / "tools" / "quality",
        ignore=shutil.ignore_patterns("tests", "__pycache__"),
    )
    shutil.copy(ROOT / "pyproject.toml", project / "pyproject.toml")
    write(project / "src" / "qualitysample" / "__init__.py", "")
    write(project / "tests" / "__init__.py", "")
    git(project, "init", "-q", "-b", "main")
    git(project, "add", "-A")
    git(project, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "init")
    git(project, "update-ref", "refs/remotes/origin/main", "HEAD")

    write(project / "src" / "qualitysample" / "pricing.py", CODE)
    write(project / "tests" / "test_pricing.py", test)
    return subprocess.run(
        [sys.executable, "tools/quality/mutation.py", "--tool", "mutmut"],
        cwd=project,
        capture_output=True,
        text=True,
        check=False,
    )


def test_weak_test_leaves_survivors(tmp_path: Path) -> None:
    result = mutate_with(tmp_path, WEAK_TEST)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "src/qualitysample/pricing.py:4 生き残った" in result.stdout


def test_strong_test_kills_mutants(tmp_path: Path) -> None:
    result = mutate_with(tmp_path, STRONG_TEST)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "100%" in result.stderr

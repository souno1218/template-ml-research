"""check.py を、一時的なリポジトリで動かして確かめる。"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from check import decode_text

QUALITY = Path(__file__).resolve().parents[1]

PASS = f'"{Path(sys.executable).as_posix()} -c pass"'
FAIL = f'"{Path(sys.executable).as_posix()} -c \\"raise SystemExit(1)\\""'


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    ).stdout


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """tools/quality を写した、commit が 1 つあるリポジトリ。"""
    shutil.copytree(
        QUALITY,
        tmp_path / "tools" / "quality",
        ignore=shutil.ignore_patterns("tests", "__pycache__"),
    )
    config = tmp_path / "tools" / "quality" / "config.toml"
    config.write_text(
        config.read_text(encoding="utf-8").replace('"origin/main"', '"main"'), encoding="utf-8"
    )
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "config", "user.name", "test")
    git(tmp_path, "config", "user.email", "test@example.com")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "init")
    return tmp_path


def run(repo: Path, script: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(repo / "tools" / "quality" / script), *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
        env={"CI": "1", "PATH": str(Path(sys.executable).parent) + ":/usr/bin:/bin"},
    )


def use_profiles(repo: Path, text: str) -> None:
    profiles = repo / "tools" / "quality" / "profiles"
    shutil.rmtree(profiles)
    profiles.mkdir()
    (profiles / "test.toml").write_text(text, encoding="utf-8")


def test_list_detects_language(repo: Path) -> None:
    assert "python/" not in run(repo, "check.py", "--list").stdout
    (repo / "pyproject.toml").write_text("", encoding="utf-8")
    listing = run(repo, "check.py", "--list").stdout
    assert "python/ruff-check" in listing
    assert "java/" not in listing


def test_stage_selects_checks_and_reports_failure(repo: Path) -> None:
    use_profiles(
        repo,
        f'name = "t"\n'
        f'[[checks]]\nname = "fast"\nstage = "commit"\nrun = [{PASS}]\n'
        f'[[checks]]\nname = "slow"\nstage = "push"\nrun = [{FAIL}]\n',
    )
    assert run(repo, "check.py", "--stage", "commit").returncode == 0
    result = run(repo, "check.py", "--stage", "push")
    assert result.returncode == 1
    assert "t/slow" in result.stderr
    assert run(repo, "check.py", "--only-stage", "commit").returncode == 0


def test_missing_tool_is_skipped_with_warning(repo: Path) -> None:
    use_profiles(
        repo,
        f'name = "t"\n[[checks]]\nname = "needs"\nrun = [{FAIL}]\nrequires = "no-such-tool"\n',
    )
    result = run(repo, "check.py")
    assert result.returncode == 0
    assert "飛ばした" in result.stderr


def test_decode_text_reads_utf8_and_shift_jis_lines() -> None:
    data = "UTF-8 の行\n".encode() + "Shift_JIS の行\r\n".encode("cp932") + b"bad \x81\n"
    assert decode_text(data) == "UTF-8 の行\nShift_JIS の行\nbad \ufffd\n"

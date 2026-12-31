"""研究の道具 (lab) のうち、git と実行環境を調べる部分。"""

from __future__ import annotations

from pathlib import Path

import pytest

from project_name.lab import gitstate, runs
from project_name.registry import has_torch


def test_repo_root_outside_git_raises(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="git rev-parse --show-toplevel が失敗"):
        gitstate.repo_root(tmp_path)


def test_environment_records_device_and_versions() -> None:
    env = runs.environment()
    assert env["device"]
    assert ("torch" in env["packages"]) == has_torch()
    assert env["python"].count(".") == 2

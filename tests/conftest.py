"""どのテストにも要る準備。"""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _no_monitor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """途中経過の画面を使っているマシンで、テストの計算を本物の画面へ送らない。"""
    monkeypatch.setenv("ML_RESEARCH_MONITOR", str(tmp_path / "no-monitor.toml"))

"""学習曲線の読み書きと、進み具合の速さ。"""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from project_name.lab import progress
from project_name.lab.curves import CURVE, log_metrics, read_curve, thin
from project_name.lab.progress import ProgressWriter, read_progress


def test_logged_values_come_back_in_order(tmp_path: Path) -> None:
    log_metrics(tmp_path, 10, loss=0.5)
    log_metrics(tmp_path, 20, loss=0.4, 正解率=0.9)
    assert read_curve(tmp_path) == [
        {"step": 10, "loss": 0.5},
        {"step": 20, "loss": 0.4, "正解率": 0.9},
    ]
    assert "正解率" in (tmp_path / CURVE).read_text()


def test_nan_is_kept(tmp_path: Path) -> None:
    log_metrics(tmp_path, 1, loss=float("nan"))
    assert math.isnan(read_curve(tmp_path)[0]["loss"])


def test_nothing_is_written_without_a_run_dir(tmp_path: Path) -> None:
    log_metrics(None, 1, loss=0.5)
    assert read_curve(tmp_path) == []


def test_half_written_line_is_skipped(tmp_path: Path) -> None:
    log_metrics(tmp_path, 1, loss=0.5)
    with open(tmp_path / CURVE, "a") as f:
        f.write('{"step": 2, "lo')
    assert read_curve(tmp_path) == [{"step": 1, "loss": 0.5}]


def test_resumed_run_replaces_the_steps_it_went_back_over(tmp_path: Path) -> None:
    for step, loss in ((10, 0.5), (20, 0.4), (30, 0.3), (20, 0.41), (30, 0.31)):
        log_metrics(tmp_path, step, loss=loss)
    assert [(r["step"], r["loss"]) for r in read_curve(tmp_path)] == [
        (10, 0.5),
        (20, 0.41),
        (30, 0.31),
    ]


@given(n=st.integers(0, 300), limit=st.integers(1, 50))
def test_thinning_keeps_the_last_row_and_the_order(n: int, limit: int) -> None:
    rows = [{"step": float(i)} for i in range(n)]
    kept = thin(rows, limit)
    assert len(kept) <= limit
    assert kept[-1:] == rows[-1:]
    assert kept == sorted(kept, key=lambda r: r["step"])
    if n <= limit:
        assert kept == rows


def test_values_logged_separately_at_one_step_become_one_row(tmp_path: Path) -> None:
    log_metrics(tmp_path, 10, loss=0.5)
    log_metrics(tmp_path, 10, val_loss=0.6)
    assert read_curve(tmp_path) == [{"step": 10, "loss": 0.5, "val_loss": 0.6}]


def test_progress_has_speed_and_time_left(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    now = [1000.0]
    monkeypatch.setattr(progress.time, "time", lambda: now[0])
    writer = ProgressWriter(tmp_path, interval=0)
    # 続きから再開した run は、再開した後の分だけで速さを測る
    writer.update(step=100, total=400, phase="train")
    assert "it_per_s" not in (read_progress(tmp_path) or {})
    now[0] += 50
    writer.update(step=200, total=400, phase="train")
    state = read_progress(tmp_path) or {}
    assert state["it_per_s"] == pytest.approx(2.0)
    assert state["eta_minutes"] == pytest.approx(200 / 2.0 / 60)
    # 段階が変わったら、測り直す
    now[0] += 10
    writer.update(step=0, total=30, phase="eval")
    now[0] += 10
    writer.update(step=10, total=30, phase="eval")
    assert (read_progress(tmp_path) or {})["it_per_s"] == pytest.approx(1.0)


def test_progress_without_total_has_no_speed(tmp_path: Path) -> None:
    writer = ProgressWriter(tmp_path, interval=0)
    writer.update(step=1, phase="train")
    writer.update(step=2, phase="train")
    assert "it_per_s" not in (read_progress(tmp_path) or {})

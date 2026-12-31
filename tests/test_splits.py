"""分割の検査。漏れをわざと入れると止まる。"""

from __future__ import annotations

from pathlib import Path

import pytest

from data_repo import CLEAN, COLUMNS, HEADER, make_data, table
from project_name.lab.data import DataError
from project_name.lab.splits import check_splits, data_for_run


def errors(root: Path, **kwargs) -> list[str]:
    return check_splits(make_data(root, **kwargs)).errors


def test_clean_splits_pass(tmp_path: Path) -> None:
    report = check_splits(make_data(tmp_path, extra={"dev": "n = 2\n"}))
    assert (report.errors, report.notes) == ([], [])


@pytest.mark.parametrize(
    ("dev", "expected"),
    [
        (table([3, 4], race=2, at="2026-02-01"), "train と dev に、同じ id が 1 個ある (例: 3)"),
        (table([4, 5], race=1, at="2026-02-01"), "train と dev に、同じ group が 1 個ある (例: 1)"),
        (table([4, 5], race=3, at="2026-02-01"), "dev と final に、同じ group が 1 個ある (例: 3)"),
        (table([4, 5], race=2, at="2026-01-01"), "(2026-01-01T00:00:00.000000 ≥ 2026-01-01"),
        (table([4, 5], race=2, at="2025-12-31"), "学習の train が、評価の dev より前で終わって"),
        (table([4, 4], race=2, at="2026-02-01"), "dev: id (key) が重複"),
        (HEADER + "4,,2026-02-01,1\n", "dev: group (race) に空の値"),
        (HEADER + "4,2,,1\n5,2,2026-02-01,1\n", "dev: time (at) に空の値"),
        (HEADER + "4,2,2026/2/1,1\n", "dev: time は、数字か ISO 8601"),
        ("key,race\n4,2\n", "dev: dev.csv に列 ['at'] がない"),
    ],
)
def test_leak_is_detected(tmp_path: Path, dev: str, expected: str) -> None:
    (error,) = errors(tmp_path, files={**CLEAN, "dev": dev})
    assert expected in error


def test_time_can_be_a_number(tmp_path: Path) -> None:
    files = {"train": table([1, 2], race=1, at="9"), "dev": table([3], race=2, at="10")}
    assert errors(tmp_path, files=files) == []
    files["dev"] = table([3], race=2, at="8")
    assert len(errors(tmp_path, files=files)) == 1


def test_walk_forward_splits_can_overlap_when_declared(tmp_path: Path) -> None:
    """dev を学習に足して次の期間で評価する。重なりは、書いたものだけを許す。"""
    files = {
        **CLEAN,
        "train2": table([1, 2, 3], race=1, at="2026-01-01") + "4,2,2026-02-01,1\n",
        "dev2": table([8], race=4, at="2026-02-15"),
    }
    extra = {"train2": 'role = "train"\nmay_overlap = ["train", "dev"]\n', "dev": ""}
    found = errors(tmp_path, files=files, extra=extra)
    assert len(found) == 1  # dev の学習が train2 も含むとみなされる
    extra["dev"] = 'train = ["train"]\n'
    assert errors(tmp_path, files=files, extra=extra) == []
    extra["train2"] = 'role = "train"\nmay_overlap = ["train"]\n'
    assert len(errors(tmp_path, files=files, extra=extra)) == 2  # dev と、id と group の両方


def test_group_can_be_shared_when_declared_but_id_cannot(tmp_path: Path) -> None:
    files = {**CLEAN, "dev": table([3, 4], race=1, at="2026-02-01")}
    (error,) = errors(tmp_path, files=files, extra={"dev": 'may_share_group = ["train"]\n'})
    assert "同じ id" in error


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"extra": {"dev": "n = 3\n"}}, "件数が 2 (data.toml の n は 3)"),
        ({"extra": {"dev": 'may_overlaps = ["train"]\n'}}, "知らない項目 ['may_overlaps']"),
        ({"extra": {"dev": 'may_overlap = ["trian"]\n'}}, "ない分割 ['trian']"),
        ({"extra": {"dev": 'role = "hold-out"\n'}}, "role は train か holdout"),
        ({"head": '[columns]\ngroup = "race"\n'}, "[columns] に ['id'] がない"),
        ({"head": f'private = ["odds"]\n{COLUMNS}'}, "[columns] に ['odds'] がない"),
        ({"head": 'private = ["y"]\n'}, "[columns] に ['id', 'y'] がない"),
    ],
)
def test_mistakes_in_data_toml_are_reported(tmp_path: Path, kwargs: dict, expected: str) -> None:
    (error,) = errors(tmp_path, **kwargs)
    assert expected in error


def test_missing_columns_table_is_noted_not_hidden(tmp_path: Path) -> None:
    make_data(tmp_path, head="")
    info = data_for_run("v1", "dev", tmp_path, is_open=False)
    assert "[columns] がない" in info["split_check"]


def test_data_for_run_records_version_and_checks(tmp_path: Path) -> None:
    data = make_data(tmp_path, head=f'private = ["y"]\n{COLUMNS}')
    assert data_for_run("v1", "dev", tmp_path, is_open=False) == {
        "version": "v1",
        "split": "dev",
        "sha256": data.fingerprint(),
        "split_check": "ok",
        "private": ["y"],
    }
    with pytest.raises(DataError, match="封印"):
        data_for_run("v1", "final", tmp_path, is_open=False)
    assert data_for_run("v1", "final", tmp_path, is_open=True)["split"] == "final"
    make_data(tmp_path, {**CLEAN, "dev": table([3], race=2, at="2026-02-01")})
    with pytest.raises(DataError, match="同じ id"):
        data_for_run("v1", "dev", tmp_path, is_open=False)

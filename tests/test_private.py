"""リポジトリの外に置くデータと、結果に残せない列。"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from data_repo import CLEAN, COLUMNS, make_data
from project_name.eval.metrics import get_metric
from project_name.lab.data import (
    STORES_ENV,
    DataError,
    DataMissingError,
    EvalData,
    HoldoutSealedError,
    load_data,
)
from project_name.lab.private import attach_private, drop_private
from project_name.lab.results import load_results
from project_name.lab.samples import Samples, find_samples, read_samples, write_samples
from project_name.lab.splits import check_splits, data_for_run

HEAD = 'store = "shelf"\nfetch = "scripts/get.py"\nprivate = ["y"]\n' + COLUMNS


@pytest.fixture
def shelf(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """このマシンでの置き場所 (リポジトリの外)。"""
    stores = tmp_path / "stores.toml"
    monkeypatch.setenv(STORES_ENV, str(stores))
    stores.write_text(f'shelf = "{tmp_path / "shelf"}"\n')
    return tmp_path / "shelf"


@pytest.fixture
def data(tmp_path: Path, shelf: Path) -> EvalData:
    return make_data(tmp_path / "repo", head=HEAD, files_dir=shelf)


def test_data_is_read_from_the_store(data: EvalData, shelf: Path) -> None:
    data.verify()
    assert data.path("dev") == shelf / "dev.csv"
    assert not (data.root / "dev.csv").exists()


def test_missing_split_tells_how_to_get_it(data: EvalData, shelf: Path) -> None:
    (shelf / "final.csv").unlink()
    data.verify()  # あるものだけ照合する
    assert data.missing() == ["final"]
    assert check_splits(data).notes == ["このマシンにない分割は調べていない: final"]
    assert "final" in data_for_run("v1", "dev", data.repo, is_open=False)["split_check"]
    with pytest.raises(DataMissingError, match=r"scripts/get\.py"):
        data_for_run("v1", "final", data.repo, is_open=True)


def test_unknown_store_tells_where_to_write(
    data: EvalData, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(STORES_ENV, str(tmp_path / "none.toml"))
    assert data.missing() == ["train", "dev", "final"]
    with pytest.raises(DataMissingError, match=r'none\.toml に shelf = "'):
        data.path("dev")


def test_changed_file_in_store_is_detected(data: EvalData, shelf: Path) -> None:
    (shelf / "dev.csv").write_text("key\n")
    with pytest.raises(DataError, match="変更されている"):
        data.verify()


@pytest.mark.parametrize("compact", [False, True])
def test_private_columns_are_dropped_and_restored(
    data: EvalData, tmp_path: Path, compact: bool
) -> None:
    """記録には残らず、指標を計算するときは、並び順が違っても正しい行から引ける。"""
    write_samples(tmp_path, {"id": [5, 4], "y": [0, 1], "prob": [0.2, 0.9]}, compact=compact)
    assert drop_private(tmp_path, data, "dev") == ["y"]
    path = find_samples(tmp_path)
    assert path is not None
    assert path.suffix == (".npz" if compact else ".jsonl")
    kept = read_samples(path)
    assert sorted(kept.columns) == ["id", "prob"]
    restored = attach_private(kept, data, "dev")
    assert restored["y"].tolist() == [0, 1]
    assert get_metric("accuracy").value(restored) == 1.0
    assert drop_private(tmp_path, data, "dev") == []


@pytest.mark.parametrize(
    ("columns", "message"),
    [
        ({"id": [4, 5], "y": [0, 1]}, "won と違う"),
        ({"id": [4, 99], "y": [1, 0]}, "1 個が、評価データにない"),
        ({"id": [4, 5], "y": [[1], [0]]}, "won と違う"),
    ],
)
def test_record_is_kept_when_it_cannot_be_restored(
    data: EvalData, tmp_path: Path, columns: dict, message: str
) -> None:
    path = write_samples(tmp_path, columns)
    before = path.read_text()
    with pytest.raises(DataError, match=message):
        drop_private(tmp_path, data, "dev")
    assert path.read_text() == before


def test_rows_are_found_in_unsorted_data(tmp_path: Path, shelf: Path) -> None:
    dev = "key,race,at,won\n9,2,2026-02-01,0.25\n4,2,2026-02-01,\n7,2,2026-02-01,1\n"
    data = make_data(tmp_path / "repo", {"dev": dev}, head=HEAD, files_dir=shelf)
    y = np.array([1, 0.25, np.nan], dtype=np.float32)  # ジョブが型を変えていても、値が同じならよい
    write_samples(tmp_path, {"id": [7, 9, 4], "y": y}, compact=True)
    assert drop_private(tmp_path, data, "dev") == ["y"]
    restored = attach_private(Samples({"id": np.array([7, 9, 4])}), data, "dev")
    np.testing.assert_array_equal(restored["y"], [1, 0.25, np.nan])


def test_no_record_means_nothing_to_drop(data: EvalData, tmp_path: Path) -> None:
    assert drop_private(tmp_path, data, "dev") == []


def test_ids_match_across_number_and_text(data: EvalData) -> None:
    samples = Samples({"id": np.array(["5", "4"])})
    assert attach_private(samples, data, "dev")["y"].tolist() == [0, 1]


def test_text_columns_can_be_private(tmp_path: Path, shelf: Path) -> None:
    head = 'store = "shelf"\nprivate = ["when"]\n[columns]\nid = "key"\nwhen = "at"\n'
    data = make_data(tmp_path / "repo", head=head, files_dir=shelf)
    write_samples(tmp_path, {"id": [4, 5], "when": ["2026-02-01"] * 2})
    assert drop_private(tmp_path, data, "dev") == ["when"]


def test_sealed_split_is_not_joined_without_permission(data: EvalData) -> None:
    with pytest.raises(HoldoutSealedError):
        attach_private(Samples({"id": np.array([6, 7])}), data, "final")


def add_result(root: Path, data: EvalData, split: str, ids: list[int], **meta) -> None:
    d = root / "results" / split / "s0"
    d.mkdir(parents=True)
    write_samples(d, {"id": ids, "prob": [0.9, 0.1]})
    (d / "metrics.json").write_text("{}")
    info = {"version": "v1", "split": split, "sha256": data.fingerprint(), "private": ["y"]}
    (d / "meta.json").write_text(json.dumps({"run_id": "x", "data": info, **meta}))


def test_results_join_private_columns(data: EvalData, tmp_path: Path) -> None:
    add_result(tmp_path, data, "dev", [4, 5])
    add_result(tmp_path, data, "final", [6, 7], holdout="最後の確認")
    results = load_results(tmp_path / "results", tmp_path / "runs", data.repo)
    for r in results:
        samples = r.samples()
        assert samples is not None
        assert samples["y"].tolist() == [1, 0]


def test_sealed_result_without_permission_is_not_joined(data: EvalData, tmp_path: Path) -> None:
    add_result(tmp_path, data, "final", [6, 7])
    (result,) = load_results(tmp_path / "results", tmp_path / "runs", data.repo)
    with pytest.raises(HoldoutSealedError):
        result.samples()


def test_splits_after_a_missing_one_are_still_checked(tmp_path: Path, shelf: Path) -> None:
    files = {**CLEAN, "final": CLEAN["dev"]}
    data = make_data(tmp_path / "repo", files, head=HEAD, files_dir=shelf)
    (shelf / "train.csv").unlink()
    report = check_splits(data)
    assert len(report.errors) == 2  # dev と final の、id と group
    assert "train" in report.notes[0]


def test_results_refuse_changed_data(data: EvalData, tmp_path: Path) -> None:
    add_result(tmp_path, data, "dev", [4, 5])
    with open(data.root / "data.toml", "a") as f:
        f.write("# 変えた\n")
    (result,) = load_results(tmp_path / "results", tmp_path / "runs", data.repo)
    with pytest.raises(DataError, match="計算したときの内容と違う"):
        result.samples()


def test_version_inside_the_repo_has_no_missing_split(tmp_path: Path) -> None:
    make_data(tmp_path)
    (tmp_path / "bench" / "data" / "v1" / "dev.csv").unlink()
    data = load_data("v1", tmp_path)
    assert data.missing() == []
    with pytest.raises(DataMissingError, match=r"v1/README\.md"):
        data.verify()

"""1 件ごとの記録の読み書きと並べ替え。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from project_name.lab.samples import Samples, find_samples, read_samples, write_samples


@pytest.mark.parametrize("compact", [False, True])
def test_write_and_read_round_trip(tmp_path: Path, compact: bool) -> None:
    columns = {"id": ["a", "b"], "y": [0, 1], "prob": [[0.9, 0.1], [0.25, 0.75]]}
    path = write_samples(tmp_path, columns, compact=compact)
    assert find_samples(tmp_path) == path
    s = read_samples(path)
    assert len(s) == 2
    assert s["id"].tolist() == ["a", "b"]
    np.testing.assert_array_equal(s["prob"], columns["prob"])
    assert s.group is None


def test_ragged_columns_are_kept_as_objects(tmp_path: Path) -> None:
    (tmp_path / "per_sample.jsonl").write_text(
        '{"id": 0, "steps": [1]}\n{"id": 1, "steps": [1, 2]}\n'
    )
    assert read_samples(tmp_path / "per_sample.jsonl")["steps"][1] == [1, 2]


@pytest.mark.parametrize(
    ("columns", "message"),
    [
        ({"y": np.zeros(2)}, "id の列がない"),
        ({"id": np.arange(2), "y": np.zeros(3)}, "揃っていない"),
        ({"id": np.zeros(2), "y": np.zeros(2)}, "重複"),
    ],
)
def test_broken_records_are_rejected(columns: dict[str, np.ndarray], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        Samples(columns)


@pytest.mark.parametrize(
    ("text", "message"), [("", "空"), ('{"id": 0}\n{"id": 1, "y": 2}\n', "揃っていない")]
)
def test_broken_files_are_rejected(tmp_path: Path, text: str, message: str) -> None:
    (tmp_path / "per_sample.jsonl").write_text(text)
    with pytest.raises(ValueError, match=message):
        read_samples(tmp_path / "per_sample.jsonl")


def test_missing_column_names_known_ones() -> None:
    with pytest.raises(KeyError, match="id"):
        Samples({"id": np.arange(2)})["prob"]


@given(st.permutations(range(6)), st.permutations(range(6)))
def test_aligned_to_follows_given_order(order: list[int], target: list[int]) -> None:
    ids = np.array(order)
    aligned = Samples({"id": ids, "y": ids * 10}).aligned_to(np.array(target))
    assert aligned["id"].tolist() == target
    assert aligned["y"].tolist() == [t * 10 for t in target]


@pytest.mark.parametrize("ids", [[0, 1], [0, 1, 3], [0, 1, 2, 3]])
def test_aligned_to_rejects_different_samples(ids: list[int]) -> None:
    with pytest.raises(ValueError, match="サンプルが違う"):
        Samples({"id": np.arange(3)}).aligned_to(np.array(ids))

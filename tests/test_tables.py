"""評価データのファイルから列を読む。"""

import json
from pathlib import Path

import numpy as np
import pytest

from project_name.lab.tables import read_columns


def test_formats_give_the_same_columns(tmp_path: Path) -> None:
    ids, x = [3, 1, 2], [0.5, -1.0, 2.25]
    np.savez(tmp_path / "a.npz", id=ids, x=x, unused=[0])
    (tmp_path / "a.csv").write_text("\ufeffid,x,unused\n3,0.5,a\n1,-1.0,b\n2,2.25,c\n")
    rows = [json.dumps({"id": i, "x": v, "unused": None}) for i, v in zip(ids, x, strict=True)]
    (tmp_path / "a.jsonl").write_text("\n".join(rows) + "\n\n")
    for suffix in ("npz", "csv", "jsonl"):
        table = read_columns(tmp_path / f"a.{suffix}", ["x", "id"])
        assert list(table) == ["x", "id"]
        assert table["id"].tolist() == ids
        assert table["x"].tolist() == x
        with pytest.raises(ValueError, match="z"):
            read_columns(tmp_path / f"a.{suffix}", ["id", "z"])


@pytest.mark.parametrize(
    ("cells", "expected"),
    [
        (["10", "-2"], [10, -2]),
        (["1", "2.5"], [1.0, 2.5]),
        (["007", "012"], ["007", "012"]),  # 数字に直すと、別の id と区別できなくなる
        (["1.5", "007"], ["1.5", "007"]),
        (["a", "1"], ["a", "1"]),
        (["", ""], ["", ""]),
        (["12345678901234567890", "1"], ["12345678901234567890", "1"]),
    ],
)
def test_csv_cells_are_converted_only_when_reversible(
    tmp_path: Path, cells: list[str], expected: list
) -> None:
    (tmp_path / "a.csv").write_text("id,k\n" + "".join(f"{c},0\n" for c in cells))
    assert read_columns(tmp_path / "a.csv", ["id"])["id"].tolist() == expected


def test_blank_cell_in_a_number_column_is_nan(tmp_path: Path) -> None:
    (tmp_path / "a.csv").write_text("x,k\n1,0\n,0\n0.5,0\n")
    x = read_columns(tmp_path / "a.csv", ["x"])["x"]
    np.testing.assert_array_equal(x, [1.0, np.nan, 0.5])


def test_unknown_format_names_the_way_to_add(tmp_path: Path) -> None:
    with pytest.raises(KeyError, match=r"reader/\.parquet"):
        read_columns(tmp_path / "a.parquet", ["id"])

"""評価データ (bench/data/<版>/) の照合と、封印した分割。"""

from pathlib import Path

import pytest

from project_name.lab.data import HoldoutSealedError, list_data, load_data, open_holdout, sha256


def _data(root: Path) -> Path:
    d = root / "bench" / "data" / "v1"
    d.mkdir(parents=True)
    text = 'version = "v1"\n'
    for name, role in (("dev", ""), ("final", 'role = "holdout"\n')):
        (d / f"{name}.csv").write_text(f"x,y\n1,{name}\n")
        digest = sha256(d / f"{name}.csv")
        text += f'[splits.{name}]\nfile = "{name}.csv"\nsha256 = "{digest}"\n{role}'
    (d / "data.toml").write_text(text)
    return d


def test_verify_and_fingerprint(tmp_path: Path) -> None:
    d = _data(tmp_path)
    data = load_data("v1", tmp_path)
    data.verify()
    assert data.path("dev") == d / "dev.csv"
    assert data.fingerprint() == sha256(d / "data.toml")


def test_changed_data_is_detected(tmp_path: Path) -> None:
    d = _data(tmp_path)
    (d / "dev.csv").write_text("x,y\n1,3\n")
    with pytest.raises(ValueError, match="変更されている"):
        load_data("v1", tmp_path).path("dev")


def test_version_must_match_directory(tmp_path: Path) -> None:
    d = _data(tmp_path)
    (d / "data.toml").write_text('version = "v2"\n')
    with pytest.raises(ValueError, match="version"):
        load_data("v1", tmp_path)


def test_holdout_is_readable_only_while_opened(tmp_path: Path) -> None:
    d = _data(tmp_path)
    data = load_data("v1", tmp_path)
    with pytest.raises(HoldoutSealedError, match="封印"):
        data.path("final")
    with open_holdout():
        assert data.path("final") == d / "final.csv"
    with pytest.raises(HoldoutSealedError):
        data.path("final")


def test_unknown_split_lists_known_ones(tmp_path: Path) -> None:
    _data(tmp_path)
    with pytest.raises(KeyError, match="dev"):
        load_data("v1", tmp_path).path("test")


def test_versions_are_listed_in_numeric_order(tmp_path: Path) -> None:
    assert list_data(tmp_path) == []
    for v in ("v10", "v2", "v1"):
        (tmp_path / "bench" / "data" / v).mkdir(parents=True)
        (tmp_path / "bench" / "data" / v / "data.toml").write_text("")
    (tmp_path / "bench" / "data" / "draft").mkdir()
    assert list_data(tmp_path) == ["v1", "v2", "v10"]

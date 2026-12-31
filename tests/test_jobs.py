"""例のジョブと、PyTorch のない環境で動くこと。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from project_name.eval.metrics import get_metric
from project_name.lab.config import load_config
from project_name.lab.samples import find_samples, read_samples
from project_name.registry import get, has_torch

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "configs" / "base"


def run_job(name: str, run_dir: Path, seed: int = 0):
    cfg = load_config(BASE / f"{name}.toml")
    run_dir.mkdir(exist_ok=True)
    get("job", cfg["run"]["job"])(cfg, run_dir, seed)
    path = find_samples(run_dir)
    assert path is not None
    return json.loads((run_dir / "metrics.json").read_text()), read_samples(path)


def test_table_example_learns_and_records(tmp_path: Path) -> None:
    metrics, samples = run_job("example", tmp_path)
    assert metrics["cost"]["params"] == 5
    assert len(samples) == 400
    assert samples.group is not None
    assert len(set(samples.group.tolist())) == 50
    assert get_metric("auc").value(samples) > 0.75


def test_table_example_depends_only_on_seed(tmp_path: Path) -> None:
    first, again, other = (run_job("example", tmp_path / n, s)[1] for n, s in _named_seeds())
    assert first["prob"].tolist() == again["prob"].tolist()
    assert first["prob"].tolist() != other["prob"].tolist()
    assert first["y"].tolist() == other["y"].tolist()  # データは seed で変わらない


def _named_seeds() -> list[tuple[str, int]]:
    return [("a", 0), ("b", 0), ("c", 1)]


@pytest.mark.skipif(not has_torch(), reason="PyTorch を入れていないプロジェクト")
def test_torch_example_learns_and_records(tmp_path: Path) -> None:
    metrics, samples = run_job("example_torch", tmp_path)
    assert metrics["cost"]["params"] == 5
    assert get_metric("squared_error").value(samples) < 0.02


NO_TORCH = """
import json, sys
from pathlib import Path

sys.modules["torch"] = None  # import torch が ImportError になる
import importlib.util
find = importlib.util.find_spec
importlib.util.find_spec = lambda name, *a: None if name == "torch" else find(name, *a)

from project_name.lab.config import load_config
from project_name.lab.runs import environment
from project_name.registry import get

cfg = load_config(Path(sys.argv[1]))
get("job", "example")(cfg, Path(sys.argv[2]), 0)
assert environment()["device"] == "cpu"
try:
    get("job", "example_torch")
except KeyError as e:
    print(e.args[0])
"""


def test_works_without_torch(tmp_path: Path) -> None:
    r = subprocess.run(
        [sys.executable, "-c", NO_TORCH, str(BASE / "example.toml"), str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ},
    )
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "metrics.json").exists()
    assert "PyTorch がない" in r.stdout


def test_table_example_and_comparison_do_not_load_torch() -> None:
    """PyTorch は読み込みが遅いので、使わないときは読み込まない。"""
    code = (
        "import sys; from project_name.registry import get; get('job', 'example');"
        "import project_name.lab.card, project_name.lab.rescore; assert 'torch' not in sys.modules"
    )
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr

"""property-based テスト (Hypothesis) が、具体的な値の例では見落とす誤りを見つけるか。

一時ディレクトリに小さなコードとテストを置き、このプロジェクトの環境の pytest で回す。
Hypothesis を開発用の依存から外すと、このテストが落ちる。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

# 割り切れないときに、合計が total にならない (端数を捨てている)
CODE = '''\
def split_evenly(total: int, count: int) -> list[int]:
    """total を count 個に、なるべく均等に分ける。"""
    return [total // count] * count
'''
EXAMPLE_TEST = """\
from sample import split_evenly


def test_split_evenly() -> None:
    assert split_evenly(9, 3) == [3, 3, 3]
"""
PROPERTY_TEST = (
    EXAMPLE_TEST
    + """
from hypothesis import given
from hypothesis import strategies as st


@given(st.integers(min_value=0, max_value=10_000), st.integers(min_value=1, max_value=100))
def test_split_evenly_keeps_total(total: int, count: int) -> None:
    assert sum(split_evenly(total, count)) == total
"""
)


def run_pytest(tmp_path: Path, test: str) -> subprocess.CompletedProcess[str]:
    (tmp_path / "sample.py").write_text(CODE, encoding="utf-8")
    (tmp_path / "test_sample.py").write_text(test, encoding="utf-8")
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", "addopts="],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )


def test_example_test_misses_the_bug(tmp_path: Path) -> None:
    result = run_pytest(tmp_path, EXAMPLE_TEST)
    assert result.returncode == 0, result.stdout + result.stderr


def test_property_test_finds_counterexample(tmp_path: Path) -> None:
    result = run_pytest(tmp_path, PROPERTY_TEST)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "FAILED test_sample.py::test_split_evenly_keeps_total" in result.stdout
    # Hypothesis は、見つけた反例を最も小さい形に縮めて出す
    assert "total=1," in result.stdout
    assert "count=2," in result.stdout

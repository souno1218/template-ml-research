"""重複の検出 (jscpd と .jscpd.json) が、コードの重複を見つけ、import の並びは数えないか。"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
JSCPD = ["npx", "--yes", "jscpd@5.4.3"]

pytestmark = pytest.mark.skipif(shutil.which("npx") is None, reason="jscpd は Node (npx) で動く")

# テストのクラスでよく並ぶ import。トークンの数は、重複とみなす下限 (minTokens) を超える
NAMES = ("List", "Map", "Set", "Optional", "HashMap", "ArrayList", "Objects", "Collections")
IMPORTS = "".join(f"import java.util.{name};\n" for name in NAMES)
METHOD = """
  static int total(List<Integer> values, Map<String, Integer> weights) {
    int sum = 0;
    for (int value : values) {
      if (value > 10) {
        sum += value * weights.getOrDefault("big", 2);
      } else {
        sum += value * weights.getOrDefault("small", 1);
      }
    }
    return sum;
  }
"""


def detect(tmp_path: Path, body: str) -> subprocess.CompletedProcess[str]:
    """同じ中身のクラスを 2 つ置いて jscpd を回す。"""
    shutil.copy(ROOT / ".jscpd.json", tmp_path / ".jscpd.json")
    for name in ("First", "Second"):
        source = f"package p;\n\n{IMPORTS}\nfinal class {name} {{\n{body}}}\n"
        (tmp_path / "src" / f"{name}.java").parent.mkdir(exist_ok=True)
        (tmp_path / "src" / f"{name}.java").write_text(source, encoding="utf-8")
    return subprocess.run(JSCPD, cwd=tmp_path, capture_output=True, text=True, check=False)


def test_duplicated_code_is_detected(tmp_path: Path) -> None:
    result = detect(tmp_path, METHOD)
    assert result.returncode == 1, result.stdout + result.stderr


def test_same_imports_are_not_counted(tmp_path: Path) -> None:
    result = detect(tmp_path, "")
    assert result.returncode == 0, result.stdout + result.stderr

"""tools/quality/mutation.py の、変えた行の取り出しと、変異の結果の読み方を確かめる。

mutmut・PIT を実際に回す確かめは、言語ごとのテストにある
(tests/quality/test_mutation_rules.py)。
PIT の読み方のテストは、template-base と同じものを残している。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import mutation
from mutation import Mutant

HALF_SCORE = 50.0
FULL_SCORE = 100.0

DIFF = """\
diff --git a/src/app/pricing.py b/src/app/pricing.py
--- a/src/app/pricing.py
+++ b/src/app/pricing.py
@@ -3,0 +4,2 @@ def total():
+    a = 1
+    b = 2
@@ -9 +11 @@ def tax():
-    return 0
+    return 1
@@ -20,3 +22,0 @@ def gone():
-    x
-    y
-    z
diff --git a/src/app/old.py b/src/app/old.py
--- a/src/app/old.py
+++ /dev/null
@@ -1 +0,0 @@
-x = 1
"""

PIT_REPORT = """\
<mutations partial="true">
<mutation detected='false' status='SURVIVED'><sourceFile>Pricing.java</sourceFile>
<mutatedClass>org.app.Pricing</mutatedClass><mutatedMethod>total</mutatedMethod>
<lineNumber>12</lineNumber><description>changed conditional boundary</description></mutation>
<mutation detected='true' status='KILLED'><sourceFile>Pricing.java</sourceFile>
<mutatedClass>org.app.Pricing$Inner</mutatedClass><mutatedMethod>total</mutatedMethod>
<lineNumber>13</lineNumber><description>negated conditional</description></mutation>
<mutation detected='false' status='NO_COVERAGE'><sourceFile>Pricing.java</sourceFile>
<mutatedClass>org.app.Pricing</mutatedClass><mutatedMethod>tax</mutatedMethod>
<lineNumber>30</lineNumber><description>replaced return value</description></mutation>
<mutation detected='false' status='NON_VIABLE'><sourceFile>Pricing.java</sourceFile>
<mutatedClass>org.app.Pricing</mutatedClass><mutatedMethod>total</mutatedMethod>
<lineNumber>12</lineNumber><description>x</description></mutation>
</mutations>
"""


def test_parse_diff_keeps_added_lines_of_existing_files() -> None:
    assert mutation.parse_diff(DIFF) == {"src/app/pricing.py": {4, 5, 11}}


def test_is_changed_treats_none_as_every_line() -> None:
    changed: mutation.ChangedLines = {"a.py": {3}, "b.py": None}
    assert mutation.is_changed(changed, "a.py", 3)
    assert not mutation.is_changed(changed, "a.py", 4)
    assert mutation.is_changed(changed, "b.py", 99)
    assert not mutation.is_changed(changed, "c.py", 1)


def test_java_class_from_path() -> None:
    assert mutation.java_class("src/main/java/org/app/Pricing.java") == "org.app.Pricing"


def test_pit_mutants_reads_changed_lines_only() -> None:
    changed: mutation.ChangedLines = {"src/main/java/org/app/Pricing.java": {12, 13}}
    mutants = mutation.pit_mutants(PIT_REPORT, changed)
    assert [(m.line, m.survived_as) for m in mutants] == [(12, "生き残った"), (13, None)]


def test_pit_mutants_counts_no_coverage_as_survivor() -> None:
    changed: mutation.ChangedLines = {"src/main/java/org/app/Pricing.java": None}
    survivors = [m.survived_as for m in mutation.pit_mutants(PIT_REPORT, changed)]
    assert survivors == ["生き残った", None, "テストが無い"]


def test_mutmut_mutants_reads_meta(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mutation, "ROOT", tmp_path)
    meta = tmp_path / "mutants" / "src" / "app" / "pricing.py.meta"
    meta.parent.mkdir(parents=True)
    keys = {"app.pricing.x_f__mutmut_1": 1, "app.pricing.x_f__mutmut_2": 0}
    keys |= {"app.pricing.x_f__mutmut_3": 33, "app.pricing.x_g__mutmut_1": 0}
    line_by_key = {"x_f__mutmut_1": 4, "x_f__mutmut_2": 5, "x_f__mutmut_3": 5, "x_g__mutmut_1": 20}
    line_by_key["x_f__mutmut_4"] = 4  # まだ回していない
    spans = {f"app.pricing.{key}": [line, 0, line, 9] for key, line in line_by_key.items()}
    meta.write_text(json.dumps({"exit_code_by_key": keys, "source_span_by_key": spans}))

    mutants = mutation.mutmut_mutants({"src/app/pricing.py": {4, 5}})
    by_name = {m.name.rsplit(".", 1)[1]: m.survived_as for m in mutants}
    assert by_name == {
        "x_f__mutmut_1": None,
        "x_f__mutmut_2": "生き残った",
        "x_f__mutmut_3": "テストが無い",
        "x_f__mutmut_4": "回していない",
    }


def test_score_ignores_mutants_not_run() -> None:
    mutants = [
        Mutant("a.py", 1, "m1", None),
        Mutant("a.py", 1, "m2", "生き残った"),
        Mutant("a.py", 1, "m3", "回していない"),
    ]
    assert mutation.score_percent(mutants) == HALF_SCORE
    assert mutation.score_percent([]) == FULL_SCORE


def test_report_fails_below_threshold(capsys: pytest.CaptureFixture[str]) -> None:
    mutants = [Mutant("a.py", 3, "m1", None), Mutant("a.py", 7, "m2", "生き残った")]
    assert not mutation.report(mutants, 80, mutation.mutmut_hint)
    out = capsys.readouterr()
    assert "a.py:7 生き残った: uv run mutmut show m2" in out.out
    assert "50%" in out.err
    assert mutation.report(mutants, 50, mutation.mutmut_hint)


def test_sources_keeps_existing_code_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mutation, "ROOT", tmp_path)
    (tmp_path / "src" / "app").mkdir(parents=True)
    (tmp_path / "src" / "app" / "a.py").write_text("x = 1\n")
    changed: mutation.ChangedLines = {
        "src/app/a.py": {1},
        "src/app/gone.py": {1},
        "tests/test_a.py": {1},
        "src/app/data.json": {1},
    }
    assert mutation.sources(changed, Path("src"), ".py") == {"src/app/a.py": {1}}

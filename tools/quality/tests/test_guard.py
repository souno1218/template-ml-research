"""tools/quality/guard.py が、検査を弱める変更を見つけることを確かめる。

抑制コメントの文字列は、このファイル自体が guard に引っかからないように分けて書く。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

GUARD = Path(__file__).resolve().parents[1] / "guard.py"
NOQA = "# no" + "qa"
SKIP = "@pytest.mark." + "skip"
NO_MUTATE = "# pragma: no " + "mutate"

PYPROJECT = """\
[tool.ruff.lint]
select = ["E", "F"]
ignore = ["E501"]

[tool.coverage.report]
fail_under = 90
"""


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    ).stdout


def commit(repo: Path, message: str) -> None:
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--no-verify", "-m", message)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "config", "user.name", "test")
    git(tmp_path, "config", "user.email", "test@example.com")
    (tmp_path / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text(
        "def test_one():\n    pass\n\n\ndef test_two():\n    pass\n", encoding="utf-8"
    )
    (tmp_path / ".pre-commit-config.yaml").write_text("repos: []\n", encoding="utf-8")
    commit(tmp_path, "init")
    return tmp_path


def check_staged(repo: Path, message: str = "変更") -> subprocess.CompletedProcess[str]:
    """変更を stage して、commit-msg フックと同じ形で guard を動かす。"""
    git(repo, "add", "-A")
    msg = repo / "MSG"
    msg.write_text(message, encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(GUARD), "--commit-msg", str(msg)],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )


def write(repo: Path, name: str, text: str) -> None:
    (repo / name).write_text(text, encoding="utf-8")


def test_clean_change_passes(repo: Path) -> None:
    write(repo, "a.py", "x = 1\n")
    assert check_staged(repo).returncode == 0


def test_suppression_without_reason_is_blocked(repo: Path) -> None:
    write(repo, "a.py", f"import os  {NOQA}: F401\n")
    result = check_staged(repo)
    assert result.returncode == 1
    assert "理由のない抑制" in result.stderr


def test_suppression_with_reason_passes(repo: Path) -> None:
    write(repo, "a.py", f"import os  {NOQA}: F401 -- 再エクスポートのため\n")
    assert check_staged(repo).returncode == 0


def test_no_mutate_pragma_without_reason_is_blocked(repo: Path) -> None:
    write(repo, "a.py", f"LIMIT = 10  {NO_MUTATE}\n")
    assert check_staged(repo).returncode == 1
    write(repo, "a.py", f"LIMIT = 10  {NO_MUTATE} -- 外部の仕様で決まった値\n")
    assert check_staged(repo).returncode == 0


def test_ack_does_not_allow_suppression_without_reason(repo: Path) -> None:
    write(repo, "a.py", f"import os  {NOQA}: F401\n")
    assert check_staged(repo, "変更\n\nQuality-Ack: 確認した").returncode == 1


def test_pytest_skip_with_reason_keyword_passes(repo: Path) -> None:
    write(repo, "tests/test_b.py", f'import pytest\n\n\n{SKIP}(reason="外部サービス")\n')
    assert check_staged(repo).returncode == 0


def test_multiline_skip_with_reason_passes(repo: Path) -> None:
    source = f'import pytest\n\npytestmark = {SKIP[1:]}if(\n    True, reason="外部サービス"\n)\n'
    write(repo, "tests/test_b.py", source)
    assert check_staged(repo).returncode == 0


def test_vendored_tool_is_not_checked_for_suppressions(repo: Path) -> None:
    (repo / "tools" / "okf").mkdir(parents=True)
    write(repo, "tools/okf/validate.py", f"import os  {NOQA}: F401 (外部の書き方)\n")
    assert check_staged(repo).returncode == 0


def test_modifying_vendored_tool_needs_ack(repo: Path) -> None:
    (repo / "tools" / "okf").mkdir(parents=True)
    write(repo, "tools/okf/validate.py", "x = 1\n")
    commit(repo, "okf")
    write(repo, "tools/okf/validate.py", "x = 2\n")
    assert check_staged(repo).returncode == 1


def test_java_suppression_without_reason_is_blocked(repo: Path) -> None:
    write(repo, "A.java", '@SuppressWarnings("unchecked")\nclass A {}\n')
    assert check_staged(repo).returncode == 1


def test_adding_ignored_rule_needs_ack(repo: Path) -> None:
    write(repo, "pyproject.toml", PYPROJECT.replace('["E501"]', '["E501", "F401"]'))
    result = check_staged(repo)
    assert result.returncode == 1
    assert "tool.ruff.lint.ignore" in result.stderr
    assert check_staged(repo, "変更\n\nQuality-Ack: 人間が確認した").returncode == 0


def test_adding_selected_rule_passes(repo: Path) -> None:
    write(repo, "pyproject.toml", PYPROJECT.replace('["E", "F"]', '["E", "F", "N"]'))
    assert check_staged(repo).returncode == 0


def test_new_per_file_ignore_needs_ack(repo: Path) -> None:
    extra = '\n[tool.ruff.lint.per-file-ignores]\n"src/*" = ["F401"]\n'
    write(repo, "pyproject.toml", PYPROJECT + extra)
    assert check_staged(repo).returncode == 1


def test_lowering_coverage_threshold_needs_ack(repo: Path) -> None:
    write(repo, "pyproject.toml", PYPROJECT.replace("= 90", "= 50"))
    assert check_staged(repo).returncode == 1


def test_raising_coverage_threshold_passes(repo: Path) -> None:
    write(repo, "pyproject.toml", PYPROJECT.replace("= 90", "= 95"))
    assert check_staged(repo).returncode == 0


def test_removing_test_function_needs_ack(repo: Path) -> None:
    write(repo, "tests/test_a.py", "def test_one():\n    pass\n")
    result = check_staged(repo)
    assert result.returncode == 1
    assert "テストを 1 個減らしている" in result.stderr


def test_deleting_test_file_needs_ack(repo: Path) -> None:
    (repo / "tests" / "test_a.py").unlink()
    assert check_staged(repo).returncode == 1


def test_modifying_protected_file_needs_ack(repo: Path) -> None:
    write(repo, ".pre-commit-config.yaml", "repos: []  # 変更\n")
    assert check_staged(repo).returncode == 1


def test_adding_protected_file_passes(repo: Path) -> None:
    write(repo, ".jscpd.json", "{}\n")
    assert check_staged(repo).returncode == 0


def test_renaming_protected_file_needs_ack(repo: Path) -> None:
    git(repo, "mv", ".pre-commit-config.yaml", "old-pre-commit-config.yaml")
    assert check_staged(repo).returncode == 1


def test_moving_test_file_out_of_tests_needs_ack(repo: Path) -> None:
    git(repo, "mv", "tests/test_a.py", "test_a.py")
    assert check_staged(repo).returncode == 1


def check_staged_in(repo: Path, root: str) -> subprocess.CompletedProcess[str]:
    """プロジェクトの根が git の根より下にあるとき (テンプレートの template/) の guard。"""
    git(repo, "add", "-A")
    msg = repo / "MSG"
    msg.write_text("変更", encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(GUARD), "--root", root, "--commit-msg", str(msg)],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )


def test_root_option_checks_paths_under_root(repo: Path) -> None:
    (repo / "template" / "tools" / "quality").mkdir(parents=True)
    write(repo, "template/tools/quality/config.toml", "# 設定\n")
    commit(repo, "template")
    write(repo, "template/tools/quality/config.toml", "# 設定を弱める\n")
    result = check_staged_in(repo, "template")
    assert result.returncode == 1
    assert "tools/quality/config.toml" in result.stderr


def test_root_option_ignores_paths_outside_root(repo: Path) -> None:
    (repo / "template").mkdir()
    write(repo, "template/a.py", "x = 1\n")
    write(repo, ".pre-commit-config.yaml", "repos: []  # 変更\n")
    assert check_staged_in(repo, "template").returncode == 0


# テンプレートの中のファイル。答えで書き換わるものは、名前が .jinja で終わる
JAVA_TEST_DIR = "template/src/test/java/{{ java_package.replace('.', _copier_conf.sep) }}"


def commit_template_file(repo: Path, name: str, text: str) -> None:
    (repo / name).parent.mkdir(parents=True, exist_ok=True)
    write(repo, name, text)
    commit(repo, "template")


def test_template_architecture_test_needs_ack(repo: Path) -> None:
    path = f"{JAVA_TEST_DIR}/ArchitectureTest.java.jinja"
    commit_template_file(repo, path, "package {{ java_package }};\n// 規則\n")
    write(repo, path, "package {{ java_package }};\n// 規則を弱める\n")
    result = check_staged_in(repo, "template")
    assert result.returncode == 1
    assert "ArchitectureTest.java.jinja: 検査の設定やツールを変えている" in result.stderr


def test_template_pyproject_weakening_needs_ack(repo: Path) -> None:
    path = "template/pyproject.toml.jinja"
    commit_template_file(repo, path, 'name = "{{ project_name }}"\n' + PYPROJECT)
    write(repo, path, 'name = "{{ project_name }}"\n' + PYPROJECT.replace("90", "50"))
    result = check_staged_in(repo, "template")
    assert result.returncode == 1
    assert "tool.coverage.report.fail_under を変えている" in result.stderr


def test_unreadable_pyproject_needs_ack(repo: Path) -> None:
    path = "template/pyproject.toml.jinja"
    commit_template_file(repo, path, PYPROJECT)
    write(repo, path, "{%- if language == 'python' %}\n" + PYPROJECT + "{%- endif %}\n")
    result = check_staged_in(repo, "template")
    assert result.returncode == 1
    assert "TOML として読めない" in result.stderr


def test_template_java_suppression_without_reason_is_blocked(repo: Path) -> None:
    path = f"{JAVA_TEST_DIR}/AppTest.java.jinja"
    commit_template_file(repo, path, "class AppTest {}\n")
    write(repo, path, '@SuppressWarnings("all")\nclass AppTest {}\n')
    result = check_staged_in(repo, "template")
    assert result.returncode == 1
    assert "理由のない抑制" in result.stderr


def test_template_removing_test_needs_ack(repo: Path) -> None:
    path = f"{JAVA_TEST_DIR}/AppTest.java.jinja"
    commit_template_file(repo, path, "class AppTest {\n  @Test\n  void a() {}\n}\n")
    write(repo, path, "class AppTest {\n}\n")
    result = check_staged_in(repo, "template")
    assert result.returncode == 1
    assert "テストを 1 個減らしている" in result.stderr


IMPORTLINTER = """
[tool.importlinter]
root_package = "pkg"

[[tool.importlinter.contracts]]
name = "循環しない"
type = "acyclic_siblings"
ancestors = ["pkg"]
"""

EXTRA_CONTRACT = """
[[tool.importlinter.contracts]]
name = "domain は adapters に依存しない"
type = "forbidden"
source_modules = ["pkg.**.domain"]
forbidden_modules = ["pkg.**.adapters"]
"""


def test_adding_import_contract_passes(repo: Path) -> None:
    write(repo, "pyproject.toml", PYPROJECT + IMPORTLINTER)
    commit(repo, "importlinter")
    write(repo, "pyproject.toml", PYPROJECT + IMPORTLINTER + EXTRA_CONTRACT)
    assert check_staged(repo).returncode == 0


def test_removing_import_contract_needs_ack(repo: Path) -> None:
    write(repo, "pyproject.toml", PYPROJECT + IMPORTLINTER + EXTRA_CONTRACT)
    commit(repo, "importlinter")
    write(repo, "pyproject.toml", PYPROJECT + IMPORTLINTER)
    assert check_staged(repo).returncode == 1


def test_loosening_import_contract_needs_ack(repo: Path) -> None:
    write(repo, "pyproject.toml", PYPROJECT + IMPORTLINTER)
    commit(repo, "importlinter")
    loosened = IMPORTLINTER + 'ignore_imports = ["pkg.a -> pkg.b"]\n'
    write(repo, "pyproject.toml", PYPROJECT + loosened)
    assert check_staged(repo).returncode == 1


MUTMUT = """
[tool.mutmut]
source_paths = ["src/"]
"""


def test_excluding_code_from_mutation_needs_ack(repo: Path) -> None:
    write(repo, "pyproject.toml", PYPROJECT + MUTMUT)
    commit(repo, "mutmut")
    write(repo, "pyproject.toml", PYPROJECT + MUTMUT + 'do_not_mutate = ["src/app/*"]\n')
    assert check_staged(repo).returncode == 1


def test_modifying_architecture_test_needs_ack(repo: Path) -> None:
    path = "src/test/java/com/example/ArchitectureTest.java"
    (repo / path).parent.mkdir(parents=True)
    rule = "  @ArchTest\n  static final ArchRule A = r();\n"
    write(repo, path, "class ArchitectureTest {\n" + rule + "}\n")
    commit(repo, "arch")
    write(repo, path, "class ArchitectureTest {\n}\n")
    result = check_staged(repo)
    assert result.returncode == 1
    assert "テストを 1 個減らしている" in result.stderr


def test_removing_quality_plugin_from_gradle_needs_ack(repo: Path) -> None:
    write(repo, "build.gradle.kts", 'plugins {\n    id("quality-conventions")\n}\n')
    commit(repo, "gradle")
    write(repo, "build.gradle.kts", "plugins {\n}\n")
    result = check_staged(repo)
    assert result.returncode == 1
    assert "quality-conventions" in result.stderr


def test_modifying_gradle_quality_conventions_needs_ack(repo: Path) -> None:
    (repo / "buildSrc").mkdir()
    write(repo, "buildSrc/quality.gradle.kts", "// 検査\n")
    commit(repo, "buildSrc")
    write(repo, "buildSrc/quality.gradle.kts", "// 検査を弱める\n")
    assert check_staged(repo).returncode == 1


def run_range(repo: Path, spec: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(GUARD), "--range", spec],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("object_format", ["sha1", "sha256"])
def test_range_includes_root_commit(tmp_path: Path, object_format: str) -> None:
    git(tmp_path, "init", "-q", f"--object-format={object_format}", "-b", "main")
    git(tmp_path, "config", "user.name", "test")
    git(tmp_path, "config", "user.email", "test@example.com")
    write(tmp_path, "a.py", f"import os  {NOQA}: F401\n")
    commit(tmp_path, "最初の commit")
    result = run_range(tmp_path, "HEAD")
    assert result.returncode == 1
    assert "理由のない抑制" in result.stderr


def test_range_checks_each_commit_with_its_message(repo: Path) -> None:
    git(repo, "switch", "-q", "-c", "work")
    write(repo, "a.py", "x = 1\n")
    commit(repo, "よい変更")
    write(repo, "pyproject.toml", PYPROJECT.replace("= 90", "= 50"))
    commit(repo, "基準を下げる")
    assert run_range(repo, "main..work").returncode == 1

    git(
        repo,
        "commit",
        "-q",
        "--amend",
        "--no-verify",
        "-m",
        "基準を下げる\n\nQuality-Ack: 確認済み",
    )
    assert run_range(repo, "main..work").returncode == 0


def write_bytes(repo: Path, name: str, data: bytes) -> None:
    (repo / name).write_bytes(data)


def test_shift_jis_suppression_without_reason_is_blocked(repo: Path) -> None:
    # Windows で書いた Shift_JIS (cp932) のソース。UTF-8 として読むと落ちていた
    write_bytes(repo, "a.py", f"import os  {NOQA}: F401  # 古い書き方\n".encode("cp932"))
    result = check_staged(repo)
    assert result.returncode == 1
    assert "理由のない抑制" in result.stderr
    assert "古い書き方" in result.stderr
    assert "Traceback" not in result.stderr


def test_shift_jis_suppression_with_reason_passes(repo: Path) -> None:
    write_bytes(repo, "a.py", f"import os  {NOQA}: F401 -- 再エクスポートのため\n".encode("cp932"))
    result = check_staged(repo)
    assert result.returncode == 0, result.stderr


def test_undecodable_bytes_do_not_stop_the_check(repo: Path) -> None:
    # UTF-8 でも cp932 でも読めないバイトは置き換えて読み、抑制の検査は続ける
    write_bytes(repo, "a.py", b"x = 1  # \x81\n" + f"import os  {NOQA}: F401\n".encode())
    result = check_staged(repo)
    assert result.returncode == 1
    assert "理由のない抑制" in result.stderr
    assert "Traceback" not in result.stderr


def test_shift_jis_commit_message_ack_is_read(repo: Path) -> None:
    write(repo, ".pre-commit-config.yaml", "repos: []  # 変えた\n")
    git(repo, "add", "-A")
    msg = repo / "MSG"
    msg.write_bytes("フックの設定を変える\n\nQuality-Ack: 人間が確認した\n".encode("cp932"))
    result = subprocess.run(
        [sys.executable, str(GUARD), "--commit-msg", str(msg)],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_range_reads_shift_jis_commits(repo: Path) -> None:
    git(repo, "switch", "-q", "-c", "work")
    write_bytes(repo, "a.py", f"import os  {NOQA}: F401  # 古い書き方\n".encode("cp932"))
    commit(repo, "Shift_JIS のファイルを足す")
    result = run_range(repo, "main..work")
    assert result.returncode == 1
    assert "理由のない抑制" in result.stderr
    assert "Traceback" not in result.stderr

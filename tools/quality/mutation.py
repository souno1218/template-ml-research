"""変更した行のミューテーションテスト。

コードをわざと少し変えた「変異」を作り、テストがそれを見つける (失敗する) かを確かめる。
見つからずに生き残った変異は、テストが振る舞いを確かめていない箇所を指す。
比べる branch (tools/quality/config.toml の compare_branch) から変えた行の変異だけを数え、
見つけた割合が mutation_score_fail_under を下回ると失敗する。

    Python: mutmut (pyproject.toml の [tool.mutmut])
    Java:   PIT (buildSrc の quality-conventions)

遅いので、手で回す (check.py の deep の段)。
    uv run --no-project python tools/quality/check.py --only-stage deep
    uv run python tools/quality/mutation.py --tool mutmut        # Python で直接回す
    uv run --no-project python tools/quality/mutation.py --tool pit   # Java で直接回す
    ... --all                                                    # 変えた行でなく、すべてのコード
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tomllib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

from check import QUALITY_DIR, ROOT, command_args

PYTHON_SOURCE = Path("src")
JAVA_SOURCE = Path("src/main/java")
MUTMUT_DIR = Path("mutants")
PIT_REPORT = Path("build/reports/pitest/mutations.xml")

# mutmut の終了コード (mutmut/stats.py の status_by_exit_code)。これ以外は「見つけた」とする
MUTMUT_SURVIVED = {0: "生き残った", 5: "テストが無い", 33: "テストが無い"}
MUTMUT_NOT_RUN = {None, 2, 34}
# PIT の status。NON_VIABLE (コンパイルできない変異) などは数えない
PIT_SURVIVED = {"SURVIVED": "生き残った", "NO_COVERAGE": "テストが無い"}
PIT_DETECTED = {"KILLED", "TIMED_OUT", "MEMORY_ERROR", "RUN_ERROR"}

# 変えた行: ファイルのパス -> 行番号の集合 (None はファイルのすべての行)
ChangedLines = dict[str, set[int] | None]


@dataclass(frozen=True)
class Mutant:
    """1 つの変異と、テストがそれを見つけたか。"""

    path: str
    line: int
    name: str
    survived_as: str | None  # 生き残った理由。見つけたなら None


def load_config() -> dict[str, object]:
    return tomllib.loads((QUALITY_DIR / "config.toml").read_text(encoding="utf-8"))


def git(*args: str) -> str:
    result = subprocess.run(
        ["git", "-c", "core.quotePath=false", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    return result.stdout if result.returncode == 0 else ""


def parse_diff(diff: str) -> ChangedLines:
    """`git diff -U0` の出力から、変えた後のファイルの、足した・変えた行を取り出す。"""
    changed: dict[str, set[int]] = {}
    path = None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = None if line == "+++ /dev/null" else line.removeprefix("+++ b/")
        elif line.startswith("@@") and path is not None:
            start, _, count = line.split()[2].removeprefix("+").partition(",")
            lines = range(int(start), int(start) + int(count or "1"))
            changed.setdefault(path, set()).update(lines)
    return {path: lines for path, lines in changed.items() if lines}


def changed_lines(branch: str) -> ChangedLines | None:
    """比べる branch から変えた行。branch が無ければ None。"""
    base = git("merge-base", branch, "HEAD").strip()
    if not base:
        return None
    changed = parse_diff(git("diff", "-U0", "--no-renames", base))
    for path in git("ls-files", "--others", "--exclude-standard").splitlines():
        changed[path] = None
    return changed


def all_lines(source: Path, suffix: str) -> ChangedLines:
    return {p.relative_to(ROOT).as_posix(): None for p in (ROOT / source).rglob(f"*{suffix}")}


def sources(changed: ChangedLines, source: Path, suffix: str) -> ChangedLines:
    """変えた行のうち、変異させる対象 (本体のコード) のファイルだけ。"""
    prefix = source.as_posix() + "/"
    return {
        path: lines
        for path, lines in changed.items()
        if path.startswith(prefix) and path.endswith(suffix) and (ROOT / path).is_file()
    }


def is_changed(changed: ChangedLines, path: str, line: int) -> bool:
    if path not in changed:
        return False
    lines = changed[path]
    return lines is None or line in lines


# --- Python (mutmut) ---


def mutmut(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "mutmut", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def mutmut_mutants(changed: ChangedLines) -> list[Mutant]:
    """mutants/ の .meta から、変えた行の変異を読む (まだ回していない変異も含む)。"""
    found = []
    for path in changed:
        meta_path = ROOT / MUTMUT_DIR / f"{path}.meta"
        if not meta_path.is_file():
            continue
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        for name, span in meta.get("source_span_by_key", {}).items():
            if not is_changed(changed, path, span[0]):
                continue
            code = meta["exit_code_by_key"].get(name)
            if code in MUTMUT_NOT_RUN:
                found.append(Mutant(path, span[0], name, "回していない"))
            else:
                found.append(Mutant(path, span[0], name, MUTMUT_SURVIVED.get(code)))
    return found


def run_mutmut(changed: ChangedLines) -> list[Mutant] | None:
    if os.name == "nt":
        print("[mutation] mutmut は Windows では動かないので飛ばす。WSL で回す", file=sys.stderr)
        return []
    # 1 回目は、何にも合わない名前で回して、変異を作るだけにする (変異の名前と行が .meta に出る)
    mutmut("run", "__generate_only__")
    names = [mutant.name for mutant in mutmut_mutants(changed)]
    if names:
        result = mutmut("run", *names)
        if result.returncode != 0:
            print(result.stdout + result.stderr, file=sys.stderr)
            return None
    return mutmut_mutants(changed)


def mutmut_hint(mutant: Mutant) -> str:
    """生き残った変異の中身 (差分) を見るコマンド。"""
    return f"uv run mutmut show {mutant.name}"


# --- Java (PIT) ---


def java_class(path: str) -> str:
    """src/main/java/org/example/Foo.java -> org.example.Foo"""
    return Path(path).relative_to(JAVA_SOURCE).with_suffix("").as_posix().replace("/", ".")


def pit_mutants(report: str, changed: ChangedLines) -> list[Mutant]:
    """PIT の mutations.xml から、変えた行の変異を読む。"""
    found = []
    for element in ElementTree.fromstring(report).iter("mutation"):
        status = element.get("status", "")
        if status not in PIT_DETECTED and status not in PIT_SURVIVED:
            continue
        package = element.findtext("mutatedClass", "").rpartition(".")[0]
        source_file = element.findtext("sourceFile", "")
        path = (JAVA_SOURCE / package.replace(".", "/") / source_file).as_posix()
        line = int(element.findtext("lineNumber", "0"))
        if is_changed(changed, path, line):
            name = f"{element.findtext('mutatedMethod', '')}: {element.findtext('description', '')}"
            found.append(Mutant(path, line, name, PIT_SURVIVED.get(status)))
    return found


def run_pit(changed: ChangedLines) -> list[Mutant] | None:
    classes = sorted(java_class(path) for path in changed if not path.endswith("package-info.java"))
    if not classes:
        return []
    # Foo* で、Foo の内側のクラス (Foo$Bar) も含める
    targets = ",".join(f"{name}*" for name in classes)
    command = command_args(f"./gradlew --quiet pitest -PmutationTargets={targets}")
    result = subprocess.run(command, cwd=ROOT, check=False)
    report = ROOT / PIT_REPORT
    if result.returncode != 0 or not report.is_file():
        return None
    return pit_mutants(report.read_text(encoding="utf-8"), changed)


def pit_hint(mutant: Mutant) -> str:
    """PIT の変異の名前は、メソッドと変え方 (例: changed conditional boundary)。"""
    return mutant.name


# --- 判定 ---


def score_percent(mutants: Iterable[Mutant]) -> float:
    counted = [m for m in mutants if m.survived_as != "回していない"]
    if not counted:
        return 100.0
    return 100 * sum(m.survived_as is None for m in counted) / len(counted)


def report(mutants: list[Mutant], fail_under: float, hint: Callable[[Mutant], str]) -> bool:
    score = score_percent(mutants)
    survivors = [m for m in mutants if m.survived_as is not None]
    for mutant in sorted(survivors, key=lambda m: (m.path, m.line)):
        print(f"[mutation] {mutant.path}:{mutant.line} {mutant.survived_as}: {hint(mutant)}")
    passed = score >= fail_under
    print(
        f"[mutation] 変えた行の変異 {len(mutants)} 個のうち、テストが見つけた割合は"
        f" {score:.0f}% (基準は {fail_under:g}%)",
        file=sys.stderr,
    )
    if not passed:
        print(
            "[mutation] 生き残った変異を見つけるテストを足す"
            " (変えても結果が変わらない書き方なら、コードのほうを直す)",
            file=sys.stderr,
        )
    return passed


@dataclass(frozen=True)
class Tool:
    source: Path
    suffix: str
    run: Callable[[ChangedLines], list[Mutant] | None]
    hint: Callable[[Mutant], str]


TOOLS = {
    "mutmut": Tool(PYTHON_SOURCE, ".py", run_mutmut, mutmut_hint),
    "pit": Tool(JAVA_SOURCE, ".java", run_pit, pit_hint),
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tool", choices=TOOLS, required=True)
    parser.add_argument("--all", action="store_true", help="変えた行でなく、すべてのコード")
    args = parser.parse_args(argv)

    config = load_config()
    tool = TOOLS[args.tool]
    if args.all:
        changed = all_lines(tool.source, tool.suffix)
    else:
        branch = str(config.get("compare_branch", "origin/main"))
        found = changed_lines(branch)
        if found is None:
            print(f"[mutation] {branch} が無いので、--all で回す", file=sys.stderr)
            found = all_lines(tool.source, tool.suffix)
        changed = found
    targets = sources(changed, tool.source, tool.suffix)
    if not targets:
        print("[mutation] 変えたコードが無い", file=sys.stderr)
        return 0
    mutants = tool.run(targets)
    if mutants is None:
        return 1
    fail_under = float(str(config.get("mutation_score_fail_under", 80)))
    return 0 if report(mutants, fail_under, tool.hint) else 1


if __name__ == "__main__":
    sys.exit(main())

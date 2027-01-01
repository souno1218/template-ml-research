"""テンプレートから作った直後に、パッケージの名前を付け替える (最初の 1 回だけ)。

  uv run --no-project python scripts/rename_project.py my-project

src/project_name/ を src/my_project/ に移し、追跡しているファイルの中の名前と README の題を直す。
検査の道具 (tools/) は直さない (直すと、検査の設定の変更として人間の許可が要る)。commit はしない。
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

OLD_MODULE, OLD_NAME, OLD_TITLE = "project_name", "project-name", "# プロジェクト名\n"
NAME = re.compile(r"[a-z][a-z0-9]*(-[a-z0-9]+)*")
# この台本とそのテストは、元の名前を値として持つ。uv.lock は uv sync が直す
SKIP = {"scripts/rename_project.py", "tests/test_rename_project.py", "uv.lock"}


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("name", help="プロジェクトの名前 (英小文字・数字・ハイフン。例: my-project)")
    name = ap.parse_args().name
    if NAME.fullmatch(name) is None:
        print(f"名前は英小文字・数字・ハイフンで書く: {name}", file=sys.stderr)
        return 2
    root = Path(git("rev-parse", "--show-toplevel").strip())
    module = name.replace("-", "_")
    if not (root / "src" / OLD_MODULE).is_dir():
        print(f"src/{OLD_MODULE}/ がない。名前はもう付け替えてある", file=sys.stderr)
        return 1
    if (root / "src" / module).exists():
        print(f"src/{module}/ がもうある", file=sys.stderr)
        return 1

    git("-C", str(root), "mv", f"src/{OLD_MODULE}", f"src/{module}")
    changed = 0
    for path in git("-C", str(root), "ls-files", "-z").split("\0"):
        if path and path not in SKIP and not path.startswith("tools/"):
            changed += rewrite(root / path, module, name)
    print(f"{changed} 個のファイルを直した。続けて:")
    print("  uv sync")
    print("  uv run --no-project python tools/quality/check.py --fix")
    return 0


def rewrite(path: Path, module: str, name: str) -> bool:
    """名前を直す。直したら True。文字のファイルでなければ何もしない。"""
    if path.is_symlink() or not path.is_file():
        return False
    try:
        before = path.read_bytes().decode()
    except UnicodeDecodeError:
        return False
    after = re.sub(rf"\b{OLD_MODULE}\b", module, before)
    after = re.sub(rf"(?<![\w-]){OLD_NAME}(?![\w-])", name, after)
    if path.name == "README.md" and after.startswith(OLD_TITLE):
        after = f"# {name}\n" + after.removeprefix(OLD_TITLE)
    if after == before:
        return False
    path.write_bytes(after.encode())
    return True


if __name__ == "__main__":
    sys.exit(main())

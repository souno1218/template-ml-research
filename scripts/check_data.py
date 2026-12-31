"""GitHub に置けないデータが、commit に混ざっていないかを調べる (commit と push の検査が呼ぶ)。

uv run scripts/check_data.py
"""

from __future__ import annotations

import sys

from project_name.lab import gitstate
from project_name.lab.leaks import find_leaks


def main() -> int:
    leaks = find_leaks(gitstate.repo_root())
    for leak in leaks:
        print(f"NG: {leak}", file=sys.stderr)
    if leaks:
        print(
            "commit から外す (git rm --cached <ファイル>)。push していない commit に入っていたら、"
            "消すだけでは履歴に残るので、push せずに人間に相談する",
            file=sys.stderr,
        )
    return 1 if leaks else 0


if __name__ == "__main__":
    sys.exit(main())

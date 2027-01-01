"""問題ごとの画面と警告 (watch.py と施策の code/) を作り、runs/<run_id>/panels.json に書く。

  uv run scripts/panels.py runs/<run_id>      # 手元で試す。失敗した画面は、理由と場所が出る

計算中は tools/monitor/send.py が、計算とは別のプロセスで、優先度を下げて呼ぶ。
計算のファイルは読むだけ。
"""

from __future__ import annotations

import argparse
import importlib
import sys
import traceback
from pathlib import Path

from project_name.lab import panels
from project_name.lab.config import load_config
from project_name.lab.gitstate import repo_root
from project_name.lab.runs import write_json
from project_name.registry import load_plugins

OUT = "panels.json"


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("run_dir")
    run_dir = Path(ap.parse_args().run_dir).resolve()
    root = repo_root()
    broken = []
    try:
        importlib.import_module("project_name.watch")
        plugins = load_config(run_dir / "config.toml").get("run", {}).get("plugins", [])
        load_plugins(root / p for p in plugins)
    except Exception as e:
        # 読み込めた分だけで続ける
        traceback.print_exc()
        broken = [{"title": "画面のコードを読み込めない", "error": panels.describe(e)}]

    made = panels.render(panels.Run(run_dir, root), panels.PANELS, panels.ALERTS)
    made["panels"] = broken + made["panels"]
    write_json(run_dir / OUT, made)
    for p in made["panels"]:
        print(f"{'NG' if 'error' in p else 'OK'}: {p['title']}  {p.get('error', '')}")
    for a in made["alerts"]:
        print(f"警告: {a['text']}")
    return 1 if any("error" in p for p in made["panels"]) else 0


if __name__ == "__main__":
    sys.exit(main())

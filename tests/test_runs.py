"""実行の記録 (project_name.lab.runs) の読み書き。"""

import threading
from pathlib import Path

from project_name.lab.runs import find_runs, write_json


def test_other_runs_never_see_a_half_written_record(tmp_path: Path) -> None:
    """2 本を同時に始めると、片方が書いている間に、もう片方が一覧を読む。"""
    run = tmp_path / "20990101-000000-E0000-a-s0"
    run.mkdir()
    meta = {
        "run_id": run.name,
        "experiment": "E0000",
        "packages": dict.fromkeys(map(str, range(50)), 1),
    }
    write_json(run / "meta.json", meta)
    done = threading.Event()

    def keep_writing() -> None:
        while not done.is_set():
            write_json(run / "meta.json", meta)

    writer = threading.Thread(target=keep_writing)
    writer.start()
    try:
        for _ in range(2000):
            (found,) = find_runs(tmp_path, "E0000", finished_only=False)
            assert found.meta == meta
    finally:
        done.set()
        writer.join()

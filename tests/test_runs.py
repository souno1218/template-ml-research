"""実行の記録 (project_name.lab.runs) の読み書き。"""

import threading
from pathlib import Path

import pytest

from project_name.lab.runs import THREAD_VARIABLES, find_runs, thread_env, write_json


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


@pytest.mark.parametrize(("parallel", "n_cpu", "share"), [(2, 8, "4"), (3, 8, "2"), (9, 4, "1")])
def test_parallel_runs_share_the_cpus(parallel: int, n_cpu: int, share: str) -> None:
    assert thread_env(parallel, {}, n_cpu) == dict.fromkeys(THREAD_VARIABLES, share)


def test_thread_count_is_left_alone_when_alone_unknown_or_chosen() -> None:
    assert thread_env(1, {}, 8) == {}
    assert thread_env(2, {}, None) == {}
    assert "OMP_NUM_THREADS" not in thread_env(2, {"OMP_NUM_THREADS": "1"}, 8)

"""実行の入口から比較までが通ること。

run.py の push 済みの検査、--dev の実行、封印した分割、collect.py の集計、compare.py の比較の 1 枚。
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from data_repo import CLEAN, COLUMNS, make_data
from project_name.lab.data import STORES_ENV

ROOT = Path(__file__).resolve().parents[1]


def git(root: Path, *args: str) -> str:
    out = subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True)
    return out.stdout.strip()


def script(
    root: Path, name: str, *args: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / name), *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )


def make_repo(tmp_path: Path) -> Path:
    """設定と施策のディレクトリだけを持つ小さなリポジトリ。"""
    root = tmp_path / "repo"
    (root / "configs" / "base").mkdir(parents=True)
    shutil.copy(
        ROOT / "configs" / "base" / "example.toml", root / "configs" / "base" / "example.toml"
    )
    cfg = root / "experiments" / "E0001-lr" / "configs"
    cfg.mkdir(parents=True)
    shutil.copy(
        ROOT / "experiments" / "_template" / "configs" / "baseline.toml", cfg / "baseline.toml"
    )
    (root / "docs" / "rules").mkdir(parents=True)
    (root / "docs" / "rules" / "VERSION").write_text("1\n")
    (root / ".okf" / "proposals").mkdir(parents=True)
    (root / ".okf" / "proposals" / "E0001-lr.md").write_text(
        "---\ntype: Proposal\nid: E0001\ntitle: 学習率\nmetric: logloss\ntolerance: 0.01\n"
        "baseline: experiments/E0001-lr/configs/baseline.toml\n---\n"
    )
    (root / ".gitignore").write_text("runs/\n__pycache__/\n")
    git(root.parent, "init", "-q", "-b", "main", str(root))
    git(root, "config", "user.email", "t@example.com")
    git(root, "config", "user.name", "t")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "init")
    return root


def test_run_refuses_unpushed_commit(tmp_path: Path) -> None:
    root = make_repo(tmp_path)
    r = script(
        root,
        "run.py",
        "--config",
        "experiments/E0001-lr/configs/baseline.toml",
        "--experiment",
        "E0001",
        "--variant",
        "baseline",
    )
    assert r.returncode == 2
    assert "origin" in r.stderr


def test_run_and_collect(tmp_path: Path) -> None:
    root = make_repo(tmp_path)
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", str(remote))
    git(root, "remote", "add", "origin", str(remote))
    git(root, "push", "-q", "-u", "origin", "main")

    args = [
        "--config",
        "experiments/E0001-lr/configs/baseline.toml",
        "--experiment",
        "E0001",
        "--variant",
        "baseline",
    ]
    r = script(root, "run.py", *args, "--seed", "0")
    assert r.returncode == 0, r.stderr
    (run_dir,) = [p for p in (root / "runs").iterdir() if p.name != "dev"]
    meta = json.loads((run_dir / "meta.json").read_text())
    assert meta["status"] == "ok"
    assert meta["commit"] == git(root, "rev-parse", "HEAD")
    assert meta["dirty"] is False
    assert meta["rules_version"] == 1
    assert (run_dir / "per_sample.jsonl").exists()

    r = script(root, "collect.py", "E0001")
    assert r.returncode == 0, r.stderr
    summary = (root / "experiments" / "E0001-lr" / "results" / "summary.md").read_text()
    assert "baseline" in summary
    assert "logloss (95% 区間)" in summary
    assert "| steps |" in summary
    assert meta["ruler"] == {"metric": "logloss", "tolerance": 0.01}


def test_dev_run_is_not_collected(tmp_path: Path) -> None:
    root = make_repo(tmp_path)
    (root / "untracked.txt").write_text("dirty")
    args = [
        "--config",
        "experiments/E0001-lr/configs/baseline.toml",
        "--experiment",
        "E0001",
        "--variant",
        "baseline",
    ]
    r = script(root, "run.py", *args, "--dev")
    assert r.returncode == 0, r.stderr
    assert (root / "runs" / "dev").is_dir()
    assert script(root, "collect.py", "E0001").returncode == 1


def make_pushed_repo_with_sweep(
    tmp_path: Path, extra: dict[str, str] | None = None, variants: str = '["baseline"]'
) -> Path:
    """extra: 足すファイル {リポジトリの根からのパス: 中身}"""
    root = make_repo(tmp_path)
    (root / "experiments" / "E0001-lr" / "sweep.toml").write_text(
        f"variants = {variants}\nseeds = [0]\nparallel = 2\n"
    )
    for rel, text in (extra or {}).items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "sweep")
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", str(remote))
    git(root, "remote", "add", "origin", str(remote))
    git(root, "push", "-q", "-u", "origin", "main")
    return root


def test_launch_runs_collects_and_pushes(tmp_path: Path) -> None:
    root = make_pushed_repo_with_sweep(tmp_path)
    assert script(root, "launch.py", "E0001", "--commit", "0000000").returncode == 2
    short = git(root, "rev-parse", "--short", "HEAD")
    r = script(root, "launch.py", "E0001", "--commit", short, "--foreground")
    assert r.returncode == 0, r.stdout + r.stderr
    pushed = git(root, "ls-tree", "-r", "--name-only", "origin/main")
    assert "experiments/E0001-lr/results/summary.md" in pushed


@pytest.mark.skipif(
    not (ROOT / "tools" / "monitor").is_dir(), reason="変異テストの複製には tools/ がない"
)
def test_broken_monitor_does_not_change_the_results(tmp_path: Path) -> None:
    """届かない宛先と、画面を作れないリポジトリでも、計算は同じ結果になる。"""
    config = tmp_path / "monitor.toml"
    config.write_text('url = "http://127.0.0.1:9"\n')
    results = []
    for name, env in (("with", {**os.environ, "ML_RESEARCH_MONITOR": str(config)}), ("no", None)):
        (tmp_path / name).mkdir()
        root = make_pushed_repo_with_sweep(tmp_path / name)
        short = git(root, "rev-parse", "--short", "HEAD")
        r = script(root, "launch.py", "E0001", "--commit", short, "--foreground", env=env)
        assert r.returncode == 0, r.stdout + r.stderr
        assert ("途中経過を画面へ送る" in r.stdout) is (env is not None)
        seed = root / "experiments" / "E0001-lr" / "results" / "baseline" / "s0"
        results.append([(seed / n).read_text() for n in ("per_sample.jsonl", "curve.jsonl")])
        for status in (root / "runs" / "_launch").glob("*.json"):
            status.unlink()  # 送り直しを待たずに、送信を終わらせる
    assert results[0] == results[1]


def _fake_bin(tmp_path: Path, script_text: str | None) -> dict[str, str]:
    """PATH の先頭に偽の pueue を置いた環境 (None なら pueue のない環境)。"""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    if script_text is not None:
        fake = bin_dir / "pueue"
        fake.write_text(script_text)
        fake.chmod(0o755)
    path = (
        str(bin_dir)
        + ":"
        + ":".join(p for p in os.environ["PATH"].split(":") if not (Path(p) / "pueue").exists())
    )
    return {**os.environ, "PATH": path}


def test_launch_registers_pueue_task(tmp_path: Path) -> None:
    root = make_pushed_repo_with_sweep(tmp_path)
    calls = tmp_path / "calls.txt"
    env = _fake_bin(
        tmp_path,
        f'#!/bin/sh\necho "$@" >> {calls}\n[ "$1" = add ] && echo 7\nexit 0\n',
    )
    short = git(root, "rev-parse", "--short", "HEAD")
    r = script(root, "launch.py", "E0001", "--commit", short, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "pueue follow 7" in r.stdout
    added = [c for c in calls.read_text().splitlines() if c.startswith("add")]
    assert added
    assert "--label E0001" in added[0]
    assert "launch.py E0001" in added[0]


def test_launch_without_pueue_explains_install(tmp_path: Path) -> None:
    root = make_pushed_repo_with_sweep(tmp_path)
    short = git(root, "rev-parse", "--short", "HEAD")
    r = script(root, "launch.py", "E0001", "--commit", short, env=_fake_bin(tmp_path, None))
    assert r.returncode == 2
    assert "brew install pueue" in r.stdout


def _load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_keep_awake_only_on_mac() -> None:
    """Mac では、このプロセスの終了を待つ caffeinate を起動する。

    ほかの OS と、caffeinate がないときは何もしない。
    """
    launch = _load_script("launch")
    calls: list[list[str]] = []
    found = {"caffeinate": "/usr/bin/caffeinate"}
    assert launch.keep_awake("darwin", found.get, calls.append) is True
    assert calls == [["caffeinate", "-ims", "-w", str(os.getpid())]]
    assert launch.keep_awake("linux", found.get, calls.append) is False
    assert launch.keep_awake("darwin", {}.get, calls.append) is False
    assert len(calls) == 1


LONG = 'inherit = "baseline.toml"\n[train]\nsteps = 400\n'


def test_compare_writes_card_from_sweep(tmp_path: Path) -> None:
    """2 つの案を回して集計すると、比較の 1 枚ができる。"""
    root = make_pushed_repo_with_sweep(
        tmp_path, {"experiments/E0001-lr/configs/long.toml": LONG}, '["baseline", "long"]'
    )
    assert script(root, "sweep.py", "experiments/E0001-lr/sweep.toml").returncode == 0
    assert script(root, "collect.py", "E0001").returncode == 0
    r = script(root, "compare.py", "E0001")
    assert r.returncode == 0, r.stderr
    results = root / "experiments" / "E0001-lr" / "results"
    card = (results / "card.md").read_text()
    assert "## long" in card
    assert "`train.steps: 200 → 400`" in card
    assert "ほぼ同じ" in card
    assert "探索" not in card
    assert "seed が 1 個" in card

    assert "見分けられる差" in script(root, "compare.py", "E0001", "--plan").stdout
    assert script(root, "compare.py", "E0001", "--tolerance", "0.5").returncode == 0
    assert script(root, "compare.py", "E0001", "--base", "long").returncode == 0
    assert script(root, "compare.py", "E0001", "--variants", "long").returncode == 0
    assert (results / "card.md").read_text() == card  # 別の見方では上書きしない
    assert "探索" in (results / "card-logloss-explore.md").read_text()
    assert "## baseline" in (results / "card-base-long.md").read_text()
    assert "## long" in (results / "card-selected.md").read_text()

    r = script(root, "rescore.py", "--metric", "logloss", "--tolerance", "0")
    assert r.returncode == 0, r.stderr
    assert "| E0001 |" in r.stdout


SEALED_JOB = """
import json
from project_name.lab.data import load_data
from project_name.lab.samples import write_samples
from project_name.registry import register

@register("job", "sealed")
def sealed(cfg, run_dir, seed):
    y = [float(v) for v in load_data("v1").path(cfg["eval"]["split"]).read_text().split()]
    write_samples(run_dir, {"id": range(len(y)), "y": y, "prob": [0.5] * len(y)})
    (run_dir / "metrics.json").write_text(json.dumps({"n": len(y)}))
"""


def make_sealed_repo(tmp_path: Path) -> Path:
    digest = hashlib.sha256(b"1 0 1").hexdigest()
    split = f'file = "x.txt"\nsha256 = "{digest}"\n'
    head = '[run]\njob = "sealed"\nplugins = ["experiments/E0001-lr/code"]\n[eval]\ndata = "v1"\n'
    configs = "experiments/E0001-lr/configs"
    return make_pushed_repo_with_sweep(
        tmp_path,
        {
            "bench/data/v1/x.txt": "1 0 1",
            "bench/data/v1/data.toml": 'version = "v1"\n'
            f'[splits.dev]\n{split}[splits.final]\nrole = "holdout"\n{split}',
            "experiments/E0001-lr/code/job.py": SEALED_JOB,
            f"{configs}/baseline.toml": f'{head}split = "dev"\n',
            f"{configs}/a.toml": f'{head}split = "dev"\n',
            f"{configs}/final_baseline.toml": f'{head}split = "final"\n',
            f"{configs}/final_a.toml": f'{head}split = "final"\n',
        },
        '["final_baseline", "final_a"]',
    )


def test_holdout_needs_reason_and_is_logged(tmp_path: Path) -> None:
    """封印した分割は、印なしでは run・compare・rescore のどれからも使えず、開けると記録が残る。"""
    root = make_sealed_repo(tmp_path)

    def run(variant: str, *extra: str) -> subprocess.CompletedProcess:
        config = f"experiments/E0001-lr/configs/{variant}.toml"
        args = ["--config", config, "--experiment", "E0001", "--variant", variant]
        return script(root, "run.py", *args, *extra)

    r = run("final_a")
    assert r.returncode == 2
    assert "封印" in r.stderr
    assert run("final_a", "--dev", "--open-holdout", "x").returncode == 2
    assert run("final_a", "--open-holdout", " ").returncode == 2
    assert not (root / "runs").exists()

    for variant in ("baseline", "a"):
        assert run(variant).returncode == 0
    short = git(root, "rev-parse", "--short", "HEAD")
    launch = ["E0001", "--commit", short, "--foreground"]
    assert script(root, "launch.py", *launch).returncode == 1  # 印がないので止まる
    r = script(root, "launch.py", *launch, "--open-holdout", "最後の確認")
    assert r.returncode == 0, r.stdout + r.stderr
    log = git(root, "show", "origin/main:bench/holdout-log.md")
    assert log.count("最後の確認") == 2
    assert script(root, "collect.py", "E0001").returncode == 0
    assert (root / "bench" / "holdout-log.md").read_text().strip() == log  # 2 度は書かない

    results = root / "experiments" / "E0001-lr" / "results"
    r = script(root, "compare.py", "E0001")
    assert r.returncode == 0, r.stderr
    assert "final" not in (results / "card.md").read_text()
    out = script(root, "rescore.py", "--metric", "logloss", "--tolerance", "0").stdout
    assert "| a |" in out
    assert "final" not in out
    r = script(root, "compare.py", "E0001", "--open-holdout", "--base", "final_baseline")
    assert r.returncode == 0, r.stderr
    assert "## final_a" in (results / "card-holdout.md").read_text()


PRIVATE_JOB = """
import json, os
from project_name.lab.data import load_data
from project_name.lab.samples import write_samples
from project_name.lab.tables import read_columns
from project_name.registry import register

@register("job", "private")
def private(cfg, run_dir, seed):
    t = read_columns(load_data("v1").path("dev"), ["key", "won"])
    p = [abs(y - cfg["error"]) for y in t["won"]]
    write_samples(run_dir, {"id": t["key"], "y": t["won"], "prob": p})
    (run_dir / "metrics.json").write_text(json.dumps({"n": len(p)}))
"""


def test_private_data_stays_out_of_results(tmp_path: Path, monkeypatch) -> None:
    """外に置いたデータで計算から比較まで通り、正解の列は push されない。"""
    shelf, stores = tmp_path / "shelf", tmp_path / "stores.toml"
    stores.write_text(f'shelf = "{shelf}"\n')
    monkeypatch.setenv(STORES_ENV, str(stores))
    source = make_data(
        tmp_path / "source", head=f'store = "shelf"\nprivate = ["y"]\n{COLUMNS}', files_dir=shelf
    )
    head = '[run]\njob = "private"\nplugins = ["experiments/E0001-lr/code"]\n'
    head += '[eval]\ndata = "v1"\nsplit = "dev"\n'
    configs = "experiments/E0001-lr/configs"
    root = make_pushed_repo_with_sweep(
        tmp_path,
        {
            "bench/data/v1/data.toml": (source.root / "data.toml").read_text(),
            "experiments/E0001-lr/code/job.py": PRIVATE_JOB,
            f"{configs}/baseline.toml": f"error = 0.4\n{head}",
            f"{configs}/a.toml": f"error = 0.1\n{head}",
        },
        '["baseline", "a"]',
    )
    short = git(root, "rev-parse", "--short", "HEAD")
    r = script(root, "launch.py", "E0001", "--commit", short, "--foreground")
    assert r.returncode == 0, r.stdout + r.stderr
    results = "experiments/E0001-lr/results"
    record = git(root, "show", f"origin/main:{results}/a/s0/per_sample.jsonl")
    assert '"prob"' in record
    assert '"y"' not in record
    assert "**上回る**" in git(root, "show", f"origin/main:{results}/card.md")
    assert script(root, "check_data.py").returncode == 0

    summary = (root / results / "summary.md").read_text()
    stores.unlink()  # データのないマシン
    r = script(root, "compare.py", "E0001")
    assert r.returncode == 1
    assert "このマシンで決まっていない" in r.stderr
    assert script(root, "collect.py", "E0001").returncode == 1
    assert (root / results / "summary.md").read_text() == summary

    (root / "part.csv").write_text("key\n4\n")
    git(root, "add", "part.csv")
    r = script(root, "check_data.py")
    assert r.returncode == 1
    assert "part.csv" in r.stderr


def test_leaking_split_stops_the_run(tmp_path: Path) -> None:
    leaking = {**CLEAN, "dev": CLEAN["train"]}
    source = make_data(tmp_path / "source", leaking)
    files = {f"bench/data/v1/{p.name}": p.read_text() for p in source.root.iterdir()}
    config = "experiments/E0001-lr/configs/baseline.toml"
    text = 'inherit = "../../../configs/base/example.toml"\n[eval]\ndata = "v1"\nsplit = "dev"\n'
    root = make_pushed_repo_with_sweep(tmp_path, {**files, config: text})
    args = ["--config", config, "--experiment", "E0001", "--variant", "baseline"]
    r = script(root, "run.py", *args)
    assert r.returncode == 2
    assert "同じ id" in r.stderr
    assert not (root / "runs").exists()


def test_large_samples_stay_out_of_git(tmp_path: Path, monkeypatch, capsys) -> None:
    collect = _load_script("collect")
    monkeypatch.setattr(collect, "MAX_SAMPLES_BYTES", 10)
    src, dest = tmp_path / "run", tmp_path / "dest"
    src.mkdir()
    dest.mkdir()
    (dest / "per_sample.npz").write_text("前の記録")
    (src / "per_sample.jsonl").write_text("x" * 11)
    collect.copy_samples(src, dest, "E0001")
    assert list(dest.iterdir()) == []
    assert "publish.py" in capsys.readouterr().out
    (src / "per_sample.jsonl").write_text("x" * 10)
    collect.copy_samples(src, dest, "E0001")
    assert [p.name for p in dest.iterdir()] == ["per_sample.jsonl"]

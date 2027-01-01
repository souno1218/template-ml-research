"""比較の 1 枚と、別の指標での計算し直し。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from project_name.eval.metrics import get_metric
from project_name.lab.card import compare, config_changes, render_card, render_plan
from project_name.lab.judge import Verdict, Yardstick
from project_name.lab.rescore import Subject, render, rescore
from project_name.lab.results import Result, by_variant, load_results, plugin_dirs, split_holdout
from project_name.lab.samples import write_samples

N = 100
RULER = {"metric": "squared_error", "tolerance": 0.1}
YARDSTICK = Yardstick(get_metric("squared_error"), 0.1)


class Lab:
    """results/ に、答えの分かっている結果を置く。"""

    def __init__(self, root: Path) -> None:
        self.root = root

    def add(self, variant: str, error: float, seed: int = 0, **meta: Any) -> None:
        """どのサンプルも二乗誤差が error の 2 乗になる結果。"""
        d = self.root / "results" / variant / f"s{seed}"
        d.mkdir(parents=True)
        y = np.arange(N, dtype=float)
        write_samples(d, {"id": np.arange(N), "y": y, "pred": y + error})
        cost = {"params": 100 if variant == "baseline" else 60, "train_sec": 10.0}
        (d / "metrics.json").write_text(json.dumps({"cost": cost}))
        (d / "config.toml").write_text(f'name = "{variant}"\n')
        full = {"run_id": f"{variant}-{seed}", "ruler": RULER, "device": "cpu", **meta}
        (d / "meta.json").write_text(json.dumps(full))

    def results(self) -> list[Result]:
        return load_results(self.root / "results", self.root / "runs")

    def variants(self) -> dict[str, dict[int, Result]]:
        return by_variant(self.results())


@pytest.fixture
def lab(tmp_path: Path) -> Lab:
    return Lab(tmp_path)


def test_simpler_and_similar_candidate_is_recommended(lab: Lab) -> None:
    for seed in range(3):
        lab.add("baseline", 1.0, seed)
        lab.add("small", 1.01, seed)
    runs = lab.variants()
    c = compare(YARDSTICK, "small", runs["baseline"], runs["small"])
    assert c.verdict is Verdict.SIMILAR
    assert c.difference.interval.mean == pytest.approx(1 - 1.01**2)  # 小さいほど良い指標なので負
    (note,) = c.notes
    assert "わずかに悪い" in note
    card = render_card("E0001", "題", "baseline", [c])
    assert "採用 (同じ性能で、軽い)" in card
    assert "パラメータ -40%、学習時間 +0%" in card
    assert "`name: 'baseline' → 'small'`" in card


def test_watched_metrics_are_shown_but_do_not_decide(lab: Lab) -> None:
    lab.add("baseline", 1.0)
    lab.add("a", 0.1)
    runs = lab.variants()
    y = Yardstick(YARDSTICK.metric, 0.1, watch=(YARDSTICK.metric,))
    c = compare(y, "a", runs["baseline"], runs["a"])
    assert c.verdict is Verdict.BETTER
    assert "参考: squared_error の差" in render_card("E0001", "題", "baseline", [c])


def test_unchecked_split_is_shown(lab: Lab) -> None:
    for variant, check in (("baseline", "ok"), ("a", "[columns] がない")):
        lab.add(variant, 1.0, data={"version": "v1", "split": "dev", "split_check": check})
    runs = lab.variants()
    notes = compare(YARDSTICK, "a", runs["baseline"], runs["a"]).notes
    assert "分割の検査が済んでいない: [columns] がない" in notes
    assert compare(YARDSTICK, "a", runs["baseline"], runs["baseline"]).notes != notes


@pytest.mark.parametrize(
    ("meta", "word"),
    [
        ({"ruler": None}, "記録がない"),
        ({"ruler": {"metric": "auc", "tolerance": 0.1}}, "計算の前に決めた物差し (auc"),
        ({"ruler": {"metric": "squared_error", "tolerance": 0.2}}, "幅 0.2"),
        ({"device": "cuda"}, "デバイスが違う"),
    ],
)
def test_notes_warn_about_weak_evidence(lab: Lab, meta: dict[str, Any], word: str) -> None:
    lab.add("baseline", 1.0)
    lab.add("a", 1.0, **meta)
    lab.add("a", 1.0, seed=1)
    runs = lab.variants()
    text = "\n".join(compare(YARDSTICK, "a", runs["baseline"], runs["a"]).notes)
    assert word in text
    assert "seed が 1 個" in text
    assert "片方にしかない seed [1]" in text


def test_few_independent_units_are_noted(lab: Lab) -> None:
    for v in ("baseline", "a"):
        lab.add(v, 1.0)
        d = lab.root / "results" / v / "s0"
        ids = np.arange(20)
        write_samples(d, {"id": ids, "group": ids // 4, "y": ids, "pred": ids})
    runs = lab.variants()
    notes = compare(YARDSTICK, "a", runs["baseline"], runs["a"]).notes
    assert any("独立な単位が 5 個" in n for n in notes)


def test_runs_on_different_data_cannot_be_compared(lab: Lab) -> None:
    lab.add("baseline", 1.0, data={"version": "v1", "split": "dev", "sha256": "a"})
    lab.add("a", 1.0, data={"version": "v2", "split": "dev", "sha256": "b"})
    runs = lab.variants()
    with pytest.raises(ValueError, match="評価データが違う"):
        compare(YARDSTICK, "a", runs["baseline"], runs["a"])


def test_missing_samples_are_read_from_runs_or_reported(lab: Lab) -> None:
    lab.add("baseline", 1.0)
    lab.add("a", 1.0)
    moved = lab.root / "results" / "a" / "s0" / "per_sample.jsonl"
    text = moved.read_text()
    moved.unlink()
    runs = lab.variants()
    with pytest.raises(ValueError, match=r"fetch\.py"):
        compare(YARDSTICK, "a", runs["baseline"], runs["a"])
    (lab.root / "runs" / "a-0").mkdir(parents=True)
    (lab.root / "runs" / "a-0" / "per_sample.jsonl").write_text(text)
    runs = lab.variants()
    assert compare(YARDSTICK, "a", runs["baseline"], runs["a"]).difference.per_seed == {0: 0.0}


def test_unfinished_and_unrelated_directories_are_skipped(lab: Lab) -> None:
    lab.add("a", 1.0)
    (lab.root / "results" / "a" / "s1").mkdir()
    (lab.root / "results" / "a" / "sx").mkdir()
    assert [(r.variant, r.seed) for r in lab.results()] == [("a", 0)]


def test_holdout_results_are_separated(lab: Lab) -> None:
    lab.add("a", 1.0)
    lab.add("final", 1.0, holdout="最後の確認")
    normal, sealed = split_holdout(lab.results())
    assert [r.variant for r in normal] == ["a"]
    assert [r.variant for r in sealed] == ["final"]


def test_plugin_dirs_come_from_run_configs(lab: Lab) -> None:
    lab.add("a", 1.0)
    (lab.root / "results" / "a" / "s0" / "config.toml").write_text('[run]\nplugins = ["x/code"]\n')
    assert plugin_dirs(Path("/r"), lab.results()) == [Path("/r/x/code")]


def test_config_changes_show_nested_added_and_removed_keys() -> None:
    base = {"train": {"lr": 0.1, "steps": 5}, "model": "a"}
    cand = {"train": {"lr": 0.2, "steps": 5}, "aux": {"w": 1}}
    assert config_changes(base, cand) == [
        "aux.w: なし → 1",
        "model: 'a' → なし",
        "train.lr: 0.1 → 0.2",
    ]


def test_plan_shows_needed_count(lab: Lab) -> None:
    lab.add("baseline", 1.0)
    lab.add("a", 1.0)
    runs = lab.variants()
    plan = render_plan([compare(YARDSTICK, "a", runs["baseline"], runs["a"])])
    assert "| a | 100 | 0 | 0.1 | 0 |" in plan
    zero = Yardstick(YARDSTICK.metric, 0.0)
    assert "| — |" in render_plan([compare(zero, "a", runs["baseline"], runs["a"])])


def test_rescore_shows_changed_ranks_and_verdicts(lab: Lab) -> None:
    """正解率では上回った案が、logloss では劣ることがある。"""
    y = np.ones(N)
    for variant, prob in (
        ("baseline", np.full(N, 0.4)),
        ("a", np.where(np.arange(N) < 80, 0.51, 1e-9)),
    ):
        lab.add(variant, 0.0)
        write_samples(
            lab.root / "results" / variant / "s0", {"id": np.arange(N), "y": y, "prob": prob}
        )
    lab.add("old", 0.0)  # prob の列がないので計算し直せない
    accuracy, logloss = (
        Yardstick(get_metric("accuracy"), 0.0),
        Yardstick(get_metric("logloss"), 0.0),
    )
    out = rescore(Subject("E0001", "adopted", "baseline"), lab.results(), accuracy, logloss)
    rows = {r.variant: r for r in out.rows}
    assert rows["a"].ranks == (1, 2)
    assert rows["baseline"].ranks == (2, 1)
    assert rows["a"].verdicts == (Verdict.BETTER, Verdict.WORSE)
    assert rows["a"].is_changed
    assert not rows["baseline"].is_changed
    text = render(out, "accuracy", "logloss")
    assert "- E0001 a: 上回る → **劣る**" in text
    assert "E0001 old seed 0: 1 件ごとの記録に prob の列がない" in text


def test_rescore_lists_runs_without_samples_or_pairs(lab: Lab) -> None:
    lab.add("baseline", 1.0, seed=0)
    lab.add("a", 1.0, seed=1)
    lab.add("b", 1.0)
    (lab.root / "results" / "b" / "s0" / "per_sample.jsonl").unlink()
    out = rescore(Subject("E0001", "rejected", "baseline"), lab.results(), YARDSTICK, YARDSTICK)
    assert out.skipped == [
        "E0001 b seed 0: 1 件ごとの記録がない",
        "E0001 a: 基準線と案に、共通の seed がない",
    ]
    assert "なし" in render(out, "x", "x")


def add_binary(lab: Lab, variant: str, seed: int, prob: np.ndarray, y: np.ndarray) -> None:
    lab.add(variant, 0.0, seed, ruler={"metric": "logloss", "tolerance": 0.001})
    d = lab.root / "results" / variant / f"s{seed}"
    write_samples(d, {"id": np.arange(N), "y": y, "prob": prob})


def test_probability_level_is_shown_for_binary_predictions(lab: Lab) -> None:
    """どちらも高く言いすぎていることが、差だけを見ていても分からないので並べる。"""
    y = (np.arange(N) < 15).astype(int)
    add_binary(lab, "baseline", 0, np.full(N, 0.25), y)
    add_binary(lab, "a", 0, np.full(N, 0.3), y)
    runs = lab.variants()
    c = compare(Yardstick(get_metric("logloss"), 0.001), "a", runs["baseline"], runs["a"])
    card = render_card("E0001", "題", "baseline", [c])
    assert "| 確率の水準 | 実際 15.0%、予測の平均は 基準線 25.0% → 案 30.0% |" in card


@pytest.mark.parametrize(
    "columns",
    [
        {"y": np.full(N, 2), "prob": np.full(N, 0.5)},
        {"y": np.zeros(N), "prob": np.full((N, 2), 0.5)},
        {"y": np.zeros(N)},
    ],
)
def test_probability_level_is_only_for_binary_predictions(
    lab: Lab, columns: dict[str, np.ndarray]
) -> None:
    for v in ("baseline", "a"):
        lab.add(v, 1.0)
        d = lab.root / "results" / v / "s0"
        write_samples(d, {"id": np.arange(N), "pred": np.zeros(N), **columns})
    runs = lab.variants()
    assert compare(YARDSTICK, "a", runs["baseline"], runs["a"]).level is None


@pytest.mark.parametrize(
    ("shift", "has_note"),
    [([0.0, 0.0, 0.0], True), ([-0.2, 0.0, 0.2], False)],
)
def test_more_seeds_are_not_suggested_when_they_cannot_help(
    lab: Lab, shift: list[float], has_note: bool
) -> None:
    noise = np.where(np.arange(N) % 2, 0.5, -0.5)
    for seed, s in enumerate(shift):
        for v, error in (("baseline", np.ones(N)), ("a", np.sqrt(1 + s + noise))):
            lab.add(v, 1.0, seed)
            d = lab.root / "results" / v / f"s{seed}"
            write_samples(d, {"id": np.arange(N), "y": np.zeros(N), "pred": error})
    runs = lab.variants()
    y = Yardstick(YARDSTICK.metric, 0.001)
    c = compare(y, "a", runs["baseline"], runs["a"])
    assert c.verdict is Verdict.UNKNOWN
    assert any("今 100 個" in n for n in c.notes) is has_note


def test_much_heavier_candidate_is_shown_in_multiples(lab: Lab) -> None:
    lab.add("baseline", 1.0)
    lab.add("a", 1.0)
    metrics = lab.root / "results" / "a" / "s0" / "metrics.json"
    metrics.write_text(json.dumps({"cost": {"params": 31300, "train_sec": 19.0}}))
    runs = lab.variants()
    c = compare(YARDSTICK, "a", runs["baseline"], runs["a"])
    card = render_card("E0001", "題", "baseline", [c])
    assert "パラメータ 約 313 倍、学習時間 +90%" in card

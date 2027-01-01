"""問題ごとの画面と警告。部品の形、run の読み方、失敗しても続くこと、例の watch.py。"""

from __future__ import annotations

import base64
import importlib
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from data_repo import COLUMNS, make_data
from project_name.lab import panels
from project_name.lab.curves import log_metrics
from project_name.lab.data import STORES_ENV
from project_name.lab.panels import (
    ALERTS,
    PANELS,
    Block,
    Panel,
    Run,
    bars,
    broken_loss,
    card,
    cards,
    image,
    line,
    loss_jump,
    render,
    stack,
    stat,
    table,
    text,
)
from project_name.lab.samples import write_samples

PNG = b"\x89PNG\r\n\x1a\n rest"


def make_run(
    root: Path, *, variant: str = "base", seed: int = 0, minute: int = 0, **meta: object
) -> Run:
    run_dir = root / "runs" / f"20270101-00{minute:02d}00-E0001-{variant}-s{seed}"
    run_dir.mkdir(parents=True)
    fields = {"run_id": run_dir.name, "experiment": "E0001", "variant": variant, "seed": seed}
    (run_dir / "meta.json").write_text(json.dumps({**fields, "status": "ok", **meta}))
    return Run(run_dir, root)


def add_samples(run: Run, n: int = 40) -> None:
    prob = np.linspace(0.05, 0.95, n)
    write_samples(run.dir, {"id": range(n), "y": (prob > 0.3).astype(int), "prob": prob})


# ---- 部品


def test_line_is_thinned_and_keeps_series_aligned() -> None:
    n = 2500
    data = line(range(n), {"a": np.arange(n), "b": -np.arange(n)}).to_json()
    assert data["kind"] == "line"
    assert len(data["x"]) <= panels.MAX_POINTS
    assert data["x"] == data["y"]["a"] == [-v for v in data["y"]["b"]]
    assert line([1, 2], {"a": [3, 4]}, unit="%").data == {
        "x": [1, 2],
        "y": {"a": [3, 4]},
        "unit": "%",
    }


@pytest.mark.parametrize("make", [line, bars, stack])
def test_series_must_match_x_and_be_few(make) -> None:
    with pytest.raises(ValueError, match="a の長さが x と違う: 1 と 2"):
        make([1, 2], {"a": [1]})
    with pytest.raises(ValueError, match="今は 5 個"):
        make([1], {k: [1] for k in "abcde"})
    with pytest.raises(ValueError, match="今は 0 個"):
        make([1], {})
    assert set(make([1], {k: [1] for k in "abcd"}).data["y"]) == set("abcd")


def test_bars_labels_are_text_and_missing_values_are_null() -> None:
    block = bars([1, "二"], {"今回": [np.float64(1.5), math.nan]}, unit="%")
    assert block.data == {
        "x": ["1", "二"],
        "y": {"今回": [1.5, None]},
        "unit": "%",
        "omitted": 0,
    }


def test_too_many_items_are_cut_and_counted() -> None:
    n = panels.MAX_ITEMS + 3
    assert bars(range(n), {"a": range(n)}).data["omitted"] == 3
    assert len(bars(range(n), {"a": range(n)}).data["y"]["a"]) == panels.MAX_ITEMS
    rows = table(["a"], [[i] for i in range(n)]).data
    assert (len(rows["rows"]), rows["omitted"]) == (panels.MAX_ITEMS, 3)
    items = cards([card("x", {})] * n).data
    assert (len(items["items"]), items["omitted"]) == (panels.MAX_ITEMS, 3)
    assert table(["a"], [[1]]).data["omitted"] == 0


def test_stack_refuses_negative_values() -> None:
    assert stack(["a"], {"x": [0]}).kind == "stack"
    with pytest.raises(ValueError, match="0 以上"):
        stack(["a"], {"x": [-1]})


def test_table_rows_must_match_the_head() -> None:
    with pytest.raises(ValueError, match="見出しと違う"):
        table(["a", "b"], [[1]])
    assert table(["a", "b"], [[np.int64(1), "x"]]).data["rows"] == [[1, "x"]]


def test_card_holds_text_and_a_nested_block() -> None:
    made = card("1 件目", {"正解": 3}, tag="外れ", note="n", block=stat({"a": 1}))
    assert made == {
        "title": "1 件目",
        "tag": "外れ",
        "note": "n",
        "fields": {"正解": "3"},
        "block": {"kind": "stat", "values": {"a": 1}, "unit": ""},
    }
    assert card("x", {})["block"] is None


def test_image_takes_bytes_files_and_figures(tmp_path: Path) -> None:
    class FakeFigure:
        def savefig(self, fname, *, format: str) -> None:
            assert format == "png"
            fname.write(PNG)

    (tmp_path / "a.png").write_bytes(PNG)
    for source in (PNG, tmp_path / "a.png", FakeFigure()):
        block = image(source, alt="図 1")
        assert base64.b64decode(block.data["png"]) == PNG
        assert block.data["alt"] == "図 1"
    with pytest.raises(ValueError, match="PNG"):
        image(b"<svg>")


def test_text_is_kept_as_is() -> None:
    assert text("a\nb").to_json() == {"kind": "text", "text": "a\nb"}


# ---- run


def test_run_reads_what_exists_so_far(tmp_path: Path) -> None:
    run = make_run(tmp_path, status="running")
    assert run.metrics == {}
    assert run.curve["loss"] == []
    assert not run.has_evaluation
    log_metrics(run.dir, 1, loss=0.5)
    log_metrics(run.dir, 2, loss=0.4, val_loss=0.6)
    (run.dir / "metrics.json").write_text('{"steps": 2}')
    again = Run(run.dir, tmp_path)
    assert again.curve == {"step": [1, 2], "loss": [0.5, 0.4], "val_loss": [0.6]}
    assert again.metrics == {"steps": 2}


def test_samples_are_readable_only_after_the_run_ended(tmp_path: Path) -> None:
    run = make_run(tmp_path)
    assert not run.has_evaluation
    with pytest.raises(ValueError, match="when="):
        _ = run.samples
    add_samples(run)
    assert run.has_evaluation
    assert len(run.samples) == 40
    unfinished = make_run(tmp_path, variant="b", status="running")
    add_samples(unfinished)
    assert not unfinished.has_evaluation  # private の列を外す前のことがある


def test_holdout_samples_are_never_shown(tmp_path: Path) -> None:
    run = make_run(tmp_path, holdout="最後の確認")
    add_samples(run)
    assert not run.has_evaluation
    with pytest.raises(ValueError, match="1 件ごとの記録がない"):
        _ = run.samples


def test_private_columns_are_taken_from_the_local_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(STORES_ENV, str(tmp_path / "none.toml"))
    data = make_data(tmp_path, head='private = ["y"]\n' + COLUMNS)
    info = {"version": "v1", "sha256": data.fingerprint(), "split": "dev", "private": ["y"]}
    run = make_run(tmp_path, data=info)
    write_samples(run.dir, {"id": [5, 4], "prob": [0.1, 0.9]})
    assert run.samples["y"].tolist() == [0, 1]


def test_other_finds_the_latest_finished_run_of_the_same_seed(tmp_path: Path) -> None:
    run = make_run(tmp_path, variant="new", seed=1)
    assert run.other("base") is None
    make_run(tmp_path, variant="base", seed=0, minute=1)
    make_run(tmp_path, variant="base", seed=1, minute=2)
    latest = make_run(tmp_path, variant="base", seed=1, minute=3)
    make_run(tmp_path, variant="base", seed=1, minute=4, status="running")
    found = run.other("base")
    assert found is not None
    assert (found.dir, found.root) == (latest.dir, tmp_path)


# ---- 登録と実行


def test_one_failure_does_not_stop_the_others(tmp_path: Path) -> None:
    def fail(_: Run) -> Any:
        raise RuntimeError("壊れた")

    made = render(
        make_run(tmp_path),
        {
            "だめ": Panel(fail, "train"),
            "部品でない": Panel(lambda _: {"a": 1}, "train"),  # ty: ignore[invalid-argument-type] -- わざと間違った型を返す
            "出さない": Panel(lambda _: None, "train"),
            "よい": Panel(lambda _: text("a"), "train"),
        },
        {
            "だめな警告": fail,
            "出る": lambda _: True,
            "文つき": lambda _: "3 回目で増えた",
            "出ない": lambda _: False,
        },
    )
    assert made == {
        "panels": [
            {"title": "だめ", "error": "RuntimeError: 壊れた"},
            {
                "title": "部品でない",
                "error": "TypeError: 部品 (bars や table など) を返す。今は dict",
            },
            {"title": "よい", "block": {"kind": "text", "text": "a"}},
            {"title": "警告「だめな警告」", "error": "RuntimeError: 壊れた"},
        ],
        "alerts": [{"name": "出る", "text": "出る"}, {"name": "文つき", "text": "3 回目で増えた"}],
    }


def test_eval_panels_wait_for_the_evaluation(tmp_path: Path) -> None:
    run = make_run(tmp_path)
    registered = {"件数": Panel(lambda r: stat({"n": len(r.samples)}), "eval")}
    assert render(run, registered, {})["panels"] == []
    add_samples(run)
    assert render(run, registered, {})["panels"][0]["block"]["values"] == {"n": 40}


def test_huge_panel_is_replaced_by_the_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    size = len(json.dumps(text("x" * 50).to_json()))
    for limit, is_shown in ((size, True), (size - 1, False)):
        monkeypatch.setattr(panels, "MAX_BYTES", limit)
        (made,) = render(
            make_run(tmp_path, minute=limit % 60),
            {"大きい": Panel(lambda _: text("x" * 50), "train")},
            {},
        )["panels"]
        assert ("block" in made) is is_shown
        assert is_shown or "大きすぎる" in made["error"]


def test_register_adds_by_name_and_refuses_duplicates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(panels, "PANELS", {})
    monkeypatch.setattr(panels, "ALERTS", {})

    @panels.panel("画面", when="eval")
    def show(_: Run) -> Block | None:
        return None

    @panels.panel("途中から")
    def early(_: Run) -> Block | None:
        return None

    @panels.alert("警告")
    def warn(_: Run) -> bool:
        return False

    assert {"画面": Panel(show, "eval"), "途中から": Panel(early, "train")} == panels.PANELS
    assert {"警告": warn} == panels.ALERTS
    with pytest.raises(ValueError, match="同じ名前が 2 つある: 画面"):
        panels.panel("画面")(show)
    with pytest.raises(ValueError, match="同じ名前が 2 つある: 警告"):
        panels.alert("警告")(warn)


# ---- 最初から入っている警告


def with_curve(root: Path, values: list[float], name: str = "train_loss") -> Run:
    run = make_run(root)
    for i, v in enumerate(values):
        log_metrics(run.dir, i, **{name: v})
    return run


@pytest.mark.parametrize("bad", [math.nan, math.inf])
def test_broken_loss_is_reported(tmp_path: Path, bad: float) -> None:
    assert broken_loss(with_curve(tmp_path, [1.0, bad])) == "train_loss が NaN か無限大になった"


def test_undefined_metric_is_not_a_broken_loss(tmp_path: Path) -> None:
    assert broken_loss(with_curve(tmp_path, [math.nan], name="auc")) is False


SMOOTH = [1.0, 0.95, 0.91, 0.88, 0.85, 0.83, 0.81]


def test_jump_is_reported_with_values(tmp_path: Path) -> None:
    run = with_curve(tmp_path, [*SMOOTH, 2.0, 0.8])
    assert loss_jump(run) == "train_loss が 0.81 から 2 に跳ね上がった"


@pytest.mark.parametrize(
    "values",
    [
        [*SMOOTH, 0.9],  # 上がったが 2 割に届かない
        [1.0, 2.0, 1.0, 2.1, 0.9, 2.0, 1.1, 2.2, 1.0],  # ふだんから大きく動く
        [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 9.0],  # 点が少なく、ふだんの動きが分からない
        [*SMOOTH, math.nan, 2.0],  # NaN は別の警告
    ],
)
def test_ordinary_moves_are_not_jumps(tmp_path: Path, values: list[float]) -> None:
    assert loss_jump(with_curve(tmp_path, values)) is False


# ---- 例の watch.py


def test_example_watch_shows_binary_classification(tmp_path: Path) -> None:
    importlib.import_module("project_name.watch")
    run = make_run(tmp_path)
    add_samples(run)
    made = render(run, PANELS, ALERTS)
    blocks = {p["title"]: p["block"] for p in made["panels"]}
    assert blocks["成績"]["values"]["auc"] == 1.0
    assert blocks["確率の当たり方"]["y"]["実際"] == [0.0, 62.5, 100.0, 100.0, 100.0]
    worst = blocks["大きく外した例"]["items"]
    assert worst[0]["fields"] == {"正解": "1", "予測した確率": "30.4%"}
    assert worst[0]["tag"] == "正解が 1"
    assert made["alerts"] == []


def test_example_watch_shows_nothing_for_other_problems(tmp_path: Path) -> None:
    importlib.import_module("project_name.watch")
    run = make_run(tmp_path)
    write_samples(run.dir, {"id": [1, 2], "y": [0.5, 0.1], "pred": [0.4, 0.2]})
    assert render(run, PANELS, ALERTS) == {"panels": [], "alerts": []}


@pytest.mark.parametrize(
    ("values", "expected"),
    [([5, 1, 2, 3, 4, 5], True), ([1, 2, 3, 4], False), ([1, 2, 3, 3, 4], False)],
)
def test_overfit_alert(tmp_path: Path, values: list[float], *, expected: bool) -> None:
    watch = importlib.import_module("project_name.watch")
    assert watch.overfit(with_curve(tmp_path, values, name="val_loss")) is expected

"""Proposal の検査と索引が効いていること (わざと壊した施策で誤りが出る)。"""

from __future__ import annotations

from pathlib import Path

import pytest

from project_name.lab.proposals import (
    baseline_variant,
    planned_ruler,
    read_doc,
    render_indexes,
    validate,
)

GOOD_BODY = """
# 要約

学習率を 2 倍にして、同じ性能に速く着くかを見る。CPU で数分。

# 問いと仮説

学習率を上げると収束が速くなる。

# 変えること

| 案 | 変えること |
|---|---|
| baseline | なし |

# 予測

test_mse が 0〜10% 下がる。

# 判断の目安

squared_error で上回れば採用を勧める。

# 予算

screen、CPU で数分。
"""


def _repo(tmp_path: Path) -> Path:
    (tmp_path / "docs" / "rules").mkdir(parents=True)
    (tmp_path / "docs" / "rules" / "VERSION").write_text("1\n")
    for sub in ("proposals", "experiments", "decisions", "questions"):
        (tmp_path / ".okf" / sub).mkdir(parents=True)
    (tmp_path / ".okf" / "questions" / "Q1-speed.md").write_text(
        "---\ntype: Question\ntitle: 速くなるか\ndescription: d\nid: Q1\nstate: open\n---\n"
        "\n# 問い\n\nx\n"
    )
    (tmp_path / "bench" / "data" / "v1").mkdir(parents=True)
    (tmp_path / "bench" / "data" / "v1" / "data.toml").write_text('version = "v1"\n')
    return tmp_path


def _write(root: Path, stem: str, meta: str, body: str = GOOD_BODY) -> Path:
    path = root / ".okf" / "proposals" / f"{stem}.md"
    path.write_text(f"---\n{meta}\n---\n{body}")
    return path


META = (
    "type: Proposal\ntitle: t\ndescription: d\nstatus: draft\nid: E0001\n"
    "state: proposed\nkind: model\nquestion: Q1\nbranch: exp/E0001-lr\n"
    "rules_version: 1\ndata: v1\nmetric: squared_error\ntolerance: 0.01\nbaseline: b\n"
    "variants: [baseline]\ntier: screen"
)


def test_good_proposal_passes(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    assert validate(read_doc(_write(root, "E0001-lr", META)), root) == []


def test_validate_catches_problems(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    bad = (
        META.replace("question: Q1", "question: Q9")
        .replace("branch: exp/E0001-lr", "branch: main")
        .replace("tier: screen", "tier: huge")
        .replace("state: proposed", "state: adopted")
        .replace("rules_version: 1", "rules_version: 3")
    )
    errs = "\n".join(
        validate(read_doc(_write(root, "E0001-lr", bad, "\n# 問いと仮説\n\n<説明>\n")), root)
    )
    for needle in ("branch", "tier", "Q9", "rules_version", "status", "予測", "空", "decisions"):
        assert needle in errs, needle


def test_infra_needs_dash_question(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    meta = META.replace("kind: model", "kind: infra").replace("data: v1", 'data: "-"')
    errs = validate(read_doc(_write(root, "E0001-lr", meta)), root)
    assert any("infra" in e for e in errs)


def test_index_lists_rejected_ideas(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    meta = META.replace("state: proposed", "state: rejected").replace(
        "status: draft", "status: stable"
    )
    _write(root, "E0001-lr", meta)
    (root / ".okf" / "decisions" / "E0001-lr.md").write_text(
        "---\ntype: Decision\ntitle: t\ndescription: 差が誤差の範囲だったので不採用\n---\n"
    )
    text = render_indexes(root)[root / ".okf" / "proposals" / "index.md"]
    failed = text.split("## 試して採用しなかったこと")[1]
    assert "E0001" in failed
    assert "誤差の範囲" in failed
    questions = render_indexes(root)[root / ".okf" / "questions" / "index.md"]
    assert "E0001" in questions


def test_validate_stops_at_broken_frontmatter(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    path = root / ".okf" / "proposals" / "E0001-lr.md"
    path.write_text("# frontmatter が無い\n")
    assert validate(read_doc(path), root) == ["先頭に --- で囲んだ frontmatter がない"]


def test_validate_lists_missing_fields_first(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    meta = META.replace("\ntier: screen", "").replace("question: Q1", "question: Q9")
    # 足りない項目があるときは、ほかの誤りは出さない
    assert validate(read_doc(_write(root, "E0001-lr", meta)), root) == [
        "frontmatter に tier がない"
    ]


def test_validate_needs_yardstick_except_infra(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    meta = (
        META.replace("data: v1", "data: v9")
        .replace("metric: squared_error", 'metric: "-"')
        .replace("tolerance: 0.01", "tolerance: -1")
    )
    assert validate(read_doc(_write(root, "E0001-lr", meta)), root) == [
        "評価データ v9 が bench/data/ にない",
        "metric に、判定に使う指標の名前を書く",
        "tolerance は 0 以上の数 (-1)",
    ]
    infra = meta.replace("kind: model", "kind: infra").replace("question: Q1", 'question: "-"')
    assert validate(read_doc(_write(root, "E0001-lr", infra)), root) == []


def test_old_rules_version_is_kept_but_future_one_is_rejected(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    path = _write(root, "E0001-lr", META)
    (root / "docs" / "rules" / "VERSION").write_text("9\n")
    assert validate(read_doc(path), root) == []
    (root / "docs" / "rules" / "VERSION").write_text("0\n")
    assert validate(read_doc(path), root) == ["rules_version (1) が不正 (今の版は 0)"]


@pytest.mark.parametrize(("n_lines", "is_ok"), [(10, True), (11, False)])
def test_summary_length_is_limited(tmp_path: Path, n_lines: int, is_ok: bool) -> None:
    root = _repo(tmp_path)
    old = "学習率を 2 倍にして、同じ性能に速く着くかを見る。CPU で数分。"
    body = GOOD_BODY.replace(old, "\n\n".join(["行"] * n_lines))
    errs = validate(read_doc(_write(root, "E0001-lr", META, body)), root)
    assert errs == ([] if is_ok else ["「要約」は 10 行まで (今は 11 行)"])


def test_planned_ruler_and_baseline_variant(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    p = read_doc(_write(root, "E0001-lr", META.replace("baseline: b", "baseline: a/b/base.toml")))
    assert planned_ruler(p) == {"metric": "squared_error", "tolerance": 0.01}
    assert baseline_variant(p) == "base"
    p.meta["metric"] = "-"
    assert planned_ruler(p) is None


def test_validate_needs_variant_configs_and_judgement_records(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    approved = META.replace("state: proposed", "state: approved").replace(
        "status: draft", "status: stable"
    )
    errs = validate(read_doc(_write(root, "E0001-lr", approved)), root)
    assert errs == ["案 baseline の設定 experiments/E0001-lr/configs/baseline.toml がない"]

    configs = root / "experiments" / "E0001-lr" / "configs"
    configs.mkdir(parents=True)
    (configs / "baseline.toml").write_text("")
    adopted = approved.replace("state: approved", "state: adopted")
    errs = validate(read_doc(_write(root, "E0001-lr", adopted)), root)
    assert errs == [
        "判定した施策には .okf/experiments/E0001-lr.md が要る",
        "判定した施策には .okf/decisions/E0001-lr.md が要る",
    ]

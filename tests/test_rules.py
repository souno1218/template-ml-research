"""ルールを機械で守らせる検査。Proposal・索引・評価データ・物差し・入口の文書・hooks。"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from project_name.eval.metrics import get_metric
from project_name.lab.branches import id_conflicts
from project_name.lab.data import list_data, load_data
from project_name.lab.proposals import (
    REQUIRED_SECTIONS,
    is_placeholder,
    list_proposals,
    read_doc,
    render_indexes,
    rules_version,
    section,
    validate,
)
from project_name.lab.ruler import load_ruler
from project_name.lab.splits import check_splits

ROOT = Path(__file__).resolve().parents[1]


def test_rules_version_is_an_integer() -> None:
    assert rules_version(ROOT) >= 1


def test_claude_md_imports_agents_md() -> None:
    text = (ROOT / "CLAUDE.md").read_text()
    assert text.strip() == "@AGENTS.md", (
        "CLAUDE.md は AGENTS.md を読み込む 1 行 (@AGENTS.md) だけにし、本文は AGENTS.md に書く"
    )


def test_agents_md_points_to_existing_files() -> None:
    text = (ROOT / "AGENTS.md").read_text()
    paths = re.findall(r"`((?:docs|\.okf)/[^`*<>]+?)`", text)
    assert "docs/rules/ai.md" in paths
    for rel in paths:
        assert (ROOT / rel).exists(), f"AGENTS.md が指す {rel} がない"


@pytest.mark.parametrize("proposal", list_proposals(ROOT), ids=lambda p: p.stem)
def test_proposal_is_valid(proposal) -> None:
    errs = validate(proposal, ROOT)
    assert not errs, f"{proposal.path.name}:\n  " + "\n  ".join(errs)


def test_proposal_ids_are_unique() -> None:
    ids = [p.id for p in list_proposals(ROOT)]
    assert len(ids) == len(set(ids))


def test_proposal_ids_do_not_clash_with_other_branches() -> None:
    stems = {
        p.stem: str((p.meta.get("generated") or {}).get("at", "")) for p in list_proposals(ROOT)
    }
    assert id_conflicts(ROOT, stems) == []


def test_indexes_are_up_to_date() -> None:
    for path, text in render_indexes(ROOT).items():
        message = f"{path.relative_to(ROOT)} が古い。uv run scripts/index.py で作り直す"
        assert path.exists(), message
        assert path.read_text() == text, message


def test_template_has_required_sections() -> None:
    body = read_doc(ROOT / "experiments" / "_template" / "proposal.md").body
    for sec in REQUIRED_SECTIONS:
        text = section(body, sec)
        assert text is not None, sec
        assert is_placeholder(text), f"{sec} を埋めなくても、検査を通ってしまう"


@pytest.mark.parametrize("version", list_data(ROOT))
def test_data_files_are_unchanged(version: str) -> None:
    """リポジトリの外に置くデータは、このマシンにあるものだけを照合する。"""
    load_data(version, ROOT).verify()


@pytest.mark.parametrize("version", list_data(ROOT))
def test_data_splits_do_not_leak(version: str) -> None:
    assert check_splits(load_data(version, ROOT)).errors == []


@pytest.mark.parametrize("version", list_data(ROOT))
def test_data_describes_when_features_are_known(version: str) -> None:
    path = ROOT / "bench" / "data" / version / "README.md"
    text = section(path.read_text(), "使える時刻") if path.exists() else None
    assert text, f"{path} に「使える時刻」を書く (雛形: bench/_template/README.md)"
    assert not re.search(r"<[^<>]+>", text), f"{path} の「使える時刻」が雛形のまま"


def test_ruler_points_to_existing_metric_and_data() -> None:
    ruler = load_ruler(ROOT)
    if ruler is None:
        return  # まだ物差しを決めていない
    goal = ruler.spec["goal"]
    for name in (ruler.metric, goal["metric"], *ruler.watch):
        assert get_metric(name)
    assert ruler.split in load_data(ruler.data, ROOT).split_names()
    assert goal["split"] in load_data(goal["data"], ROOT).split_names()


def test_hooks_point_to_existing_scripts() -> None:
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text())
    commands = [
        h["command"] for groups in settings["hooks"].values() for g in groups for h in g["hooks"]
    ]
    assert commands
    for cmd in commands:
        m = re.search(r"\$CLAUDE_PROJECT_DIR/([^\"]+)", cmd)
        assert m, cmd
        assert (ROOT / m.group(1)).exists(), cmd

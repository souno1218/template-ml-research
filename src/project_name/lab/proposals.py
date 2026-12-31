"""施策の Proposal (.okf/proposals/Exxxx-*.md) の読み込みと検査、OKF の索引 (index.md) の作成。

1 つの施策は、同じ名前 (Exxxx-<slug>) の次のファイルとディレクトリを持つ。

    .okf/proposals/Exxxx-<slug>.md     提案 (施策の状態はここの frontmatter に書く)
    .okf/experiments/Exxxx-<slug>.md   結果と考察
    .okf/decisions/Exxxx-<slug>.md     採用・不採用・保留の判定 (判定のときに書く)
    experiments/Exxxx-<slug>/          設定 (configs/)、試作 (code/)、集計 (results/)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from project_name.lab.branches import ACTIVE_STATES, list_branch_proposals

KINDS = ("model", "bench", "infra")
# provisional は仮採用: 小さい規模での新しい基準線 (docs/rules/lifecycle.md)
JUDGED = ("provisional", "adopted", "rejected", "parked")
STATES = (*ACTIVE_STATES, *JUDGED)
TIERS = ("smoke", "screen", "confirm")
REQUIRED_FIELDS = (
    "type",
    "title",
    "description",
    "id",
    "state",
    "kind",
    "question",
    "branch",
    "rules_version",
    "data",
    "metric",
    "tolerance",
    "baseline",
    "variants",
    "tier",
)
REQUIRED_SECTIONS = ("要約", "問いと仮説", "変えること", "予測", "判断の目安", "予算")
MAX_SUMMARY_LINES = 10  # 要約は、スマートフォンの 1 画面で読める長さにする
STEM_RE = re.compile(r"^(E\d{4})-[a-z0-9][a-z0-9-]*$")
QUESTION_RE = re.compile(r"^Q\d+$")

# OKF の索引を作るディレクトリと、その見出し
INDEXED_DIRS = {
    "proposals": "Proposal",
    "experiments": "Experiment",
    "decisions": "Decision",
    "questions": "Question",
    "architecture": "Architecture",
    "references": "Reference",
}
GENERATED_NOTE = "`uv run scripts/index.py` が作る (手で編集しない)。"


@dataclass
class Doc:
    """frontmatter つきの Markdown 1 つ。"""

    path: Path
    meta: dict[str, Any]
    body: str
    errors: list[str] = field(default_factory=list)

    @property
    def stem(self) -> str:
        return self.path.stem

    @property
    def id(self) -> str:
        return str(self.meta.get("id", ""))


def read_doc(path: Path) -> Doc:
    text = path.read_text()
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.S)
    if not m:
        return Doc(path, {}, text, ["先頭に --- で囲んだ frontmatter がない"])
    try:
        meta = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError as e:
        return Doc(path, {}, m.group(2), [f"frontmatter を読めない: {e}"])
    if not isinstance(meta, dict):
        return Doc(path, {}, m.group(2), ["frontmatter が辞書ではない"])
    return Doc(path, meta, m.group(2))


def okf(root: Path) -> Path:
    return root / ".okf"


def rules_version(root: Path) -> int:
    return int((root / "docs" / "rules" / "VERSION").read_text().strip())


def concept_docs(root: Path, sub: str) -> list[Doc]:
    """.okf/<sub>/ の文書 (index.md を除く) を名前順に返す。"""
    d = okf(root) / sub
    if not d.is_dir():
        return []
    return [read_doc(p) for p in sorted(d.glob("*.md")) if p.name != "index.md"]


def list_proposals(root: Path) -> list[Doc]:
    """施策の Proposal (名前が Exxxx-<slug> のもの) を ID 順に返す。"""
    return [d for d in concept_docs(root, "proposals") if STEM_RE.match(d.stem)]


def list_questions(root: Path) -> list[Doc]:
    return concept_docs(root, "questions")


def find(root: Path, exp_id: str) -> Doc:
    hits = [p for p in list_proposals(root) if p.stem.startswith(exp_id + "-")]
    if len(hits) != 1:
        raise FileNotFoundError(f"施策 {exp_id} の Proposal が {len(hits)} 個ある (1 個のはず)")
    return hits[0]


def baseline_variant(proposal: Doc) -> str:
    """基準線の案の名前 (frontmatter の baseline の設定ファイルの名前)。"""
    return Path(str(proposal.meta.get("baseline", ""))).stem


def planned_ruler(proposal: Doc) -> dict[str, Any] | None:
    """計算の前に決めた物差し (run の記録に残す)。測らない施策なら None。"""
    metric, tolerance = proposal.meta.get("metric"), proposal.meta.get("tolerance")
    if metric in (None, "-") or not isinstance(tolerance, int | float):
        return None
    return {"metric": metric, "tolerance": float(tolerance)}


def exp_dir(root: Path, proposal: Doc) -> Path:
    """施策の設定・試作・集計を置くディレクトリ。"""
    return root / "experiments" / proposal.stem


def proposal_for_branch(root: Path, branch: str) -> Doc | None:
    for p in list_proposals(root):
        if p.meta.get("branch") == branch:
            return p
    return None


def next_id(root: Path) -> str:
    """次の施策の番号: 手元と、すべてのブランチにある施策の番号の最大 + 1。"""
    ids = [int(p.stem[1:5]) for p in list_proposals(root)]
    ids += [p.number for p in list_branch_proposals(root)]
    return f"E{(max(ids) + 1 if ids else 1):04d}"


def validate(p: Doc, root: Path) -> list[str]:
    """Proposal の誤りの一覧 (空なら問題なし)。"""
    if p.errors:
        return list(p.errors)
    meta = p.meta
    missing = [
        f"frontmatter に {k} がない"
        for k in REQUIRED_FIELDS
        if k not in meta or meta[k] in (None, "")
    ]
    if missing:
        return missing
    return [
        *_check_fields(meta, p.stem),
        *_check_rules_version(meta, rules_version(root)),
        *_check_question(meta, root),
        *_check_yardstick(meta, root),
        *_check_status(meta),
        *_check_sections(p.body),
        *_check_files(p, root),
    ]


def _check_fields(meta: dict[str, Any], stem: str) -> list[str]:
    """frontmatter の値が、ファイル名と決まった選択肢に合うか。"""
    errs = []
    if meta["type"] != "Proposal":
        errs.append(f"type は Proposal ({meta['type']})")
    m = STEM_RE.match(stem)
    if m is None or m.group(1) != meta["id"]:
        errs.append(f"id ({meta['id']}) がファイル名 ({stem}) と合わない")
    if meta["branch"] in ("main", "master"):
        errs.append("branch に main を書かない (施策は自分のブランチで進める)")
    errs += [
        f"{key} は {allowed} のどれか ({meta[key]})"
        for key, allowed in (("kind", KINDS), ("state", STATES), ("tier", TIERS))
        if meta[key] not in allowed
    ]
    if not isinstance(meta["variants"], list):
        errs.append("variants は案の名前のリスト")
    return errs


def _check_yardstick(meta: dict[str, Any], root: Path) -> list[str]:
    """何で測り、どこまでの悪化を許すかが、計算の前に決まっているか。infra は測らない。"""
    if meta["kind"] == "infra":
        return []
    errs = []
    if not (root / "bench" / "data" / str(meta["data"]) / "data.toml").exists():
        errs.append(f"評価データ {meta['data']} が bench/data/ にない")
    if str(meta["metric"]) == "-":
        errs.append("metric に、判定に使う指標の名前を書く")
    tolerance = meta["tolerance"]
    if not isinstance(tolerance, int | float) or isinstance(tolerance, bool) or tolerance < 0:
        errs.append(f"tolerance は 0 以上の数 ({tolerance})")
    return errs


def _check_status(meta: dict[str, Any]) -> list[str]:
    expected = "draft" if meta["state"] == "proposed" else "stable"
    if meta.get("status") == expected:
        return []
    return [f"state が {meta['state']} のとき、OKF の status は {expected}"]


def _check_sections(body: str) -> list[str]:
    errs = []
    for sec in REQUIRED_SECTIONS:
        text = section(body, sec)
        if text is None:
            errs.append(f"見出し「# {sec}」がない")
        elif is_placeholder(text):
            errs.append(f"「{sec}」が空 (テンプレートの説明のまま)")
    n_lines = sum(1 for line in (section(body, "要約") or "").splitlines() if line.strip())
    if n_lines > MAX_SUMMARY_LINES:
        errs.append(f"「要約」は {MAX_SUMMARY_LINES} 行まで (今は {n_lines} 行)")
    return errs


def _check_files(p: Doc, root: Path) -> list[str]:
    """状態に応じて要る、案の設定と、判定の記録があるか。"""
    meta, stem = p.meta, p.stem
    errs = []
    if meta["state"] != "proposed" and isinstance(meta["variants"], list):
        errs += [
            f"案 {v} の設定 experiments/{stem}/configs/{v}.toml がない"
            for v in meta["variants"]
            if not (exp_dir(root, p) / "configs" / f"{v}.toml").exists()
        ]
    if meta["state"] in JUDGED:
        errs += [
            f"判定した施策には .okf/{sub}/{stem}.md が要る"
            for sub in ("experiments", "decisions")
            if not (okf(root) / sub / f"{stem}.md").exists()
        ]
    return errs


def _check_rules_version(meta: dict[str, Any], current: int) -> list[str]:
    """始めたときの版の記録。古い版で始めた施策は、その版のまま終えてよい。"""
    v = meta["rules_version"]
    if not isinstance(v, int) or v > current:
        return [f"rules_version ({v}) が不正 (今の版は {current})"]
    return []


def _check_question(meta: dict[str, Any], root: Path) -> list[str]:
    q = str(meta["question"])
    if meta["kind"] == "infra":
        return [] if q == "-" else ["infra の施策の question は -"]
    if not QUESTION_RE.match(q):
        return [f"question は Q1 のような問いの番号 ({q})"]
    if q not in {d.id for d in list_questions(root)}:
        return [f"問い {q} が .okf/questions/ にない"]
    return []


def is_placeholder(text: str) -> bool:
    """中身がない、またはテンプレートの <説明> (複数行も) と、見出しだけの空の表しかない。"""
    text = re.sub(r"<[^<>]*>", "", text)
    for line in text.strip().splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("|"):
            cells = [c.strip() for c in s.strip("|").split("|")]
            empty = all(not c or set(c) <= set("-:") for c in cells)
            if empty or cells[:2] == ["案", "変えること"]:
                continue
        return False
    return True


def section(body: str, title: str) -> str | None:
    m = re.search(rf"^# {re.escape(title)}\s*\n(.*?)(?=^# |\Z)", body, re.S | re.M)
    return None if m is None else m.group(1)


# ---- 索引 ----------------------------------------------------------------


def render_indexes(root: Path) -> dict[Path, str]:
    """.okf/ の各ディレクトリの index.md の中身。{パス: 中身}"""
    out = {}
    for sub, label in INDEXED_DIRS.items():
        if not (okf(root) / sub).is_dir():
            continue
        if sub == "proposals":
            text = _render_proposals(root)
        elif sub == "questions":
            text = _render_questions(root)
        else:
            text = _render_list(root, sub, label)
        out[okf(root) / sub / "index.md"] = text
    return out


def _cell(v: Any) -> str:
    return str(v if v is not None else "").replace("|", "\\|").replace("\n", " ")


def _decision_summary(root: Path, stem: str) -> str:
    path = okf(root) / "decisions" / f"{stem}.md"
    if not path.exists():
        return ""
    return _cell(read_doc(path).meta.get("description", ""))


def _render_proposals(root: Path) -> str:
    props = list_proposals(root)
    head = (
        "| ID | 題 | 種類 | 問い | 状態 | 段階 | 指標 | 判定 |\n|---|---|---|---|---|---|---|---|"
    )
    rows = []
    for p in props:
        m = p.meta
        rows.append(
            f"| [{p.id}]({p.path.name}) | {_cell(m.get('title'))} | {_cell(m.get('kind'))} | "
            f"{_cell(m.get('question'))} | {_cell(m.get('state'))} | {_cell(m.get('tier'))} | "
            f"{_cell(m.get('metric'))} | {_decision_summary(root, p.stem)} |"
        )
    failed = [p for p in props if p.meta.get("state") in ("rejected", "parked")]
    lines = ["# Proposal", "", "施策の一覧。" + GENERATED_NOTE, "", head, *rows, ""]
    lines += [
        "## 試して採用しなかったこと",
        "",
        "新しい施策を提案する前に読む。同じ案を出すときは、ここの判定の理由に答える。",
        "",
        "| ID | 題 | 状態 | 判定 |",
        "|---|---|---|---|",
    ]
    for p in failed:
        lines.append(
            f"| [{p.id}]({p.path.name}) | {_cell(p.meta.get('title'))} | "
            f"{_cell(p.meta.get('state'))} | "
            f"{_decision_summary(root, p.stem)} |"
        )
    return "\n".join(lines) + "\n"


def _render_questions(root: Path) -> str:
    by_q: dict[str, list[str]] = {}
    for p in list_proposals(root):
        by_q.setdefault(str(p.meta.get("question")), []).append(
            f"[{p.id}](../proposals/{p.path.name})"
        )
    lines = [
        "# Question",
        "",
        "研究の問い。施策 (infra を除く) は、どれか 1 つの問いに答えるために立てる。"
        + GENERATED_NOTE,
        "",
        "| 問い | 題 | 状態 | 施策 |",
        "|---|---|---|---|",
    ]
    for q in list_questions(root):
        lines.append(
            f"| [{q.id}]({q.path.name}) | {_cell(q.meta.get('title'))} | "
            f"{_cell(q.meta.get('state'))} | "
            f"{', '.join(by_q.get(q.id, []))} |"
        )
    return "\n".join(lines) + "\n"


def _render_list(root: Path, sub: str, label: str) -> str:
    lines = [f"# {label}", "", GENERATED_NOTE, ""]
    for d in concept_docs(root, sub):
        m = d.meta
        title, desc = _cell(m.get("title", d.stem)), _cell(m.get("description", ""))
        line = f"* [{title}]({d.path.name}) - {desc}"
        if m.get("status") == "deprecated":
            line += " (置き換え済み"
            line += f": {m['superseded_by']})" if m.get("superseded_by") else ")"
        elif m.get("status") == "draft":
            line += " (提案中)"
        lines.append(line)
    return "\n".join(lines) + "\n"

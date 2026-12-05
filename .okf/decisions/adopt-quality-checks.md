---
type: Decision
title: template-base のコードの検査とレビュー観点を、本体にかける
description: template-base の検査 (check.py・guard・変更した行のカバレッジ・ミューテーション・property-based テスト) とレビュー観点を写し、本体 (src/project_name/) とテストにかけ、施策の試作にはかけないとする判断。
tags: [code, quality, process]
status: stable
generated: { by: "claude/claude-code", at: "2026-12-05T04:30:00Z" }
sources:
  - id: base-proposal
    resource: https://github.com/souno1218/template-base/blob/main/.okf/proposals/ai-code-quality.md
    title: AI が良いコードを書くための仕組み (template-base の Proposal、人間が承認済み)
---

# 判断

template-base (v0.6.0) の `tools/quality/` の検査とレビュー観点を、このリポジトリに写して使う。[^base-proposal]
検査の入口は `tools/quality/check.py` の 1 つにし、pre-commit・pre-push・CI から同じものを呼ぶ。
どこに何をかけるかと、検査を弱めないための決まりは [docs/rules/code.md](../../docs/rules/code.md) にある。

- 本体 (`src/project_name/`) とテスト: ruff の厳しいルール、変更した行のカバレッジ (90%)、ミューテーションテスト (手で回す)、重複の検出をかける。
- 実行の入口 (`scripts/`) と施策の試作 (`experiments/`): ruff の基本のルールだけを守る。カバレッジとミューテーションは測らない。
- 検査を弱める変更 (理由のない抑制、検査の設定の緩和、テストの削除) は、`tools/quality/guard.py` が commit ごとに止める。

# 理由

- template-base の Proposal で、このリポジトリには「家専用の範囲で、check.py とレビュー観点を本体に適用する。会社向けの仕組みは入れない」「施策の試作には適用しない」と決めた。[^base-proposal]
- 本体には、採用と判定された施策のコードだけが入る。後の施策が使い回すので、名前・構造・テストの質を機械で保つ価値が高い。
- 試作は捨てることが多く、厳しい検査は試す速さを落とす。採用のときに本体へ移す時点で、検査がかかる。

# 影響

- ルールの版を 4 に上げた。
- 写さなかったもの: 会社向けの道具 (Copilot の指示ファイルの生成、M365 Copilot に渡すレビュー依頼文、GitLab の CI)、モジュールの地図と用語集の検査、import-linter の依存の向きの検査 (本体と試作の境目は registry で分けていて、import の向きでは表せないため)。
- template-base の検査を直したときは、こちらに写し直す。template-base の `tools/template/changed_files.py` で、版のあいだに変わったファイルを出せる。
- 既存の違反は直した (`lab/proposals.py` の `validate` を小さな検査に分けた、など)。

[^base-proposal]: base-proposal

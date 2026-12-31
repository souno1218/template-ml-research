---
type: Experiment
title: "{{id}}: {{title}} の結果"
description: <何を比べ、何が分かったかを1文で。計算の後に書く。>
tags: []
generated: { by: "{{by}}", at: "{{at}}" }
sources:
  - id: summary
    resource: ../../experiments/{{stem}}/results/summary.md
    title: "{{id}} の結果の集計 (scripts/collect.py)"
  - id: card
    resource: ../../experiments/{{stem}}/results/card.md
    title: "{{id}} の比較の 1 枚 (scripts/compare.py)"
---

# 対応する提案

[Proposal](../proposals/{{stem}}.md)

# 結果

<比較の 1 枚から、判定に使う数字だけを 95% 区間つきで写す。>[^card][^summary]

| 案 | 判定 | 差 (95% 区間) | 重さ |
|---|---|---|---|
| <案> | <上回る / ほぼ同じ / 劣る / まだ分からない> | <値> | <軽い / 同じ / 重い> |

# 予測との比較

<Proposal の「予測」と比べて、当たったか外れたか。外れた理由の見立て。>

# 考察

<結果から言えること。言えないこと。>

# 人間に選んでもらうこと

<案ごとに書く。人間が選んだら、選んだものと理由を Decision に写す。>

| 案 | 減った部品 | 増えた部品 | AI のおすすめ | 理由 | 分かっていないこと |
|---|---|---|---|---|---|
| <案> | <> | <> | <採用 / 仮採用 / 計算を足す / 不採用 / 保留> | <> | <> |

[^summary]: {{id}} の結果の集計
[^card]: {{id}} の比較の 1 枚

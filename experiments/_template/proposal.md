---
type: Proposal
title: "{{title}}"
description: <この施策で何を試し、何を確かめるかを1文で。>
tags: []
status: draft
generated: { by: "{{by}}", at: "{{at}}" }
id: {{id}}
state: proposed
kind: {{kind}}
question: {{question}}
branch: {{branch}}
rules_version: {{rules_version}}
data: {{data}}
metric: {{metric}}
tolerance: {{tolerance}}
baseline: experiments/{{stem}}/configs/baseline.toml
variants: [baseline]
tier: screen
---

# 要約

<人間が最初に読むところ。スマートフォンで読める 10 行まで。何を試すか、なぜか、費用 (時間とマシン)、人間に決めてほしいこと。>

# 問いと仮説

<どの問いに答えるか。何が起きると考えるか。根拠にした過去の結果を、Experiment や Decision へのリンクで引く。
同じ案が「試して採用しなかったこと」(proposals/index.md) にあれば、その判定の理由に答える。>

# 変えること

<基準線から変えるのは何か。案ごとに書く。>

| 案 | 変えること |
|---|---|
| <baseline> | <基準線そのもの> |

# 予測

<計算の前に、結果の見込みを数字の範囲で書く (例: 案 A は基準線より +1〜3 ポイント)。
差が出ない場合の解釈と、予測が外れたときに次にすることも書く。>

# 判断の目安

<metric (判定に使う指標) と tolerance (許す悪化の幅) を選んだ理由。どんな結果なら何を勧めるか。
決めるのは人間で、これは自動の合否ではない。>

# 予算

<段階 (smoke / screen / confirm)、見込みの計算時間、マシン。
この件数と seed で見分けられる差 (似た施策の結果があれば uv run scripts/compare.py E0001 --plan)。>

# 中止の条件

<途中で止める条件。>

# 変更

<承認後に計画を変えたときだけ、日付つきで追記する。物差しを変えたら、結果は「探索」として扱う。>

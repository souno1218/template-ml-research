# 施策の進め方

施策は、**計算をして比べ、採否を決める**ための単位。ID・ブランチ・Proposal・Experiment・判定を必ず持つ。

| 変えるもの | 手続き |
|---|---|
| 計算をして比べるもの | 施策 (この文書) |
| 誤字、不具合の修正、道具の改良 (評価の値が変わらないもの) | PR だけ。人間のマージが承認になる |
| 物差し (`bench/ruler.toml`) | 人間の了承と Decision (`evaluation.md` 3 節) |
| ルール (`docs/rules/`) | PR と Decision。モデルの施策と混ぜない。中身を変えたら `VERSION` を 1 つ上げる |

```
提案 (proposed) → 承認 (approved) → 実行 (running) → 判定 (adopted / provisional / rejected / parked)
```

| 置き場所 | 中身 |
|---|---|
| `.okf/proposals/Exxxx-<slug>.md` | 提案。施策の状態 (`state`) はここの frontmatter に書く |
| `.okf/experiments/Exxxx-<slug>.md` | 結果・予測との比較・考察・人間に選んでもらう材料 |
| `.okf/decisions/Exxxx-<slug>.md` | 人間が選んだ判定と理由 |
| `experiments/Exxxx-<slug>/` | `configs/` (案ごとの設定)、`code/` (試作)、`sweep.toml`、`results/` (集計) |

## 1. 提案

```bash
uv run scripts/new_experiment.py --title "学習率を上げる" --slug larger-lr \
    --kind model --question Q1 --by <tool>/<model>
```

ブランチ `exp/E0001-larger-lr` に切り替わり、上の 3 つ (Decision 以外) がテンプレートから作られる
(今のブランチで進めるなら `--no-branch`)。番号は全部のブランチから探す。重なったら CI が止めるので、`scripts/renumber.py` で振り直す。
Proposal の frontmatter と本文を埋める。frontmatter と見出しはテストで検査する (`src/project_name/lab/proposals.py`)。

| 項目 | 内容 |
|---|---|
| `state` | `proposed` / `approved` / `running` / `adopted` / `provisional` / `rejected` / `parked` |
| `status` (OKF) | `state` が `proposed` の間は `draft`、それ以外は `stable` |
| `kind` | `model` (モデル・学習・推論の変更) / `bench` (評価データを作り、基準線を測る) / `infra` (速さや再現性など、道具の計算) |
| `question` | `.okf/questions/` の問いの番号 (`Q1` など)。`infra` は `"-"` |
| `branch` | 施策を進めるブランチの実際の名前 |
| `rules_version` | 提案を書いたときの `docs/rules/VERSION`。施策は、この版のまま終えてよい |
| `data`・`metric`・`tolerance` | 評価データの版、判定に使う指標、許す悪化の幅。`ruler.toml` から写る。`infra` は `"-"` |
| `baseline` | 比べる相手の設定 |
| `variants` | 並べる案の名前の一覧 (`experiments/<施策>/configs/<案>.toml` と対応) |
| `tier` | 目指す段階 (`smoke` / `screen` / `confirm`、`evaluation.md`) |

本文は、雛形の説明に沿って全部の見出しを埋める。人間が最初に読むのは「要約」なので、10 行までで費用と決めてほしいことまで書く。
書いたら commit・push し、Pull Request (base: main) を作る。PR の題は `E0001: <title>`。

## 2. 承認

人間が PR を読み、「承認」とコメントする。AI は `state: approved`、`status: stable` にして commit し、着手する。
承認の前に計算を回してよいのは `smoke` (動くかどうかの確認) だけ。

## 3. 実行

- 計算は `running.md` に従う。始めたら `state: running` にし、`.okf/status.md` の「実行中の計算」に書く。
- 結果が出たら `scripts/collect.py` で集計を `results/` に写し、`scripts/compare.py` で比較の 1 枚を作り、Experiment を書いて commit・push する。
- 途中で計画を変えるとき (案を足す、段階を上げる) は、Proposal の「変更」に日付つきで追記する。

## 4. 判定

**選ぶのは人間。** AI は Experiment の「人間に選んでもらうこと」に、案ごとの判定・重さ・増減した部品・おすすめ・分かっていないことを書き、
チャットか PR で、採用 / 仮採用 / 計算を足す / 不採用 / 保留 のどれにするかを聞く。ほぼ同じ性能なら、簡素なほうを勧める。
人間が選んだら、`state` を直し、選んだものと理由を Decision に書いて push する。Decision の `description` は判定を 1 文で書く
(`.okf/proposals/index.md` の「判定」の列に出る)。人間が PR をマージした時点で確定する。

| 判定 | 本体のコード | 要るもの |
|---|---|---|
| 採用 (`adopted`) | `src/project_name/` に移し、`.okf/architecture/` と `.okf/status.md` の基準線を直す | `confirm` 段階の結果 |
| 仮採用 (`provisional`) | 本体に入れてよい。設定で選ぶ形にし、本番の既定の設定は変えない。次の施策の基準線にする | `screen` 以上の結果 |
| 不採用 (`rejected`) | 入れない | — |
| 保留 (`parked`) | 入れない | 保留の理由と、再開の条件 |

- どの判定でも、記録 (Proposal / Experiment / Decision / results / `code/`) は main に残す。
- 仮採用で積んだものを本採用にするときは、部品を 1 つずつ外した案も並べ、効いていないものを落とす。
- マージしたらブランチを消す。不採用・保留は、先に `archive/Exxxx` のタグを付ける。

## 5. 1 つの施策に複数の案を並べる

- 同じ問いに対する候補 (組み合わせも含む) は、1 つの施策の中の案として並べる。ブランチは分けない。判定は案ごとに出す。
- 案ごとに `configs/<案>.toml` を 1 つ置き (基準線を `inherit` し、違うところだけ書く)、`sweep.toml` に案と seed を書く。
- 施策を分けるのは、問いや仮説が別で、採否が互いに独立に決まるとき。

## 6. 棚卸し

計算をした施策が 5 件判定されるごとに、AI が `experiments/_template/review.md` を `.okf/decisions/review-<番号>.md` に写して書き、人間と相談する
(前の棚卸しからの件数は SessionStart の表示に出る)。ゴールとの距離、手を付けていない問い、外せそうなもの、次にすること・やめることを決める。

## 7. 別のプロジェクトから持ち込むとき

別のプロジェクトでの結果は、Proposal の「問いと仮説」に書くだけにする。採用の判断は、このリポジトリの評価でだけ行う。

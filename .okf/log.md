# 知識ベースの履歴

## 2027-01-01

* **Decision**: [途中経過の画面は、計算する側で作った部品を並べるだけにする](decisions/live-monitor.md)。ルールを v7 にした。仕組みは [途中経過の画面](architecture/monitor.md)。
* **Update**: 公開の表データで施策を 2 つ回し、見つけた問題を直した (名前の付け替え、比較の速さと見せ方、同時に回すときの CPU の取り合い)。ルールは変えていない。

## 2026-12-31

* **Decision**: [GitHub に置けないデータと、分割の漏れを扱う](decisions/data-handling.md)。ルールを v6 にした。
* **Decision**: [物差しは途中で変えてよいことにし、採否は人間が選ぶ](decisions/rulers-and-human-choice.md)。ルールを v5 にした。
* **Proposal**: [物差しを変えやすくし、人間が選び、監視を問題ごとに変えられる枠組みにする](proposals/flexible-framework.md)。先に使った研究で困ったことを直す設計 (実装はまだ)。

## 2026-12-05

* **Decision**: [template-base のコードの検査とレビュー観点を、本体にかける](decisions/adopt-quality-checks.md)。ルールを v4 にした。

## 2026-11-25

* **Decision**: [AI への指示の本文を AGENTS.md に書き、CLAUDE.md はそれを読み込むだけにする](decisions/agents-md-as-entry.md)。ルールを v3 にした。

## 2026-11-22

* **Decision**: [長い計算は pueue で回し、人間に渡すのは 1 行にする](decisions/run-long-jobs-with-pueue.md)。tmux をやめ、ルールを v2 にした。
* **Decision**: [AI 駆動研究の汎用の枠組みを入れる](decisions/adopt-research-framework.md)。施策の流れ、評価の凍結、実行の強制、hooks を標準にした。
* **Creation**: Question と Status の type、[今どこにいるか](status.md)、[計算に使うマシン](architecture/machines.md) を足した。
* **Creation**: OKF v0.3 のバンドルを初期化し、[OKF の採用](decisions/adopt-okf.md)を記録した。

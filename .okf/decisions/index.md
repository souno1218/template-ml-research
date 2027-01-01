# Decision

`uv run scripts/index.py` が作る (手で編集しない)。

* [OKF を知識ドキュメントの標準にする](adopt-okf.md) - 知識ドキュメントを Open Knowledge Format v0.3 のバンドルとして .okf/ に置く判断。
* [template-base のコードの検査とレビュー観点を、本体にかける](adopt-quality-checks.md) - template-base の検査 (check.py・guard・変更した行のカバレッジ・ミューテーション・property-based テスト) とレビュー観点を写し、本体 (src/project_name/) とテストにかけ、施策の試作にはかけないとする判断。
* [AI 駆動研究の汎用の枠組みを入れる](adopt-research-framework.md) - 先の研究で育てた施策の流れ・評価の凍結・実行の強制・hooks を、PyTorch の研究に共通の枠組みとしてテンプレートに入れ、Question と Status の type を足す判断。
* [AI への指示の本文を AGENTS.md に書き、CLAUDE.md はそれを読み込むだけにする](agents-md-as-entry.md) - Claude 以外の AI ツールでも同じ規約を読めるよう、入口の文書の本文を AGENTS.md に置き、CLAUDE.md は @AGENTS.md の 1 行にする判断。
* [GitHub に置けないデータと、分割の漏れを扱う](data-handling.md) - 評価データをリポジトリの外に置けるようにし、出せない列は記録から外し、分割の重なりと時間の逆転を計算の前に調べ、PyTorch なしでも動くようにする判断。ルールを v6 にした。
* [途中経過の画面は、計算する側で作った部品を並べるだけにする](live-monitor.md) - 計算中の様子をスマートフォンでも見られるようにし、問題ごとの画面と警告は watch.py の関数 1 つで増やせるようにする判断。ルールを v7 にした。
* [物差しは途中で変えてよいことにし、採否は人間が選ぶ](rulers-and-human-choice.md) - 固定するのは評価データだけにして指標と物差しを分け、採否は比較の 1 枚を見て人間が選び、仮採用・軽い手続き・棚卸しを足す判断。ルールを v5 にした。
* [長い計算は pueue で回し、人間に渡すのは 1 行にする](run-long-jobs-with-pueue.md) - 人間のマシンでの長い計算を tmux ではなく pueue のタスクとして回し、commit の照合から結果の push までを scripts/launch.py の 1 行にまとめる判断。

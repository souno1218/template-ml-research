# プロジェクト名

<このプロジェクトの目的を1〜2文で>

AI エージェント (Claude Code、Codex など) が実装・実験・記録の主体となって進める、機械学習の研究用テンプレートです。PyTorch のモデルにも、表のデータの軽いモデルにも使えます。
AI への指示の入口は [AGENTS.md](AGENTS.md) (`CLAUDE.md` はこれを読み込むだけ)、運用ルールは [docs/rules/](docs/rules/) にあります。

## セットアップ

最初に、名前を付け替えます (パッケージの名前、import、文書、この README の題をまとめて直します)。

```bash
uv run --no-project python scripts/rename_project.py my-project
```

```bash
uv sync
uv run pre-commit install
```

PyTorch を使わないなら、`pyproject.toml` の `default-groups` から `"torch"` を外し、次の 4 つを消して `uv sync` をやり直します
(テストのファイルを消すので、この commit には人間が `Quality-Ack: PyTorch を使わない` の行を付けます)。

```bash
git rm src/project_name/utils.py src/project_name/torch_jobs.py configs/base/example_torch.toml tests/test_utils.py
```

## 研究の流れ

1. 問いを `.okf/questions/` に書き、評価データを `bench/data/v1/` に (`bench/_template/` を写す)、物差し (ゴールと、今の指標) を `bench/ruler.toml` に置く。
   最初の施策では、物差しの了承と施策の承認を 1 回でまとめて聞いてよい (Proposal の要約に、指標と許す幅を書く)。
2. 施策を提案する: `uv run scripts/new_experiment.py --title "..." --slug ... --kind model --question Q1 --by <tool>/<model>`。
   Proposal (要約・仮説・予測・判断の目安・予算) を書いて PR を作り、人間が「承認」とコメントする。
3. 実装して回す: `uv run scripts/sweep.py experiments/E0001-*/sweep.toml` (push 済みの commit からだけ動く)。途中の様子は、下の画面で見られる。
4. 集計して比べる: `uv run scripts/collect.py E0001`、`uv run scripts/compare.py E0001` (比較の 1 枚)、Experiment を書く。
5. 人間が、採用 / 仮採用 / 計算を足す / 不採用 / 保留 を選ぶ。AI が Decision に書き、PR のマージで確定する。どの判定でも記録は main に残す。
6. 5 件ごとに、ゴールに近づいているかを棚卸しする。

物差しは、途中で変えてよい。`uv run scripts/rescore.py --metric <指標> --tolerance <幅>` が、過去の結果を再学習なしで計算し直す。
誤字や道具の修正は、施策にせず PR だけで済ませる。

詳しくは [docs/rules/lifecycle.md](docs/rules/lifecycle.md)。

## 途中経過を画面で見る (使いたいときだけ)

計算中の学習曲線・残り時間・警告・問題ごとの画面を、スマートフォンでも見られます。画面を出すマシンで、1 回だけ次を動かします。

```bash
uv run --no-project tools/monitor/install.py --vpn
```

表示された 1 行を計算するマシンに貼ると、次に `scripts/launch.py` で始めた計算から出ます。
1 台で両方を兼ねるときは `--vpn` を外します。止まったときの通知もほしければ `--ntfy` を付けます。

見たいものは問題ごとに違うので、[src/project_name/watch.py](src/project_name/watch.py) に関数を足して増やします (HTML は触りません)。
仕組みと直し方は [.okf/architecture/monitor.md](.okf/architecture/monitor.md) にあります。

## 持続可能性のための仕組み

| 仕組み | 何を防ぐか | どこで |
|---|---|---|
| 評価データの版とハッシュ | AI や人がデータを変えて数字を良く見せる | `bench/data/`、`lab/data.py`、テスト、`run.py`、hooks |
| 分割の検査と「使える時刻」の表 | 学習と評価の重なり、未来の情報の混入 | `lab/splits.py`、`run.py`、テスト、版の `README.md` |
| 置き場所の分離と混入の検査 | GitHub に置けないデータや正解の公開 | `data.toml` の `store`・`private`、`scripts/check_data.py` (commit・push・CI) |
| 1 件ごとの記録と、物差しの記録 | 指標を変えるたびの測り直し、結果を見てからの指標選び | `lab/samples.py`、`eval/metrics.py`、`bench/ruler.toml`、`compare.py` の「探索」 |
| 封印した分割 | 何度も選ぶうちに、評価データにだけ合ってしまう | `data.toml` の `role`、`bench/holdout-log.md` |
| 比較の 1 枚 (差・重さ・おすすめ) | 指標だけで決め、簡素な案を落とす | `scripts/compare.py`、人間の選択 |
| push 済みの commit からだけ実行 | 再現できない結果 | `scripts/run.py` |
| 人間に渡すのは 1 行 (pueue のタスク) | 貼り間違い、結果の push 忘れ | `scripts/launch.py` |
| 実行の記録 (`runs/<run_id>/meta.json`) | どの commit・seed・環境の数字か分からない | `scripts/run.py`、`collect.py` |
| 事前登録 (予測と判断の目安) | 結果を見てからの解釈の後付け | Proposal、テスト |
| 試して採用しなかったことの一覧 | 同じ失敗を繰り返す | `.okf/proposals/index.md` (自動生成) |
| ルールの版と検査 | どのルールで進めたか分からない、文書の形が崩れる | `docs/rules/VERSION`、`tests/test_rules.py` |
| コードの検査 (template-base から写したもの) | 名前・複雑さ・重複の悪化、テストの抜け、検査を弱める変更 | `tools/quality/`、`docs/rules/review/`、`docs/rules/code.md` |
| Claude Code の hooks | 評価・ルールの書き換え、main への push、取り返しのつかない git の操作、現在地の読み忘れ | `.claude/settings.json`、`scripts/hooks/` |
| 途中経過の画面と通知 | 固まった・落ちた計算に何時間も気づかない | `tools/monitor/`、`src/project_name/watch.py` |
| 現在地の表示 | チャットをまたいで文脈が消える | `.okf/status.md`、`scripts/hooks/session_start.py` (進行中の施策を全部のブランチから集める) |

## 開発

```bash
uv run --no-project python tools/quality/check.py                    # push までの検査 (pre-push と CI も同じ)
uv run --no-project python tools/quality/check.py --fix              # 整形などを直してから検査する
uv run --no-project python tools/quality/check.py --only-stage deep  # 変更した行のミューテーションテスト
```

検査の中身と、どこにかけるかは [docs/rules/code.md](docs/rules/code.md) にあります。

## ドキュメント

知識ドキュメント (問い・提案・実験・判断・設計・参照・現在地) は `.okf/` にあります (Open Knowledge Format v0.3)。
入口は [.okf/index.md](.okf/index.md)、書き方は [docs/rules/okf.md](docs/rules/okf.md)。

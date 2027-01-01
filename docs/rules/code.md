# コードの規約

## 構成

```
src/project_name/
  registry.py   差し込み口 (名前 → 実装)
  jobs.py       ジョブ (scripts/run.py が設定の [run] job で選ぶ)。example は仕組みの確認用 (表のデータ、numpy だけ)
  torch_jobs.py PyTorch を使うジョブ。example_torch は仕組みの確認用
  watch.py      途中経過の画面に出す、この問題だけの画面と警告。部品は lab/panels.py
  eval/         指標 (metrics.py)。施策のコードから分けて置く
  lab/          研究の道具 (Proposal の検査と索引、実行の記録、git の確認、評価データの照合と分割の検査、比較)。PyTorch は使わない
  utils.py      PyTorch のデバイス選択と seed 固定
scripts/        実行の入口 (run、sweep、launch、collect、compare、rescore、publish、fetch、new_experiment、renumber、index、progress、panels、check_data)
scripts/hooks/  Claude Code の hooks (.claude/settings.json から呼ぶ)
configs/        基準線などの共通の設定
bench/          評価データ (版ごと。_template は雛形) と物差し (ruler.toml)
experiments/    施策ごとの設定・試作・集計 (_template はテンプレート)
```

## 差し込み口 (registry)

差し替えうる部品は、名前で登録して設定ファイルから選ぶ。

```python
from project_name.registry import register


@register("model", "mlp")
class MLP(nn.Module): ...
```

- PyTorch を使う部品のモジュールは `registry.TORCH_MODULES` に書く (要るときだけ読み込む)。PyTorch を外す手順は README にある。
- CSV・npz・jsonl 以外の評価データは、読み方を `@register("reader", ".parquet")` の形で足す (`lab/tables.py`)。
- 決まっている種類は `registry.KINDS`。種類や差し込み口を足すのは、PR だけでよい。
- 施策の試作は `experiments/Exxxx-*/code/` に置き、同じ `register` で登録する。設定ファイルの `[run] plugins` にそのディレクトリを書くと、実行時に読み込まれる。**試作のために `src/project_name/` を書き換えない。**

## ジョブ

`job(cfg: dict, run_dir: Path, seed: int) -> None`。`metrics.json` を必ず書く。評価をするジョブは `lab.samples.write_samples` で 1 件ごとの記録も書く。
長いジョブは `lab.progress.ProgressWriter` で進み具合を、`lab.curves.log_metrics` で学習曲線を書く。

## 検査

検査はすべて `tools/quality/check.py` が回す (template-base の検査を写したもの)。pre-commit・pre-push・CI でも同じものが動く。
最初に `uv run pre-commit install` で、commit・commit message・push のフックを入れる。

```bash
uv run --no-project python tools/quality/check.py                    # push までの検査 (lint・整形・型・重複・テスト・変更した行のカバレッジ)
uv run --no-project python tools/quality/check.py --fix              # 整形などを直してから検査する
uv run --no-project python tools/quality/check.py --only-stage deep  # 変更した行のミューテーションテスト (遅いので手で回す)
```

- どこにかけるか:
  - 本体 (`src/project_name/`) とテスト: すべての検査。ruff の厳しいルール (命名・複雑さ・引数の多さなど) もかかる。
  - 実行の入口 (`scripts/`): ruff の基本のルールだけ。
  - 施策の試作 (`experiments/`): ruff の基本のルールだけ。
  - カバレッジとミューテーションテスト: 本体だけを測る。
- 変更した行のカバレッジは 90% 以上 (比べる branch は `origin/main`)。既存のコードの未テストの行は問わない。
- `[mutation] <ファイル>:<行> 生き残った` は、コードを変えてもテストが落ちなかった箇所。その変異を見つけるテストを足す。
- コードを書く前に、レビュー観点 (`docs/rules/review/common.md` と `python.md`) を読み、それに沿って書く。

## 検査を弱めない

検査に通らないときは、コードを直す。検査のほうを弱めない。`tools/quality/guard.py` が commit ごとに次を見つけて止める。

- **抑制コメントには理由を書く。** `# noqa`・`# ty: ignore`・`# pragma: no cover` などは、ルールを指定し、同じ行に ` -- 理由` を書く (例: `import torch  # noqa: PLC0415 -- 読み込みが遅いので使うときだけ読む`)。テストを飛ばすときは `reason=` か ` -- 理由` を書く。理由のない抑制は、どうしても通らない。
- **検査の設定を弱めない・テストを減らさない。** 次の変更には、commit message に `Quality-Ack: <理由>` の行が要る。
  - `tools/quality/`・`tools/okf/`・`.pre-commit-config.yaml`・CI・`.jscpd.json` の修正や削除
  - `pyproject.toml` の ruff・ty・pytest・coverage・mutmut の設定を弱める変更
  - テストのファイルの削除や、テストを減らす変更
- **AI は `Quality-Ack` を自分で書かない。** 必要なときは、どの変更がなぜ必要かを説明して、人間に commit してもらうか、その commit について明示的な許可をもらう。施策の承認は、個々の `Quality-Ack` の許可にはならない。

## 規約

- 文書とコメントは日本語。
- テンソルを扱う関数の docstring には、引数と戻り値の shape を batch 込みで書く (例: `x: (batch, seq, d_model)`)。
- 新しい部品には、少なくとも「形が保たれる」「並べ替えに等変 (該当する場合)」「パディングが漏れない (該当する場合)」のテストを付ける。形や値の範囲を変えて確かめるときは、Hypothesis (`@given`) で入力を生成する。
- 乱数は seed を引数で受け取り、グローバルな状態に頼らない。
- 値が発散しうる計算 (exp など) は、発散した値を計算グラフに入れない (loss の重みが 0 でも勾配が NaN になる)。

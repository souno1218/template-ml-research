# 評価

- `data/<版>/`: 評価データと `data.toml` (分割ごとのファイルと sha256)。書式は `src/project_name/lab/data.py`。一度 commit した版は変えない。
- `_template/`: 新しい版の雛形 (`data.toml` と、出どころ・分け方・使える時刻を書く `README.md`)。
- `ruler.toml`: 物差し (今どの指標で選ぶか)。人間の了承で変える。
- `holdout-log.md`: 封印した分割を開けた記録 (`scripts/collect.py` が書く)。

指標は `src/project_name/eval/metrics.py`、手順は `docs/rules/evaluation.md` にある。

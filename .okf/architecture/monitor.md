---
type: Architecture
title: 途中経過の画面
description: 計算中の学習曲線・進み具合・警告・問題ごとの画面を、スマートフォンでも見られるようにする仕組みの構成と、入れ方・増やし方・止まったときの直し方。
tags: [monitor, running]
generated: { by: "claude/claude-code", at: "2027-01-01T00:30:00Z" }
sources:
  - id: decision
    resource: /decisions/live-monitor.md
    title: 途中経過の画面は、計算する側で作った部品を並べるだけにする
---

# 構成

「計算する側」と「見る側」は役割の名前で、同じ 1 台でも、別の 2 台でもよい。

```
計算する側                                                 見る側
ジョブ ─ log_metrics() ─▶ curve.jsonl ──┐
        ProgressWriter ─▶ progress.json ─┤ send.py ─HTTP─▶ server.py ─▶ 画面 (page.html)
watch.py ─ scripts/panels.py ─▶ panels.json ┘                 └─▶ alarm.py ─▶ 通知
```

| ファイル | 役割 |
|---|---|
| `src/project_name/watch.py` | **問題ごとの画面と警告。書き換えるのはここだけ** |
| `src/project_name/lab/panels.py` | 画面の部品 (`line`・`bars`・`stack`・`table`・`stat`・`cards`・`image`・`text`) |
| `src/project_name/lab/curves.py` | 学習曲線の記録 `log_metrics` |
| `tools/monitor/send.py` | 送信。`scripts/launch.py` が、宛先の設定があるときだけ一緒に起動する |
| `tools/monitor/server.py`・`store.py`・`alarm.py`・`page.html` | 受信と保存、見張りと通知、画面。標準ライブラリだけで動き、研究のコードを読まない |
| `tools/monitor/install.py` | 見る側の登録 (Mac は launchd、Linux は systemd) |

計算と送信は別のプロセスで、送信は `runs/` を読むだけ。送信・サーバー・画面のコードのどれが壊れても、計算は同じ結果になる (`tests/test_flow.py`)。

# 入れ方

1. 見る側で 1 回動かす。`--vpn` は Tailscale などの番号を探す。1 台で使うなら何も付けない。`--ntfy` を付けると通知も出る。

   ```bash
   uv run --no-project tools/monitor/install.py --vpn --ntfy
   ```

2. 表示された 1 行を、計算する側に貼る (宛先を `~/.config/ml-research/monitor.toml` に書く)。
3. 表示された番号をブラウザで開く。次に `launch.py` で計算を始めると、自動で出る。

`launch.py` を使わない計算は、`uv run tools/monitor/send.py` を動かしている間だけ送られる。

# 画面を増やす

`watch.py` に関数を 1 つ足す。施策だけで使うなら、施策の `code/` に書く。マージしなくても、その施策の計算から出る。

```python
@panel("月ごとの正解率", when="eval")
def by_month(run: Run) -> Block | None:
    return bars(x=months, y={"今回": now, "基準線": base}, unit="%")


@alert("検証の loss が上がり続けている")
def overfit(run: Run) -> bool: ...
```

- `uv run scripts/panels.py runs/<run_id>` で、計算を待たずに試せる。
- `when="eval"` の画面は、評価が終わった run にだけ出る。封印した分割を開けた run には出ない。
- 画面を作るのは run の記録が変わったときだけで、優先度を下げて動く。60 秒を超えたら止める。100 万件の評価 (npz) で、10 個の画面を作るのに約 1 秒だった (4 コアの Linux)。
- 警告は画面に出て、1 つの run につき 1 回だけ通知される。採否の判断には使わない。

# 送るもの・送らないもの

- 送る: `meta.json`、進み具合、学習曲線、`metrics.json`、`panels.json`、ログ、比較の 1 枚、マシンの状態 (14 日以内のもの)。
- 送らない: 1 件ごとの記録、モデル、封印した分割の比較。ただし `watch.py` の画面に入れた値は送られる。
- サーバーに合言葉はない。見るのも送るのも、つながる人なら誰でもできる。自分だけの VPN や家の中でだけ使い、インターネットに直接出さない。
- ntfy の通知には、プロジェクトの名前・施策の ID・警告の文が入り、外のサービスを通る。

# 知らせること

| こと | いつ |
|---|---|
| 連絡が途切れた | 計算中なのに、送信が 15 分届かない |
| 固まった疑い | 送信は届くのに、進み具合も曲線もログも 15 分変わらない (`ProgressWriter` を使うジョブだけ) |
| 失敗・全部終わった | `launch.py` の段階が終わったとき |
| `watch.py` の警告と、loss の NaN・急な跳ね上がり | 出たとき |

15 分は、設定 `~/.config/ml-research/monitor-server.toml` の `quiet_minutes` で変える。通知の送り先を足すときは、`alarm.py` の `NOTIFIERS` に関数を 1 つ足す。

# 直し方

| 困ったこと | すること |
|---|---|
| 画面が開かない | 見る側で `~/.local/share/ml-research-monitor/server.log` を見て、`install.py` をもう一度動かす |
| 計算が出てこない | 計算する側で `runs/_launch/*.send.log` を見る。`uv run tools/monitor/send.py --once` で試す |
| 「この画面を作れなかった」と出る | `uv run scripts/panels.py runs/<run_id>` で理由と場所を見る |
| サーバーを新しくしたい | `git pull` してから `install.py` をもう一度動かす (設定と記録は残る) |
| 外したい (Mac) | `launchctl bootout gui/$(id -u)/ml-research-monitor` の後、`~/Library/LaunchAgents/ml-research-monitor.plist` を消す |
| 外したい (Linux) | `systemctl --user disable --now ml-research-monitor` |

サーバーが止まっていた間の分は、戻ったときに届く。計算が終わってから 10 分たっても届かなかった分は、次の計算のときに届く。

# まだ試していないこと

- 本物の launchd と systemd での登録・自動の起動し直し (テストでは偽物に置き換えた)。
- Mac、WSL、GPU のあるマシンでの送信。
- ntfy の本物の通知。

Linux では、ログアウトするとサーバーも止まることがある。そのときは `loginctl enable-linger` を 1 回動かす。

# 関係する判断

[途中経過の画面は、計算する側で作った部品を並べるだけにする](../decisions/live-monitor.md)[^decision]

[^decision]: 途中経過の画面は、計算する側で作った部品を並べるだけにする

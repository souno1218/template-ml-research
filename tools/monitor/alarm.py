"""途切れ・固まり・失敗・終わりと、watch.py の警告を見張り、1 つのことにつき 1 回だけ知らせる。

通知の送り先は NOTIFIERS から選ぶ。
別の送り先を足すには、設定と文を受け取る関数を 1 つ書いて登録する。
"""

from __future__ import annotations

import datetime as dt
import json
import time
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any

from store import Store, read_json

CHECK_SEC = 30.0
ASLEEP_SEC = 300.0  # 見張りがこれだけ空いたら、見る側のマシンが眠っていたとみなす
RECENT_SEC = (
    3600.0  # 終わってからこれより長い run の警告は知らせない (初めてつないだときに溜まらないように)
)


def ntfy(config: Mapping[str, Any], text: str) -> None:
    """https://ntfy.sh/<長い名前> に送る。

    名前を知っている人は誰でも読めるので、推測できない名前にする。
    """
    request = urllib.request.Request(str(config["url"]), text.encode())
    urllib.request.urlopen(request, timeout=20).close()


def silent(config: Mapping[str, Any], text: str) -> None:
    """知らせない (画面には出る)。"""


NOTIFIERS: dict[str, Callable[[Mapping[str, Any], str], None]] = {"none": silent, "ntfy": ntfy}


class Alarm:
    def __init__(self, store: Store, notify: Mapping[str, Any], quiet_sec: float):
        self.store, self.notify, self.quiet_sec = store, notify, quiet_sec
        self.send = NOTIFIERS[str(notify.get("kind", "none"))]
        self.path = store.data / "notified.json"
        self.done: dict[str, str] = read_json(self.path)
        self.last = self.since = time.time()  # since より前の沈黙は数えない

    def found(self, now: float) -> dict[str, tuple[str, str]]:
        """今起きていること: 印 → (種類, 文)。"""
        out, hosts = {}, set()
        for x in self.store.launches():
            if x["seen"] is None:
                continue  # 順番待ち、または送信なし
            # 途切れと固まりは、マシンごとに一番新しい計算だけを見る
            is_newest = x.get("host") not in hosts
            hosts.add(x.get("host"))
            result = self._launch(x, now, is_newest)
            if result is not None:
                out[f"{x['project']}/{x['name']}"] = result
        for run in self.store.runs():
            if run["status"] == "running" or _is_recent(run["finished"], now):
                label = f"{run['project']} {run['experiment']} {run['variant']} s{run['seed']}"
                for a in self.store.alerts(run["id"]):
                    out[f"{run['id']} {a['name']}"] = ("alert", f"{label}: {a['text']}")
        return out

    def _launch(self, x: dict[str, Any], now: float, is_newest: bool) -> tuple[str, str] | None:
        label, state = f"{x['project']} {x.get('experiment')}", x.get("state")
        if state == "failed":
            return "failed", f"{label}: 失敗した ({x.get('phase')})"
        if state == "ok":
            return "ok", f"{label}: 全部終わった"
        if state != "running" or not is_newest:
            return None
        if now - max(x["seen"], self.since) > self.quiet_sec:
            return "silent", f"{label}: 連絡が途切れた (マシンが止まったか、通信が切れた)"
        if x.get("phase") == "sweep" and self._is_stuck(x, now):
            return "stuck", f"{label}: 計算が固まった疑い (進み具合が止まっている)"
        return None

    def _is_stuck(self, x: dict[str, Any], now: float) -> bool:
        """進み具合を書く run が動いているのに、どのファイルも変わらないか。"""
        key = (x["project"], x.get("experiment"), x.get("commit"))
        mine = [r for r in self.store.runs() if (r["project"], r["experiment"], r["commit"]) == key]
        running = [r["id"] for r in mine if r["status"] == "running"]
        if not any(self.store.has_progress(r) for r in running):
            return False  # 進み具合を書かないジョブでは、固まったかどうか分からない
        times = [self.store.last_activity(r["id"]) for r in mine]
        return now - max(*times, self.since, x["path"].stat().st_mtime) > self.quiet_sec

    def check(self, now: float | None = None) -> list[str]:
        """新しく起きたことを知らせ、その文を返す。"""
        now = time.time() if now is None else now
        if now - self.last > ASLEEP_SEC:
            self.since = now  # 眠っていた間に届かなかったのは当たり前
        self.last = now
        found = self.found(now)
        new = {k: v for k, v in found.items() if self.done.get(k) != v[0]}
        for key, (kind, _) in new.items():
            self.done[key] = kind
        for key in [k for k, v in self.done.items() if v in ("silent", "stuck")]:
            if key not in found:
                del self.done[key]  # 直ったら、次に起きたときにまた知らせる
        self.path.write_text(json.dumps(self.done, ensure_ascii=False))
        texts = [text for _, text in new.values()]
        for text in texts:
            self._notify(text)
        return texts

    def _notify(self, text: str) -> None:
        print(f"{dt.datetime.now():%m-%d %H:%M:%S} 通知: {text}", flush=True)
        try:
            self.send(self.notify, text)
        except OSError as e:
            print(f"通知を送れなかった: {e}", flush=True)

    def loop(self) -> None:
        while True:
            try:
                self.check()
            except Exception as e:
                # 見張りは止めない
                print(f"見張りの誤り: {type(e).__name__}: {e}", flush=True)
            time.sleep(CHECK_SEC)


def _is_recent(finished: str | None, now: float) -> bool:
    return (
        finished is not None and now - dt.datetime.fromisoformat(finished).timestamp() < RECENT_SEC
    )

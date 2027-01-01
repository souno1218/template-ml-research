"""計算の途中経過を受け取り、画面を出し、止まったら知らせるサーバー。見る側のマシンで動かす。

標準ライブラリだけで動き、研究のコードは使わない。
1 つのサーバーで、複数のプロジェクトをまとめて見られる。
登録は install.py、仕組みは .okf/architecture/monitor.md。

設定 (~/.config/ml-research/monitor-server.toml):

    host = "127.0.0.1"      # ここだけで待ち受ける。ほかのマシンから使うなら、このマシンの番号
    port = 8787
    data = "~/.local/share/ml-research-monitor/data"
    quiet_minutes = 15      # 送信や進み具合がこれだけ途切れたら知らせる

    [notify]
    kind = "ntfy"           # または "none"
    url = "https://ntfy.sh/<長い名前>"

見るのにも送るのにも、合言葉は要らない。信用できるネットワーク (自分だけの VPN、家の中) でだけ使う。
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import threading
import time
import tomllib
import urllib.parse
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from alarm import Alarm  # noqa: E402 -- どこに写しても動くように、隣のファイルを読む
from store import Store  # noqa: E402 -- 同上

CONFIG = "~/.config/ml-research/monitor-server.toml"
MAX_BODY_BYTES = 8 * 1024 * 1024
MAX_RUNS = 200
HOST_NAME = re.compile(r"[\d.]+|\[[\da-f:]+\]|[a-z0-9-]+|[a-z0-9.-]+\.(?:local|ts\.net)")
POLICY = "default-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'"


def is_allowed_host(host: str) -> bool:
    """Host の見出しが、番号か、家や VPN の中の名前か。

    ほかのサイトが自分の名前をこのマシンに向け、ブラウザ越しに読むのを防ぐ。
    """
    return HOST_NAME.fullmatch(re.sub(r":\d+$", "", host.lower())) is not None


class Handler(BaseHTTPRequestHandler):
    store: Store
    quiet_sec: float
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        """画面を開くたびの記録は残さない。"""

    def reply(self, code: int, body: bytes, kind: str = "application/json") -> None:
        self.send_response(code)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", POLICY)
        self.end_headers()
        self.wfile.write(body)

    def reply_json(self, data: Any, code: int = 200) -> None:
        text = json.dumps(finite(data), ensure_ascii=False, separators=(",", ":"))
        self.reply(code, text.encode())

    def do_GET(self) -> None:
        self.handle_safely(self.get)

    def do_POST(self) -> None:
        self.handle_safely(self.post)

    def handle_safely(self, respond: Callable[[str, dict[str, str]], None]) -> None:
        url = urllib.parse.urlsplit(self.path)
        query = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
        try:
            if not is_allowed_host(self.headers.get("Host", "")):
                self.close_connection = True
                self.reply_json({"error": "この名前では開けない"}, 403)
                return
            respond(url.path, query)
        except (ValueError, KeyError, FileNotFoundError) as e:
            self.close_connection = True
            self.reply_json({"error": str(e)[:200]}, 400)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def get(self, path: str, query: dict[str, str]) -> None:
        if path == "/":
            self.reply(200, (HERE / "page.html").read_bytes(), "text/html")
        elif path == "/api/state":
            self.reply_json({"now": time.time(), "runs": self.store.runs()[:MAX_RUNS]})
        elif path == "/api/run":
            detail = self.store.detail(query["id"], query.get("panels", ""))
            self.reply_json({**detail, "quiet_sec": self.quiet_sec})
        elif path == "/api/curve":
            self.reply_json(self.store.curve(query["id"]))
        else:
            self.reply_json({"error": "ない"}, 404)

    def post(self, path: str, query: dict[str, str]) -> None:
        size = int(self.headers.get("Content-Length", 0))
        # ブラウザで開いた別のサイトは、この見出しを付けられない
        if self.headers.get("X-Monitor") != "1" or not 0 <= size <= MAX_BODY_BYTES:
            raise ValueError("送信の見出しがないか、大きすぎる")
        body = self.rfile.read(size)
        if path == "/api/sync":
            data = json.loads(body)
            self.reply_json({"need": self.store.sync(data["launch"], data["files"])})
        elif path == "/api/file":
            self.store.write(query["name"], int(query["offset"]), body, query.get("sha256", ""))
            self.reply_json({"ok": True})
        else:
            self.reply_json({"error": "ない"}, 404)


def finite(value: Any) -> Any:
    """NaN と無限大は JSON にないので null にする。"""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {k: finite(v) for k, v in value.items()}
    if isinstance(value, list):
        return [finite(v) for v in value]
    return value


def make_server(host: str, port: int, store: Store, quiet_sec: float) -> ThreadingHTTPServer:
    handler = type("BoundHandler", (Handler,), {"store": store, "quiet_sec": quiet_sec})
    server = ThreadingHTTPServer((host, port), handler)
    server.daemon_threads = True
    return server


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--config", type=Path, default=Path(CONFIG))
    config = tomllib.loads(ap.parse_args().config.expanduser().read_text())
    store = Store(Path(config["data"]).expanduser())
    quiet_sec = 60.0 * config.get("quiet_minutes", 15)
    # VPN がまだつながっていなければ、ここで失敗して終わる。launchd や systemd が起動し直す
    server = make_server(config["host"], int(config["port"]), store, quiet_sec)
    alarm = Alarm(store, config.get("notify", {}), quiet_sec)
    threading.Thread(target=alarm.loop, daemon=True).start()
    print(f"始めた: http://{config['host']}:{config['port']}/", flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)

"""計算の途中経過を、画面のサーバー (server.py) へ送る。計算する側のマシンで動かす。

scripts/launch.py が計算と一緒に起動する。runs/ のファイルを読むだけで、計算には触らない。
30 秒ごとに、サーバーが持っている量を聞いて足りない分だけを送るので、
サーバーが止まっていた間の分も後から届く。送れなくても計算は続く。

宛先は、リポジトリの外の ~/.config/ml-research/monitor.toml に書く
(なければ launch.py は送信を起動しない):

    url = "http://<画面のマシン>:8787"

launch.py を使わない計算は、手で送る:

    uv run tools/monitor/send.py            # 止めるまで送り続ける
    uv run tools/monitor/send.py --once     # 1 回だけ送る

送るのは、進み具合・学習曲線・ログ・数字・watch.py が作った画面・比較の 1 枚。
1 件ごとの記録と、封印した分割の比較は送らない。
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG = "~/.config/ml-research/monitor.toml"
CONFIG_ENV = "ML_RESEARCH_MONITOR"

INTERVAL_SEC = 30.0
FINAL_INTERVAL_SEC = 5.0
FINAL_RETRY_SEC = 600.0  # 計算が終わった後、届かなければこの時間だけ送り直す
RECENT_SEC = 14 * 86400  # これより古い run は送り直さない
CHUNK_BYTES = 4 * 1024 * 1024
PANEL_TIMEOUT_SEC = 60.0  # 1 本の run の画面を作るのに待つ時間
PANEL_BUDGET_SEC = 60.0  # 1 回の送信の前に、画面を作るのに使う時間
RUN_FILES = (
    "meta.json",
    "progress.json",
    "curve.jsonl",
    "metrics.json",
    "panels.json",
    "log.txt",
)
PANEL_INPUTS = ("meta.json", "curve.jsonl", "metrics.json")
GPU_FIELDS = ("utilization.gpu", "memory.used", "temperature.gpu", "power.draw")


def load_url() -> str | None:
    path = Path(os.environ.get(CONFIG_ENV) or CONFIG).expanduser()
    if not path.exists():
        return None
    return str(tomllib.loads(path.read_text())["url"]).rstrip("/")


def project_name(root: Path) -> str:
    """画面での、このリポジトリの名前。"""
    try:
        return str(tomllib.loads((root / "pyproject.toml").read_text())["project"]["name"])
    except (OSError, KeyError, tomllib.TOMLDecodeError):
        return root.name


def report(message: str) -> None:
    print(f"{dt.datetime.now():%m-%d %H:%M:%S} {message}", flush=True)


# ---- マシンの状態


def machine_state() -> dict[str, float]:
    """今の CPU・メモリ・GPU。分からないものは入れない。"""
    state = {"t": round(time.time()), "CPU (%)": 100 * os.getloadavg()[0] / (os.cpu_count() or 1)}
    return state | _memory() | _gpu()


def _memory() -> dict[str, float]:
    try:
        text = Path("/proc/meminfo").read_text()
    except OSError:  # Linux だけにある
        return {}
    kb = {k: int(v) for k, v in re.findall(r"^(\w+):\s+(\d+)", text, re.MULTILINE)}
    return {"メモリ (GB)": (kb["MemTotal"] - kb["MemAvailable"]) / 1024**2}


def _gpu() -> dict[str, float]:
    exe = shutil.which("nvidia-smi") or "/usr/lib/wsl/lib/nvidia-smi"
    query = [exe, f"--query-gpu={','.join(GPU_FIELDS)}", "--format=csv,noheader,nounits"]
    try:
        out = subprocess.run(query, capture_output=True, text=True, timeout=10, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    state = {}
    for i, line in enumerate(out.splitlines()):
        gpu = "GPU" if i == 0 else f"GPU{i + 1}"
        labels = (f"{gpu} (%)", f"{gpu} メモリ (MB)", f"{gpu} 温度 (℃)", f"{gpu} 電力 (W)")
        for label, value in zip(labels, line.split(","), strict=False):
            try:
                state[label] = float(value)
            except ValueError:  # 「[N/A]」など
                continue
    return state


# ---- 問題ごとの画面


def newest_input(root: Path, run_dir: Path) -> float:
    """画面の元になるファイルを、最後に書いた時刻。"""
    files = [run_dir / n for n in PANEL_INPUTS]
    files += [*run_dir.glob("per_sample.*"), *root.glob("src/*/watch.py")]
    return max((p.stat().st_mtime for p in files if p.exists()), default=0.0)


def make_panels(root: Path, run_dir: Path, timeout: float = PANEL_TIMEOUT_SEC) -> bool:
    """scripts/panels.py に画面を作らせる。元のファイルが変わっていなければ何もしない。

    計算と送信を巻き込まないように、別のプロセスで、優先度を下げ、CPU 1 つだけで動かす。
    落ちたときや時間切れのときは、その理由を画面に出す。
    """
    out = run_dir / "panels.json"
    if out.exists() and out.stat().st_mtime >= newest_input(root, run_dir):
        return False
    started = time.time()
    threads = dict.fromkeys(("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"), "1")
    command = ["nice", "-n", "10", sys.executable, str(root / "scripts" / "panels.py")]
    problem = None
    made_before = out.stat().st_mtime if out.exists() else 0.0
    try:
        done = subprocess.run(
            [*command, str(run_dir)],
            cwd=root,
            env={**os.environ, **threads, "CUDA_VISIBLE_DEVICES": ""},
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if not out.exists() or out.stat().st_mtime <= made_before:
            tail = done.stderr.strip().splitlines()[-1:]
            problem = f"画面を作るプロセスが落ちた (終了コード {done.returncode}) {''.join(tail)}"
    except subprocess.TimeoutExpired:
        problem = f"画面を作るのに {timeout:.0f} 秒より長くかかったので、止めた"
    if problem is not None:
        report(f"{run_dir.name}: {problem}")
        failed = {"panels": [{"title": "問題ごとの画面", "error": problem}], "alerts": []}
        tmp = out.with_suffix(".tmp")
        tmp.write_text(json.dumps(failed, ensure_ascii=False))
        os.replace(tmp, out)
    # 作っている間に元のファイルが変わったら、次の回に作り直す
    os.utime(out, (started, started))
    return True


# ---- 送信


class Sender:
    def __init__(self, url: str, root: Path):
        self.url, self.root, self.project = url, root, project_name(root)
        self.digests: dict[Path, tuple[tuple[int, int], str]] = {}
        # 家や VPN の中のマシンへ直接送る (環境変数のプロキシは使わない)
        self.open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open

    def run_dirs(self) -> list[Path]:
        """最近の run。新しい順 (動いている計算の画面を先に作る)。"""
        oldest = time.time() - RECENT_SEC
        metas = (self.root / "runs").glob("[0-9]*/meta.json")
        return sorted((m.parent for m in metas if m.stat().st_mtime > oldest), reverse=True)

    def files(self) -> dict[str, Path]:
        """送るファイル: サーバーでの名前 → 手元の場所。"""
        out = {
            f"runs/{d.name}/{name}": d / name
            for d in self.run_dirs()
            for name in RUN_FILES
            if (d / name).exists()
        }
        oldest = time.time() - RECENT_SEC
        for pattern in ("*.json", "*.machine.jsonl"):
            for p in (self.root / "runs" / "_launch").glob(pattern):
                if p.stat().st_mtime > oldest:
                    out[f"launch/{p.name}"] = p
        for p in (self.root / "experiments").glob("E*/results/card*.md"):
            if "holdout" not in p.name:
                out[f"cards/{p.parents[1].name.split('-')[0]}/{p.name}"] = p
        return {f"{self.project}/{name}": p for name, p in out.items()}

    def round(self, launch: str = "") -> None:
        """画面を作り、足りない分を送る。届かなければ OSError。

        launch: 計算中の launch の名前。その計算から連絡があったことを、サーバーが覚える。
        """
        started = time.time()
        for d in self.run_dirs():
            make_panels(self.root, d)
            if time.time() - started > PANEL_BUDGET_SEC:
                break  # 残りは次の回
        self.sync(launch)

    def sync(self, launch: str = "") -> int:
        """足りない分を送り、送ったファイルの数を返す。届かなければ OSError。"""
        files = self.files()
        have = {name: self._digest(p) for name, p in files.items()}
        body = {"launch": f"{self.project}/launch/{launch}.json" if launch else "", "files": have}
        need = self._post("/api/sync", json.dumps(body).encode())["need"]
        for name, start in need.items():
            self._send_file(name, files[name].read_bytes(), start)
        return len(need)

    def _send_file(self, name: str, data: bytes, start: int) -> None:
        if start > len(data):
            start = 0
        digest = hashlib.sha256(data).hexdigest()
        while True:
            end = min(start + CHUNK_BYTES, len(data))
            is_last = end == len(data)
            query = {"name": name, "offset": start, "sha256": digest if is_last else ""}
            self._post(f"/api/file?{urllib.parse.urlencode(query)}", data[start:end])
            start = end
            if is_last:
                return

    def _digest(self, path: Path) -> tuple[int, str]:
        st = path.stat()
        key = (st.st_size, st.st_mtime_ns)
        if path not in self.digests or self.digests[path][0] != key:
            self.digests[path] = (key, hashlib.sha256(path.read_bytes()).hexdigest())
        return key[0], self.digests[path][1]

    def _post(self, path: str, body: bytes) -> dict:
        request = urllib.request.Request(self.url + path, body, {"X-Monitor": "1"}, method="POST")
        with self.open(request, timeout=30) as reply:
            return json.loads(reply.read())


class Link:
    """送信の成否を、変わったときだけ記録する。"""

    def __init__(self, sender: Sender):
        self.sender, self.is_down = sender, False

    def round(self, launch: str = "") -> bool:
        try:
            self.sender.url = load_url() or self.sender.url  # 計算の途中で宛先を変えてもよい
            self.sender.round(launch)
        # 計算が終わるまで送信を続けたいので、何が起きても次の回に送り直す
        except Exception as e:
            if not self.is_down:
                report(f"送れなかった (計算は続く): {type(e).__name__}: {e}")
            self.is_down = True
            return False
        if self.is_down:
            report("また届くようになった")
        self.is_down = False
        return True


def is_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def launch_state(status: Path, parent: int) -> str:
    """launch.py の状態。終わりを書かずに消えていたら (止められた、落ちた)、stopped と書き足す。"""
    was_alive = is_alive(parent)  # 先に見る。終わりを書いてから消えるので、後で読めば必ず書いてある
    info = json.loads(status.read_text())
    if info["state"] == "running" and not was_alive:
        info |= {"state": "stopped", "updated": dt.datetime.now().isoformat(timespec="seconds")}
        tmp = status.with_suffix(".tmp")
        tmp.write_text(json.dumps(info, ensure_ascii=False, indent=1))
        os.replace(tmp, status)
    return info["state"]


def follow_launch(link: Link, status: Path, parent: int, interval: float, retry: float) -> int:
    """launch.py の計算が終わるまで送り、最後の分が届いたら終わる。"""
    ended = None
    while status.exists():  # launch の記録ごと消されたら終わる
        if ended is None and launch_state(status, parent) != "running":
            ended = time.time()
        if ended is None:
            with open(status.with_suffix(".machine.jsonl"), "a") as f:
                f.write(json.dumps(machine_state(), ensure_ascii=False) + "\n")
        is_sent = link.round(status.stem)
        if ended is not None and (is_sent or time.time() - ended > retry):
            return 0 if is_sent else 1
        time.sleep(interval if ended is None else min(interval, FINAL_INTERVAL_SEC))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--once", action="store_true", help="1 回だけ送る")
    ap.add_argument("--status", type=Path, help="launch.py が書く runs/_launch/<名前>.json")
    ap.add_argument("--parent", type=int, help="launch.py の pid")
    ap.add_argument("--root", type=Path, default=ROOT, help="リポジトリの根")
    ap.add_argument("--interval", type=float, default=INTERVAL_SEC)
    ap.add_argument("--final-retry", type=float, default=FINAL_RETRY_SEC)
    args = ap.parse_args()
    url = load_url()
    if url is None:
        print(f'宛先がない。{CONFIG} に url = "http://<画面のマシン>:8787" と書く')
        return 2
    link = Link(Sender(url, args.root.resolve()))
    if args.status is not None:
        return follow_launch(link, args.status, args.parent, args.interval, args.final_retry)
    if args.once:
        return 0 if link.round() else 1
    report(f"{url} へ送り続ける (Ctrl-C で止める)")
    while True:
        link.round()
        time.sleep(args.interval)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)

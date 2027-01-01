"""見る側のマシンに、画面のサーバーを登録する。

動かすのは 1 回だけ。サーバーを新しくするときは、もう一度動かす。

    uv run --no-project tools/monitor/install.py                  # このマシンの中だけで使う
    uv run --no-project tools/monitor/install.py --vpn            # Tailscale の番号を探して使う
    uv run --no-project tools/monitor/install.py --host 192.168.1.5  # 番号を決める
    uv run --no-project tools/monitor/install.py --vpn --ntfy     # 止まったら ntfy で知らせる

やること: サーバーを ~/.local/share/ml-research-monitor/ に写す → 設定を書く (もうあれば触らない)
→ Mac は launchd、Linux は systemd に登録する → 計算する側と、見るときにすることを表示する。
"""

from __future__ import annotations

import argparse
import ipaddress
import plistlib
import re
import secrets
import shutil
import subprocess
import sys
import time
import tomllib
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILES = ("server.py", "store.py", "alarm.py", "page.html")
BASE = Path("~/.local/share/ml-research-monitor")
CONFIG = Path("~/.config/ml-research/monitor-server.toml")
LABEL = "ml-research-monitor"
VPN = ipaddress.ip_network("100.64.0.0/10")
MIN_PYTHON = (3, 11)  # tomllib
WAIT_SEC = 20


def vpn_address(interfaces: str) -> str | None:
    """ip addr か ifconfig の出力から、VPN (100.64.0.0/10) の番号を探す。"""
    found = re.findall(r"\binet (?:addr:)?(\d+\.\d+\.\d+\.\d+)", interfaces)
    return next((a for a in found if ipaddress.ip_address(a) in VPN), None)


def interfaces() -> str:
    command = ["ip", "-4", "addr"] if shutil.which("ip") else ["ifconfig"]
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout


def server_config(host: str, port: int, data: Path, topic: str | None) -> str:
    notify = 'kind = "none"' if topic is None else f'kind = "ntfy"\nurl = "https://ntfy.sh/{topic}"'
    where = f'host = "{host}"\nport = {port}\ndata = "{data}"\n'
    return f"{where}quiet_minutes = 15\n\n[notify]\n{notify}\n"


def launchd_plist(command: list[str], log: Path) -> bytes:
    return plistlib.dumps(
        {
            "Label": LABEL,
            # caffeinate: 電源につないだ Mac を、動いている間は眠らせない
            "ProgramArguments": ["/usr/bin/caffeinate", "-is", *command],
            "RunAtLoad": True,
            "KeepAlive": True,
            "StandardOutPath": str(log),
            "StandardErrorPath": str(log),
        }
    )


def systemd_unit(command: list[str], log: Path) -> str:
    quoted = " ".join(f'"{c}"' for c in command)
    return (
        f"[Unit]\nDescription=Progress monitor for ML experiments\n\n"
        f"[Service]\nExecStart={quoted}\nRestart=always\nRestartSec=10\n"
        f"StandardOutput=append:{log}\nStandardError=append:{log}\n\n"
        f"[Install]\nWantedBy=default.target\n"
    )


def register_launchd(command: list[str], log: Path, home: Path) -> bool:
    plist = home / "Library" / "LaunchAgents" / f"{LABEL}.plist"
    plist.parent.mkdir(parents=True, exist_ok=True)
    plist.write_bytes(launchd_plist(command, log))
    uid = subprocess.run(["id", "-u"], capture_output=True, text=True, check=True).stdout.strip()
    subprocess.run(["launchctl", "bootout", f"gui/{uid}/{LABEL}"], capture_output=True, check=False)
    time.sleep(1)  # 前のものが終わるのを待つ
    done = subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(plist)], check=False)
    return done.returncode == 0


def register_systemd(command: list[str], log: Path, home: Path) -> bool:
    systemctl = ["systemctl", "--user"]
    if shutil.which("systemctl") is None:
        return False
    unit = home / ".config" / "systemd" / "user" / f"{LABEL}.service"
    unit.parent.mkdir(parents=True, exist_ok=True)
    unit.write_text(systemd_unit(command, log))
    steps = (["daemon-reload"], ["enable", LABEL], ["restart", LABEL])
    return all(subprocess.run([*systemctl, *s], check=False).returncode == 0 for s in steps)


def is_up(url: str, wait_sec: float) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.time() + wait_sec
    while time.time() < deadline:
        try:
            opener.open(f"{url}/api/state", timeout=2).close()
        except OSError:
            time.sleep(1)
        else:
            return True
    return False


def next_steps(url: str, topic_url: str | None) -> str:
    place = "~/.config/ml-research"
    line = f"mkdir -p {place} && echo 'url = \"{url}\"' > {place}/monitor.toml"
    text = f"\n計算する側のマシンに、次の 1 行を貼る (1 回だけ):\n  {line}\n\n画面: {url}\n"
    if topic_url is not None:
        topic = topic_url.rsplit("/", 1)[-1]
        text += f"通知: スマートフォンに ntfy を入れ、次の名前を購読する: {topic}\n"
    return text


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    where = ap.add_mutually_exclusive_group()
    where.add_argument("--host", default="127.0.0.1", help="待ち受ける番号")
    where.add_argument("--vpn", action="store_true", help="VPN の番号を探して使う")
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--ntfy", action="store_true", help="推測できない名前を作り、ntfy で知らせる")
    args = ap.parse_args()
    if sys.version_info < MIN_PYTHON:
        print("Python 3.11 以上で動かす (uv run --no-project --python 3.12 ...)")
        return 2

    config, base = CONFIG.expanduser(), BASE.expanduser()
    if config.exists():
        print(f"設定は前のものを使う: {config} (変えるときは、このファイルを直すか消す)")
    else:
        host = vpn_address(interfaces()) if args.vpn else args.host
        if host is None:
            print("VPN の番号が見つからない。つないでから、もう一度動かす")
            return 1
        topic = f"ml-research-{secrets.token_hex(12)}" if args.ntfy else None
        config.parent.mkdir(parents=True, exist_ok=True)
        config.touch(mode=0o600)  # 通知の名前は、知られると誰でも読める
        config.write_text(server_config(host, args.port, base / "data", topic))
    (base / "app").mkdir(parents=True, exist_ok=True)
    for name in FILES:
        shutil.copy2(HERE / name, base / "app" / name)

    # uv run が作る一時的な環境ではなく、元の Python を使う
    python = Path(sys.base_prefix) / "bin" / f"python{sys.version_info[0]}.{sys.version_info[1]}"
    command = [str(python), str(base / "app" / "server.py")]
    log = base / "server.log"
    register = register_launchd if sys.platform == "darwin" else register_systemd
    settings = tomllib.loads(config.read_text())
    url = f"http://{settings['host']}:{settings['port']}"
    if not register(command, log, Path.home()):
        print("自動で起動する登録はできなかった。次のコマンドで動かしたままにする:")
        print(f"  {' '.join(command)}")
    elif not is_up(url, WAIT_SEC):
        print(f"サーバーが応答しない。ログを見る: {log}")
        return 1
    print(next_steps(url, settings.get("notify", {}).get("url")))
    return 0


if __name__ == "__main__":
    sys.exit(main())

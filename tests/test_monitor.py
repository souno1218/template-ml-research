"""途中経過の画面 (tools/monitor/): 送信、受信、画面に渡す中身、途切れの見張り、登録。"""

from __future__ import annotations

import json
import os
import plistlib
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
MONITOR = ROOT / "tools" / "monitor"
if not MONITOR.is_dir():
    pytest.skip(reason="変異テストの複製には tools/ がない", allow_module_level=True)
sys.path.insert(0, str(MONITOR))

alarm: ModuleType = __import__("alarm")
install: ModuleType = __import__("install")
send: ModuleType = __import__("send")
server: ModuleType = __import__("server")
store: ModuleType = __import__("store")

RUN = "20270101-000000-E0001-base-s0"
LAUNCH = "20270101-000000-E0001"
OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({})).open


def write(path: Path, content: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content if isinstance(content, str) else json.dumps(content))
    return path


def make_project(root: Path, **meta: object) -> Path:
    """計算する側のリポジトリ。run が 1 本と、launch.py の記録がある。"""
    fields = {"experiment": "E0001", "variant": "base", "seed": 0, "commit": "abc"}
    write(root / "pyproject.toml", '[project]\nname = "demo"\n')
    run = root / "runs" / RUN
    write(run / "meta.json", {**fields, "status": "running", "finished": None, **meta})
    write(run / "curve.jsonl", '{"step": 1, "loss": 0.5}\n')
    write(run / "log.txt", "始めた\n")
    write(run / "panels.json", {"panels": [], "alerts": []})
    status = {"experiment": "E0001", "commit": "abc", "state": "running", "phase": "sweep"}
    write(root / "runs" / "_launch" / f"{LAUNCH}.json", {**status, "host": "gpu"})
    return run


@pytest.fixture
def receiver(tmp_path: Path) -> Iterator[tuple[object, str]]:
    """受け取るサーバー: (保存場所, URL)。"""
    kept = store.Store(tmp_path / "data")
    s = server.make_server("127.0.0.1", 0, kept, 900.0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield kept, f"http://127.0.0.1:{s.server_port}"
    s.shutdown()
    s.server_close()


def get(url: str, host: str = "127.0.0.1") -> dict:
    with OPEN(urllib.request.Request(url, headers={"Host": host})) as r:
        return json.loads(r.read())


# ---- 送信と受信


def test_sent_files_are_shown(tmp_path: Path, receiver) -> None:
    _, url = receiver
    run = make_project(tmp_path / "repo")
    write(run / "per_sample.jsonl", '{"id": 1}\n')
    write(run / "metrics.json", {"steps": 3, "cost": {"params": 7}})
    write(run / "progress.json", '{"step": 1, "total": 2, "x": NaN}')
    for name in ("card.md", "card-holdout.md"):
        write(tmp_path / "repo" / "experiments" / "E0001-x" / "results" / name, f"# {name}\n")
    sender = send.Sender(url, tmp_path / "repo")
    assert sender.sync(LAUNCH) == 8
    assert sender.sync(LAUNCH) == 0  # 変わっていなければ送らない

    (listed,) = get(f"{url}/api/state")["runs"]
    assert (listed["id"], listed["status"]) == (f"demo/{RUN}", "running")
    shown = get(f"{url}/api/run?id=demo/{RUN}")
    assert shown["curve"] == [{"step": 1, "loss": 0.5}]
    assert shown["metrics"] == {"steps": 3, "cost.params": 7}
    assert shown["progress"] == {"step": 1, "total": 2, "x": None}
    assert shown["cards"] == {"card": "# card.md\n"}  # 封印した分割の比較は送らない
    assert shown["launch"]["host"] == "gpu"
    assert shown["log"] == "始めた\n"
    sent = [p.name for p in (tmp_path / "data").rglob("*")]
    assert "per_sample.jsonl" not in sent  # 1 件ごとの記録は送らない


def test_grown_and_rewritten_files_arrive_whole(
    tmp_path: Path, receiver, monkeypatch: pytest.MonkeyPatch
) -> None:
    kept, url = receiver
    run = make_project(tmp_path / "repo")
    monkeypatch.setattr(send, "CHUNK_BYTES", 7)  # 分けて送っても同じ
    sender = send.Sender(url, tmp_path / "repo")
    sender.sync()
    copy = kept.data / "demo" / "runs" / RUN / "log.txt"
    for text in (
        "始めた\n2 行目\nもっと長い 3 行目\n",
        "書き直した\n",
        "書き直したうえに、もっと長くした\n",
        "",
    ):
        (run / "log.txt").write_text(text)
        for _ in range(3):  # 中身が合わなければ捨てて、次の回に全部を送り直す
            try:
                sender.sync()
            except urllib.error.HTTPError:
                continue
        assert copy.read_text() == text


def test_panels_are_sent_to_the_page_only_when_changed(tmp_path: Path, receiver) -> None:
    _, url = receiver
    run = make_project(tmp_path / "repo")
    write(run / "panels.json", {"panels": [{"title": "a"}], "alerts": []})
    sender = send.Sender(url, tmp_path / "repo")
    sender.sync()
    first = get(f"{url}/api/run?id=demo/{RUN}")
    assert first["panels"] == [{"title": "a"}]
    again = f"{url}/api/run?id=demo/{RUN}&panels={first['panels_version']}"
    assert get(again)["panels"] is None
    write(run / "panels.json", {"panels": [{"title": "b"}], "alerts": []})
    sender.sync()
    assert get(again)["panels"] == [{"title": "b"}]


def test_resumed_curve_does_not_go_back(tmp_path: Path, receiver) -> None:
    kept, url = receiver
    run = make_project(tmp_path / "repo")
    rows = ((1, 0.5), (2, 0.4), (3, 0.3), (2, 0.41))
    write(run / "curve.jsonl", "".join(f'{{"step": {s}, "loss": {v}}}\n' for s, v in rows) + '{"st')
    send.Sender(url, tmp_path / "repo").sync()
    assert kept.curve(f"demo/{RUN}") == [{"step": 1, "loss": 0.5}, {"step": 2, "loss": 0.41}]


def test_two_projects_share_one_server(tmp_path: Path, receiver) -> None:
    _, url = receiver
    for name in ("one", "two"):
        make_project(tmp_path / name, variant=name)
        write(tmp_path / name / "pyproject.toml", f'[project]\nname = "{name}"\n')
        send.Sender(url, tmp_path / name).sync()
    runs = get(f"{url}/api/state")["runs"]
    assert {(r["project"], r["variant"]) for r in runs} == {("one", "one"), ("two", "two")}


def test_old_runs_are_not_sent(tmp_path: Path) -> None:
    run = make_project(tmp_path)
    old = time.time() - send.RECENT_SEC - 60
    os.utime(run / "meta.json", (old, old))
    assert [n for n in send.Sender("", tmp_path).files() if "/runs/" in n] == []


# ---- 受け取らないもの


@pytest.mark.parametrize(
    "name",
    [
        "demo/runs/../../x/meta.json",
        "demo/runs/1/../meta.json",
        "/etc/passwd",
        "demo/runs/1/per_sample.jsonl",
        "demo/runs/1/model.pt",
        "../runs/1/meta.json",
        "demo/cards/E0001/../../card.md",
    ],
)
def test_unexpected_names_are_refused(tmp_path: Path, name: str) -> None:
    kept = store.Store(tmp_path)
    with pytest.raises(ValueError, match="受け取らない名前"):
        kept.write(name, 0, b"x", "")
    assert kept.sync("", {name: [1, "x"]}) == {}  # 知らない名前は頼まない


def test_requests_from_other_sites_are_refused(receiver) -> None:
    _, url = receiver
    with pytest.raises(urllib.error.HTTPError, match="403"):
        get(f"{url}/api/state", host="evil.example.com")
    for host in ("100.64.0.1:8787", "localhost", "my-mac.local:8787", "gpu.tail1234.ts.net"):
        assert "runs" in get(f"{url}/api/state", host=host)
    with pytest.raises(urllib.error.HTTPError, match="400"):  # 見出しのない書き込み
        OPEN(urllib.request.Request(f"{url}/api/sync", b'{"launch": "", "files": {}}'))
    for path in ("/api/run?id=demo/x", "/api/run?id=../../etc", "/api/run"):
        with pytest.raises(urllib.error.HTTPError, match="400"):
            get(url + path)
    with pytest.raises(urllib.error.HTTPError, match="404"):
        get(f"{url}/other")


def test_page_is_served(receiver) -> None:
    _, url = receiver
    with OPEN(f"{url}/") as r:
        assert "計算の途中経過" in r.read().decode()
        assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]


# ---- 画面を作るプロセス


def fake_panels(root: Path, body: str) -> None:
    write(root / "scripts" / "panels.py", f"import sys, time, json, os, pathlib\n{body}\n")


WRITE = "pathlib.Path(sys.argv[1], 'panels.json').write_text('{\"panels\": [], \"alerts\": []}')"


def test_panels_are_made_again_only_when_the_run_changed(tmp_path: Path) -> None:
    run = make_project(tmp_path)
    (run / "panels.json").unlink()
    fake_panels(tmp_path, WRITE)
    assert send.make_panels(tmp_path, run)
    assert not send.make_panels(tmp_path, run)
    later = time.time() + 5
    os.utime(run / "curve.jsonl", (later, later))
    assert send.make_panels(tmp_path, run)
    assert not send.make_panels(tmp_path, make_old(run))


def make_old(run: Path) -> Path:
    for p in run.iterdir():
        os.utime(p, (1, 1))
    return run


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ("os._exit(9)", "終了コード 9"),
        ("raise SystemExit('壊れた')", "壊れた"),
        ("time.sleep(30)", "長くかかった"),
    ],
)
def test_crash_and_timeout_are_shown_instead_of_repeated(
    tmp_path: Path, body: str, reason: str
) -> None:
    run = make_project(tmp_path)
    (run / "panels.json").unlink()
    fake_panels(tmp_path, body)
    assert send.make_panels(tmp_path, run, timeout=1)
    (panel,) = json.loads((run / "panels.json").read_text())["panels"]
    assert reason in panel["error"]
    assert not send.make_panels(tmp_path, run, timeout=1)  # 同じ失敗を繰り返さない


def test_real_panels_script_runs_from_the_sender(tmp_path: Path) -> None:
    """本物の scripts/panels.py。施策の code/ の画面と、読み込めないコードの両方。"""
    run = make_project(tmp_path, status="ok")
    (run / "panels.json").unlink()
    shutil.copytree(
        ROOT / "scripts", tmp_path / "scripts", ignore=shutil.ignore_patterns("__pycache__")
    )
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    code = tmp_path / "experiments" / "E0001-x" / "code"
    (module,) = (p.parent.name for p in (ROOT / "src").glob("*/watch.py"))
    write(
        code / "a_panels.py",
        f"from {module}.lab.panels import alert, panel, stat\n"
        "@panel('最後の loss')\n"
        "def last(run):\n"
        "    return stat({'loss': run.curve['loss'][-1]})\n"
        "@alert('小さい')\n"
        "def small(run):\n"
        "    return run.curve['loss'][-1] < 1\n",
    )
    write(code / "b_broken.py", "import no_such_module\n")
    write(run / "config.toml", '[run]\nplugins = ["experiments/E0001-x/code"]\n')
    assert send.make_panels(tmp_path, run)
    made = json.loads((run / "panels.json").read_text())
    assert [p["title"] for p in made["panels"]] == ["画面のコードを読み込めない", "最後の loss"]
    assert "no_such_module" in made["panels"][0]["error"]
    assert made["panels"][1]["block"]["values"] == {"loss": 0.5}
    assert made["alerts"] == [{"name": "小さい", "text": "小さい"}]


# ---- 送信のプロセス


def start_sender(repo: Path, url: str, parent: int, *extra: str) -> subprocess.Popen:
    config = write(repo.parent / "monitor.toml", f'url = "{url}"\n')
    status = repo / "runs" / "_launch" / f"{LAUNCH}.json"
    options = ["--root", str(repo), "--status", str(status), "--parent", str(parent)]
    return subprocess.Popen(
        [sys.executable, str(MONITOR / "send.py"), *options, "--interval", "0.2", *extra],
        env={**os.environ, send.CONFIG_ENV: str(config)},
        stdout=subprocess.PIPE,
        text=True,
    )


def test_sender_notes_a_killed_launch_and_ends(tmp_path: Path, receiver) -> None:
    kept, url = receiver
    repo = tmp_path / "repo"
    make_project(repo)
    fake_panels(repo, WRITE)
    launch = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    sender = start_sender(repo, url, launch.pid)
    deadline = time.time() + 20
    while not kept.launches() and time.time() < deadline:
        time.sleep(0.05)
    assert kept.launches()[0]["state"] == "running"
    launch.kill()
    launch.wait()
    assert sender.wait(timeout=20) == 0
    shown = get(f"{url}/api/run?id=demo/{RUN}")
    assert shown["launch"]["state"] == "stopped"
    assert shown["machine_state"][0]["CPU (%)"] >= 0


def test_sender_catches_up_after_the_server_was_down(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    make_project(repo, status="ok")
    fake_panels(repo, WRITE)
    status = repo / "runs" / "_launch" / f"{LAUNCH}.json"
    write(status, {**json.loads(status.read_text()), "state": "ok"})
    first = server.make_server("127.0.0.1", 0, store.Store(tmp_path / "x"), 900.0)
    port = first.server_port
    first.server_close()  # まだ動いていない
    sender = start_sender(repo, f"http://127.0.0.1:{port}", os.getpid())
    time.sleep(1)
    assert sender.poll() is None
    kept = store.Store(tmp_path / "data")
    s = server.make_server("127.0.0.1", port, kept, 900.0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        out, _ = sender.communicate(timeout=20)
    finally:
        s.shutdown()
        s.server_close()
    assert sender.returncode == 0
    assert out.count("送れなかった") == 1
    assert "また届くようになった" in out
    assert kept.runs()[0]["status"] == "ok"


def test_sender_gives_up_after_the_limit(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    make_project(repo)
    fake_panels(repo, WRITE)
    status = repo / "runs" / "_launch" / f"{LAUNCH}.json"
    write(status, {**json.loads(status.read_text()), "state": "failed"})
    sender = start_sender(repo, "http://127.0.0.1:9", os.getpid(), "--final-retry", "0.5")
    assert sender.wait(timeout=20) == 1


def test_sender_without_an_address_says_what_to_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(send.CONFIG_ENV, str(tmp_path / "none.toml"))
    done = subprocess.run(
        [sys.executable, str(MONITOR / "send.py"), "--once"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 2
    assert "monitor.toml" in done.stdout


# ---- 見張り


class Watched:
    """時刻を進めながら見張りを呼ぶ。"""

    def __init__(self, root: Path):
        self.kept = store.Store(root)
        self.start = time.time()
        self.alarm = alarm.Alarm(self.kept, {}, quiet_sec=900)

    def put(self, name: str, content: dict, minute: float = 0) -> None:
        path = write(self.kept.data / "demo" / name, content)
        at = self.start + 60 * minute
        os.utime(path, (at, at))

    def launch(self, minute: float = 0, **fields: object) -> None:
        """minute 分に届いた launch.py の状態。連絡もそのときにあったことにする。"""
        base = {"experiment": "E0001", "commit": "abc", "host": "gpu", "phase": "sweep"}
        self.put(f"launch/{LAUNCH}.json", {**base, "state": "running", **fields}, minute)
        self.seen(minute)

    def seen(self, minute: float) -> None:
        self.put(f"launch/{LAUNCH}.seen", {}, minute)

    def run(self, minute: float = 0, **fields: object) -> None:
        base = {"experiment": "E0001", "commit": "abc", "variant": "base", "seed": 0}
        self.put(f"runs/{RUN}/meta.json", {**base, "status": "running", **fields}, minute)

    def check(self, minute: float) -> list[str]:
        """4 分おきに見張りを呼びながら、minute 分まで進める。"""
        texts = []
        now = self.alarm.last
        target = self.start + 60 * minute
        while now < target:
            now = min(now + 240, target)
            texts += self.alarm.check(now)
        return texts


def test_silence_is_told_once_and_again_after_recovery(tmp_path: Path) -> None:
    w = Watched(tmp_path)
    w.launch()
    assert w.check(14) == []
    assert w.check(16) == ["demo E0001: 連絡が途切れた (マシンが止まったか、通信が切れた)"]
    assert w.check(40) == []
    w.seen(41)
    assert w.check(42) == []
    assert len(w.check(60)) == 1


def test_sleeping_server_does_not_blame_the_sender(tmp_path: Path) -> None:
    w = Watched(tmp_path)
    w.launch()
    assert w.alarm.check(w.start + 3600) == []  # 1 時間眠っていた
    assert w.check(60 + 14) == []
    assert len(w.check(60 + 16)) == 1


def test_stuck_is_told_only_for_jobs_that_report_progress(tmp_path: Path) -> None:
    w = Watched(tmp_path)
    w.launch()
    w.run()
    w.seen(20)
    assert w.check(20) == []  # 進み具合を書かないジョブ
    w.put(f"runs/{RUN}/progress.json", {"step": 1}, 20)
    w.seen(34)
    assert w.check(34) == []
    w.seen(36)
    assert w.check(36) == ["demo E0001: 計算が固まった疑い (進み具合が止まっている)"]


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"state": "ok"}, ["demo E0001: 全部終わった"]),
        ({"state": "failed", "phase": "collect"}, ["demo E0001: 失敗した (collect)"]),
        ({"state": "stopped"}, []),  # 人間が止めた
        ({"state": "waiting"}, []),
    ],
)
def test_end_of_a_launch_is_told_once(tmp_path: Path, fields: dict, expected: list[str]) -> None:
    w = Watched(tmp_path)
    w.launch(**fields)
    assert w.check(1) == expected
    assert w.check(30) == []
    assert alarm.Alarm(w.kept, {}, 900).check() == []  # 起動し直しても覚えている


def test_alerts_of_running_and_recent_runs_are_told_once(tmp_path: Path) -> None:
    w = Watched(tmp_path)
    w.run()
    w.put(f"runs/{RUN}/panels.json", {"alerts": [{"name": "跳ねた", "text": "0.1 から 2"}]})
    assert w.check(1) == ["demo E0001 base s0: 0.1 から 2"]
    assert w.check(20) == []
    other = Watched(tmp_path / "other")  # 初めてつないだサーバーに、昔の run が届いた
    other.run(status="ok", finished="2020-01-01T00:00:00")
    other.put(f"runs/{RUN}/panels.json", {"alerts": [{"name": "跳ねた", "text": "0.1 から 2"}]})
    assert other.check(1) == []


def test_notifier_is_chosen_by_the_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sent = []
    monkeypatch.setitem(alarm.NOTIFIERS, "mine", lambda config, text: sent.append((config, text)))
    kept = store.Store(tmp_path)
    write(kept.data / "demo" / "launch" / f"{LAUNCH}.json", {"experiment": "E0001", "state": "ok"})
    write(kept.data / "demo" / "launch" / f"{LAUNCH}.seen", {})
    config = {"kind": "mine", "to": "a"}
    alarm.Alarm(kept, config, 900).check()
    assert sent == [(config, "demo E0001: 全部終わった")]


# ---- 登録


def test_vpn_address_is_found_in_either_format() -> None:
    linux = "inet 127.0.0.1/8 scope host lo\n    inet 192.168.1.2/24\n    inet 100.101.2.3/32 scope"
    mac = "\tinet 100.128.0.1 netmask\n\tinet 100.64.0.9 --> 100.64.0.9 netmask 0xffffffff\n"
    assert install.vpn_address(linux) == "100.101.2.3"
    assert install.vpn_address(mac) == "100.64.0.9"
    assert install.vpn_address("inet 192.168.1.2/24") is None


def test_service_files_start_the_server() -> None:
    command, log = ["/opt/my python", "/x/server.py"], Path("/x/server.log")
    plist = plistlib.loads(install.launchd_plist(command, log))
    assert plist["ProgramArguments"][-2:] == command
    assert plist["KeepAlive"] is True
    assert 'ExecStart="/opt/my python" "/x/server.py"\n' in install.systemd_unit(command, log)


@pytest.mark.parametrize("system", ["linux", "darwin"])
def test_install_registers_a_working_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, system: str
) -> None:
    """launchctl と systemctl を、サーバーをその場で起動する偽物に替えて、登録を最後まで通す。"""
    home, tools = tmp_path / "home", tmp_path / "bin"
    log = tmp_path / "called.txt"
    app = home / ".local/share/ml-research-monitor/app/server.py"
    for name in ("launchctl", "systemctl"):
        fake = write(
            tools / name,
            f'#!/bin/sh\necho "{name} $*" >> "{log}"\n'
            f'case "$*" in *restart*|bootstrap*) "{sys.executable}" "{app}" >/dev/null 2>&1 & '
            f'echo $! > "{tmp_path}/pid";; esac\n',
        )
        fake.chmod(0o755)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", f"{tools}:{os.environ['PATH']}")
    monkeypatch.setattr(install.sys, "platform", system)
    free = server.make_server("127.0.0.1", 0, store.Store(tmp_path / "x"), 1.0)
    port = free.server_port
    free.server_close()
    monkeypatch.setattr(install.sys, "argv", ["install.py", "--port", str(port), "--ntfy"])
    try:
        assert install.main() == 0
        assert get(f"http://127.0.0.1:{port}/api/state")["runs"] == []
    finally:
        os.kill(int((tmp_path / "pid").read_text()), 15)
    config = home / ".config/ml-research/monitor-server.toml"
    assert config.stat().st_mode & 0o077 == 0  # 通知の名前が入っている
    assert "https://ntfy.sh/ml-research-" in config.read_text()
    assert ("launchctl" if system == "darwin" else "systemctl") in log.read_text()


def test_install_without_a_service_manager_shows_the_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(install.sys, "platform", "linux")
    monkeypatch.setattr(install.shutil, "which", lambda _: None)
    monkeypatch.setattr(install.sys, "argv", ["install.py"])
    assert install.main() == 0
    out = capsys.readouterr().out
    assert "server.py" in out
    assert 'url = "http://127.0.0.1:8787"' in out

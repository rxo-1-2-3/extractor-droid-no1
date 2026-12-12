# -*- coding: utf-8 -*-
"""起動・終了・点検（start_all.bat / stop_all.bat / health_check.bat）の部品。

本体を実際に起動して確かめるものは test_launcher_e2e.py。
"""

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import launcher                                    # noqa: E402
from core import consolelog, jobs, runfile, store  # noqa: E402


# ── 必要なライブラリの判定 ────────────────────────────────────────────────
class TestRequirements:
    def test_本物の一覧を読める(self):
        rows = dict(launcher.parse_requirements(ROOT / "requirements-core.txt"))
        assert rows["xlrd"] == [("==", "1.2.0")]
        assert rows["pandas"] == [(">=", "2.0"), ("<", "3")]
        assert "psutil" in rows                    # 本体のプロセスを確かめるのに要る

    def test_版の比較(self):
        assert launcher.version_ok("1.2.0", [("==", "1.2.0")])
        assert not launcher.version_ok("2.0.2", [("==", "1.2.0")])     # 利用者の環境で起きた食い違い
        assert launcher.version_ok("2.3.3", [(">=", "2.0"), ("<", "3")])
        assert not launcher.version_ok("3.0.5", [(">=", "2.0"), ("<", "3")])
        assert launcher.version_ok("5.0.1", [(">=", "5"), ("<", "6")])

    def test_入っていないものを見つける(self, tmp_path):
        req = tmp_path / "req.txt"
        req.write_text("json5_not_here_xyz>=1\npsutil>=5.9  # コメント\n", encoding="utf-8")
        got = {d: ok for d, _, ok, _ in launcher.check_packages(str(req))}
        assert got == {"json5_not_here_xyz": False, "psutil": True}

    def test_import名が違うもの(self):
        assert launcher.IMPORT_NAME["beautifulsoup4"] == "bs4"
        assert launcher.IMPORT_NAME["scikit-learn"] == "sklearn"


# ── ログ ────────────────────────────────────────────────────────────────
class TestLogs:
    def test_大きくなったら回す(self, tmp_path):
        p = tmp_path / "launcher.log"
        for i in range(8):
            p.write_text("x" * 50, encoding="utf-8")
            launcher.rotate(str(p), max_bytes=10, backups=3)
        names = sorted(os.listdir(tmp_path))
        assert names == ["launcher.1.log", "launcher.2.log", "launcher.3.log"]

    def test_小さいうちは回さない(self, tmp_path):
        p = tmp_path / "launcher.log"
        p.write_text("x", encoding="utf-8")
        assert launcher.rotate(str(p), max_bytes=10) is False
        assert p.exists()

    def test_日付ごとのログは決めた本数だけ残す(self, tmp_path):
        logs = tmp_path / "logs"
        logs.mkdir()
        for d in range(1, 21):
            (logs / f"server_202612{d:02d}.log").write_text("a", encoding="utf-8")
        for d in range(1, 15):
            (logs / f"setup_202612{d:02d}_000000.log").write_text("a", encoding="utf-8")
        (logs / "launcher.log").write_text("a", encoding="utf-8")
        launcher.prune_logs(str(tmp_path))
        left = sorted(os.listdir(logs))
        servers = [n for n in left if n.startswith("server_")]
        setups = [n for n in left if n.startswith("setup_")]
        assert len(servers) == consolelog.KEEP_FILES and servers[0] == "server_20261207.log"
        assert len(setups) == launcher.SETUP_LOG_KEEP
        assert "launcher.log" in left             # 回すのは別の仕組み。消さない

    def test_本体のログに時刻を付けて秘密を伏せる(self, tmp_path):
        key = "ABCD-secret key/123"
        sink = consolelog.DailyFile(
            str(tmp_path), secrets=lambda: consolelog.secret_patterns(
                {"alphavantage_api_key": key, "ui_theme": "dark"}, {"alphavantage_api_key"}),
            clock=lambda: datetime(2026, 12, 12, 9, 30, 5))
        sink.write("取得 https://x/?apikey=ABCD-secret%20key%2F123 を開く\n途中")
        sink.write(f"まで {key}\n")
        sink.close()
        text = (tmp_path / "server_20261212.log").read_text(encoding="utf-8")
        assert "secret" not in text
        assert text.splitlines() == ["[09:30:05] 取得 https://x/?apikey=*** を開く",
                                     "[09:30:05] 途中まで ***"]

    def test_日付が変わると次のファイル(self, tmp_path):
        now = [datetime(2026, 12, 12, 23, 59, 59)]
        sink = consolelog.DailyFile(str(tmp_path), secrets=list, clock=lambda: now[0])
        sink.write("前の日\n")
        now[0] = datetime(2026, 12, 13, 0, 0, 1)
        sink.write("次の日\n")
        sink.close()
        assert sorted(os.listdir(tmp_path)) == ["server_20261212.log", "server_20261213.log"]

    def test_画面にはそのまま出す(self, tmp_path):
        import io
        screen = io.StringIO()
        sink = consolelog.DailyFile(str(tmp_path), secrets=list)
        tee = consolelog.Tee(screen, sink)
        tee.write("こんにちは\n")
        tee.flush()
        sink.close()
        assert screen.getvalue() == "こんにちは\n"


# ── 管理情報（run/server.json） ─────────────────────────────────────────
class TestRunfile:
    def test_書いて読んで消す(self, tmp_path):
        info = runfile.write(5000, "tok", root=str(tmp_path), launched_by="start_all")
        assert info["pid"] == os.getpid() and info["port"] == 5000
        assert runfile.read(str(tmp_path))["token"] == "tok"
        assert runfile.remove(str(tmp_path), pid=os.getpid()) is True
        assert runfile.read(str(tmp_path)) is None

    def test_ほかのPIDのものは消さない(self, tmp_path):
        runfile.write(5000, "tok", root=str(tmp_path))
        assert runfile.remove(str(tmp_path), pid=os.getpid() + 99999) is False
        assert runfile.read(str(tmp_path)) is not None

    def test_壊れていたら無いのと同じ(self, tmp_path):
        (tmp_path / "run").mkdir()
        (tmp_path / "run" / "server.json").write_text("{壊れ", encoding="utf-8")
        assert runfile.read(str(tmp_path)) is None

    def test_鍵は1つしか取れない(self, tmp_path):
        first = runfile.acquire_lock(str(tmp_path))
        assert first is not None
        assert runfile.acquire_lock(str(tmp_path)) is None
        first.close()                              # 持ち主が終われば取れる
        again = runfile.acquire_lock(str(tmp_path))
        assert again is not None
        again.close()

    def test_生きていない管理情報は片付け対象(self, tmp_path):
        info = {"pid": 2 ** 22 + 12345, "port": 59998, "started_ts": time.time(),
                "root": str(tmp_path)}
        assert launcher.runfile_alive(info, str(tmp_path)) is False

    def test_使い回されたPIDは本体とみなさない(self, tmp_path):
        # 自分（pytest）の PID だが、管理情報より後に生まれた扱い → 別のプロセス
        info = {"pid": os.getpid(), "port": 59998, "started_ts": 1.0, "root": str(ROOT)}
        assert launcher.runfile_alive(info, str(ROOT)) is False


# ── 本体側：安全な終了の受け口 ───────────────────────────────────────────
@pytest.fixture()
def client(tmp_path, monkeypatch):
    import app as appmod
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "db.sqlite"))
    store.init_db()
    monkeypatch.setitem(appmod._RUN, "token", "secret-token")
    monkeypatch.setitem(appmod._RUN, "port", 5000)
    started = []
    monkeypatch.setattr(appmod, "_shutdown_worker", lambda: started.append(True))
    appmod._SHUTDOWN_STARTED.clear()
    jobs.CLOSING.clear()
    appmod.app.config["TESTING"] = True
    with appmod.app.test_client() as c:
        c.started = started
        yield c
    jobs.CLOSING.clear()
    appmod._SHUTDOWN_STARTED.clear()
    with jobs.JOBS_LOCK:
        for jid in [k for k, v in jobs.JOBS.items() if v.mode == "merge" and v.opts.get("_t")]:
            jobs.JOBS.pop(jid, None)


def _fake_job():
    job = jobs.create("merge", ["BULK"], {"_t": 1})
    job.state = "running"
    return job


class TestShutdownApi:
    def test_合言葉が無いと断る(self, client):
        r = client.post("/api/shutdown", json={})
        assert r.status_code == 403
        assert not jobs.CLOSING.is_set() and not client.started

    def test_合言葉が違うと断る(self, client):
        r = client.post("/api/shutdown", json={}, headers={"X-EDN1-Token": "nope"})
        assert r.status_code == 403

    def test_取得中は聞き返す(self, client):
        job = _fake_job()
        r = client.post("/api/shutdown", json={}, headers={"X-EDN1-Token": "secret-token"})
        assert r.status_code == 409
        assert [j["id"] for j in r.get_json()["jobs"]] == [job.id]
        assert not job.stop_flag.is_set() and not client.started
        job.state = "done"

    def test_止めてよければ取得に停止を伝えてから終わる(self, client):
        job = _fake_job()
        r = client.post("/api/shutdown", json={"stop_jobs": True},
                        headers={"X-EDN1-Token": "secret-token"})
        assert r.status_code == 202
        assert job.stop_flag.is_set() and job.state == "stopping"
        assert jobs.CLOSING.is_set() and client.started == [True]
        job.state = "done"

    def test_終了処理中は新しい取得を受けない(self, client):
        r = client.post("/api/shutdown", json={}, headers={"X-EDN1-Token": "secret-token"})
        assert r.status_code == 202
        r = client.post("/api/start", json={"mode": "merge"})
        assert r.status_code == 503
        assert client.get("/api/version").status_code == 200          # 見るのはよい
        with pytest.raises(RuntimeError):
            jobs.create("merge", ["BULK"], {"_t": 1})

    def test_versionにPIDが出る(self, client):
        body = client.get("/api/version").get_json()
        assert body["pid"] == os.getpid() and body["port"] == 5000 and body["closing"] is False


class TestBusy:
    def test_取得記録を書き終えるまでは終わっていない(self):
        job = jobs.Job("merge", ["BULK"], {"_t": 1})
        job.state = "done"
        jobs.run_begin(job)
        try:
            assert jobs.busy()
        finally:
            jobs.run_end(job)
        assert not jobs.busy()


class TestFixedNameErrors:
    """点検で見つかった、押すと落ちていた2つの受け口（time と _start_job が未定義だった）。"""

    def test_健康診断の取り直しが始められる(self, client, monkeypatch):
        import app as appmod
        from core import health
        monkeypatch.setattr(health, "stale_codes", lambda *a, **k: ["7203"])
        from core.settings import MODES, save_settings
        save_settings({MODES["ychart"]["gate"]: True})          # 設定画面でオンにした状態
        monkeypatch.setattr(appmod, "run_job", lambda job: None)
        r = client.post("/api/health/refill", json={"stale_days": 3})
        assert r.status_code == 200, r.get_data(as_text=True)
        jid = r.get_json()["job_id"]
        with jobs.JOBS_LOCK:
            jobs.JOBS.pop(jid, None)

    def test_feeds_found_が使うtimeがある(self):
        import app as appmod
        assert appmod.time is time


# ── 配るファイルの形 ─────────────────────────────────────────────────────
class TestScripts:
    @pytest.mark.parametrize("name", ["setup.bat", "start_all.bat", "stop_all.bat",
                                      "health_check.bat"])
    def test_BATは英数字だけでCRLF(self, name):
        raw = (ROOT / name).read_bytes()
        assert raw.isascii()                      # 日本語は cmd の文字コードで化けるので書かない
        assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")
        assert raw.startswith(b"@echo off\r\n")
        assert b'cd /d "%~dp0"' in raw            # BAT の置き場所を基準に動く

    def test_BATが呼ぶものがある(self):
        for name in ("start_all.bat", "stop_all.bat", "health_check.bat"):
            assert "tools\\launcher.py" in (ROOT / name).read_text(encoding="ascii")
        assert "setup\\launch.ps1\" -SetupOnly" in (ROOT / "setup.bat").read_text(encoding="ascii")
        assert (ROOT / "setup" / "msg_no_python.txt").read_text(encoding="utf-8").strip()

    def test_launch_ps1_は_BOM付きで_param_がある(self):
        raw = (ROOT / "setup" / "launch.ps1").read_bytes()
        assert raw.startswith(b"\xef\xbb\xbf")    # Windows PowerShell 5.1 が日本語を読めるように
        text = raw[3:].decode("utf-8")
        code = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        assert code[0] == "param([switch]$SetupOnly)"

    def test_logsは置き場だけGitに載る(self):
        ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
        assert "logs/*" in ignore and "!logs/.gitkeep" in ignore and "run/" in ignore
        assert (ROOT / "logs" / ".gitkeep").exists()


class TestStopRefusesStrangers:
    def test_他人のプロセスは本体とみなさない(self):
        if launcher.psutil is None:
            pytest.skip("psutil が無い")
        me = launcher.proc_of(os.getpid())        # pytest は app.py ではない
        assert launcher.is_our_server(me, str(ROOT)) is False

    def test_ポートだけでは本体とみなさない(self, tmp_path):
        import http.server
        import threading
        srv = http.server.HTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            assert launcher.probe(srv.server_address[1])["ours"] is False
        finally:
            srv.shutdown()

    def test_JSONで名前が違えば本体ではない(self):
        import http.server
        import threading

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps({"name": "ほかのアプリ", "pid": 1}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            assert launcher.probe(srv.server_address[1])["ours"] is False
        finally:
            srv.shutdown()

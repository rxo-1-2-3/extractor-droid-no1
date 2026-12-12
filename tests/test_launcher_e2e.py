# -*- coding: utf-8 -*-
"""start_all / stop_all / health_check の中身（tools/launcher.py）を、本体を本当に起動して確かめる。

本物のフォルダ（data・output・settings.json）には触らない。コードだけを一時フォルダに
写し、空いているポートで起動する。ブラウザは開かず、開こうとしたURLをファイルに残す。
取得先のサイトには一切アクセスしない（本体の取得は動かさない。取得の代わりに、
止めるまで動き続けるだけのテスト用ジョブを一時コピーの app.py にだけ足す）。

Windows では本体が新しいウィンドウで開くので、ここでは動かさない（Linux / macOS のみ）。
"""

import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

psutil = pytest.importorskip("psutil")
if os.name == "nt":                                  # pragma: no cover
    pytest.skip("本体が別ウィンドウで開くため Windows では動かさない", allow_module_level=True)

ROOT = Path(__file__).resolve().parent.parent
SKIP = {".git", "data", "output", ".venv", "logs", "run", "settings.json", "tests", "docs",
        ".pytest_cache"}


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _copy(dst):
    def ignore(d, names):
        top = os.path.samefile(d, ROOT)
        return [n for n in names if n == "__pycache__" or (top and n in SKIP)]
    shutil.copytree(ROOT, dst, ignore=ignore)
    for d in ("data", "output"):
        (dst / d).mkdir(exist_ok=True)
    # この試験機の版（pandas 3 など）でも「足りない」と判定しないよう、版の指定だけ外す。
    # 版の判定そのものは test_launcher.py で確かめている。
    req = dst / "requirements-core.txt"
    names = [re.split(r"[<>=!~\s#]", ln.strip())[0] for ln in req.read_text("utf-8").splitlines()
             if ln.strip() and not ln.strip().startswith("#")]
    req.write_text("\n".join(names) + "\n", encoding="utf-8")
    return dst


def _inject(root, code, before="def _server_port():"):
    p = root / "app.py"
    s = p.read_text("utf-8")
    assert before in s
    p.write_text(s.replace(before, code + "\n\n" + before, 1), encoding="utf-8")


SLOW_JOB = '''
@app.post("/api/_test/slowjob")
def _test_slowjob():   # テスト用: 止めるまで動き、止めたら保存と取得記録に少し時間がかかる
    import time as _tt
    from core.settings import OUT_DIR as _OUT
    job = jobmod.create("merge", ["BULK"], {})

    def _run():
        jobmod.run_begin(job)
        try:
            job.state = "running"
            while not job.stop_flag.is_set():
                _tt.sleep(0.2)
            _tt.sleep(1.5)
            open(os.path.join(_OUT, "slowjob_saved.txt"), "w").write("saved")
            job.finish("done", "stopped")
            _tt.sleep(1.0)
            open(os.path.join(_OUT, "slowjob_manifest.txt"), "w").write("manifest")
        finally:
            jobmod.run_end(job)
    threading.Thread(target=_run, daemon=True).start()
    return jsonify({"job_id": job.id})
'''

SPAWN = '''
@app.post("/api/_test/spawn")
def _test_spawn():   # テスト用: ブラウザ部品のような子プロセスを作る
    import subprocess as _sp, sys as _sys
    kid = _sp.Popen([_sys.executable, "-c", "import time; time.sleep(600)"])
    return jsonify({"pid": kid.pid})
'''


class Site:
    """一時フォルダの本体1つぶん。"""

    def __init__(self, root, port, tmp):
        self.root, self.port = root, port
        self.opened = tmp / f"opened_{root.name}.txt"
        browser = tmp / "fakebrowser.sh"
        if not browser.exists():
            browser.write_text('#!/bin/sh\necho "$1" >> "$OPENED_FILE"\n', encoding="utf-8")
            browser.chmod(0o755)
        self.env = dict(os.environ, EDN1_PORT=str(port), BROWSER=f"{browser} %s",
                        OPENED_FILE=str(self.opened), NO_PROXY="127.0.0.1,localhost",
                        no_proxy="127.0.0.1,localhost")

    def run(self, *args, timeout=120):
        r = subprocess.run([sys.executable, "-X", "utf8", str(self.root / "tools" / "launcher.py"),
                            *args], cwd=self.root, env=self.env, capture_output=True,
                           text=True, encoding="utf-8", timeout=timeout, stdin=subprocess.DEVNULL)
        r.out = r.stdout + r.stderr
        return r

    def servers(self):
        out = []
        for p in psutil.process_iter(["pid", "cmdline"]):
            cmd = p.info["cmdline"] or []
            if any(a == str(self.root / "app.py") for a in cmd[1:]):
                out.append(p)
        return out

    def post(self, path):
        import json
        import urllib.request
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=b"{}",
                                     method="POST", headers={"Content-Type": "application/json"})
        with op.open(req, timeout=10) as r:
            return json.loads(r.read())

    def cleanup(self):
        for p in self.servers():
            for c in p.children(recursive=True):
                c.kill()
            p.kill()


@pytest.fixture()
def make_site(tmp_path):
    made = []

    def make(name="app", port=None, inject=()):
        root = _copy(tmp_path / name)
        for code in inject:
            _inject(root, code)
        site = Site(root, port or _free_port(), tmp_path)
        made.append(site)
        return site
    yield make
    for s in made:
        s.cleanup()


def _port_free(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


# ── 1. 起動 → 二重起動しない → 点検 → 終了 → もう一度起動 ─────────────────────
def test_一巡(make_site):
    s = make_site()
    r = s.run("start")
    assert r.returncode == 0, r.out
    assert "本体が応答しました" in r.out and "ブラウザで開きました" in r.out
    assert s.opened.read_text().split() == [f"http://127.0.0.1:{s.port}"]   # 正しいURLで開く
    assert (s.root / "run" / "server.json").exists()
    first = s.servers()
    assert len(first) == 1
    assert list((s.root / "logs").glob("server_*.log"))                     # 本体のログ

    r = s.run("start")                                                      # 2回目
    assert r.returncode == 0 and "二重には起動しません" in r.out, r.out
    assert [p.pid for p in s.servers()] == [first[0].pid]

    r = s.run("health", "--quick")
    assert r.returncode == 0, r.out
    assert "本体が動いています" in r.out and "管理情報（run/server.json）と一致" in r.out
    assert "競合はありません" in r.out

    r = s.run("stop")
    assert r.returncode == 0, r.out
    assert "終了の要求を受け付けました" in r.out and "ポート" in r.out
    assert s.servers() == [] and _port_free(s.port)
    assert not (s.root / "run" / "server.json").exists()

    r = s.run("start", "--no-browser")                                      # もう一度
    assert r.returncode == 0, r.out
    assert len(s.servers()) == 1
    r = s.run("stop")
    assert r.returncode == 0 and s.servers() == []

    log = (s.root / "logs" / "launcher.log").read_text("utf-8")
    for word in ("===== 起動", "===== 点検", "===== 終了", "終了コード 0"):
        assert word in log
    assert "token" not in log                                               # 合言葉は残さない


# ── 2. 取得中の終了：聞いてから、保存と取得記録を待って止まる ─────────────────
def test_取得中は聞いてから保存を待って止める(make_site):
    s = make_site(inject=[SLOW_JOB])
    assert s.run("start", "--no-browser").returncode == 0
    s.post("/api/_test/slowjob")

    r = s.run("stop")                                    # 画面が無い＝「いいえ」と同じ
    assert r.returncode == 2 and "終了をやめました" in r.out, r.out
    assert len(s.servers()) == 1

    r = s.run("stop", "--yes")
    assert r.returncode == 0, r.out
    assert (s.root / "output" / "slowjob_saved.txt").exists()               # 保存が済んでから
    assert (s.root / "output" / "slowjob_manifest.txt").exists()            # 取得記録も書いてから
    assert s.servers() == []
    server_log = next((s.root / "logs").glob("server_*.log")).read_text("utf-8")
    assert "保存が済んだら本体を終了します" in server_log


# ── 3. ポートを別のソフトが使っている：起動せず、相手も止めない ───────────────
def test_ポートを別のソフトが使っている(make_site):
    import http.server
    s = make_site()
    srv = http.server.HTTPServer(("127.0.0.1", s.port), http.server.SimpleHTTPRequestHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        r = s.run("start", "--no-browser")
        assert r.returncode == 1 and "別のソフトが使っています" in r.out, r.out
        assert "こちらからは止めません" in r.out
        assert s.servers() == []
        r = s.run("stop")
        assert r.returncode == 0 and "抽出ロイド君ではないので止めません" in r.out, r.out
        r = s.run("health", "--quick")
        assert r.returncode == 1 and "別のソフトが使っています" in r.out
        assert not _port_free(s.port)                                       # 相手は生きている
    finally:
        srv.shutdown()


# ── 4. 起動の途中で落ちる：原因をログから見せる ───────────────────────────
def test_読み込みで落ちたら原因を見せる(make_site):
    s = make_site()
    p = s.root / "app.py"
    p.write_text(p.read_text("utf-8").replace(
        "import hashlib\n", "import hashlib\nimport not_installed_library_for_test\n", 1), "utf-8")
    r = s.run("start", "--no-browser")
    assert r.returncode == 1, r.out
    assert "起動の途中で終了しました" in r.out
    assert "ModuleNotFoundError" in r.out                                    # ログの最後を見せる


def test_起動直後に落ちたら知らせる(make_site):
    s = make_site()
    _inject(s.root, '''
def _test_die_soon():
    import socket as _s, time as _tt
    while True:
        try:
            _s.create_connection(("127.0.0.1", _server_port()), timeout=0.2).close()
            break
        except OSError:
            _tt.sleep(0.1)
    _tt.sleep(0.8)
    print("テスト用: わざと落ちます", flush=True)
    os._exit(5)
''')
    p = s.root / "app.py"
    p.write_text(p.read_text("utf-8").replace(
        "    _quiet_status_logs()\n",
        "    _quiet_status_logs()\n    threading.Thread(target=_test_die_soon, daemon=True).start()\n",
        1), "utf-8")
    r = s.run("start", "--no-browser")
    assert r.returncode == 1 and "起動した直後に本体が止まりました" in r.out, r.out
    assert "わざと落ちます" in r.out


# ── 5. ウィンドウを閉じて落とした後：管理情報を片付けて、また起動できる ────────
def test_ウィンドウを閉じた後(make_site):
    s = make_site()
    assert s.run("start", "--no-browser").returncode == 0
    s.servers()[0].kill()                                # ウィンドウを閉じた＝後始末なしで消える
    time.sleep(0.5)
    assert (s.root / "run" / "server.json").exists()
    r = s.run("health", "--quick")
    assert "前回の管理情報（run/server.json）が残っています" in r.out, r.out
    r = s.run("start", "--no-browser")
    assert r.returncode == 0 and "前回の管理情報が残っていたので片付けました" in r.out, r.out
    s.servers()[0].kill()
    time.sleep(0.5)
    r = s.run("stop")
    assert r.returncode == 0 and "片付けました" in r.out, r.out
    assert not (s.root / "run" / "server.json").exists()


# ── 6. 残った子プロセス（ブラウザ部品など）を片付ける ─────────────────────────
def test_残った子プロセスを片付ける(make_site):
    s = make_site(inject=[SPAWN])
    assert s.run("start", "--no-browser").returncode == 0
    kid = s.post("/api/_test/spawn")["pid"]
    assert psutil.pid_exists(kid)
    r = s.run("stop")
    assert r.returncode == 0, r.out
    assert "残っていた関連プロセスを終了します" in r.out
    time.sleep(0.5)
    assert not psutil.pid_exists(kid) or psutil.Process(kid).status() == psutil.STATUS_ZOMBIE


# ── 7. 続けて2回押しても本体は1つ ────────────────────────────────────────
def test_同時に2回起動しても1つ(make_site):
    s = make_site()
    results = []

    def go():
        results.append(s.run("start", "--no-browser"))
    ts = [threading.Thread(target=go) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert [r.returncode for r in results] == [0, 0], [r.out for r in results]
    assert len(s.servers()) == 1
    assert s.run("stop").returncode == 0


# ── 8. 別のフォルダの本体には手を出さない ─────────────────────────────────
def test_別のフォルダの本体は止めない(make_site):
    a = make_site("a")
    b = make_site("b", port=a.port)
    assert a.run("start", "--no-browser").returncode == 0
    r = b.run("start", "--no-browser")
    assert r.returncode == 1 and "別のフォルダの抽出ロイド君" in r.out, r.out
    r = b.run("stop")
    assert r.returncode == 2 and "このフォルダの stop_all.bat からは止めません" in r.out, r.out
    assert len(a.servers()) == 1 and b.servers() == []
    assert a.run("stop").returncode == 0

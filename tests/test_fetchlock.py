# -*- coding: utf-8 -*-
"""取得は1度に1つ（core/fetchlock.py）。別のプロセスを本当に動かして確かめる。ネットには出ない。"""

import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import app as app_module
import cli
from core import fetchlock, jobs, runner, store

ROOT = Path(__file__).resolve().parent.parent
HOLDER = """
import sys, time
sys.path.insert(0, sys.argv[1])
from core import fetchlock
fetchlock.ROOT = sys.argv[2]
lock = fetchlock.acquire(sys.argv[3], "コマンド", {})
print("held" if lock else "busy", flush=True)
sys.stdin.readline()
if lock:
    lock.release()
"""


def _spawn(root, mode="batch_stop"):
    p = subprocess.Popen([sys.executable, "-c", HOLDER, str(ROOT), str(root), mode],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
    p.answer = p.stdout.readline().strip()
    return p


@pytest.fixture(autouse=True)
def _db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "t.db"), raising=False)
    store.init_db()
    monkeypatch.setattr(jobs, "JOBS", {})


@pytest.fixture
def holder(tmp_path):
    p = _spawn(tmp_path)
    assert p.answer == "held"
    yield p
    p.kill()
    p.wait()


def _no_fetch(monkeypatch):
    called = []
    monkeypatch.setattr(runner, "_run_job_tracked", lambda job: called.append(job.mode) or job.finish("done"))
    return called


def test_2つ同時に始めて1つだけ動く(tmp_path):
    ps = [subprocess.Popen([sys.executable, "-c", HOLDER, str(ROOT), str(tmp_path), "prices"],
                           stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) for _ in range(3)]
    try:
        assert sorted(p.stdout.readline().strip() for p in ps) == ["busy", "busy", "held"]
    finally:
        for p in ps:
            p.kill()
            p.wait()


def test_強制終了しても次は始められる(tmp_path, holder):
    assert fetchlock.acquire("prices", "画面") is None
    holder.kill()                                    # 片付けをさせずに落とす
    holder.wait()
    assert (tmp_path / "run" / "fetch.json").exists()  # 古い印は残るが、
    assert fetchlock.other() is None                   # 動いているとは見なさない
    lock = fetchlock.acquire("prices", "画面")
    assert lock
    assert json.loads((tmp_path / "run" / "fetch.json").read_text(encoding="utf-8"))["mode"] == "prices"
    lock.release()
    assert not (tmp_path / "run" / "fetch.json").exists()


def test_ほかで取得中ならコマンドは始めずに3で終わる(holder, monkeypatch, capsys):
    called = _no_fetch(monkeypatch)
    assert cli._run_and_print("prices", [], {}) == 3
    assert called == [] and jobs.JOBS == {}
    assert "ほかの取得が動いています（コマンド" in capsys.readouterr().out


def test_ほかで取得中なら画面は始めずに理由を返す(holder, monkeypatch):
    called = _no_fetch(monkeypatch)
    r = app_module.app.test_client().post("/api/start", json={"mode": "batch_stop"})
    assert r.status_code == 409
    assert "ほかの取得が動いています" in r.get_json()["error"]
    assert called == []


def test_確認のすき間に始まったときも動かさない(holder, monkeypatch):
    called = _no_fetch(monkeypatch)
    job = jobs.create("prices", [], {})
    runner.run_job(job)
    assert called == [] and job.state == "error"
    assert "ほかの取得が動いています" in job.note


def test_鍵を持つコマンドの中と一括の子は止まらない(monkeypatch):
    called = _no_fetch(monkeypatch)
    lock = fetchlock.acquire("batch_stop", "コマンド")
    for key in ("lock_held", "is_child"):
        job = jobs.create("prices", [], {})
        setattr(job, key, True)
        runner.run_job(job)
        assert job.state == "done"
    lock.release()
    assert len(called) == 2


def test_コマンドは終わったら鍵を外す(monkeypatch):
    seen = []
    monkeypatch.setattr(cli, "_run_with_lock", lambda *a: seen.append(fetchlock._held is not None) or 0)
    assert cli._run_and_print("prices", [], {}) == 0
    assert seen == [True] and fetchlock._held is None
    assert fetchlock.acquire("prices", "画面")
    fetchlock._held.release()


def test_失敗しても鍵を外す(monkeypatch):
    def boom(job):
        raise RuntimeError("x")
    monkeypatch.setattr(runner, "_run_job_tracked", boom)
    with pytest.raises(RuntimeError):
        runner.run_job(jobs.create("prices", [], {}))
    assert fetchlock._held is None


def test_前の片付けが終わるのを待ってから始める(monkeypatch):
    """「終わった」と出た直後に続けて始めても断らない。"""
    called = _no_fetch(monkeypatch)
    lock = fetchlock.acquire("prices", "画面")
    threading.Thread(target=lambda: (time.sleep(0.5), lock.release())).start()
    job = jobs.create("indicators", [], {})
    runner.run_job(job)
    assert called == ["indicators"] and job.state == "done"


def test_市場データの直接取得も重ねない(holder, monkeypatch):
    from core import market225
    monkeypatch.setattr(market225, "fetch_live", lambda *a, **k: pytest.fail("取得した"))
    r = app_module.app.test_client().post("/api/market/fetch", json={"sources": []})
    assert r.status_code == 409
    args = SimpleNamespace(list=False, ingest=None, fetch=True, export=None, sources=None)
    monkeypatch.setattr(market225, "SOURCES", {})
    try:
        assert cli.cmd_market(args) == 3
    except AttributeError as e:                      # 引数の名前が変わったら気づく
        pytest.fail(str(e))


def test_設定で切れる(holder):
    off = {"fetch_lock_enabled": False}
    assert fetchlock.other(off) is None
    lock = fetchlock.acquire("prices", "画面", off)
    assert lock
    lock.release()


def test_鍵を作れないときは始めない(monkeypatch, capsys):
    def denied(*a, **k):
        raise PermissionError("書けません")
    called = _no_fetch(monkeypatch)
    monkeypatch.setattr(fetchlock, "_open", denied)
    assert cli._run_and_print("prices", [], {}) == 1
    job = jobs.create("prices", [], {})
    runner.run_job(job)
    assert called == [] and job.state == "error" and "作れません" in job.note

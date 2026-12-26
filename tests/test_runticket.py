# -*- coding: utf-8 -*-
"""統合運転の札（core/runticket.py）。札が有効な間は予約の取得を見送る。ネットには出ない。"""

import json
from datetime import datetime, timedelta

import pytest

import app as A
import cli
from core import runticket, store, triggerlog
from core.settings import save_settings
from core.utils import JST, jst_now

MODE = "jpx"


class _Stop(BaseException):
    """予約のくり返しを1回で止める。"""


@pytest.fixture
def setup(tmp_path, monkeypatch):
    """T_N_E・DB・設定は一時フォルダ。取得は数えるだけ。"""
    root = tmp_path / "T_N_E"
    (root / "連携").mkdir(parents=True)
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "t.db"))
    store.init_db()
    monkeypatch.setattr(A.jobmod, "JOBS", {})
    monkeypatch.setitem(A._ticket_state, "said", None)
    now = datetime.now()
    hm = (now - timedelta(minutes=1)).strftime("%H:%M") if now.hour or now.minute else "00:00"
    save_settings({"tne_root": str(root), "trigger_enabled": True, "trigger_times": [], "trigger_holiday_skip": False,
                   "trigger_plan": [[hm, MODE]]})
    ran = []
    monkeypatch.setattr(A, "run_job", lambda job: ran.append(job.mode) or job.finish("done"))

    class Now:                                       # スレッドを使わず、その場で動かす
        def __init__(self, target, args=(), daemon=None):
            self.go = lambda: target(*args)

        def start(self):
            self.go()
    monkeypatch.setattr(A.threading, "Thread", Now)
    return root / "連携" / "運転の札.json", ran


def ticket(p, day=None, minutes=60, **over):
    now = jst_now()
    p.write_text(json.dumps({
        "schema_version": "tool-link/1", "data_type": "run.ticket", "run_id": "r1", "session": "morning",
        "target_date": (day or now.date()).isoformat(),
        "started_at": now.isoformat(), "expires_at": (now + timedelta(minutes=minutes)).isoformat(), **over},
        ensure_ascii=False), encoding="utf-8")


def tick(monkeypatch):
    import time

    def stop(sec):
        raise _Stop
    monkeypatch.setattr(time, "sleep", stop)
    with pytest.raises(_Stop):
        A._scheduler_loop()


def test_札が無ければ今までどおり1回動く(setup, monkeypatch):
    _, ran = setup
    tick(monkeypatch)
    assert ran == [MODE]


def test_今日の札があれば予約は0回で理由が残る(setup, monkeypatch, capsys):
    p, ran = setup
    ticket(p)
    tick(monkeypatch)
    assert ran == []
    ev = [e for e in triggerlog.load()["events"] if e["mode"] == MODE]
    assert ev[-1]["result"] == "見送り" and "統合運転の実行中（朝・" in ev[-1]["reason"]
    assert "予約の取得を見送ります" in capsys.readouterr().out


@pytest.mark.parametrize("kw", [{"minutes": -1}, {"day": jst_now().date() - timedelta(days=1)},
                                {"day": jst_now().date() + timedelta(days=1)}])
def test_期限切れと別の日の札は効かない(setup, monkeypatch, kw):
    p, ran = setup
    ticket(p, **kw)
    tick(monkeypatch)
    assert ran == [MODE]


@pytest.mark.parametrize("text", ["", "{", "[]", "null", "{}", '{"target_date": 5}',
                                  '{"target_date": "%s"}', '{"target_date": "%s", "expires_at": "あとで"}'])
def test_壊れた札では取得せず知らせる(setup, monkeypatch, text):
    p, ran = setup
    p.write_text(text.replace("%s", jst_now().date().isoformat()), encoding="utf-8")
    sent = []
    from core import alerts
    monkeypatch.setattr(alerts, "post_webhook", lambda url, msg, **k: sent.append(msg))
    monkeypatch.setattr(runticket, "_load", lambda q: json.loads(p.read_text(encoding="utf-8")))
    save_settings({"alert_enabled": True, "alert_webhook": "https://hooks.example.com/x"})
    tick(monkeypatch)
    assert ran == []
    assert "読めません" in triggerlog.load()["events"][-1]["reason"]
    assert len(sent) == 1
    A._run_ticket(A.load_settings())                 # 同じ状態なら、くり返し知らせない
    assert len(sent) == 1


def test_設定で切れる(setup, monkeypatch):
    p, ran = setup
    ticket(p)
    save_settings({"run_ticket_enabled": False})
    tick(monkeypatch)
    assert ran == [MODE]


def test_見張りと自動抽出と更新待ちも見送る(setup, monkeypatch):
    p, ran = setup
    ticket(p)
    from core import autoget, freshness
    for m in (autoget, freshness):
        monkeypatch.setattr(m, "tick", lambda *a, **k: pytest.fail("動いた"))
    save_settings({"autoget_enabled": True})
    A._autoget_tick()
    ok, _, why = A._watch_fire(MODE)
    assert not ok and "実行中" in why                # この言葉があると、あとで自動で取り直す
    assert ran == []


def test_人の操作とコマンドは止めない(setup, monkeypatch):
    p, ran = setup
    ticket(p)
    assert A._watch_fire(MODE, manual=True)[0]
    assert A.app.test_client().post("/api/start", json={"mode": MODE}).status_code == 200
    assert ran == [MODE, MODE]
    monkeypatch.setattr(cli, "_run_with_lock", lambda *a: 0)
    assert cli._run_and_print(MODE, ["BULK"], {}) == 0


def test_時差の違う期限も日本時間で比べる(setup):
    p, _ = setup
    ticket(p, target_date="2026-12-28", expires_at="2026-12-27T23:55:00+00:00")   # 日本時間 08:55
    cfg = A.load_settings()
    at = lambda h, m: runticket.check(cfg, datetime(2026, 12, 28, h, m, tzinfo=JST))[0]
    assert at(8, 54) == runticket.ACTIVE and at(8, 55) == runticket.OFF

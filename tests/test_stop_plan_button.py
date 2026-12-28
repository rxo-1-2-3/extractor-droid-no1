# -*- coding: utf-8 -*-
"""「仲良し君用の自動取得を入れる」と、朝の予定を締め切りまで追いかける動き。ネットには出ない。"""

from datetime import datetime

import pytest

import app as A
from core import scheduler, triggerlog
from core.settings import DEFAULT_SETTINGS, MODES, load_settings, save_settings

def BIZ(d):
    return d.weekday() < 5


OLD = {"trigger_enabled": True, "trigger_mode": "batch", "trigger_times": ["08:45"], "trigger_plan": [],
       "jpts_wait_until": "06:15"}
MON = (2026, 12, 28)


def _due(cfg, h, m, running=False):
    return scheduler.due_triggers(cfg, datetime(*MON, h, m), set(), running=running, is_business=BIZ,
                                  mode_ok=lambda x: x in MODES)


def test_button_puts_both_and_removes_the_big_batch():
    got = {**OLD, **scheduler.stop_plan_patch(OLD)}
    assert got["trigger_enabled"] and got["trigger_times"] == [] and got["jpts_wait_until"] == "06:15"
    assert got["trigger_plan"] == [["05:30", "batch_stop_pre"], ["17:30", "batch_stop"]]
    assert _due(got, 8, 45) == []


def test_button_keeps_other_plans_and_is_repeatable():
    cfg = {"trigger_mode": "jpx", "trigger_times": ["16:00"],
           "trigger_plan": [["12:00", "taisyaku"], ["6:00", "batch_stop_pre"], ["09:00", "batch"]]}
    once = {**cfg, **scheduler.stop_plan_patch(cfg)}
    assert once["trigger_times"] == ["16:00"]
    assert once["trigger_plan"] == [["05:30", "batch_stop_pre"], ["12:00", "taisyaku"], ["17:30", "batch_stop"]]
    assert {**once, **scheduler.stop_plan_patch(once)} == once


@pytest.mark.parametrize("h,m,n", [(5, 29, 0), (5, 30, 1), (7, 0, 1), (8, 15, 1), (8, 16, 0)])
def test_morning_is_chased_until_the_deadline(h, m, n):
    cfg = {**OLD, **scheduler.stop_plan_patch(OLD)}
    assert [d["mode"] for d in _due(cfg, h, m)] == ["batch_stop_pre"] * n


def test_evening_is_chased_until_eight():
    """15:50 の「一覧 大引け」が 17:30 にまだ動いていても、終わってから始める。"""
    cfg = {**OLD, **scheduler.stop_plan_patch(OLD)}
    assert _due(cfg, 18, 30, running=True)[0]["wait"] is True
    assert [d["mode"] for d in _due(cfg, 18, 31)] == ["batch_stop"]
    assert len(_due(cfg, 20, 0)) == 1 and _due(cfg, 20, 1) == []


def test_other_plans_keep_the_usual_catchup():
    cfg = {**OLD, "trigger_plan": [["12:00", "taisyaku"]]}
    assert len(_due(cfg, 12, 10)) == 1 and _due(cfg, 12, 11) == []


def test_morning_waits_for_a_running_job_until_the_deadline():
    cfg = {**OLD, **scheduler.stop_plan_patch(OLD)}
    assert _due(cfg, 7, 0, running=True)[0]["wait"] is True
    assert _due(cfg, 8, 15, running=True)[0]["wait"] is False


def test_not_called_missed_while_still_chasing():
    cfg = {**OLD, **scheduler.stop_plan_patch(OLD)}
    since = datetime(*MON, 0, 0)

    def missed(h, m):
        return scheduler.missed_triggers(cfg, datetime(*MON, h, m), set(), BIZ, since=since)
    assert missed(8, 15) == []
    assert [x["time"] for x in missed(8, 17)] == ["05:30"]


def test_waiting_ends_before_the_6am_forecast_gives_up():
    """仲良し君の 6:00 の予想は取得が終わるのを30分まで待つ。待ちを延ばすと予想も7:00の配信も間に合わない。"""
    assert DEFAULT_SETTINGS["jpts_wait_until"] == "06:15"


def test_api_saves_and_answers():
    save_settings(OLD)
    r = A.app.test_client().post("/api/stop-plan")
    assert r.status_code == 200
    assert "05:30" in r.json["plan"] and "17:30" in r.json["plan"] and "08:45" in r.json["before"]
    cfg = load_settings()
    assert cfg["trigger_times"] == []
    assert triggerlog._plan(cfg) == [["05:30", "batch_stop_pre"], ["17:30", "batch_stop"]]

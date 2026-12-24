"""まだ更新されていなかったときの取り直し（core/freshness.py）。時刻と表を差し替えて、通信せずに確かめる。"""

import threading
from datetime import datetime
from types import SimpleNamespace

import pandas as pd
import pytest

from core import freshness as fr
from core import runner
from core.jobs import Job
from core.listbatch import LIST_MODES, MERGES
from core.settings import MODES

CFG = {"stale_retry_enabled": True, "stale_retry_min": 15}


def at(hhmm, day=24):
    h, m = map(int, hhmm.split(":"))
    return datetime(2026, 12, day, h, m)


def child(mode, list_mode="batch_list_evening", codes=("BULK",)):
    logs = []
    return SimpleNamespace(mode=mode, opts={"list_mode": list_mode}, tickers=list(codes), error_urls=[],
                           log=lambda lv, m: logs.append((lv, m)), logs=logs, stop_flag=threading.Event())


def seen(mode, payload, now, **kw):
    job = child(mode, **kw)
    fr.check(job, payload, now)
    return job.fresh_result.get(mode, {})


def zandaka(day):
    return {"銘柄別残高一覧": pd.DataFrame({"申込日": [day], "コード": ["1301"]})}


def parent(result, mode="batch_list_evening", codes=("7203.T",), opts=None):
    j = child(mode, codes=codes)
    j.opts, j.fresh_result = opts or {}, result
    return j


def test_date_column_tells_old_from_new():
    # 銘柄別残高一覧（確報）は翌営業日の12:00ごろに出る。12-24 の夕方に 12-24 の分は出ないので、12-23 の分で新しい
    assert seen("taisyaku", zandaka("2026/12/23"), at("18:30")) == {"銘柄別残高一覧": ""}
    assert "2026-12-22 の分でした（2026-12-23 の分を待っています）" in \
        seen("taisyaku", zandaka("2026/12/22"), at("18:30"))["銘柄別残高一覧"]
    assert seen("taisyaku", zandaka("20261224"), at("18:30")) == {"銘柄別残高一覧": ""}
    # 朝は前の営業日の分でよい。夕方のボタンを朝に押したときも、まだ出ていないものは待たない
    assert seen("taisyaku", zandaka("2026/12/23"), at("06:30"), list_mode="batch_list_morning") == {"銘柄別残高一覧": ""}
    assert seen("taisyaku", zandaka("2026/12/23"), at("08:00")) == {"銘柄別残高一覧": ""}
    # 土曜は金曜の分。ただし金曜の分は月曜の12:00に出るので、木曜の分でよい（週末に取り直さない）
    assert seen("taisyaku", zandaka("2026/12/25"), at("18:30", 26)) == {"銘柄別残高一覧": ""}
    assert seen("taisyaku", zandaka("2026/12/24"), at("18:30", 26)) == {"銘柄別残高一覧": ""}


def test_release_time_model_with_real_snapshot():
    """2026-12-16 04:37〜07:37 に実際に取ったデータの日付（その時点で出ていた分）で確かめる。

    朝（07:40）に押すと、前の営業日（12-15）の分を待つ。まだ出ていないものは、出る見込みの時刻から取り直す。
    """
    now = datetime(2026, 12, 16, 7, 40)
    real = {"taisyaku": {"銘柄別残高一覧": pd.DataFrame({"申込日": ["2026/12/14"]}),
                         "品貸料率一覧": pd.DataFrame({"貸借申込日": ["20261214"]})},
            "jpts": {"Japannext_2026-12-15_FSA四本値_昼": pd.DataFrame({"seccode": ["1301"]}),
                     "Japannext_2026-12-14_FSA日報_株式": pd.DataFrame({"seccode": ["1301"]}),
                     "Japannext_2026-12-14_FSA四本値_夜": pd.DataFrame({"seccode": ["1301"]})},
            "odx": {"ODX日報_株券_2026-12-15": pd.DataFrame({"コード": ["1301"]})}}
    ready = {}
    for mode, payload in real.items():
        job = child(mode, list_mode="batch_list_morning")
        fr.check(job, payload, now)
        for sheet, why in job.fresh_result.get(mode, {}).items():
            ready[sheet] = (why, (job.fresh_ready.get(mode) or {}).get(sheet))
    hm = {s: datetime.fromtimestamp(t).strftime("%H:%M") if t else "" for s, (_w, t) in ready.items()}
    assert hm == {"銘柄別残高一覧": "12:00", "品貸料率一覧": "12:00", "FSA四本値_昼": "",
                  "FSA日報_株式": "12:30", "FSA四本値_夜": "12:30", "ODX日報_株券": ""}
    assert ready["FSA四本値_昼"][0] == "" and ready["ODX日報_株券"][0] == ""       # 出ている分は新しい
    assert "12:00 ごろに出る見込み" in ready["銘柄別残高一覧"][0]


def test_reachable_and_wait_for_the_release_time():
    from datetime import date
    # 金曜の分は月曜12:00。土曜の夕方に狙えるのは木曜の分
    assert fr.reachable("taisyaku", "銘柄別残高一覧", date(2026, 12, 25), at("18:30", 26))[0] == date(2026, 12, 24)
    assert fr.reachable("jpts", "FSA四本値_昼", date(2026, 12, 24), at("17:30"))[0] == date(2026, 12, 24)
    assert fr.reachable("karauri", "空売り_新規", date(2026, 12, 24), at("17:30")) == (date(2026, 12, 24), None)
    late = {"jpts": {"FSA四本値_昼": "古い"}}
    job = parent(late)
    job.fresh_ready = {"jpts": {"FSA四本値_昼": at("18:00").timestamp()}}
    fr.register(job, CFG, at("17:30"))
    assert fr.status(CFG, at("17:31"))["pending"][0]["next_at"] == "18:00"
    calls = []
    start = lambda m, o, c: calls.append(o) or object()                       # noqa: E731
    assert fr.tick(CFG, at("17:50"), start) is None and not calls             # 出る見込みの時刻より前は取らない
    assert fr.tick(CFG, at("18:01"), start) == "batch_list_evening"
    assert calls[0]["fresh_items"] == {"jpts": ["FSA四本値_昼"]}


def test_date_in_the_sheet_name():
    old = {"Japannext_2026-12-23_FSA四本値_昼": pd.DataFrame({"seccode": ["1301"]})}
    new = {"Japannext_2026-12-24_FSA四本値_昼": pd.DataFrame({"seccode": ["1301"]})}
    assert seen("jpts", old, at("18:30"))["FSA四本値_昼"]
    assert seen("jpts", new, at("18:30")) == {"FSA四本値_昼": ""}


def test_same_content_as_the_previous_day_is_old():
    a, b = ({"空売り_新規": pd.DataFrame({"銘柄コード": [c]})} for c in ("1301", "1302"))
    assert seen("karauri", a, at("18:30", 23)) == {"空売り_新規": ""}      # はじめては比べられない
    assert "同じ中身" in seen("karauri", a, at("18:30"))["空売り_新規"]
    assert seen("karauri", b, at("18:45")) == {"空売り_新規": ""}
    assert seen("karauri", b, at("19:00")) == {"空売り_新規": ""}          # 同じ日に2回取っても古いとは言わない


def test_empty_unreadable_and_limited():
    msg = pd.DataFrame({"Message": ["データなし"]})
    assert seen("karauri", {"空売り_新規": msg}, at("18:30")) == {"空売り_新規": "まだ取れません"}
    # 日付が読めない表は、古いと決めつけない
    assert seen("taisyaku", {"銘柄別残高一覧": pd.DataFrame({"x": [1]})}, at("18:30")) == {"銘柄別残高一覧": ""}
    job = child("taisyaku")
    job.error_urls = [{"url": "u", "reason": "HTTP Error 403: Forbidden"}]
    fr.check(job, zandaka("2026/12/23"), at("18:30"))
    assert job.fresh_result == {"taisyaku": {"銘柄別残高一覧": ""}}


def test_only_list_buttons_are_checked():
    job = child("taisyaku", list_mode=None)
    fr.check(job, zandaka("2026/12/23"), at("18:30"))
    assert not hasattr(job, "fresh_result")


def test_too_many_codes_are_not_retried():
    df = {"JPX株価_現在値": pd.DataFrame({"日付": ["2026/12/23"]})}
    codes = [f"{i}.T" for i in range(1000, 1300)]
    assert seen("jpxquote", df, at("18:30"), codes=codes[:3])
    assert seen("jpxquote", df, at("18:30"), codes=codes) == {}


def test_retry_every_15_minutes_until_it_arrives_then_rebuild_merges():
    late = {"taisyaku": {"銘柄別残高一覧": "古い"}, "karauri": {"空売り_新規": ""}}
    fr.register(parent(late), CFG, at("18:30"))
    [row] = fr.status(CFG, at("18:31"))["pending"]
    assert (row["sheet"], row["next_at"], row["tries"]) == ("銘柄別残高一覧", "18:45", 0)

    calls = []

    def start(mode, opts, codes):
        calls.append((mode, opts, codes))
        return object()

    assert fr.tick(CFG, at("18:44"), start) is None and not calls
    assert fr.tick(CFG, at("18:45"), lambda *a: None) is None                # ほかの取得中は次の回へ
    assert fr.tick(CFG, at("18:46"), start) == "batch_list_evening"
    want = {"batch_include": ["taisyaku"], "fresh_items": {"taisyaku": ["銘柄別残高一覧"]}}
    assert calls == [("batch_list_evening", want, ["7203.T"])]
    fr.register(parent(late, opts=want), CFG, at("18:47"))                   # まだ古い → また15分後
    assert fr.status(CFG, at("18:47"))["pending"][0]["next_at"] == "19:02"
    assert fr.status(CFG, at("18:47"))["pending"][0]["tries"] == 1
    fr.register(parent({"taisyaku": {"銘柄別残高一覧": ""}}, opts=want), CFG, at("19:03"))
    assert fr.status(CFG, at("19:03"))["pending"] == []
    fr.tick(CFG, at("19:03"), start)                                         # そろったので、まとめを作り直す
    assert calls[-1][1] == {"batch_include": MERGES}
    assert fr.tick(CFG, at("23:00"), start) is None and len(calls) == 2


def test_stops_at_the_limit_next_day_off_and_cancel():
    late = {"taisyaku": {"銘柄別残高一覧": "古い"}}
    fr.register(parent(late), CFG, at("18:30"))
    start = lambda *a: object()                                             # noqa: E731
    assert fr.tick(CFG, at("18:46", 25), start) is None                     # 次の日には持ち越さない
    assert fr.tick({**CFG, "stale_retry_enabled": False}, at("18:46"), start) is None
    state = fr._load()
    state["pending"]["batch_list_evening"]["tries"] = fr.MAX_TRIES
    fr._save(state)
    assert fr.tick(CFG, at("18:46"), start) is None
    fr.cancel()
    assert fr.status(CFG, at("18:46"))["pending"] == []


def test_stop_button_and_off_do_not_register():
    late = {"taisyaku": {"銘柄別残高一覧": "古い"}}
    job = parent(late)
    job.stop_flag.set()
    fr.register(job, CFG, at("18:30"))
    fr.register(parent(late), {**CFG, "stale_retry_enabled": False}, at("18:30"))
    assert fr._load()["pending"] == {}


def test_broken_state_file_and_minimum_interval():
    with open(fr.STATE_PATH, "w") as f:
        f.write("{")
    assert fr.status({"stale_retry_min": 1})["retry_min"] == fr.MIN_INTERVAL


def test_every_check_is_a_real_mode():
    listed = {m for v in LIST_MODES.values() for m in v["batch_modes"]}
    for mode, *_ in fr.CHECKS:
        assert mode in MODES and mode in listed


@pytest.mark.parametrize("mode,key", [("taisyaku", "include"), ("kabutan_night", "kabutan_items")])
def test_batch_retry_takes_only_the_late_file(monkeypatch, tmp_path, mode, key):
    """run_batch が、更新待ちのファイルだけを子に取らせ、子の結果を親へ集める。"""
    from core import exporter
    monkeypatch.setattr(exporter, "OUT_DIR", str(tmp_path))
    got = []

    def fake(job):
        got.append((job.mode, dict(job.opts)))
        job.fresh_result = {job.mode: {"X": ""}}
        job.finish("done")

    monkeypatch.setattr(runner, "run_job", fake)
    job = Job("batch_list_evening", ["7203.T"],
              {"batch_include": [mode], "fresh_items": {mode: ["X"]}, "sleep_min": 0})
    runner.run_batch(job, "xlsx")
    assert got[0][0] == mode and got[0][1][key] == ["X"]
    assert got[0][1]["list_mode"] == "batch_list_evening"
    assert job.fresh_result == {mode: {"X": ""}}


def test_whole_flow_from_button_to_retry(monkeypatch, tmp_path):
    """本物の run_job で：古い中身→更新待ち→取り直し→そろう。失敗は代わりつきで読める。取得先だけ差し替え。"""
    from core import bulk, errorhelp, exporter
    from core import settings as st
    for m in (st, exporter):
        monkeypatch.setattr(m, "OUT_DIR", str(tmp_path / "out"))
    (tmp_path / "out").mkdir()
    day, asked = ["2026/12/22"], []

    def fake(job):
        asked.append(job.opts.get("include"))
        return {**zandaka(day[0]), "品貸料率一覧": pd.DataFrame({"エラー": ["HTTP Error 503"]})}

    monkeypatch.setitem(bulk.BULK, "taisyaku", fake)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return at("18:30")

    monkeypatch.setattr(fr, "datetime", Clock)
    first = Job("batch_list_evening", ["BULK"], {"batch_include": ["taisyaku"], "sleep_min": 0})
    runner.run_job(first)
    rows = {r["sheet"]: r["why"] for r in fr.status(CFG, at("18:31"))["pending"]}
    assert "2026-12-22 の分でした" in rows["銘柄別残高一覧"] and rows["品貸料率一覧"] == "まだ取れません"
    d = errorhelp.load(job_id=first.id)
    [x] = d["items"]
    assert (x["sheet"], x["file"], x["reason"]) == ("品貸料率一覧", "shina.csv", "HTTP Error 503")
    assert [a["sheet"] for a in x["alternatives"]] == ["ODX品貸料率"]

    day[0] = "2026/12/23"
    assert fr.tick(CFG, at("18:46"), lambda m, o, c: runner.run_job(Job(m, c or ["BULK"], o)) or 1)
    assert sorted(asked[-1]) == ["品貸料率一覧", "銘柄別残高一覧"]
    assert [r["sheet"] for r in fr.status(CFG, at("18:47"))["pending"]] == ["品貸料率一覧"]

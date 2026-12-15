"""ストップ高安予想へのつなぎ（取得記録・時刻ごとのモード・Japannext の待ち・TDnet の期間）。

予想側（仲良し君 nakayoshikun）の `python -m stoppred collect` が、output/manifest/ の取得記録を
読んで予想日のフォルダにファイルを集める。ここではその取得記録が正しく残るか、
前営業日の分を待つか、時刻ごとに別のモードが動くかを、通信せずに確かめる。
"""

import json
import os
import threading
import unittest
from datetime import date, datetime
from types import SimpleNamespace
from unittest import mock

import pandas as pd
import pytest

from core import bulk, exporter, manifest, preferences, runner, scheduler, tdnet
from core.settings import MODES


def biz(d):
    return d.weekday() < 5


class FakeJob:
    def __init__(self, mode, opts=None, is_child=False):
        self.id = f"job-{mode}"
        self.mode = mode
        self.opts = dict(opts or {})
        self.logs = []
        self.is_child = is_child
        self.state = "running"
        self.note = ""
        self.stop_flag = threading.Event()
        self.total = self.done = self.rows = 0
        self.current = ""

    def log(self, level, msg):
        self.logs.append((level, msg))


@pytest.fixture
def out_dir(tmp_path, monkeypatch):
    """output/ を作業用フォルダへ向ける（原本・表・取得記録の置き場）。"""
    import core.settings as settings_mod
    out = tmp_path / "output"
    raw = out / "raw"
    raw.mkdir(parents=True)
    monkeypatch.setattr(settings_mod, "OUT_DIR", str(out))
    monkeypatch.setattr(bulk, "RAW_DIR", str(raw))
    monkeypatch.setattr(exporter, "OUT_DIR", str(out))
    monkeypatch.setattr(bulk.store, "register_bulk_file", lambda *a, **k: None)
    return out


# ── 取得記録 ────────────────────────────────────────────────────────────

def test_manifest_lists_raw_parsed_and_export(out_dir):
    job = FakeJob("batch_stop_pre")
    manifest.begin(job)
    manifest.enter_child("jpts")
    p1 = bulk._save_raw("pts", "FSA四本値_夜", ".csv", b"a,b\n1,2\n", 1, job=job)
    p2 = bulk._save_parsed_csv("pts", "Japannext_2026-12-08_FSA四本値_夜",
                               pd.DataFrame({"証券コード": ["1301"], "v": [1]}))
    bulk._save_raw("pts", "FSA四本値_夜", ".csv", b"a,b\n1,2\n", 1, job=job)   # 同じ中身の再取得
    manifest.leave_child()
    p3 = exporter.export("jpts", {"表": pd.DataFrame({"a": [1]})}, "xlsx")
    job.state = "done"
    path = manifest.finish(job)

    assert path and os.path.dirname(path) == str(out_dir / "manifest")
    rec = json.loads(open(path, encoding="utf-8").read())
    assert rec["schema"] == "extractor-manifest/1"
    assert rec["mode"] == "batch_stop_pre" and rec["state"] == "done"
    kinds = [(f["kind"], f["mode"], f["reused"]) for f in rec["files"]]
    assert kinds == [("raw", "jpts", False), ("parsed", "jpts", False),
                     ("raw", "jpts", True), ("export", "batch_stop_pre", False)]
    # output/ からの相対パス（PC を移っても予想側が output の場所だけで引ける）
    today = date.today().isoformat()
    assert rec["files"][0]["path"] == f"raw/{today}/pts_FSA四本値_夜.csv"
    assert rec["files"][1]["path"] == f"raw/{today}/pts_Japannext_2026-12-08_FSA四本値_夜.csv"
    assert rec["files"][3]["path"] == os.path.basename(p3)
    assert all(os.path.exists(out_dir / f["path"]) for f in rec["files"])
    assert rec["files"][0]["sha256"] and rec["files"][0]["size"] == len(b"a,b\n1,2\n")
    assert p1 and p2
    assert manifest.active() is None


def test_child_job_does_not_open_its_own_record(out_dir):
    parent = FakeJob("batch_stop")
    manifest.begin(parent)
    child = FakeJob("jax", is_child=True)
    assert manifest.begin(child) is None
    assert manifest.finish(child) is None          # 子からは閉じない
    assert manifest.active() is not None
    parent.state = "done"
    assert manifest.finish(parent)


def test_nothing_is_recorded_without_a_job(out_dir):
    assert manifest.active() is None
    bulk._save_raw("jax", "JAX_全銘柄_デイ", ".csv", b"x", 1)
    assert not (out_dir / "manifest").exists()


def test_manifest_can_be_turned_off(out_dir, monkeypatch):
    monkeypatch.setattr(manifest, "_enabled", lambda: False)
    assert manifest.begin(FakeJob("batch_stop")) is None


def test_run_job_writes_manifest_for_batch(out_dir, monkeypatch):
    """run_job → run_batch → 子の run_job まで通して、1つの取得記録に子の分が入る。"""
    from core import jobs as jobmod

    def fake_bulk(job):
        bulk._save_raw("jax", "JAX_全銘柄_ナイト", ".csv", b"id,symbol\n1,1301\n", 1, job=job)
        return {"JAX_全銘柄_ナイト": pd.DataFrame({"symbol": ["1301"]})}

    monkeypatch.setitem(bulk.BULK, "jax", fake_bulk)
    monkeypatch.setattr(runner.store, "fetch_prices", lambda *a, **k: pd.DataFrame())
    monkeypatch.setattr(runner.store, "fetch_indicators", lambda *a, **k: pd.DataFrame())
    monkeypatch.setattr(runner, "_append_by_source", lambda job: None)
    monkeypatch.setattr(runner, "_write_lineage", lambda job: None)
    for name in ("record_job", "record_failures", "save_job_log"):
        monkeypatch.setattr(jobmod.store, name, lambda *a, **k: None, raising=False)
    job = jobmod.create("batch_stop", ["BULK"], {"batch_include": ["jax"]})
    runner.run_job(job)
    files = sorted(os.listdir(out_dir / "manifest"))
    assert len(files) == 1 and files[0].endswith("_batch_stop.json")
    rec = json.loads((out_dir / "manifest" / files[0]).read_text(encoding="utf-8"))
    raw = [f for f in rec["files"] if f["kind"] == "raw"]
    assert [(f["mode"], f["sheet"]) for f in raw] == [("jax", "JAX_全銘柄_ナイト")]
    assert any(f["kind"] == "export" and f["source"] == "batch" for f in rec["files"])
    assert any("取得記録 →" in e["msg"] for e in job.logs)


# ── 時刻ごとのモード ────────────────────────────────────────────────────

PLAN = {"trigger_enabled": True, "trigger_mode": "batch", "trigger_times": ["08:45"],
        "trigger_plan": [["05:30", "batch_stop_pre"], ["17:30", "batch_stop"]]}


def _due(cfg, now, fired=()):
    return scheduler.due_triggers(cfg, now, set(fired), is_business=biz,
                                  mode_ok=lambda m: m in MODES)


class TestTriggerPlan(unittest.TestCase):

    def test_each_time_runs_its_own_mode(self):
        self.assertEqual([(d["time"], d["mode"]) for d in _due(PLAN, datetime(2026, 12, 9, 5, 30, 4))],
                         [("05:30", "batch_stop_pre")])
        self.assertEqual([(d["time"], d["mode"]) for d in _due(PLAN, datetime(2026, 12, 9, 17, 31))],
                         [("17:30", "batch_stop")])

    def test_old_times_keep_the_old_mode(self):
        self.assertEqual([(d["time"], d["mode"]) for d in _due(PLAN, datetime(2026, 12, 9, 8, 45))],
                         [("08:45", "batch")])

    def test_plan_wins_on_the_same_time(self):
        cfg = dict(PLAN, trigger_times=["17:30"])
        got = _due(cfg, datetime(2026, 12, 9, 17, 30))
        self.assertEqual([(d["time"], d["mode"]) for d in got], [("17:30", "batch_stop")])

    def test_only_plan(self):
        cfg = dict(PLAN, trigger_times=[])
        self.assertEqual(len(_due(cfg, datetime(2026, 12, 9, 5, 31))), 1)

    def test_holiday_skips(self):
        got = _due(PLAN, datetime(2026, 12, 12, 5, 30))           # 土曜
        self.assertEqual([d["skip"] for d in got], ["休業日"])

    def test_bad_time_is_reported(self):
        cfg = dict(PLAN, trigger_plan=[["5時半", "batch_stop_pre"]], trigger_times=[])
        got = _due(cfg, datetime(2026, 12, 9, 5, 30))
        self.assertIn("読めません", got[0]["skip"])

    def test_next_run_uses_plan(self):
        when = scheduler.next_run_at(PLAN, datetime(2026, 12, 9, 9, 0), is_business=biz)
        self.assertEqual(when, datetime(2026, 12, 9, 17, 30))

    def test_summary(self):
        self.assertEqual(scheduler.plan_summary(PLAN),
                         "05:30 ストップ予想 予想直前 / 08:45 一括抽出 / 17:30 ストップ予想 大引け後")


class TestTriggerPlanSetting(unittest.TestCase):

    def test_valid_plan_is_normalized(self):
        got = preferences.validate_preferences({"trigger_plan": [["5:30", "batch_stop_pre"]]})
        self.assertEqual(got["trigger_plan"], [["05:30", "batch_stop_pre"]])

    def test_rejects_bad_rows(self):
        for bad in ([["25:00", "batch"]], [["05:30", "jpxquote"]], [["05:30"]],
                    [["05:30", "batch"], ["5:30", "batch_stop"]], [["05:30", "nope"]]):
            with self.assertRaises(ValueError, msg=bad):
                preferences.validate_preferences({"trigger_plan": bad})

    def test_wait_until_format(self):
        self.assertEqual(preferences.validate_preferences({"jpts_wait_until": ""})["jpts_wait_until"], "")
        with self.assertRaises(ValueError):
            preferences.validate_preferences({"jpts_wait_until": "6時"})


# ── Japannext: 項目の絞り込みと前営業日の分の待ち ─────────────────────────

def _jpts_job(**opts):
    job = FakeJob("jpts", opts)
    job.opts.setdefault("sleep_min", 1.5)
    return job


def test_jpts_include_limits_requests(out_dir, monkeypatch):
    seen = []

    def fake_recent(tmpl, back=10):
        url = tmpl.format(date="2026-12-08", ymd="20261208")
        seen.append(url)
        return url, "Code,Open,Close\n1301,1,2\n7203,3,4\n9984,5,6\n".encode()

    monkeypatch.setattr(bulk, "_jpts_recent", fake_recent)
    monkeypatch.setattr(bulk, "_get", lambda *a, **k: (_ for _ in ()).throw(AssertionError(a)))
    with mock.patch("core.utils.sleep_interruptible", lambda *a, **k: True):
        payload = bulk.fetch_jpts(_jpts_job(include=["FSA四本値_夜", "FSA四本値_昼"]))
    assert len(seen) == 2
    assert {"Japannext_2026-12-08_FSA四本値_夜", "Japannext_2026-12-08_FSA四本値_昼"} <= set(payload)


def test_jpts_waits_until_the_previous_business_day_appears(out_dir, monkeypatch):
    """5:30 の時点では前営業日（12/08）の夜の分が無く、12/07 の分が返る。待って取り直す。"""
    body = "Code,Open,Close\n1301,1,2\n7203,3,4\n9984,5,6\n".encode()
    monkeypatch.setattr(bulk, "_jpts_recent",
                        lambda tmpl, back=10: (tmpl.format(date="2026-12-07"), body))
    calls = {"n": 0}

    def fake_get(url, timeout=60):
        calls["n"] += 1
        if calls["n"] < 2:
            raise RuntimeError("404")
        return body

    monkeypatch.setattr(bulk, "_get", fake_get)
    clock = {"t": datetime(2026, 12, 9, 5, 35)}

    def sleeper(secs, flag=None):
        clock["t"] = clock["t"].replace(minute=clock["t"].minute + 5)
        return True

    job = _jpts_job(jpts_wait_until="06:40", jpts_wait_every_min=5)
    payload = {}
    require = [("FSA四本値_夜", "dcsv", dict(bulk.JPTS_DATED_CSV)["FSA四本値_夜"])]
    left = bulk._jpts_wait_prev(job, payload, require, {"FSA四本値_夜": "2026-12-07"},
                                job.opts, now=lambda: clock["t"], sleep=sleeper)
    assert left == []
    assert "Japannext_2026-12-08_FSA四本値_夜" in payload
    assert os.path.exists(out_dir / "raw" / date.today().isoformat()
                          / "pts_Japannext_2026-12-08_FSA四本値_夜.csv")
    assert any("2回目の取り直し" in m for _l, m in job.logs)


def test_jpts_gives_up_at_the_deadline_and_says_so(out_dir, monkeypatch):
    monkeypatch.setattr(bulk, "_get", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("404")))
    clock = {"t": datetime(2026, 12, 9, 6, 30)}

    def sleeper(secs, flag=None):
        clock["t"] = clock["t"].replace(minute=min(clock["t"].minute + 5, 59))
        return True

    rec_job = FakeJob("batch_stop_pre")
    manifest.begin(rec_job)
    job = _jpts_job(jpts_wait_until="06:40", jpts_wait_every_min=5)
    payload = {}
    require = [("FSA四本値_夜", "dcsv", dict(bulk.JPTS_DATED_CSV)["FSA四本値_夜"])]
    left = bulk._jpts_wait_prev(job, payload, require, {"FSA四本値_夜": "2026-12-07"},
                                job.opts, now=lambda: clock["t"], sleep=sleeper)
    rec = manifest.active()
    manifest.finish(rec_job)
    assert left == ["FSA四本値_夜"]
    assert "Japannext_2026-12-08_FSA四本値_夜_未公開" in payload
    assert any("締め切り（06:40）までに出ませんでした" in w for w in rec["warnings"])


def test_jpts_no_wait_when_already_there(out_dir):
    job = _jpts_job(jpts_wait_until="06:40")
    left = bulk._jpts_wait_prev(job, {}, [("FSA四本値_夜", "dcsv", "x")],
                                {"FSA四本値_夜": "2026-12-08"}, job.opts,
                                now=lambda: datetime(2026, 12, 9, 5, 35),
                                sleep=lambda *a: (_ for _ in ()).throw(AssertionError("待った")))
    assert left == []


def test_wait_deadline_parsing():
    now = datetime(2026, 12, 9, 5, 0)
    assert bulk._wait_deadline("06:40", now) == datetime(2026, 12, 9, 6, 40)
    assert bulk._wait_deadline("", now) is None
    assert bulk._wait_deadline("25:00", now) is None


# ── JAX: 項目の絞り込み ─────────────────────────────────────────────────

def test_jax_include_limits_requests(out_dir, monkeypatch):
    posted = []

    class Resp:
        def __init__(self, body):
            self.body = body

        def read(self):
            return self.body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=30):
        posted.append(json.loads(req.data.decode())["filename"])
        return Resp(b"id,symbol,base_px\n1,1301,100\n")

    monkeypatch.setattr(bulk.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(bulk.time, "sleep", lambda s: None)
    job = FakeJob("jax", {"include": ["JAX_全銘柄_ナイト", "JAX_空売り規制トリガー抵触_ナイト"]})
    payload = bulk.fetch_jax(job)
    assert posted == ["instruments_night_list", "ssr_instruments_night"]
    assert set(payload) == {"JAX_全銘柄_ナイト", "JAX_空売り規制トリガー抵触_ナイト"}


# ── TDnet: 前営業日〜今日 ─────────────────────────────────────────────────

class TestTdnetSpan(unittest.TestCase):

    def test_single_day_by_default(self):
        self.assertEqual(tdnet.target_dates({}, today=date(2026, 12, 9)), ["20261209"])
        self.assertEqual(tdnet.target_dates({"tdnet_date": "20261204"}, today=date(2026, 12, 9)),
                         ["20261204"])

    def test_since_previous_business_day(self):
        with mock.patch("core.utils.load_settings", lambda: {"holidays": []}):
            self.assertEqual(
                tdnet.target_dates({"tdnet_span": "since_prev_business"}, today=date(2026, 12, 9)),
                ["20261208", "20261209"])
            # 月曜の朝は金曜・土曜・日曜・月曜の4日
            self.assertEqual(
                tdnet.target_dates({"tdnet_span": "since_prev_business"}, today=date(2026, 12, 14)),
                ["20261211", "20261212", "20261213", "20261214"])

    def test_fetch_saves_one_raw_per_day(self):
        html = open(os.path.join(os.path.dirname(__file__), "fixtures", "tdnet_list_001_20261208.html"),
                    encoding="utf-8").read()
        b = mock.MagicMock()
        b._get.return_value = html.encode("utf-8")
        job = SimpleNamespace(mode="tdnet", rows=0, opts={"tdnet_span": "since_prev_business"},
                              stop_flag=threading.Event(), log=mock.MagicMock())
        with mock.patch.object(tdnet, "_bulk", b), \
             mock.patch.object(tdnet, "target_dates", lambda opts: ["20261208", "20261209"]):
            out = tdnet.fetch_tdnet(job)
        self.assertEqual(b._save_raw.call_count, 2)
        self.assertEqual(len(out["TDnet_概要"]), 2)


def test_jpts_weekly_total_looks_back_far_enough(out_dir, monkeypatch):
    """信用残高_合計は週1回（金曜日付）で翌週の後半に出る。10日では届かない日があった（2026-12-15）。"""
    import io
    import openpyxl
    seen = {}
    wb = openpyxl.Workbook()
    wb.active.append(["区分", "売残高"])
    wb.active.append(["合計", "100"])
    buf = io.BytesIO()
    wb.save(buf)

    def fake_recent(tmpl, back=10):
        seen[tmpl] = back
        return tmpl.format(ymd="20261204"), buf.getvalue()

    monkeypatch.setattr(bulk, "_jpts_recent", fake_recent)
    with mock.patch("core.utils.sleep_interruptible", lambda *a, **k: True):
        bulk.fetch_jpts(_jpts_job(include=["信用残高_合計", "信用残高_日次"]))
    by_name = {t.rsplit("/", 1)[-1].split("_{")[0]: b for t, b in seen.items()}
    assert by_name["TOTAL_CREDIT_BALANCE"] >= 14
    assert by_name["JNX_BALANCE_REPORT_DAILY"] == 10


def test_kabutan_info_keeps_page_it_could_not_read(out_dir, monkeypatch):
    """株探 情報系：ページは取れたのに表が読めなかったら、そのページを残す（2026-12-15 の台帳で2枚がそうだった）。"""
    page = "<html><body><p>表の無いページ</p></body></html>".encode("utf-8")
    monkeypatch.setattr(bulk, "fetch_page_recorded", lambda url, job=None, sheet="", **k: (page, ""))
    payload = bulk.fetch_kabutan_info(FakeJob("kabutan_info"))
    assert payload["適時開示"].iloc[0]["Message"].startswith("データなし")
    saved = sorted(p.name for p in (out_dir / "raw").rglob("*_読めなかったページ.html"))
    assert saved == ["kabutan_大株主ディレクトリ_読めなかったページ.html",
                     "kabutan_決算速報_読めなかったページ.html",
                     "kabutan_適時開示_読めなかったページ.html"]
    assert (out_dir / "raw").rglob("kabutan_適時開示_読めなかったページ.html").__next__().read_bytes() == page

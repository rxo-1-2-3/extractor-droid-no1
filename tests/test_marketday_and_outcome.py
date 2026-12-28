# -*- coding: utf-8 -*-
"""仲良し君からの指摘（2026-12-26）：何日の相場か・完了の判定・全銘柄・朝の自動取得。

取得先のサイトには一切アクセスしない。
"""

import csv
import json
import os
import threading
import urllib.error
from datetime import date, datetime
from types import SimpleNamespace
from unittest import mock

import pandas as pd
import pytest

from core import bulk, fetchresults, jobs, jpxquote, manifest, marketdate, outcome, runner, scheduler, tdnet, triggerlog
from core.settings import MODES

OPTS = {"sleep_min": 0.0, "raw_reuse": False}


def biz(d):
    return d.weekday() < 5


@pytest.fixture
def out(tmp_path, monkeypatch):
    """output/ を作業用フォルダに向け、待ち時間を無くす。"""
    base = tmp_path / "output"
    base.mkdir()
    monkeypatch.setattr(manifest, "_out_dir", lambda: str(base))
    monkeypatch.setattr(manifest, "_enabled", lambda: True)
    monkeypatch.setattr(bulk, "RAW_DIR", str(base / "raw"))
    monkeypatch.setattr("time.sleep", lambda s: None)

    def fake_export(name, payload, fmt, *a, **k):
        p = base / f"{name}.xlsx"
        p.write_bytes(b"PK")
        return str(p)
    monkeypatch.setattr(runner, "export", fake_export)
    return base


def last_record(base):
    names = sorted((base / "manifest").glob("*.json"))
    return json.loads(names[-1].read_text(encoding="utf-8"))


def index(folder):
    with open(os.path.join(folder, marketdate.INDEX_NAME), encoding="utf-8-sig", newline="") as f:
        return {r["ファイル名"]: r for r in csv.DictReader(f)}


# ── 1. 何日の相場か ─────────────────────────────────────────────────────
class TestMarketDate:
    @pytest.mark.parametrize("kw,want", [
        (dict(raw=b'{"ZXD":"2026/12/25"}', ext=".json"), "2026-12-25"),
        (dict(raw="コード,取引日\n1301,20261224\n1305,20261225\n".encode("cp932"), ext=".csv"), "2026-12-25"),
        (dict(sheet="日報_株式相場表", url="https://x/stq_20261225.pdf"), "2026-12-25"),
        (dict(sheet="pts_20261225_昼", url="https://x/a_20261201.csv"), "2026-12-25"),
        (dict(url="https://x/files/202612/list.csv"), ""),           # フォルダの年月では決めない
        (dict(url="https://x/ohlc-202612.xlsx"), "2026-12"),
        (dict(raw="銘柄コード,銘柄名\n1301,極洋\n".encode(), ext=".csv"), ""),
    ])
    def test_日付の決め方(self, kw, want):
        assert marketdate.find(today="2026-12-26", **kw)[0] == want

    def test_先の日付は相場日にしない(self):
        raw = "日付,値\n2026-12-25,1\n2027-01-05,2\n".encode()
        assert marketdate.find(raw=raw, ext=".csv", today="2026-12-26")[0] == "2026-12-25"

    def test_一覧はファイル名を変えずに日付を付ける(self, out):
        job = jobs.create("jpts", ["BULK"], dict(OPTS))
        with mock.patch.object(jobs, "get_current", lambda: job):
            manifest.begin(job)
            path = bulk._save_raw("pts", "FSA四本値_夜", ".csv", b"code,open\n1301,1\n", 1, job=job,
                                  market_date="2026-12-24")
            bulk._save_raw("jax", "JAX_全銘柄_デイ", ".csv", b"code\n1301\n", 1, job=job)
            job.state = "done"
            manifest.finish(job)
        assert os.path.basename(path) == "pts_FSA四本値_夜.csv"
        rows = index(os.path.dirname(path))
        assert rows["pts_FSA四本値_夜.csv"]["何日の相場か"] == "2026-12-24"
        assert rows["jax_JAX_全銘柄_デイ.csv"]["何日の相場か"] == "不明", "分からない日を取った日で埋めない"
        files = {f["sheet"]: f for f in last_record(out)["files"]}
        assert files["FSA四本値_夜"]["market_date"] == "2026-12-24"

    def test_一覧は書き足しで前の行を消さない(self, tmp_path):
        row = dict.fromkeys(marketdate.COLUMNS, "")
        marketdate.write_index(str(tmp_path), [{**row, "ファイル名": "a.csv", "何日の相場か": "2026-12-24"}])
        marketdate.write_index(str(tmp_path), [{**row, "ファイル名": "b.csv"},
                                               {**row, "ファイル名": "a.csv", "何日の相場か": "2026-12-25"}])
        got = index(tmp_path)
        assert set(got) == {"a.csv", "b.csv"} and got["a.csv"]["何日の相場か"] == "2026-12-25"

    @pytest.mark.parametrize("mode,now,want", [
        ("batch_stop", datetime(2026, 12, 25, 17, 30), "2026-12-25"),
        ("batch_stop", datetime(2026, 12, 25, 0, 30), "2026-12-24"),
        ("batch_stop", datetime(2026, 12, 26, 10, 0), "2026-12-25"),
        ("batch_stop_pre", datetime(2026, 12, 28, 5, 30), "2026-12-25"),
        ("batch", datetime(2026, 12, 25, 17, 30), ""),
    ])
    def test_要る日(self, mode, now, want):
        assert runner._want_day(mode, now) == want


# ── 2. 完了・一部だけ・失敗 ─────────────────────────────────────────────
def _job(results=(), failures=(), stop=False):
    ev = threading.Event()
    if stop:
        ev.set()
    return SimpleNamespace(results=list(results), failures=list(failures), stop_flag=ev)


BAD = {"sheet": "B", "outcome": manifest.OUTCOME_FAILED, "reason": "HTTP 404"}
NONE = {"sheet": "C", "outcome": manifest.OUTCOME_NONE, "reason": ""}
OK = pd.DataFrame({"a": [1, 2]})


class TestJudge:
    @pytest.mark.parametrize("job,payload,want", [
        (_job(), {"A": OK}, "done"),
        (_job([BAD]), {"A": OK}, "partial"),
        (_job([BAD]), {}, "error"),
        (_job([NONE]), {}, "done"),
        (_job(), {}, "error"),
        (_job(), {"A": pd.DataFrame({"a": []})}, "error"),
        (_job(stop=True), {"A": OK}, "partial"),
        (_job(failures=[{"code": "1301", "reason": "502"}]), {"A": OK}, "partial"),
        (_job(), {"エラー": pd.DataFrame({"メッセージ": ["全件失敗しました"]})}, "error"),
    ])
    def test_判定(self, job, payload, want):
        state, why = outcome.judge(job, payload)
        assert state == want
        assert why or (want == "done"), "完了でないのに理由が無い"

    def test_一括(self):
        assert outcome.batch([("a", "done", ""), ("b", "done", "")]) == ("done", "")
        state, why = outcome.batch([("a", "done", ""), ("JAX", "error", "403")])
        assert state == "partial" and "JAX＝失敗（403）" in why
        assert outcome.batch([("a", "error", "x")])[0] == "error"


class TestJax403:
    def test_403で0行なら失敗と理由が残る(self, out, monkeypatch):
        calls = []

        def deny(req, *a, **k):
            calls.append(req)
            raise urllib.error.HTTPError("https://x", 403, "Forbidden", {}, None)
        monkeypatch.setattr("urllib.request.urlopen", deny)      # 本物のサイトには行かせない
        job = jobs.create("jax", ["BULK"], dict(OPTS))
        runner.run_job(job)
        assert job.state == "error", job.note
        assert "403" in job.note
        rec = last_record(out)
        assert rec["state"] == "error" and "403" in rec["note"]
        assert [r for r in rec["results"] if r["outcome"] == "失敗"]
        assert len(calls) == 1, "断られたら、同じサイトの残りを叩かない（理念1）"

    def test_CLIは失敗なら0以外で一部だけなら0(self):
        src = open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "cli.py"), encoding="utf-8").read()
        assert 'return 0 if job.state in ("done", "partial") else 1' in src


class TestBatch:
    def _run(self, out, monkeypatch, states, mode="batch_stop_pre"):
        modes = MODES[mode]["batch_modes"]

        def child(c):
            c.state, c.note = states.get(c.mode, ("done", ""))
            c.rows, c.file = 1, ""
        monkeypatch.setattr(runner, "run_job", child)
        monkeypatch.setattr(runner.store, "filter_stocks", lambda **k: [str(1300 + i) for i in range(3700)])
        job = jobs.create(mode, ["BULK"], dict(OPTS))
        runner.run_batch(job, "xlsx")
        return job, modes

    def test_1つでも失敗なら一部だけ(self, out, monkeypatch):
        job, modes = self._run(out, monkeypatch, {MODES["batch_stop_pre"]["batch_modes"][0]: ("error", "HTTP 403")})
        assert job.state == "partial" and "HTTP 403" in job.note

    def test_ぜんぶ取れたら完了(self, out, monkeypatch):
        job, _ = self._run(out, monkeypatch, {})
        assert job.state == "done", job.note

    def test_古い日の日報は最後に取り直して失敗を外す(self, out, monkeypatch):
        runs = []

        def child(c):
            runs.append((c.mode, dict(c.opts)))
            c.state, c.rows, c.file = "done", 1, ""
            if c.mode == "jpx" and len([1 for m, _ in runs if m == "jpx"]) == 1:
                c.state, c.note, c.stale = "partial", "まだ出ていません", ["日報_株式相場表"]
                c.results = [{"sheet": "日報_株式相場表", "outcome": manifest.OUTCOME_FAILED, "reason": "x"}]
        monkeypatch.setattr(runner, "run_job", child)
        monkeypatch.setattr(runner, "STALE_WAIT", 0)
        monkeypatch.setattr(runner.store, "filter_stocks", lambda **k: [str(1300 + i) for i in range(3700)])
        job = jobs.create("batch_stop", ["BULK"], dict(OPTS))
        runner.run_batch(job, "xlsx")
        assert runs[-1][0] == "jpx" and runs[-1][1]["include"] == ["日報_株式相場表"]
        assert job.state == "done", job.note

    def test_日報が古い日なら失敗に残る(self, out):
        job = jobs.create("jpx", ["BULK"], {"want_day": "2026-12-25"})
        with mock.patch.object(jobs, "get_current", lambda: job):
            marketdate.note(job, "日報_株式相場表", "2026-12-24")
            marketdate.check(job)
        assert job.stale == ["日報_株式相場表"]
        assert "2026-12-24 の分" in job.results[0]["reason"]
        assert outcome.judge(job, {"日報_株式相場表": OK})[0] == "partial"


class TestTdnet:
    def _run(self, day, err):
        job = jobs.create("tdnet", ["BULK"], dict(OPTS))

        def deny(*a, **k):
            raise err
        with mock.patch.object(jobs, "get_current", lambda: job), \
             mock.patch.object(tdnet, "_hint_available_dates", lambda *a: None, create=True):
            tdnet._record_first_page_error(day, err, "https://x")
        return job.results[0]["outcome"]

    def test_休業日の404は該当なしで営業日は失敗(self):
        e = RuntimeError("HTTP Error 404: Not Found")
        assert self._run("20261226", e) == manifest.OUTCOME_NONE      # 土曜
        assert self._run("20261225", e) == manifest.OUTCOME_FAILED
        assert self._run("20261226", RuntimeError("HTTP Error 503")) == manifest.OUTCOME_FAILED


# ── 3. 大引け後の全銘柄 ─────────────────────────────────────────────────
FIXTURE = open(os.path.join(os.path.dirname(__file__), "fixtures", "jpx_quote_1301.json"), "rb").read()


class TestCoverage:
    def _run(self, out, monkeypatch, codes, bad=(), **opts):
        def fetch(url, *a, **k):
            if "alertmessage" in url:
                return b'{"status":0,"message":""}'
            if any(c in url for c in bad):
                raise urllib.error.HTTPError(url, 404, "nf", {}, None)
            return FIXTURE
        monkeypatch.setattr(bulk, "fetch_public_url", fetch)
        job = jobs.create("jpxquote", codes, {**OPTS, **opts})
        runner.run_job(job)
        return job, last_record(out)

    def test_全銘柄そろえば完了で数が残る(self, out, monkeypatch):
        job, rec = self._run(out, monkeypatch, ["1301", "7203", "9984"])
        assert job.state == "done", job.note
        assert rec["coverage"]["JPX株価"] == {"target": 3, "got": 3, "none": 0, "failed": 0, "left": 0}

    def test_欠けたら一部だけ(self, out, monkeypatch):
        job, rec = self._run(out, monkeypatch, ["1301", "7203", "9984"], bad=("7203",))
        assert job.state == "partial" and "7203" in job.note
        c = rec["coverage"]["JPX株価"]
        assert (c["got"], c["failed"]) == (2, 1)

    def test_対象が少なすぎれば全部取れても完了にしない(self, out, monkeypatch):
        job = SimpleNamespace(mode="batch_stop", tickers=["BULK"])
        why = runner._short_target(job, "jpxquote", ["1301"] * 45)
        assert "45 銘柄" in why
        assert not runner._short_target(job, "jpxquote", ["1301"] * 3700)
        assert not runner._short_target(SimpleNamespace(mode="batch_stop", tickers=["1301"]), "jpxquote", ["1301"])
        got, _ = self._run(out, monkeypatch, ["1301"], target_warning=why)
        assert got.state == "partial" and "45 銘柄" in got.note

    def test_大引け前の原本は大引け後に使い回さない(self, tmp_path, monkeypatch):
        p = tmp_path / "x.json"
        p.write_bytes(b"{}")
        monkeypatch.setattr(jpxquote.cache, "find", lambda *a, **k: str(p))

        def saved(h, m):
            t = datetime(2026, 12, 25, h, m).timestamp()
            os.utime(p, (t, t))
        saved(8, 0)
        assert jpxquote._before_close("1301", {}, datetime(2026, 12, 25, 17, 30))
        assert not jpxquote._before_close("1301", {}, datetime(2026, 12, 25, 10, 0))
        saved(16, 0)
        assert not jpxquote._before_close("1301", {}, datetime(2026, 12, 25, 17, 30))


# ── 4. 朝の自動取得 ─────────────────────────────────────────────────────
CFG = {"trigger_enabled": True, "trigger_holiday_skip": True, "trigger_catchup_min": 10,
       "trigger_plan": [["05:30", "batch_stop_pre"], ["17:30", "batch_stop"]]}


class TestTriggerLog:
    def test_動かなかった朝が理由つきで残る(self):
        assert triggerlog.note_missed(CFG, datetime(2026, 12, 21, 20, 0), biz) == []     # 記録の始まり
        got = triggerlog.note_missed(CFG, datetime(2026, 12, 22, 9, 0), biz)
        assert [(g["day"], g["time"], g["mode"]) for g in got] == [("2026-12-22", "05:30", "batch_stop_pre")]
        assert triggerlog.note_missed(CFG, datetime(2026, 12, 22, 9, 1), biz) == [], "同じ朝を2度書かない"
        st = triggerlog.status(CFG, now=datetime(2026, 12, 22, 9, 2), is_business=biz)
        assert st["rows"][0]["result"] == "動かず" and "スリープ" in st["rows"][0]["reason"] and st["pre_ready"]

    def test_動いた朝と休業日は数えない(self):
        triggerlog.note_missed(CFG, datetime(2026, 12, 24, 20, 0), biz)
        triggerlog.add("2026-12-25", "05:30", "batch_stop_pre", triggerlog.RAN, job_id="j")
        assert [g["time"] for g in triggerlog.note_missed(CFG, datetime(2026, 12, 27, 9, 0), biz)] == ["17:30"]

    def test_設定した時刻より前は数えない(self):
        now = datetime(2026, 12, 25, 9, 0)
        assert triggerlog.note_missed(CFG, now, biz) == []
        assert triggerlog.note_missed(CFG, now.replace(minute=5), biz) == []

    def test_オフなら数えずオフと分かる(self):
        off = {**CFG, "trigger_enabled": False}
        for h in (5, 9):
            assert triggerlog.note_missed(off, datetime(2026, 12, 25, h, 0), biz) == []
        assert not triggerlog.status(off, is_business=biz)["enabled"]

    def test_ほかの取得中は追いかける時間の間は待つ(self):
        def due(hour, minute):
            return scheduler.due_triggers(CFG, datetime(2026, 12, 25, hour, minute), set(), running=True,
                                          is_business=biz)[0]
        assert due(17, 40)["wait"] and not due(20, 0)["wait"]         # 夕方の「大引け後」は 20:00 まで
        assert due(5, 40)["wait"] and not due(8, 15)["wait"]        # 朝の「予想直前」は 8:15 まで


class TestInterrupted:
    def test_途中で閉じた取得は終わっていないと残る(self, out):
        job = jobs.create("jpx", ["BULK"], dict(OPTS))
        manifest.begin(job)
        rec = last_record(out)
        assert rec["state"] == "running" and rec["finished_at"] is None
        manifest._local.current = None
        assert manifest.mark_interrupted() == 1
        rec = last_record(out)
        assert rec["state"] == "error" and rec["finished_at"] is None and "途中で終わりました" in rec["note"]
        assert manifest.mark_interrupted() == 0


def test_画面に自動取得と一部だけの理由が出る(monkeypatch):
    import app
    monkeypatch.setattr(app, "load_settings", lambda: {**CFG})
    monkeypatch.setattr(fetchresults, "load", lambda **k: {
        **{k2: v for k2, v in REAL_LOAD(days=1).items()},
        "runs": [{"日時": "2026-12-25T17:30:00", "モード": "jax", "名前": "JAX", "結果": "失敗",
                  "理由": "HTTP 403", "記録": "x"}]})
    triggerlog.add(date.today().isoformat(), "05:30", "batch_stop_pre", triggerlog.MISSED, triggerlog.WHY_MISSED)
    html = app.app.test_client().get("/fetch-results").get_data(as_text=True)
    assert "動かず" in html and "HTTP 403" in html and "自動取得（決まった時刻）" in html


REAL_LOAD = fetchresults.load

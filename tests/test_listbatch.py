"""「ストップ高ストップ安予想 一覧」の抽出ボタン（batch_list 系）。通信せずに確かめる。"""

import json
import re
from pathlib import Path

import pandas as pd
import pytest

from core import bulk, jobs, jpxquote, jquote, listbatch, runner, store
from core.settings import MODES

ROOT = Path(__file__).resolve().parents[1]
KEYS = list(listbatch.LIST_MODES)


@pytest.fixture
def ran(monkeypatch):
    """子ジョブを動かさず、渡された中身だけを控える。"""
    seen = []

    def fake(child):
        seen.append((child.mode, list(child.tickers), child.opts))
        child.finish("done")
    monkeypatch.setattr(runner, "run_job", fake)
    monkeypatch.setattr(runner, "export", lambda *a, **k: "x.xlsx")
    for name in ("record_job", "record_failures", "save_job_log"):
        monkeypatch.setattr(store, name, lambda *a: None)
    return seen


@pytest.fixture
def quote(monkeypatch):
    """実物の応答（1301）を返す。株価DBに入れた行も控える。"""
    raw = (ROOT / "tests/fixtures/jpx_quote_1301.json").read_bytes()
    rec = jpxquote._pick_record(json.loads(raw), "1301")
    saved = {}
    monkeypatch.setattr(jpxquote, "_fetch_one", lambda c, opts=None, counter=None: (rec, raw))
    monkeypatch.setattr(jpxquote, "_check_notice", lambda *a: "")
    monkeypatch.setattr(bulk, "_save_raw", lambda *a, **k: "")
    monkeypatch.setattr("time.sleep", lambda s: None)

    def upsert(code, rows, overwrite=True, source="Y"):
        saved.setdefault(code, []).append((source, rows))
        return len(rows)
    monkeypatch.setattr(store, "upsert_prices", upsert)
    return saved


def test_ボタンは8つでどれもまとめを最後に作る():
    assert len(KEYS) == 8
    for k in KEYS:
        assert MODES[k]["batch_modes"][-2:] == ["merge_pts", "merge"]
        assert "jquants" not in MODES[k]["batch_modes"]


def test_一括は一覧の取得先を全部含む():
    assert set(MODES["batch_list"]["batch_modes"]) == {
        "taisyaku", "pts", "odx", "jax", "jpts", "merge_pts", "merge", "kabutan_night",
        "tvscan", "jpxnews", "karauri", "jpxquote", "jpxdetail", "tdnet"}
    assert "jpts" not in MODES["batch_list"]["batch_items"]          # 絞らない＝全項目


def test_項目名は実在するものだけで夕方と翌朝を合わせると全部になる():
    known = set(bulk.MODE_ITEMS["jpts"]) - {bulk.JPTS_NOTICE_SHEET}
    got = set()
    for k in KEYS:
        items = set(MODES[k]["batch_items"].get("jpts", []))
        assert items <= known, (k, items - known)
        assert set(MODES[k]["batch_items"].get("jax", [])) <= set(bulk.MODE_ITEMS["jax"])
        assert set(MODES[k]["batch_opts"]["kabutan_night"]["kabutan_items"]) <= set(bulk.KABUTAN_RANKINGS)
        if k in ("batch_list_evening", "batch_list_morning"):
            got |= items
    assert got == known


def test_JPX株価情報はクオート詳細と同じ情報を全部持つ(quote):
    """利用者の条件「少しでも無い情報が出るなら完璧なのにして」（2026-12-24）の確かめ。"""
    a = jpxquote.fetch_jpxquote(jobs.Job("jpxquote", ["1301"], {
        **MODES["batch_list"]["batch_opts"]["jpxquote"], "resume_enabled": False}))
    db_a = quote.pop("1301")
    b = jquote.fetch_jquote_detail(jobs.Job("jquote_detail", ["1301"], {}))
    db_b = quote.pop("1301")

    def same(x, y):
        y = y.astype(str)
        x = x.astype(str)
        assert set(y.columns) <= set(x.columns)
        pd.testing.assert_frame_equal(x[list(y.columns)].reset_index(drop=True), y.reset_index(drop=True))
    same(a["JPX株価_現在値"], b["1301_現在値"])
    same(a["JPX株価_日足"], b["1301_時系列"])
    same(a["JPX株価_投資指標"], b["1301_投資指標"])
    assert set(b) == {"1301_現在値", "1301_時系列", "1301_投資指標"}
    assert db_a == db_b and db_a[0][0] == "J" and len(db_a[0][1]) > 300


def test_単体のJPX株価情報は今までどおり株価DBに入れない(quote):
    jpxquote.fetch_jpxquote(jobs.Job("jpxquote", ["1301"], {"resume_enabled": False}))
    assert quote == {}


def test_証券コード欄のコードを渡し場中は原本を使い回さない(ran):
    job = jobs.Job("batch_list_am_open", ["7203", "6758"], {"reuse_raw": True, "jpxquote_range": "latest"})
    runner.run_batch(job, "xlsx")
    assert [m for m, _t, _o in ran] == MODES["batch_list_am_open"]["batch_modes"]
    tickers, opts = next((t, o) for m, t, o in ran if m == "jpxquote")
    assert tickers == ["7203", "6758"]
    assert opts["reuse_raw"] is False and opts["resume_enabled"] is False and opts["jpxquote_range"] == "all"
    assert next(o for m, _t, o in ran if m == "pts")["reuse_raw"] is True      # ほかの子には効かせない


def test_コードが空なら要る2つだけ飛ばす(ran):
    job = jobs.Job("batch_list", ["BULK"], {})
    runner.run_batch(job, "xlsx")
    assert set(MODES["batch_list"]["batch_modes"]) - {m for m, _t, _o in ran} == {"jpxquote", "jpxdetail"}
    assert any("証券コード欄" in e["msg"] for e in job.logs)


def test_株探は指定した表だけ読む(monkeypatch):
    urls = []
    monkeypatch.setattr(bulk, "fetch_page_recorded", lambda url, *a, **k: urls.append(url) or (None, "試験"))
    out = bulk.fetch_kabutan_night(jobs.Job("kabutan_night", ["BULK"],
                                            {"kabutan_items": listbatch.KABUTAN_DAY}))
    assert list(out) == listbatch.KABUTAN_DAY and len(urls) == 4
    urls.clear()
    bulk.fetch_kabutan_night(jobs.Job("kabutan_night", ["BULK"], {}))
    assert len(urls) == len(bulk.KABUTAN_RANKINGS)                   # 単体は今までどおり


def test_画面のボタンとモードが同じ():
    html = (ROOT / "templates/index.html").read_text(encoding="utf-8")
    block = re.search(r"const LIST_KEYS = \[(.*?)\];", html, re.S).group(1)
    assert set(re.findall(r'"(\w+)"', block)) == set(KEYS)


def test_開始APIは証券コードを渡し空でも始められる(monkeypatch):
    import app as A
    made = []
    monkeypatch.setattr(A.jobmod, "running_job", lambda: None)
    monkeypatch.setattr(A.jobmod, "create",
                        lambda m, t, o: made.append(t) or type("J", (), {"id": "x"})())
    monkeypatch.setattr(A.threading, "Thread", lambda **k: type("T", (), {"start": lambda s: None})())
    c = A.app.test_client()
    for tickers in (["7203.T"], []):
        assert c.post("/api/start", json={"mode": "batch_list", "tickers": tickers}).status_code == 200
    assert made == [["7203.T"], ["BULK"]]

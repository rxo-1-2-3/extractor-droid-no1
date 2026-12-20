# -*- coding: utf-8 -*-
"""銘柄ごとの取得失敗を、ジョブの失敗一覧と取得記録（manifest）に残す。

2026-12-13〜14 の JPX銘柄詳細では、株価情報にある 42 銘柄（LIXIL・王子HD・ETF・REIT など）が
出力から抜けていた。失敗はログに1行出るだけで、ジョブの「失敗」の数は0のまま、
取得記録にも残らず、出力からは理由を追えなかった。
"""

import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from core import bulk, chunk, jpxdetail, jpxquote, manifest
from core.jobs import Job


@pytest.fixture
def rec(tmp_path, monkeypatch):
    """取得記録を1つ開いた状態にする（ファイルには書かない）。"""
    monkeypatch.setattr(chunk, "RESUME_DIR", str(tmp_path / "resume"))
    r = {"results": [], "files": [], "_mode_stack": ["jpxdetail"]}
    manifest._local.current = r
    yield r
    manifest._local.current = None


def _job(mode, tickers):
    job = Job(mode, tickers, {"sleep_min": 0.0, "resume_enabled": False})
    job.stop_flag = threading.Event()
    return job


def test_失敗はジョブと取得記録の両方に残る(rec):
    job = _job("jpxdetail", ["5938"])
    chunk.record_failure(job, "5938", "timed out", source="JPX詳細")
    assert job.failures == [{"code": "5938", "reason": "timed out"}]
    assert any("5938" in x["msg"] and "取得失敗" in x["msg"] for x in job.logs)
    r = rec["results"][0]
    assert (r["sheet"], r["outcome"], r["source"], r["reason"]) == ("5938", "失敗", "JPX詳細", "timed out")


def test_failのないジョブでも落ちない(rec):
    job = SimpleNamespace(log=MagicMock())
    chunk.record_failure(job, "6264", "x", source="JPX詳細")
    job.log.assert_called_once()
    assert rec["results"][0]["sheet"] == "6264"


def test_取得記録が無くても落ちない():
    manifest._local.current = None
    job = _job("jpxdetail", ["5938"])
    chunk.record_failure(job, "5938", "x", source="JPX詳細")
    assert job.failures[0]["code"] == "5938"


def _detail_ok(code4):
    return {"basic_info": {"証券コード": code4, "銘柄名": "テスト"}, "disclosures": [],
            "filings": [], "statutory": [], "governance": [], "disc_files": []}


@patch("time.sleep", lambda s: None)
def test_JPX詳細の失敗した銘柄が失敗一覧に入る(rec):
    def fake(opener, code4, sleep_sec, opts=None, counter=None):
        if code4 == "5938":
            raise TimeoutError("timed out")
        if code4 == "6264":
            raise jpxdetail.SearchFormReturned("6264 の詳細ページが返ってきませんでした")
        return _detail_ok(code4)

    job = _job("jpxdetail", ["5937", "5938", "6264", "6265"])
    with patch.object(jpxdetail, "_fetch_detail_for_ticker", fake), \
         patch.object(jpxdetail, "_b", MagicMock()):
        sheets = jpxdetail.fetch_jpxdetail(job)
    assert [f["code"] for f in job.failures] == ["5938", "6264"]
    assert "timed out" in job.failures[0]["reason"]
    assert [r["sheet"] for r in rec["results"]] == ["5938", "6264"]
    assert list(sheets["JPX詳細_基本情報"]["証券コード"]) == ["5937", "6265"]
    # 出力のシート構成は変えない（仲良し君が読む冊）
    assert not any("取れなかった" in k or "失敗" in k for k in sheets)


@patch("time.sleep", lambda s: None)
def test_JPX詳細の検索空振りは失敗に数えない(rec):
    job = _job("jpxdetail", ["9508", "1301"])
    with patch.object(jpxdetail, "_fetch_detail_for_ticker",
                      lambda o, c, s, opts=None, counter=None: None if c == "9508" else _detail_ok(c)), \
         patch.object(jpxdetail, "_b", MagicMock()):
        jpxdetail.fetch_jpxdetail(job)
    assert job.failures == []
    assert rec["results"] == []


FIXTURE = (Path(__file__).parent / "fixtures" / "jpx_quote_1301.json").read_text(encoding="utf-8")


def test_JPX株価の失敗した銘柄が失敗一覧に入る(rec):
    def fake_fetch(url, timeout=30, max_hops=4, headers=None):
        if "alertmessage.aspx" in url:
            return b'{"status":0,"message":""}'
        if "5938" in url:
            raise ConnectionResetError("reset by peer")
        return FIXTURE.encode("utf-8")

    job = _job("jpxquote", ["1301", "5938"])
    with patch.object(bulk, "fetch_public_url", fake_fetch), \
         patch.object(bulk, "_save_raw", lambda *a, **k: ""), \
         patch("time.sleep", lambda s: None):
        jpxquote.fetch_jpxquote(job)
    assert [f["code"] for f in job.failures] == ["5938"]
    r = rec["results"][0]
    assert r["sheet"] == "5938" and r["source"] == "JPX株価" and "5938" in r["url"]


# ── 最後に1回だけ取り直す ──────────────────────────────────────────────

import urllib.error


def _http(code):
    return urllib.error.HTTPError("https://example.invalid", code, "x", {}, None)


@pytest.mark.parametrize("err,want", [
    (_http(502), True), (_http(503), True), (_http(500), True), (_http(504), True),
    (_http(404), False), (_http(403), False), (_http(429), False),
    (urllib.error.URLError(ConnectionResetError(10054, "強制的に切断")), True),
    (ConnectionResetError(10054, "強制的に切断"), True), (TimeoutError("timed out"), True),
    (ValueError("x"), False), (jpxdetail.SearchFormReturned("x"), False),
])
def test_一時的なエラーの見分け(err, want):
    assert chunk.is_transient(err) is want


@patch("time.sleep", lambda s: None)
def test_JPX詳細は502の銘柄を最後に取り直す(rec):
    seen = []

    def fake(opener, code4, sleep_sec, opts=None, counter=None):
        seen.append(code4)
        if code4 == "1483" and seen.count("1483") == 1:
            raise _http(502)
        return _detail_ok(code4)

    job = _job("jpxdetail", ["1483", "1484"])
    with patch.object(jpxdetail, "_fetch_detail_for_ticker", fake), \
         patch.object(jpxdetail, "_b", MagicMock()):
        sheets = jpxdetail.fetch_jpxdetail(job)
    assert seen == ["1483", "1484", "1483"]
    assert job.failures == [] and rec["results"] == []
    assert sorted(sheets["JPX詳細_基本情報"]["証券コード"]) == ["1483", "1484"]


@patch("time.sleep", lambda s: None)
def test_取り直しても取れなければ失敗に残る(rec):
    job = _job("jpxdetail", ["5938"])

    def fake(opener, code4, sleep_sec, opts=None, counter=None):
        raise _http(503)

    with patch.object(jpxdetail, "_fetch_detail_for_ticker", fake), \
         patch.object(jpxdetail, "_b", MagicMock()):
        jpxdetail.fetch_jpxdetail(job)
    assert [f["code"] for f in job.failures] == ["5938"]
    assert "503" in job.failures[0]["reason"]
    assert any("取り直しても取れませんでした" in x["msg"] for x in job.logs)


@patch("time.sleep", lambda s: None)
def test_アクセス制限で止めたら取り直さない(rec):
    seen = []

    def fake(opener, code4, sleep_sec, opts=None, counter=None):
        seen.append(code4)
        if code4 == "1483":
            raise _http(502)
        raise RuntimeError("アクセス制限(429)を検知")

    job = _job("jpxdetail", ["1483", "1484", "1485"])
    with patch.object(jpxdetail, "_fetch_detail_for_ticker", fake), \
         patch.object(jpxdetail, "_b", MagicMock()):
        jpxdetail.fetch_jpxdetail(job)
    assert seen == ["1483", "1484"]                     # 1485 にも 1483 の取り直しにも行かない
    assert [f["code"] for f in job.failures] == ["1483", "1484"]


@patch("time.sleep", lambda s: None)
def test_検索フォーム戻りは取り直さない(rec):
    seen = []

    def fake(opener, code4, sleep_sec, opts=None, counter=None):
        seen.append(code4)
        raise jpxdetail.SearchFormReturned("詳細ページが返ってきませんでした")

    job = _job("jpxdetail", ["6264"])
    with patch.object(jpxdetail, "_fetch_detail_for_ticker", fake), \
         patch.object(jpxdetail, "_b", MagicMock()):
        jpxdetail.fetch_jpxdetail(job)
    assert seen == ["6264"]
    assert [f["code"] for f in job.failures] == ["6264"]


@patch("time.sleep", lambda s: None)
def test_待っている間に停止したら取り直さない(rec):
    seen = []
    job = _job("jpxdetail", ["1483"])

    def fake(opener, code4, sleep_sec, opts=None, counter=None):
        seen.append(code4)
        job.stop_flag.set()            # 1周目のあとで停止ボタン
        raise _http(502)

    with patch.object(jpxdetail, "_fetch_detail_for_ticker", fake), \
         patch.object(jpxdetail, "_b", MagicMock()):
        jpxdetail.fetch_jpxdetail(job)
    assert seen == ["1483"]
    assert [f["code"] for f in job.failures] == ["1483"]


def test_取り直しの待ち時間():
    assert chunk.retry_wait_seconds({}) == 30
    assert chunk.retry_wait_seconds({"retry_wait_sec": 5}) == 5
    assert chunk.retry_wait_seconds({"retry_wait_sec": "x"}) == 30
    job = SimpleNamespace(stop_flag=threading.Event())
    with patch("time.sleep", lambda s: None):
        assert chunk.wait_before_retry(job, 3) is True
        job.stop_flag.set()
        assert chunk.wait_before_retry(job, 3) is False


def test_JPX株価は503の銘柄を最後に取り直す(rec):
    hits = {"5938": 0}

    def fake_fetch(url, timeout=30, max_hops=4, headers=None):
        if "alertmessage.aspx" in url:
            return b'{"status":0,"message":""}'
        if "5938" in url:
            hits["5938"] += 1
            if hits["5938"] == 1:
                raise _http(503)
        return FIXTURE.encode("utf-8")

    job = _job("jpxquote", ["1301", "5938"])
    with patch.object(bulk, "fetch_public_url", fake_fetch), \
         patch.object(bulk, "_save_raw", lambda *a, **k: ""), \
         patch("time.sleep", lambda s: None):
        sheets = jpxquote.fetch_jpxquote(job)
    assert hits["5938"] == 2
    assert job.failures == [] and rec["results"] == []
    assert len(sheets["JPX株価_現在値"]) == 2


def test_JPX株価は502が出ても全体を止めずに取り直す(rec):
    """fetch_public_url は 5xx を RuntimeError の仲間で投げる。前は「アクセス制限」と同じ扱いで全体が止まった。"""
    hits = {"5938": 0}
    seen = []

    def fake_fetch(url, timeout=30, max_hops=4, headers=None):
        if "alertmessage.aspx" in url:
            return b'{"status":0,"message":""}'
        seen.append(url)
        if "5938" in url:
            hits["5938"] += 1
            if hits["5938"] == 1:
                raise bulk._PublicHTTPError(502, None)
        return FIXTURE.encode("utf-8")

    job = _job("jpxquote", ["5938", "1301"])
    with patch.object(bulk, "fetch_public_url", fake_fetch), \
         patch.object(bulk, "_save_raw", lambda *a, **k: ""), \
         patch("time.sleep", lambda s: None):
        sheets = jpxquote.fetch_jpxquote(job)
    assert hits["5938"] == 2                       # 1301 にも進み、最後に 5938 を取り直した
    assert any("1301" in u for u in seen)
    assert job.failures == [] and len(sheets["JPX株価_現在値"]) == 2


def test_サーバーのHTTPエラーの見分け():
    assert chunk.is_transient(chunk.ServerHTTPError(502)) is True
    assert chunk.is_transient(chunk.ServerHTTPError(404)) is False
    assert not isinstance(chunk.ServerHTTPError(502), RuntimeError)


# ── KI-28：J-Quants・JPXクオート詳細・JPXクオート一括も、取れなかった分を失敗として残す ──

import json
import urllib.error

from core import jquants, jquote, store


def _http(code):
    return urllib.error.HTTPError("https://example.invalid/", code, "x", None, None)


def _jq_ok():
    return json.dumps({"daily_quotes": [{"Date": "2026-12-18", "Open": 1, "High": 1, "Low": 1,
                                         "Close": 1, "Volume": 1}]}).encode()


def _run_jquants(job, get):
    with patch.object(jquants, "_id_token", lambda opts: "t"), \
         patch.object(jquants, "_get", get), \
         patch.object(bulk, "_save_raw", lambda *a, **k: ""), \
         patch.object(store, "upsert_prices", lambda code, rows, source="": len(rows)), \
         patch("time.sleep", lambda s: None):
        return jquants.fetch_jquants(job)


def test_JQuantsの取れなかった銘柄は失敗として残り最後に1回だけ取り直す(rec):
    hits = {}

    def get(url, headers=None, timeout=30):
        code = url.rsplit("=", 1)[1][:4]
        hits[code] = hits.get(code, 0) + 1
        if code == "7203":
            raise _http(503)                          # 取り直しても 503
        if code == "6758" and hits[code] == 1:
            raise ConnectionResetError("reset")       # 取り直しで取れる
        if code == "9984":
            raise _http(404)                          # 一時的ではない → 取り直さない
        return _jq_ok()

    job = _job("jquants", ["7203", "6758", "9984", "9432"])
    job.opts["retry_wait_sec"] = 0
    out = _run_jquants(job, get)
    assert hits == {"7203": 2, "6758": 2, "9984": 1, "9432": 1}
    assert [f["code"] for f in job.failures] == ["7203", "9984"]
    fails = [r for r in rec["results"] if r["outcome"] == "失敗"]
    assert [(r["sheet"], r["source"]) for r in fails] == [("7203", "J-Quants"), ("9984", "J-Quants")]
    assert "code=72030" in fails[0]["url"]
    assert set(out) == {"6758_日足", "9432_日足"}


def test_JQuantsはアクセス制限で止め取り直さない(rec):
    calls = []

    def get(url, headers=None, timeout=30):
        calls.append(url)
        raise RuntimeError("アクセス制限(429)を検知。取得を停止します")

    job = _job("jquants", ["7203", "6758"])
    job.opts["retry_wait_sec"] = 0
    _run_jquants(job, get)
    assert len(calls) == 1                            # 次の銘柄にも、取り直しにも行かない
    assert [f["code"] for f in job.failures] == ["7203"]


def _run_detail(job, fetch_one, html):
    from core import jpxquote as jq
    with patch.object(jq, "_fetch_one", fetch_one), \
         patch.object(jquote, "_detail_html", html), \
         patch.object(bulk, "_save_raw", lambda *a, **k: ""), \
         patch.object(store, "upsert_prices", lambda code, rows, source="": len(rows)), \
         patch("time.sleep", lambda s: None):
        return jquote.fetch_jquote_detail(job)


def test_JPXクオート詳細の取れなかった銘柄は失敗として残る(rec):
    json_calls, html_calls = [], []

    def fetch_one(code4, opts=None, **k):
        json_calls.append(code4)
        if code4 == "7203":
            raise chunk.ServerHTTPError(503)
        return {"A_HISTDAYL": "", "INDEX_INFOMATION": []}, b"{}"

    def html(code, disptype=None, timeout=30):
        html_calls.append((code, disptype))
        raise _http(503)

    job = _job("jquote_detail", ["7203", "9432"])
    job.opts["retry_wait_sec"] = 0
    out = _run_detail(job, fetch_one, html)
    assert json_calls.count("7203") == 2              # 最後に1回だけ取り直した
    assert [f["code"] for f in job.failures] == ["7203"]
    assert [r["sheet"] for r in rec["results"] if r["outcome"] == "失敗"] == ["7203"]
    assert "9432_現在値" in out


def test_JPXクオート詳細は詳細ページの403で止める(rec):
    html_calls = []

    def fetch_one(code4, opts=None, **k):
        raise chunk.ServerHTTPError(503)

    def html(code, disptype=None, timeout=30):
        html_calls.append((code, disptype))
        raise _http(403)

    job = _job("jquote_detail", ["7203", "9432"])
    job.opts["retry_wait_sec"] = 0
    _run_detail(job, fetch_one, html)
    assert html_calls == [("7203", "historical")]     # 403 のあとは次のページにも次の銘柄にも行かない
    assert [f["code"] for f in job.failures] == ["7203"]


def test_JPXクオート詳細は該当なしなら失敗にしない(rec):
    def fetch_one(code4, opts=None, **k):
        return None, b"{}"

    def html(code, disptype=None, timeout=30):
        return "<html></html>"

    job = _job("jquote_detail", ["1111"])
    _run_detail(job, fetch_one, html)
    assert job.failures == []


def _run_pages(job, fetch_page):
    with patch.object(jquote, "_fetch_page", fetch_page), \
         patch.object(store, "upsert_indicator", lambda *a, **k: None), \
         patch.object(store, "upsert_stocks", lambda *a, **k: None), \
         patch("time.sleep", lambda s: None):
        return jquote.fetch_jquote(job)


def _page(n):
    return {"section1": {"pagecount": 3, "hitcount": 75, "data": [
        {"TTCODE2": str(1000 + n), "FLLN": f"銘柄{n}", "DPP": "100"}]}}


def test_JPXクオート一括の飛ばしたページは取り直し_だめなら失敗として残る(rec):
    calls = []

    def fetch_page(page, maxdisp, timeout=30, opts=None, counter=None):
        calls.append(page)
        if page == 2:
            raise _http(503)
        return _page(page)

    job = _job("jquote", ["BULK"])
    job.opts["retry_wait_sec"] = 0
    _run_pages(job, fetch_page)
    assert calls == [1, 2, 3, 2]
    assert [f["code"] for f in job.failures] == ["2ページ目"]
    fails = [r for r in rec["results"] if r["outcome"] == "失敗"]
    assert fails[0]["sheet"] == "2ページ目" and "page=2" in fails[0]["url"]


def test_JPXクオート一括は取り直しで取れたら失敗にしない(rec):
    calls = []

    def fetch_page(page, maxdisp, timeout=30, opts=None, counter=None):
        calls.append(page)
        if page == 2 and calls.count(2) == 1:
            raise urllib.error.URLError("reset")
        return _page(page)

    job = _job("jquote", ["BULK"])
    job.opts["retry_wait_sec"] = 0
    _run_pages(job, fetch_page)
    assert calls == [1, 2, 3, 2] and job.failures == []


def test_JPXクオート一括は429で止める(rec):
    calls = []

    def fetch_page(page, maxdisp, timeout=30, opts=None, counter=None):
        calls.append(page)
        if page == 2:
            raise _http(429)
        return _page(page)

    job = _job("jquote", ["BULK"])
    job.opts["retry_wait_sec"] = 0
    _run_pages(job, fetch_page)
    assert calls == [1, 2]                            # 3ページ目にも、取り直しにも行かない
    assert [f["code"] for f in job.failures] == ["2ページ目"]


def test_アクセス制限の見分け():
    assert chunk.is_access_limit(_http(403)) and chunk.is_access_limit(_http(429))
    assert not chunk.is_access_limit(_http(503))
    assert chunk.is_access_limit(RuntimeError("アクセス制限(429)"))
    assert not chunk.is_access_limit(chunk.ServerHTTPError(503))
    assert not chunk.is_access_limit(bulk._PublicHTTPError(502, None))
    assert chunk.is_access_limit(bulk._PublicHTTPError(429, None))


def test_JPXクオート一括の1ページ目が取れないときも失敗として残る(rec):
    def fetch_page(page, maxdisp, timeout=30, opts=None, counter=None):
        raise _http(503)

    job = _job("jquote", ["BULK"])
    out = _run_pages(job, fetch_page)
    assert "エラー" in out
    assert [f["code"] for f in job.failures] == ["1ページ目"]

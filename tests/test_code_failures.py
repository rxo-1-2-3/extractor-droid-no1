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

# -*- coding: utf-8 -*-
"""JAXのサイトの裏で使われているAPI（銘柄一覧 デイ・ナイト／相場表一覧）。

形は利用者のブラウザで開いた実物（2026-12-12）をそのまま小さくしたもの。
"""
import json
import os
import sys
from datetime import date

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import bulk, jaxquote  # noqa: E402
from core.jobs import Job  # noqa: E402


def _item(i, sym, name, en, mc, lot, base, mx, mn):
    return {"id": i, "symbol": sym, "symbol_info": {"name": name, "name_en": en},
            "margin_class": mc, "lot_size": lot, "base_px": base, "max_px": mx, "min_px": mn}


PAGE1 = {"count": 3, "page": 1, "pages": 2, "page_size": 2, "results": [
    _item(1, "1301", "極洋", "KYOKUYO CO., LTD.", "L", 100, "4600.0000", "5300.0000", "3900.0000"),
    _item(6, "130A", "Ｖｅｒｉｔａｓ　Ｉｎ　Ｓｉｌｉｃｏ", "VERITAS IN SILICO INC.", "S", 100,
          "232.0000", "312.0000", "152.0000")]}
PAGE2 = {"count": 3, "page": 2, "pages": 2, "page_size": 2, "results": [
    _item(41, "1382", "ホーブ", "HOB CO., LTD.", "N", 100, "1137.0000", "1437.0000", "837.0000")]}

REPORTS = [
    {"trade_date": "2026-12-11", "title": "株式相場表_20261211", "filename": "ohlc-report-20261211.pdf",
     "file_path": "/files/daily_quotes_reports/ohlc-report-20261211.pdf"},
    {"trade_date": "2026-12-10", "title": "株式相場表_20261210", "filename": "ohlc-report-20261210.pdf",
     "file_path": "/files/daily_quotes_reports/ohlc-report-20261210.pdf"},
]


class TestListFrame:
    def test_形を揃える(self):
        df = bulk.jax_list_frame(PAGE1["results"], "デイ")
        assert list(df.columns) == list(bulk.JAX_LIST_COLS)
        assert df["銘柄コード"].tolist() == ["1301", "130A"], "130A を崩さない"
        r = df.iloc[0]
        assert (r["銘柄名"], r["銘柄名_英語"], r["信用区分"], r["売買単位"]) == \
            ("極洋", "KYOKUYO CO., LTD.", "L", 100)
        assert (r["基準値段"], r["値幅上限"], r["値幅下限"]) == (4600.0, 5300.0, 3900.0)
        assert r["セッション"] == "デイ"


class TestFetchLists:
    def _run(self, monkeypatch, pages_by_url, include=None):
        calls = []

        def fake_get(url, timeout=20, referer=None):
            calls.append((url, referer))
            for key, body in pages_by_url.items():
                if key in url:
                    if isinstance(body, Exception):
                        raise body
                    return json.dumps(body).encode()
            raise AssertionError(url)
        monkeypatch.setattr(bulk, "_get", fake_get)
        monkeypatch.setattr(bulk, "_save_raw", lambda *a, **k: None)
        job = Job("jax", [], {"include": include} if include else {})
        payload = {}
        n = bulk.fetch_jax_api_lists(job, payload)
        return n, payload, calls

    def test_全ページを読む(self, monkeypatch):
        n, payload, calls = self._run(monkeypatch, {
            "day/list?page_size=500&page=1": PAGE1, "day/list?page_size=500&page=2": PAGE2,
            "night/list?page_size=500&page=1": {**PAGE2, "pages": 1}})
        assert len(payload["JAX_銘柄一覧API_デイ"]) == 3
        assert len(payload["JAX_銘柄一覧API_ナイト"]) == 1
        assert n == 4
        assert calls[0][1] == f"{bulk.JAX_HOST}/ja/stock-info/day", "Refererはその表を出しているページ"
        assert calls[-1][1] == f"{bulk.JAX_HOST}/ja/stock-info/night"

    def test_断られたら残りも叩かない(self, monkeypatch):
        n, payload, calls = self._run(monkeypatch, {
            "day/list": RuntimeError("アクセス制限(403)を検知。取得を停止します"),
            "night/list": PAGE1})
        assert n == 0 and payload == {}
        assert len(calls) == 1

    def test_形が変わったら失敗にする(self, monkeypatch):
        n, payload, _ = self._run(monkeypatch, {"day/list": {"items": []}, "night/list": {"items": []}})
        assert n == 0 and payload == {}

    def test_選ばなければ叩かない(self, monkeypatch):
        n, payload, calls = self._run(monkeypatch, {}, include=["JAX_全銘柄_デイ"])
        assert calls == []


class TestReportList:
    def test_一覧を表にする(self):
        df = jaxquote.parse_report_list(REPORTS)
        assert df["取引日"].tolist() == ["2026-12-11", "2026-12-10"]
        assert df.iloc[0]["URL"] == "https://www.japanalternativex.co.jp/files/daily_quotes_reports/ohlc-report-20261211.pdf"

    def test_最新の日を返す(self, monkeypatch):
        monkeypatch.setattr(bulk, "fetch_public_url",
                            lambda url, timeout=30, headers=None: json.dumps(REPORTS).encode())
        job, payload = Job("jax", [], {}), {}
        assert jaxquote.latest_from_list(job, payload, today=date(2026, 12, 12)) == date(2026, 12, 11)
        assert len(payload[jaxquote.LIST_SHEET]) == 2

    def test_月初めは前の月も見る(self, monkeypatch):
        seen = []

        def fake(url, timeout=30, headers=None):
            seen.append(url)
            return json.dumps([] if "2027-01" in url else REPORTS).encode()
        monkeypatch.setattr(bulk, "fetch_public_url", fake)
        got = jaxquote.latest_from_list(Job("jax", [], {}), {}, today=date(2027, 1, 4))
        assert got == date(2026, 12, 11)
        assert [u.rsplit("=", 1)[-1] for u in seen] == ["2027-01", "2026-12"]

    def test_読めなければNoneで今までの探し方に任せる(self, monkeypatch):
        def fake(url, timeout=30, headers=None):
            raise TimeoutError("timed out")
        monkeypatch.setattr(bulk, "fetch_public_url", fake)
        assert jaxquote.latest_from_list(Job("jax", [], {}), {}) is None

    def test_断られたら相場表も取りにいかない(self, monkeypatch):
        urls = []

        def fake(url, timeout=30, headers=None):
            urls.append(url)
            raise RuntimeError("アクセス制限(403)")
        monkeypatch.setattr(bulk, "fetch_public_url", fake)
        from core import cache
        monkeypatch.setattr(cache, "load", lambda *a, **k: None)
        payload = {}
        jaxquote.fetch(Job("jax", [], {}), payload)
        assert len(urls) == 1 and "daily-quotes-report" in urls[0]
        assert jaxquote.SHEET in payload, "取れなくてもシートは残す"

    def test_相場表は一覧の最新日から取りにいく(self, monkeypatch):
        urls = []
        monkeypatch.setattr(jaxquote, "latest_from_list", lambda job, payload, today=None: date(2026, 12, 10))

        def fake(url, timeout=30, headers=None):
            urls.append(url)
            raise RuntimeError("アクセス制限(403)")
        monkeypatch.setattr(bulk, "fetch_public_url", fake)
        from core import cache
        monkeypatch.setattr(cache, "load", lambda *a, **k: None)
        jaxquote.fetch(Job("jax", [], {}), {})
        assert urls and urls[0].endswith("ohlc-report-20261210.pdf")

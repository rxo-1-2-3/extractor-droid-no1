# -*- coding: utf-8 -*-
"""表が無いページは、中身をPDFで配っている。

名証と札証の7ページは <table> が無く、本体はPDF。HTML対象のままだと
毎回「表が見つかりません」で失敗していた。
リンクは <a href> だけでなく **<select><option value>** にも入っている
（札証の空売り集計日次は4,419個のoptionが日付ごとのPDF）。
"""
import sys
import threading
import types

import pytest

sys.path.insert(0, ".")
from core import bulk, manifest as M          # noqa: E402


def job():
    j = types.SimpleNamespace(mode="exstats", label="x", job_id="t", state="", note="",
                              opts={}, items=[], logs=[], current="", done=0,
                              total=0, rows=0, stop_flag=threading.Event())
    j.log = lambda lv, m: j.logs.append((lv, m))
    return j


class TestFilesOnPage:
    def test_aタグから拾う(self):
        html = '<a href="./files/zenba.pdf">前場</a>'
        got = bulk._files_on_page(html, "https://www.nse.or.jp/market/condition/table/")
        assert got == ["https://www.nse.or.jp/market/condition/table/files/zenba.pdf"]

    def test_optionからも拾う(self):
        """札証の日付選択はこの形。href しか見ないと1本も見つからない。"""
        html = ('<select><option value="/files/ss/2026/12/20261210_short_selling.pdf">'
                '10日</option></select>')
        got = bulk._files_on_page(html, "https://www.sse.or.jp/market/karauri/daily")
        assert got == ["https://www.sse.or.jp/files/ss/2026/12/20261210_short_selling.pdf"]

    def test_重複は1本にする(self):
        html = '<a href="/a.pdf">1</a><a href="/a.pdf">2</a>'
        assert len(bulk._files_on_page(html, "https://x.jp/")) == 1

    def test_PDF以外は拾わない(self):
        html = '<a href="/a.png">1</a><a href="/b.js">2</a>'
        assert bulk._files_on_page(html, "https://x.jp/") == []

    @pytest.mark.parametrize("ext", [".pdf", ".xls", ".xlsx", ".csv"])
    def test_拾う拡張子(self, ext):
        got = bulk._files_on_page(f'<a href="/a{ext}">x</a>', "https://x.jp/")
        assert got and got[0].endswith(ext)


class TestExstatsFiles:
    """どのPDFを取るかは、実際にページを見て決めた形だけを書く。"""

    def test_7ページぶん書いてある(self):
        for s in ("名証_前場相場表", "名証_相場表速報", "札証_空売り集計日次",
                  "札証_空売り集計月次", "札証_月間出来高", "札証_時価総額"):
            assert s in bulk.EXSTATS_FILES, s

    @pytest.mark.parametrize("sheet,url,hit", [
        ("名証_前場相場表", "https://x/files/zenba.pdf", True),
        ("名証_前場相場表", "https://x/files/sokuhou.pdf", False),
        ("札証_空売り集計日次", "/files/ss/2026/12/20261210_short_selling.pdf", True),
        ("札証_空売り集計月次", "/files/mss/2026/202611_monthly_short_selling.pdf", True),
        ("札証_月間出来高", "/files/sls/2026/202611_simple_listed_stocks.pdf", True),
        ("札証_時価総額", "/files/als/2026/202610_all_listed_stocks.pdf", True),
        ("札証_時価総額", "/files/sls/2026/202610_simple_listed_stocks.pdf", False),
    ])
    def test_形の当たり外れ(self, sheet, url, hit):
        rx, _last = bulk.EXSTATS_FILES[sheet]
        assert bool(rx.search(url)) is hit

    def test_日付入りは新しいものを取る(self):
        for s in ("札証_空売り集計日次", "札証_空売り集計月次",
                  "札証_月間出来高", "札証_時価総額"):
            assert bulk.EXSTATS_FILES[s][1] is True, f"{s} は最新を取るべき"

    def test_日付の入らないものは最新扱いしない(self):
        for s in ("名証_前場相場表", "名証_相場表速報"):
            assert bulk.EXSTATS_FILES[s][1] is False


class TestExstatsPdf:
    def test_形を書いていないシートは何もしない(self):
        """どのPDFが本体か分からないまま拾うと、別物を掴む。"""
        p = {}
        assert bulk._exstats_pdf(job(), p, "知らないシート", "https://x/",
                                 '<a href="/a.pdf">x</a>', "nse") is False
        assert p == {}

    def test_候補が無ければ何もしない(self):
        p = {}
        assert bulk._exstats_pdf(job(), p, "名証_前場相場表", "https://x/",
                                 "<html></html>", "nse") is False

    def test_新しいものを選ぶ(self, monkeypatch):
        got = {}
        monkeypatch.setattr(bulk, "_get", lambda u, **k: got.setdefault("u", u) or b"%PDF")
        monkeypatch.setattr(bulk, "_save_raw", lambda *a, **k: None)
        monkeypatch.setattr(bulk, "_parse_pdf_best",
                            lambda *a, **k: (__import__("pandas").DataFrame([{"a": 1}]), "tables"))
        html = ('<option value="/files/ss/2026/12/20261208_short_selling.pdf">8</option>'
                '<option value="/files/ss/2026/12/20261210_short_selling.pdf">10</option>')
        p = {}
        assert bulk._exstats_pdf(job(), p, "札証_空売り集計日次",
                                 "https://www.sse.or.jp/market/karauri/daily", html, "sse")
        assert got["u"].endswith("20261210_short_selling.pdf")
        assert len(p["札証_空売り集計日次"]) == 1

    def test_描画後のHTMLからも探す(self, monkeypatch):
        monkeypatch.setattr(bulk, "_get", lambda u, **k: b"%PDF")
        monkeypatch.setattr(bulk, "_save_raw", lambda *a, **k: None)
        monkeypatch.setattr(bulk, "_parse_pdf_best",
                            lambda *a, **k: (__import__("pandas").DataFrame([{"a": 1}]), "t"))
        p = {}
        assert bulk._exstats_pdf(job(), p, "名証_前場相場表", "https://x/", "<html></html>",
                                 "nse", rendered='<a href="/files/zenba.pdf">x</a>')

    def test_PDFを読めなければ失敗として残す(self, monkeypatch):
        import pandas as pd
        j = job()
        M.begin(j)
        monkeypatch.setattr(bulk, "_get", lambda u, **k: b"%PDF")
        monkeypatch.setattr(bulk, "_save_raw", lambda *a, **k: None)
        monkeypatch.setattr(bulk, "_parse_pdf_best", lambda *a, **k: (pd.DataFrame(), None))
        p = {}
        assert bulk._exstats_pdf(j, p, "名証_前場相場表", "https://x/",
                                 '<a href="/files/zenba.pdf">x</a>', "nse")
        assert "名証_前場相場表" in p                     # シートは残す
        assert M.active()["results"][-1]["outcome"] == "失敗"
        M._local.current = None


class TestPageNothing:
    """ページが「ございません」と書いているときは該当なし。"""

    @pytest.mark.parametrize("t", [
        "「空売り残高に関する情報」はございません。",
        "該当はありません",
        "掲載はありません",
    ])
    def test_見つける(self, t):
        assert bulk._PAGE_NOTHING.search(t)

    def test_普通の本文は当たらない(self):
        assert not bulk._PAGE_NOTHING.search("空売り残高の一覧はこちらです")

    def test_本文を取り出せる(self):
        assert "ございません" in bulk._page_text("<p>ございません</p>")

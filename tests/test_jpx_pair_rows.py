# -*- coding: utf-8 -*-
"""JPX「新規上場銘柄一覧」の1社2行の表を、1社1行にそろえた版（IPO_1社1行）。

実物：2026-12-13 に利用者のブラウザで保存したページ（tests/fixtures/jpx_new_listing_20261213.html。
先頭6社だけ残した）。元のシートと整形CSV jpx_新規上場銘柄一覧 は仲良し君が読むので、
名前も列も変わっていないことをここで固定する。
"""

import math
import threading
from pathlib import Path

import pytest

from core import bulk, jpxpairrows, twolevel

FIX = Path(__file__).parent / "fixtures" / "jpx_new_listing_20261213.html"


@pytest.fixture()
def html():
    return FIX.read_text(encoding="utf-8")


class TestParse:
    def test_1社1行になる(self, html):
        df, why = jpxpairrows.new_listing_rows(html)
        assert why == "6社" and len(df) == 6
        assert df["証券コード"].tolist() == ["711A", "686A", "688A", "710A", "677A", "676A"]

    def test_下の行の値が正しい列に入る(self, html):
        df, _ = jpxpairrows.new_listing_rows(html)
        r = df.iloc[0]
        assert r["会社名"] == "ユニテックフーズ（株）"
        assert r["市場区分"] == "スタンダード"                 # 元の表では「コード_市場区分」に重なっていた
        assert r["公募・売出価格(円)"] == 1250
        assert r["売出(千株)"] == "1,507.9(OA271.1)"          # 元の書き方も残す
        assert r["売出_数(千株)"] == 1507.9 and r["売出_OA(千株)"] == 271.1
        assert r["仮条件(円)"] == "1,180～1,250"
        assert r["仮条件_下限(円)"] == 1180 and r["仮条件_上限(円)"] == 1250
        assert r["公募(千株)"] == 300 and r["売買単位"] == 100
        assert r["上場日_日付"] == "2026/12/22" and r["上場承認日"] == "2026/11/18"

    def test_カンマ付きのOAも読む(self, html):
        df, _ = jpxpairrows.new_listing_rows(html)
        r = df[df["証券コード"] == "677A"].iloc[0]
        assert r["売出_数(千株)"] == 13899.5 and r["売出_OA(千株)"] == 2542.4

    def test_公募なしは空(self, html):
        df, _ = jpxpairrows.new_listing_rows(html)
        r = df[df["証券コード"] == "676A"].iloc[0]
        assert math.isnan(r["公募(千株)"])

    def test_PDFの絵のマスはリンクを値にする(self, html):
        df, _ = jpxpairrows.new_listing_rows(html)
        r = df.iloc[0]
        for col in ("会社概要", "確認書", "Iの部", "CG報告書"):
            assert r[col].startswith("https://www.jpx.co.jp/listing/stocks/new/") and r[col].endswith(".pdf")
        assert r["会社名_リンク"] == "https://www.unitecfoods.co.jp/"
        assert r["決算短信"] == "-"

    def test_整えた版なので重ねて整形しない(self, html):
        df, _ = jpxpairrows.new_listing_rows(html)
        assert not twolevel.needs_tidy(df.columns)

    def test_形が違えば作らない(self, html):
        broken = html.replace('<td class="a-right w-space tb-color001">300</td>', "", 1)
        assert broken != html
        df, why = jpxpairrows.new_listing_rows(broken)
        assert df is None and "形が想定と違います" in why

    def test_表が無ければ作らない(self):
        df, why = jpxpairrows.new_listing_rows("<html><body><p>なし</p></body></html>")
        assert df is None and "見つかりません" in why


class _Job:
    def __init__(self):
        self.opts = {}
        self.logs = []
        self.stop_flag = threading.Event()

    def log(self, lv, msg):
        self.logs.append((lv, msg))


@pytest.fixture()
def run_jpx(monkeypatch, html):
    saved = {}
    monkeypatch.setattr(bulk, "_save_parsed_csv",
                        lambda source, name, df: saved.__setitem__(f"{source}_{name}", df))
    monkeypatch.setattr(bulk, "_included", lambda job, sheet: sheet == "新規上場銘柄一覧")

    def go(page=html):
        monkeypatch.setattr(bulk, "_get_text", lambda url, *a, **k: page)
        job, payload = _Job(), {}
        bulk._fetch_jpx_html(job, payload, {})
        twolevel.tidy_payload(job, payload)
        return job, payload, saved
    return go


class TestFetch:
    # 仲良し君が読む整形CSV jpx_新規上場銘柄一覧 の列。変えてはいけない
    ORIGINAL_CSV_COLUMNS = ["証券コード", "上場日 （上場承認日）_上場日 （上場承認日）",
                            "会社名（注3）_会社名（注3）", "コード_市場区分",
                            "仮条件（円）_公募・売出価格 （円）", "公募（千株）_売出（千株） （注7）",
                            "売買 単位_決算 短信 （注8）"]

    def test_元のシートとCSVはそのまま_別に足す(self, run_jpx):
        job, payload, saved = run_jpx()
        assert payload["新規上場銘柄一覧"].shape == (12, 6)          # 2行×6社のまま
        assert list(saved["jpx_新規上場銘柄一覧"].columns) == self.ORIGINAL_CSV_COLUMNS
        assert saved["jpx_新規上場銘柄一覧"]["証券コード"].tolist()[0] == "711A"
        assert payload["IPO_1社1行"].shape[0] == 6
        assert saved["jpx_IPO_1社1行"]["市場区分"].tolist()[:3] == ["スタンダード", "スタンダード", "グロース"]
        assert "IPO_1社1行_整形" not in payload
        assert any("1社1行にそろえた版" in m for _, m in job.logs)

    def test_作れなくても元は取る(self, run_jpx, html):
        job, payload, saved = run_jpx(html.replace('<td class="a-right w-space tb-color001">300</td>', "", 1))
        assert "新規上場銘柄一覧" in payload and "jpx_新規上場銘柄一覧" in saved
        assert "IPO_1社1行" not in payload and "jpx_IPO_1社1行" not in saved
        assert any(lv == "warn" and "1社1行の版は作りませんでした" in m for lv, m in job.logs)

    def test_対象は新規上場だけ(self):
        assert set(jpxpairrows.PAIR_TARGETS) == {"新規上場銘柄一覧"}
        from core.jpxsources import JPX_HTML_TARGETS
        assert "新規上場銘柄一覧" in {t["sheet"] for t in JPX_HTML_TARGETS}

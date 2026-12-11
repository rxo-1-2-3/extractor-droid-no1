# -*- coding: utf-8 -*-
"""空売り残高の積み上げ（core/shortpos.py）と、さかのぼり取得（tools/shortpos_backfill.py）。"""
import os
import sys

import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

from core import shortpos as sp  # noqa: E402


def rep(code, seller, ratio, calc, pub, trustee="", fund="", qty=1000, prev=None, name="銘柄"):
    return {"公表日": pub, "計算年月日": calc, "銘柄コード": code, "銘柄名": name, "銘柄名_英語": "",
            "空売り者": seller, "空売り者_住所": "", "委託者": trustee, "委託者_住所": "", "信託財産": fund,
            "空売り残高割合(%)": ratio, "空売り残高数量": qty, "空売り残高売買単位数": qty // 100,
            "直近計算年月日": "", "直近空売り残高割合(%)": prev, "備考": ""}


@pytest.fixture
def con(tmp_path):
    c = sp.connect(str(tmp_path / "sp.sqlite"))
    yield c
    c.close()


def test_機関ごとに最新の報告を使う(con):
    sp.ingest(con, pd.DataFrame([rep("1407", "A証券", 0.8, "2026-11-01", "2026-11-04"),
                                 rep("1407", "B証券", 1.2, "2026-11-01", "2026-11-04")]), "20261104.xls")
    sp.ingest(con, pd.DataFrame([rep("1407", "A証券", 1.1, "2026-12-01", "2026-12-03")]), "20261203.xls")
    h = sp.holders(con)
    assert sorted(zip(h["空売り者"], h["空売り残高割合(%)"])) == [("A証券", 1.1), ("B証券", 1.2)], \
        "B証券は12月のファイルに出てこないが、11月の報告のまま残っている"
    s = sp.summary(con)
    assert s.iloc[0]["割合の合計(%)"] == pytest.approx(2.3)
    assert s.iloc[0]["機関数"] == 2
    assert s.iloc[0]["蓄積開始日"] == "2026-11-04"


def test_0点5割れの報告で数えなくなる(con):
    sp.ingest(con, pd.DataFrame([rep("1407", "A証券", 0.8, "2026-11-01", "2026-11-04")]), "a.xls")
    sp.ingest(con, pd.DataFrame([rep("1407", "A証券", 0.3, "2026-12-01", "2026-12-03")]), "b.xls")
    assert sp.holders(con).empty
    assert sp.summary(con).empty


def test_委託者や信託財産が違えば別の残高(con):
    sp.ingest(con, pd.DataFrame([rep("604A", "X社", 0.6, "2026-12-01", "2026-12-03", fund="ファンド1"),
                                 rep("604A", "X社", 0.7, "2026-12-01", "2026-12-03", fund="ファンド2")]), "a.xls")
    s = sp.summary(con)
    assert (s.iloc[0]["機関数"], s.iloc[0]["報告数"]) == (1, 2)
    assert s.iloc[0]["銘柄コード"] == "604A"


def test_同じファイルは二度読まない印が付く(con):
    df = pd.DataFrame([rep("1407", "A証券", 0.8, "2026-11-01", "2026-11-04")])
    assert not sp.loaded(con, "20261104.xls")
    sp.ingest(con, df, "20261104.xls")
    sp.ingest(con, df, "20261104.xls")
    assert sp.loaded(con, "20261104.xls")
    assert con.execute("SELECT COUNT(*) FROM reports").fetchone()[0] == 1, "同じ報告は1行"


def test_ある日時点の総量(con):
    sp.ingest(con, pd.DataFrame([rep("1407", "A証券", 0.8, "2026-11-01", "2026-11-04")]), "a.xls")
    sp.ingest(con, pd.DataFrame([rep("1407", "A証券", 2.0, "2026-12-01", "2026-12-03")]), "b.xls")
    assert sp.holders(con, as_of="2026-11-30")["空売り残高割合(%)"].tolist() == [0.8]


def test_日々の取得から積み上げる(tmp_path):
    df = pd.DataFrame([rep("1407", "A証券", 0.8, "2026-12-10", "2026-12-11")])
    summ, hold, (start, last, n) = sp.ingest_and_summarize(df, "20261211.xls", str(tmp_path / "x.sqlite"))
    assert len(summ) == 1 and len(hold) == 1 and (start, last, n) == ("2026-12-11", "2026-12-11", 1)


class TestBackfillPages:
    INDEX = """<select class="backnumber" size="1">
<option value="/markets/public/short-selling/index.html" selected="selected">2026年12月</option>
<option value="/markets/public/short-selling/00-archives-01.html">2026年11月</option>
<option value="/markets/public/short-selling/00-archives-02.html">2026年10月</option></select>
<a href="/markets/public/short-selling/t13vrt000002red8-att/20261211_Short_Positions.xls">x</a>
<a href="/markets/public/short-selling/t13vrt000002rchl-att/20261210_Short_Positions.xls">x</a>
<a href="/markets/public/short-selling/tvdivq0000002qzg-att/Reporting_Format.xls">様式</a>"""

    def test_バックナンバーはページの選択肢から取る(self):
        import shortpos_backfill as bf
        pages = bf.month_pages(self.INDEX, 12)
        assert [p.rsplit("/", 1)[-1] for p in pages] == ["index.html", "00-archives-01.html", "00-archives-02.html"]
        assert len(bf.month_pages(self.INDEX, 1)) == 2

    def test_日々のファイルだけ古い順(self):
        import shortpos_backfill as bf
        f = bf.files_on(self.INDEX, bf.INDEX)
        assert [d for d, _ in f] == ["20261210", "20261211"], "様式のファイルは拾わない"
        assert f[0][1].startswith("https://www.jpx.co.jp/markets/public/short-selling/")

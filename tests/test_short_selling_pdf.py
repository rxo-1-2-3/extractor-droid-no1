# -*- coding: utf-8 -*-
"""JPX 空売り集計（日次）のPDF（実物 2026/12/11 分）。"""
import os
import re
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import jpxsources  # noqa: E402
from core.pdfparse import PARSERS, parse_short_selling  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures")


def _read(name):
    with open(os.path.join(FIX, name), "rb") as f:
        return f.read()


def test_市場全体は1行():
    df = parse_short_selling(_read("jpx_short_selling_261211-m.pdf"))
    assert len(df) == 1
    r = df.iloc[0]
    assert r["日付"] == "2026-12-11"
    assert r["合計_売買代金(百万円)"] == 8408080
    assert r["空売り_価格規制あり_比率(%)"] == 35.3
    assert r["空売り比率(%)_計算"] == pytest.approx(46.4, abs=0.1), "(b+c)/d"


def test_業種別は34行():
    df = parse_short_selling(_read("jpx_short_selling_261211-g.pdf"))
    assert len(df) == 34, "33業種＋その他（33業種外）"
    assert df.iloc[0]["業種名"] == "水産・農林業"
    assert set(df["日付"]) == {"2026-12-11"}
    assert df[df["業種名"] == "電気機器"].iloc[0]["合計_売買代金(百万円)"] == 3130871


def test_取得先():
    t = {x["sheet"]: x for x in jpxsources.JPX_PDF_TARGETS}
    for name, fn in (("空売り集計_日次", "261211-m.pdf"), ("空売り集計_業種別", "261211-g.pdf")):
        assert t[name]["parser"] == "short_selling" and t[name]["catalog"] is False
        assert re.search(t[name]["pattern"], fn)
    assert not re.search(t["空売り集計_日次"]["pattern"], "261211-g.pdf")
    assert "short_selling" in PARSERS

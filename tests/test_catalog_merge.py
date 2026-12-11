# -*- coding: utf-8 -*-
"""クロール結果からJPX配布目録に足す道具（tools/catalog_merge.py）。"""
import csv
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import catalog_merge as cm  # noqa: E402

J = "https://www.jpx.co.jp"


def _catalog(tmp_path, rows):
    p = tmp_path / "cat.csv"
    with open(p, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["タイトル", "アドレス", "更新日", "サイズ", "ファイルタイプ", "データ概要・日本語解説"])
        w.writerows(rows)
    return str(p)


def _crawl(url, updated="—"):
    return {"url": url, "updated": "" if updated == "—" else updated, "size": "1",
            "ftype": "application/vnd.ms-excel"}


def test_乱数フォルダと日付を同一視する():
    a = cm.kind_of(f"{J}/markets/equities/ss-reg/t13vrt000002renc-att/20261211_Triggered_Stocks.xls")
    b = cm.kind_of(f"{J}/markets/equities/ss-reg/tvdivq0000000xdz-att/20261009_Triggered_Stocks.xls")
    assert a == b


def test_同じ種類だけ足し既存の説明を使う(tmp_path):
    cat = _catalog(tmp_path, [
        ["20261009_Triggered_Stocks.xls",
         f"{J}/markets/equities/ss-reg/tvdivq0000000xdz-att/20261009_Triggered_Stocks.xls",
         "2026/10/09 17:30:30", "1", "application/vnd.ms-excel", "空売り価格規制の適用銘柄リスト"],
    ])
    crawl = [_crawl(f"{J}/markets/equities/ss-reg/t13vrt000002renc-att/20261211_Triggered_Stocks.xls"),
             _crawl(f"{J}/markets/statistics-equities/program/t13vrt000002rdso-att/261209.xls")]
    _, body, add, unknown = cm.plan(crawl, cat)
    assert [r[0] for r in add] == ["20261211_Triggered_Stocks.xls"]
    assert add[0][5] == "空売り価格規制の適用銘柄リスト"
    assert sum(unknown.values()) == 1, "種類が新しいものは足さずに数えるだけ"
    assert len(body) == 1, "既存の行は変えない"


def test_既に目録にあるURLは足さない(tmp_path):
    u = f"{J}/markets/equities/ss-reg/tvdivq0000000xdz-att/20261009_Triggered_Stocks.xls"
    cat = _catalog(tmp_path, [["20261009_Triggered_Stocks.xls", u, "", "1", "", "空売り"]])
    _, _, add, _ = cm.plan([_crawl(u)], cat)
    assert add == []


def test_説明にファイル名が入っている種類は新しい名前に置き換える(tmp_path):
    cat = _catalog(tmp_path, [
        ["rb20261009.csv", f"{J}/markets/derivatives/x/tvdivq0000001abc-att/rb20261009.csv",
         "", "1", "text/csv", "統計データアーカイブ（rb20261009.csv）"],
    ])
    _, _, add, _ = cm.plan([_crawl(f"{J}/markets/derivatives/x/t13vrt000002zzzz-att/rb20261211.csv")], cat)
    assert add[0][5] == "統計データアーカイブ（rb20261211.csv）"

# -*- coding: utf-8 -*-
"""JPX詳細の表の列の並び（どの冊でも同じ並びにする）。

2026-12-14 の分割01〜07では、銘柄の種類（株式・ETF・REIT・外国株）によって
冊ごとに列の数と並びが違い、AF列から後ろに別の項目が入っていた。
"""

import pandas as pd
import pytest

from core import chunk, jpxdetail
from core.jpxdetail import BASIC_COLUMNS, to_frame

STOCK = {"証券コード": "8032", "銘柄名": "日本紙パルプ商事", "コード": "80320",
         "市場区分": "プライム", "業種": "卸売業",
         "上場株式数 （10月末時点）": "120,215,510",
         "発行済株式数 （10月末時点）": "120,215,510", "その他お知らせ": ""}
ETF = {"証券コード": "1306", "銘柄名": "ＴＯＰＩＸ連動型上場投信", "コード": "13060",
       "受益者総会開催日（予定）": "-", "管理会社（発行会社）名称": "野村アセットマネジメント",
       "上場受益権口数": "8,160,379,278", "発行済受益権口数": "8,160,379,278"}
REIT = {"証券コード": "8951", "銘柄名": "日本ビルファンド投資法人", "コード": "89510",
        "決算期1": "6月30日", "決算期2": "12月31日", "上場投資口数": "8,815,000",
        "執行役員氏名": "飯野 健司", "資産運用会社名称": "日本ビルファンドマネジメント"}
NEW = {"証券コード": "653A", "銘柄名": "ＭａｂＧｅｎｅｓｉｓ", "コード": "653A0",
       "上場株式数": "8,054,700", "発行済株式数": "8,054,700"}
FOREIGN = {"証券コード": "9399", "銘柄名": "外国の会社", "コード": "93990",
           "市場区分（国名）": "外国株グロース （シンガポール共和国）"}


def test_種類の違う冊でも列の並びが同じ():
    a = to_frame("JPX詳細_基本情報", [STOCK, ETF])          # 分割01の形
    b = to_frame("JPX詳細_基本情報", [STOCK, REIT])         # 分割07の形
    c = to_frame("JPX詳細_基本情報", [FOREIGN, NEW])        # 外国株と新規上場だけ
    n = len(BASIC_COLUMNS)
    assert list(a.columns[:n]) == list(b.columns[:n]) == list(c.columns[:n]) == list(BASIC_COLUMNS)
    # AF列（32列目）はどの冊でも同じ項目
    assert a.columns[31] == b.columns[31] == c.columns[31] == "受益者総会開催日（予定）"


def test_値は自分の列に入る():
    df = to_frame("JPX詳細_基本情報", [STOCK, ETF, REIT]).set_index("証券コード")
    assert df.loc["1306", "上場受益権口数"] == "8,160,379,278"
    assert df.loc["8951", "資産運用会社名称"] == "日本ビルファンドマネジメント"
    assert pd.isna(df.loc["8032", "上場受益権口数"])
    assert pd.isna(df.loc["1306", "資産運用会社名称"])


def test_月の入った株式数は決めた列へ写して時点を書く():
    df = to_frame("JPX詳細_基本情報", [STOCK, NEW]).set_index("証券コード")
    assert df.loc["8032", "上場株式数"] == "120,215,510"
    assert df.loc["8032", "発行済株式数"] == "120,215,510"
    assert df.loc["8032", "株式数の時点"] == "10月末"
    # 新規上場は見出しに月が無い。値はそのまま、時点は空のまま（推測しない）
    assert df.loc["653A", "上場株式数"] == "8,054,700"
    assert pd.isna(df.loc["653A", "株式数の時点"])


def test_元の見出しの列は名前を変えずに後ろへ残す():
    df = to_frame("JPX詳細_基本情報", [STOCK])
    tail = list(df.columns[len(BASIC_COLUMNS):])
    assert tail == ["上場株式数 （10月末時点）", "発行済株式数 （10月末時点）"]
    assert df.loc[0, "上場株式数 （10月末時点）"] == "120,215,510"


def test_月が変わっても決めた列は同じ():
    nov = {k.replace("10月末", "11月末"): v for k, v in STOCK.items()}
    a = to_frame("JPX詳細_基本情報", [STOCK])
    b = to_frame("JPX詳細_基本情報", [nov])
    n = len(BASIC_COLUMNS)
    assert list(a.columns[:n]) == list(b.columns[:n])
    assert b.loc[0, "株式数の時点"] == "11月末"
    assert b.loc[0, "上場株式数"] == "120,215,510"


def test_知らない項目は捨てずに後ろへ足す():
    row = dict(STOCK, **{"新しい項目": "あ"})
    df = to_frame("JPX詳細_基本情報", [row])
    assert "新しい項目" in df.columns
    assert list(df.columns).index("新しい項目") >= len(BASIC_COLUMNS)
    assert df.loc[0, "新しい項目"] == "あ"


def test_行は減らない():
    rows = [STOCK, ETF, REIT, NEW, FOREIGN]
    assert len(to_frame("JPX詳細_基本情報", rows)) == len(rows)


def test_ほかの表も決めた並び():
    df = to_frame("JPX詳細_ガバナンス", [{"証券コード": "1301", "縦覧日": "2026/06/30",
                                          "組織形態": "監査役設置会社"}])
    assert list(df.columns) == ["証券コード", *jpxdetail._CG_COLUMNS,
                                "報告書PDF_URL", "報告書HTML_URL", "XBRL_ZIP_URL"]


def test_決めていない表はそのまま():
    df = to_frame("ほかの表", [{"b": 1, "a": 2}])
    assert list(df.columns) == ["b", "a"]


def test_分割の冊にも同じ並びで書く(tmp_path, monkeypatch):
    monkeypatch.setattr(chunk, "RESUME_DIR", str(tmp_path / "resume"))
    saved = []

    def fake_export(mode, sheets, fmt="xlsx"):
        saved.append({k: list(v.columns) for k, v in sheets.items()})
        p = tmp_path / f"{mode}_{len(saved)}.{fmt}"
        p.write_text("x", encoding="utf-8")
        return str(p)

    import core.exporter as exporter
    monkeypatch.setattr(exporter, "export", fake_export)
    sp = chunk.Splitter("jpxdetail", None, {"chunk_rows": 2}, ["8032", "1306", "8951", "9399"],
                        frame=to_frame)
    basic = []
    sp.add({"JPX詳細_基本情報": basic})
    for row in (STOCK, ETF, REIT, FOREIGN):
        basic.append(row)
        sp.done(row["証券コード"])
    assert len(saved) == 2
    n = len(BASIC_COLUMNS)
    assert saved[0]["JPX詳細_基本情報"][:n] == saved[1]["JPX詳細_基本情報"][:n] == list(BASIC_COLUMNS)


def test_並べ替えに失敗しても行は捨てない(tmp_path, monkeypatch):
    monkeypatch.setattr(chunk, "RESUME_DIR", str(tmp_path / "resume"))
    saved = []

    def fake_export(mode, sheets, fmt="xlsx"):
        saved.append({k: len(v) for k, v in sheets.items()})
        p = tmp_path / f"{mode}.{fmt}"
        p.write_text("x", encoding="utf-8")
        return str(p)

    import core.exporter as exporter
    monkeypatch.setattr(exporter, "export", fake_export)

    def broken(name, rows):
        raise ValueError("こわれた")

    sp = chunk.Splitter("jpxdetail", None, {"chunk_rows": 1}, ["8032"], frame=broken)
    basic = [STOCK]
    sp.add({"JPX詳細_基本情報": basic})
    assert sp.flush() is True
    assert saved == [{"JPX詳細_基本情報": 1}]


@pytest.mark.parametrize("label,when", [("上場株式数 （10月末時点）", "10月末"),
                                        ("発行済株式数（3月末時点）", "3月末"),
                                        ("上場株式数 (11月末時点)", "11月末")])
def test_時点の読み取り(label, when):
    m = jpxdetail._SHARE_MONTH_RE.match(label)
    assert m and m.group(2) == when

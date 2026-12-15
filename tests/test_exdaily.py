"""福証・札証の日報と札証の月間相場表、SQ履歴の詰まった見出しを文字の位置から読む（2026-12-16）。

見本のPDFはテストの中で作る（架空の銘柄・数字）。形だけ実物（福証 2026-12-14・札証 2026-12-15 の日報、
札証 2026年11月の月間相場表、JPX の sq_his.pdf）に合わせている。
"""
import io

import pytest

pytest.importorskip("reportlab")
from reportlab.pdfbase import pdfmetrics            # noqa: E402
from reportlab.pdfbase.cidfonts import UnicodeCIDFont  # noqa: E402
from reportlab.pdfgen import canvas                 # noqa: E402

from core import exdaily as X                        # noqa: E402
from core import pdflayout as L                      # noqa: E402

FONT = "HeiseiKakuGo-W5"
pdfmetrics.registerFont(UnicodeCIDFont(FONT))
H = 595


def _pdf(draw, size=(842, H)):
    b = io.BytesIO()
    c = canvas.Canvas(b, pagesize=size)
    c.setFont(FONT, 7)
    draw(c)
    c.save()
    return b.getvalue()


def _at(c, x, top, text, right=False):
    """top は上からの位置（pdfplumber の top に近い）。"""
    y = H - top - 6
    (c.drawRightString if right else c.drawString)(x, y, text)


# 相場表の13列の右端（始値〜終値 ×2、最終気配、前日比、VWAP、売買高、売買代金）
RIGHTS = [200, 235, 270, 305, 340, 375, 410, 445, 480, 515, 640, 700, 760]
DATE_X = 585


def _quotes_page(c):
    _at(c, 300, 20, "コード 午前 (The morning trading session)")
    _at(c, DATE_X - 20, 40, "年月日")
    units = ["円[\\]"] * 10 + ["円[\\]", "株[shs.]", "千円[\\thous.]"]
    for x, u in zip(RIGHTS, units):
        _at(c, x, 50, u, right=True)
    _at(c, 20, 62, "建 設 業")
    _at(c, 20, 72, "1771")
    _at(c, 48, 72, "100日本乾溜")
    vals = ["845", "857", "845", "857", "857", "857", "855", "856", "-", "6", "851.6341", "4,100", "3,491.7"]
    for x, v in zip(RIGHTS, vals):
        _at(c, x, 72, v, right=True)
    _at(c, 70, 81, "NIPPON KANRYU INDUSTRY CO.,LTD.")
    _at(c, 20, 95, "Q-Board銘柄")
    _at(c, 20, 105, "情報・通信業")
    _at(c, 20, 115, "4XX0")
    _at(c, 48, 115, "100架空テック")
    vals = ["1,200", "1,250", "1,190", "1,240", "-", "-", "-", "-", "1,245ｶ", "▲10", "1,230.5", "300", "369.1"]
    for x, v in zip(RIGHTS, vals):
        _at(c, x, 115, v, right=True)
    _at(c, DATE_X, 115, "2026/12/01", right=True)


def test_日報の相場表を1銘柄1行で読む():
    df = X.read_quotes(_pdf(_quotes_page))
    assert len(df) == 2
    a, b = df.iloc[0], df.iloc[1]
    assert (a["コード"], a["売買単位"], a["銘柄名"]) == ("1771", 100.0, "日本乾溜")
    assert a["銘柄名_英語"] == "NIPPON KANRYU INDUSTRY CO.,LTD."
    assert (a["業種"], a["市場区分"]) == ("建設業", "本則市場")
    assert a["午前_始値"] == 845 and a["午後_終値"] == 856 and a["前日比"] == 6
    assert a["売買高(株)"] == 4100 and a["売買代金(千円)"] == 3491.7
    assert (b["市場区分"], b["業種"]) == ("Q-Board", "情報・通信業")
    assert b["最終気配"] == 1245 and b["前日比"] == -10          # 特別気配の印・▲ は数に
    assert b["午後_始値"] is None or b["午後_始値"] != b["午後_始値"]   # 「-」は空
    assert b["最終約定年月日"] == "2026/12/01"


M_UNITS = [150, 210, 270, 330, 380, 430, 500, 570]       # 円 ×6、株/口、円
M_DAYS = [165, 225, 285, 345]


def _monthly_page(c):
    for x in M_UNITS[:6] + [M_UNITS[7]]:
        _at(c, x - 14, 40, "円[\\]")
    _at(c, M_UNITS[6] - 27, 40, "株/口[shs]")
    for x in M_DAYS:
        _at(c, x - 5, 30, "日")
    _at(c, 590, 40, "日数")
    _at(c, 20, 52, "架空食品 普通株式 アンビシャス")
    row = [(30, "12340"), (60, "立会内取引"), (100, "普通取引")]
    for x, t in row:
        _at(c, x, 62, t)
    nums = [(M_UNITS[0], "165"), (M_DAYS[0] + 3, "02"), (M_UNITS[1], "166"), (M_DAYS[1] + 3, "02"),
            (M_UNITS[2], "155"), (M_DAYS[2] + 3, "25"), (M_UNITS[3], "157"), (M_DAYS[3] + 3, "30"),
            (M_UNITS[4], "160.03"), (M_UNITS[5], "160.32"), (M_UNITS[6], "8,685,800"),
            (M_UNITS[7], "1,389,947,100"), (611, "19")]
    for x, t in nums:
        _at(c, x, 62, t, right=True)
    _at(c, 60, 72, "立会外自己株式取得取引普通取引")
    for x, t in [(M_UNITS[4], "923.00"), (M_UNITS[6], "330,100"), (M_UNITS[7], "304,682,300"), (611, "1")]:
        _at(c, x, 72, t, right=True)
    _at(c, 90, 82, "合計")
    for x, t in [(M_UNITS[4], "160.03"), (M_UNITS[6], "9,015,900"), (M_UNITS[7], "1,694,629,400")]:
        _at(c, x, 82, t, right=True)


def test_月間相場表を取引区分ごとに1行で読む():
    df = X.read_monthly_quotes(_pdf(_monthly_page))
    assert df["取引区分"].tolist() == ["立会内取引", "立会外自己株式取得取引", "合計"]
    a = df.iloc[0]
    assert (a["コード"], a["コード5桁"], a["銘柄名"], a["株式の種類"], a["市場区分"]) == \
        ("1234", "12340", "架空食品", "普通株式", "アンビシャス")
    assert (a["始値"], a["始値_日"], a["終値"], a["終値_日"]) == (165, 2, 157, 30)
    assert (a["売買高(株/口)"], a["売買成立日数"]) == (8685800, 19)
    assert df.iloc[1]["取引種類"] == "普通取引"                       # 続けて書かれた取引区分と種類を分ける
    assert df.iloc[2]["売買代金(円)"] == 1694629400


def _sq_page(c):
    _at(c, 20, 20, "指数先物取引等に係る最終清算数値等")
    edges = [20, 60, 110, 160, 230]
    for x0, x1 in zip(edges, edges[1:]):
        c.rect(x0, H - 50, x1 - x0, 14)                       # 見出しのセルの枠
    c.setFont(FONT, 4)
    for x0, x1, t in zip(edges, edges[1:], ["限月", "日経225", "TOPIX", "東証グロース250（注）"]):
        _at(c, x0 + 2, 40, t)
    c.setFont(FONT, 7)
    for top, lab, vals in [(56, "2021年1月", ["27,774.95", "1,832.70", "-"]),
                           (64, "2月", ["29,718.77", "1,940.02", "-"]),
                           (72, "3月", ["29,282.41", "1,930.42", "1,188.85"])]:
        _at(c, 22, top, lab)
        for x, v in zip(edges[2:], vals):
            _at(c, x - 2, top, v, right=True)


def test_詰まった見出しはセルの枠で列に分ける():
    df = L.read_char_header(_pdf(_sq_page))
    assert list(df.columns) == ["限月", "日経225", "TOPIX", "東証グロース250（注）"]
    assert df["限月"].tolist() == ["2021年1月", "2021年2月", "2021年3月"]   # 年は上から引き継ぐ
    assert df.iloc[2]["東証グロース250（注）"] == "1,188.85"


def test_大きく離した字の見出しをつなぐ():
    ws = [{"text": t, "x0": x, "x1": x + 8, "top": 10, "bottom": 18}
          for t, x in [("委", 100), ("託", 200), ("自", 520), ("己", 620), ("合", 650), ("計", 659)]]
    got = [w["text"] for w in L._merge_wide(ws)]
    assert got[:2] == ["委託", "自己"]                       # あいだの広い間隔で2つに分ける
    assert "計" in got                                       # 「計」はつながない（単独の見出しのことがある）


def test_札証の日報は索引の並びによらずいちばん新しい日を選ぶ():
    from core.bulk import _sse_latest
    idx = [
        {"year": "2026", "monthly": [{"month": "12", "date": [
            {"day": "15", "filepass": "/a/20261215_daily_report.pdf"},
            {"day": "1", "filepass": "/a/20261201_daily_report.pdf"}]}]},
        {"year": "2005", "monthly": [{"month": "10", "date": [
            {"day": "3", "filepass": "/a/20051003_daily_report.pdf"}]}]},
    ]
    assert _sse_latest(idx) == "/a/20261215_daily_report.pdf"
    assert _sse_latest([]) is None


def test_本文の版の名前は31文字に詰めても番号と本文を残す():
    from core.bulk import text_sheet_name
    a = text_sheet_name("分布_2025年度株式分布状況調査の調査結果について＜")
    b = text_sheet_name("分布_2025年度株式分布状況調査の調査結果について＜_3")
    assert a.endswith("_本文") and b.endswith("_3_本文") and a != b
    assert len(a) <= 31 and len(b) <= 31

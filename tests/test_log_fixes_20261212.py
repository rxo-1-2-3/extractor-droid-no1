"""2026-12-12 の実行ログで見つかった個別の失敗。"""
import datetime as dt
import threading
from pathlib import Path

import pandas as pd

FIX = Path(__file__).parent / "fixtures"


class _Job:
    def __init__(self, mode="x", opts=None):
        self.mode = mode
        self.opts = opts or {}
        self.stop_flag = threading.Event()
        self.rows = self.done = self.total = 0
        self.current = ""
        self.logs = []

    def log(self, lv, msg):
        self.logs.append((lv, msg))


def test_JSCC定量開示は表のあるページを読む():
    from core import jpxreference
    from core.jpxsources import JPX_REFERENCE_SOURCES
    assert JPX_REFERENCE_SOURCES["jscc_disclosure"][1].endswith("/fmi_pdf2.html")
    got = jpxreference.parse((FIX / "jscc_fmi_pdf2.html").read_bytes(), "jscc_disclosure")
    df = next(iter(got.values()))
    assert len(df) >= 8 and df["資料名"].str.endswith(".xlsx").any()


def test_JSCC定量開示が空でも例外で落ちない(monkeypatch):
    from core import bulk, jpxreference
    monkeypatch.setattr(bulk, "_get", lambda *a, **k: b"<html><body>no table</body></html>")
    monkeypatch.setattr(bulk, "_save_raw", lambda *a, **k: None)
    out = jpxreference.fetch(_Job("jscc_disclosure"))
    df = next(iter(out.values()))
    assert "エラー" in df.columns


def test_規則改正のタブは東証ページのリンクから拾う():
    from core import jpxrules
    html = ('<a href="/rules-participants/rules/revise/01.html">大阪取引所</a>'
            '<a href="/rules-participants/rules/revise/03.html">東京商品取引所</a>'
            '<a href="/rules-participants/rules/revise/02.html">日本取引所自主規制法人</a>'
            '<a href="/english/rules-participants/rules/revise/index.html">大阪取引所</a>')
    got = jpxrules.discover_tabs(html)
    assert got["大阪取引所"].endswith("/revise/01.html")
    assert got["日本取引所自主規制法人"].endswith("/revise/02.html")
    assert all("o-revise" not in t["url"] for t in jpxrules.TAB_PAGES)


def test_立会外の月次は複数引数のdoSubmitも読む():
    from core import bulk
    html = ("<table><tr><td>2026/11</td><td><a onclick=\"doSubmit('monthReportDownLoad', false, "
            "'inDto.fileName=monthStockPriceReport-202611.csv','inDto.year=2026')\">CSV</a></td></tr></table>")
    got = bulk._offex_download_links(html, "月次2026", "src")
    assert got and got[0][3] == {"inDto.fileName": "monthStockPriceReport-202611.csv",
                                 "inDto.year": "2026"}


def test_見出しだけのCSVは該当なしで同じ中身の警告も出さない():
    from core import bulk
    head = "約定成立日,集計区分,銘柄コード\r\n".encode("cp932")
    assert bulk._header_only(head, ".csv")
    assert not bulk._header_only(head + b"20261210,1,1301\r\n", ".csv")


def test_土日のTDnetは前営業日から見る():
    from core import tdnet
    sat = dt.date(2026, 12, 12)
    assert tdnet.target_dates({}, sat) == ["20261211", "20261212"]
    assert tdnet.target_dates({}, dt.date(2026, 12, 11)) == ["20261211"]
    assert tdnet.target_dates({"tdnet_date": "20261212"}, sat) == ["20261212"]


def test_整形のログは1行にまとめる():
    from core import twolevel
    job = _Job()
    payload = {f"表{i}": pd.DataFrame({"ＰＥＲ": [1], "PBR": [2]}) for i in range(5)}
    n = twolevel.tidy_payload(job, payload)
    assert n == 5
    lines = [m for _, m in job.logs if "整形" in m]
    assert len(lines) == 1 and "5 枚" in lines[0]


def test_openpyxlの印刷範囲の警告は出さない():
    # pytest はテストごとに警告フィルタを戻すので、登録している場所を確かめる
    src = (Path(__file__).resolve().parents[1] / "core" / "__init__.py").read_text(encoding="utf-8")
    assert "Print area cannot be set" in src and "filterwarnings" in src

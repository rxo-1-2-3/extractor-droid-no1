# -*- coding: utf-8 -*-
"""株探の株価注意報（/warning/?mode=X・kabutan_warn モード）。

株探は開発環境から405で読めないので、ページは作り物。表の読み方は株探ランキングと同じ。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import bulk  # noqa: E402
from core.jobs import Job  # noqa: E402

TOP = """<html><head><title>株探 | 株価注意報</title></head><body>
<a href="/warning/?mode=2_1">ストップ高</a><a href="/warning/?mode=2_2">ストップ安</a>
<a href="/warning/?mode=7_1">信用売り残の増加</a><a href="/stock/?code=7203">トヨタ</a></body></html>"""


def page(title, rows):
    trs = "".join(f"<tr><td>{c}</td><td>{n}</td><td>東Ｐ</td><td>{v}</td></tr>" for c, n, v in rows)
    return (f"<html><head><title>株探 | 株価注意報 - {title} | かぶたん</title></head><body>"
            f"<table><tr><th>コード</th><th>銘柄名</th><th>市場</th><th>株価</th></tr>{trs}</table>"
            "</body></html>").encode("utf-8")


def test_トップのリンクから名前を取る():
    assert bulk.kabutan_warn_menu(TOP) == {"2_1": "ストップ高", "2_2": "ストップ安", "7_1": "信用売り残の増加"}


def test_題とシート名():
    html = page("12月14日の決算発表予定銘柄", []).decode()
    assert bulk.kabutan_warn_title(html) == "12月14日の決算発表予定銘柄"
    assert bulk.kabutan_warn_sheet("5_1", "12月14日の決算発表予定銘柄") == "注意報_決算発表予定"
    assert bulk.kabutan_warn_sheet("9_9", "12月14日の何か銘柄") == "注意報_何か銘柄", "日付を抜いて毎日同じ名前"
    assert bulk.kabutan_warn_sheet("9_9", "") == "注意報_mode9_9"


def _run(monkeypatch, pages, opts=None):
    calls = []

    def fake(url, job=None, sheet="", timeout=30, retry_wait=6.0):
        calls.append(url)
        v = pages.get(url)
        if isinstance(v, str):
            return None, v
        return (v, "") if v is not None else (None, "HTTP 404")
    monkeypatch.setattr(bulk, "fetch_page_recorded", fake)
    monkeypatch.setattr(bulk, "_save_raw", lambda *a, **k: None)
    job = Job("kabutan_warn", [], opts or {})
    return bulk.fetch_kabutan_warn(job), calls


def test_トップにある種類を全部取る(monkeypatch):
    T = bulk.KABUTAN_WARN_TOP
    payload, calls = _run(monkeypatch, {
        T: TOP.encode(),
        f"{T}?mode=2_1": page("ストップ高", [("7203", "トヨタ", "3,000"), ("130A", "ＶＩＳ", "232")]),
        f"{T}?mode=2_2": page("ストップ安", []),
        f"{T}?mode=7_1": page("信用売り残の増加ランキング", [("1301", "極洋", "4,600")])})
    df = payload["注意報_ストップ高"]
    assert df["証券コード"].tolist() == ["7203", "130A"]
    assert set(df["注意報"]) == {"ストップ高"} and set(df["mode"]) == {"2_1"}
    assert "該当なし" in payload["注意報_ストップ安"].iloc[0]["Message"]
    assert "注意報_信用売り残の増加ランキング" in payload
    assert payload[bulk.KABUTAN_WARN_LIST_SHEET]["mode"].tolist() == ["2_1", "2_2", "7_1"]


def test_設定で種類を絞る(monkeypatch):
    T = bulk.KABUTAN_WARN_TOP
    payload, calls = _run(monkeypatch, {T: TOP.encode(), f"{T}?mode=7_1": page("x", [("1301", "極洋", "1")])},
                          {"kabutan_warn_modes": ["7_1"]})
    assert calls == [T, f"{T}?mode=7_1"]


def test_断られたらそこで止める(monkeypatch):
    T = bulk.KABUTAN_WARN_TOP
    payload, calls = _run(monkeypatch, {T: "アクセス制限(403)"})
    assert calls == [T], "トップで断られたら mode のページは叩かない"
    payload, calls = _run(monkeypatch, {T: TOP.encode(), f"{T}?mode=2_1": "アクセス制限(429)"})
    assert calls == [T, f"{T}?mode=2_1"], "途中で断られたら残りは叩かない"


def test_モードとして登録されている():
    from core.settings import MODES
    assert MODES["kabutan_warn"]["gate"] == "kabutan_enabled"
    assert bulk.BULK["kabutan_warn"] is bulk.fetch_kabutan_warn

# -*- coding: utf-8 -*-
"""TradingView の株（tvscan）と為替（tvfx）。通信はしない。応答の形は 2026-12-28 に本物で確かめた。"""
import json
from datetime import datetime, timezone

import pytest

from core import bulk, manifest, store, tvfx, tvscan
from core.jobs import Job

FRI, THU, MON = "2026-12-25", "2026-12-24", "2026-12-28"
# 読む側のツールが使っている並び。名前も順番も変えない（足すのは右端だけ）
OLD_HEADERS = ["証券コード", "市場", "ティッカー", "銘柄名", "終値", "前日比率", "前日比", "出来高", "時価総額",
               "PER", "PBR", "EPS", "配当利回り", "セクター", "業種"]


def _sec(day):
    return int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp()) if day else None


@pytest.fixture
def net(monkeypatch):
    """_scan を偽物に差し替え、頼んだ内容・残した原本・貯めた行・失敗の記録を集める。"""
    got = {"calls": [], "raw": [], "tv": [], "results": [], "answer": []}
    rec = {"results": got["results"], "files": [], "_mode_stack": ["tvscan"]}
    monkeypatch.setattr(manifest._local, "current", rec, raising=False)

    def scan(market, columns, rng_max, timeout=40, names=None):
        got["calls"].append((market, columns, names))
        if isinstance(got["answer"], Exception):
            raise got["answer"]
        data = [{"s": s, "d": [v.get(c) for c in columns]} for s, v in got["answer"]]
        return json.dumps({"totalCount": len(data), "data": data}).encode()

    def save(*a, **k):
        got["raw"].append((a[0], a[1], k.get("market_date")))

    monkeypatch.setattr(tvscan, "_scan", scan)
    monkeypatch.setattr(tvscan, "_save_raw", save)
    monkeypatch.setattr(bulk, "_save_raw", save)
    monkeypatch.setattr(store, "upsert_tv", lambda c, d, p: got["tv"].append((c, d, p)) or 1)
    return got


def _stock(day, close=100, **kw):
    return {"name": "x", "close": close, "open": 98, "high": 103, "low": 97, tvscan.DATE_COLUMN: _sec(day), **kw}


# ── 株 ──────────────────────────────────────────────────────────────
def test_今の列はそのままで右端に足す(net):
    net["answer"] = [("TSE:7203", _stock(FRI))]
    df = tvscan.fetch_tvscan(Job("tvscan", ["BULK"], {}))["TradingView"]
    assert list(df.columns) == OLD_HEADERS + ["始値", "高値", "安値", "相場日"]
    assert df.iloc[0][["終値", "始値", "高値", "安値", "相場日"]].tolist() == [100, 98, 103, 97, FRI]


def test_日付は取った日ではなく銘柄ごとの相場日(net):
    net["answer"] = [("TSE:1301", _stock(FRI)), ("TSE:7203", _stock(FRI)), ("TSE:9999", _stock(THU)),
                     ("TSE:8888", _stock(None))]
    tvscan.fetch_tvscan(Job("tvscan", ["BULK"], {}))
    assert {c: d for c, d, _ in net["tv"]} == {"1301": FRI, "7203": FRI, "9999": THU, "8888": FRI}
    assert net["raw"] == [("tvscan", "japan", FRI)]


def test_名証の行は東証の別の日の値を上書きしない(net):
    net["answer"] = [("NAG:7203", _stock(THU, close=3624)), ("TSE:7203", _stock(FRI, close=3540))]
    df = tvscan.fetch_tvscan(Job("tvscan", ["BULK"], {}))["TradingView"]
    assert len(df) == 2                                    # 表には前と同じく両方出す
    assert [(c, d, p["close"]) for c, d, p in net["tv"]] == [("7203", FRI, 3540)]


def test_列を自分で選んでいても相場日は右端で貯める中身には入れない(net):
    net["answer"] = [("TSE:7203", _stock(FRI))]
    df = tvscan.fetch_tvscan(Job("tvscan", ["BULK"], {"tvscan_columns": "close,RSI"}))["TradingView"]
    assert list(df.columns) == ["証券コード", "市場", "終値", "RSI", "相場日"]
    assert net["tv"] == [("7203", FRI, {"close": 100, "RSI": None})]


def test_相場日が1つも無い市場は取った日で貯める(net):
    net["answer"] = [("ECONOMICS:JPGDP", _stock(None))]
    df = tvscan.fetch_tvscan(Job("tvscan", ["BULK"], {}))["TradingView"]
    assert df.iloc[0]["相場日"] == ""
    assert net["tv"][0][1] >= FRI and net["raw"][0][2] == ""


# ── 為替 ────────────────────────────────────────────────────────────
def _fx(pair, day=MON, **kw):
    return {"name": pair, "description": pair, "close": 161.93, "open": 161.8, "high": 162.0, "low": 161.7,
            "close[1]": 161.9, "change": 0.02, "change_abs": 0.03, "bid": 161.92, "ask": 161.94, "volume": 1445,
            "update_time": 1798413389, tvscan.DATE_COLUMN: _sec(day), **kw}


def _fetch(net, answer, pairs):
    net["answer"] = answer
    job = Job("tvfx", ["BULK"], {"tvfx_pairs": pairs})
    return tvfx.fetch_tvfx(job)[tvfx.SHEET]


def test_ペアの書き方():
    assert tvfx.parse_pairs("ドル円, eur/jpy、GBP-JPY\nUSDJPY,円,USDJP") == (["USDJPY", "EURJPY", "GBPJPY"], ["円", "USDJP"])
    assert tvfx.parse_pairs("")[0] == ["USDJPY", "EURJPY", "GBPJPY", "AUDJPY", "EURUSD"]


def test_1回の通信で書いた順に1ペア1行(net):
    df = _fetch(net, [("OANDA:EURUSD", _fx("EURUSD")), ("OANDA:USDJPY", _fx("USDJPY"))], "USDJPY,EURUSD")
    assert [c[2] for c in net["calls"]] == [["USDJPY", "EURUSD"]]
    assert list(df.columns) == ["ペア", "日本語名", "現在値", "始値", "高値", "安値", "前日の終値", "前日比", "前日比(%)",
                                "買値", "売値", "出来高", "配信元", "更新時刻(日本時間)", "相場日", "取得時刻"]
    assert df["ペア"].tolist() == ["USDJPY", "EURUSD"] and df["日本語名"].tolist() == ["ドル円", "ユーロドル"]
    assert df.iloc[0][["前日の終値", "更新時刻(日本時間)", "相場日"]].tolist() == [161.9, "2026-12-28 08:16:29", MON]
    assert net["raw"] == [("tvfx", "為替", MON)] and net["tv"] == [] and net["results"] == []


@pytest.mark.parametrize("answer, want", [
    ([("AAA:USDJPY", _fx("USDJPY")), ("FX_IDC:USDJPY", _fx("USDJPY")), ("OANDA:USDJPY", _fx("USDJPY"))], "OANDA"),
    ([("OANDA:USDJPY", _fx("USDJPY", bid=None, ask=None)), ("ZZZ:USDJPY", _fx("USDJPY"))], "ZZZ"),
    ([("FX_IDC:USDJPY", _fx("USDJPY", volume=0)), ("ZZZ:USDJPY", _fx("USDJPY"))], "ZZZ"),       # 出来高0は配信なし
    ([("OANDA:USDJPY", _fx("USDJPY", day="2026-12-17")), ("ZZZ:USDJPY", _fx("USDJPY"))], "ZZZ"),  # 更新が止まっている
    ([("OANDA:USDJPY", _fx("USDJPY", day=FRI)), ("ZZZ:USDJPY", _fx("USDJPY", bid=None))], "OANDA"),  # 週末だけ動く配信元に引きずられない
    ([("OANDA:USDJPY", _fx("USDJPY", close=None)), ("ZZZ:USDJPY", _fx("USDJPY", volume=None))], "ZZZ"),
])
def test_配信元の選び方(net, answer, want):
    assert _fetch(net, answer, "USDJPY")["配信元"].tolist() == [want]


def test_見つからないペアと読めない語は失敗として残す(net):
    df = _fetch(net, [("OANDA:USDJPY", _fx("USDJPY"))], "USDJPY,ZZZZZZ,円")
    assert df["ペア"].tolist() == ["USDJPY"]
    assert [(r["sheet"], r["outcome"]) for r in net["results"]] == [("為替_円", "失敗"), ("為替_ZZZZZZ", "失敗")]


def test_アクセス制限は失敗として残し原本を作らない(net):
    df = _fetch(net, RuntimeError("HTTP 429（レート制限/拒否）→停止"), "USDJPY")
    assert "429" in df.iloc[0]["説明"]
    assert len(net["calls"]) == 1 and net["raw"] == []
    assert [r["sheet"] for r in net["results"]] == [tvfx.SHEET]


def test_初めはオフで決まった一括に入っていない():
    from core.listbatch import LIST_MODES
    from core.settings import DEFAULT_SETTINGS, MODES
    assert DEFAULT_SETTINGS["tvfx_enabled"] is False and MODES["tvfx"]["gate"] == "tvfx_enabled"
    assert "tvfx" not in json.dumps(LIST_MODES, ensure_ascii=False, default=str)

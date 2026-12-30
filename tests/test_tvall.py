"""TradingView 全ジャンル（tvall）と、内容を選ぶ画面（/tradingview）。通信はしない。応答の形は 2026-12-28 に本物で確かめた。"""
import csv
import io
import json
import os
import zipfile

import pytest

from core import exporter, manifest, tvall, tvfind, tvscan
from core.jobs import Job
from core.settings import DEFAULT_SETTINGS, LIST_MODES, MODES

MORE_JAPAN = tvall._more_japan
GENRES = {g["id"]: g for g in tvall.catalog()["genres"]}


class Net:
    """scanner の代わり。項目名から値を作って返す。bad の項目を頼まれたら本物と同じ 400。"""

    def __init__(self):
        self.symbols = {"japan": ["TSE:7203", "TSE:130A"], "america": ["NASDAQ:AAPL"], "coin": ["CRYPTOCAP:BTC"],
                        "economics2": ["ECONOMICS:JPGDP"], "options": ["OPRA:SPX1", "OPRA:SPX2"]}
        self.bad, self.asked, self.values, self.fail = set(), [], {}, []

    def __call__(self, market, query, timeout=40):
        self.asked.append((market, query))
        if self.fail:
            e = self.fail.pop(0)
            if e:
                raise e
        if self.bad & set(query["columns"]):
            raise tvscan.ScanHTTPError(400)
        syms = query.get("symbols", {}).get("tickers") or self.symbols[market]
        if market == "options":
            syms = syms[slice(*query["range"])]
        rows = [{"s": s, "d": [self.values.get(c, f"{s}|{c}") for c in query["columns"]]} for s in syms]
        return json.dumps({"totalCount": len(rows), "data": rows[::-1] if "tickers" in query.get("symbols", {}) else rows}).encode()   # 値の並びは当てにしない


@pytest.fixture
def net(monkeypatch, tmp_path):
    n = Net()
    monkeypatch.setattr(tvscan, "post_scan", n)
    monkeypatch.setattr(exporter, "OUT_DIR", str(tmp_path))
    monkeypatch.setattr(tvall, "_more_japan", lambda job, genre, have: [])
    n.records = []
    monkeypatch.setattr(manifest, "record", lambda *a, **k: n.records.append(("record", a, k)))
    monkeypatch.setattr(manifest, "failed", lambda *a, **k: n.records.append(("failed", a, k)))
    monkeypatch.setattr(manifest, "skipped", lambda *a, **k: n.records.append(("skipped", a, k)))
    return n


def _custom(scope="japan", **picked):
    return {"view": "custom", "slot": "2", "scope": scope, "custom": {"2": picked}}


def _run(sel):
    job = Job("tvall", ["BULK"], {"tvall_select": sel})
    return job, tvall.fetch_tvall(job)


def test_一覧は10ジャンルで重なりが無く名前がそろっている():
    names = tvall.catalog()["names"]
    assert len(GENRES) == 10 and set(names) == {k for g in GENRES.values() for k in g["fields"]}
    for g in GENRES.values():
        labels = [names[k][1] for k in g["fields"]]
        assert len(labels) == len(set(labels)) and not set(labels) & set(tvall.LEAD), g["label"]
        assert g["rows"]


def test_どのジャンルでも銘柄名と前日の四本値が選べる():
    """為替は銘柄名（description）が一覧に無く、表の「名前」がいつも空だった（2026-12-30 の確認で見つけた）。"""
    prev = {"open[1]", "high[1]", "low[1]", "close[1]"}
    for i, g in GENRES.items():
        assert {"name", "description"} <= set(g["fields"]), i
        assert i == "option" or prev <= set(g["fields"]), i     # オプションの前日の値は返ってこない
    assert not tvall.is_date("timezone")


def test_おすすめは5つで5つともちがう():
    plans = [tvall.resolve({"view": "preset", "preset": p}) for p in tvall.PRESETS]
    assert len(plans) == 5 and all(plans) and all(a != b for i, a in enumerate(plans) for b in plans[:i])
    cats = set(tvall.catalog()["cats"])
    assert all(set(c) <= cats for p in tvall.PRESETS.values() for c in p["genres"].values())
    assert len(plans[4]) == 10


def test_選び方ごとの中身():
    everything = {g: v["fields"] for g, v in GENRES.items()}
    assert tvall.resolve({"view": "all"}) == everything
    assert tvall.resolve({"view": "genre", "genres": ["coin", "stock", "なし"]}) == {g: everything[g] for g in ("stock", "coin")}
    assert tvall.resolve(_custom(stock=["RSI", "close", "無い項目"], coin="*")) == {
        "stock": [k for k in everything["stock"] if k in ("RSI", "close")], "coin": everything["coin"]}
    assert tvall.resolve({}) == tvall.resolve({"view": "preset", "preset": "p1"})


def test_切り換えてもカスタムとジャンルを覚えている():
    sel = tvall.clean({**_custom(stock=["close"]), "genres": ["bond"], "view": "preset", "preset": "p4"})
    assert sel["custom"]["2"] == {"stock": ["close"]} and sel["genres"] == ["bond"] and tvall.clean(sel) == sel


@pytest.mark.parametrize("sel", [[], "x", {"view": "なにか"}])
def test_形が違えば断る(sel):
    with pytest.raises(ValueError):
        tvall.clean(sel)


def test_列は日本語で値は記号で突き合わせる(net, monkeypatch):
    monkeypatch.setattr(tvall, "FIELDS", 2)                # 項目を分けて取っても1行につながる
    net.values["time_business_day"] = 1798156800
    _, out = _run(_custom(stock=["close", "RSI", "volume"]))
    df, names = out["TradingView_株価"], tvall.catalog()["names"]
    keys = [k for k in GENRES["stock"]["fields"] if k in ("close", "RSI", "volume")]
    assert list(df.columns) == tvall.LEAD + [names[k][1] for k in keys]
    assert list(df["シンボル"]) == ["TSE:7203", "TSE:130A"] and list(df["コード"]) == ["7203", "130A"]
    assert set(df["相場日"]) == {"2026-12-25"}
    for _, row in df.iterrows():
        assert [row[names[k][1]] for k in keys] == [f"{row['シンボル']}|{k}" for k in keys]
    assert list(out) == ["まとめ", "項目の説明", "TradingView_株価"] and all(v.attrs["no_tidy"] for v in out.values())


def test_国の切換えで入口が変わる(net):
    _run(_custom("japan_us", stock=["close"]))
    assert [m for m, _ in net.asked] == ["japan", "america", "japan", "america"]


def test_日本は一覧に出てこない銘柄も名指しで取る(net, monkeypatch):
    """主な上場先が海外の株・優先株・その日に取引の無い PRO Market が抜けていた（2026-12-30 に東証の一覧と比べて見つけた）。"""
    monkeypatch.setattr(tvall, "_more_japan", MORE_JAPAN)
    monkeypatch.setattr(tvall.store, "all_stock_codes", lambda: ["7203", "131A", "1557"])
    asked = []

    def post(job, market, query):
        asked.append((market, query))
        named = query.get("symbols", {}).get("tickers")
        rows = {"TSE:131A": "stock", "TSE:1557": "fund"} if named else {"NAG:7203": "stock", "TSE:25935": "stock"}
        return {"data": [{"s": s, "d": [t]} for s, t in rows.items()]}
    monkeypatch.setattr(tvall, "_post", post)
    job = Job("tvall", ["BULK"], {})
    assert tvall._more_japan(job, "stock", ["TSE:7203", "NASDAQ:131A"]) == ["TSE:25935", "TSE:131A"]
    assert asked[1] == ("japan", {"symbols": {"tickers": ["TSE:131A", "TSE:1557"]}, "range": [0, tvall.ROWS], "columns": ["type"]})


def test_一覧に出てこない銘柄は日本を選んだときだけ足す(net, monkeypatch):
    monkeypatch.setattr(tvall, "_more_japan", lambda job, genre, have: ["TSE:25935"])
    got = {s: list(_run(_custom(s, stock=["close"]))[1]["TradingView_株価"]["シンボル"]) for s in ("japan", "us")}
    assert got == {"japan": ["TSE:7203", "TSE:130A", "TSE:25935"], "us": ["NASDAQ:AAPL"]}


def test_今は無い項目だけ空にして残りは取る(net):
    net.bad = {"RSI"}
    _, out = _run(_custom(stock=["close", "RSI"]))
    df, name = out["TradingView_株価"], tvall.catalog()["names"]["RSI"][1]
    assert df[name].isna().all() and df[tvall.catalog()["names"]["close"][1]].notna().all()
    assert name in out["まとめ"]["備考"][0] and out["まとめ"]["結果"][0] == "取れた"


def test_何を頼んでも400なら分け続けない(net):
    net.bad = set(GENRES["stock"]["fields"]) - {"name"}
    _, out = _run(_custom(stock="*"))
    assert list(out["TradingView"].columns) == ["エラー"] and len(net.asked) < 40


def test_アクセス制限でそこから先は1つも取りに行かない(net):
    net.fail = [None, None, None, RuntimeError("アクセス制限（HTTP 429）を検知したため停止しました")]
    _, out = _run(_custom(stock=["close"], coin=["close"], econ=["close"]))
    assert len(net.asked) == 4                             # 一覧3つと、株価の1回目まで
    assert "429" in out["TradingView"]["エラー"][0]
    assert [r[0] for r in net.records] == ["failed"]


def test_つながらないときは1回だけ取り直す(net):
    net.fail = [OSError("切れた")]
    _, out = _run(_custom(coin=["close"]))
    assert len(out["TradingView_コイン"]) == 1 and len(net.asked) == 3


def test_大きいときはCSVのzipを自分で書く(net, monkeypatch, tmp_path):
    monkeypatch.setattr(tvall, "XLSX_CELLS", 5)
    job, out = _run(_custom(stock=["close"], option=["bid"]))
    assert list(out) == ["まとめ", "項目の説明"] and os.path.dirname(job.file) == str(tmp_path) and job.rows == 4
    assert [r[0] for r in net.records] == ["record"] and os.listdir(tmp_path) == [os.path.basename(job.file)]
    with zipfile.ZipFile(job.file) as z:
        assert z.namelist() == ["TradingView_株価.csv", "TradingView_オプション.csv", "まとめ.csv", "項目の説明.csv"]
        rows = list(csv.reader(io.StringIO(z.read("TradingView_株価.csv").decode("utf-8-sig"))))
    assert rows[0][:5] == tvall.LEAD and [r[0] for r in rows[1:]] == ["TSE:7203", "TSE:130A"]


def test_オプションは位置で取りもとの銘柄を必ず付ける(net, monkeypatch):
    monkeypatch.setattr(tvall, "ROWS", 1)
    _, out = _run({**_custom(option=["bid"]), "options": "nasdaq:ndx、だめ"})
    assert list(out["TradingView_オプション"]["シンボル"]) == ["OPRA:SPX1", "OPRA:SPX2"]
    assert all(q["index_filters"] == [{"name": "underlying_symbol", "values": ["NASDAQ:NDX"]}] for _, q in net.asked)


@pytest.mark.parametrize("value, want", [
    (20261225, "2026-12-25"), (1766620800, "2025-12-25"), (1766653200, "2025-12-25 18:00"), (3, 3), (None, None), ("x", "x")])
def test_日付の見せ方(value, want):
    assert tvall._date_text(value) == want


def test_日付ではない項目を日付に直さない():
    assert not any(map(tvall.is_date, ("all_time_high", "close", "sentiment", "update_mode")))
    assert tvall.is_date("earnings_release_next_date") and tvall.is_date("dividend_ex_date_upcoming")


def test_何も選ばなければ取りに行かない(net):
    _, out = _run(_custom())
    assert list(out["TradingView"].columns) == ["エラー"] and net.asked == []


def test_初めはオフで決まった一括に入っていない():
    assert DEFAULT_SETTINGS["tvall_enabled"] is False and MODES["tvall"]["gate"] == "tvall_enabled"
    assert "tvall" not in json.dumps(LIST_MODES, ensure_ascii=False, default=str)


def test_画面と保存(monkeypatch):
    import app
    saved = {}
    monkeypatch.setattr(app, "save_settings", lambda patch: saved.update(patch) or saved)
    c = app.app.test_client()
    html = c.get("/tradingview").get_data(as_text=True)
    assert all(t in html for t in ("一括オン", "一括オフ", "おすすめ", "ジャンル", "カスタム", "全ての内容で抽出する"))
    r = c.post("/api/tradingview", json={"selected": _custom(stock=["close"])})
    assert r.status_code == 200 and saved["tvall_select"]["custom"]["2"] == {"stock": ["close"]}
    for bad in ({}, {"selected": 1}, {"selected": {"view": "x"}}):
        assert c.post("/api/tradingview", json=bad).status_code == 400


# ── 書いた銘柄だけ取る ───────────────────────────────────────────────
ROWS = [("OANDA:USDJPY", "USDJPY", ["USD/JPY", None], None), ("TSE:7203", "7203", ["Toyota Motor Corp.", "トヨタ自動車"], None),
        ("TSE:3116", "3116", ["Toyota Boshoku", "トヨタ紡織"], None), ("CRYPTO:BTCUSD", "BTCUSD", ["Bitcoin", None], "XTVCBTC"),
        ("BITFLYER:BTCJPY", "BTCJPY", ["Bitcoin / Yen", None], "XTVCBTC"), ("X:BTCUSDT", "BTCUSDT", ["Big Coin", None], "XTVCBIG")]


@pytest.mark.parametrize("genre, word, want", [
    ("forex", "ドル円", ["OANDA:USDJPY"]), ("forex", "usd/jpy", ["OANDA:USDJPY"]), ("forex", "ｏａｎｄａ：ＵＳＤＪＰＹ", ["OANDA:USDJPY"]),
    ("stock", "7203", ["TSE:7203"]), ("stock", "トヨタ", ["TSE:7203", "TSE:3116"]), ("stock", "トヨタ自動車", ["TSE:7203"]),
    ("crypto", "ビットコイン", ["CRYPTO:BTCUSD", "BITFLYER:BTCJPY"]), ("crypto", "btcjpy", ["BITFLYER:BTCJPY"]),
    ("stock", "ビットコイン", []), ("stock", "7", [])])
def test_言葉から銘柄を選ぶ(genre, word, want):
    assert tvfind.match(genre, [word], ROWS) == (want, {word} if want else set())


def test_書いた銘柄だけ取り無い言葉は知らせる(net):
    net.values = {"name": None, "description": None, "local_description": None, "base_currency_id": None}
    out = _run({**_custom(stock=["close"]), "symbols": "TSE:130A、だめ"})[1]
    assert list(out["TradingView_株価"]["シンボル"]) == ["TSE:130A"]
    assert list(out["まとめ"]["ジャンル"]) == ["株価", "銘柄「だめ」"] and out["まとめ"]["結果"][1] == "見つからない"
    assert net.asked[-1][1]["symbols"]["tickers"] == ["TSE:130A"]        # 値は書いた銘柄だけ頼む


def test_書いた銘柄が1つも無ければ全部を取らずに知らせる(net):
    out = _run({**_custom(stock=["close"], option=["bid"]), "symbols": "だめ"})[1]
    assert "だめ" in out["TradingView"]["エラー"][0] and len(net.asked) == 1


def test_書いた銘柄は整えて覚え空なら全部():
    assert tvall.clean({"symbols": " ドル円, ビットコイン\nドル円 "})["symbols"] == "ドル円、ビットコイン"
    assert tvall.clean({})["symbols"] == ""

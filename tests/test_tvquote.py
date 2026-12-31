"""一括「ストップ予想 大引け後」の当日の4本値を TradingView で先に取る（core/tvquote.py）。通信はしない。

応答の形は 2026-12-31 に本物で確かめた。
"""
import json
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from core import bulk, chunk, jpxquote, manifest, store, tvquote, tvscan

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "jpx_quote_1301.json").read_text(encoding="utf-8"))
DAY = "2026-12-09"                       # 水曜（週の最後の営業日ではない）
CODES = [str(c) for c in range(1301, 1301 + 1200)]
NIGHT = datetime(2026, 12, 9, 17, 30)


def _sec(day):
    return int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp())


def _item(code, day=DAY, **kw):
    r = dict(name=code, type="stock", exchange="TSE", open=101, high=106, low=99.5, close=104, change_abs=4,
             change=4.0, volume=1000, market_cap_basic=5e9)
    r.update(kw)
    r[tvscan.DATE_COLUMN] = _sec(day)
    return {"s": f"TSE:{code}", "d": [r[c] for c in tvquote.COLUMNS]}


@pytest.fixture
def net(monkeypatch, tmp_path):
    """tv=TradingView の応答、close=JPX が返す現在値、asked=JPX に聞いたコード。"""
    n = SimpleNamespace(tv=[_item(c) for c in CODES], close="104", asked=[], logs=[], refuse=None, jpx_refuse=False, saved={})
    monkeypatch.setattr(chunk, "RESUME_DIR", str(tmp_path / "resume"))
    monkeypatch.setattr(tvquote, "_names", lambda: {c: (f"会社{c}", "プライム", "化学") for c in CODES})
    monkeypatch.setattr(tvquote, "_save_raw", lambda src, sheet, ext, raw, rows, **k: n.saved.update({f"{src}_{sheet}{ext}": raw}))
    monkeypatch.setattr(bulk, "_save_raw", lambda *a, **k: "")
    monkeypatch.setattr("time.sleep", lambda s: None)
    monkeypatch.setattr(manifest, "coverage", lambda src, **k: setattr(n, "coverage", k))

    def post(market, query, timeout=40):
        if n.refuse:
            raise RuntimeError(n.refuse)
        return json.dumps({"data": n.tv}).encode()

    def one(code, opts=None, counter=None):
        n.asked.append(code)
        if n.jpx_refuse:
            raise RuntimeError("HTTP 403")
        rec = dict(next(iter(FIXTURE["section1"]["data"].values())))
        rec.update(A_HISTDAYL="", ZXD=DAY.replace("-", "/"), DPP=n.close, DOP="101", DHP="106", DLP="99.5", PRP="100")
        return rec, b"{}"
    monkeypatch.setattr(tvscan, "post_scan", post)
    monkeypatch.setattr(jpxquote, "_fetch_one", one)
    monkeypatch.setattr(jpxquote, "_check_notice", lambda *a: "")
    return n


def _run(net, codes=CODES, now=NIGHT, monkeypatch=None, **opts):
    import threading
    real = tvquote.fetch
    job = SimpleNamespace(tickers=list(codes), stop_flag=threading.Event(), total=0, done=0, rows=0, current="",
                          log=lambda lv, msg: net.logs.append(msg), mode="jpxquote",
                          opts={"want_day": DAY, "jpxquote_tv_batch": True, "sleep_min": 0, "resume_enabled": False, **opts})
    tvquote.fetch = lambda *a, **k: real(*a, now=now)
    try:
        return jpxquote.fetch_jpxquote(job)["JPX株価_現在値"]
    finally:
        tvquote.fetch = real


def test_only_what_tradingview_lacks_is_asked_to_jpx(net):
    net.tv[5] = _item(CODES[5], day="2026-12-08")          # この日は商いが無い
    net.tv[6] = _item(CODES[6], change_abs=None)           # 前日比が無い（新規上場の初日）
    df = _run(net)
    assert len(df) == len(CODES) and df["証券コード"].is_unique
    assert {CODES[5], CODES[6]} < set(net.asked) and len(set(net.asked)) == 2 + tvquote.SAMPLES
    r = df[df["証券コード"] == CODES[1]].iloc[0]
    assert (r["現在値"], r["始値"], r["高値"], r["安値"], r["前日終値"], r["前日比"]) == ("104", "101", "106", "99.5", "100", "4")
    assert (r["日付"], r["売買高"], r["売買代金"], r["取得元"]) == ("2026/12/09", "1000", "103167", "TradingView")
    assert (r["市場区分"], r["業種"]) == ("プライム", "化学")
    assert net.coverage["got"] == len(CODES) and net.coverage["left"] == 0
    assert set(df[df["取得元"] == "JPX"]["証券コード"]) == set(net.asked)
    assert set(net.saved) == {"tvquote_日本株_20261209.json", "tvquote_日本株_20261209.csv"}      # 仲良し君が名前で読む
    head, *body = net.saved["tvquote_日本株_20261209.csv"].decode("utf-8-sig").splitlines()
    assert head.startswith("証券コード,銘柄名,市場区分,業種,日付,現在値,") and len(body) == len(CODES) - len(set(net.asked))


def test_column_order_is_kept(net):
    want = ["証券コード"] + [n for n, _k in jpxquote._QUOTE_FIELDS]
    assert list(_run(net).columns) == want + ["取得元"]
    assert list(_run(net, jpxquote_tv_first=False).columns) == want


@pytest.mark.parametrize("why", ["off", "single", "few", "refused", "too_early", "old_day", "partial", "differs", "friday"])
def test_falls_back_to_jpx_for_all(net, why):
    kw = {}
    codes = CODES
    if why == "off":
        kw["jpxquote_tv_first"] = False
    elif why == "single":
        kw["jpxquote_tv_batch"] = False                    # 単体のモード・ほかの一括は今までどおり
    elif why == "few":
        codes = CODES[:50]
    elif why == "refused":
        net.refuse = "HTTP 403（レート制限/拒否）→停止"
    elif why == "too_early":
        kw["now"] = NIGHT.replace(hour=15, minute=40)
    elif why == "old_day":
        net.tv = [_item(c, day="2026-12-08") for c in CODES]
    elif why == "partial":
        net.tv = net.tv[:300]
    elif why == "differs":
        net.close = "105"
    elif why == "friday":
        kw["want_day"] = "2026-12-11"
    df = _run(net, codes, **kw)
    assert set(net.asked) == set(codes) and len(df) == len(codes) and "取得元" not in df


def test_uses_tradingview_even_if_jpx_refuses(net):
    net.jpx_refuse = True
    df = _run(net)
    assert len(df) == len(CODES) - tvquote.SAMPLES and len(net.asked) <= 2 and net.coverage["left"] > 0


def test_day_after_the_close_is_fine_the_next_morning(net):
    """0時をまたいだ取得は、前の営業日の値がそのまま使える。"""
    _run(net, now=datetime(2026, 12, 10, 1, 0))
    assert len(set(net.asked)) == tvquote.SAMPLES


def test_full_day_is_weekly(net):
    assert tvquote.full_due(date(2026, 12, 11)) and tvquote.full_due(date(2026, 12, 30))   # 金曜・大納会
    assert not tvquote.full_due(date(2026, 12, 9))
    tvquote.note_full("2026-12-01")
    assert tvquote.full_due(date(2026, 12, 9)) and not tvquote.full_due(date(2026, 12, 8))  # 金曜を逃した週


def test_rows_skips_what_cannot_be_trusted():
    names = {"1301": ("極洋", "プライム", "水産・農林業")}
    good = tvquote.rows([_item("1301")], DAY, names)
    assert list(good) == ["1301"]
    for bad in (dict(exchange="NAG"), dict(type="fund"), dict(volume=0), dict(high=100), dict(close=None)):
        assert not tvquote.rows([_item("1301", **bad)], DAY, names), bad
    assert not tvquote.rows([_item("9999")], DAY, names)

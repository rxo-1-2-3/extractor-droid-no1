"""JPXクオート詳細（jquote_detail）：値が「-」になる件（KI-03）。

詳細ページは見出しだけの器で、値はページが公式JSONから入れている。
同じJSON（tests/fixtures/jpx_quote_1301.json・実物を保存したもの）から値を作れるかを見る。
"""
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from core import bulk, jquote, store

FIXTURE = (Path(__file__).parent / "fixtures" / "jpx_quote_1301.json").read_bytes()


def _job(tickers):
    logs = []
    return SimpleNamespace(tickers=list(tickers), opts={"sleep_min": 0.0, "reuse_raw": False},
                           stop_flag=threading.Event(), log=lambda lv, m: logs.append((lv, m)),
                           logs=logs, total=0, done=0, rows=0, current="")


def _run(body=FIXTURE, html=None, error=None):
    calls, saved_prices = [], []

    def fake_fetch(url, timeout=30, max_hops=4, headers=None):
        calls.append(url)
        if error:
            raise error
        return body

    def fake_html(code, disptype=None, timeout=30):
        calls.append(f"html:{code}:{disptype}")
        return html or "<html><table><tr><th>現在値</th></tr><tr><td>-</td></tr></table></html>"

    with patch.object(bulk, "fetch_public_url", fake_fetch), \
         patch.object(bulk, "_save_raw", lambda *a, **k: ""), \
         patch.object(jquote, "_detail_html", fake_html), \
         patch.object(store, "upsert_prices", lambda code, rows, source="": saved_prices.append(rows) or len(rows)), \
         patch("core.cache.load", lambda *a, **k: None), \
         patch("time.sleep", lambda s: None):
        job = _job(["1301"])
        out = jquote.fetch_jquote_detail(job)
    return out, calls, saved_prices, job


def test_公式JSONから値が入る():
    out, calls, prices, _ = _run()
    assert set(out) >= {"1301_現在値", "1301_時系列"}
    now = out["1301_現在値"].iloc[0]
    assert now["証券コード"] == "1301"
    assert now["現在値"] not in ("", "-")
    hist = out["1301_時系列"]
    assert list(hist.columns[:6]) == ["日付", "始値", "高値", "安値", "終値", "売買高"]
    assert len(hist) > 0 and (hist["終値"] != "-").all()
    assert prices and prices[0][0]["close"] is not None
    # 詳細ページのHTMLは取りに行かない（JSON 1回で足りる）
    assert [c for c in calls if c.startswith("html:")] == []
    assert len(calls) == 1


def test_JSONに該当が無ければ前のやり方で取る():
    out, calls, _, job = _run(body=b'{"status":0,"section1":{"hitcount":0,"data":{}}}')
    assert "html:1301:historical" in calls and "html:1301:None" in calls


def test_アクセス制限なら止めて回り道しない():
    out, calls, _, job = _run(error=RuntimeError("HTTP 403"))
    assert [c for c in calls if c.startswith("html:")] == []
    assert any(lv == "error" for lv, _ in job.logs)

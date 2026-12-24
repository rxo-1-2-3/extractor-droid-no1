# -*- coding: utf-8 -*-
"""原本の再利用でいちばん新しい版を読む・同じ中身の版を増やさない・原本を読んだだけの銘柄では待たない
（2026-12-24。KI-34・KI-35）。

「ストップ高ストップ安予想 一覧」の一括（#165）は、場中に JPX株価情報を取り直す（reuse_raw=False）。
取り直して中身が変わると、原本は時刻つきの版として並ぶ。直す前は
  ・原本の再利用（cache.find）が、その日の最初の版（朝の値）を返していた
  ・読み直した版を保存し直すと、同じ中身の版がもう1つ増えた（_save_raw は素の名前としか比べない）
  ・JPX株価情報・JPX クオート詳細は、原本を読んだだけ（通信なし）の銘柄でも1銘柄ごとに待っていた
"""

import os
import re
import threading
import time
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from core import bulk, cache, jobs, jpxquote, jquote, runner, store

FIXTURE = (Path(__file__).parent / "fixtures" / "jpx_quote_1301.json").read_text(encoding="utf-8")


def _quote(code):
    """本物の応答JSON（1301）の銘柄コードを置きかえたもの。"""
    return FIXTURE.replace("1301", code)



# ── A 単体：原本の再利用（cache.find）と保存（_save_raw）──────────────────────
@pytest.fixture()
def today_raw(tmp_path, monkeypatch):
    raw = tmp_path / "raw"
    d = raw / date.today().isoformat()
    d.mkdir(parents=True)
    monkeypatch.setattr(cache, "RAW_DIR", str(raw))
    monkeypatch.setattr(bulk, "RAW_DIR", str(raw))
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "db.sqlite"))
    store.init_db()
    return d


def _put(path, body, age):
    path.write_bytes(body)
    t = time.time() - age
    os.utime(path, (t, t))
    return path


class TestCacheNewest:
    def test_あとで取り直した版を読む(self, today_raw):
        _put(today_raw / "JPX株価_7203.json", b"morning", 3600)
        new = _put(today_raw / "JPX株価_7203__154512_abcdef12.json", b"close", 10)
        assert cache.find("JPX株価", "7203", ".json", opts={}) == str(new)
        assert cache.load("JPX株価", "7203", ".json", opts={}) == b"close"

    def test_素の名前がいちばん新しければそれ(self, today_raw):
        _put(today_raw / "JPX株価_7203__090000_abcdef12.json", b"old", 3600)
        plain = _put(today_raw / "JPX株価_7203.json", b"new", 10)
        assert cache.find("JPX株価", "7203", ".json", opts={}) == str(plain)

    def test_同じ時刻なら素の名前(self, today_raw):
        plain = _put(today_raw / "JPX株価_7203.json", b"a", 100)
        ver = _put(today_raw / "JPX株価_7203__090000_abcdef12.json", b"b", 100)
        st = os.stat(plain)
        os.utime(ver, ns=(st.st_atime_ns, st.st_mtime_ns))       # 更新時刻をそろえる
        assert cache.find("JPX株価", "7203", ".json", opts={}) == str(plain)

    def test_空のファイルと別の銘柄は読まない(self, today_raw):
        plain = _put(today_raw / "JPX株価_7203.json", b"a", 100)
        _put(today_raw / "JPX株価_7203__090000_abcdef12.json", b"", 1)
        _put(today_raw / "JPX株価_72030.json", b"other", 1)
        assert cache.find("JPX株価", "7203", ".json", opts={}) == str(plain)

    def test_再利用を切れば読まない(self, today_raw):
        _put(today_raw / "JPX株価_7203.json", b"a", 100)
        assert cache.find("JPX株価", "7203", ".json", opts={"reuse_raw": False}) is None


@pytest.fixture()
def ticking(monkeypatch):
    """保存の時刻（版の名前の HHMMSS）を1回ごとに進める。同じ秒に保存すると同じ名前になり、
    違いが見えなくなるため。"""
    n = iter(range(100000, 999999))
    real = time.strftime
    monkeypatch.setattr(bulk.time, "strftime",
                        lambda fmt, *a: str(next(n)) if fmt == "%H%M%S" else real(fmt, *a))


class TestSaveRawSameVersion:
    def test_同じ中身の版があれば増やさない(self, today_raw, ticking):
        p1 = bulk._save_raw("JPX株価", "7203", ".json", b"morning", 1)
        p2 = bulk._save_raw("JPX株価", "7203", ".json", b"close", 1)
        assert p1 != p2 and "__" in os.path.basename(p2)
        p3 = bulk._save_raw("JPX株価", "7203", ".json", b"close", 1)   # 読み直して保存し直す
        assert p3 == p2
        assert len(list(today_raw.iterdir())) == 2

    def test_使った版をいちばん新しい扱いにする(self, today_raw, ticking):
        bulk._save_raw("JPX株価", "7203", ".json", b"A", 1)
        os.utime(today_raw / "JPX株価_7203.json", (time.time() - 3600,) * 2)
        p2 = bulk._save_raw("JPX株価", "7203", ".json", b"B", 1)
        os.utime(p2, (time.time() - 60,) * 2)
        again = bulk._save_raw("JPX株価", "7203", ".json", b"A", 1)   # 中身が朝と同じに戻った
        assert again == str(today_raw / "JPX株価_7203.json")
        assert cache.load("JPX株価", "7203", ".json", opts={}) == b"A"

    def test_中身が違えば版を分けて両方残す(self, today_raw, ticking):
        for body in (b"1", b"2", b"3"):
            bulk._save_raw("JPX株価", "7203", ".json", body, 1)
        assert sorted(p.read_bytes() for p in today_raw.iterdir()) == [b"1", b"2", b"3"]


# ── A/E：原本を読んだだけの銘柄では待たない ───────────────────────────────
def _job(tickers, **opts):
    logs = []
    return SimpleNamespace(tickers=list(tickers), opts={"sleep_min": 0.0, **opts},
                           stop_flag=threading.Event(), log=lambda lv, m: logs.append((lv, m)),
                           logs=logs, total=0, done=0, rows=0, current="", mode="jpxquote")


def _sleeps_jpxquote(tickers, cached, **opts):
    sleeps, calls = [], []

    def fake(url, timeout=30, max_hops=4, headers=None):
        calls.append(url)
        if "alertmessage.aspx" in url:
            return b'{"status":0,"message":""}'
        code = re.search(r"qcode=(\w+)", url).group(1)
        return _quote(code).encode("utf-8")

    with patch.object(bulk, "fetch_public_url", fake), \
         patch.object(bulk, "_save_raw", lambda *a, **k: ""), \
         patch.object(jpxquote, "_check_notice", lambda job, code: ""), \
         patch("time.sleep", lambda s: sleeps.append(s)):
        job = _job(tickers, **opts)
        jpxquote.fetch_jpxquote(job)
    return len(sleeps), [c for c in calls if "qjsonp" in c], job


def _sleeps_detail(tickers, **opts):
    sleeps, calls = [], []

    def fake(url, timeout=30, max_hops=4, headers=None):
        calls.append(url)
        code = re.search(r"qcode=(\w+)", url).group(1)
        return _quote(code).encode("utf-8")

    with patch.object(bulk, "fetch_public_url", fake), \
         patch.object(bulk, "_save_raw", lambda *a, **k: ""), \
         patch.object(store, "upsert_prices", lambda code, rows, source="": len(rows)), \
         patch("time.sleep", lambda s: sleeps.append(s)):
        job = _job(tickers, **opts)
        out = jquote.fetch_jquote_detail(job)
    return len(sleeps), calls, job, out


class TestNoIdleWait:
    def test_JPX株価情報_原本だけの銘柄では待たない(self, today_raw):
        for c in ("1332", "1333"):
            (today_raw / f"JPX株価_{c}.json").write_text(_quote(c), encoding="utf-8")
        n, calls, job = _sleeps_jpxquote(["1301", "1332", "1333"], cached=True)
        assert len(calls) == 1                     # 1301 だけ通信
        # お知らせの確認のあとの1回 ＋ 1301 のあとの1回（以前は 1＋2＝3回）
        assert n == 2
        assert any("通信しませんでした" in m for _, m in job.logs)

    def test_JPX株価情報_通信した銘柄のあとは必ず待つ(self, today_raw):
        n, calls, _ = _sleeps_jpxquote(["1301", "1332", "1333"], cached=False)
        assert len(calls) == 3 and n == 1 + 2      # 最後の銘柄のあとは待たない（従来どおり）

    def test_JPX株価情報_再利用を切れば全部通信して待つ(self, today_raw):
        for c in ("1301", "1332", "1333"):
            (today_raw / f"JPX株価_{c}.json").write_text(_quote(c), encoding="utf-8")
        n, calls, _ = _sleeps_jpxquote(["1301", "1332", "1333"], cached=False, reuse_raw=False)
        assert len(calls) == 3 and n == 1 + 2

    def test_クオート詳細_原本だけの銘柄では待たず通信もしない(self, today_raw):
        for c in ("1301", "1332", "1333"):
            (today_raw / f"JPX株価_{c}.json").write_text(_quote(c), encoding="utf-8")
        n, calls, job, out = _sleeps_detail(["1301", "1332", "1333"])
        assert calls == [] and n == 0
        assert {"1301_現在値", "1332_現在値", "1333_現在値"} <= set(out)
        assert any("原本の再利用で 3件は通信しませんでした" in m for _, m in job.logs)

    def test_クオート詳細_通信した銘柄のあとは待つ(self, today_raw):
        (today_raw / "JPX株価_1332.json").write_text(_quote("1332"), encoding="utf-8")
        n, calls, _, _ = _sleeps_detail(["1301", "1332", "1333"])
        assert len(calls) == 2 and n == 1          # 1301 のあと1回（1332 は原本、1333 は最後）

    def test_クオート詳細_原本が無ければ従来どおり待つ(self, today_raw):
        n, calls, _, _ = _sleeps_detail(["1301", "1332", "1333"])
        assert len(calls) == 3 and n == 2


# ── C 総合：取り直したあとで読む ──────────────────────────────────────────
def test_取り直したあとのクオート詳細はその値を読む(today_raw, monkeypatch):
    """朝の原本があっても、あとで取り直した値をクオート詳細が読む。クオート詳細は通信しない。"""
    morning = _quote("1301").replace('"A_CALC027": "-"', '"A_CALC027": "9"', 1).encode("utf-8")  # 朝の値（わざと違える）
    assert morning != _quote("1301").encode("utf-8")
    _put(today_raw / "JPX株価_1301.json", morning, 3600)
    calls, prices = [], []

    def fake(url, timeout=30, max_hops=4, headers=None):
        calls.append(url)
        if "alertmessage.aspx" in url:
            return b'{"status":0,"message":""}'
        return _quote("1301").encode("utf-8")

    with patch.object(bulk, "fetch_public_url", fake), \
         patch.object(jpxquote, "_check_notice", lambda job, code: ""), \
         patch.object(store, "upsert_prices", lambda code, rows, source="": prices.append(source) or len(rows)), \
         patch("time.sleep", lambda s: None):
        q = _job(["1301"], reuse_raw=False)                    # 一覧の場中のボタンと同じ（取り直す）
        jpxquote.fetch_jpxquote(q)
        n_after_quote = len([c for c in calls if "qjsonp" in c])
        d = _job(["1301"])
        out = jquote.fetch_jquote_detail(d)
    assert n_after_quote == 1                                  # 取り直した
    assert len([c for c in calls if "qjsonp" in c]) == 1      # クオート詳細は通信していない
    want = cache.load("JPX株価", "1301", ".json", opts={})
    assert want == _quote("1301").encode("utf-8")              # いちばん新しい版＝取り直した値
    cur = out["1301_現在値"].iloc[0].to_dict()
    assert cur.get("現在値") is not None
    assert prices == ["J"]                                     # DBへはクオート詳細が入れる
    assert len(list(today_raw.glob("JPX株価_1301*.json"))) == 2   # 朝の原本も残っている


def test_一覧の大引けのあとに動かすJPX株価情報はその値を読む(tmp_path, monkeypatch):
    """run_job（画面・cli.py と同じ入口）で、一覧 大引け（batch_list_close）を JPX株価情報だけに絞って
    朝の原本がある日に動かし、そのあと普通の JPX株価情報（原本を再利用する設定）を動かす。
    あとの JPX株価情報は、大引けで取り直した値を通信せずに読む。取得記録には「再利用」と残る。"""
    import json

    import core.settings as settings_mod
    from core import exporter
    from core.settings import MODES
    out = tmp_path / "output"
    raw = out / "raw"
    day = raw / date.today().isoformat()
    day.mkdir(parents=True)
    monkeypatch.setattr(settings_mod, "OUT_DIR", str(out))
    monkeypatch.setattr(bulk, "RAW_DIR", str(raw))
    monkeypatch.setattr(cache, "RAW_DIR", str(raw))
    monkeypatch.setattr(exporter, "OUT_DIR", str(out))
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "db.sqlite"))
    store.init_db()
    assert MODES["batch_list_close"]["batch_opts"]["jpxquote"]["reuse_raw"] is False
    morning = _quote("1301").replace('"A_CALC027": "-"', '"A_CALC027": "9"', 1).encode("utf-8")
    _put(day / "JPX株価_1301.json", morning, 3600)
    calls = []

    def fake(url, timeout=30, max_hops=4, headers=None):
        calls.append(url)
        if "alertmessage.aspx" in url:
            return b'{"status":0,"message":""}'
        return _quote("1301").encode("utf-8")

    with patch.object(bulk, "fetch_public_url", fake), patch("time.sleep", lambda s: None):
        job = jobs.create("batch_list_close", ["1301"],
                          {"batch_include": ["jpxquote"], "export_format": "xlsx"})
        runner.run_job(job)
        assert job.state == "done", [e["msg"] for e in job.logs][-5:]
        n1 = len([c for c in calls if "qjsonp" in c])
        later = jobs.create("jpxquote", ["1301"], {"export_format": "xlsx", "reuse_raw": True})
        runner.run_job(later)
    assert later.state == "done", [e["msg"] for e in later.logs][-5:]
    assert n1 == 1                                                   # 大引けで取り直した
    assert len([c for c in calls if "qjsonp" in c]) == 1            # あとの JPX株価情報は通信しない
    assert cache.load("JPX株価", "1301", ".json", opts={}) == _quote("1301").encode("utf-8")
    assert len(list(day.glob("JPX株価_1301*.json"))) == 2           # 朝の原本も残る・版は増えない
    recs = sorted((out / "manifest").glob("*_jpxquote.json"))
    assert recs, "取得記録が出ていない"
    rec = json.loads(recs[-1].read_text(encoding="utf-8"))
    assert rec["schema"] == "extractor-manifest/1"
    assert any("通信しませんでした" in e["msg"] for e in later.logs)

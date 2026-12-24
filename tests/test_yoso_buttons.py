# -*- coding: utf-8 -*-
"""「ストップ高ストップ安予想 一覧」のボタン（2026-12-24）と、そのために直したところ。

利用者の一覧（15モード・147枚）を取る一括ボタンを7つ足した。
  一括・翌朝・前場の始まり・前場の終わり・後場・大引け後・夕方
あわせて直したもの：
  ・原本の再利用（cache.find）が、その日の最初の版を読んでいた → いちばん新しい版を読む
  ・同じ中身の版を何度も保存し直していた（_save_raw） → 同じ中身の版があればそれを使う
  ・株探ランキングが項目の指定で絞れなかった → 一括の batch_items でPTSの8種だけにできる
  ・JPX株価情報・JPX クオート詳細が、原本を読んだだけ（通信なし）の銘柄でも待っていた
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
from core.settings import MODES

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = (Path(__file__).parent / "fixtures" / "jpx_quote_1301.json").read_text(encoding="utf-8")

YOSO = ["batch_yoso_all", "batch_yoso_morning", "batch_yoso_open", "batch_yoso_am_end",
        "batch_yoso_pm", "batch_yoso_close", "batch_yoso_evening"]
# 利用者の「ストップ高ストップ安予想 一覧」のシートを作るモード（2026-12-24 に一覧と突き合わせた）
LIST15 = ["taisyaku", "pts", "odx", "jax", "jpts", "kabutan_night", "tvscan", "jpxnews",
          "karauri", "tdnet", "jpxquote", "jquote_detail", "jpxdetail", "merge_pts", "merge"]
PTS8 = ["PTS夜_値上がり率", "PTS夜_値下がり率", "PTS夜_出来高", "PTS夜_売買代金",
        "PTS昼_値上がり率", "PTS昼_値下がり率", "PTS昼_出来高", "PTS昼_売買代金"]
TICKER_MODES = {"jpxquote", "jquote_detail", "jpxdetail"}
DAYTIME = ["batch_yoso_open", "batch_yoso_am_end", "batch_yoso_pm", "batch_yoso_close"]


def _quote(code):
    """本物の応答JSON（1301）の銘柄コードを置きかえたもの。"""
    return FIXTURE.replace("1301", code)


# ── A 単体：ボタンの定義 ───────────────────────────────────────────────────
class TestDefinition:
    def test_7つの一括ボタンがある(self):
        for k in YOSO:
            m = MODES[k]
            assert m["engine"] == "batch" and m["tickers"] is False
            assert m.get("batch_screen_tickers") is True
            assert m.get("batch_db_export") is False         # 書き出しで時間を使わない
            assert all(c in MODES for c in m["batch_modes"])
        assert len({MODES[k]["label"] for k in YOSO}) == 7

    def test_一括は一覧の15モードを全部とる(self):
        got = MODES["batch_yoso_all"]["batch_modes"]
        assert sorted(got) == sorted(LIST15) and len(got) == 15

    def test_時間ごとのボタンは一覧のモードだけ(self):
        for k in YOSO[1:]:
            assert set(MODES[k]["batch_modes"]) <= set(LIST15), k

    def test_JPX株価情報はクオート詳細より前(self):
        for k in YOSO:
            mods = MODES[k]["batch_modes"]
            if "jquote_detail" in mods:
                assert "jpxquote" in mods and mods.index("jpxquote") < mods.index("jquote_detail"), k

    def test_まとめは最後に作る(self):
        for k in YOSO:
            mods = MODES[k]["batch_modes"]
            if "merge" in mods:
                assert mods[-2:] == ["merge_pts", "merge"], k

    def test_株探はPTSの種類だけ(self):
        for k in YOSO:
            items = (MODES[k].get("batch_items") or {}).get("kabutan_night")
            if "kabutan_night" in MODES[k]["batch_modes"]:
                assert items, k                              # 売買代金などPTS以外の4種は取らない
                assert set(items) <= set(PTS8) <= set(bulk.KABUTAN_RANKINGS)
        assert set(MODES["batch_yoso_all"]["batch_items"]["kabutan_night"]) == set(PTS8)
        for k in ("batch_yoso_morning", "batch_yoso_evening"):
            assert all(s.startswith("PTS夜") for s in MODES[k]["batch_items"]["kabutan_night"]), k
        for k in DAYTIME:
            assert all(s.startswith("PTS昼") for s in MODES[k]["batch_items"]["kabutan_night"]), k

    def test_JPX株価情報が入る回は取り直す(self):
        for k in YOSO:
            if "jpxquote" in MODES[k]["batch_modes"]:
                assert MODES[k]["batch_opts"]["jpxquote"]["reuse_raw"] is False, k
                assert "jquote_detail" not in MODES[k]["batch_opts"]   # クオート詳細は原本を読む
        assert {k for k in YOSO if "jpxquote" in MODES[k]["batch_modes"]} == {"batch_yoso_all", *DAYTIME}

    def test_Japannext詳細は当日取得済みでも取り直す(self):
        for k in YOSO:
            if "jpts" in MODES[k]["batch_modes"]:
                assert MODES[k]["batch_opts"]["jpts"]["skip_fetched"] is False, k

    def test_翌朝はTDnetを前営業日から(self):
        assert MODES["batch_yoso_morning"]["batch_opts"]["tdnet"]["tdnet_span"] == "since_prev_business"

    def test_画面にボタンの欄がある(self):
        html = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")
        m = re.search(r'\["ストップ高ストップ安予想 一覧[^"]*", \[([^\]]*)\]\]', html)
        assert m, "MODE_GROUPS に一覧の欄が無い"
        assert re.findall(r'"([a-z_]+)"', m.group(1)) == YOSO

    def test_カスタム一括の選択肢には出ない(self):
        assert not set(YOSO) & set(MODES["batch_custom"]["batch_modes"])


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


# ── A 単体：株探ランキングを項目で絞る ─────────────────────────────────────
def _kabutan(include=None):
    calls, logs = [], []

    def fake(url, job, label):
        calls.append(url)
        return None, "テスト"

    job = SimpleNamespace(opts={"include": include} if include else {}, mode="kabutan_night",
                          log=lambda lv, m: logs.append(m), rows=0)
    with patch.object(bulk, "fetch_page_recorded", fake):
        out = bulk.fetch_kabutan_night(job)
    return out, calls, logs


class TestKabutanItems:
    def test_PTSの8種だけ取る(self):
        out, calls, logs = _kabutan(PTS8)
        assert sorted(out) == sorted(PTS8) and len(calls) == 8
        assert all("pts_" in u for u in calls)
        assert any("8 種に絞って" in m for m in logs)

    def test_夜の4種だけ取る(self):
        night = [s for s in PTS8 if s.startswith("PTS夜")]
        out, calls, _ = _kabutan(night)
        assert sorted(out) == sorted(night) and all("pts_night" in u for u in calls)

    def test_指定が無ければ12種(self):
        out, calls, logs = _kabutan()
        assert len(out) == 12 and len(calls) == 12
        assert not any("絞って" in m for m in logs)

    def test_失敗は表に理由を残す(self):
        out, _, _ = _kabutan(PTS8)
        assert "テスト" in str(out["PTS夜_出来高"].iloc[0, 0])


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


# ── B 結合：一括の中の動き ─────────────────────────────────────────────────
@pytest.fixture
def ran(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "db.sqlite"))
    store.init_db()
    got = []

    def fake_run(child):
        got.append((child.mode, list(child.tickers), dict(child.opts)))
        child.state, child.rows = "done", 1

    monkeypatch.setattr(runner, "run_job", fake_run)
    monkeypatch.setattr(runner, "export", lambda mode, payload, fmt="xlsx": f"/tmp/{mode}.xlsx")
    return got


class TestRunBatch:
    def test_一括は15モードを順に動かし画面のコードを渡す(self, ran):
        job = jobs.Job("batch_yoso_all", ["7203", "6758"], {})
        runner.run_batch(job, "xlsx")
        assert [m for m, _, _ in ran] == MODES["batch_yoso_all"]["batch_modes"]
        for mode, tickers, opts in ran:
            assert tickers == (["7203", "6758"] if mode in TICKER_MODES else ["BULK"]), mode
            if mode == "kabutan_night":
                assert opts["include"] == MODES["batch_yoso_all"]["batch_items"]["kabutan_night"]
            else:
                assert "include" not in opts, mode
        assert job.total == 15                     # DBの書き出しは無い

    def test_ゲート付きのモードは一括の中でオン(self, ran):
        job = jobs.Job("batch_yoso_all", ["7203"], {})
        runner.run_batch(job, "xlsx")
        opts = dict((m, o) for m, _, o in ran)
        for m in ("odx", "jax", "jpts", "kabutan_night", "tvscan", "jpxnews", "karauri",
                  "tdnet", "jpxquote", "jpxdetail"):
            assert opts[m][MODES[m]["gate"]] is True, m

    def test_コードが無ければコードの要るモードだけ飛ばす(self, ran):
        job = jobs.Job("batch_yoso_all", ["BULK"], {})
        runner.run_batch(job, "xlsx")
        assert [m for m, _, _ in ran] == [m for m in MODES["batch_yoso_all"]["batch_modes"]
                                           if m not in TICKER_MODES]
        msgs = [e["msg"] for e in job.logs]
        assert sum("画面の証券コード欄（コマンドなら --tickers）に入れてから" in m for m in msgs) == 3
        assert not any("JPX 上場銘柄一覧" in m for m in msgs)   # 銘柄マスターからは作らない

    def test_大引け後はJPX株価情報を取り直しクオート詳細は原本を読む(self, ran):
        job = jobs.Job("batch_yoso_close", ["7203"], {})
        runner.run_batch(job, "xlsx")
        opts = dict((m, o) for m, _, o in ran)
        assert opts["jpxquote"]["reuse_raw"] is False
        assert opts["jquote_detail"].get("reuse_raw", True) is not False
        assert [m for m, _, _ in ran].index("jpxquote") < [m for m, _, _ in ran].index("jquote_detail")

    def test_夕方はコードが要らない(self, ran):
        job = jobs.Job("batch_yoso_evening", ["BULK"], {})
        runner.run_batch(job, "xlsx")
        assert [m for m, _, _ in ran] == MODES["batch_yoso_evening"]["batch_modes"]
        assert all(t == ["BULK"] for _, t, _ in ran)

    def test_外した項目は動かさない(self, ran):
        keep = [m for m in MODES["batch_yoso_close"]["batch_modes"] if m not in TICKER_MODES]
        job = jobs.Job("batch_yoso_close", ["7203"], {"batch_include": keep})
        runner.run_batch(job, "xlsx")
        assert [m for m, _, _ in ran] == keep

    def test_翌朝のTDnetは前営業日から(self, ran):
        job = jobs.Job("batch_yoso_morning", ["7203"], {})
        runner.run_batch(job, "xlsx")
        opts = dict((m, o) for m, _, o in ran)
        assert opts["tdnet"]["tdnet_span"] == "since_prev_business"
        assert opts["kabutan_night"]["include"] == [s for s in PTS8 if s.startswith("PTS夜")]

    def test_当日取得済みをスキップにしていても夕方はJapannext詳細を取り直す(self, ran):
        job = jobs.Job("batch_yoso_evening", ["BULK"], {"skip_fetched": True, "reuse_raw": True})
        runner.run_batch(job, "xlsx")
        opts = dict((m, o) for m, _, o in ran)
        assert opts["jpts"]["skip_fetched"] is False
        assert opts["jax"]["skip_fetched"] is True            # ほかのモードは利用者の設定のまま

    def test_停止したら次へ進まない(self, ran):
        job = jobs.Job("batch_yoso_all", ["7203"], {})
        job.stop_flag.set()
        runner.run_batch(job, "xlsx")
        assert ran == []


def test_画面の証券コードを一覧の一括に渡す(monkeypatch):
    import app as A
    made = []

    class _J:
        id = "x"
    monkeypatch.setattr(A.jobmod, "running_job", lambda: None)
    monkeypatch.setattr(A.jobmod, "create", lambda m, t, o: made.append((m, t)) or _J())
    monkeypatch.setattr(A.threading, "Thread", lambda **k: type("T", (), {"start": lambda s: None})())
    c = A.app.test_client()
    want = A.normalize_list(["7203", "6758"])      # 画面の欄と同じ整え方（7203 → 7203.T）
    for k in YOSO:
        r = c.post("/api/start", json={"mode": k, "tickers": ["7203", "6758"], "options": {}})
        assert r.status_code == 200, r.get_json()
        assert made[-1] == (k, want)
        r = c.post("/api/start", json={"mode": k, "tickers": [], "options": {}})
        assert r.status_code == 200 and made[-1] == (k, ["BULK"])
    # ほかの一括は従来どおりコードを渡さない
    c.post("/api/start", json={"mode": "batch_stop", "tickers": ["7203"], "options": {}})
    assert made[-1] == ("batch_stop", ["BULK"])


def test_コマンドでもコードを渡せる(monkeypatch, capsys):
    import argparse

    import cli
    got = []
    monkeypatch.setattr(cli, "_run_and_print", lambda mode, tickers, opts: got.append((mode, tickers)) or 0)
    base = dict(mode="batch_yoso_close", market=None, sector=None, sector17=None, scale=None,
                domestic=False, all=False, file=None, tickers=None, format=None, start=None, end=None)
    cli.cmd_run(argparse.Namespace(**{**base, "tickers": "7203,6758"}))
    assert got[-1] == ("batch_yoso_close", cli.normalize_list("7203,6758"))
    cli.cmd_run(argparse.Namespace(**base))
    assert got[-1] == ("batch_yoso_close", ["BULK"])           # コードなし＝そのモードだけ飛ばす
    cli.cmd_run(argparse.Namespace(**{**base, "mode": "batch_stop", "tickers": "7203"}))
    assert got[-1] == ("batch_stop", ["BULK"])                 # ほかの一括は今までどおり


# ── C 総合：大引け後の流れ（JPX株価情報 → クオート詳細）を本体で通す ──────────
def test_大引け後_クオート詳細はその回に取った値を読む(today_raw, monkeypatch):
    """朝の原本があっても、大引け後に取り直した値をクオート詳細が読む。クオート詳細は通信しない。"""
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
        q = _job(["1301"], **MODES["batch_yoso_close"]["batch_opts"]["jpxquote"])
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


def test_大引け後_画面から動かすのと同じ入口で最後まで通す(tmp_path, monkeypatch):
    """run_job（画面・cli.py と同じ入口）で、一覧 大引け後を JPX の2つに絞って最後まで動かす。
    表・取得記録（extractor-manifest/1）・DB の株価が出て、公式JSONへは1銘柄1回だけ行く。"""
    import json

    import core.settings as settings_mod
    from core import exporter, manifest
    out = tmp_path / "output"
    raw = out / "raw"
    raw.mkdir(parents=True)
    monkeypatch.setattr(settings_mod, "OUT_DIR", str(out))
    monkeypatch.setattr(bulk, "RAW_DIR", str(raw))
    monkeypatch.setattr(cache, "RAW_DIR", str(raw))
    monkeypatch.setattr(exporter, "OUT_DIR", str(out))
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "db.sqlite"))
    store.init_db()
    calls = []

    def fake(url, timeout=30, max_hops=4, headers=None):
        calls.append(url)
        if "alertmessage.aspx" in url:
            return b'{"status":0,"message":""}'
        code = re.search(r"qcode=(\w+)", url).group(1)
        return _quote(code).encode("utf-8")

    with patch.object(bulk, "fetch_public_url", fake), \
         patch("time.sleep", lambda s: None):
        job = jobs.create("batch_yoso_close", ["1301", "1332"],
                          {"batch_include": ["jpxquote", "jquote_detail"], "sleep_min": 1.5,
                           "export_format": "xlsx"})
        runner.run_job(job)
    assert job.state == "done", [e["msg"] for e in job.logs][-5:]
    q = [c for c in calls if "qjsonp" in c]
    assert len(q) == 2                                       # 2銘柄×1回（クオート詳細は通信しない）
    recs = sorted((out / "manifest").glob("*.json"))
    assert recs, "取得記録が出ていない"
    rec = json.loads(recs[-1].read_text(encoding="utf-8"))
    assert rec["schema"] == "extractor-manifest/1" and rec["mode"] == "batch_yoso_close"
    raws = [f for f in rec["files"] if f["kind"] == "raw" and "JPX株価_" in f["path"]]
    assert {f["mode"] for f in raws} == {"jpxquote", "jquote_detail"}
    assert all(f["reused"] for f in raws if f["mode"] == "jquote_detail")
    exports = [f["path"] for f in rec["files"] if f["kind"] == "export"]
    assert any("jpxquote" in p for p in exports) and any("jquote_detail" in p for p in exports)
    assert all((out / p).exists() or os.path.exists(p) for p in exports)
    assert len(list((raw / date.today().isoformat()).glob("JPX株価_*.json"))) == 2   # 版は増えない
    assert store.last_date("prices", "1301") is not None       # DB に株価（JPX印）

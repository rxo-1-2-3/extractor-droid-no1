# -*- coding: utf-8 -*-
"""原本の再利用・分割保存・続きからを、実際の抽出ループの中で確かめる。

単体テスト（test_cache.py / test_chunk.py）は部品の動きを見る。
ここは jpxquote の本体に通して「通信が本当に減るか」「続きから飛ばすか」を見る。
本物の応答JSON（tests/fixtures）を使う。
"""

import json
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from core import bulk, cache, chunk, jpxquote

FIXTURE = (Path(__file__).parent / "fixtures" / "jpx_quote_1301.json").read_text(encoding="utf-8")


def make_job(tickers, **opts):
    logs = []
    return SimpleNamespace(
        tickers=list(tickers), opts={"sleep_min": 0.0, **opts},
        stop_flag=threading.Event(),
        log=lambda level, msg: logs.append((level, msg)),
        logs=logs, total=0, done=0, rows=0, current="",
    )


def run(tickers, raw_dir=None, **opts):
    """1回動かして (シート, ジョブ, 株価JSONを取りに行った回数) を返す。"""
    raw = FIXTURE.encode("utf-8")
    alert = b'{"status":0,"message":""}'
    calls = []

    def fake_fetch(url, timeout=30, max_hops=4, headers=None):
        calls.append(url)
        return alert if "alertmessage.aspx" in url else raw

    with patch.object(bulk, "fetch_public_url", fake_fetch), \
         patch.object(bulk, "_save_raw", lambda *a, **k: ""), \
         patch("time.sleep", lambda s: None):
        job = make_job(tickers, **opts)
        sheets = jpxquote.fetch_jpxquote(job)
    return sheets, job, len([c for c in calls if "qjsonp.aspx" in c])


def text(job):
    return "\n".join(m for _, m in job.logs)


@pytest.fixture()
def rawdir(tmp_path, monkeypatch):
    """output/raw に見立てたフォルダ。原本を置ける。"""
    from datetime import date
    d = tmp_path / "raw" / date.today().isoformat()
    d.mkdir(parents=True)
    monkeypatch.setattr(cache, "RAW_DIR", str(tmp_path / "raw"))

    def put(code):
        (d / f"JPX株価_{code}.json").write_text(FIXTURE, encoding="utf-8")

    return put


class TestReuseRaw:
    def test_原本があれば通信しない(self, rawdir):
        rawdir("1301")
        sheets, job, n = run(["1301"])
        assert n == 0                                   # 株価JSONへのアクセスは0回
        assert "JPX株価_現在値" in str(list(sheets))
        assert "原本の再利用で 1件は通信しませんでした" in text(job)

    def test_原本が無い銘柄だけ取りに行く(self, rawdir):
        rawdir("1301")
        sheets, job, n = run(["1301", "1332"])
        assert n == 1
        assert "取得 1件" in text(job)

    def test_設定で切れば必ず取りに行く(self, rawdir):
        rawdir("1301")
        sheets, job, n = run(["1301"], reuse_raw=False)
        assert n == 1
        assert "原本の再利用" not in text(job)

    def test_壊れた原本は無視して取りに行く(self, rawdir, tmp_path):
        from datetime import date
        p = tmp_path / "raw" / date.today().isoformat() / "JPX株価_1301.json"
        p.write_text("{壊れている", encoding="utf-8")
        sheets, job, n = run(["1301"])
        assert n == 1

    def test_該当なしの原本は使わない(self, rawdir, tmp_path):
        # hitcount=0 の原本で「該当なし」を焼き付けない（復活した銘柄を取り逃がさない）
        from datetime import date
        body = json.loads(FIXTURE)
        body["section1"]["hitcount"] = "0"
        p = tmp_path / "raw" / date.today().isoformat() / "JPX株価_1301.json"
        p.write_text(json.dumps(body), encoding="utf-8")
        sheets, job, n = run(["1301"])
        assert n == 1

    def test_原本から読んでも中身は同じ(self, rawdir):
        rawdir("1301")
        cached, _, n0 = run(["1301"])
        assert n0 == 0
        live, _, n1 = run(["1301"], reuse_raw=False)
        assert n1 == 1
        for name in cached:
            assert cached[name].equals(live[name]), name


class TestResume:
    def test_途中で止めたら続きからになる(self, tmp_path, monkeypatch):
        monkeypatch.setattr(chunk, "RESUME_DIR", str(tmp_path / "resume"))
        tickers = ["1301", "1332", "1333"]

        # 1回目：2銘柄で停止
        raw = FIXTURE.encode("utf-8")
        calls = []

        def fetch_then_stop(job):
            def f(url, timeout=30, max_hops=4, headers=None):
                calls.append(url)
                if len([c for c in calls if "qjsonp" in c]) >= 2:
                    job.stop_flag.set()
                return b'{"status":0,"message":""}' if "alertmessage" in url else raw
            return f

        with patch.object(bulk, "_save_raw", lambda *a, **k: ""), \
             patch("time.sleep", lambda s: None):
            job1 = make_job(tickers)
            with patch.object(bulk, "fetch_public_url", fetch_then_stop(job1)):
                jpxquote.fetch_jpxquote(job1)
        assert "続きから取ります" in text(job1)

        # 2回目：済みを飛ばす
        _, job2, n2 = run(tickers, reuse_raw=False)
        assert "前回の続きから始めます" in text(job2)
        assert n2 == 1                                  # 残り1銘柄だけ取りに行く

    def test_条件を変えたら最初から(self, tmp_path, monkeypatch):
        monkeypatch.setattr(chunk, "RESUME_DIR", str(tmp_path / "resume"))
        tickers = ["1301", "1332"]
        chunk.save("jpxquote", "まったく別の指紋", ["1301"])
        _, job, n = run(tickers, reuse_raw=False)
        assert "前回の続きから" not in text(job)
        assert n == 2

    def test_全部済みなら取りに行かない(self, tmp_path, monkeypatch):
        monkeypatch.setattr(chunk, "RESUME_DIR", str(tmp_path / "resume"))
        tickers = ["1301"]
        fp = chunk.fingerprint("jpxquote", tickers,
                               {"range": "all", "from": "", "to": "", "fields": None})
        chunk.save("jpxquote", fp, ["1301"])
        sheets, job, n = run(tickers, reuse_raw=False)
        assert n == 0
        assert "前回でぜんぶ取り終わっています" in text(job)

    def test_最後まで行けば記録は残らない(self, tmp_path, monkeypatch):
        monkeypatch.setattr(chunk, "RESUME_DIR", str(tmp_path / "resume"))
        run(["1301"], reuse_raw=False)
        assert chunk.load("jpxquote") is None

    def test_設定で切れば記録しない(self, tmp_path, monkeypatch):
        monkeypatch.setattr(chunk, "RESUME_DIR", str(tmp_path / "resume"))
        run(["1301"], reuse_raw=False, resume_enabled=False)
        assert chunk.load("jpxquote") is None


class TestChunkInLoop:
    def test_上限で分割保存して続ける(self, tmp_path, monkeypatch):
        monkeypatch.setattr(chunk, "RESUME_DIR", str(tmp_path / "resume"))
        saved = []

        def fake_export(mode, sheets, fmt="xlsx"):
            saved.append((mode, {k: len(v) for k, v in sheets.items()}))
            return str(tmp_path / f"{mode}.xlsx")

        import core.exporter as exporter
        monkeypatch.setattr(exporter, "export", fake_export)

        # 1銘柄で日足が約360行入るので、上限100行なら毎銘柄で書き出される
        sheets, job, n = run(["1301", "1332", "1333"], reuse_raw=False, chunk_rows=100)
        assert len(saved) >= 2
        assert "一旦ファイルに保存して" in text(job)
        assert "本に分けて保存しました" in text(job)
        assert n == 3                                   # 分割しても取得回数は変わらない

    def test_分割しても行数の合計は変わらない(self, tmp_path, monkeypatch):
        monkeypatch.setattr(chunk, "RESUME_DIR", str(tmp_path / "resume"))
        import core.exporter as exporter
        kept = []
        monkeypatch.setattr(exporter, "export",
                            lambda mode, sh, fmt="xlsx": kept.append(
                                sum(len(v) for v in sh.values())) or str(tmp_path / "x.xlsx"))
        _, job_one, _ = run(["1301", "1332"], reuse_raw=False, chunk_rows=0)
        whole = job_one.rows
        kept.clear()
        _, job_split, _ = run(["1301", "1332"], reuse_raw=False, chunk_rows=100)
        assert job_split.rows == whole

    def test_0なら分割しない(self, tmp_path, monkeypatch):
        monkeypatch.setattr(chunk, "RESUME_DIR", str(tmp_path / "resume"))
        import core.exporter as exporter
        saved = []
        monkeypatch.setattr(exporter, "export",
                            lambda *a, **k: saved.append(a) or str(tmp_path / "x.xlsx"))
        _, job, _ = run(["1301"], reuse_raw=False, chunk_rows=0)
        assert saved == []
        assert "一旦ファイルに保存して" not in text(job)


class TestFieldsInLoop:
    def test_選んだ項目だけが出る(self):
        opts = {"fields": {"jpxquote": {"JPX株価_日足": ["高値", "安値"]}}}
        sheets, job, _ = run(["1301"], reuse_raw=False, **opts)
        hist = sheets["JPX株価_日足"]
        assert list(hist.columns) == ["証券コード", "日付", "高値", "安値"]
        assert "選んだ項目だけにしました" in text(job)

    def test_未設定なら全項目(self):
        sheets, _, _ = run(["1301"], reuse_raw=False)
        assert "終値" in sheets["JPX株価_日足"].columns
        assert "信用買残" in sheets["JPX株価_日足"].columns

    def test_応答項目一覧が出る(self):
        sheets, _, _ = run(["1301"], reuse_raw=False)
        assert "JPX株価_応答項目一覧" in sheets
        df = sheets["JPX株価_応答項目一覧"]
        assert "DPP" in set(df["キー"])
        assert set(df["表に出している"]) <= {"はい", "いいえ"}


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))

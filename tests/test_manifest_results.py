# -*- coding: utf-8 -*-
"""取れなかったものを記録に残す。

黙って消えるのが一番こわい。JAXの株式相場表が12-10版にはあったのに
12-11版から消え、失敗の記録も無かった。取れなくても行き先は残す。
"""
import sys
import threading
import types

import pytest

sys.path.insert(0, ".")
from core import manifest as M          # noqa: E402


def job(mode="jpx"):
    j = types.SimpleNamespace(mode=mode, label=mode, job_id="t1", state="", note="",
                              opts={}, items=[], logs=[], current="", done=0,
                              total=0, rows=0, stop_flag=threading.Event())
    j.log = lambda lv, m: j.logs.append((lv, m))
    return j


@pytest.fixture
def rec():
    j = job()
    M.begin(j)
    yield M.active()
    M._local.current = None


class TestRecordResult:
    def test_失敗を残す(self, rec):
        M.failed("株探_出来高ランキング", reason="HTTP 405", status=405,
                 source="kabutan", url="https://kabutan.jp/x")
        r = rec["results"][0]
        assert r["outcome"] == M.OUTCOME_FAILED == "失敗"
        assert r["status"] == 405 and r["sheet"] == "株探_出来高ランキング"

    def test_該当なしは失敗と別(self, rec):
        M.none_today("福証_空売り価格規制", reason="その日のファイルが無い")
        assert rec["results"][0]["outcome"] == M.OUTCOME_NONE == "該当なし"

    def test_見送りも残す(self, rec):
        M.skipped("jpxdetail", reason="対象が0件")
        assert rec["results"][0]["outcome"] == M.OUTCOME_SKIPPED == "見送り"

    def test_記録中でなければ何もしない(self):
        M._local.current = None
        M.failed("x", reason="y")          # 例外にしない

    def test_シート名が空なら残さない(self, rec):
        M.failed("", reason="y")
        assert not rec["results"]

    def test_理由は長すぎたら切る(self, rec):
        M.failed("x", reason="あ" * 500)
        assert len(rec["results"][0]["reason"]) <= 300

    def test_filesは別(self, rec):
        """仲良し君が読む files を壊さない。"""
        M.failed("x", reason="y")
        assert rec["files"] == [] and "results" in rec

    def test_JSONに書き出される(self, rec, tmp_path, monkeypatch):
        monkeypatch.setattr(M, "_out_dir", lambda: str(tmp_path))
        rec["out_dir"] = str(tmp_path)
        M.failed("x", reason="y")
        p = M.write(rec)
        import json
        got = json.loads(open(p, encoding="utf-8").read())
        assert got["results"][0]["sheet"] == "x"
        assert got["schema"] == "extractor-manifest/1"


class TestNoFileDetection:
    """「その日は無い」と「取れなかった」を分ける。"""

    @pytest.mark.parametrize("why", [
        "HTTP 404", "直近に該当ファイルが見つかりません",
        "配布ファイルが見つかりません（サイトの通常ページが返却）",
    ])
    def test_該当なし(self, why):
        from core.bulk import _looks_like_no_file
        assert _looks_like_no_file(why)

    @pytest.mark.parametrize("why", ["HTTP 403", "HTTP 405", "接続できません",
                                     "アクセス制限(403)", "タイムアウト"])
    def test_これは失敗(self, why):
        from core.bulk import _looks_like_no_file
        assert not _looks_like_no_file(why)


class TestFetchPageRecorded:
    def test_断られたら記録して次へ(self, rec, monkeypatch):
        from core import bulk
        monkeypatch.setattr(bulk, "fetch_public_url",
                            lambda *a, **k: (_ for _ in ()).throw(RuntimeError("HTTP 405")))
        raw, why = bulk.fetch_page_recorded("https://example.com/x", job(), "テスト")
        assert raw is None and "405" in why
        assert rec["results"][0]["status"] == 405

    @pytest.mark.parametrize("why", ["アクセス制限(403)。Retry-After=不明", "HTTP 405",
                                     "アクセス制限(429)。Retry-After=60"])
    def test_断られたら取り直さない(self, rec, monkeypatch, why):
        """先方が断っているものを押し通さない。"""
        from core import bulk
        calls = []

        def boom(*a, **k):
            calls.append(1)
            raise RuntimeError(why)

        monkeypatch.setattr(bulk, "fetch_public_url", boom)
        monkeypatch.setattr(bulk.time, "sleep", lambda s: None)
        bulk.fetch_page_recorded("https://example.com/x", job(), "テスト")
        assert len(calls) == 1, f"{why} で取り直している"

    def test_混雑なら1回だけ待ち直す(self, rec, monkeypatch):
        from core import bulk
        calls = []

        def boom(*a, **k):
            calls.append(1)
            raise RuntimeError("HTTP 503")

        monkeypatch.setattr(bulk, "fetch_public_url", boom)
        monkeypatch.setattr(bulk.time, "sleep", lambda s: None)
        bulk.fetch_page_recorded("https://example.com/x", job(), "テスト")
        assert len(calls) == 2

    def test_取れたら理由は空(self, monkeypatch):
        from core import bulk
        monkeypatch.setattr(bulk, "fetch_public_url", lambda *a, **k: b"ok")
        raw, why = bulk.fetch_page_recorded("https://example.com/x")
        assert raw == b"ok" and why == ""


class TestJaxQuoteFailure:
    """取れなくてもシートは残す（黙って消えない）。"""

    def test_403は日付を変えて叩き直さない(self, rec, monkeypatch):
        from core import bulk, jaxquote
        calls = []

        def boom(u, *a, **k):
            calls.append(u)
            raise RuntimeError("アクセス制限(403)")

        monkeypatch.setattr(bulk, "fetch_public_url", boom)
        monkeypatch.setattr("core.cache.load", lambda *a, **k: None)
        p = {}
        jaxquote.fetch(job("jax"), p)
        assert len(calls) == 1, f"403 なのに {len(calls)} 回叩いている"
        assert jaxquote.SHEET in p, "取れなくてもシートは残す"
        assert rec["results"][0]["status"] == 403

    def test_404なら前営業日へ下がる(self, rec, monkeypatch):
        from core import bulk, jaxquote
        calls = []

        def boom(u, *a, **k):
            calls.append(u)
            raise RuntimeError("HTTP 404")

        monkeypatch.setattr(bulk, "fetch_public_url", boom)
        monkeypatch.setattr("core.cache.load", lambda *a, **k: None)
        p = {}
        jaxquote.fetch(job("jax"), p)
        assert len(calls) > 1, "404 なら前の営業日を見に行く"
        assert jaxquote.SHEET in p
        assert rec["results"][-1]["outcome"] == "失敗"

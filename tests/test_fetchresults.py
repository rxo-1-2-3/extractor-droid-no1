# -*- coding: utf-8 -*-
"""取れなかった項目の画面（core/fetchresults.py・/fetch-results）。"""
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import fetchresults as fr  # noqa: E402

NOW = datetime(2026, 12, 12, 9, 0, 0)


def _write(d, name, started, mode, results=(), files=()):
    with open(os.path.join(d, name), "w", encoding="utf-8") as f:
        json.dump({"schema": "extractor-manifest/1", "mode": mode, "started_at": started,
                   "results": list(results), "files": list(files)}, f, ensure_ascii=False)


def test_いまの状態はいちばん新しい記録で決める(tmp_path):
    d = str(tmp_path)
    _write(d, "a.json", "2026-12-10T17:00:00", "jax",
           results=[{"sheet": "JAX_株式相場表", "outcome": "失敗", "reason": "アクセス制限(403)", "status": 403}])
    _write(d, "b.json", "2026-12-11T17:00:00", "jax", files=[{"sheet": "JAX_株式相場表", "path": "raw/x.pdf"}])
    _write(d, "c.json", "2026-12-11T18:00:00", "kabutan_night",
           results=[{"sheet": "売買代金ランキング", "outcome": "失敗", "reason": "HTTP 405"}])
    _write(d, "d.json", "2026-12-11T19:00:00", "regional",
           results=[{"sheet": "名証_ETF受益者調査", "outcome": "該当なし", "reason": "404"}])
    r = fr.load(days=14, directory=d, now=NOW)
    assert [(x["モード"], x["シート"], x["結果"]) for x in r["current"]] == [
        ("kabutan_night", "売買代金ランキング", "失敗"), ("regional", "名証_ETF受益者調査", "該当なし")], \
        "あとで取れたJAXは「いま取れていない」に出さない"
    assert r["summary"]["取れた"] == 1 and r["summary"]["失敗"] == 1
    assert len(r["history"]) == 3, "これまでの記録には古い失敗も残す"
    assert r["history"][0]["日時"] == "2026-12-11T19:00:00", "新しい順"


def test_古い記録と壊れたファイルは読まない(tmp_path):
    d = str(tmp_path)
    _write(d, "old.json", "2026-10-01T00:00:00", "jax",
           results=[{"sheet": "x", "outcome": "失敗"}])
    with open(os.path.join(d, "broken.json"), "w") as f:
        f.write("{")
    r = fr.load(days=14, directory=d, now=NOW)
    assert r["files"] == 0 and r["current"] == []


def test_画面が開ける(monkeypatch, tmp_path):
    monkeypatch.setattr(fr, "_manifest_dir", lambda: str(tmp_path))
    _write(str(tmp_path), "a.json", datetime.now().isoformat(timespec="seconds"), "jax",
           results=[{"sheet": "JAX_株式相場表", "outcome": "失敗", "reason": "アクセス制限(403)"}])
    import app as appmod
    c = appmod.app.test_client()
    html = c.get("/fetch-results").get_data(as_text=True)
    assert "取れなかった項目" in html and "JAX_株式相場表" in html
    j = c.get("/api/fetch-results?days=3").get_json()
    assert j["current"][0]["シート"] == "JAX_株式相場表"

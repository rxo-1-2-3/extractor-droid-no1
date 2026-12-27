# -*- coding: utf-8 -*-
"""取得の結果の1行（cli.py run --result-json）と、取得記録の版・sha256。ネットには出ない。"""

import hashlib
import json
import sys

import pytest

import cli
from core import fetchlock, jobs, manifest, runner, store, version
from core.settings import save_settings


@pytest.fixture(autouse=True)
def out(tmp_path, monkeypatch):
    d = tmp_path / "output"
    d.mkdir()
    monkeypatch.setattr(manifest, "_out_dir", lambda: str(d))
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "t.db"))
    store.init_db()
    monkeypatch.setattr(jobs, "JOBS", {})
    return d


def _fake(monkeypatch, out, state, note="", fail=0):
    """取得の中身だけを差し替える。ファイルを2つ置いて、state で終わる。"""
    def impl(job):
        for name, body, sha, day in (("a.pdf", b"raw", "f" * 64, "2026-12-25"), ("b.csv", b"parsed", "", "2026-12-24")):
            (out / name).write_bytes(body)
            manifest.record(out / name, kind="raw" if sha else "parsed", sha256=sha, market_date=day)
        for i in range(fail):
            manifest.failed(f"s{i}", reason="HTTP 500")
        manifest.none_today("その日は無い")
        job.finish(state, note)
    monkeypatch.setattr(runner, "_run_job_impl", impl)


def _last(capsys):
    return capsys.readouterr().out.rstrip("\n").split("\n")


@pytest.mark.parametrize("state,note,fail,code", [("done", "", 0, 0), ("partial", "一部が取れません", 2, 0),
                                                  ("error", "失敗", 1, 1), ("blocked", "HTTP 403", 1, 1)])
def test_最後の1行が取得記録と同じ(monkeypatch, out, capsys, state, note, fail, code):
    _fake(monkeypatch, out, state, note, fail)
    assert cli._run_and_print("jpx", ["BULK"], {}, result_json=True) == code
    line = _last(capsys)[-1]
    assert line.isascii()                               # Windows で文字化けしない
    got = json.loads(line)
    rec = json.loads((out / got["manifest"]).read_text(encoding="utf-8"))
    for k in ("mode", "state", "started_at", "finished_at", "note"):
        assert got[k] == rec[k], k
    assert got["schema"] == "extractor-result/1" and got["state"] == state
    assert got["files"] == len(rec["files"]) == 2
    assert got["missing"] == fail                       # 「該当なし」は数えない
    assert got["market_date"] == "2026-12-25" and got["market_dates"] == ["2026-12-24", "2026-12-25"]


def test_付けなければ表示は前のまま(monkeypatch, out, capsys):
    _fake(monkeypatch, out, "done")
    assert cli._run_and_print("jpx", ["BULK"], {}) == 0
    last = _last(capsys)[-1]
    assert last.startswith("状態: done / ")


def test_引数から届く(monkeypatch, out, capsys):
    _fake(monkeypatch, out, "done")
    monkeypatch.setattr(sys, "argv", ["cli.py", "run", "--mode", "jpx", "--result-json"])
    with pytest.raises(SystemExit) as e:
        cli.main()
    assert e.value.code == 0
    assert json.loads(_last(capsys)[-1])["state"] == "done"


def test_始めなかったときも1行出る(monkeypatch, out, capsys):
    monkeypatch.setattr(fetchlock, "acquire", lambda *a, **k: None)
    monkeypatch.setattr(fetchlock, "other", lambda *a: {"mode": "batch_stop", "by": "画面"})
    assert cli._run_and_print("jpx", ["BULK"], {}, result_json=True) == 3
    got = json.loads(_last(capsys)[-1])
    assert got["state"] == "not_started" and got["manifest"] is None and "ほかの取得" in got["note"]


def test_取得記録を切っていても1行は出る(monkeypatch, out, capsys):
    save_settings({"manifest_enabled": False, "tne_enabled": False})
    _fake(monkeypatch, out, "done")
    assert cli._run_and_print("jpx", ["BULK"], {}, result_json=True) == 0
    got = json.loads(_last(capsys)[-1])
    assert got["manifest"] is None and got["state"] == "done" and got["started_at"] and got["finished_at"]


def _record(out):
    return json.loads(next((out / "manifest").glob("*.json")).read_text(encoding="utf-8"))


def test_版とsha256が入る(monkeypatch, out):
    monkeypatch.setattr(version, "running_commit", lambda: "a" * 40)
    _fake(monkeypatch, out, "done")
    runner.run_job(jobs.create("jpx", ["BULK"], {}))
    rec = _record(out)
    assert rec["schema"] == "extractor-manifest/1"      # 足しただけなので、形の版は変えない
    assert rec["app_version"] == version.APP_VERSION and rec["app_commit"] == "a" * 40
    raw, parsed = rec["files"]
    assert raw["sha256"] == "f" * 64                    # 分かっていたものは、そのまま
    assert parsed["sha256"] == hashlib.sha256(b"parsed").hexdigest() and parsed["size"] == 6


def test_コミットが分からなければnull(monkeypatch):
    monkeypatch.setattr(version, "_git", lambda *a: "")
    version.running_commit.cache_clear()
    try:
        assert version.running_commit() is None
    finally:
        version.running_commit.cache_clear()


def test_sha256は設定で切れる_消えたファイルでも落ちない(monkeypatch, out):
    _fake(monkeypatch, out, "done")
    save_settings({"manifest_hash_enabled": False})
    runner.run_job(jobs.create("jpx", ["BULK"], {}))
    assert _record(out)["files"][1]["sha256"] == ""
    rec = {"out_dir": str(out), "files": [{"path": "無い.csv", "sha256": "", "size": 3}]}
    save_settings({"manifest_hash_enabled": True})
    manifest._fill_hashes(rec)
    assert rec["files"][0] == {"path": "無い.csv", "sha256": "", "size": 3}

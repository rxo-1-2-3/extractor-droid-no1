# -*- coding: utf-8 -*-
"""受け渡しフォルダ T_N_E（core/tne.py）。

T_N_E/抽出ロイド君out/Raw/<日付>原本 に取ったままのデータ、<日付>加工 に表と整形CSVを
コピーする。output/ は残す（移さない）。conftest が EDN1_TNE_ROOT を作業用フォルダに向けている。
"""

import json
import os
import time

import pytest

from core import jobs, manifest, runner, tne


def _write(path, text="x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


@pytest.fixture()
def out(tmp_path):
    """output/ に見立てたフォルダと、取得記録を1本作る。"""
    o = tmp_path / "output"
    _write(o / "raw" / "2026-12-13" / "JPX株価_1301.json", '{"a":1}')
    _write(o / "raw" / "2026-12-13" / "jpx" / "page.html", "<html></html>")
    _write(o / "raw" / "2026-12-13" / "jpx_新規上場銘柄一覧.csv", "証券コード\n711A\n")
    _write(o / "抽出roid君1号_jpx_20261213_1530.xlsx", "xlsx")
    files = [
        {"path": "raw/2026-12-13/JPX株価_1301.json", "kind": "raw", "saved_at": "2026-12-13T15:30:01"},
        {"path": "raw/2026-12-13/jpx/page.html", "kind": "raw", "saved_at": "2026-12-13T15:30:02"},
        {"path": "raw/2026-12-13/jpx_新規上場銘柄一覧.csv", "kind": "parsed",
         "saved_at": "2026-12-13T15:30:03"},
        {"path": "抽出roid君1号_jpx_20261213_1530.xlsx", "kind": "export",
         "saved_at": "2026-12-14T00:01:00"},                          # 0時をまたいで書き出した
        {"path": "raw/2026-12-13/消えた.json", "kind": "raw", "saved_at": "2026-12-13T15:30:04"},
    ]
    m = o / "manifest" / "20261213_153000_jpx.json"
    _write(m, json.dumps({"schema": "extractor-manifest/1", "mode": "jpx", "out_dir": str(o),
                          "files": files}, ensure_ascii=False))
    return o, str(m)


class TestRoot:
    def test_環境変数が優先(self, tmp_path):
        assert tne.root() == str(tmp_path / "T_N_E")

    def test_既定はデスクトップのT_N_E(self, monkeypatch, tmp_path):
        monkeypatch.delenv("EDN1_TNE_ROOT")
        monkeypatch.setattr(tne, "desktop_dir", lambda: str(tmp_path / "Desktop"))
        assert tne.root({}) == str(tmp_path / "Desktop" / "T_N_E")

    def test_場所を変えられる(self, monkeypatch, tmp_path):
        monkeypatch.delenv("EDN1_TNE_ROOT")
        monkeypatch.setattr(tne, "desktop_dir", lambda: str(tmp_path / "Desktop"))
        assert tne.root({"tne_root": str(tmp_path / "別の場所")}) == str(tmp_path / "別の場所")
        assert tne.root({"tne_root": "desktop/受け渡し"}) == str(tmp_path / "Desktop" / "受け渡し")


class TestSetup:
    def test_フォルダを作る(self, tmp_path):
        res = tne.setup()
        base = tmp_path / "T_N_E"
        for p in (base, base / "抽出ロイド君in", base / "抽出ロイド君out", base / "抽出ロイド君out" / "Raw"):
            assert p.is_dir()
        assert len(res["created"]) == 4 and not res["existing"]

    def test_T_N_Eがあれば中に作るだけ(self, tmp_path):
        (tmp_path / "T_N_E" / "仲良し君out").mkdir(parents=True)
        res = tne.setup()
        assert str(tmp_path / "T_N_E") in res["existing"]
        assert len(res["created"]) == 3
        assert (tmp_path / "T_N_E" / "仲良し君out").is_dir()        # ほかのツールのフォルダは触らない
        assert tne.setup()["created"] == []                         # 2回目は何も作らない

    def test_状態(self, tmp_path):
        s = tne.status({})
        assert s["root"] == str(tmp_path / "T_N_E") and s["exists"] is False
        tne.setup()
        assert tne.status({})["folders"] == {"抽出ロイド君in": True, "抽出ロイド君out": True}


class TestMirror:
    def test_原本と加工に分けて置く(self, out, tmp_path):
        o, m = out
        res = tne.mirror(m)
        raw = tmp_path / "T_N_E" / "抽出ロイド君out" / "Raw"
        assert (raw / "2026-12-13原本" / "JPX株価_1301.json").read_text(encoding="utf-8") == '{"a":1}'
        assert (raw / "2026-12-13原本" / "jpx" / "page.html").exists()
        assert (raw / "2026-12-13加工" / "jpx_新規上場銘柄一覧.csv").exists()
        assert (raw / "2026-12-14加工" / "抽出roid君1号_jpx_20261213_1530.xlsx").exists()
        assert (raw / "2026-12-14加工" / "取得記録" / "20261213_153000_jpx.json").exists()
        assert res["copied"] == 4 and res["missing"] == 1 and res["failed"] == 0
        # output/ はそのまま（移さない）
        assert (o / "raw" / "2026-12-13" / "JPX株価_1301.json").exists()
        assert (o / "抽出roid君1号_jpx_20261213_1530.xlsx").exists()

    def test_同じものは置き直さない_変わったら置き換える(self, out, tmp_path):
        o, m = out
        tne.mirror(m)
        again = tne.mirror(m)
        assert again["copied"] == 0 and again["same"] == 4
        src = o / "raw" / "2026-12-13" / "JPX株価_1301.json"
        time.sleep(1.1)
        src.write_text('{"a":2}', encoding="utf-8")
        third = tne.mirror(m)
        assert third["copied"] == 1
        dst = tmp_path / "T_N_E" / "抽出ロイド君out" / "Raw" / "2026-12-13原本" / "JPX株価_1301.json"
        assert dst.read_text(encoding="utf-8") == '{"a":2}'
        assert not list(dst.parent.glob("*.tmp_copy"))              # 書きかけを残さない

    def test_オフなら何もしない(self, out, tmp_path):
        from core.settings import save_settings
        save_settings({"tne_enabled": False})
        assert tne.after_job(jobs.Job("jpx", ["BULK"], {}), out[1]) is None
        assert not (tmp_path / "T_N_E").exists()


class TestRunnerHook:
    def test_取得が終わるとT_N_Eに置かれる(self, monkeypatch, tmp_path):
        o = tmp_path / "output"
        monkeypatch.setattr(manifest, "_out_dir", lambda: str(o))

        def fake_impl(job):
            p = _write(o / "raw" / "2026-12-13" / "テスト原本.json", "{}")
            manifest.record(p, kind="raw", source="test")
            job.state = "done"
        monkeypatch.setattr(runner, "_run_job_impl", fake_impl)
        job = jobs.Job("jpx", ["BULK"], {})
        runner.run_job(job)
        got = tmp_path / "T_N_E" / "抽出ロイド君out" / "Raw" / "2026-12-13原本" / "テスト原本.json"
        assert got.exists()
        assert any("T_N_E に置きました" in e["msg"] for e in job.logs), job.logs

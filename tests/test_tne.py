# -*- coding: utf-8 -*-
"""T_N_E（3つのツールの受け渡しフォルダ）への保存（core/tne.py）。"""

import json
import os
import types

from core import manifest, tne


def _job(mode="jpxquote"):
    logs = []
    return types.SimpleNamespace(mode=mode, id="j1", is_child=False, state="done", note="",
                                 log=lambda lvl, msg: logs.append((lvl, msg)), logs=logs)


def test_setup_makes_folders_and_keeps_existing(tmp_path):
    cfg = {"tne_root": str(tmp_path / "T_N_E")}
    res = tne.setup(cfg)
    assert not res["root_existed"]
    assert os.path.isdir(tmp_path / "T_N_E" / "抽出ロイド君in")
    assert os.path.isdir(tmp_path / "T_N_E" / "抽出ロイド君out" / "Raw")
    (tmp_path / "T_N_E" / "抽出ロイド君out" / "memo.txt").write_text("x", encoding="utf-8")
    again = tne.setup(cfg)
    assert again["root_existed"] and again["made"] == []
    assert (tmp_path / "T_N_E" / "抽出ロイド君out" / "memo.txt").exists()


def test_default_root_is_desktop(tmp_path):
    # conftest がデスクトップを tmp_path/desktop に向けている
    assert tne.root({}) == os.path.join(str(tmp_path / "desktop"), "T_N_E")
    assert tne.active({}) is None            # T_N_E が無ければ何もしない


def test_no_tne_folder_means_no_copy(tmp_path):
    rec = {"started_at": "2026-12-13T05:30:00", "mode": "x", "out_dir": str(tmp_path), "files": []}
    assert tne.mirror(rec, {"tne_root": str(tmp_path / "none")}) is None


def test_mirror_raw_to_original_and_export_to_processed(tmp_path, monkeypatch):
    out = tmp_path / "output"
    (out / "raw" / "2026-12-13").mkdir(parents=True)
    raw = out / "raw" / "2026-12-13" / "JPX株価_1301.json"
    raw.write_text("{}", encoding="utf-8")
    reused = out / "raw" / "2026-12-13" / "JPXクオート_p1.json"
    reused.write_text("[]", encoding="utf-8")
    xlsx = out / "抽出roid君1号_jpxquote_20261213_053000.xlsx"
    xlsx.write_bytes(b"PK")
    root = tmp_path / "T_N_E"
    cfg = {"tne_root": str(root)}
    tne.setup(cfg)
    monkeypatch.setattr(tne, "_settings", lambda: cfg)
    monkeypatch.setattr(manifest, "_out_dir", lambda: str(out))

    job = _job()
    manifest.begin(job)
    manifest.record(str(raw), kind="raw", source="JPX株価", sheet="1301")
    manifest.record(str(xlsx), kind="export", source="jpxquote")
    manifest.note_reused(str(reused))
    manifest.finish(job)

    # フォルダの日付は「取得を始めた日」（＝この試験を動かした日）。固定の日付にすると
    # その日にしか通らない（2026-12-16 に落ちていた）。
    from datetime import date
    day = date.today().isoformat()
    orig = root / "抽出ロイド君out" / "Raw" / f"{day}原本"
    proc = root / "抽出ロイド君out" / "Raw" / f"{day}加工"
    assert (orig / "JPX株価_1301.json").read_text(encoding="utf-8") == "{}"
    assert (orig / "JPXクオート_p1.json").exists()          # 再利用した原本も写す
    assert (proc / xlsx.name).read_bytes() == b"PK"
    assert not (orig / xlsx.name).exists()

    # 仲良し君が読む取得記録（T_N_E の中を指す）
    mdir = root / "抽出ロイド君out" / "manifest"
    [m] = list(mdir.glob("*.json"))
    body = json.loads(m.read_text(encoding="utf-8"))
    assert body["out_dir"] == str(root / "抽出ロイド君out")
    paths = sorted(f["path"] for f in body["files"])
    assert paths == sorted([f"Raw/{day}原本/JPX株価_1301.json", f"Raw/{day}加工/{xlsx.name}"])
    assert any("T_N_E に 3 件を保存" in msg for _lvl, msg in job.logs)


def test_same_name_different_content_is_kept_side_by_side(tmp_path):
    a = tmp_path / "a"
    b = tmp_path / "b"
    a.mkdir()
    b.mkdir()
    (a / "x.csv").write_text("1", encoding="utf-8")
    dest = tmp_path / "dest"
    assert tne.place(str(a / "x.csv"), str(dest)).endswith("x.csv")
    assert tne.place(str(a / "x.csv"), str(dest)).endswith("x.csv")      # 同じ中身は置き直さない
    (b / "x.csv").write_text("22", encoding="utf-8")
    assert tne.place(str(b / "x.csv"), str(dest)).endswith("x_2.csv")
    assert sorted(os.listdir(dest)) == ["x.csv", "x_2.csv"]

# -*- coding: utf-8 -*-
"""受け渡しフォルダ T_N_E（デスクトップ）への保存。

ツールどうしの受け渡しの決まり（2026-12-13 利用者の指定）
  T_N_E/
    抽出ロイド君in   … ほかのツールが抽出ロイド君に渡すものを置く
    抽出ロイド君out  … 抽出ロイド君が出したもの。ほかのツールはここを探しに来る
      Raw/
        YYYY-MM-DD原本 … 取ったままのデータ（output/raw/<日付>/ に保存した原本）
        YYYY-MM-DD加工 … 表にしたもの（output/ の Excel など）と、証券コード付きCSV
    仲良し君in / 仲良し君out / erumein / erumeout … それぞれのツールが作る
  「渡すときは 相手in に置く／取りに行くときは 相手out を探す」。

守ること
  ・**コピーする。移さない。** output/ はこれまでどおり残す。仲良し君は今 output/ を読んでいるので、
    移すと読めなくなる（仲良し君が T_N_E を読むようになっても、output/ は抽出ロイド君の作業場として残る）。
  ・同じ名前のファイルが既にあれば、中身が同じなら何もしない。違えば新しい方で置き換える
    （元は output/ に残っているので失われない）。途中まで書いたファイルを相手に読ませないよう、
    一時ファイルに書いてから置き換える。
  ・コピーに失敗しても取得は止めない（ログに出すだけ）。
  ・何をコピーするかは取得記録（output/manifest/）に載ったファイル。取得記録は毎回出す決まりなので、
    T_N_E に置かれる分も毎回そろう。取得記録そのものも 加工/取得記録/ に置く。

基準フォルダ（既定はデスクトップの T_N_E）は設定 tne_root で変えられる。
環境変数 EDN1_TNE_ROOT があればそれが優先（試験用）。
"""

from __future__ import annotations

import json
import os
import shutil
from datetime import date

TNE_NAME = "T_N_E"
MY_IN = "抽出ロイド君in"
MY_OUT = "抽出ロイド君out"
RAW = "Raw"
ORIGINAL = "原本"
PROCESSED = "加工"
MANIFEST_DIR = "取得記録"
_KIND_TO_FOLDER = {"raw": ORIGINAL, "parsed": PROCESSED, "export": PROCESSED}


# ── 場所 ────────────────────────────────────────────────────────────────
def desktop_dir() -> str:
    """この利用者のデスクトップ。Windows は OneDrive に移されていても正しい場所を返す。"""
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            class GUID(ctypes.Structure):
                _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                            ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

            desktop = GUID(0xB4BFCC3A, 0xDB2C, 0x424C,
                           (ctypes.c_ubyte * 8)(0xB0, 0x29, 0x7F, 0xE9, 0x9A, 0x87, 0xC6, 0x41))
            ptr = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(desktop), 0, None,
                                                          ctypes.byref(ptr)) == 0:
                path = ptr.value
                ctypes.windll.ole32.CoTaskMemFree(ptr)
                if path:
                    return path
        except Exception:
            pass
        base = os.environ.get("USERPROFILE") or os.path.expanduser("~")
        return os.path.join(base, "Desktop")
    return os.path.join(os.path.expanduser("~"), "Desktop")


def _settings() -> dict:
    try:
        from .settings import load_settings
        return load_settings()
    except Exception:
        return {}


def root(cfg: dict | None = None) -> str:
    """T_N_E の場所。環境変数 → 設定 tne_root → デスクトップ/T_N_E の順。"""
    env = os.environ.get("EDN1_TNE_ROOT", "").strip()
    if env:
        return os.path.abspath(env)
    cfg = cfg if cfg is not None else _settings()
    text = str(cfg.get("tne_root") or "").strip().strip('"')
    if text:
        text = os.path.expandvars(os.path.expanduser(text))
        low = text.replace("\\", "/").lower()
        if low.startswith("desktop/") or low == "desktop":       # 「desktop/T_N_E」の書き方も通す
            text = os.path.join(desktop_dir(), text[len("desktop"):].lstrip("/\\"))
        return os.path.abspath(text)
    return os.path.join(desktop_dir(), TNE_NAME)


def enabled(cfg: dict | None = None) -> bool:
    cfg = cfg if cfg is not None else _settings()
    return bool(cfg.get("tne_enabled", True))


def day_folder(kind_folder: str, day: str, base: str | None = None) -> str:
    """Raw/2026-12-13原本 のような日付のフォルダ。"""
    return os.path.join(base or root(), MY_OUT, RAW, f"{day}{kind_folder}")


# ── フォルダを作る（設定画面のボタン） ─────────────────────────────────────
def setup(base: str | None = None) -> dict:
    """T_N_E と 抽出ロイド君in・抽出ロイド君out（と Raw）を作る。既にあるものは触らない。"""
    base = base or root()
    made, had = [], []
    for path in (base, os.path.join(base, MY_IN), os.path.join(base, MY_OUT),
                 os.path.join(base, MY_OUT, RAW)):
        if os.path.isdir(path):
            had.append(path)
        else:
            os.makedirs(path, exist_ok=True)
            made.append(path)
    return {"root": base, "created": made, "existing": had}


def status(cfg: dict | None = None) -> dict:
    cfg = cfg if cfg is not None else _settings()
    base = root(cfg)
    parts = {name: os.path.isdir(os.path.join(base, name)) for name in (MY_IN, MY_OUT)}
    days = []
    raw = os.path.join(base, MY_OUT, RAW)
    if os.path.isdir(raw):
        days = sorted(os.listdir(raw), reverse=True)[:10]
    return {"enabled": enabled(cfg), "root": base, "exists": os.path.isdir(base),
            "folders": parts, "recent": days, "desktop": desktop_dir()}


# ── コピー ───────────────────────────────────────────────────────────────
def _day_of(entry: dict) -> str:
    """原本は output/raw/<日付>/ の日付。それ以外は保存した日。"""
    parts = str(entry.get("path") or "").replace("\\", "/").split("/")
    if len(parts) >= 3 and parts[0] == "raw" and len(parts[1]) == 10 and parts[1][4] == "-":
        return parts[1]
    saved = str(entry.get("saved_at") or "")
    return saved[:10] if len(saved) >= 10 else date.today().isoformat()


def _inner(entry: dict) -> str:
    """日付フォルダの中での置き場（raw/<日付>/ を外した残り。表はファイル名だけ）。"""
    parts = str(entry.get("path") or "").replace("\\", "/").split("/")
    if len(parts) >= 3 and parts[0] == "raw":
        return os.path.join(*parts[2:])
    return parts[-1]


def _same(src: str, dst: str) -> bool:
    try:
        a, b = os.stat(src), os.stat(dst)
    except OSError:
        return False
    return a.st_size == b.st_size and int(a.st_mtime) == int(b.st_mtime)


def _copy(src: str, dst: str) -> bool:
    """dst に置く。同じものが既にあれば False（何もしない）。"""
    if _same(src, dst):
        return False
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + ".tmp_copy"
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)
    return True


def mirror(manifest_path: str, out_dir: str | None = None, base: str | None = None) -> dict:
    """取得記録に載ったファイルを T_N_E の日付フォルダにコピーする。結果の数を返す。"""
    with open(manifest_path, encoding="utf-8") as f:
        rec = json.load(f)
    out_dir = out_dir or rec.get("out_dir") or ""
    base = base or root()
    res = {"copied": 0, "same": 0, "missing": 0, "failed": 0, "folders": set(), "errors": []}
    last_day = None
    for entry in rec.get("files") or []:
        folder = _KIND_TO_FOLDER.get(str(entry.get("kind") or ""))
        if not folder:
            continue
        rel = str(entry.get("path") or "")
        src = rel if os.path.isabs(rel) else os.path.join(out_dir, *rel.split("/"))
        if not os.path.isfile(src):
            res["missing"] += 1
            continue
        day = _day_of(entry)
        dst_dir = day_folder(folder, day, base)
        try:
            if _copy(src, os.path.join(dst_dir, _inner(entry))):
                res["copied"] += 1
            else:
                res["same"] += 1
            res["folders"].add(dst_dir)
            if folder == PROCESSED or last_day is None:
                last_day = day
        except OSError as e:
            res["failed"] += 1
            if len(res["errors"]) < 3:
                res["errors"].append(f"{os.path.basename(src)}: {e}")
    if res["folders"]:
        day = last_day or date.today().isoformat()
        try:
            _copy(manifest_path, os.path.join(day_folder(PROCESSED, day, base), MANIFEST_DIR,
                                              os.path.basename(manifest_path)))
        except OSError as e:
            res["failed"] += 1
            res["errors"].append(f"取得記録: {e}")
    res["folders"] = sorted(res["folders"])
    return res


def after_job(job, manifest_path: str | None) -> dict | None:
    """ジョブの終わりに呼ぶ（runner）。設定でオフなら何もしない。失敗しても取得は止めない。"""
    if not manifest_path:
        return None
    cfg = _settings()
    if not enabled(cfg):
        return None
    try:
        res = mirror(manifest_path, base=root(cfg))
    except Exception as e:
        try:
            job.log("warn", f"T_N_E へのコピーに失敗しました（{e}）。output/ には保存済みです")
        except Exception:
            pass
        return None
    try:
        if res["copied"] or res["same"]:
            where = "、".join(os.path.basename(p) for p in res["folders"][:3])
            job.log("info", f"T_N_E に置きました：{res['copied']}件（同じもの{res['same']}件はそのまま）"
                            f" → {os.path.join(root(cfg), MY_OUT, RAW)}（{where}）")
        if res["failed"]:
            job.log("warn", f"T_N_E へのコピーに {res['failed']}件失敗しました（output/ には保存済み）："
                            + "／".join(res["errors"]))
    except Exception:
        pass
    return res

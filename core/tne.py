# -*- coding: utf-8 -*-
"""T_N_E（3つのツールで共通に使う受け渡しフォルダ）への保存。

決まり（2026-12-13 ユーザー指定）
  デスクトップ/T_N_E/ の下に、ツールごとに「ツール名in」「ツール名out」を置く。
    ・ツールにデータを渡すときは「ツール名in」に置く
    ・ツールのデータを取りに行くときは「ツール名out」を探す
  抽出ロイド君は次の2つに保存する（日付は取得を始めた日）。
    T_N_E/抽出ロイド君out/Raw/2026-12-13原本/  … 抽出したままのデータ（output/raw に入る原本）
    T_N_E/抽出ロイド君out/Raw/2026-12-13加工/  … output に入る表（Excel など）
  仲良し君が今までどおり取得記録で選べるように、T_N_E/抽出ロイド君out/manifest/ にも
  取得記録を書く（パスは T_N_E/抽出ロイド君out からの相対パス）。

動き
  ・設定「T_N_E に保存する」（tne_enabled、既定オン）がオンで、T_N_E のフォルダがあるときだけ保存する。
    T_N_E が無い PC では今までと何も変わらない。
  ・「セット」（画面のボタン・python cli.py tne-setup）で T_N_E と このツールのフォルダを作る。
    T_N_E がもうあれば、その中に足りないフォルダだけを作る。
  ・T_N_E の場所は設定「T_N_E の場所」（tne_root）で変えられる。空ならデスクトップの T_N_E。
  ・output/ の中身はそのまま残す（原本の再利用・重複防止は output/raw を見ているため）。
    T_N_E へは写しを置く。同じドライブならハードリンクにするのでディスクは増えない。
  ・保存に失敗しても抽出そのものは止めない（理念3）。
"""

from __future__ import annotations

import json
import os
import shutil

from .settings import BASE_DIR, HOME_DIR

TOOL = "抽出ロイド君"
ROOT_NAME = "T_N_E"
IN_DIR = f"{TOOL}in"
OUT_DIR = f"{TOOL}out"
RAW = "Raw"
ORIGINAL = "原本"
PROCESSED = "加工"

# デスクトップの候補（Windows の OneDrive に移されたデスクトップ・日本語名も見る）
_DESKTOPS = ("~/Desktop", "~/OneDrive/Desktop", "~/OneDrive/デスクトップ", "~/デスクトップ")
if HOME_DIR != BASE_DIR:             # テストの中では、本物のデスクトップに置かない
    _DESKTOPS = (os.path.join(HOME_DIR, "desktop"),)


def _settings() -> dict:
    try:
        from .settings import load_settings
        return load_settings()
    except Exception:
        return {}


def desktop() -> str:
    """デスクトップのフォルダ。T_N_E がある方を優先し、無ければ最初に見つかったもの。"""
    cands = [os.path.expanduser(p) for p in _DESKTOPS]
    for d in cands:
        if os.path.isdir(os.path.join(d, ROOT_NAME)):
            return d
    for d in cands:
        if os.path.isdir(d):
            return d
    return cands[0]


def root(cfg: dict | None = None) -> str:
    """T_N_E の場所。設定 tne_root があればそれ（~ 可）、無ければデスクトップの T_N_E。"""
    cfg = _settings() if cfg is None else cfg
    v = str(cfg.get("tne_root") or "").strip().strip('"')
    if v:
        return os.path.abspath(os.path.expanduser(v))
    return os.path.join(desktop(), ROOT_NAME)


def enabled(cfg: dict | None = None) -> bool:
    cfg = _settings() if cfg is None else cfg
    v = cfg.get("tne_enabled", True)
    return not (v is False or str(v).lower() in ("false", "0", "no", "off"))


def active(cfg: dict | None = None) -> str | None:
    """保存先の T_N_E（オンで、フォルダがあるとき）。使わないなら None。"""
    cfg = _settings() if cfg is None else cfg
    if not enabled(cfg):
        return None
    r = root(cfg)
    return r if os.path.isdir(r) else None


def out_root(cfg: dict | None = None) -> str:
    return os.path.join(root(cfg), OUT_DIR)


def day_dir(day: str, kind: str, cfg: dict | None = None) -> str:
    """T_N_E/抽出ロイド君out/Raw/<日付><原本|加工>"""
    return os.path.join(out_root(cfg), RAW, f"{day}{kind}")


def setup(cfg: dict | None = None) -> dict:
    """「セット」。T_N_E とこのツールのフォルダを作る（あるものはそのまま）。"""
    cfg = _settings() if cfg is None else cfg
    r = root(cfg)
    existed = os.path.isdir(r)
    made = []
    for d in (r, os.path.join(r, IN_DIR), os.path.join(r, OUT_DIR), os.path.join(r, OUT_DIR, RAW)):
        if not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
            made.append(d)
    return {"root": r, "root_existed": existed, "made": made,
            "in": os.path.join(r, IN_DIR), "out": os.path.join(r, OUT_DIR),
            "enabled": enabled(cfg)}


def _same(a: str, b: str) -> bool:
    try:
        sa, sb = os.stat(a), os.stat(b)
    except OSError:
        return False
    if os.path.samefile(a, b):
        return True
    if sa.st_size != sb.st_size:
        return False
    with open(a, "rb") as fa, open(b, "rb") as fb:
        while True:
            x, y = fa.read(1 << 20), fb.read(1 << 20)
            if x != y:
                return False
            if not x:
                return True


def place(src: str, dest_dir: str) -> str | None:
    """src を dest_dir に置く（同じ中身ならそのまま、違う中身の同名があれば _2, _3 … を付ける）。
    同じドライブならハードリンク、だめならコピー。置いた場所を返す。"""
    if not os.path.isfile(src):
        return None
    os.makedirs(dest_dir, exist_ok=True)
    name = os.path.basename(src)
    stem, ext = os.path.splitext(name)
    dst = os.path.join(dest_dir, name)
    n = 1
    while os.path.exists(dst):
        if _same(src, dst):
            return dst
        n += 1
        dst = os.path.join(dest_dir, f"{stem}_{n}{ext}")
    tmp = dst + ".tmp"
    try:
        os.link(src, dst)
        return dst
    except OSError:
        pass
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)
    return dst


def _index_row(rec: dict, src: str, dst: str, out: str) -> dict:
    from datetime import datetime

    from . import marketdate
    name = os.path.basename(dst)
    with open(src, "rb") as f:
        day, how = marketdate.find(name=name, raw=f.read())
    saved = datetime.fromtimestamp(os.path.getmtime(src)).isoformat(timespec="seconds")
    return {"path": os.path.relpath(dst, out).replace(os.sep, "/"), "kind": "raw", "sheet": "",
            "saved_at": saved, "mode": rec.get("mode"), "market_date": day, "market_date_from": how}


def mirror(rec: dict, cfg: dict | None = None) -> dict | None:
    """1回の実行（取得記録 rec）で保存したファイルを T_N_E に置く。

    raw・parsed → Raw/<日付>原本、export → Raw/<日付>加工。<日付> は取得を始めた日。
    T_N_E/抽出ロイド君out/manifest/ に、T_N_E の中を指す取得記録も書く。
    """
    cfg = _settings() if cfg is None else cfg
    r = active(cfg)
    if not r or not rec:
        return None
    day = str(rec.get("started_at") or "")[:10]
    if len(day) != 10:
        from datetime import date
        day = date.today().isoformat()
    out = os.path.join(r, OUT_DIR)
    base = os.path.abspath(str(rec.get("out_dir") or ""))
    placed, files, errors = 0, [], []
    reused = []                    # 取得記録に載せない写しも、相場日の一覧には載せる

    def _src(p: str) -> str:
        return p if os.path.isabs(p) else os.path.join(base, p.replace("/", os.sep))

    entries = list(rec.get("files") or [])
    # 原本を再利用した（通信しなかった）ファイルも、その実行で使ったので写す。取得記録には載せない
    extra = [{"path": p, "kind": "raw", "_reused_only": True} for p in (rec.get("_reused") or [])]
    seen = set()
    for f in entries + extra:
        path = str(f.get("path") or "")
        if not path:
            continue
        src = _src(path)
        key = os.path.abspath(src)
        if key in seen:
            continue
        seen.add(key)
        kind = PROCESSED if f.get("kind") == "export" else ORIGINAL
        try:
            dst = place(src, os.path.join(out, RAW, f"{day}{kind}"))
        except Exception as e:  # noqa: BLE001  写しの失敗で抽出は止めない
            errors.append(f"{os.path.basename(src)}: {e}")
            continue
        if not dst:
            continue
        placed += 1
        if f.get("_reused_only"):
            reused.append(_index_row(rec, src, dst, out))
        else:
            g = dict(f)
            g["path"] = os.path.relpath(dst, out).replace(os.sep, "/")
            g["original_path"] = path
            files.append(g)

    note = None
    try:
        d = os.path.join(out, "manifest")
        os.makedirs(d, exist_ok=True)
        stamp = str(rec.get("started_at") or "").replace("-", "").replace(":", "").replace("T", "_")
        body = {k: v for k, v in rec.items() if not str(k).startswith("_")}
        body.update(out_dir=out, files=files, tne_day=day)
        note = os.path.join(d, f"{stamp}_{rec.get('mode')}.json")
        tmp = note + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(body, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, note)
    except Exception as e:  # noqa: BLE001
        errors.append(f"取得記録: {e}")
    try:                                        # 「何日の相場か」の一覧も、日付のフォルダごとに置く
        from . import marketdate
        errors += marketdate.write_all(out, reused + files)
    except Exception as e:  # noqa: BLE001
        errors.append(f"相場日の一覧: {e}")
    return {"root": r, "day": day, "placed": placed,
            "original": os.path.join(out, RAW, f"{day}{ORIGINAL}"),
            "processed": os.path.join(out, RAW, f"{day}{PROCESSED}"),
            "manifest": note, "errors": errors}

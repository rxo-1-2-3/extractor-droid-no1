# -*- coding: utf-8 -*-
"""原本キャッシュ。理念4（同じものを二度取らない）を全モードで効かせる。

考え方
  ・抽出は取った生データ（JSON/HTML）を output/raw/<日付>/ に必ず残している（理念3）。
    同じ日に同じものをもう一度取ろうとしたとき、そこに原本があるなら通信しない。
  ・したがって「2回目の実行はほぼ0秒」になる。1.5秒ルールを一切触らずに速くなる唯一の道。
  ・日付が変われば中身も変わるので、既定では当日ぶんだけ使う（max_age_days=0）。
    過去分も使いたいときは設定で日数を伸ばす。

安全側の決まり
  ・空ファイル・読めないファイルは「無い」とみなして普通に取りに行く。
  ・「該当なし」で保存された原本は使わない（後から復活した銘柄を取り逃がすため）。
  ・使ったら必ず log に出す。黙って古いデータを返すことはしない。
"""

from __future__ import annotations

import os
from datetime import date, timedelta

from .settings import RAW_DIR
from .utils import clean_file_stem, safe_sheet_name


def enabled(opts) -> bool:
    """既定で有効。設定で切れる。"""
    v = (opts or {}).get("reuse_raw", True)
    return not (v is False or str(v).lower() in ("false", "0", "no", "off"))


def max_age_days(opts) -> int:
    """何日前の原本まで使うか。0＝当日のみ。負や読めない値は0。"""
    try:
        n = int((opts or {}).get("reuse_raw_days", 0) or 0)
    except Exception:
        n = 0
    return max(n, 0)


def _dir_for(on) -> str:
    return os.path.join(RAW_DIR, on)


def find(source, sheet, ext, opts=None, on=None):
    """使える原本のパスを返す。無ければ None。

    source/sheet/ext は bulk._save_raw と同じ組み立て（接頭辞_シート名.拡張子）。
    _save_raw は内容が違う版を `__HHMMSS_ハッシュ` 付きで併存させるので、
    素の名前と版のうち、その日のいちばん新しいもの（更新時刻）を拾う。
    以前は素の名前があればそれ（その日の最初の版）を返していた。同じ日に取り直すと
    （例：大引け後の JPX株価情報）、あとから読むモードが朝の値を読んでいた。
    """
    if opts is not None and not enabled(opts):
        return None
    days = max_age_days(opts) if opts is not None else 0
    # 保存側（bulk._save_raw）と同じ名前の作り方にそろえる。
    # ここがずれると、原本があるのに見つからず毎回取りに行くことになる。
    base = clean_file_stem(f"{source}_{safe_sheet_name(sheet)}", ext)
    today = date.fromisoformat(on) if on else date.today()
    for back in range(days + 1):
        d = _dir_for((today - timedelta(days=back)).isoformat())
        if not os.path.isdir(d):
            continue
        cands = [os.path.join(d, base + ext)] + [
            os.path.join(d, n) for n in os.listdir(d)
            if n.startswith(base + "__") and n.endswith(ext)]
        cands = [p for p in cands if os.path.isfile(p) and os.path.getsize(p) > 0]
        if cands:
            # 同じ時刻なら素の名前を先にする（並びが毎回ぶれないように）
            return max(cands, key=lambda p: (os.path.getmtime(p), "__" not in os.path.basename(p)))
    return None


def _note_reused(path) -> None:
    """再利用した原本を T_N_E への写しの対象にする（core/tne.py）。失敗しても何もしない。"""
    try:
        from . import manifest
        manifest.note_reused(path)
    except Exception:
        pass


def load(source, sheet, ext, opts=None, on=None):
    """原本の中身（bytes）を返す。無ければ None。"""
    path = find(source, sheet, ext, opts=opts, on=on)
    if not path:
        return None
    try:
        with open(path, "rb") as f:
            raw = f.read()
        if raw:
            _note_reused(path)
        return raw or None
    except Exception:
        return None


def find_any(source, sheet, ext, opts=None):
    """日付を問わず、いちばん新しい原本のパス。**中身が変わらないもの専用**
    （過去の半期アーカイブなど）。無ければ None。"""
    if opts is not None and not enabled(opts):
        return None
    if not os.path.isdir(RAW_DIR):
        return None
    days = sorted((n for n in os.listdir(RAW_DIR)
                   if os.path.isdir(os.path.join(RAW_DIR, n))), reverse=True)
    for d in days:
        try:
            on = date.fromisoformat(d)
        except ValueError:
            continue
        p = find(source, sheet, ext, opts={"reuse_raw_days": 0}, on=on.isoformat())
        if p:
            return p
    return None


def load_any(source, sheet, ext, opts=None):
    """find_any の中身（bytes）。無ければ None。"""
    path = find_any(source, sheet, ext, opts=opts)
    if not path:
        return None
    try:
        with open(path, "rb") as f:
            return f.read() or None
    except Exception:
        return None


class Counter:
    """キャッシュを何件使ったかを数えて、終わりにログへ出すための器。"""

    def __init__(self, label=""):
        self.label = label
        self.hits = 0
        self.fetched = 0
        self.saved_seconds = 0.0

    def hit(self, sleep=0.0):
        self.hits += 1
        self.saved_seconds += max(float(sleep or 0.0), 0.0)

    def miss(self):
        self.fetched += 1

    @property
    def total(self):
        return self.hits + self.fetched

    def note(self) -> str:
        """ログ1行。使っていなければ空文字。"""
        if not self.hits:
            return ""
        m, s = divmod(int(self.saved_seconds), 60)
        saved = f"{m}分{s:02d}秒" if m else f"{s}秒"
        head = f"{self.label}：" if self.label else ""
        return (f"{head}原本の再利用で {self.hits}件は通信しませんでした"
                f"（取得 {self.fetched}件／短縮 約{saved}）")

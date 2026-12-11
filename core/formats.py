# -*- coding: utf-8 -*-
"""原本の形式（PDF・xlsx・xls・CSV・JSON・HTML）で取得対象を絞る。

これまで絞り込みは「項目名」単位だけだった（core/fields.py は列、
bulk の include はシート名）。だが実際には
「PDFだけ欲しい」「CSVだけ取れば足りる」「この1本だけ試したい」
という選び方をしたいことが多い。ここは形式での絞り込みを足す。

形式はどこから決まるか
  取得先の定義リストが形式ごとに分かれているので、そこから導く。
  手で表を持つと、定義が増えたときに必ずずれるので持たない。

    jpxsources.JPX_PDF_TARGETS      → pdf
    jpxsources.JPX_HTML_TARGETS     → html
    jpxsources.JPX_JS_TARGETS       → html（JSで描くページ）
    jpxsources.JPX_JSON_FILE_TARGETS→ json
    jpxsources.JPX_FILE_TARGETS     → pattern から（\\.xlsx?$ なら xlsx と xls の両方）
    jpxsources.JSDA_FILE_TARGETS    → pattern から
    bulk.JAX_CSV_TARGETS            → csv
    bulk.JAX_FILES                  → xlsx
    JAX_株式相場表                   → pdf
    Japannext_権利処理お知らせ        → csv/pdf（一覧はCSV、原本はPDF）
    bulk.JPTS_MASTER                → json
    bulk.JPTS_CSV / JPTS_DATED_CSV  → csv
    bulk.JPTS_DATED_XLSX            → xlsx
    bulk.JPTS_INFO_JS               → json（.js の中のJS配列）
    bulk.EXSTATS_TARGETS            → url から（既定 html）

  `\\.xlsx?$` のように「xlsx でも xls でもよい」という定義があるので、
  1項目が複数の形式を持つことがある。その場合はどちらを選んでも当たる。

実際に保存されるときの拡張子は取得先のファイル次第で、実行時に決まるものも
ある（jpx はURLの拡張子をそのまま使う）。なのでここで分かるのは
「どの形式で来るはずか」であって、保存後の拡張子そのものではない。
"""

from __future__ import annotations

import re

FORMATS = ("pdf", "xlsx", "xls", "csv", "json", "html")
FORMAT_JP = {
    "pdf": "PDF", "xlsx": "Excel (.xlsx)", "xls": "Excel (.xls)",
    "csv": "CSV", "json": "JSON", "html": "HTMLページ",
}
# 設定のキー。{モード: ["csv", "xlsx"]} の形で持つ。空＝全部。
OPT_KEY = "formats"


def from_text(text):
    """URLやファイル名の形から、来るはずの形式を読む。

    `\\.xlsx?$` は xlsx と xls の両方に当たるので、両方返す。
    """
    s = str(text or "")
    out = set()
    if re.search(r"xlsx\?", s):
        out |= {"xlsx", "xls"}
    elif re.search(r"\.xlsx", s, re.I):
        out.add("xlsx")
    elif re.search(r"\.xls", s, re.I):
        out.add("xls")
    for ext in ("csv", "pdf", "json"):
        if re.search(rf"\.{ext}", s, re.I):
            out.add(ext)
    if re.search(r"\.html?", s, re.I):
        out.add("html")
    return out


def _add(table, sheet, exts):
    if sheet and exts:
        table.setdefault(str(sheet), set()).update(exts)


def catalog():
    """{モード: {項目名: {形式, …}}} を定義から組み立てる。"""
    from . import bulk
    from . import jpxsources as J

    jpx = {}
    for t in J.JPX_PDF_TARGETS:
        _add(jpx, t.get("sheet"), {"pdf"})
    for t in J.JPX_HTML_TARGETS:
        _add(jpx, t.get("sheet"), {"html"})
    for t in J.JPX_JS_TARGETS:
        _add(jpx, t.get("sheet"), {"html"})
    for t in J.JPX_JSON_FILE_TARGETS:
        _add(jpx, t.get("sheet"), {"json"})
    for t in J.JPX_FILE_TARGETS:
        _add(jpx, t.get("sheet"), from_text(t.get("pattern")) or {"xlsx", "xls"})
    for t in J.JSDA_FILE_TARGETS:
        _add(jpx, t.get("sheet"), from_text(t.get("pattern")) or {"xlsx", "xls"})

    jax = {}
    for name, *_rest in bulk.JAX_CSV_TARGETS:
        _add(jax, name, {"csv"})
    for name, _tpl in bulk.JAX_FILES:
        _add(jax, name, {"xlsx"})
    _add(jax, "JAX_株式相場表", {"pdf"})      # 銘柄別の四本値はPDFのみ
    for name, *_rest in bulk.JAX_API_LISTS:
        _add(jax, name, {"json"})               # サイトの裏のAPI
    _add(jax, "JAX_相場表一覧", {"json"})

    jpts = {}
    for name, _u in bulk.JPTS_MASTER:
        _add(jpts, name, {"json"})
    for name, _u in bulk.JPTS_CSV:
        _add(jpts, name, {"csv"})
    for name, _t in bulk.JPTS_DATED_CSV:
        _add(jpts, name, {"csv"})
    for name, _t in bulk.JPTS_DATED_XLSX:
        _add(jpts, name, {"xlsx"})
    for name, _u in getattr(bulk, "JPTS_INFO_JS", []):
        _add(jpts, name, {"json"})      # 中身はJSの配列。扱いはJSON寄り
    # 権利処理お知らせは一覧（日付・表題・URL）なのでCSV向き。原本はPDFで残す
    _add(jpts, getattr(bulk, "JPTS_NOTICE_SHEET", ""), {"csv", "pdf"})

    exstats = {}
    for t in bulk.EXSTATS_TARGETS:
        _add(exstats, t.get("sheet"), from_text(t.get("url")) or {"html"})

    out = {"jpx": jpx, "jax": jax, "jpts": jpts, "exstats": exstats}
    # 項目一覧はあるが形式が分からないモード（regional など）は、
    # 画面に空の絞り込みを出さないよう入れない。
    return {k: v for k, v in out.items() if v}


def formats_of(mode, sheet):
    """その項目が持つ形式。分からなければ空集合。"""
    return set(catalog().get(str(mode), {}).get(str(sheet), set()))


def available(mode):
    """そのモードで選べる形式を、FORMATS の順で返す。"""
    seen = set()
    for exts in catalog().get(str(mode), {}).values():
        seen |= exts
    return [f for f in FORMATS if f in seen]


def counts(mode):
    """{形式: 項目数}。画面に「CSV 11件」と出すため。"""
    table = catalog().get(str(mode), {})
    return {f: sum(1 for exts in table.values() if f in exts) for f in available(mode)}


def chosen(opts, mode):
    """選ばれている形式。未指定・空・全選択なら None（＝絞らない）。"""
    raw = (opts or {}).get(OPT_KEY) or {}
    if not isinstance(raw, dict):
        return None
    want = raw.get(str(mode))
    if not want:
        return None
    want = {str(f).strip().lower().lstrip(".") for f in want if str(f).strip()}
    want = {f for f in want if f in FORMATS}
    if not want:
        return None
    # 全部選んだ状態は「絞らない」と同じ。余計な判定を挟まない。
    if want >= set(available(mode)):
        return None
    return want


def allows(opts, mode, sheet):
    """その項目を取るか。形式が分からない項目は落とさない。

    形式の表に無い項目を黙って外すと、定義が増えたときに
    「増やしたのに取れない」ことになるので、分からないものは通す。
    """
    want = chosen(opts, mode)
    if want is None:
        return True
    exts = formats_of(mode, sheet)
    if not exts:
        return True
    return bool(exts & want)


def describe(opts, mode):
    """画面やログに出す一行。絞っていなければ空文字。"""
    want = chosen(opts, mode)
    if not want:
        return ""
    names = [FORMAT_JP[f] for f in FORMATS if f in want]
    table = catalog().get(str(mode), {})
    n = sum(1 for s in table if allows(opts, mode, s))
    return f"形式を {'・'.join(names)} に絞る（{n}/{len(table)}項目）"


def validate(value):
    """設定として保存できる形に整える。おかしければ ValueError。"""
    if value in (None, "", [], {}):
        return {}
    if not isinstance(value, dict):
        raise ValueError("formats: {モード: [形式, …]} の形で指定してください")
    from .settings import MODES
    out = {}
    for mode, want in value.items():
        if mode not in MODES:
            raise ValueError(f"formats: 知らないモードです（{mode}）")
        if isinstance(want, str):
            want = [want]
        if not isinstance(want, (list, tuple, set)):
            raise ValueError(f"formats: {mode} は形式の一覧で指定してください")
        picked = []
        for f in want:
            key = str(f).strip().lower().lstrip(".")
            if key == "htm":
                key = "html"
            if key not in FORMATS:
                raise ValueError(f"formats: 知らない形式です（{f}）。"
                                 f"選べるのは {'・'.join(FORMATS)}")
            if key not in picked:
                picked.append(key)
        if picked:
            out[mode] = [f for f in FORMATS if f in picked]
    return out

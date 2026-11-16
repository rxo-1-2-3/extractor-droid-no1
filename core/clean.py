"""HTML由来の統計表を機械可読に整形する（取引所HTML統計・JPX HTML表で共通利用）。

公表資料の表は「取扱実績はありません。」等の空疎な行、全角空白、セル結合由来の
[merged] マーカー、数値の指数表記（4.58409e+10）などがそのまま入りがちで、
統計分析やDB格納を阻害する。ここで保守的にクレンジングする（データは壊さない）。
理念：純粋なローカル整形・外部送信なし。
"""
from __future__ import annotations

import re

import pandas as pd

# 中身が無いとみなすセル（行まるごとこれだけなら捨てる）
_JUNK = {"", "-", "–", "—", "―", "ー", ".", "nan", "NaN", "None", "null",
         "[merged]", "該当なし", "取扱実績はありません", "取扱実績はありません。",
         "実績なし", "―円", "－"}

_SCI = re.compile(r"^[+-]?\d+(?:\.\d+)?[eE][+-]?\d+$")


def _norm_cell(x):
    s = str(x).replace("　", " ").strip()           # 全角空白→半角, 前後空白除去
    s = s.replace("[merged]", "").strip()                # セル結合マーカー除去
    s = re.sub(r"\s+", " ", s)                           # 連続空白を1つに
    return s


def _plain_number(s):
    """純粋な数値セルだけ整形：指数表記→通常表記、カンマ桁区切りは維持しない数値のみ対象。"""
    if _SCI.match(s):
        try:
            f = float(s)
            return str(int(f)) if f == int(f) else repr(f)
        except Exception:
            return s
    return s


def best_html_table(raw):
    """HTML（.xls/.xlsxの拡張子で配信されるHTMLページ等）から“データらしい表”を1つ選ぶ。
    メタ情報・ナビゲーション等のノイズ表は除外し、コード/数値を多く含む表を優先。無ければ None。
    福証のように実体がHTMLの配布に対し、read_html が拾う無関係な表を避けるのが目的。"""
    import io
    import pandas as pd
    enc = "utf-8"                                         # charsetメタを見て正しくデコード（福証はcp932等）
    m = re.search(rb'charset=["\']?([\w\-]+)', raw[:4096], re.I)
    if m:
        enc = m.group(1).decode("ascii", "ignore") or "utf-8"
    try:
        text = raw.decode(enc, "replace")
    except (LookupError, Exception):
        text = raw.decode("utf-8", "replace")
    try:
        tables = pd.read_html(io.StringIO(text))
    except Exception:
        return None
    num = re.compile(r"^\s*[-+]?[\d,]+(?:\.\d+)?\s*$")
    code = re.compile(r"^\s*\d{3}[0-9A-Za-z]\s*$")
    best, best_s = None, 0
    for t in tables:
        if t.shape[1] < 2 or len(t) < 2:
            continue
        flat = " ".join(map(str, list(t.columns)[:30])).lower()
        if "<meta" in flat or "content=" in flat or "keywords" in flat or flat.count("<") > 2:
            continue                                     # メタ/ナビ等のHTMLノイズ表は除外
        s = t.astype(str)
        numeric = int(s.apply(lambda c: c.str.match(num).sum()).sum())
        codeish = int(s.apply(lambda c: c.str.match(code).sum()).sum())
        score = len(t) * t.shape[1] + numeric + codeish * 5
        if score > best_s:
            best_s, best = score, s
    return best


def clean_table(df):
    """read_html 由来の表を保守的に整形して返す。列・行の意味は変えない。"""
    if df is None or len(df) == 0:
        return df
    try:
        df = df.apply(lambda col: col.map(_norm_cell))
        df = df.apply(lambda col: col.map(_plain_number))
        # 中身が全てJUNKの行を落とす（空疎な「取扱実績はありません。」行など）
        junk_row = df.apply(lambda r: all((str(v) in _JUNK) for v in r), axis=1)
        df = df[~junk_row]
        # 中身が全てJUNKの列を落とす
        keep = [c for c in df.columns if not df[c].map(lambda v: str(v) in _JUNK).all()]
        if keep:
            df = df[keep]
        return df.reset_index(drop=True)
    except Exception:
        return df                                        # 整形で壊すより素のまま返す

# -*- coding: utf-8 -*-
"""2段見出しの配布Excelを、1行の列名にほどく。

なぜ要るか
  信用残高系の配布Excelは、タイトル行のあとに見出しが**2行**ある。
  上の行が大きな括り（合計 Total / 売残高 …）、下の行が中身（売残高 / 前日比 …）で、
  しかも横に結合されているので、上の行は先頭の1セルにしか値が入っていない。

      行3: 銘柄 | コード | ISIN |      | 合計 Total |        |        |
      行4:      |        |      |      | 売残高     | 前日比  | 買残高  |

  そのまま読むと見出しが見つからず、列名が 0,1,2… になる。
  台帳では JAX 8,449行・ODX 8,442行・Japannext 8,393行の計25,284行が
  この形で、コード列も認識されず横結合に乗っていなかった。

ここでやること
  上の行を右へ引き伸ばして（結合をほどいて）、下の行とつないで
  「合計_売残高」「合計_前日比」のような1行の列名にする。

**元の表は書き換えない。** 整えた表を別に返すだけ（呼ぶ側が別シートとして足す）。
名前や列を変えると仲良し君が読めなくなるため。
"""
from __future__ import annotations

import re

# 日本語と英語が1セルに改行で入っている（「売残高\nOutstanding Sales」）。
# 列名は日本語側だけ使う。英語まで入れると長くて読めない。
_JA = re.compile(r"[぀-ヿ一-鿿]")
_SPACES = re.compile(r"[　\s]+")


def clean_label(v):
    """セルの文字を列名向けに整える。

    ・改行で分かれた日本語／英語は日本語側を採る
    ・全角空白（銘　　柄）を詰める
    ・前後の空白と記号を落とす
    """
    t = "" if v is None else str(v)
    if t.strip().lower() in ("nan", "none", ""):
        return ""
    parts = [p.strip() for p in t.split("\n") if p.strip()]
    if not parts:
        return ""
    ja = [p for p in parts if _JA.search(p)]
    pick = ja[0] if ja else parts[0]
    pick = _drop_english_tail(pick)
    return _SPACES.sub("", pick).strip(" :：-_")


def _drop_english_tail(text):
    """「合計 Total」「売残高 Outstanding Sales」の英語側を落とす。

    改行ではなく空白で区切って併記しているセルがある。空白を詰めるだけだと
    「合計Total」になって読みにくいので、日本語が入っている語までで切る。
    日本語が1語も無ければそのまま返す（英語だけの見出しは残す）。
    """
    words = text.split()
    if len(words) <= 1 or not any(_JA.search(w) for w in words):
        return text
    keep = []
    for w in words:
        if _JA.search(w):
            keep.append(w)
        elif keep:
            break                      # 日本語のあとに来た英語で打ち切り
        else:
            keep.append(w)             # 先頭が英語（単位など）なら残す
    return " ".join(keep)


_NUMERIC = re.compile(r"^[\d,.\u2212/%()-]+$")


def _cells(row):
    return [clean_label(v) for v in row]


def _looks_like_header(row):
    """見出し行らしいか。

    決め手は2つ。
      ・半分近くは埋まっている（タイトル行は1セルしか埋まっていない）
      ・数字のセルが少ない（データ行は数字だらけ）
    中身の行（極洋, 13010, JP3257200000, 株数, 0, 0, 200）を見出しと取り違えると
    表が1行ずれるので、数字の割合で切る。
    """
    cells = _cells(row)
    filled = [c for c in cells if c]
    if not filled or len(filled) / max(1, len(cells)) < 0.4:
        return False
    nums = sum(1 for c in filled if _NUMERIC.fullmatch(c))
    return nums / len(filled) <= 0.3


def _merged_above(top, sub):
    """上の行が結合されている跡があるか。

    上が空で下に値がある列があれば、上の行は横に結合されている＝2段見出し。
    中身の行が2行続いただけのものを2段見出しと取り違えないための印。
    """
    a, b = _cells(top), _cells(sub)
    return any((not a[i]) and b[i] for i in range(min(len(a), len(b))))


def find_header_rows(df, look=12):
    """見出しの行を返す。[上, 下] か [行] か []。

    上から順に見て、最初に見つかった見出しらしい行を使う。
    見出しはデータより上にあるので、最初のものでよい。
    """
    limit = min(look, len(df))
    for i in range(limit):
        if not _looks_like_header(df.iloc[i]):
            continue
        if (i + 1 < limit and _looks_like_header(df.iloc[i + 1])
                and _merged_above(df.iloc[i], df.iloc[i + 1])):
            return [i, i + 1]
        return [i]
    return []


def build_names(df, rows):
    """見出しの行から1行ぶんの列名を作る。上の行は右へ引き伸ばす。"""
    if not rows:
        return []
    if len(rows) == 1:
        top = [""] * len(df.columns)
        sub = [clean_label(v) for v in df.iloc[rows[0]]]
    else:
        top = [clean_label(v) for v in df.iloc[rows[0]]]
        sub = [clean_label(v) for v in df.iloc[rows[1]]]
        # 結合をほどく：上の行の値を、次の値が来るまで右へ引き伸ばす
        carry = ""
        for i, v in enumerate(top):
            if v:
                carry = v
            elif sub[i]:
                top[i] = carry
            else:
                carry = ""
    names, used = [], {}
    for i in range(len(df.columns)):
        a = top[i] if i < len(top) else ""
        b = sub[i] if i < len(sub) else ""
        name = f"{a}_{b}" if a and b and a != b else (b or a or f"列{i + 1}")
        n = used.get(name, 0)
        used[name] = n + 1
        names.append(name if n == 0 else f"{name}_{n + 1}")
    return names


def unfold(df, look=12):
    """2段見出しをほどいた表を返す。ほどけなければ None。

    元の df は書き換えない（コピーを返す）。
    """
    import pandas as pd
    if df is None or df.empty or len(df.columns) < 2:
        return None
    rows = find_header_rows(df, look=look)
    if not rows:
        return None
    names = build_names(df, rows)
    if not names:
        return None
    body = df.iloc[rows[-1] + 1:].copy()
    body.columns = names
    # 全部空の行と、全部空の列を落とす
    body = body.dropna(how="all")
    body = body.loc[:, [c for c in body.columns
                        if not body[c].isna().all()]]
    body = body.reset_index(drop=True)
    if body.empty:
        return None
    return body.astype(str).replace({"nan": "", "None": ""}) if isinstance(
        body, pd.DataFrame) else None


TIDY_SUFFIX = "_整形"


def tidy_name(sheet, used=None):
    """整えた版のシート名。元の名前は残し、別シートとして足す。

    Excelのシート名は31文字まで。長い名前は safe_sheet_name が詰める。
    """
    from .utils import safe_sheet_name
    return safe_sheet_name(f"{sheet}{TIDY_SUFFIX}", used)

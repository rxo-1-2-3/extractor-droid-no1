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
    if _year_row(filled):
        return True
    nums = sum(1 for c in filled if _NUMERIC.fullmatch(c))
    return nums / len(filled) <= 0.3


_YEAR = re.compile(r"^(19|20)\d\d(\.0)?$")


def _year_row(filled):
    """「年度 / 2022 / 2023 / 2024」のように、先頭が年の見出しで残りが年の行。
    数字だらけでも見出し（福証の株式分布状況。2026-12-15 の台帳で見出しが取れていなかった）。"""
    if len(filled) < 3 or not re.search(r"(年|Year|year)", filled[0]):
        return False
    rest = filled[1:]
    return sum(1 for c in rest if _YEAR.match(c)) >= max(2, int(len(rest) * 0.8))


def _merged_above(top, sub):
    """上の行が結合されている跡があるか。

    上が空で下に値がある列があれば、上の行は横に結合されている＝2段見出し。
    中身の行が2行続いただけのものを2段見出しと取り違えないための印。
    """
    a, b = _cells(top), _cells(sub)
    return any((not a[i]) and b[i] for i in range(min(len(a), len(b))))


def _filled(row):
    return sum(1 for c in _cells(row) if c)


def _few_numbers(row):
    """数字のセルが少ないか。埋まり具合は見ない（上の段は結合で疎になる）。"""
    filled = [c for c in _cells(row) if c]
    if not filled:
        return False
    nums = sum(1 for c in filled if _NUMERIC.fullmatch(c))
    return nums / len(filled) <= 0.3


def find_header_rows(df, look=12):
    """見出しの行を返す。[上, 下] か [行] か []。

    まず**下の段**（文字が詰まっている行）を見つけ、そのすぐ上を見る。
    上の段は横に結合されていて疎なので、埋まり具合で探すと見つからない
    （ODXの信用残高は16列中4つしか埋まっていなかった）。
    """
    limit = min(look, len(df))
    for i in range(limit):
        if not _looks_like_header(df.iloc[i]):
            continue
        # すぐ上が「数字が少なく」「結合の跡がある」なら2段見出し。
        # ただし上の行が1セルだけ（「(単位：株、百万円)」のような注記）なら見出しではない。
        # 日証協の貸借・ODXの日々公表で、注記の行を上段と取り違えて1行ずれていた
        if i >= 1 and _filled(df.iloc[i - 1]) >= 2 and _few_numbers(df.iloc[i - 1]) \
                and _merged_above(df.iloc[i - 1], df.iloc[i]):
            return [i - 1, i]
        # 逆に、下の行が上の続きという形（上が詰まっている）もある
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
        if re.fullmatch(r"(19|20)\d\d\.0", name):          # 年の見出し 2022.0 → 2022
            name = name[:-2]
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
    body.columns = tidy_columns(body.columns)
    # 数の列はカンマを外して数にする。コードは数にしない（先頭の0が消える）。
    for c in numeric_columns(body, skip=is_code_column):
        body[c] = [to_number(v) for v in body[c]]
    return body


_CODE_COL = re.compile(r"(証券コード|銘柄コード|^コード|_コード|ｺｰﾄﾞ|"
                       r"\bcode\b|localcode|seccode|symbol|ticker|isin)", re.I)
_NOT_CODE = re.compile(r"(価格|値段|金額|代金|株価|終値|始値|高値|安値|時価総額|"
                       r"残高|数量|出来高|売買高|比率|利率|price|value|amount|"
                       r"volume|rate)", re.I)


def is_code_column(name):
    """コードの列か。値段の列（MinPriceLimit・権利行使価格など）は外す。

    5桁の数字が並ぶからといってコードとは限らない。数に直すと先頭の0が
    消えるので、コード列だけは文字のまま残す。
    """
    n = str(name or "")
    return bool(_CODE_COL.search(n)) and not _NOT_CODE.search(n)


TIDY_SUFFIX = "_整形"


def tidy_name(sheet, used=None):
    """整えた版のシート名。元の名前は残し、別シートとして足す。

    Excelのシート名は31文字まで。**詰めるのは元の名前の側**で、末尾の `_整形` は必ず残す
    （後ろから切ると「…_整」「…（移動平均線）_」のような名前になり、整形版だと分からない）。
    重なったら `名前_2_整形` のように番号を挟む。
    """
    from .utils import safe_sheet_name
    base = safe_sheet_name(sheet)
    room = 31 - len(TIDY_SUFFIX)
    s = base[:room] + TIDY_SUFFIX
    if used is None:
        return s
    i = 2
    while s in used:
        tag = f"_{i}"
        s = base[:room - len(tag)] + tag + TIDY_SUFFIX
        i += 1
    used.add(s)
    return s


# ── 数値と列名の整え ──────────────────────────────────────────────────
# 配布ファイルの数値は「1,376,350」のように**カンマ付きの文字**で来ることが多い。
# そのままだと並べ替えも足し算もできない。欠損は「－」「―」「-」など書き方が
# ばらける（台帳で54枚が該当）。
_NUM_OK = re.compile(r"^-?[\d,]+(\.\d+)?$")
_DASHES = "－―—–‐−-"          # 欠損を表す記号のいろいろ


def to_number(v):
    """カンマ付きの文字を数にする。数にできなければ None。

    欠損のダッシュ（全角半角いろいろ）も None にする。
    コードは数にしない（先頭の0が消えるため、呼ぶ側で列を選ぶこと）。
    """
    t = "" if v is None else str(v).strip()
    if not t or t.lower() in ("nan", "none"):
        return None
    if len(t) <= 2 and all(c in _DASHES for c in t):
        return None
    t = re.sub(r"^(株|円|口|日|件|千円|万円|％|%)(\s+(株|円|口|日|件|千円|万円|％|%))*\s*\n", "", t)   # 「日\n162」
    t = t.replace("\u3000", "").replace(" ", "")
    t = re.sub(r"(?<=\d)(口|円|株|千円|万円|件)$", "", t)   # 「0 口」「1,200 株」（福証の月次。単位は列名の側）
    if t.startswith("(") and t.endswith(")"):      # (1,234) は負の数
        t = "-" + t[1:-1]
    if not _NUM_OK.fullmatch(t):
        return None
    try:
        f = float(t.replace(",", ""))
    except ValueError:
        return None
    return int(f) if f == int(f) else f


def numeric_columns(df, min_ratio=0.7, skip=None):
    """数にできる列の名前。コードらしい列は外す。"""
    out = []
    for c in df.columns:
        if skip and skip(c):
            continue
        try:
            # 空と欠損の記号（-・－・nan）は数えない。「1,234 / - / - / 56」のように
            # 欠損が多い列が数にならず、整形版にもカンマ付きの文字が残っていた（2026-12-15）
            vals = [v for v in df[c].head(200)
                    if str(v).strip() and str(v).strip().lower() not in ("nan", "none")
                    and not (len(str(v).strip()) <= 2 and all(ch in _DASHES for ch in str(v).strip()))]
        except Exception:
            continue
        if len(vals) < 3:
            continue
        ok = sum(1 for v in vals if to_number(v) is not None)
        if ok / len(vals) >= min_ratio:
            out.append(c)
    return out


def _drop_english(t):
    """「売残高・\n貸株残高\nSales」「公表日/Publication Date」の英訳を落とす（日本語があるときだけ）。
    折り返した日本語（当日\n建玉残高）はそのままつなぐ。2026-12-16"""
    if not _JA.search(t):
        return t
    m = re.match(r"^(.*[぀-ヿ一-鿿].*?)\s*/\s*[A-Za-z][A-Za-z0-9 ._()/-]*$", t)
    if m and "\n" not in t:
        return m.group(1)
    # 「指数値（配当なし）Index Level(Price Return)」「日付 Date」：日本語のあとに続く英訳（2語以上か、空白のあと）
    m = re.match(r"^(.*[぀-ヿ一-鿿々）)\]])(\s+[A-Za-z][\w .,()/&'-]*|[A-Za-z][\w.,()/&'-]*\s[\w .,()/&'-]*)$", t)
    if m and "\n" not in t:
        return m.group(1)
    lines = [x.strip() for x in t.replace("\r", "").split("\n") if x.strip()]
    if len(lines) < 2:
        return t
    ja = [x for x in lines if _JA.search(x) or not re.search(r"[A-Za-z]", x)]
    return "".join(ja) if ja else t


def tidy_columns(names):
    """列名の改行・全角半角の混在・前後の空白をそろえる。

    元のシートの列名は変えない。整形版の列名を作るときだけ使う。
    """
    import unicodedata
    out, used = [], {}
    for i, n in enumerate(names):
        t = "" if n is None else str(n)              # 列名 0 を空にしない（0 or "" は "" になる）
        if t.strip() and _NONAME.match(t.strip()):              # Unnamed: 3・col_4・nan は「列<番号>」に
            t = f"列{i + 1}"
        t = _drop_english(t)
        t = t.replace("\n", "_").replace("\r", "")
        t = unicodedata.normalize("NFKC", t)       # （）→() ＡＢ→AB １→1
        t = _SPACES.sub("", t).strip("_ :：-")
        t = t or "列"
        k = used.get(t, 0)
        used[t] = k + 1
        out.append(t if k == 0 else f"{t}_{k + 1}")
    return out


# ── 列名を整えた版を足す（全モード共通）──────────────────────────────
# 配布ファイルの列名は、改行・全角半角の混在・前後の空白・名無しがばらける。
# 元の列名は**変えない**（仲良し君が名前で読んでいる）。整えた版を
# `<元の名前>_整形` として別に足す。
_BAD_NAME = re.compile(r"^(Unnamed:|\d+$|nan$|col_\d+$)")
# 名前の無い列（1つでもあれば整形版で「列<番号>」にする）。pandas が振る番号（0・1・2…）も
# 名前が無いのと同じ。4桁の数（2024・2025）は年の見出しなので名前として残す。
_NONAME = re.compile(r"^(Unnamed:\s*\d+.*|nan([._]\d+)?|None|col_\d+|\d{1,2}|列\d+)$")
_EMPTY = {"", "nan", "none", "nat"}


def _empty_columns(df):
    """全行が空の列。"""
    out = []
    for c in df.columns:
        try:
            if all(str(v).strip().lower() in _EMPTY for v in df[c]):
                out.append(c)
        except Exception:
            continue
    return out


def _comma_number_columns(df):
    """カンマ付きの文字で入っている数の列（コードらしい列は外す）。"""
    out = []
    for c in numeric_columns(df, skip=is_code_column):
        try:
            if any(isinstance(v, str) and "," in v for v in df[c].head(200)):
                out.append(c)
        except Exception:
            continue
    return out


def header_lost(columns):
    """列名が 0,1,2… や Unnamed:3 になっているか（見出しが取れていない）。

    PDFやExcelから読んだ表は、見出し行が中身の1行目に紛れていることがある。
    その場合 unfold() が中から見出しを見つけられる。
    """
    cols = [str(c) for c in columns]
    if not cols:
        return False
    bad = sum(1 for c in cols if _BAD_NAME.match(c))
    # 2つ以上かつ6割以上が番号なら見出しを失っている。
    # 1つだけ番号の列（コード / 0 / 終値）は見出しが生きているので対象外。
    return bad >= 2 and bad / len(cols) >= 0.6


def needs_tidy(columns, df=None):
    """列名を整える価値があるか。あるなら理由を返す。無ければ空。
    df を渡すと中身も見る（カンマ付きの数・全行が空の列）。"""
    cols = [str(c) for c in columns]
    if not cols:
        return ""
    if header_lost(cols):
        return "見出しが取れていない"
    why = []
    if any(_NONAME.match(c.strip()) for c in cols):
        why.append("名前の無い列")
    if any("\n" in c or "\r" in c for c in cols):
        why.append("列名に改行")
    if any(c != c.strip() or "\u3000" in c for c in cols):
        why.append("列名に空白")
    fw = any(re.search(r"[（）０-９Ａ-Ｚａ-ｚ\uff61-\uff9f]", c) for c in cols)
    hw = any(re.search(r"[()0-9A-Za-z]", c) for c in cols)
    if fw and hw:
        why.append("全角と半角の混在")
    if len(set(cols)) < len(cols):
        why.append("同じ名前の列")
    if df is not None and len(cols) >= 2:
        try:
            if _comma_number_columns(df):
                why.append("カンマ付きの数")
            if _empty_columns(df) and len(_empty_columns(df)) < len(cols):
                why.append("全行が空の列")
        except Exception:
            pass
    return "・".join(why)


def tidy_frame(df):
    """列名を整え、数の列を数にした表を返す。整える必要が無ければ None。

    元の df は書き換えない。
    """
    if df is None or getattr(df, "empty", True) or len(df.columns) < 2:
        return None
    if not needs_tidy(df.columns, df):
        return None
    if header_lost(df.columns):
        # 列名が番号＝見出し行が中身に紛れている。中から見つけてほどく。
        if SHEET_COL in df.columns:
            return _unfold_by_sheet(df)
        got = unfold(df.reset_index(drop=True), look=30)
        if got is None or got.empty or header_lost(got.columns):
            got = None
        return pick_better(got, rebuilt(df))
    out = df.copy()
    out.columns = tidy_columns(out.columns)
    # 名前の無い列（列3）は、中身から名前を推す（コード・銘柄名・番号・％・左端の区分 …）
    from . import headers
    blank = ["" if re.fullmatch(r"列\d+", str(c)) else str(c) for c in out.columns]
    if any(not b for b in blank):
        try:
            got = headers.infer(out, blank)
            used, names = {}, []
            for i, n in enumerate(got):
                n = n or str(out.columns[i])
                k = used.get(n, 0)
                used[n] = k + 1
                names.append(n if k == 0 else f"{n}_{k + 1}")
            out.columns = names
        except Exception:
            pass
    for c in numeric_columns(out, skip=is_code_column):
        out[c] = [to_number(v) for v in out[c]]
    # 全行が空の列は整形版からだけ外す（元のシートには残っている）
    empty = _empty_columns(out)
    if empty and len(empty) < len(out.columns):
        out = out.drop(columns=empty)
    return pick_better(out, rebuilt(df))


SHEET_COL = "_シート"     # 複数シートのExcelを縦に積んだ表の「どのシートか」の列


SOURCE_COL = "出所"       # PDFの表を縦に積んだ表の「どのページのどの表か」の列


def _by_source(df):
    """PDFの表を縦に積んだ表（出所 列つき）で、出所ごとに見出しの行が入っているもの
    （福証の月次取引状況「転換社債・ETF・REIT」の3つの小さな表）は、出所ごとに組み直して積む。
    そうでなければ None。2026-12-16。"""
    import pandas as pd
    from . import headers
    if SOURCE_COL not in df.columns or df[SOURCE_COL].nunique() < 2:
        return None
    rest = [c for c in df.columns if c != SOURCE_COL]
    blocks = list(df.groupby(SOURCE_COL, sort=False))
    heads = 0
    for _, part in blocks:
        first = [headers.cell(v) for v in part[rest].iloc[0]]
        if headers.row_kind(first, len(rest)) == "H":
            heads += 1
    if heads < 2 or heads < len(blocks) * 0.6:
        return None
    parts = []
    unit = re.compile(r"^(千|万|百万|億)?(円|株|口|件|社|人|％|%)$")
    for name, part in blocks:
        part = part[rest].reset_index(drop=True).copy()
        for i in range(len(part)):
            vals = [headers.cell(v) for v in part.iloc[i, 1:]]
            if vals and any(vals) and all(not v or unit.match(v) for v in vals) and headers.cell(part.iloc[i, 0]):
                part.iloc[i, 1:] = None   # 「２０２６年１１月 | 万円 | 円」＝単位だけで値の無い行
        g = headers.grid_from_frame(part)
        try:
            got = headers.rebuild(g)
        except Exception:
            got = None
        if (got is None or got.empty) and len(part) >= 2:
            # 値が1つも無い小さな表（上場0社の転換社債）。見出しの行だけで名前を作り、行は残す
            rows = [[headers.head_cell(v) for v in g.iloc[i]] for i in (0, 1)]
            names = headers.build(rows, [0, 1], len(rest))
            names = [n or ("区分" if k == 0 else f"列{k + 1}") for k, n in enumerate(names)]
            got = part.iloc[1:].copy()
            got.columns = names
            got = got.reset_index(drop=True)
        if got is None or got.empty:
            continue
        got.insert(0, SOURCE_COL, name)
        parts.append(got)
    if len(parts) < 2:
        return None
    return pd.concat(parts, ignore_index=True)


def rebuilt(df, grid=False):
    """core/headers.py で見出しを組み直した表（数の列は数にする）。できなければ None。
    grid=True なら df は header=None で読んだ格子。"""
    from . import headers
    if not grid:
        got = _by_source(df.reset_index(drop=True))
        if got is not None:
            for c in numeric_columns(got, skip=is_code_column):
                got[c] = [to_number(v) for v in got[c]]
            return got
    try:
        g = df if grid else headers.grid_from_frame(df.reset_index(drop=True))
        out = headers.rebuild(g)
    except Exception:
        return None
    if out is None or out.empty or len(out.columns) < 2:
        return None
    out = out.loc[:, [c for c in out.columns if not all(
        str(v).strip().lower() in _EMPTY for v in out[c])]]
    for c in out.columns:
        if re.search(r"(年月|日付|年月日)$", str(c)):
            out[c] = _excel_dates(out[c], month=str(c).endswith("年月"))
    for c in numeric_columns(out, skip=is_code_column):
        out[c] = [to_number(v) for v in out[c]]
    return out.reset_index(drop=True)


def _excel_dates(col, month=False):
    """Excelの日付の通し番号（46023 = 2026-01-01）で入っている「年月」「日付」の列を日付の文字にする。
    9割以上が 20000〜60000 の整数のときだけ変える（それ以外はそのまま）。"""
    import datetime as _dt
    vals = [str(v).strip() for v in col]
    nums = [v for v in vals if re.fullmatch(r"\d{5}(\.0)?", v)]
    filled = [v for v in vals if v and v.lower() not in _EMPTY]
    if not filled or len(nums) / len(filled) < 0.9 or not all(20000 <= float(v) <= 60000 for v in nums):
        return col
    base = _dt.date(1899, 12, 30)
    out = []
    for v in vals:
        if re.fullmatch(r"\d{5}(\.0)?", v):
            d = base + _dt.timedelta(days=int(float(v)))
            out.append(d.strftime("%Y-%m") if month else d.isoformat())
        else:
            out.append(v)
    return out


def pick_better(old, new):
    """列名の良いほうを返す（core/headers.better）。どちらも無ければ None。"""
    from . import headers
    if new is None:
        return old
    if old is None:
        return new if headers.noname(new.columns) < len(new.columns) else None
    return new if headers.better(list(old.columns), list(new.columns)) else old


def _unfold_by_sheet(df):
    """複数シートを縦に積んだ表（_シート 列つき）は、シートごとに見出しが入っている。
    シートごとにほどいてから積み直す。1つもほどけなければ None。"""
    import pandas as pd
    parts = []
    from . import headers
    for name, part in df.groupby(SHEET_COL, sort=False):
        if re.fullmatch(r"\s*(目次|凡例|表紙)\s*", str(name)):
            continue                      # 目次・凡例のシートは文書（表ではない）。元のシートには残る
        body = part.drop(columns=[SHEET_COL]).reset_index(drop=True)
        # このシートで使っていない列（ほかのシートの方が列が多い）は落としてから読む
        body = body.loc[:, [c for c in body.columns if any(headers.cell(v) for v in body[c])]]
        if body.shape[1] < 2:
            continue
        try:
            blocks = headers.split_blocks(body)
        except Exception:
            blocks = None
        if blocks:
            # 1枚に表が横・縦に並ぶシート（資料集）は表ごとに組み直し、「表」の列に題を入れる
            for title, got in blocks:
                for c in numeric_columns(got, skip=is_code_column):
                    got[c] = [to_number(v) for v in got[c]]
                got.insert(0, "表", title)
                got.insert(0, SHEET_COL, name)
                parts.append(got)
            continue
        got = unfold(body, look=30)
        if got is None or got.empty or header_lost(got.columns):
            got = None
        got = pick_better(got, rebuilt(body))
        if got is None:
            continue
        got.insert(0, SHEET_COL, name)
        parts.append(got)
    if not parts:
        return None
    parts = _same_names(parts)
    out = pd.concat(parts, ignore_index=True)
    for c in numeric_columns(out, skip=is_code_column):      # シートごとでは行が少なく数にならないことがある
        out[c] = [to_number(v) if not isinstance(v, (int, float)) else v for v in out[c]]
    return out


def _same_names(parts):
    """同じ形のシート（株式分布状況調査の「全社」「プライム」「プライム以外」）で、1枚だけ列名が
    欠けたり（％の列が整数で 列6 になる）、題の語が前に付いたり（全社_業種）したとき、
    列名のいちばん良いシートの名前にそろえる。列の数が同じで、名前の7割以上が同じときだけ。2026-12-16。"""
    from . import headers
    if len(parts) < 2 or len({len(p.columns) for p in parts}) != 1:
        return parts

    def norm(cols):
        cols = [str(c) for c in cols]
        heads = {c.split("_", 1)[0] for c in cols[1:] if "_" in c}
        if len(heads) == 1 and all("_" in c for c in cols[1:]):
            h = heads.pop() + "_"
            cols = [cols[0]] + [c[len(h):] for c in cols[1:]]   # 全シートの列に付いた題の語
        return cols

    names = [norm(p.columns) for p in parts]
    best = min(range(len(parts)), key=lambda i: headers.score(names[i]))
    ref = names[best]
    out = []
    for p, nm in zip(parts, names):
        same = sum(1 for a, b in zip(nm, ref) if a == b) / len(ref)
        q = p.copy()
        if same >= 0.7:
            q.columns = ref
        out.append(q)
    return out


def tidy_payload(job, payload, limit=400):
    """払い出し全体に整形版を足す。足した数を返す。

    **元のシートは触らない。** 名前も列も変えない。
    既に `_整形` があるシート（2段見出しをほどいた分）は何もしない。
    """
    if not payload:
        return 0
    added = 0
    made, reasons = [], {}
    for sheet in list(payload):
        if added >= limit:
            break
        name = str(sheet)
        if name.endswith(TIDY_SUFFIX) or tidy_name(name) in payload:
            continue
        df = payload[sheet]
        if getattr(df, "columns", None) is None:
            continue
        if getattr(df, "attrs", {}).get("no_tidy"):
            continue                      # 読み直した版が別にある（罫線から読んだPDFの表）
        if "エラー" in list(df.columns) or "結果" in list(df.columns):
            continue                      # 取れなかったお知らせの表は整えない
        why = needs_tidy(df.columns, df)
        if not why:
            continue
        from . import headers
        out = tidy_frame(df)
        if out is not None and not out.empty:
            nn = headers.noname(out.columns)
            frag = headers.score(out.columns) - 3 * nn
            if frag >= 3 * max(2, int(len(out.columns) * 0.3)) or (nn >= len(out.columns) * 0.5 and frag):
                out = None                # 列名が切れ端ばかり・半分以上が名前なし＝表の形ではない
        if out is None or out.empty or headers.noname(out.columns):
            # 表ではなく文書（お知らせ・調査要綱・住所の欄）なら、1行1文の「本文」の版にする
            doc = headers.document_text(df)
            if doc is not None:
                out = doc
        if out is None or out.empty:
            continue
        key = tidy_name(name, set(payload))
        payload[key] = out
        added += 1
        made.append(key)
        for w in str(why).split("・"):
            reasons[w] = reasons.get(w, 0) + 1
    if job and added:
        # 1枚ごとに1行出すと、60枚で画面とPowerShellが埋まる（2026-12-12 の実行）。
        # まとめて1行にする。どれを足したかは出力ファイルのシート名で分かる
        why_text = "・".join(f"{k} {v}枚" for k, v in sorted(reasons.items(), key=lambda kv: -kv[1]))
        eg = "、".join(made[:3]) + (" ほか" if len(made) > 3 else "")
        job.log("info", f"列名を整えた版（_整形）を {added} 枚足しました（{why_text}）。"
                        f"元のシートはそのまま。例: {eg}")
    return added

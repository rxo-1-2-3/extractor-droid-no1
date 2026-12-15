# -*- coding: utf-8 -*-
"""
JPX の相場表PDFを表に変換する。

日報・株式相場表(stq_YYYYMMDD.pdf) は 1銘柄が2行:

    1301 100極洋 4,470.00 4,480.00 4,415.00 4,440.00 4,435.00 4,465.00 4,435.00 4,465.00 － -30.00 4,450.4100 56.1 249,668
    KYOKUYOCO.,LTD.

1行目＝「コード / 売買単位+銘柄名(くっつき) / 前場4本値 / 後場4本値 / 最終気配 / 前日比
 / VWAP / 売買高 / 売買代金」。売買単位は銘柄名の先頭に半角数字でくっつく(例 100極洋)。
2行目＝英語名(使わない)。VWAP はこのPDFでしか配布されていない。

注意：桁が広い行では末尾3値(VWAP/売買高/売買代金)が空白なしで連結される
 (例 85.7170,855.600 / 3,593.80805,163.1)。VWAP=小数4桁・売買高=小数1桁という
 桁数規則で切り分ける。
"""

import io
import re

import pandas as pd

CODE_LINE_RE = re.compile(r"^(\d{3}[0-9A-Z]|\d{5})\s+(\S.*)$")
SECTION_RE = re.compile(r"^([ぁ-んァ-ヶ一-龠・･\s]+?)\s+[A-Za-z][A-Za-z,&\.\s\-]*$")

QUOTE_COLS = [
    "売買単位", "前場始値", "前場高値", "前場安値", "前場終値",
    "後場始値", "後場高値", "後場安値", "後場終値",
    "最終気配", "前日比", "VWAP", "売買高(千株)", "売買代金(千円)",
]

_UNIT_NAME_RE = re.compile(r"^([0-9]+)(.*)$")              # 100極洋 → 100 / 極洋
_VAL_RE = re.compile(r"^[-+]?[0-9][0-9,]*(?:\.[0-9]+)?$")  # 半角数字のみ(全角は銘柄名)
_VWAP_RE = re.compile(r"^([0-9][0-9,]*\.[0-9]{4})(.*)$")   # VWAPは小数4桁
_VOL_RE = re.compile(r"^([0-9][0-9,]*\.[0-9])(.*)$")       # 売買高は小数1桁
_DASH = {"－", "―", "—", "--", "-", "ー"}


def extract_text_lines(raw, progress=None):
    """PDFのバイト列から行テキストを取り出す。

    progress(済, 全体) を渡すと途中で呼ぶ。**長いPDFは本当に長い。**
    日報の株式相場表（stq_YYYYMMDD.pdf）は421ページあり、1ページ0.24秒で
    全部で約100秒かかる。何も出ないと壊れたと思われるので、呼び出し側が
    進捗を出せるようにしてある。
    """
    import pdfplumber
    lines = []
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        pages = pdf.pages
        total = len(pages)
        every = max(1, total // 20)          # 多くて20回。出しすぎてもログが埋まる
        for i, page in enumerate(pages, 1):
            txt = page.extract_text() or ""
            lines.extend(t.strip() for t in txt.split("\n") if t.strip())
            if progress and (i % every == 0 or i == total):
                try:
                    progress(i, total)
                except Exception:
                    progress = None          # 進捗の失敗で解析を止めない
    return lines


def _num(v):
    """'1,234'→1234.0 / '－'→None / 'ｳ849.00'等の記号付きは文字列のまま残す。"""
    if v is None or v in _DASH:
        return None
    s = str(v).replace(",", "")
    try:
        return float(s)
    except ValueError:
        return v


def _is_val(t):
    return bool(_VAL_RE.match(t)) or t in _DASH


def _split_quote_line(rest):
    """コード以降の文字列を (売買単位, 銘柄名, 13値, 注記) に分ける。失敗なら None。

    証券コードと売買単位の間に注記記号が1つ入る銘柄がある（実物で確認：
    D 277件／# 19件／N 8件／C 3件／V 2件／T 1件。2026/10/29の相場表）。
    以前はこの行を「データ行でない」として捨てていた（310行＝約7%の取りこぼし）。
    【未確認】記号それぞれの意味（Dは権利落ちと推定だが東証の凡例未確認）。意味は決めずそのまま残す。"""
    toks = rest.split()
    if len(toks) < 2:
        return None
    note = ""
    if (not _UNIT_NAME_RE.match(toks[0]) and len(toks) >= 3
            and len(toks[0]) <= 2 and _UNIT_NAME_RE.match(toks[1])):
        note = toks[0]                     # 次が「売買単位＋銘柄名」の形のときだけ注記として外す
        toks = toks[1:]
    m = _UNIT_NAME_RE.match(toks[0])
    if not m:                              # 先頭が売買単位(半角数字)で始まらない＝データ行でない
        return None
    unit = m.group(1)
    name_parts = [m.group(2)] if m.group(2) else []
    i = 1
    while i < len(toks) and not _is_val(toks[i]):   # 値が始まるまでを銘柄名とする
        name_parts.append(toks[i])
        i += 1
    name = "".join(name_parts).strip()
    vals = toks[i:]
    if len(vals) < 11:                     # 前場4+後場4+最終気配+前日比+VWAP 最低限
        return None
    head = vals[:10]                       # 前場4・後場4・最終気配・前日比(空白区切りで安定)
    tail = "".join(vals[10:])              # VWAP・売買高・売買代金(連結され得る)
    vwap = svol = val = None
    mw = _VWAP_RE.match(tail)
    if mw:
        vwap, r = mw.group(1), mw.group(2)
        mv = _VOL_RE.match(r)
        if mv:
            svol, val = mv.group(1), (mv.group(2) or None)
        else:
            svol = r or None
    else:                                  # VWAPが－等で4桁小数でないときは位置で割当
        extra = vals[10:]
        vwap = extra[0] if len(extra) > 0 else None
        svol = extra[1] if len(extra) > 1 else None
        val = extra[2] if len(extra) > 2 else None
    return unit, name, head + [vwap, svol, val], note


def parse_quotes(raw, progress=None):
    """日報・株式相場表PDF → DataFrame。解析できなければ空を返す。

    421ページ・約100秒かかるので、progress(済, 全体) を渡せる。
    """
    lines = extract_text_lines(raw, progress=progress)
    rows, market, sector = [], None, None
    for line in lines:
        if "市場" in line and len(line) < 20 and not CODE_LINE_RE.match(line):
            market = line.split()[0]
            continue
        m = CODE_LINE_RE.match(line)
        if m:
            parsed = _split_quote_line(m.group(2))
            if parsed:
                unit, name, vals, note = parsed
                rows.append(_build(m.group(1), name, market, sector, unit, vals, note))
            continue
        s = SECTION_RE.match(line)
        if s:
            sector = s.group(1).strip()
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows).drop_duplicates(subset=["証券コード"], keep="last")


def _build(code, name, market, sector, unit, vals, note=""):
    rec = {"証券コード": code, "銘柄名": name, "市場": market, "業種": sector,
           "注記": note or None}            # コードの後ろの記号（Dなど）。意味は未確認のまま残す
    rec[QUOTE_COLS[0]] = _num(unit)
    for i, col in enumerate(QUOTE_COLS[1:]):
        rec[col] = _num(vals[i]) if i < len(vals) else None
    return rec


def _clean_cell(v):
    if v is None:
        return None
    s = str(v).replace("\n", "").replace("　", " ").strip()
    return s or None


# 罫線が無く「文字位置（余白）」で列が揃う表（東証統計月報・日報など）を拾う設定。
# camelot/ghostscript 等の重い依存なしで、pdfplumber だけで列を復元できる。
_TEXT_TS = {"vertical_strategy": "text", "horizontal_strategy": "text",
            "snap_tolerance": 4, "join_tolerance": 4, "edge_min_length": 3}

# 表紙・印刷用ヘッダー／フッターのノイズ行（A1に紛れ込む発行所・住所・電話・免責など）
_NOISE_RE = re.compile(
    r"(発行所|免責|無断|転載|複製|電話|ＴＥＬ|TEL|所在地|住所|Copyright|ページ\s*\d|"
    r"Name\s*[（(]|株式会社\s*(東京|大阪|名古屋|札幌|福岡)証券取引所)")


_NUMISH_RE = re.compile(r"^[-+]?[\d,.\s%△▲−]+$")


def _row_is_noise(cells):
    """表紙・印刷ヘッダー由来の不要行か。ノイズ語を含み、かつ数値セルが2つ未満＝データ行でない。
    （発行所・住所・電話・免責などが1行に数セルへ割れて混入するケースも落とす）"""
    filled = [str(c) for c in cells if c]
    if not filled:
        return False
    if any(_NOISE_RE.search(c) for c in filled):
        numeric = sum(1 for c in filled if _NUMISH_RE.match(c.replace(" ", "")))
        return numeric < 2
    return False


def _score(df):
    """表としての中身の濃さ。2列以上を高く、1列（本文落ち）を低く評価。
    文字分断（1文字セルだらけ）・巨大1セル（表が1セルに潰れた）は強く減点する。"""
    if df is None or getattr(df, "empty", True):
        return 0.0
    nr, nc = df.shape
    s = df.astype(str)
    cells = [str(c) for c in s.values.ravel()]
    nonempty = [c for c in cells if c and c != "nan" and c.strip()]
    filled = len(nonempty)
    base = filled * 0.2 if nc < 2 else filled + nc * 2.0
    if nonempty:
        one = sum(1 for c in nonempty if len(c.strip()) <= 1)
        if one / len(nonempty) > 0.5:          # 半数超が1文字＝文字分断。表ではない
            base *= 0.05
        longest = max(len(c) for c in nonempty)
        total = sum(len(c) for c in nonempty)
        if total and longest / total > 0.4 and longest > 120:   # 1セルに大半＝潰れ
            base *= 0.05
    return base


# ── 和暦→ISO日付統一 ──────────────────────────────────────────────
_Z2H = str.maketrans("０１２３４５６７８９．／－", "0123456789./-")   # 全角数字・記号を半角へ
_ERA_BASE = {"令和": 2018, "令": 2018, "R": 2018, "平成": 1988, "平": 1988, "H": 1988,
             "昭和": 1925, "昭": 1925, "S": 1925}
_ERA = r"(令和|令|平成|平|昭和|昭|R|H|S)"
_ERA_YMD = re.compile(rf"^{_ERA}\s*(\d{{1,2}})[.\-/年]\s*(\d{{1,2}})[.\-/月]\s*(\d{{1,2}})日?$")
_ERA_YM = re.compile(rf"^{_ERA}\s*(\d{{1,2}})[.\-/年]\s*(\d{{1,2}})月?$")
_W_YMD = re.compile(r"^(\d{4})[.\-/年]\s*(\d{1,2})[.\-/月]\s*(\d{1,2})日?$")
_W_YM = re.compile(r"^(\d{4})[.\-/年]\s*(\d{1,2})月?$")


def _to_iso_date(s):
    """和暦・西暦の日付文字列を ISO（YYYY-MM-DD／年月のみは YYYY-MM）へ。日付でなければ原文のまま。"""
    if not s:
        return s
    t = str(s).translate(_Z2H).strip()
    m = _ERA_YMD.match(t)
    if m:
        y = _ERA_BASE[m.group(1)] + int(m.group(2))
        return f"{y:04d}-{int(m.group(3)):02d}-{int(m.group(4)):02d}"
    m = _W_YMD.match(t)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = _ERA_YM.match(t)
    if m:
        y = _ERA_BASE[m.group(1)] + int(m.group(2))
        return f"{y:04d}-{int(m.group(3)):02d}"
    m = _W_YM.match(t)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}"
    return s


def _normalize_dates(df):
    """セル単位で日付らしい文字列だけ ISO へ統一（非日付は変えない）。"""
    try:
        return df.apply(lambda col: col.map(_to_iso_date))
    except Exception:
        return df


# ── 多段ヘッダーの親_子フラット化 ─────────────────────────────────
def _dedup(cols):
    seen, out = {}, []
    for i, c in enumerate(cols):
        c = c if c else f"列{i + 1}"
        if c in seen:
            seen[c] += 1
            out.append(f"{c}_{seen[c]}")
        else:
            seen[c] = 0
            out.append(c)
    return out


def _is_header_row(r):
    """見出し行らしいか（実セルの大半が非数値）。"""
    vals = [str(c) for c in r if c]
    if not vals:
        return False
    numeric = sum(1 for c in vals if _NUMISH_RE.match(c.replace(" ", "")))
    return numeric <= len(vals) * 0.3


def _build_header(hdr_rows, width):
    """1〜2段の見出し行から単一ヘッダーを作る。2段なら親を横方向にフォワードフィルして親_子に結合。"""
    hdr_rows = [r + [None] * (width - len(r)) for r in hdr_rows]
    if len(hdr_rows) >= 2:
        top, last, ff = hdr_rows[0], "", []
        for c in top:                              # 横結合（colspan）の空セルを親名で埋める
            if c:
                last = c
            ff.append(last)
        cols = []
        for i in range(width):
            parent = ff[i] or ""
            child = hdr_rows[1][i] or ""
            cols.append("_".join([x for x in (parent, child) if x]) or f"列{i + 1}")
        return _dedup(cols)
    return _dedup([hdr_rows[0][i] or f"列{i + 1}" for i in range(width)])


def _split_cols(line):
    """1行を『2つ以上の空白（半角/全角）またはタブ』で列へ割る。全トークンを残す。"""
    parts = re.split(r"[ \t　]{2,}|\t+", line.strip())
    out = [p.strip() for p in parts if p.strip() != ""]
    return out or [line.strip()]


def _grid_from_lines(lines):
    """行テキストを空白区切りで列に割って表を復元する（罫線なし/座標ズレPDFの保険）。
    表検出に依存せずPDFの実テキスト配置をそのまま使うため、文字分断や巨大1セルを避けつつ
    全データを列として残せる。先頭が見出しらしければ列名に用いる。"""
    rows = []
    for ln in lines:
        if not ln or not ln.strip() or _NOISE_RE.search(ln):
            continue
        rows.append(_split_cols(ln))
    rows = [r for r in rows if r]
    if len(rows) < 2:
        return pd.DataFrame()
    width = max(len(r) for r in rows)
    if width < 2:                                # 1列しか立たない＝表ではない（raw側に任せる）
        return pd.DataFrame()
    rows = [r + [""] * (width - len(r)) for r in rows]
    if _is_header_row(rows[0]):
        cols, body = _dedup([c or f"列{i + 1}" for i, c in enumerate(rows[0])]), rows[1:]
    else:
        cols, body = [f"列{i + 1}" for i in range(width)], rows
    return _normalize_dates(pd.DataFrame(body, columns=cols))


def _frames_from_tables(tables):
    """extract_tables の結果（表のリスト）を DataFrame 群に。ノイズ行除去・多段ヘッダー結合・日付ISO化。"""
    frames = []
    for tb in (tables or []):
        rows = [[_clean_cell(c) for c in row] for row in tb if any(row)]
        rows = [r for r in rows if not _row_is_noise(r)]
        if len(rows) < 2:
            continue
        width = max(len(r) for r in rows)
        rows = [r + [None] * (width - len(r)) for r in rows]
        hdr_rows = []                              # 先頭から見出しらしい行を最大2段まで取る
        for r in rows[:2]:
            if _is_header_row(r):
                hdr_rows.append(r)
            else:
                break
        if not hdr_rows:
            hdr_rows = [rows[0]]
        cols = _build_header(hdr_rows, width)
        body = [r[:width] for r in rows[len(hdr_rows):]]
        df = pd.DataFrame(body, columns=cols)
        frames.append(_normalize_dates(df))
    return frames


def parse_tables(raw):
    """集計表PDFを表に変換する（統計月報・概算精算表など、銘柄コードを持たない表向け）。

    罫線ストラテジ（Lattice）と文字位置ストラテジ（余白揃え）の両方を試し、
    列が立って中身の濃い表を採用する。罫線の無い月報PDF（数値が空白で揃う）も、
    文字位置ストラテジで各列スロットへ正しく分離できる。表が無ければ空を返し、
    呼び出し側が raw（本文テキスト）にフォールバックする。
    """
    import pdfplumber

    frames = []
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        for page in pdf.pages:
            try:
                frames += _frames_from_tables(page.extract_tables())          # 罫線
            except Exception:
                pass
            try:
                frames += _frames_from_tables(page.extract_tables(_TEXT_TS))  # 文字位置
            except Exception:
                pass
    merged = []
    if frames:
        by_shape = {}
        for f in frames:
            by_shape.setdefault(tuple(f.columns), []).append(f)
        merged = [pd.concat(v, ignore_index=True) for v in by_shape.values()]
    # 保険：PDFの行テキストを空白区切りでグリッド化した候補も必ず競わせる。
    #  罫線なし・文字分断・巨大1セルで表検出が壊れた時、全データを列として残す受け皿になる。
    try:
        grid = _grid_from_lines(extract_text_lines(raw))
        if grid is not None and not grid.empty:
            merged.append(grid)
    except Exception:
        pass
    if not merged:
        return pd.DataFrame()
    merged.sort(key=_score, reverse=True)
    best = merged[0]
    return best if _score(best) > 0 else pd.DataFrame()


def parse_raw(raw, max_lines=20000):
    """表構造が読めないPDFは行テキストを1列で出す（表紙・発行所等のノイズ行は除去）。"""
    lines = [ln for ln in extract_text_lines(raw)[:max_lines] if not _NOISE_RE.search(ln)]
    return pd.DataFrame({"行": lines})


# ── 名証 日報（株券）専用パーサ ───────────────────────────────────────────
# 名証日報は横1ページに2段組（左ブロック｜右ブロック）で株券の相場表を並べる。
# extract_text は左右を1行に連結してしまうため、単語の x 座標で (1)左右ブロック分離
# (2)各値を列（始値/高値/安値/終値/前日比/最終気配/売買高）へ割り付ける。
# 読み順は段組＝左段を上から全部→右段を上から全部。市場【…】・業種＜…＞はその順で継承。
_NSE_CODE_RE = re.compile(r"^\d{4,5}$|^\d{3}[0-9A-Za-z]$")
_NSE_FIELDS = ("始", "高", "安", "終", "前日比", "最終気配", "売買高")
_NSE_FIELD_JP = {"始": "始値", "高": "高値", "安": "安値", "終": "終値",
                 "前日比": "前日比", "最終気配": "最終気配", "売買高": "売買高"}


def _nse_canon_code(c):
    return c[:4] if re.fullmatch(r"\d{5}", c) else c   # 5桁(=4桁+チェック桁)は先頭4桁へ


def _nse_anchors(header_words, lo, hi):
    """ブロック内（lo<=x<hi）のヘッダー語から各列の基準x（連続する見出し字をまとめた中心）を得る。"""
    ws = sorted((w for w in header_words if lo <= w["x0"] < hi), key=lambda w: w["x0"])
    anchors = {}
    # 「始 値」等は1字ずつ割れるので、見出しキーの先頭字/語を優先マッチ
    for key in _NSE_FIELDS:
        for w in ws:
            t = w["text"]
            if (key in ("前日比", "最終気配", "売買高") and t == key) or \
               (key in ("始", "高", "安", "終") and t == key):
                anchors[key] = w["x0"]
                break
    return anchors


def _nse_parse_cell(cell, anchors, start_x):
    """1ブロック1行の単語列→(種別, データ)。種別: 'market'/'sector'/'row'/None。"""
    cell = sorted(cell, key=lambda w: w["x0"])
    texts = [w["text"] for w in cell]
    joined = "".join(texts)
    if joined.startswith("【"):
        return "market", joined.strip("【】")
    if joined.startswith("＜") or joined.startswith("<"):
        return "sector", joined.strip("＜＞<>").replace(" ", "")
    if not cell or not _NSE_CODE_RE.match(texts[0]):
        return None, None
    code = _nse_canon_code(texts[0])
    price_x = anchors.get("始", start_x + 120)          # 価格列の開始目安
    name = "".join(w["text"] for w in cell[1:] if w["x0"] < price_x - 8)
    rec = {"コード": code, "銘柄名": name}
    for w in cell[1:]:
        t = w["text"].replace(",", "")
        if w["x0"] < price_x - 8:
            continue
        if not re.match(r"^[-+]?[\d.]+$|^[▲△−-][\d.]+$", t):
            continue                                     # ｹ 等のマーカーは値でない
        field = min(anchors, key=lambda k: abs(w["x0"] - anchors[k]))  # 最寄り列へ
        rec[_NSE_FIELD_JP[field]] = w["text"]
    return "row", rec


def parse_nse_daily(raw):
    """名証 日報（株券ページ）を座標ベースで長い表に起こす。
    列：市場/業種/コード/銘柄名/始値/高値/安値/終値/前日比/最終気配/売買高/段。
    株券以外のページ（N-NET・債券・CB・統計）は行グリッドで別シートに残し、データを捨てない。"""
    import pdfplumber
    from collections import defaultdict

    stock_rows, other = [], {}
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        market = sector = ""
        for pi, pg in enumerate(pdf.pages):
            txt = pg.extract_text() or ""
            is_stock = ("株券" in txt and "最終気配" in txt and "始 値" in txt
                        and "転換社債" not in txt.splitlines()[0])
            if not is_stock:                             # 株券以外は保険のグリッドで保存
                g = _grid_from_lines(txt.splitlines())
                if g is not None and not g.empty:
                    other[f"p{pi + 1}"] = g
                continue
            words = pg.extract_words(keep_blank_chars=False)
            rows = defaultdict(list)
            for w in words:
                rows[round(w["top"])].append(w)
            hdr = next((rows[t] for t in sorted(rows)
                        if any(x["text"] == "最終気配" for x in rows[t])), [])
            split = pg.width / 2
            aL = _nse_anchors(hdr, 0, split)
            aR = _nse_anchors(hdr, split, pg.width)
            if not aL or not aR:
                continue
            for anchors, lo, hi in ((aL, 0, split), (aR, split, pg.width)):
                for t in sorted(rows):                   # 段ごとに上から（市場/業種を継承）
                    cell = [w for w in rows[t] if lo <= w["x0"] < hi]
                    if not cell:
                        continue
                    kind, data = _nse_parse_cell(cell, anchors, lo)
                    if kind == "market":
                        market, sector = data, ""
                    elif kind == "sector":
                        sector = data
                    elif kind == "row":
                        stock_rows.append({"市場": market, "業種": sector, **data})
    out = {}
    if stock_rows:
        cols = ["市場", "業種", "コード", "銘柄名", "始値", "高値", "安値",
                "終値", "前日比", "最終気配", "売買高"]
        df = pd.DataFrame(stock_rows)
        df = df.reindex(columns=[c for c in cols if c in df.columns] +
                        [c for c in df.columns if c not in cols])
        out["株券"] = df
    out.update(other)
    return out


# ── 名証 統計月報（罫線付きの集計表）専用パーサ ─────────────────────────────
# 月報PDF(gepo_*)は枠線付きの表が1ページに複数。罫線(lattice)でセルを正しく取り、
# 先頭の見出し行（親/子/単位、日英併記）を横方向に前方補完してから親_子で結合する。
# 名柄別順位表など rect が極端に多いページは lattice が重いのでグリッドへ退避する。
def _ffill(row):
    """colspanで空いた右側セルを直前の非空値で埋める（見出し行の横結合復元）。"""
    out, last = [], ""
    for c in row:
        c = (c or "").strip()
        if c:
            last = c
        out.append(last)
    return out


def _lattice_to_df(tb):
    """extract_tables の1表（セル配列）を、多段ヘッダーを結合して DataFrame 化する。"""
    rows = [[_clean_cell(c) or "" for c in r] for r in (tb or [])]
    rows = [r for r in rows if any(x.strip() for x in r)]
    if len(rows) < 2:
        return None
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    nhdr = 0                                             # 先頭の見出し行数（最大3）
    for r in rows[:3]:
        if _is_header_row(r):
            nhdr += 1
        else:
            break
    nhdr = max(nhdr, 1)
    filled = [_ffill(r) for r in rows[:nhdr]]            # 各見出し行を横前方補完
    cols = []
    for i in range(width):
        parts, seen = [], set()
        for hr in filled:
            v = hr[i].strip()
            if v and v not in seen:                      # 親_子（重複は1回）
                parts.append(v)
                seen.add(v)
        cols.append("_".join(parts) or f"列{i + 1}")
    body = [r[:width] for r in rows[nhdr:]]
    if not body:
        return None
    df = pd.DataFrame(body, columns=_dedup(cols))
    df = df.loc[:, [c for c in df.columns if df[c].astype(str).str.strip().ne("").any()]]
    return _normalize_dates(df)


def _nse_monthly_tables(pg):
    """1ページの枠線付き表をDataFrame群で返す。罫線(lattice)→文字位置の順で、取れた方を使う。"""
    for ts in (None, _TEXT_TS):
        try:
            tbls = pg.extract_tables(ts) if ts else pg.extract_tables()
        except Exception:
            tbls = []
        dfs = []
        for tb in (tbls or []):
            df = _lattice_to_df(tb)
            if df is not None and not df.empty and df.shape[1] >= 2 and len(df) >= 1:
                dfs.append(df)
        if dfs:
            return dfs
    return []


def parse_nse_monthly(raw):
    """名証 統計月報（株式投信/参考統計/債券）を罫線ベースで表化する。
    各ページの枠線付き表を個別シートに。取れないページは 文字位置→グリッド→行テキスト1列 の順で
    フォールバックし、理念どおり『データは必ず残す』（空ページ以外は必ず何か出す）。
    名柄別順位表など rect 過多ページは lattice を避けグリッド/行テキストへ退避（暴走回避）。"""
    import pdfplumber
    out = {}
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        for pi, pg in enumerate(pdf.pages):
            tag = f"p{pi + 1}"
            # 罫線が1万本級でも lattice は数秒で通り、きれいな表が取れる。極端な暴走だけ退避。
            dfs = [] if len(pg.rects) > 40000 else _nse_monthly_tables(pg)
            if dfs:
                for ti, df in enumerate(dfs):
                    out[f"{tag}_{ti + 1}"] = df.astype(str)
                continue
            lines = (pg.extract_text() or "").splitlines()
            g = _grid_from_lines(lines)
            if g is not None and not g.empty:
                out[tag] = g.astype(str)
            else:                                        # 最終保全：行テキストを1列で残す
                txt = [ln for ln in lines if ln.strip() and not _NOISE_RE.search(ln)]
                if txt:
                    out[tag] = pd.DataFrame({"行": txt})
    return out


# ── 債券相場表（boq）────────────────────────────────────────────────────────
# 【実物確認：boq_20261029.pdf（16ページ）】
# 1銘柄が2行で書かれる。
#   1行目: コード 発行年月 償還期日 利率 発行価格＋銘柄名 始値 高値 安値 終値 最終気配 前日比 売買高(額面) 売買代金
#   2行目: 英略称 (始値利回) (高値利回) (安値利回) (終値利回) (最終気配利回) (前日比利回)
# 発行価格と銘柄名はすき間なしでつながる（例 "100.090利付２年第４６６回"）ので正規表現で割る。
# 汎用 tables パーサだと見出しが縦書きのため「始_(利」「値_回)」のように列名が割れる。
# ここで列名を固定し、利回を値とは別の列として横に並べる。
BOQ_COLS = ["証券コード", "発行年月", "償還期日", "利率", "発行価格", "銘柄名", "英略称",
            "始値", "始値利回", "高値", "高値利回", "安値", "安値利回",
            "終値", "終値利回", "最終気配", "最終気配利回", "前日比", "前日比利回",
            "売買高額面", "売買代金", "区分"]
_BOQ_V = r"(?:[-+]?[\d,]+(?:\.\d+)?|[－―—ー-])"
_BOQ_HEAD = re.compile(
    r"^(\d{6,9})\s+(\d{2}/\d{2})\s+(\d{2}/\d{2}/\d{2})\s+"
    r"([\d.]+|[－―—ー-])\s+([\d.]+|[－―—ー-])\s*(\S*?)\s+"
    rf"({_BOQ_V}(?:\s+{_BOQ_V}){{7}})\s*$")
# 2行目。括弧の中は利回（売買が無い銘柄は (－)）
_BOQ_YIELD = re.compile(r"^(\S+)\s+((?:\(\s*" + _BOQ_V + r"\s*\)\s*){4,6})\s*$")
_BOQ_PRICE_NAME = re.compile(r"^([\d,]+\.\d+)(.*)$")      # 発行価格と銘柄名の切り離し
# 区分見出し。2通りある。
#   「国 債」「その他債券」            … 日本語だけの行（英語は次の行）
#   「利 付 国 債 ２ 年 Government2years」… 日本語のあとに英語が続く行
# 列見出しの行（始値 高値 …）も日本語だけなので、見出し語を含む行は区分にしない。
_BOQ_SECTION = re.compile(r"^[ぁ-んァ-ヶ一-龠０-９ａ-ｚＡ-Ｚ・･\s]{2,30}$")
_BOQ_SECTION_EN = re.compile(
    r"^([ぁ-んァ-ヶ一-龠０-９・･\s]{2,30}?)\s+[A-Za-z][A-Za-z0-9&,\.\s\-]*$")
_BOQ_NOT_SECTION = ("始値", "高値", "安値", "終値", "最終気配", "前日比", "売買高",
                    "売買代金", "コード", "発行年月", "償還期日", "利率", "発行価格",
                    "銘柄名", "利回", "債券相場表", "普通債", "立会市場", "普通取引")


def _boq_section(s):
    """区分見出しなら整えて返す。見出しでなければ None。"""
    if any(w in s for w in _BOQ_NOT_SECTION):
        return None
    m = _BOQ_SECTION_EN.match(s)
    if m:
        return m.group(1).replace(" ", "")
    if _BOQ_SECTION.match(s) and len(s.replace(" ", "")) >= 2:
        return s.replace(" ", "")
    return None


def _boq_dash(v):
    """－ を None にして数値は数値にする。利回は () を外す。"""
    s = str(v).strip().strip("()").strip()
    if s in _DASH or s == "":
        return None
    return _num(s)


def parse_boq(raw):
    """債券相場表（boq_YYYYMMDD.pdf）を1銘柄1行の表にする。
    値の行と利回の行を突き合わせて横に並べる。利回が取れない銘柄は空欄のまま残す。"""
    import pandas as pd

    recs, section = [], ""
    pending = None                       # 値の行。次の行に利回が来たら合体する
    for line in extract_text_lines(raw):
        s = line.strip()
        if not s:
            continue
        m = _BOQ_HEAD.match(s)
        if m:
            if pending is not None:
                recs.append(pending)     # 利回の行が来なかった銘柄もそのまま残す（理念3）
            code, ym, red, rate, price, name, vals = m.groups()
            # 発行価格と銘柄名がつながっている場合を割る
            if not name and price and not _VAL_RE.match(price):
                pm = _BOQ_PRICE_NAME.match(price)
                if pm:
                    price, name = pm.group(1), pm.group(2)
            v = vals.split()
            pending = {"証券コード": code, "発行年月": ym, "償還期日": red,
                       "利率": _boq_dash(rate), "発行価格": _boq_dash(price),
                       "銘柄名": name or None, "英略称": None, "区分": section or None,
                       "始値": _boq_dash(v[0]), "高値": _boq_dash(v[1]),
                       "安値": _boq_dash(v[2]), "終値": _boq_dash(v[3]),
                       "最終気配": _boq_dash(v[4]), "前日比": _boq_dash(v[5]),
                       "売買高額面": _boq_dash(v[6]), "売買代金": _boq_dash(v[7])}
            continue
        if pending is not None:
            y = _BOQ_YIELD.match(s)
            if y:
                pending["英略称"] = y.group(1)
                ys = re.findall(r"\(\s*(" + _BOQ_V + r")\s*\)", y.group(2))
                for key, val in zip(("始値利回", "高値利回", "安値利回", "終値利回",
                                     "最終気配利回", "前日比利回"), ys):
                    pending[key] = _boq_dash(val)
                recs.append(pending)
                pending = None
                continue
            recs.append(pending)         # 利回行が無い＝そのまま確定
            pending = None
        sec = _boq_section(s)             # 「利 付 国 債 ２ 年 …」→「利付国債２年」
        if sec:
            section = sec
    if pending is not None:
        recs.append(pending)
    if not recs:
        return pd.DataFrame()
    df = pd.DataFrame(recs)
    for c in BOQ_COLS:
        if c not in df.columns:
            df[c] = None
    return df[BOQ_COLS]


# ── 概算精算表（est-set）────────────────────────────────────────────────────
# 【実物確認：est-set_20261029.pdf（10ページ）】
# 区分の行名が縦書き＋和英2段で、しかも隣の行と文字単位で混ざって見える
# （extract_text だと "グ S ロ t Ma ー a r nd k ス a e r t 市 d 場 …" のように壊れる）。
# そこで座標で読む：単語を y でまとめ、x のすき間で文字片をつなぎ直し、
# 数値の x 中心を列ごとにまとめてから各行の数値を列に割り当てる。
# これで数値が一部しか入っていない行（TOKYO PRO Market など）も正しい列に入る。
ESTSET_COLS = ["普通取引", "当日決済取引", "発行日決済取引", "立会外分売", "立会市場計",
               "ToSTNeT市場", "合計", "当月累計", "当月一日平均", "当月立会日数",
               "今期累計", "今期一日平均", "今期立会日数"]
# 債券のページ（債券等売買高概算・精算）は発行日決済取引と立会外分売の列が無い（11列）。
# 【実物確認：est-set の 5・10ページ目（2026-12-15 配信分）】見出しの下の単位の行
# 「万円[\10thous.]」「日[Days]」が列ごとに1つずつ、数と右端をそろえて並んでいる。
ESTSET_BOND_COLS = ["普通取引", "当日決済取引", "立会市場計", "ToSTNeT市場", "合計",
                    "当月累計", "当月一日平均", "当月立会日数", "今期累計", "今期一日平均", "今期立会日数"]
_ES_UNIT = re.compile(r"^(万円|千円|円|千株|株|日)\[")
_ES_NUM = re.compile(r"^[-+]?[\d][\d,]*(?:\.\d+)?$|^[－―—ー-]$")
_ES_TITLE = re.compile(r"^[ぁ-んァ-ヶ一-龠\s]{4,30}$")


def _es_rows(page, ytol=0.8, xgap=1.0):
    """1ページの単語を y でまとめ、x のすき間で文字片をつなぎ直して行の一覧にする。"""
    from collections import defaultdict
    buckets = defaultdict(list)
    for w in page.extract_words(use_text_flow=False, keep_blank_chars=False):
        buckets[round(w["top"] / ytol)].append(w)
    out = []
    for key in sorted(buckets):
        merged = []
        for w in sorted(buckets[key], key=lambda w: w["x0"]):
            if merged and w["x0"] - merged[-1]["x1"] < xgap:
                merged[-1]["text"] += w["text"]
                merged[-1]["x1"] = w["x1"]
            else:
                merged.append({"text": w["text"], "x0": w["x0"], "x1": w["x1"],
                               "top": w["top"]})
        out.append(merged)
    return out


def _es_columns(rows, ncol):
    """数値が ncol 個ちょうど並ぶ行から、列の x 中心を決める。"""
    for toks in rows:
        nums = [t for t in toks if _ES_NUM.match(t["text"])]
        if len(nums) == ncol:
            return [(t["x0"] + t["x1"]) / 2 for t in nums]
    return []


_ES_JP = re.compile(r"[ぁ-んァ-ヶ一-龠]")


def _es_label(rows, toks, nums):
    """数値行の左にある日本語を拾い、(区分, 市場) に分けて返す。
    行名は和英2段＋縦書きの市場名が混ざり、行の間隔が 5pt ほどしかないため、
      ・数値の左にある
      ・前後 9pt 以内にある
      ・2文字以上の日本語（1文字は縦書き見出しの断片なので捨てる）
    に絞ったうえで、**y が一番近いもの**を区分（普通株／優先株等／計）にする。
    それより左にあるものは市場名（プライム市場など）として別の列に入れる。
    英語の行名は捨てる（和名で足りる）。
    【未確認】縦書きが激しく崩れるページでは市場名が取れないことがある。"""
    left = min(t["x0"] for t in nums)
    top = toks[0]["top"]
    cand = []
    for rr in rows:
        dy = abs(rr[0]["top"] - top)
        if dy > 9:
            continue
        for t in rr:
            s = t["text"].strip()
            if (t["x1"] <= left and len(s) >= 2 and _ES_JP.search(s)
                    and not _ES_NUM.match(s)):
                cand.append((dy, t["x0"], s))
    if not cand:
        return None, None
    dmin = min(c[0] for c in cand)
    near = sorted({(x, s) for d, x, s in cand if d == dmin})
    kubun = " ".join(s for _, s in near)
    xmin = near[0][0]
    rest = sorted({(x, s) for d, x, s in cand if d != dmin and x < xmin})
    return kubun or None, (" ".join(s for _, s in rest) or None)


def parse_estset(raw, bond_units=False, page_filter=None):
    """概算精算表（est-set_YYYYMMDD.pdf）を列見出し付きの表にする。
    bond_units=True のときは、債券のページを単位の行で列に分けて名前を付ける
    （整形版「日報_概算精算表_整形」用。元のシートは C1… のまま変えない）。
    ページごとに表題（株券等売買高概算など）を拾い、「表」列に入れて全ページを縦に積む。
    列数が想定（13）と違うページは C1…Cn の仮名にして、落とさずに残す（理念3）。"""
    import pandas as pd
    import pdfplumber

    recs = []
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        for page in pdf.pages:
            if page_filter is not None:
                # 福証・札証の日報：概算・精算のページだけ読む（core/exdaily.py）
                ptext = page.extract_text() or ""
                m = page_filter(ptext)
                if not m:
                    continue
            rows = _es_rows(page)
            title = ""
            if page_filter is not None and hasattr(m, "group"):
                title = "株券等売買高・売買代金" + m.group(1)
            for toks in ([] if title else rows[:14]):
                s = "".join(t["text"] for t in toks).replace(" ", "")
                if _ES_TITLE.match(" ".join(t["text"] for t in toks)) and len(s) >= 4:
                    title = s
                    break
            centers = _es_columns(rows, len(ESTSET_COLS))
            names = list(ESTSET_COLS)
            rights = None
            if not centers and bond_units:       # 債券のページ：単位の行の右端で列を決める
                for toks in rows:
                    units = [t for t in toks if _ES_UNIT.match(t["text"])]
                    if len(units) == len(ESTSET_BOND_COLS):
                        rights = [t["x1"] for t in units]
                        names = list(ESTSET_BOND_COLS)
                        break
            if rights:
                for toks in rows:
                    nums = [t for t in toks if _ES_NUM.match(t["text"])]
                    if not nums or not any(abs(t["x1"] - r) < 6 for t in nums for r in rights):
                        continue
                    rec = {"表": title or None, "市場": None, "区分": None}
                    for t in nums:
                        i = min(range(len(rights)), key=lambda j: abs(rights[j] - t["x1"]))
                        rec[names[i]] = _boq_dash(t["text"])
                    rec["区分"], rec["市場"] = _es_label(rows, toks, nums)
                    recs.append(rec)
                continue
            if not centers:                      # 13列で揃う行が無いページ
                widths = [len([t for t in r if _ES_NUM.match(t["text"])]) for r in rows]
                n = max(widths) if widths else 0
                if n < 3:
                    continue
                centers = _es_columns(rows, n)
                names = [f"C{i + 1}" for i in range(n)]
            if not centers:
                continue
            for toks in rows:
                nums = [t for t in toks if _ES_NUM.match(t["text"])]
                if len(nums) < 3:
                    continue
                rec = {"表": title or None, "市場": None, "区分": None}
                for t in nums:                   # 一番近い列に入れる
                    cx = (t["x0"] + t["x1"]) / 2
                    i = min(range(len(centers)), key=lambda j: abs(centers[j] - cx))
                    rec[names[i]] = _boq_dash(t["text"])
                rec["区分"], rec["市場"] = _es_label(rows, toks, nums)
                recs.append(rec)
    if not recs:
        return pd.DataFrame()
    df = pd.DataFrame(recs)
    head = ["表", "市場", "区分"]
    cols = head + [c for c in df.columns if c not in head]
    return df[cols]


def parse_short_selling(raw, progress=None):
    """JPX 空売り集計（日次）の2本を読む。

      YYMMDD-m.pdf … 空売り集計（その日の市場全体1行）
      YYMMDD-g.pdf … 空売り業種別集計（33業種＋その他の行）
    どちらも同じ形の表（見出し2段）:
      年月日/業種名 | 実注文 売買代金(a) 比率 | 空売り(価格規制あり) 売買代金(b) 比率 |
      空売り(価格規制なし) 売買代金(c) 比率 | 合計(d)
    金額は百万円。比率は%の数（53.6）にする。空売り比率(%)＝(b+c)/d を計算して足す。
    """
    import io
    import re as _re

    import pandas as pd
    import pdfplumber
    cols = ["実注文_売買代金(百万円)", "実注文_比率(%)",
            "空売り_価格規制あり_売買代金(百万円)", "空売り_価格規制あり_比率(%)",
            "空売り_価格規制なし_売買代金(百万円)", "空売り_価格規制なし_比率(%)",
            "合計_売買代金(百万円)"]

    def num(v):
        t = str(v or "").replace(",", "").replace("%", "").replace("\n", "").strip()
        try:
            return float(t)
        except ValueError:
            return None
    rows, day = [], ""
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        for page in pdf.pages:
            text = page.extract_text() or ""
            m = _re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日\s*分", text)
            if m and not day:
                day = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
            for tb in page.extract_tables() or []:
                for r in tb:
                    if not r or len(r) < 8:
                        continue
                    head = str(r[0] or "").strip()
                    vals = [num(x) for x in r[1:8]]
                    if not head or head in ("年月日", "業種名") or sum(v is not None for v in vals) < 7:
                        continue
                    rows.append([head] + vals)
    if not rows:
        return pd.DataFrame()
    key = "年月日" if _re.match(r"\d{4}年", rows[0][0]) else "業種名"
    df = pd.DataFrame(rows, columns=[key] + cols)
    if key == "年月日":
        df.insert(0, "日付", [
            "%s-%02d-%02d" % (m.group(1), int(m.group(2)), int(m.group(3)))
            if (m := _re.match(r"(\d{4})年(\d{1,2})月(\d{1,2})日", x)) else "" for x in df[key]])
    else:
        df.insert(0, "日付", day)
    d = df["合計_売買代金(百万円)"]
    df["空売り比率(%)_計算"] = ((df["空売り_価格規制あり_売買代金(百万円)"]
                              + df["空売り_価格規制なし_売買代金(百万円)"]) / d * 100).round(1)
    return df


PARSERS = {"quotes": parse_quotes, "raw": parse_raw, "tables": parse_tables,
           "nse_daily": parse_nse_daily, "nse_monthly": parse_nse_monthly,
           "boq": parse_boq, "estset": parse_estset, "short_selling": parse_short_selling}


# ── 名証 月報の「年・月ごとの行」の表（文字の行から読む）──────────────────────
# 罫線ベースの月報パーサでは、見出しが日英2段・縦書きのページで列名が細切れになる
# （「出所 / /Mon / th: / 20 / 26/10 …」2026-12-15 の台帳）。数字の行は1行1件で
# きれいに並んでいるので、ページの文字を行ごとに読み、決まった列名を当てる。
_NSE_ROW_TABLES = {
    # 月報株式投信 p7：貸借・名古屋周辺・単独上場銘柄の売買高・売買代金
    "株式投信_売買高売買代金": {
        "title": "貸借・名古屋周辺・単独上場銘柄売買高・売買代金",
        "cols": ["総売買高_千株", "総売買代金_千円"] + [
            f"{g}_{c}" for g in ("貸借銘柄", "名古屋周辺銘柄", "単独上場銘柄")
            for c in ("銘柄数", "売買高_千株", "売買高_比率%", "売買代金_千円", "売買代金_比率%")],
    },
    # 月報参考統計 p9：上場会社 発行済株式数増減状況
    "参考統計_発行済株式数増減": {
        "title": "発 行 済 株 式 数 増 減 状 況",
        "cols": [f"{g}_{c}" for g in ("有償", "株主割当", "公募", "第三者割当等", "新株予約権付社債の権利行使",
                                      "転換社債型新株予約権付社債の権利行使", "優先株式の株式転換", "株式分割",
                                      "その他", "合計")
                 for c in ("件数", "千株")],
    },
}


def _row_tokens(line):
    toks = line.split()
    out, i = [], 0
    while i < len(toks):
        t = toks[i]
        if t == "▲" and i + 1 < len(toks):         # ▲ 1,016,154 は負の数
            out.append("-" + toks[i + 1])
            i += 2
            continue
        out.append(t)
        i += 1
    return out


def parse_nse_rows(raw, key):
    """名証の月報PDFから、決まった表を「区分 / 年 / 月 / 列…」で読む。見つからなければ None。"""
    import io
    spec = _NSE_ROW_TABLES[key]
    n = len(spec["cols"])
    try:
        import pdfplumber
        pdf = pdfplumber.open(io.BytesIO(raw))
    except Exception:
        return None
    rows = []
    with pdf:
        for pg in pdf.pages:
            text = pg.extract_text() or ""
            if spec["title"] not in text:
                continue
            section, year = "", ""
            for line in text.splitlines():
                m = re.match(r"^【(.+?)】", line.strip())
                if m:
                    section, year = m.group(1).split(" ")[0], ""
                    continue
                t = _row_tokens(line.strip())
                if not t or not re.fullmatch(r"\d{1,4}", t[0]):
                    continue
                if len(t) == n + 2 and re.fullmatch(r"\d{4}", t[0]) and re.fullmatch(r"\d{1,2}", t[1]):
                    year, month, vals = t[0], t[1], t[2:]
                elif len(t) == n + 1 and re.fullmatch(r"\d{4}", t[0]):
                    year, month, vals = t[0], "", t[1:]
                elif len(t) == n + 1 and re.fullmatch(r"\d{1,2}", t[0]) and year:
                    month, vals = t[0], t[1:]
                else:
                    continue
                if not all(re.fullmatch(r"-?[\d,.]+|-", v) for v in vals):
                    continue
                rec = {"区分": section, "年": year, "月": month}
                rec.update(dict(zip(spec["cols"], vals)))
                rows.append(rec)
    if not rows:
        return None
    df = pd.DataFrame(rows)
    if not df["区分"].astype(bool).any():
        df = df.drop(columns=["区分"])
    return df

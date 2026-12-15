# -*- coding: utf-8 -*-
"""崩れた見出しを組み直す（整形版 `_整形` を作るときに使う）。

配布のExcel・CSV・HTMLの表は、見出しが2〜4段に分かれていたり、英訳の行が
はさまっていたり、上に題・日付・単位の行が乗っていたりする。そのまま読むと
列名が「列3」「nan.2」のようになる。ここでは

  1. 中身の始まり（数が並ぶ行が続くところ）を見つけ、そのすぐ上の見出しの行を集める
     （題・日付・単位・会社名の行は見出しに入れない）
  2. 英訳だけの行・英訳の部分を落とし、上の段の結合をほどいて段をつなぐ
     （親の段で新しい組が始まったら引き伸ばしを止める）
  3. それでも名前の無い列だけ、中身から名前を推す
     （コード・銘柄名・日付・値の右の％・株数/金額の別・ファイルの注記に意味が書いてある記号）
  4. 表の下の注記の行を落とし、1銘柄2行（株数・金額）は1行にまとめる

**元のシートには使わない。** 仲良し君が読む元の名前と列は変えない。
ここで作った表は `_整形` として足すだけ。前の作り方より列名が良くなるときだけ使う
（`better()` で比べる）。
"""
import re

import pandas as pd

_JA = re.compile(r"[぀-ヿ一-鿿々〆ー]")
_LATIN = re.compile(r"[A-Za-z]")
_NUM = re.compile(r"^[+\-−▲△]?[\d,]*\.?\d+%?$")
_NONE = re.compile(r"^(nan(\.\d+)?|none|nat)$", re.I)
# 見出しとしては名前が無いのと同じもの（pandas の番号・Unnamed・前に振った「列3」）
_BLANK = re.compile(r"^(nan([._]\d+)?|none|nat|unnamed:.*|列\d+|col_\d+|\d{1,2}|C\d{1,2})$", re.I)
_CODE = re.compile(r"^(\d{4}[0-9A-Z]?|\d{3}[A-Z]\d?|\d{3}[A-Z][0-9A-Z]\d)$")
_DATE = re.compile(r"^((19|20)\d\d[/\-.年]\d{1,2}([/\-.月]\d{1,2}日?)?( \d\d:\d\d(:\d\d)?)?|\d{1,2}月\d{1,2}日|"
                   r"(令和|平成|R|H)\s*\d{1,2}[年.]\d{1,2}[月.]\d{1,2}日?.*)$")


def cell(v):
    """中身のセルを文字にする。空・nan は空。2022.0 は 2022。"""
    if v is None:
        return ""
    if isinstance(v, float):
        if v != v:
            return ""
        if v.is_integer():
            return str(int(v))
    t = str(v).replace("\r", "\n").strip()
    if _NONE.match(t):
        return ""
    if re.fullmatch(r"\d+\.0", t):
        t = t[:-2]
    return t


def head_cell(v):
    """見出しのセル。Unnamed・nan.2・列3・0〜99 の番号は名前が無いのと同じ。"""
    t = cell(v)
    return "" if _BLANK.match(t) else t


def ja_part(t):
    """「売残高 Outstanding Sales」「前日比\\nDaily change」の日本語側。日本語が無ければそのまま。"""
    if not t:
        return ""
    lines = [s.strip() for s in t.split("\n") if s.strip()]
    ja = [s for s in lines if _JA.search(s)]
    s = " ".join(ja) if ja else " ".join(lines)
    if _JA.search(s):
        words = s.split()
        keep = []
        for w in words:
            if _JA.search(w) or not keep:
                keep.append(w)
            elif re.fullmatch(r"[\(（][^)）]*[\)）]", w):
                keep.append(w)               # 単位の（千株）は残す
            else:
                break
        s = "".join(keep)
    return re.sub(r"[\s　]+", " ", s).strip(" :：-_")


def english_only(t):
    return bool(t) and not _JA.search(t) and bool(_LATIN.search(t))


def numeric_like(t):
    """数・コード・日付、または欠損の印（- ― *）。中身の行の見分けに使う。"""
    if re.fullmatch(r"[-－―—–‐−*＊]+", t):
        return True
    t2 = re.sub(r"\s*(口|円|株|千円|万円|百万円|件|社|人)$", "", t)    # 「0 口」「1,200 株」（福証の月次）
    return bool(_NUM.match(t2.replace(" ", ""))) or bool(_CODE.match(t)) or bool(_DATE.match(t))


_META = re.compile(r"(単位|Unit\s*[:：]|株式会社|Co\.,? ?Ltd|現在$|As of|基準日|証券取引所$|会員制法人|"
                   r"^[\(（]?(ポイント|単元|[人株円%％千百万億口件社倍,、・\s])+[\)）]?(\s+[A-Za-z ,.%]+)?$|^[34]\d{4}$)")   # 「人 persons」。末尾はExcelの日付の通し番号


def row_kind(cells, ncol):
    """'H'（見出しらしい）'D'（中身）'T'（題：1〜2セルだけ）'M'（日付・単位・会社名の行）'E'（空）。"""
    filled = [c for c in cells if c]
    if not filled:
        return "E"
    if (len(filled) == 1 and ncol >= 3) or (len(filled) <= 2 and ncol >= 6):
        return "T"
    import unicodedata
    filled = [unicodedata.normalize("NFKC", c) if re.search(r"[ｦ-ﾟ]", c) else c for c in filled]   # ﾎﾟｲﾝﾄ
    if ncol >= 4 and len(filled) <= max(3, ncol // 3) \
            and any(_META.search(c) or _DATE.match(c) for c in filled):
        return "M"
    if ncol >= 4 and all(_META.search(c) or english_only(c) for c in filled) \
            and any(_META.search(c) for c in filled):
        return "M"                         # 英語の題と単位だけの行
    if _year_head(filled):
        return "H"
    numc = [c for c in filled if numeric_like(c)]
    if len(numc) >= 2 and all(re.fullmatch(r"(19|20)\d\d", c) for c in numc) \
            and sum(1 for c in filled if _JA.search(c)) >= 2:
        return "H"                         # 「コード 会社名 2024 2025 増減」：数は年だけ
    nums = sum(1 for c in filled if numeric_like(c))
    if nums / len(filled) > 0.34:
        return "D"
    return "H"


def _year_head(filled):
    """「年度 / 2022 / 2023 / 2024」の行（年が横に並ぶ表の見出し）。"""
    lab = [c for c in filled if not re.fullmatch(r"(19|20)\d\d", c)]
    years = len(filled) - len(lab)
    return years >= 2 and len(lab) <= 3 and any(re.search(r"(年度|年|Year)", c) for c in lab)


def _parent_row(top, lower):
    """1〜2セルだけの行が、下の見出しの「まとめの段」か（題名の行ではないか）。
    どのセルも短く、真下の列に下の段のどれかの名前がある。"""
    cells = [(j, c) for j, c in enumerate(top) if c]
    if not cells:
        return False
    for j, c in cells:
        if len(ja_part(c)) > 20 or _META.search(c) or _DATE.match(c):
            return False
        if not any(j < len(r) and r[j] for r in lower):
            return False                     # 真下に下の段の名前が無い＝題名
    return True


def find_block(grid, look=30):
    """見出しの行（上から）と、中身の始まりの行を返す。見つからなければ None。"""
    n = min(len(grid), look + 3)
    rows = [[cell(v) for v in grid.iloc[i]] for i in range(n)]
    ncol = grid.shape[1]
    kinds = [row_kind(r, ncol) for r in rows]
    for d in range(n):
        if kinds[d] != "D":
            continue
        # 中身が続くこと（次の2行のうち空でない行が D）
        nxt = [k for k in kinds[d + 1:d + 4] if k != "E"]
        if nxt and nxt[0] != "D":
            continue
        head = []
        i = d - 1
        start = d
        while i >= 0 and len(head) < 4:
            if kinds[i] == "H" or (kinds[i] == "T" and head and _parent_row(rows[i], [rows[h] for h in head])):
                head.insert(0, i)
            elif kinds[i] == "T" and not head and i >= d - 2:
                start = i                 # 見出しと中身のあいだの区分の行（「貸借銘柄 1686」）は中身に入れる
            elif kinds[i] == "M" and not head and i == d - 1 \
                    and sum(1 for c in rows[i] if c) >= 3 and all(not c or _UNIT_ONLY.match(c) for c in rows[i]):
                head.insert(0, i)         # 中身のすぐ上の単位だけの行（人 ％ 人 ％）。上の見出しは下で探す
                i -= 1
                break
            elif kinds[i] != "E":
                break
            i -= 1
        if not head:
            continue                      # 上の題・日付の行（「…日報 | 2026/12/15」）が中身に見えただけ。下を探す
        if all(not c or _UNIT_ONLY.match(c) for c in rows[head[0]]) and len(head) == 1:
            # 見出しが単位の行（人 ％ 人 ％）だけ：その上の1〜2行の中身（会社数 4022 3975）を越えて、
            # 年の見出し（年度 2024 2025 増減）を探す。越えた行は中身に入れる（株式分布状況調査の表1）
            k = head[0] - 1
            skipped = []
            while k >= 0 and kinds[k] in ("D", "E") and len(skipped) < 2:
                if kinds[k] == "D":
                    skipped.insert(0, k)
                k -= 1
            if k >= 0 and kinds[k] == "H" and skipped:
                return [k, head[0]], skipped[0], rows
        return head, start, rows
    return None


def build(rows, head, ncol):
    """見出しの行から列名を作る。"""
    lv = [[rows[h][j] if j < len(rows[h]) else "" for j in range(ncol)] for h in head]
    # 英語だけの行（訳の行）は、日本語の行があれば落とす
    has_ja = [any(_JA.search(c) for c in r) for r in lv]
    if any(has_ja):
        lv = [r for r, ja in zip(lv, has_ja) if ja or not all(english_only(c) or not c for c in r)]
    lv = [[ja_part(c) for c in r] for r in lv]
    k = len(lv)
    # 上の段の結合をほどく：下の段に名前がある列へ右に引き伸ばす。
    # 親の段で新しい組が始まったところで止める（「合計」の下に「無担保」が伸びない）
    orig = [list(r) for r in lv]
    for a in range(k - 1):
        carry = ""
        for j in range(ncol):
            if not lv[a][j] and any(orig[b][j] for b in range(a)):
                carry = ""
            if lv[a][j]:
                carry = lv[a][j]
            elif carry and any(lv[b][j] for b in range(a + 1, k)):
                lv[a][j] = carry          # 下の段に名前がある＝結合の内側
            elif carry and j + 1 < ncol and not lv[a][j + 1] \
                    and any(lv[b][j + 1] for b in range(a + 1, k)):
                pass                      # 値と％の組の％側。結合はまだ続く
            else:
                carry = ""
    names = []
    for j in range(ncol):
        parts = []
        for a in range(k):
            p = lv[a][j]
            if not p:
                continue
            if english_only(p) and any(_JA.search(q) for q in parts):
                continue                      # 日本語の名前の下の英訳
            if parts and (p == parts[-1] or p in parts):
                continue
            parts.append(p)
        names.append("_".join(parts))
    # 「売残高 | 前週比 | 買残高 | 前週比」：親の段の無い前週比・前日比は、左の列のもの
    for j in range(1, ncol):
        if names[j] in _CHANGE and names[j - 1] and names[j - 1].split("_")[-1] not in _CHANGE:
            names[j] = f"{names[j - 1]}_{names[j]}"
    return names


_CHANGE = {"前日比", "前週比", "前月比", "前年比", "前年同月比"}


# 信用残の配布ファイル（JAX・ODX）の銘柄欄の記号。意味はファイルの注記に書いてある
#   「規」は東証規制銘柄。「日」は東証日々公表銘柄。「株」は日証金の貸株申込制限、「喚」は貸株注意喚起。
#   「A」は1株、「J」は10株…「B」は100株…を1単位とする銘柄。
_MARKS = [
    ({"規", "日"}, "東証の規制・日々公表"),
    ({"株", "喚"}, "日証金の貸株制限・注意喚起"),
    ({"A", "J", "K", "B", "M", "C", "D", "T", "F"}, "売買単位の記号"),   # 札証は「Cは100株、Dは500株」
]


def _numbering(vals, raw):
    """「(1)・(2)・a・b」や「1・2・3…」と順に振った番号の列か。"""
    if len(vals) < 3 or any("." in v and not v.endswith(".0") for v in raw[:50]):
        return False
    marked = sum(1 for v in vals if re.fullmatch(
        r"[\(（]([0-9]{1,3}|[a-zａ-ｚ])[\)）](\s*[+＋]\s*[\(（]([0-9]{1,3}|[a-zａ-ｚ])[\)）])*|[a-zａ-ｚ][.．]?|[①-⑳]", v))
    if marked / len(vals) >= 0.8:
        return True
    ints = [int(v) for v in vals if re.fullmatch(r"\d{1,4}", v)]
    if len(ints) / len(vals) < 0.9 or len(ints) < 3:
        return False
    steps = sum(1 for a, b in zip(ints, ints[1:]) if b == a + 1)
    return steps / (len(ints) - 1) >= 0.8


def infer(body, names):
    """名前の無い列を中身から推す（コード・銘柄名・日付だけ。分からなければ空のまま）。"""
    out = list(names)
    have = set(n for n in names if n)
    first_num = _first_numeric(body)
    for j, n in enumerate(names):
        if n:
            continue
        raw = [str(v).strip() for v in body.iloc[:, j] if cell(v)
               and not re.fullmatch(r"[-－―—–‐−*＊]+", str(v).strip())][:300]   # 欠損の印は数えない
        vals = [cell(v) for v in body.iloc[:, j]]
        vals = [v for v in vals if v][:300]
        if len(vals) < 2:
            if vals and j < first_num and all(_JA.search(v) for v in vals):
                out[j] = "区分"                 # 行の見出しが1つだけの列
                have.add(out[j])
            continue
        code = sum(1 for v in vals if _CODE.match(v)) / len(vals)
        date = sum(1 for v in vals if _DATE.match(v)) / len(vals)
        jtext = sum(1 for v in vals if (_JA.search(v) or re.search(r"[｡-ﾟ]", v))
                    and not numeric_like(v)) / len(vals)
        distinct = len(set(vals)) / len(vals)
        name_like = sum(1 for v in vals if not numeric_like(v) and len(v) >= 2
                        and not re.search(r"[。:：]", v)) / len(vals)
        import unicodedata
        mark = next((nm for keys, nm in _MARKS
                     if set(unicodedata.normalize("NFKC", v) for v in vals) <= keys), "")   # 札証は全角の「Ｃ」
        pct = [v for v in raw if re.fullmatch(r"-?\d{1,3}(\.\d+)?", v)]
        kind = set(_kind(v) for v in vals)
        if mark:
            out[j] = mark
        elif set(vals) <= {"～", "〜", "~"} and j > 0 and out[j - 1]:
            out[j] = out[j - 1] + "_～"          # 「2026-02-27 ～ 2026-04-30」の間の記号
        elif j > 1 and out[j - 1].endswith("_～") and date >= 0.9:
            out[j] = out[j - 1][:-2] + "_まで"
        elif j > 0 and out[j - 1] and all(re.fullmatch(r"\d{1,2}日", v) for v in vals):
            out[j] = out[j - 1] + "_日"          # 「最高 1,758.98 | 11日」の、その値を付けた日
        elif sum(1 for v in vals if re.fullmatch(r"(18|19|20)\d\d", v)) / len(vals) >= 0.95 \
                and len(set(vals)) / len(vals) >= 0.9:
            out[j] = "西暦"                      # 和暦の年の隣の西暦の年
        elif kind and kind <= {"株数", "金額"}:
            out[j] = "株数・金額"
        elif j > 0 and out[j - 1] and raw and len(pct) / len(raw) >= 0.95 \
                and all(-100 <= float(v) <= 100 for v in pct) \
                and not re.search(r"(比|率|%|％)$", out[j - 1]) \
                and (sum("." in v for v in pct) / max(1, len(pct)) >= 0.6
                     or (any("." in v for v in pct) and _bigger_left(body, j))):
            out[j] = out[j - 1] + "_%"
        elif _numbering(vals, raw):
            out[j] = "番号"
        elif code >= 0.9 and not any("コード" in h for h in have):
            out[j] = "コード"
        elif date >= 0.9 and not any("日付" in h for h in have):
            out[j] = "日付"
        elif jtext >= 0.6 and name_like >= 0.95 and distinct >= 0.7 \
                and any("コード" in h for h in have | set(out)) \
                and not any("銘柄名" in h for h in have):
            out[j] = "銘柄名"
        elif j + 1 < len(names) and re.search(r"限月", names[j + 1] or "") and jtext >= 0.8:
            out[j] = "商品"                     # 先物の建玉の表（商品名 → 限月取引）
        elif any(h == "日付" for h in have | set(out)) and jtext >= 0.8 \
                and sum(len(v) for v in vals) / len(vals) >= 12:
            out[j] = "件名"                     # お知らせの一覧（日付と件名）
        elif jtext >= 0.6 and distinct >= 0.9 and j + 1 < len(names) and not names[j + 1] \
                and _english_column(body, j + 1) and not any(h in ("名称", "銘柄名") for h in have):
            out[j] = "名称"                     # 「東証プライム市場指数 | Tokyo Stock Exchange Prime Market Index」
        elif sum(1 for v in vals if english_only(v)) / len(vals) >= 0.9 and _name_left(out, j):
            out[j] = _name_left(out, j) + "_英語"   # 会社名・銘柄名の英語（見出しは英訳の行にしか無い）
        elif j < first_num and (jtext >= 0.8 or (
                [v for v in vals if not english_only(v)]
                and sum(1 for v in vals if _JA.search(v)) / max(1, len([v for v in vals if not english_only(v)])) >= 0.8)):
            out[j] = "区分"                     # 左端の行の見出し（制度信用取引残高・自己・委託 …。英訳の行はまじってよい）
        have.add(out[j])
    return out


def _english_column(body, j):
    """その列の9割以上が英語だけ（英語の名前の列）か。"""
    vals = [cell(v) for v in body.iloc[:, j]]
    vals = [v for v in vals if v][:300]
    return len(vals) >= 2 and sum(1 for v in vals if english_only(v)) / len(vals) >= 0.9


def _bigger_left(body, j):
    """左の列の値が、この列の10倍以上の大きさか（「値 | ％」の組）。"""
    import statistics
    def nums(k):
        out = []
        for v in body.iloc[:, k]:
            t = cell(v).replace(",", "")
            try:
                out.append(abs(float(t)))
            except ValueError:
                pass
        return out
    a, b = nums(j - 1), nums(j)
    if len(a) < 3 or len(b) < 3:
        return False
    return statistics.median(a) >= 10 * max(statistics.median(b), 0.1)


def _name_left(names, j):
    """左にある「会社名」「銘柄名」「名称」「業種」の列名（近いもの）。無ければ空。"""
    for k in range(j - 1, -1, -1):
        n = names[k] or ""
        if re.search(r"(会社名|銘柄名|名称|業種)$", n) and not n.endswith("_英語"):
            return n
    return ""


def _first_numeric(body):
    """数が入っている最初の列の位置（左端の行の見出しの列と分けるため）。"""
    for j in range(body.shape[1]):
        vals = [cell(v) for v in body.iloc[:, j]]
        vals = [v for v in vals if v]
        if vals and sum(1 for v in vals if numeric_like(v)) / len(vals) >= 0.6:
            return j
    return body.shape[1]


def trim_notes(body):
    """表の下の注記（文が1〜2セルだけの行）を落とす。"""
    ncol = body.shape[1]
    end = len(body)
    if ncol < 4:
        return body                   # 2〜3列の表は、注記と中身の見分けがつかない
    while end > 0:
        cells = [cell(v) for v in body.iloc[end - 1]]
        k = row_kind(cells, ncol)
        filled = [c for c in cells if c]
        if k in ("T", "M", "E") or (len(filled) <= 2 and any(len(c) >= 15 for c in filled)):
            end -= 1
            continue
        break
    return body.iloc[:end]


_UNIT_LINE = re.compile(r"^([株円％%日口千万億]|ポイント)(\s+([株円％%日口千万億]|ポイント))*$")


def split_pairs(grid):
    """1つのセルに2つの値が入っている列（「売買高 前年度比」の見出しの下に「9,696,800 23.5」）を2列に分ける。
    セルの中の単位だけの行（「株 ％」）は落とす。福証の月次取引状況（2026-12-16）。"""
    import pandas as pd
    cols, changed = [], False
    for j in range(grid.shape[1]):
        vals = []
        for v in grid.iloc[:, j]:
            t = cell(v)
            lines = [x.strip() for x in t.split("\n") if x.strip() and not _UNIT_LINE.match(x.strip())]
            vals.append(" ".join(lines))
        filled = [v for v in vals if v]
        pairs = [v for v in filled if len(v.split()) == 2]
        nums = [v for v in pairs if all(numeric_like(x) for x in v.split())]
        heads = [v for v in pairs if all(_JA.search(x) for x in v.split())]
        if len(filled) >= 3 and len(pairs) / len(filled) >= 0.7 and nums and heads:
            a, b = [], []
            for v in vals:
                ps = v.split()
                if len(ps) == 2 and (all(numeric_like(x) for x in ps) or all(len(x) >= 2 for x in ps)):
                    a.append(ps[0])
                    b.append(ps[1])
                elif v and not any(numeric_like(x) for x in ps):
                    a.append(v.replace(" ", ""))        # 上の段の見出し（「累 計」）は両方の列にかける
                    b.append(v.replace(" ", ""))
                else:
                    a.append(v)
                    b.append("")
            cols += [a, b]
            changed = True
        else:
            cols.append(list(grid.iloc[:, j]))
    if not changed:
        return grid
    return pd.DataFrame({i: c for i, c in enumerate(cols)})


_UNIT_ONLY = re.compile(r"^(人|％|%|株|円|社|単元|ﾎﾟｲﾝﾄ|ポイント|千株|百万円|億円|単元数)$")
_MAIN = re.compile(r"^(参考[－-])?表\s*[０-９0-9]+")
_SUB = re.compile(r"^[＜<][０-９0-9]+[－-][０-９0-9]+[＞>]$")


def split_blocks(grid):
    """1枚のシートに表が横・縦に並ぶもの（株式分布状況調査の資料集「表5～8」：左に表5、右に表6、
    表5の中に＜5-1＞＜5-2＞）を、表ごとに組み直す。[(題, 表), …]。表の題が2つ未満なら None。2026-12-16。"""
    grid = grid.reset_index(drop=True)
    grid.columns = range(grid.shape[1])
    cells = [[cell(v) for v in grid.iloc[i]] for i in range(len(grid))]
    mains = [(i, j, t) for i, r in enumerate(cells) for j, t in enumerate(r) if _MAIN.match(t)]
    subs = [(i, j, t) for i, r in enumerate(cells) for j, t in enumerate(r) if _SUB.match(t)]
    if len(mains) + len(subs) < 2:
        return None
    ncol = grid.shape[1]
    out = []
    for k, (i, j, t) in enumerate(mains):
        right = min([jj for ii, jj, _ in mains if ii == i and jj > j] + [ncol])
        below = [ii for ii, jj, _ in mains if ii > i and j <= jj < right]
        end = min(below + [len(grid)])
        inner = [(ii, tt) for ii, jj, tt in subs if i < ii < end and j <= jj < right]
        spans = []
        if inner:
            for m, (ii, tt) in enumerate(inner):
                stop = inner[m + 1][0] if m + 1 < len(inner) else end
                spans.append((ii + 1, stop, f"{t}_{tt}"))
        else:
            spans.append((i + 1, end, t))
        for a, b, title in spans:
            part = grid.iloc[a:b, j:right]
            part = part.loc[:, [c for c in part.columns if any(cell(v) for v in part[c])]]
            if part.shape[1] < 2 or len(part) < 2:
                continue
            g = pd.concat([pd.DataFrame([[None] * part.shape[1]], columns=part.columns), part], ignore_index=True)
            try:
                got = rebuild(g)
            except Exception:
                got = None
            if got is None or got.empty:
                continue
            out.append((re.sub(r"\s+", "", title), got))
    return out or None


def rebuild(grid, look=30):
    """見出しが崩れた表（header=None で読んだ格子）を組み直す。ほどけなければ None。"""
    if grid is None or grid.empty or grid.shape[1] < 2:
        return None
    grid = grid.reset_index(drop=True)
    grid.columns = range(grid.shape[1])
    grid = split_pairs(grid)
    got = find_block(grid, look)
    ncol = grid.shape[1]
    if got:
        head, d, _ = got
        rows = [[head_cell(v) for v in grid.iloc[i]] for i in head]
        names = build(rows, list(range(len(head))), ncol)
    else:
        top = [head_cell(v) for v in grid.iloc[0]]
        if any(top):
            return None
        # 1行目（列名）が番号だけ。次の行が見出しで、その下が文字の表（中身に数が少ない）か、
        # 見出しの行が無い表（CSVの1行目から中身）か
        nxt = [head_cell(v) for v in grid.iloc[1]] if len(grid) > 2 else []
        if ncol == 2 and nxt and len(nxt[1]) > 15 and not _DATE.match(cell(grid.iloc[1, 0])):
            # 「名称 | TOPIX（東証株価指数、Tokyo Stock Price Index）は…」の2列の表＝項目と内容
            d, names = 1, ["項目", "内容"]
        elif nxt and sum(1 for c in nxt if c) >= max(2, ncol // 2) \
                and not any(numeric_like(cell(v)) for v in grid.iloc[1]) \
                and row_kind([cell(v) for v in grid.iloc[1]], ncol) == "H" \
                and all(row_kind([cell(v) for v in grid.iloc[i]], ncol) in ("H", "E")
                        for i in range(2, min(len(grid), 8))):
            d, names = 2, build([nxt], [0], ncol)
        else:
            d, names = 1, [""] * ncol
    body = grid.iloc[d:].copy()
    if got:
        body = body.drop(index=[i for i in got[0] if i >= d])   # 中身のあいだの単位の行（見出しに使った）
    body.columns = range(ncol)
    keep = [j for j in range(ncol)
            if any(cell(v) for v in body.iloc[:, j]) or names[j]]
    keep = [j for j in keep if any(cell(v) for v in body.iloc[:, j])]
    body = body[keep]
    names = [names[j] for j in keep]
    body = trim_notes(body.reset_index(drop=True))
    names = infer(body, names)
    final, used = [], {}
    for i, n in enumerate(names):
        n = n or f"列{i + 1}"
        c = used.get(n, 0)
        used[n] = c + 1
        final.append(n if c == 0 else f"{n}_{c + 1}")
    body.columns = final
    body = body[[any(cell(v) for v in r) for r in body.itertuples(index=False)]]
    for c in final:
        if re.fullmatch(r"区分(_\d+)?", c) and c not in [n for n in names if n and not n.startswith("区分")]:
            # 行の見出しは、まとまりの最初の行にだけ書かれている。下へ引き継ぐ
            body[c] = pd.Series([None if not cell(v) or english_only(cell(v)) else cell(v) for v in body[c]],
                                index=body.index).ffill().fillna("")
    return pair_rows(body.reset_index(drop=True))


def grid_from_frame(df):
    """読んだ表（列名つき）を header=None の格子に戻す。"""
    top = pd.DataFrame([list(df.columns)], columns=range(df.shape[1]))
    body = df.copy()
    body.columns = range(df.shape[1])
    return pd.concat([top, body], ignore_index=True)


def noname(cols):
    """名前の無い列の数（列3・Unnamed・nan・0〜99 の番号）。"""
    return sum(1 for c in cols if _BLANK.match(str(c).strip()))


_OK_EN = re.compile(r"^(Date|Code|ISIN.*|Open|High|Low|Close|Volume|[A-Z]{2,6}|[A-Z]{2,6}\d{2,4}|(19|20)\d\d(_%)?|.*_%|"
                    r"\(?[A-Ea-e]\)?/\(?[A-Ea-e]\)?(\(%\))?|\([a-z]\)|\d{1,2}(-\d{1,2}|\+)?Y)$")
# ↑ 比率 b/a(%)・(b)/(a)(%)、項目の記号 (h)、金利スワップの残存期間 0-2Y・30+Y


def score(cols):
    """列名の悪さ。小さいほど良い。名前の無い列も、切れ端の名前も3点。"""
    bad = 0
    for c in cols:
        c = str(c)
        if _BLANK.match(c.strip()):
            bad += 3
            continue
        import unicodedata
        c = unicodedata.normalize("NFKC", c)        # （ｈ）・(％) も同じに見る
        parts = [p for p in c.split("_") if p and not re.fullmatch(r"\d{1,2}|%", p)]
        frag = False
        for p in parts:
            if re.fullmatch(r"[\W\d]+", p) and not re.fullmatch(r"(19|20)\d\d", p):
                frag = True                # 「、」「(」「1.6)」
            elif not _JA.search(p) and not _OK_EN.match(p) and len(p) < 12:
                frag = True                # 英語の切れ端（or Month・No.of・R）
            elif _JA.search(p) and len(p) == 1 and len(parts) == 1 \
                    and not re.search(r"[率額数高値日月年金銀銅円株量売買計表]", p):
                frag = True                # 名前が1文字だけの日本語（件・都・ン）。委託_売 の「売」は切れ端ではない
            elif re.search(r"[。，]", p) or (_JA.search(p) and len(p) > 40) \
                    or re.search(r"[ぁ-ん][、]", p) \
                    or p.count("(") + p.count("（") > p.count(")") + p.count("）"):   # 括弧が閉じていない＝途中で切れた
                frag = True                # 文の切れ端（英語の長い名前は市場名などなので切れ端にしない）
        bad += 3 if frag else 0
    return bad


def better(old_cols, new_cols):
    """新しい列名のほうが良いか。名前の無い列が増えるなら使わない。"""
    if not new_cols:
        return False
    return score(new_cols) < score(old_cols)


def _kind(v):
    """「株数Shs.」「金額 Val.」→ 株数・金額。"""
    return re.sub(r"[A-Za-z.\s]+$", "", ja_part(v))


def pair_rows(body):
    """1銘柄2行（株数の行・金額の行）を1行にする。そうでなければそのまま返す。"""
    col = next((c for c in body.columns if c == "株数・金額"), None)
    if col is None:
        return body
    kinds = [_kind(cell(v)) for v in body[col]]
    num_cols = [c for c in body.columns if c != col and
                sum(1 for v in body[c] if numeric_like(cell(v)) and not _CODE.match(cell(v))) >= 1
                and not re.search(r"コード|code|Code", c)]
    id_cols = [c for c in body.columns if c not in num_cols and c != col]
    rows, i = [], 0
    while i < len(body):
        r = body.iloc[i]
        if kinds[i] == "株数":
            out = {c: r[c] for c in id_cols}
            for c in num_cols:
                out[f"{c}_株数"] = r[c]
            if i + 1 < len(body) and kinds[i + 1] == "金額":
                r2 = body.iloc[i + 1]
                for c in num_cols:
                    out[f"{c}_金額"] = r2[c]
                i += 1
            rows.append(out)
        elif kinds[i] != "金額":
            rows.append({c: r[c] for c in id_cols})       # 見出し・区分の行はそのまま
        i += 1
    cols = id_cols + [f"{c}_{k}" for c in num_cols for k in ("株数", "金額")]
    return pd.DataFrame(rows, columns=cols)


def document_text(df):
    """表ではなく文書（お知らせ・調査要綱・凡例・住所の欄）を、1行1文の「本文」の表にする。
    数のセルが2割未満で、文（。・40字を超えるセル）が多いときだけ。そうでなければ None。"""
    if df is None or df.empty:
        return None
    cells = [cell(v) for v in df.astype(object).values.ravel()]
    filled = [c for c in cells if c]
    if len(filled) < 3:
        return None
    nums = sum(1 for c in filled if numeric_like(c.replace(" ", "")))
    texts = sum(1 for c in filled if "。" in c or len(c) > 30 or re.search(r"(ます|ません|です|ください)", c))
    if nums / len(filled) >= 0.2 or texts / len(filled) < 0.15:
        return None
    lines = []
    head = " ".join(dict.fromkeys(c for c in (head_cell(x) for x in df.columns) if c and not c.startswith("_")))
    if head and not re.fullmatch(r"(出所)?", head):
        lines.append(head.replace("出所", "").strip())
    for r in df.astype(object).itertuples(index=False):
        t = " ".join(dict.fromkeys(c for c in (cell(v) for v in r) if c and not re.fullmatch(r"p\d+(_t\d+)?", c)))
        t = re.sub(r"\s+", " ", t).strip()
        if t and (not lines or lines[-1] != t):
            lines.append(t)
    return pd.DataFrame({"本文": [x for x in lines if x]}) if lines else None

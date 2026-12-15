# -*- coding: utf-8 -*-
"""統計PDFの表を「文字の位置」から読む（2026-12-15）。

JPX の月報・名証の月報のような統計PDFは、見出しが日英2段・縦書き・文字間隔あきで、
罫線から読むと列名が細切れになる（「I / o / f D / iv」「上_Fin / 場_ancing」など）。
一方、数字の行は右揃えで1行1件にきれいに並んでいる。そこで、

1. 数字が3つ以上並ぶ行を「データの行」とし、数字の右端の位置から列の位置を決める。
2. 各データの行の数字を、いちばん近い列に入れる（空欄の列がずれない）。
3. 左の見出し（2025 10・10.1・2021.4～2022.3・業種名など）を「区分」とし、年月日を補う。
4. 最初のデータの行より上の日本語の見出しを、位置の重なりで列に割り当てて列名を作る
   （複数の列にまたがる見出しは、その全部の列の頭に付く）。単位（千株・百万円 …）も付ける。

元の表（罫線から読んだもの）はそのまま残し、これは別のシートとして足す。
"""
import io
import re

import pandas as pd

_NUM = re.compile(r"^[▲△\-−－]?[\d,]+(\.\d+)?%?$|^[-－―‐]$")
_JP = re.compile(r"[ぁ-んァ-ヶ一-龥々ー（）・･\uff10-\uff5a]")
_UNIT = {"千株", "百万円", "円", "％", "%", "倍", "千口", "百万口", "社", "銘柄", "件", "千円", "億円", "株", "口", "千単元"}
_TITLE = re.compile(r"^(\d{1,2}(-\d{1,2})?(\(\d\))?)\s*(.+)$")


def _words(page):
    try:
        return page.extract_words(keep_blank_chars=False, use_text_flow=False, x_tolerance=1.5, y_tolerance=2)
    except Exception:
        return []


def _lines(words):
    """words を上から行にまとめる。"""
    rows = []
    for w in sorted(words, key=lambda w: (round(w["top"]), w["x0"])):
        if rows and abs(rows[-1][0] - w["top"]) <= 2.5:
            rows[-1][1].append(w)
        else:
            rows.append([w["top"], [w]])
    return [(top, sorted(ws, key=lambda w: w["x0"])) for top, ws in rows]


def _merge_spaced(ws):
    """「売 買 高」のように1文字ずつ離れて置かれた日本語をつなぐ。"""
    out = []
    for w in ws:
        if (out and len(w["text"]) == 1 and _JP.search(w["text"]) and _JP.search(out[-1]["text"][-1])
                and w["x0"] - out[-1]["x1"] < max(14, (w["x1"] - w["x0"]) * 2.2)):
            p = out[-1]
            out[-1] = dict(p, text=p["text"] + w["text"], x1=w["x1"])
        elif (out and len(out[-1]["text"]) == 1 and _JP.search(out[-1]["text"]) and _JP.search(w["text"][0])
              and w["x0"] - out[-1]["x1"] < max(14, (out[-1]["x1"] - out[-1]["x0"]) * 2.2)):
            p = out[-1]
            out[-1] = dict(p, text=p["text"] + w["text"], x1=w["x1"])
        else:
            out.append(dict(w))
    return out


def _fix_dates(ws):
    """割れた数字をつなぐ。
    - 「4. 7」（4月7日）
    - 「1」「,652,808」のように先頭の1桁だけ離れて置かれた数（JPX月報4・6。隙間は0.1pt）
    - 「▲」「73」のように符号だけ離れた負の数（名証の月報）
    """
    out = []
    for w in ws:
        t = w["text"]
        if out:
            p = out[-1]
            gap = w["x0"] - p["x1"]
            if re.fullmatch(r"[～〜~]?\d{1,2}\.", p["text"]) and re.fullmatch(r"\d{1,2}", t) and gap < 6:
                out[-1] = dict(p, text=p["text"] + t, x1=w["x1"])
                continue
            if gap < 1.0 and re.fullmatch(r"[▲△\-]?[\d,.]+", p["text"]) and re.fullmatch(r"[\d,.]+%?", t):
                out[-1] = dict(p, text=p["text"] + t, x1=w["x1"])
                continue
            if p["text"] in ("▲", "△") and re.fullmatch(r"[\d,.]+", t):
                out[-1] = dict(w, text="-" + t, x0=p["x0"])
                continue
        out.append(dict(w))
    return out


_YEAR = re.compile(r"^(19|20)\d\d$")
_MD = re.compile(r"^\d{1,2}\.\d{1,2}$")
_RANGE = re.compile(r"^(\d{4}\.\d{1,2}|\d{1,2}\.\d{1,2})?[～〜~](\d{4}\.\d{1,2}|\d{1,2}\.\d{1,2})?$|^\d{4}\.\d{1,2}[～〜~]\d{4}\.\d{1,2}$|^\d{1,2}\.\d{1,2}[～〜~]$")
_MARK = {"p", "r", "◎", "※", "＊", "*", "(-)", "（-）"}


def _split_row(ws):
    """1行を（区分の語, 数字の語）に分ける。数字が2つ未満、または区分の後ろに数字以外が混じれば数字は空。

    区分は左から：日本語の見出し（売買高・業種名）→ 年月日（2025 10・2026 10.1・10.1・2・10.5～10.9・
    2021.4～2022.3）。年の後ろの1〜2桁は12以下のときだけ月とみなす。
    """
    ws = [w for w in ws if w["text"] not in ("◎",)]
    # 右端の英語の名前（Mining・Foods …）と脚注の印は数字の並びに入れない
    while ws and (re.fullmatch(r"[A-Za-z&.,'()/\-]+", ws[-1]["text"]) and not _NUM.match(ws[-1]["text"])
                  or ws[-1]["text"] in _MARK):
        ws = ws[:-1]
    i = 0
    while i < len(ws) and (_JP.search(ws[i]["text"]) or (i and re.fullmatch(r"[A-Za-z&.,'()/]+", ws[i]["text"])
                                                           and _JP.search(ws[0]["text"]))):
        i += 1
    jp_head = i > 0
    t = [w["text"] for w in ws]
    if i < len(t) and _YEAR.match(t[i]):
        i += 1
        if i < len(t) and (re.fullmatch(r"\d{1,2}", t[i]) and 1 <= int(t[i]) <= 12 or _RANGE.match(t[i])
                           or _MD.match(t[i]) and 1 <= int(t[i].split(".")[0]) <= 12
                           and 1 <= int(t[i].split(".")[1]) <= 31 and len(t[i].split(".")[1]) <= 2
                           and not re.fullmatch(r"\d{1,2}\.\d", t[i])):
            i += 1
    elif i < len(t) and (_RANGE.match(t[i]) or _MD.match(t[i])):
        i += 1
        while i < len(t) and _RANGE.match(t[i]):            # 「10.5」「～10.9」が割れたもの
            i += 1
    elif i < len(t) and not jp_head and re.fullmatch(r"\d{1,2}", t[i]) and len(t) - i >= 3:
        i += 1                                             # 日だけの行（2・3 …）、月だけの行（11）
    label, rest = ws[:i], [w for w in ws[i:] if w["text"] not in _MARK or w["text"] in ("(-)", "（-）")]
    if not rest or not all(_NUM.match(w["text"]) or w["text"] in ("(-)", "（-）") for w in rest):
        return label, []
    ltxt = " ".join(w["text"] for w in label)
    if "。" in ltxt or ltxt.startswith(("注", "(", "（")) or len(re.sub(r"\s", "", ltxt)) > 30:
        return label, []                                    # 注記の文
    return label, rest


def _cluster(xs, tol=7.0):
    xs = sorted(xs)
    groups = []
    for x in xs:
        if groups and x - groups[-1][-1] <= tol:
            groups[-1].append(x)
        else:
            groups.append([x])
    return [sum(g) / len(g) for g in groups if len(g) >= 2] or [sum(g) / len(g) for g in groups]


def _roll_year(ctx, month):
    """12月のあとに年の書かれていない1〜3月が来たら、年を1つ進める。
    名証の月報債券で「2025 10・11・12・1・2…」の1月以降が2025年のままになっていた（2026-12-16）。
    10月以降から1〜3月に戻るときだけ進める（同じ年の中で項目ごとに月をくり返す表は、5月などに戻る）。"""
    prev = ctx.get("m")
    if prev and prev >= 10 and month <= 3 and ctx.get("y"):
        ctx["y"] = str(int(ctx["y"]) + 1)


def _label_parts(text, ctx):
    """区分の文字から 年・月・日 を補う。ctx は前の行の年月（日別の行は年月が省かれる）。"""
    if re.fullmatch(r"(\S\s)+\S", text.strip()) or (_JP.search(text) and not re.search(r"\d", text)):
        return re.sub(r"\s+", "", text)                    # 業種名などの見出しの行
    t = re.sub(r"(\d)\.\s+(\d)", r"\1.\2", text.strip())          # 「7. 3」→「7.3」
    t = re.sub(r"\s*([～〜~])\s*", r"\1", t)                          # 「10.5 ～10.9」
    # 左に項目の見出し（売買高・売買代金）が並ぶ表：日本語の部分は「項目」として引き継ぐ
    m = re.match(r"^([^\d]*?[ぁ-んァ-ヶ一-龥][^\d]*?)\s+(\d.*)$", t)
    if m:
        ctx["sec"] = re.sub(r"[\sA-Za-z]+", "", m.group(1))
        t = m.group(2)
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})[～〜~](\d{1,2})\.(\d{1,2})", t)   # 週「10.5～10.9」
    if m and ctx.get("y"):
        return (f"{ctx['y']}-{int(m.group(1)):02d}-{int(m.group(2)):02d}～"
                f"{ctx['y']}-{int(m.group(3)):02d}-{int(m.group(4)):02d}")
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\s*[～〜~]", t)            # 週の区切り「10.26～」
    if m and ctx.get("y"):
        return f"{ctx['y']}-{int(m.group(1)):02d}-{int(m.group(2)):02d}～"
    m = re.fullmatch(r"(\d{4})\.(\d{1,2})\s*[～〜~]\s*(\d{4})\.(\d{1,2})", t)
    if m:
        return f"{m.group(1)}.{int(m.group(2))}～{m.group(3)}.{int(m.group(4))}"
    m = re.fullmatch(r"(\d{4})\s+(\d{1,2})\.(\d{1,2})", t)           # 2026 10.1
    if m:
        ctx.update(y=m.group(1), m=int(m.group(2)))
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.fullmatch(r"(\d{4})\s+(\d{1,2})", t)                       # 2025 10
    if m:
        ctx.update(y=m.group(1), m=int(m.group(2)))
        return f"{m.group(1)}-{int(m.group(2)):02d}"
    m = re.fullmatch(r"(\d{4})", t)                                   # 2025
    if m:
        ctx.update(y=m.group(1))
        return m.group(1)
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})", t)                      # 10.1
    if m and ctx.get("y"):
        _roll_year(ctx, int(m.group(1)))
        ctx["m"] = int(m.group(1))
        return f"{ctx['y']}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    m = re.fullmatch(r"(\d{1,2})", t)                                 # 2（日）または 11（月）
    if m and ctx.get("y"):
        if ctx.get("daily") and ctx.get("m"):
            return f"{ctx['y']}-{ctx['m']:02d}-{int(m.group(1)):02d}"
        _roll_year(ctx, int(m.group(1)))
        ctx["m"] = int(m.group(1))
        return f"{ctx['y']}-{int(m.group(1)):02d}"
    return t


_LABEL_HEAD = re.compile(r"^(年月日?|年月末?|年月中|年\s?月|年|日|業種|区分|Date|Year)$")


_ASCII_UNIT = re.compile(r"^(thous\.?|shs\.?|thous\.shs\.|\\?mil\.?|\\|yen|%|times|units?)$", re.I)


def _header_names(lines, anchors, bounds):
    """データの行より上の見出しから列名を作る。

    - 1つの列の上に縦に積まれた日本語は、上から順につなぐ（「上場」「会社数」→ 上場会社数）。
    - まとめの見出し（「売買高」「法人」など、下の段で3列以上に分かれるもの）は、
      同じ行の隣の見出しとの真ん中までを受け持ち、その列の頭に「売買高_」のように付ける。
      表全体にかかる見出しは付けない（題名と同じなので）。
    - 日本語が無い列は英語の語を使う。単位（千株・百万円 …）は (千株) のように後ろに付ける。
    """
    n = len(anchors)
    single, group, ascii_ = ([[] for _ in range(n)] for _ in range(3))
    units = [""] * n

    def home(w):
        c = (w["x0"] + w["x1"]) / 2
        return min(range(n), key=lambda k: 0 if bounds[k][0] - 1 <= c <= bounds[k][1] + 1
                   else min(abs(bounds[k][0] - c), abs(bounds[k][1] - c)))

    per_line = []
    for li, (_, ws) in enumerate(lines):
        items = []
        for w in _merge_spaced(ws):
            text = w["text"].strip()
            if not text:
                continue
            if (text.startswith(("単位", "[", "［", "（千", "(千")) or "]" in text or "］" in text
                    or "mil." in text or "thous" in text or _LABEL_HEAD.match(text)):
                continue                         # 「単位:千株」の注記と、区分の列の見出し（年月・日）
            if text in _UNIT:
                units[home(w)] = units[home(w)] or text
                continue
            items.append((home(w), text, bool(_JP.search(text))))
        per_line.append(items)
    for li, items in enumerate(per_line):
        jp = sorted([(k, t) for k, t, is_jp in items if is_jp])
        for idx, (k, t) in enumerate(jp):
            lo = (jp[idx - 1][0] + k) // 2 + 1 if idx else 0
            hi = (k + jp[idx + 1][0]) // 2 if idx + 1 < len(jp) else n - 1
            below = sorted({kk for items2 in per_line[li + 1:] for kk, _, j2 in items2 if j2 and lo <= kk <= hi})
            # まとめの見出しは、下に分かれた列のほぼ真ん中に置かれている
            centered = below and abs(k - (below[0] + below[-1]) / 2) <= max(1.0, 0.25 * len(below))
            # 「石油・」「証券、」のように行の途中で折り返した語は、まとめの見出しではない
            # 「証券、商品」「その他」は、業種名（証券、商品先物取引業・その他金融業）が2行に折り返したもの
            if len(below) >= 3 and centered and not t.endswith(("・", "、", "･")) \
                    and "、" not in t and t != "その他":
                lo, hi = below[0], below[-1]
                if hi - lo + 1 < n:
                    for kk in range(lo, hi + 1):
                        group[kk].append(t)
            else:
                single[k].append(t)
        for k, t, is_jp in items:
            if not is_jp and not _ASCII_UNIT.match(t) and t not in ascii_[k]:
                ascii_[k].append(t)
    names = []
    for k in range(n):
        leaf = "".join(single[k]) or " ".join(ascii_[k]) or f"列{k + 1}"
        if leaf == "月日" and k and names:
            leaf = re.sub(r"\(.*\)$", "", names[-1]) + "_月日"
            names.append(leaf)
            continue
        names.append("_".join(group[k] + [leaf]))
    out, used = [], {}
    for k in range(n):
        nm = names[k] + (f"({units[k]})" if units[k] and not names[k].endswith("月日") else "")
        c = used.get(nm, 0)
        used[nm] = c + 1
        out.append(nm if c == 0 else f"{nm}_{c + 1}")
    return out


def _label_limit(head_lines, data):
    """区分（年月・日・業種）の列の右端。見出しの「年月」などの右にある、いちばん左の見出しの左端。"""
    lab = None
    for _, ws in head_lines:
        for w in _merge_spaced(ws):
            if _LABEL_HEAD.match(w["text"].strip()):
                lab = w if lab is None or w["x0"] < lab["x0"] else lab
    if lab is None:
        return None
    right = [w["x0"] for _, ws in head_lines for w in _merge_spaced(ws)
             if w["x0"] > lab["x1"] + 2 and w["text"].strip() not in _UNIT and _JP.search(w["text"])]
    return min(right) if right else None


def read_page(page):
    """1ページを（題名, 表）にする。データの行が無ければ None。"""
    lines = [(top, _fix_dates(ws)) for top, ws in _lines(_words(page))]
    data, first_top = [], None
    for top, ws in lines:
        label, nums = _split_row(ws)
        if len(nums) >= 2:
            data.append((top, label, nums))
            if first_top is None:
                first_top = top
    if len(data) < 4:
        return None
    anchors = _cluster([w["x1"] for _, _, nums in data for w in nums])
    if len(anchors) < 2:
        return None
    left = min(w["x0"] for _, _, nums in data for w in nums)
    bounds = []
    for k, a in enumerate(anchors):
        lo = anchors[k - 1] + 1 if k else left - 2
        bounds.append((lo, a + 2))
    title = ""
    for _, ws in lines[:3]:
        t = " ".join(w["text"] for w in ws)
        if _TITLE.match(t) and _JP.search(t):
            title = t
            break
    if not title:                                  # 番号の無い題名（名証の月報）は最初の日本語の行
        title = next((" ".join(w["text"] for w in ws) for _, ws in lines[:3]
                      if _JP.search(" ".join(w["text"] for w in ws))), "")
    # 1ページに、同じ年月の行を持つ表が上下に2つ並ぶことがある（月報03 の 3-6：上が水産・農林業〜電気機器、
    # 下が輸送用機器〜サービス業）。間に見出しの行があるところで分けて、それぞれの見出しで名前を付ける。
    # 分けずに読むと、下の表の値に上の表の列名が付いてしまう（2026-12-16 に見つけて直した）
    cuts = [0] + [i for i in range(1, len(data)) if _header_between(lines, data[i - 1][0], data[i][0], anchors, bounds)]
    cuts.append(len(data))
    frames, prev_end = [], None
    for b in range(len(cuts) - 1):
        part = data[cuts[b]:cuts[b + 1]]
        top0 = part[0][0]
        head = [(top, ws) for top, ws in lines
                if top < top0 and (prev_end is None or top > prev_end)
                and " ".join(w["text"] for w in ws) != title]
        names = _header_names(head, anchors, bounds)
        frames.append(_frame(part, anchors, names))
        prev_end = part[-1][0]
    df = frames[0]
    if len(frames) > 1:
        same = all(list(f["区分"]) == list(frames[0]["区分"]) for f in frames[1:])
        if same:
            # 同じ年月の行が並ぶ表は横につなぐ（1つの表に全部の列）
            parts = [frames[0]] + [f.drop(columns=[c for c in ("区分", "項目") if c in f.columns]) for f in frames[1:]]
            df = pd.concat(parts, axis=1)
            df = df.loc[:, [c for c in df.columns if not df[c].isna().all() or c in ("区分",)]]
            df = df.loc[:, ~df.columns.duplicated()]
        else:
            df = pd.concat(frames, ignore_index=True)
    df.insert(0, "表題", re.sub(r"\s+", " ", title).strip())
    return title, df


def _header_between(lines, a, b, anchors, bounds):
    """データの行 a と b のあいだに、見出しの行（日本語の語が3列以上に並ぶ行）があるか。"""
    cols = set()
    for top, ws in lines:
        if not (a < top < b):
            continue
        for w in ws:
            t = w["text"].strip()
            if not _JP.search(t) or t in _UNIT or _LABEL_HEAD.match(t):
                continue
            c = (w["x0"] + w["x1"]) / 2
            for k, (lo, hi) in enumerate(bounds):
                if lo - 1 <= c <= hi + 1:
                    cols.add(k)
                    break
    return len(cols) >= 3


def _frame(data, anchors, names):
    ctx, rows = {}, []
    for top, label, nums in data:
        ltxt = " ".join(w["text"] for w in label)
        if re.fullmatch(r"\d{4}\s+\d{1,2}\.\d{1,2}|\d{1,2}\.\d{1,2}", ltxt.strip()):
            ctx["daily"] = True
        rec = {"区分": _label_parts(ltxt, ctx) if ltxt else ""}
        if ctx.get("sec"):
            rec["項目"] = ctx["sec"]
        for w in nums:
            k = min(range(len(anchors)), key=lambda k: abs(anchors[k] - w["x1"]))
            v = w["text"].replace("▲", "-").replace("△", "-").replace("−", "-").replace("－", "-")
            rec[names[k]] = "" if re.fullmatch(r"[-‐―]", v) else v
        rows.append(rec)
    front = ["区分"] + (["項目"] if any("項目" in r for r in rows) else [])
    return pd.DataFrame(rows, columns=front + names)


def read_pdf(raw, min_rows=2):
    """PDF全体を読み、ページごとの（題名, 表）の並びを返す。"""
    try:
        import pdfplumber
        pdf = pdfplumber.open(io.BytesIO(raw))
    except Exception:
        return []
    out = []
    with pdf:
        for pg in pdf.pages:
            try:
                got = read_page(pg)
            except Exception:
                got = None
            if got and len(got[1]) >= min_rows:
                out.append((got[0], fix_sections(drop_label_copies(got[1]))))
    return out


def _label_key(v):
    m = re.match(r"(\d{4})(?:-(\d\d))?(?:-(\d\d))?", str(v))
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2) or 0), int(m.group(3) or 0))


def fix_sections(df):
    """「項目」（売買高・売買代金…）を、その項目の行のまとまり全体に付け直す。

    項目の名前は、まとまりの縦の真ん中に書かれていることが多い。上から引き継ぐと、
    まとまりの前半の行に1つ前の項目が付いてしまう（名証の月報参考統計 2026-12-16）。
    区分（年月・週）が前の行より前に戻ったところを、まとまりの切れ目とみなし、
    まとまりの中で新しく出てきた項目の名前をまとまり全体に付ける。"""
    if "項目" not in df.columns or "区分" not in df.columns:
        return df
    keys = [_label_key(v) for v in df["区分"]]
    blocks, b, prev = [], 0, None
    for k in keys:
        if k and prev and k < prev:
            b += 1
        blocks.append(b)
        if k:
            prev = k
    if b == 0:
        return df
    items = [str(v) if str(v) not in ("nan", "None") else "" for v in df["項目"]]
    out = list(items)
    for bid in range(b + 1):
        idx = [i for i, x in enumerate(blocks) if x == bid]
        start_val = items[idx[0]] if idx else ""
        new = [items[i] for i in idx if items[i] and items[i] != start_val]
        names = list(dict.fromkeys(new))
        if len(names) == 1:
            for i in idx:
                out[i] = names[0]
    df = df.copy()
    df["項目"] = out
    return df


def drop_label_copies(df):
    """ページの右端にもう一度書かれた「年／月」の列を落とす。

    統計の表は左右の両端に年月を書くものがある（名証の月報債券）。右端の分は
    区分の年か月をくり返しているだけで、列名も「or Month」のような切れ端になる。
    中身が全部、その行の区分の年か月と同じ（か空）の列だけを落とす。"""
    if "区分" not in df.columns:
        return df
    lab = [str(v) for v in df["区分"]]
    drop = []
    for c in df.columns:
        if c in ("表題", "区分", "項目"):
            continue
        vals = ["" if str(v).strip() in ("nan", "None") else str(v).strip() for v in df[c]]
        if not any(vals):
            drop.append(c)
            continue
        ok = True
        for v, l in zip(vals, lab):
            if not v:
                continue
            parts = re.findall(r"\d+", l)
            if v not in parts and v.lstrip("0") not in [p.lstrip("0") for p in parts]:
                ok = False
                break
        if ok:
            drop.append(c)
    return df.drop(columns=drop) if drop else df


def table_key(title, i):
    """シート名に付ける表の番号（「1-1」「9-1(1)」、無ければページ順）。"""
    m = _TITLE.match(title or "")
    return m.group(1) if m else f"p{i + 1}"


# ── 一覧の形の月報（JPX月報16・17）─────────────────────────────────────
_SECTIONS = ("プライム", "スタンダード", "グロース", "TOKYO PRO Market", "ETF", "ETN", "REIT", "普通債",
             "インフラファンド", "出資証券", "優先株", "外国株")
_EN_SECTION = re.compile(r"^(Prime|Standard|Growth|ETFs?|ETNs?|REITs?|Straight Bonds|Infrastructure Funds?)\b")


def _split_name(rest):
    """「ＮＯＫ Ｇｒｏｕｐ NOK Group Corporation」→（日本語名, 英語名）。全角・日本語の語までが日本語名。"""
    toks = rest.split()
    k = 0
    while k < len(toks) and (_JP.search(toks[k]) or re.search(r"[！-～]", toks[k])):
        k += 1
    if k == 0:
        return rest, ""
    return " ".join(toks[:k]), " ".join(toks[k:])


def read_event_list(raw):
    """月報16（異動会社・異動銘柄等一覧）：事象 / 区分 / 月日 / コード / 銘柄名 / 英語名 / 備考。"""
    try:
        import pdfplumber
        pdf = pdfplumber.open(io.BytesIO(raw))
    except Exception:
        return None
    rows, event, sec = [], "", ""
    with pdf:
        for pg in pdf.pages:
            for line in (pg.extract_text() or "").splitlines():
                l = line.strip()
                if not l or l.startswith(("事 象", "銘柄名", "Event", "16 ", "Changes in")):
                    continue
                m = re.match(r"^(?:(\S.*?)\s+)?(\d{4}\.\d{2}\.\d{2})\s+(\d{3}[0-9A-Z]|\d{8})\s+(.+)$", l)
                if m:
                    head = (m.group(1) or "").strip()
                    if head and not _EN_SECTION.match(head):
                        sec = head
                    rest = m.group(4)
                    note = ""
                    mm = re.search(r"\s\((.+)\)$", rest)              # 商号変更の旧商号
                    if mm:
                        note, rest = mm.group(1), rest[:mm.start()]
                    jp, en = _split_name(rest)
                    rows.append({"事象": event, "区分": sec, "月日": m.group(2).replace(".", "-"),
                                 "コード": m.group(3), "銘柄名": jp, "英語名": en, "備考": note})
                    continue
                if (_JP.search(l) and not re.search(r"\d{4}\.\d{2}\.\d{2}", l) and not _EN_SECTION.match(l)
                        and not l.endswith("取引所") and "©" not in l):
                    event, sec = re.sub(r"\s*\(\s*\)内は旧商号", "", l).strip(), ""
    return pd.DataFrame(rows) if rows else None


def read_rights_list(raw):
    """月報17（新株落・権利落等一覧）：区分 / コード / 銘柄名 / 英語名 / 権利落ち日 / 割当日 / 分割比率（割当率）。"""
    try:
        import pdfplumber
        pdf = pdfplumber.open(io.BytesIO(raw))
    except Exception:
        return None
    rows, sec = [], ""
    with pdf:
        for pg in pdf.pages:
            for line in (pg.extract_text() or "").splitlines():
                l = line.strip()
                m = re.match(r"^(?:(\S+(?: PRO Market)?)\s+)?(\d{3}[0-9A-Z])\s+(.+?)\s+(\d{4}\.\d{2}\.\d{2})\s+"
                             r"(\d{4}\.\d{2}\.\d{2})\s*(.*)$", l)
                if not m:
                    continue
                head = (m.group(1) or "").strip()
                if head and not _EN_SECTION.match(head) and not re.fullmatch(r"\d+", head):
                    sec = head
                jp, en = _split_name(m.group(3))
                rows.append({"区分": sec, "コード": m.group(2), "銘柄名": jp, "英語名": en,
                             "権利落ち日": m.group(4).replace(".", "-"), "割当日": m.group(5).replace(".", "-"),
                             "分割比率（割当率）": m.group(6).strip()})
    return pd.DataFrame(rows) if rows else None


def looks_like_document(df):
    """罫線から読んだ表が、表ではなく文書の文（算出要領・ロゴの手引きなど）か。
    列名の多くが細切れ（1〜2文字・「指 数 で す 。」のような1文字ずつ）か、中身が文になっているもの。"""
    if df is None or df.empty:
        return True
    cols = [str(c) for c in df.columns]
    frag = sum(1 for c in cols if len(re.sub(r"[\s_]", "", c)) <= 2 or re.search(r"(\S\s){3,}", c)
               or c.startswith(("None", "_")) or c.isdigit()
               or re.search(r"(です|ます|。|、|ください|する|される|[×＝\ue000-\uf8ff])", c) or len(c) > 25
               or re.match(r"^[のをにはがで]", c))
    cells = [str(v) for v in df.astype(str).values.ravel()[:400]]
    sentences = sum(1 for v in cells if "。" in v or len(v) > 40)
    return frag / max(1, len(cols)) >= 0.3 or sentences / max(1, len(cells)) >= 0.2


def unstack_code_groups(df):
    """横に「コード / 銘柄名 / 業種 …」の組が何度も並ぶ一覧（指数の構成銘柄一覧）を縦に並べ直す。
    罫線の読み取りで1件目が見出しに入った形（コード_1878 / 銘柄名_大東建託 …）も1行目に戻す。
    組が2つ未満なら None。"""
    cols = [str(c) for c in df.columns]
    starts = [i for i, c in enumerate(cols) if re.match(r"^コード(_|$)", c)]
    if len(starts) < 2:
        return None
    parts = []
    for a, b in zip(starts, starts[1:] + [len(cols)]):
        names = cols[a:b]
        base = [n.split("_", 1)[0] for n in names]
        # 「新_1」の _1 は名前のかぶりよけの番号。「コード_1878」の 1878 は1件目の中身
        first = [n.split("_", 1)[1] if "_" in n and not re.fullmatch(r".+_\d{1,2}", n) else "" for n in names]
        part = df.iloc[:, a:b].copy()
        part.columns = base
        if any(first):
            part = pd.concat([pd.DataFrame([first], columns=base), part], ignore_index=True)
        parts.append(part)
    width = max(len(p.columns) for p in parts)
    parts = [p for p in parts if len(p.columns) == width and list(p.columns) == list(parts[0].columns)]
    if not parts:
        return None
    out = pd.concat(parts, ignore_index=True)
    out = out[out["コード"].astype(str).str.match(r"^\d{3}[0-9A-Z]$", na=False)]
    return out.reset_index(drop=True) if len(out) else None


def fix_old_new_columns(df):
    """「No. / コード / 銘柄名 / 旧（…時点） / 新（…時点）」の一覧で、罫線の読み取りが
    見出しも中身も細切れにしたもの（TOPIX規模別の構成銘柄一覧。「TOPIX Mid40」「0」）をつなぎ直す。
    形が違えば None。"""
    cols = [str(c) for c in df.columns]
    head = "".join(c.split("_", 1)[1] if c.startswith("銘柄名_") else "" for c in cols).replace(" ", "")
    m = re.search(r"(旧（.+?時点）)(新（.+)$", head)
    frag = [c for c in cols if c.startswith("銘柄名_")]
    if not m or "コード" not in cols or len(frag) != 5:
        return None

    def join(a, b):
        a, b = str(a).strip(), str(b).strip()
        if not b or b == "nan":
            return a
        return a + b if re.search(r"\d$", a) and re.fullmatch(r"\d", b) else f"{a} {b}"

    out = pd.DataFrame({"No.": df["No."] if "No." in cols else range(1, len(df) + 1),
                        "コード": df["コード"], "銘柄名": df[frag[0]]})
    out[m.group(1)] = [join(a, b) for a, b in zip(df[frag[1]], df[frag[2]])]
    new_name = m.group(2) if m.group(2).endswith("）") else m.group(2) + "時点）"   # 見出しの末尾が切れている
    out[new_name] = [join(a, b) for a, b in zip(df[frag[3]], df[frag[4]])]
    out = out[out["コード"].astype(str).str.match(r"^\d{3}[0-9A-Z]$", na=False)]   # 脚注の行を外す
    return out.reset_index(drop=True)


def named_share(df):
    """列名がちゃんと付いた割合（表題・区分・項目は数えない）。
    「列3」と、文の切れ端（「、」「指数は」のような名前。core/headers.score）は数えない。
    ファクトシートの文章を表と取り違えたものは、ここが低くなる（2026-12-16）。"""
    from .headers import score
    cols = [c for c in df.columns if c not in ("表題", "区分", "項目")]
    if not cols:
        return 0.0
    good = 0
    for c in cols:
        name = re.sub(r"\(.+\)$", "", str(c))
        if re.fullmatch(r"列\d+", name) or score([name]):
            continue
        if re.search(r"(は|を|が|です|ます|として|ほか|ため)$", name.split("_")[-1]):
            continue                    # 文の途中で切れた名前
        good += 1
    return good / len(cols)

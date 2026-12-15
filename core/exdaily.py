# -*- coding: utf-8 -*-
"""福証・札証の「取引所日報」PDF（Exchange Daily Report）を表にする。2026-12-16。

福証と札証の日報は同じ作りになっている。
  ・2〜3ページ目  株券等売買高・売買代金概算／精算（JPXの概算精算表と同じ13列）
  ・5ページ目から  相場表（コード・売買単位・銘柄名・午前と午後の四本値・最終気配・前日比・
                   最終約定年月日・売買高加重平均価格・売買高・売買代金）
罫線から読むと、見出しの注記と値がセルの中で混ざり、列名が「列1〜列21」になっていた。
ここでは文字の位置から読む。元のシート（<名前>_表N）はそのまま残す。

【実物確認：福証 2026-12-14 分・札証 2026-12-15 分の日報PDF】
  ・相場表の見出しの下に単位の行（円[\\] …株[shs.] 千円[\\thous.]）があり、数の右端がそろっている
  ・1銘柄は2行：上の行に コード・売買単位と銘柄名（「100大英産業」のように続けて出る）・数、
    下の行に英語の銘柄名
  ・業種の見出しは「不 動 産 業 Real Estate」のように1字ずつ空けて出る
  ・「Q-Board銘柄」（福証）・「アンビシャス」（札証）などの市場の見出しがはさまる
"""

from __future__ import annotations

import io
import re
import unicodedata

QUOTE_COLS = ["午前_始値", "午前_高値", "午前_安値", "午前_終値",
              "午後_始値", "午後_高値", "午後_安値", "午後_終値",
              "最終気配", "前日比", "売買高加重平均価格", "売買高(株)", "売買代金(千円)"]
_UNIT = re.compile(r"^(円|株|千円)\[")
_CODE = re.compile(r"^[0-9][0-9A-Z]{3}$")
_NUM = re.compile(r"^[-+▲△]?[\d,]+(\.\d+)?[ｳｶウカUD]?$|^[-－―]$")
_JP = re.compile(r"[぀-ヿ一-鿿]")
_KINDS = ("投信等普通取引", "当日決済取引", "発行日決済取引")


def _lines(words, tol=2.6):
    """単語を y でまとめる（同じ行の数が 103 と 104 のように少しずれて出る）。"""
    rows = []
    for w in sorted(words, key=lambda w: (w["top"], w["x0"])):
        if rows and abs(w["top"] - rows[-1][0]) <= tol:
            rows[-1][1].append(w)
        else:
            rows.append([w["top"], [w]])
    return [(t, sorted(ws, key=lambda w: w["x0"])) for t, ws in rows]


def _num(t):
    t = t.replace(",", "").replace("▲", "-").replace("△", "-")
    t = re.sub(r"[ｳｶウカUD]$", "", t)          # 最終気配の印（特別気配など）は落とす
    if re.fullmatch(r"[-－―]", t):
        return None
    try:
        return float(t)
    except ValueError:
        return None


def read_quotes(raw):
    """相場表のページを読み、1銘柄1行の表にする。読めなければ空の表。"""
    import pandas as pd
    import pdfplumber
    recs = []
    kind, market, sector = "普通取引", "本則市場", ""
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        for page in pdf.pages:
            text = (page.extract_text() or "").replace(" ", "")
            if "午前" not in text or "コード" not in text or "立会外" in text[:80]:
                continue
            for k in _KINDS:
                if k in text[:120]:
                    kind, market, sector = k, "本則市場", ""
            words = page.extract_words(keep_blank_chars=False, use_text_flow=False)
            units = sorted([w for w in words if _UNIT.match(w["text"])], key=lambda w: w["x0"])
            if len(units) < 10:
                continue
            rights = [u["x1"] for u in units][-len(QUOTE_COLS):] if len(units) >= len(QUOTE_COLS) else None
            if not rights or len(rights) != len(QUOTE_COLS):
                continue
            date_w = next((w for w in words if w["text"] == "年月日"), None)
            date_x = date_w["x1"] if date_w else None
            unit_top = units[0]["top"]
            lines = _lines([w for w in words if w["top"] > unit_top + 2])
            last = None
            for top, ws in lines:
                texts = [w["text"] for w in ws]
                joined = "".join(texts)
                code_w = next((w for w in ws if _CODE.match(w["text"]) and w["x0"] < 50), None)
                if code_w is None:
                    if re.search(r"(Q-Board|アンビシャス|Ambitious)", joined):
                        market = "Q-Board" if "Q-Board" in joined else "アンビシャス"
                        continue
                    jp = "".join(t for t in texts if _JP.search(t) and not re.search(r"\d", t))
                    jp = re.sub(r"[A-Za-z&,.\s]+", "", jp)
                    if jp and ws[0]["x0"] < 60 and not any(_NUM.match(t) for t in texts) and len(jp) <= 12:
                        sector = jp
                        continue
                    # 英語の銘柄名の行（コードの行のすぐ下）
                    eng = " ".join(t for t in texts if not _JP.search(t))
                    if last is not None and eng and not last.get("銘柄名_英語") and ws[0]["x0"] > 55 and ws[0]["x0"] < 140:
                        last["銘柄名_英語"] = eng
                    continue
                rec = {"取引の種類": kind, "市場区分": market, "業種": sector, "コード": code_w["text"],
                       "売買単位": None, "銘柄名": "", "銘柄名_英語": ""}
                name_parts = []
                for w in ws:
                    if w is code_w:
                        continue
                    t = w["text"]
                    if w["x1"] < rights[0] - 30:             # コードと始値のあいだ＝売買単位と銘柄名
                        m = re.match(r"^(\d[\d,]*)(.*)$", t)
                        if m and rec["売買単位"] is None and not name_parts:
                            rec["売買単位"] = _num(m.group(1))
                            if m.group(2):
                                name_parts.append(m.group(2))
                        else:
                            name_parts.append(t)
                        continue
                    if date_x and abs(w["x1"] - date_x) < 8 and re.fullmatch(r"[-－―]|\d{4}/\d{1,2}/\d{1,2}|\d{1,2}/\d{1,2}", t):
                        rec["最終約定年月日"] = "" if re.fullmatch(r"[-－―]", t) else t
                        continue
                    if not _NUM.match(t):
                        continue
                    k = min(range(len(rights)), key=lambda i: abs(rights[i] - w["x1"]))
                    if abs(rights[k] - w["x1"]) > 14:
                        continue
                    rec[QUOTE_COLS[k]] = _num(t)
                rec["銘柄名"] = "".join(name_parts).strip()
                recs.append(rec)
                last = rec
    cols = ["取引の種類", "市場区分", "業種", "コード", "売買単位", "銘柄名", "銘柄名_英語"] + QUOTE_COLS[:10] \
        + ["最終約定年月日"] + QUOTE_COLS[10:]
    df = pd.DataFrame(recs)
    for c in cols:
        if c not in df.columns:
            df[c] = None
    return df[cols] if len(df) else pd.DataFrame(columns=cols)


def read_volume(raw):
    """株券等売買高・売買代金 概算／精算のページを、JPXの概算精算表と同じ13列で読む。"""
    from .pdfparse import parse_estset
    df = parse_estset(raw, bond_units=True,
                      page_filter=lambda t: re.search(r"売買高・売買代金(概算|精算)", t.replace(" ", "")))
    if df is None or df.empty:
        return df
    return df[[c for c in df.columns if not re.fullmatch(r"C\d+", str(c))]]


MONTHLY_COLS = ["始値", "始値_日", "高値", "高値_日", "安値", "安値_日", "終値", "終値_日",
                "平均価格", "終値平均", "売買高(株/口)", "売買代金(円)", "売買成立日数"]
_CODE5 = re.compile(r"^[0-9][0-9A-Z]{3}[0-9]$")
_KIND = re.compile(r"(株式|投信等|投資証券|受益証券|出資証券|新株予約権)$")


def read_monthly_quotes(raw):
    """札証の「月間：株式相場表（Monthly Stock Quotations）」PDFを、1銘柄・1取引区分1行の表にする。

    【実物確認：2026年11月分（2026-12-01 発行・6ページ）】
      ・見出し：コード 取引区分 取引種類 始値 日 高値 日 安値 日 終値 日 平均価格 終値平均 売買高 売買代金 売買成立日数
      ・単位の行（円[\\] ×6、株/口[shs]、円[\\]）の右端と、中身の数の右端がそろう
      ・銘柄の行「和弘食品 普通株式 [アンビシャス]」のあとに、5桁コードつきの取引の行、
        続けて取引区分だけの行（価格交渉取引・立会外自己株式取得取引）、最後に「合計」の行
    罫線から読むと列名が英語の切れ端になっていた（KI-21）。元のシートは残す。"""
    import pandas as pd
    import pdfplumber
    recs = []
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        for page in pdf.pages:
            words = page.extract_words()
            units = sorted([w for w in words if re.match(r"^(円|株/口)\[", w["text"])], key=lambda w: w["x0"])
            days = sorted([w for w in words if w["text"] == "日"], key=lambda w: w["x0"])
            cnt = next((w for w in words if w["text"] == "日数"), None)
            if len(units) < 8 or len(days) < 4 or cnt is None:
                continue
            u = [w["x1"] for w in units[:8]]
            d = [w["x1"] + 3 for w in days[:4]]
            rights = [u[0], d[0], u[1], d[1], u[2], d[2], u[3], d[3], u[4], u[5], u[6], u[7], cnt["x1"] + 7]
            unit_top = units[0]["top"]
            num_x = units[0]["x0"] - 25          # 始値の列より左＝コード・取引区分・取引種類
            name, kind, market, code, note, last_seg = "", "", "", "", "", ""
            for top, ws in _lines([w for w in words if w["top"] > unit_top + 3]):
                first = ws[0]
                texts = [w["text"] for w in ws]
                nums = [w for w in ws if w["x0"] > num_x and _NUM.match(w["text"])]
                if not nums and first["x0"] < 45 and not _CODE5.match(first["text"]):
                    # 銘柄の行：銘柄名 株式の種類 [アンビシャス | Ｓａｐｐｏｒｏ ＰＲＯ Ｆｒｏｎｔｉｅｒ Ｍａｒｋｅｔ] [権利落ち日 2026/11/19]
                    k = next((i for i, t in enumerate(texts) if i >= 1 and _KIND.search(t)), None)
                    if k is None:
                        name, kind, rest = " ".join(texts), "", []
                    else:
                        name, kind, rest = " ".join(texts[:k]), texts[k], texts[k + 1:]
                    tail = unicodedata.normalize("NFKC", " ".join(rest))
                    market = "本則市場"
                    for mk in ("アンビシャス", "Sapporo PRO Frontier Market"):
                        if mk in tail:
                            market = mk
                            tail = tail.replace(mk, " ")
                    note = " ".join(tail.split())
                    continue
                if not nums:
                    continue
                labels = [w["text"] for w in ws if w["x0"] <= num_x]
                if labels and _CODE5.match(labels[0]):
                    code = labels[0]
                    labels = labels[1:]
                seg = labels[0] if labels else ""
                typ = labels[1] if len(labels) > 1 else ""
                if seg in ("普通取引", "当日取引", "発行日取引") and not typ:
                    seg, typ = last_seg, seg               # 権利落ちの前後で行が分かれる（取引区分は上の行と同じ）
                if seg and seg != "合計":
                    last_seg = seg
                m = re.match(r"^(立会外自己株式取得取引|立会外分売|価格交渉取引|立会内取引|終値取引)(.+)$", seg)
                if m and not typ:
                    seg, typ = m.group(1), m.group(2)      # 「立会外自己株式取得取引普通取引」と続けて出る
                rec = {"コード": "" if code == "99999" else code[:4], "コード5桁": code, "銘柄名": name,
                       "株式の種類": kind, "市場区分": "" if code == "99999" else market,
                       "取引区分": seg, "取引種類": typ, "備考": note}
                for w in nums:
                    k = min(range(len(rights)), key=lambda i: abs(rights[i] - w["x1"]))
                    if abs(rights[k] - w["x1"]) <= 9:
                        rec[MONTHLY_COLS[k]] = _num(w["text"])
                recs.append(rec)
    cols = ["コード", "コード5桁", "銘柄名", "株式の種類", "市場区分", "取引区分", "取引種類"] + MONTHLY_COLS + ["備考"]
    df = pd.DataFrame(recs)
    for c in cols:
        if c not in df.columns:
            df[c] = None
    return df[cols] if len(df) else pd.DataFrame(columns=cols)

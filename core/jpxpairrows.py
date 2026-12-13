# -*- coding: utf-8 -*-
"""1社が上下2行に分かれたJPXの表を、1社1行にそろえる（いまは「新規上場銘柄一覧」だけ）。

なぜ要るか
----------
新規上場銘柄一覧（www.jpx.co.jp/listing/stocks/new/index.html）の表は、1社を上下2行で書く。
  上の行: 上場日（上場承認日）・会社名（この2つは2行ぶち抜き）・コード・会社概要・確認書・
          仮条件・公募・売買単位
  下の行: 市場区分・Iの部・CG報告書・公募・売出価格・売出・決算短信
pandas.read_html はこれを「2段見出し」とみなして上下の見出しを1列に重ねる（例「コード_市場区分」）。
すると同じ列に、上の行はコード、下の行は市場区分が入り、列の意味が1行ごとに入れ替わる。
整形CSV（横結合マスター用）はコードのある上の行だけを残すので、市場区分・公募・売出価格・
売出は落ちる。会社概要などのPDFは画像のリンクだけのマスなので、文字としては空になる。
【実物確認：2026-12-13 利用者のブラウザで保存したページ。60社・上8マス／下6マスの組が60組】

守ること
--------
・元のシート「新規上場銘柄一覧」と整形CSV jpx_新規上場銘柄一覧 は、仲良し君が読むので
  一切変えない。ここで作るのは別のシート・別のCSV（IPO_1社1行）。
・形が想定と違えば（見出しの数・上下のマスの数が合わない）作らずに理由を返す。
  推測で詰めると列がずれたまま残るため。
・値は文字のまま残し、読み取った数は別の列に足す（元の書き方を捨てない）。
"""

from __future__ import annotations

import re
from urllib.parse import urljoin

import pandas as pd

BASE = "https://www.jpx.co.jp/"
_NOTE = re.compile(r"[（(]注\s*\d+[）)]")
_SPACE = re.compile(r"[\s　]+")
_CODE = re.compile(r"^[0-9][0-9A-Z]{2}[0-9A-Z]$")
_DATE_PAIR = re.compile(r"^(\d{4}/\d{1,2}/\d{1,2})\s*[（(]\s*(\d{4}/\d{1,2}/\d{1,2})\s*[）)]$")
_RANGE = re.compile(r"^([\d,.]+)\s*[～~〜-]\s*([\d,.]+)$")
_OA = re.compile(r"^([\d,.]+)\s*[（(]\s*OA\s*([\d,.]+)\s*[）)]$", re.I)


def _label(th):
    """見出しの文字から（注N）と空白を除く。「売買 単位」→「売買単位」。"""
    return _SPACE.sub("", _NOTE.sub("", th.get_text(" ", strip=True)))


def _num(text):
    try:
        return float(str(text).replace(",", ""))
    except ValueError:
        return None


def _cell(td, base):
    """(文字, リンク)。文字が無くリンクだけのマス（PDFの絵）は、リンクを値にする。"""
    text = td.get_text(" ", strip=True)
    links = [urljoin(base, a.get("href")) for a in td.find_all("a") if a.get("href")]
    return text, " ".join(links)


def _find_table(soup):
    for t in soup.find_all("table"):
        head = "".join(th.get_text(strip=True) for th in t.find_all("th"))
        if "上場日" in head and "コード" in head and "市場区分" in head and "仮条件" in head:
            return t
    return None


def new_listing_rows(html, base=BASE):
    """新規上場銘柄一覧のHTML → (DataFrame, 理由)。作れなければ (None, 理由)。"""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "lxml")
    table = _find_table(soup)
    if table is None:
        return None, "新規上場の表が見つかりません"
    head = table.find("thead")
    head_rows = (head or table).find_all("tr")
    head_rows = [tr for tr in head_rows if tr.find("th") and not tr.find("td")][:2]
    if len(head_rows) != 2:
        return None, f"見出しが2段ではありません（{len(head_rows)}段）"
    top = head_rows[0].find_all("th")
    bottom = [_label(th) for th in head_rows[1].find_all("th")]
    top_names = [_label(th) for th in top]
    body = table.find("tbody") or table
    rows = [tr for tr in body.find_all("tr") if tr.find("td")]
    n_top, n_bottom = len(top_names), len(bottom)
    if not rows or len(rows) % 2:
        return None, f"行の数が上下の組になりません（{len(rows)}行）"

    out = []
    for k in range(0, len(rows), 2):
        up = rows[k].find_all("td")
        down = rows[k + 1].find_all("td")
        if len(up) != n_top or len(down) != n_bottom:
            return None, (f"{k // 2 + 1}社目の形が想定と違います（上{len(up)}マス・下{len(down)}マス。"
                          f"想定は上{n_top}・下{n_bottom}）")
        rec = {}
        for name, td in list(zip(top_names, up)) + list(zip(bottom, down)):
            text, link = _cell(td, base)
            rec[name] = text if text else link
            if text and link:                                   # 会社名など：文字とリンクの両方
                rec[f"{name}_リンク"] = link
        out.append(rec)
        if not _CODE.match(str(rec.get("コード", ""))):
            return None, f"{k // 2 + 1}社目のコードが読めません（{rec.get('コード')!r}）"

    df = pd.DataFrame(out)
    # 読み取った数・日付を別の列に足す（元の列はそのまま）
    date_col = next((c for c in df.columns if c.startswith("上場日")), None)
    if date_col:
        m = df[date_col].astype(str).str.extract(_DATE_PAIR)
        df.insert(df.columns.get_loc(date_col) + 1, "上場日_日付", m[0])
        df.insert(df.columns.get_loc(date_col) + 2, "上場承認日", m[1])
    if "仮条件（円）" in df.columns:
        m = df["仮条件（円）"].astype(str).str.extract(_RANGE)
        df["仮条件_下限（円）"] = m[0].map(_num)
        df["仮条件_上限（円）"] = m[1].map(_num)
    if "売出（千株）" in df.columns:
        m = df["売出（千株）"].astype(str).str.extract(_OA)
        plain = df["売出（千株）"].map(_num)
        df["売出_数（千株）"] = m[0].map(_num).fillna(plain)
        df["売出_OA（千株）"] = m[1].map(_num)          # かっこ内のOA。総数に含むかは注7による
    df.insert(0, "証券コード", df["コード"])
    keep_first = [c for c in ("証券コード", "上場日_日付", "上場承認日", "会社名", "コード", "市場区分")
                  if c in df.columns]
    df = df[keep_first + [c for c in df.columns if c not in keep_first]]
    # 整えた版なので、列名は全角・半角をそろえ（（円）→(円)）、数の列は数にする（_整形 と同じ決まり）。
    # 「1,180～1,250」「1,507.9(OA271.1)」のような組の値は文字のまま残し、上で読んだ列を足してある。
    from . import twolevel
    df.columns = twolevel.tidy_columns(df.columns)
    # 「-」（公募なし・未定）が3割ほど混じるので、割合で決めずに数の列を名指しする
    for c in ("公募(千株)", "公募・売出価格(円)", "売買単位"):
        if c in df.columns:
            df[c] = [twolevel.to_number(v) for v in df[c]]
    return df, f"{len(df)}社"


# 1社2行の表を持つページ（実物を確かめたものだけ）。sheet は元のシート名、out は足すシート名。
PAIR_TARGETS = {
    "新規上場銘柄一覧": {"out": "IPO_1社1行", "parse": new_listing_rows},
}

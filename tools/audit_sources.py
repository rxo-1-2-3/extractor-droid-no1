# -*- coding: utf-8 -*-
"""全抽出先を実際に取得して、中身まで確認する棚卸し。

何をするか
  1. モードごとに本番の fetch_* をそのまま動かす（別実装を書くと実態とずれる）
  2. 返ってきた表を1枚ずつ開いて、列名・行数・型・中身を記録する
  3. 表記ずれ（全角半角の混在・日付の書き方・ダッシュの種類など）を機械で探す
  4. 1行＝1ファイルの台帳にして CSV / Markdown / xlsx に出す

なぜ本番の fetcher を呼ぶのか
  URLだけ別に並べて叩くと「本番は取れているのに台帳では失敗」「台帳では
  取れているのに本番は落ちる」が起きる。台帳の値が本番と一致していないと
  意味がないので、取得そのものは本番の道を通す。

使い方
  python3 tools/audit_sources.py --group jpx        # 1グループだけ走らせて追記
  python3 tools/audit_sources.py --group all        # 全部（長い。1時間超）
  python3 tools/audit_sources.py --report           # 追記済みの記録から台帳を作る
  python3 tools/audit_sources.py --list             # グループの一覧だけ

記録は output/audit/records.jsonl に1行1シートで追記する。
途中で止まっても続きから走れるようにしてある（--group を分けて呼ぶ）。

理念1（1.5秒の間隔）は本番の fetcher が守っているので、ここでは触らない。
設定ファイルは読むだけで、**絶対に書かない**（利用者の settings.json を汚さない）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

OUT_SUB = "audit"
JSONL = "records.jsonl"

# ── グループ（1回の実行単位）──────────────────────────────────────────
# 1グループ=1モード。重いものは単独で呼べるように分けてある。
# gate が既定オフのモードも、ここでは opts でオンにして確かめる。
GROUPS = {
    "jpx":        {"mode": "jpx",        "desc": "JPX配布88項目＋日証協7項目（xlsx/csv/html/pdf/json）"},
    "jax":        {"mode": "jax",        "desc": "JapanAlternativeX 12項目（csv/xlsx/pdf）"},
    "jpts":       {"mode": "jpts",       "desc": "Japannext 55項目（csv/xlsx/json/js）"},
    "odx":        {"mode": "odx",        "desc": "ODX 日報5シート＋配布9種"},
    "regional":   {"mode": "regional",   "desc": "地方取引所 福証・名証・札証 25項目"},
    "exstats":    {"mode": "exstats",    "desc": "取引所HTML統計 25項目"},
    "taisyaku":   {"mode": "taisyaku",   "desc": "日証金 貸借取引"},
    "pts":        {"mode": "pts",        "desc": "Japannext PTS 相場情報（JS配列）"},
    "jlist":      {"mode": "jlist",      "desc": "JPX 上場銘柄一覧"},
    "jindex":     {"mode": "jindex",     "desc": "JPX 指数値"},
    "jquote":     {"mode": "jquote",     "desc": "JPX クオート一括"},
    "jfut":       {"mode": "jfut",       "desc": "JPX 先物（公式JSON）"},
    "jscc":       {"mode": "jscc",       "desc": "JSCC 統計"},
    "kabutaiw":   {"mode": "kabutaiw",   "desc": "日証協 株券等貸借 週間"},
    "pricerange": {"mode": "pricerange", "desc": "値幅制限・呼値・拡大解除判定"},
    "offexch":    {"mode": "offexch",    "desc": "立会外取引"},
    "karauri":    {"mode": "karauri",    "desc": "空売り機関 karauri.net 4ページ"},
    "jasdec_fol": {"mode": "jasdec_fol", "desc": "外国人保有制限銘柄（JASDEC）"},
    "tdnet":      {"mode": "tdnet",      "desc": "TDnet 適時開示"},
    "jpxnews":    {"mode": "jpxnews",    "desc": "JPX ニュース"},
    "jpxdetail":  {"mode": "jpxdetail",  "desc": "JPX 銘柄詳細"},
    "jpx_rules":  {"mode": "jpx_rules",  "desc": "JPX 規則改正"},
    "jpx_regs":   {"mode": "jpx_regs",   "desc": "JPX 制度要綱"},
    "dow":        {"mode": "dow",        "desc": "ダウ平均（S&P Global）"},
    "kabutan_night": {"mode": "kabutan_night", "desc": "株探ランキング12種"},
    "kabutan_info":  {"mode": "kabutan_info",  "desc": "株探 情報系"},
    "kabutan_warn":  {"mode": "kabutan_warn",  "desc": "株探 株価注意報（約40種）"},
    "tvscan":     {"mode": "tvscan",     "desc": "TradingView スクリーナー"},
    "tvfx":       {"mode": "tvfx",       "desc": "TradingView 為替（1ペア1行）"},
    "tvall":      {"mode": "tvall",      "desc": "TradingView 全ジャンル（選んだ項目）"},
    "hyperliquid": {"mode": "hyperliquid", "desc": "Hyperliquid 無期限先物の値（読むだけ・キー不要）"},
}
# all には入れない追加のグループ（--group extra でまとめて走る）。
# 台帳を作るときに取らなかったもの（ブラウザで描くページ・銘柄の指定や鍵が要るもの）を、
# 少ない銘柄で1回ずつ確かめる。鍵は settings.json のものを使う（ここでは書かない・表に出さない）。
def _jpx_js_sheets():
    from core.jpxsources import JPX_JS_TARGETS
    return [t["sheet"] for t in JPX_JS_TARGETS]


_JPX_JS_SHEETS = _jpx_js_sheets()
EXTRA_GROUPS = {
    "jpx_browser":   {"mode": "jpx", "desc": "JPX ブラウザで描くページ（Playwright と Chromium が要る）",
                      "opts": {"jpx_browser_pages": True, "jpx_optional": False, "include": _JPX_JS_SHEETS}},
    "jpxquote":      {"mode": "jpxquote", "desc": "JPX株価情報（2銘柄だけ）", "tickers": ["7203", "1301"]},
    "jquote_detail": {"mode": "jquote_detail", "desc": "JPXクオート詳細（1銘柄だけ）", "tickers": ["7203"]},
    "ychart":        {"mode": "ychart", "desc": "Yahoo日足（1銘柄だけ）", "tickers": ["7203"]},
    "daily":         {"mode": "daily", "desc": "Yahoo 最新データ（1銘柄だけ・ブラウザ）", "tickers": ["7203"]},
    "price_history": {"mode": "price_history", "desc": "Yahoo 株価時系列（1銘柄だけ・ブラウザ）", "tickers": ["7203"]},
    "margin_history": {"mode": "margin_history", "desc": "Yahoo 信用残高履歴（1銘柄だけ・ブラウザ）", "tickers": ["7203"]},
    "jquants":       {"mode": "jquants", "desc": "J-Quants 日足（1銘柄だけ・settings.json の鍵）", "tickers": ["7203"]},
    "alphav":        {"mode": "alphav", "desc": "Alpha Vantage（settings.json の鍵と alphav_requests。無ければ公式の見本の鍵 demo で IBM 日足）",
                      "opts_if_empty": {"alphavantage_api_key": "demo",
                                        "alphav_requests": "IBM日足=function=TIME_SERIES_DAILY&symbol=IBM"}},
    "massive":       {"mode": "massive", "desc": "Massive（settings.json の鍵と massive_requests）"},
    "edinet":        {"mode": "edinet", "desc": "EDINET 書類一覧（settings.json の edinet_api_key）"},
    "estat":         {"mode": "estat", "desc": "e-Stat 統計（settings.json の estat_app_id と estat_queries）"},
    "kabutan_chart": {"mode": "kabutan_chart", "desc": "株探チャートAPI（未検証・1銘柄だけ）",
                      "opts": {"chart_codes": "7203"}},
}

# 鍵が要るもの・1銘柄1リクエストで何時間もかかるものは既定で走らせない。
HEAVY = {"jpxquote": "内国株全銘柄を1銘柄1リクエスト（約100〜150分。batch_stop では週の最後の営業日だけ）",
         "jquote_detail": "クオート詳細（銘柄数ぶんのリクエスト）",
         "ychart": "Yahoo日足（銘柄指定が要る）",
         "daily": "Yahoo（ブラウザ・銘柄指定が要る）",
         "price_history": "Yahoo（ブラウザ・銘柄指定が要る）",
         "margin_history": "Yahoo（ブラウザ・銘柄指定が要る）"}
NEEDS_KEY = {"jquants": "J-Quants の refresh token",
             "alphav": "Alpha Vantage の APIキー",
             "massive": "Massive の APIキー",
             "kabutan_chart": "未検証（株探チャートAPI）"}


# ── 表記ずれ探し ──────────────────────────────────────────────────────
# 列名と中身の両方を見る。見つけたものは短い日本語で返す。
_FW_PAREN = re.compile(r"[（）]")
_HW_PAREN = re.compile(r"[()]")
_FW_DIGIT = re.compile(r"[０-９]")
_HW_KANA = re.compile(r"[｡-ﾟ]")          # 半角カタカナ
_IDEO_SPACE = "　"
_DASHES = {"－": "全角ハイフンマイナス", "―": "全角ダッシュ", "—": "emダッシュ",
           "ー": "長音符", "‐": "ハイフン", "−": "マイナス記号", "–": "enダッシュ"}
_DATE_PATTERNS = {
    "YYYY/MM/DD": re.compile(r"^\d{4}/\d{1,2}/\d{1,2}$"),
    "YYYY-MM-DD": re.compile(r"^\d{4}-\d{1,2}-\d{1,2}$"),
    "YYYYMMDD": re.compile(r"^\d{8}$"),
    "YYYY年MM月DD日": re.compile(r"^\d{4}年\d{1,2}月\d{1,2}日$"),
    "和暦": re.compile(r"^(令和|平成|R|H)\s?\d{1,2}[./年]"),
}
# 証券コード列の呼び方。1つの道具の中で混ざっていると結合でつまずく。
_CODE_ALIASES = ("証券コード", "コード", "銘柄コード", "localCode", "Local Code",
                 "銘柄", "Code", "code", "ｺｰﾄﾞ", "銘柄コード（4桁）")


# コードの列かどうかを列名で決める。値段の列を巻き込まないため。
# MinPriceLimit・Value・権利行使価格・時価総額などは5桁の数字が並ぶが
# コードではない。「5桁のコード」として報告すると嘘になる。
_CODE_COL_RE = re.compile(r"(証券コード|銘柄コード|^コード|_コード|ｺｰﾄﾞ|"
                          r"\bcode\b|localcode|seccode|symbol|ticker|isin)", re.I)
_NOT_CODE_RE = re.compile(r"(価格|値段|金額|代金|株価|終値|始値|高値|安値|"
                          r"時価総額|残高|数量|出来高|売買高|比率|利率|"
                          r"pricelimit|price|value|amount|volume|rate)", re.I)


def _is_code_column(name):
    """列名から見て、証券コードの列か。"""
    n = str(name or "")
    if _NOT_CODE_RE.search(n):
        return False
    return bool(_CODE_COL_RE.search(n))


def _text_cells(df, limit=400):
    """文字列のセルを少しだけ集める（全部見ると遅い）。"""
    out = []
    for col in df.columns:
        try:
            vals = df[col].dropna().astype(str).head(limit // max(1, len(df.columns)) + 5)
        except Exception:
            continue
        out.extend(v for v in vals if v and v != "nan")
    return out[:limit]


def check_notation(sheet, df):
    """1枚の表から表記ずれを探す。[短い説明, …]"""
    notes = []
    cols = [str(c) for c in df.columns]

    # 1) 見出しが取れていない（header検出の失敗）
    unnamed = [c for c in cols if c.startswith("Unnamed:") or re.fullmatch(r"\d+", c)]
    if unnamed:
        notes.append(f"見出しが取れていない列が{len(unnamed)}個（{', '.join(unnamed[:3])}）")
    if any(c.startswith("col_") for c in cols):
        notes.append("見出しの無いCSVとして col_1.. を振っている")

    # 2) 同じ名前の列が2つ以上
    dup = {c for c in cols if cols.count(c) > 1}
    if dup:
        notes.append(f"同名の列: {', '.join(sorted(dup)[:3])}")

    # 3) 列名の全角半角の混在
    if any(_FW_PAREN.search(c) for c in cols) and any(_HW_PAREN.search(c) for c in cols):
        notes.append("列名で全角括弧（）と半角括弧()が混在")
    if any(_FW_DIGIT.search(c) for c in cols):
        notes.append("列名に全角数字")
    if any(_HW_KANA.search(c) for c in cols):
        notes.append("列名に半角カタカナ")

    # 4) 列名の前後の空白・全角空白
    ws = [c for c in cols if c != c.strip() or _IDEO_SPACE in c]
    if ws:
        notes.append(f"列名に空白/全角空白: {', '.join(repr(c) for c in ws[:2])}")

    # 5) 改行が入った列名
    nl = [c for c in cols if "\n" in c]
    if nl:
        notes.append(f"列名に改行が{len(nl)}個")

    cells = _text_cells(df)

    # 6) ダッシュの種類が混在（欠損の書き方がばらける）
    found = {d: n for d, n in _DASHES.items()
             if any(v.strip() == d for v in cells)}
    if len(found) > 1:
        notes.append("欠損を表すダッシュが混在: " + "・".join(found.values()))

    # 7) 日付の書き方が混在
    kinds = {k for k, p in _DATE_PATTERNS.items() for v in cells if p.match(v.strip())}
    if len(kinds) > 1:
        notes.append("日付の書き方が混在: " + "・".join(sorted(kinds)))

    # 8) 数字がカンマ付きの文字列のまま
    commas = sum(1 for v in cells if re.fullmatch(r"-?[\d,]{4,}(\.\d+)?", v.strip())
                 and "," in v)
    if commas >= 3:
        notes.append(f"数値がカンマ付き文字列のまま（{commas}件以上）。"
                     "読むときに bulk.to_number() で数にできる")

    # 9) 銘柄名の全角半角
    namecols = [c for c in cols if "銘柄名" in c or c.lower() in ("name", "name_en")]
    for c in namecols[:2]:
        try:
            vals = df[c].dropna().astype(str).head(200).tolist()
        except Exception:
            continue
        fw = sum(1 for v in vals if re.search(r"[Ａ-Ｚａ-ｚ]", v))
        hw = sum(1 for v in vals if re.search(r"[A-Za-z]", v))
        if fw and hw:
            notes.append(f"{c}で全角英字と半角英字が混在（全角{fw}/半角{hw}）")

    # 10) 証券コード列の呼び方
    code_cols = [c for c in cols if c in _CODE_ALIASES]
    if len(code_cols) > 1:
        notes.append(f"コード列が複数: {', '.join(code_cols)}")

    # 11) 空の表・1行だけ
    if len(df) == 0:
        notes.append("0行（中身が無い）")
    elif len(df) == 1:
        notes.append("1行だけ（取得失敗かメッセージ行の可能性）")

    # 12) 全部が欠損の列
    try:
        empty = [str(c) for c in df.columns if df[c].isna().all()]
    except Exception:
        empty = []
    if empty:
        notes.append(f"全行が空の列が{len(empty)}個（{', '.join(empty[:3])}）")

    # 13) 証券コードが5桁（4桁＋チェック桁。13010 等）。merge では4桁へ直すが、
    #     この表だけを単独で見るときは4桁コードと突き合わせられない。
    #     **値段の列を巻き込まない。** MinPriceLimit・Value・権利行使価格などは
    #     5桁の数字が並ぶが、コードではない。列名でコード列だけに絞る。
    for col in list(df.columns)[:8]:
        if not _is_code_column(col):
            continue
        try:
            vals = [str(v).replace(".0", "").strip()
                    for v in df[col].dropna().head(300)]
        except Exception:
            continue
        five = [v for v in vals if len(v) == 5 and v[:4].isdigit()]
        if len(five) >= 20 and len(five) >= len([v for v in vals if v]) * 0.5:
            notes.append(f"{col}列のコードが5桁（{five[0]} 等。4桁＋チェック桁）")
            break

    # 14) メタ行を見出しにしてしまっている。Japannextの配布CSVは先頭に
    #     「Market,セッション,Date,Update Time」などの覚え書きが1〜2行あり、
    #     本当の見出しはその下にある。覚え書きを見出しに採ると、本当の列名が
    #     1行目のデータに落ちて、列もそこで打ち切られる。
    #     売買代金別 4,201行が SYMBOL/Security Name/Value(JPY) を失っていた。
    _meta = sum(1 for c in cols if c in ("Market", "セッション", "Date", "TIME")
                or c.startswith("Update Time")
                or re.fullmatch(r"20\d\d-\d\d-\d\d.*", c))
    # 「Date / file」（関連指数の値＝月別ファイルの目録）のように、Date だけが当たる
    # 2列の本物の見出しを誤って拾っていた（2026-12-15）。決め手（Update Time・TIME・
    # 日付そのもの）が無いものは本物とみなす（meta_header と同じ考え方）。
    if cols and len(cols) <= 5 and _meta >= max(1, len(cols) - 1) and meta_header(" / ".join(cols)):
        notes.append("先頭の覚え書き行を見出しに採っている（本当の列名が下の行に落ちている）")

    # 15) 列が異常に多い（行より多い）＝縦横が逆に読めている疑い。
    #     JPXの検索索引は1行×2,462列になっていた。本来は行が並ぶ表。
    if len(cols) > 60 and len(cols) > max(2, len(df)) * 2:
        notes.append(f"1行あたり{len(cols)}列で行数は{len(df)}。縦横が逆に読めている疑い")

    # 16) 2段見出し（タイトル行のあとに見出しが2行ある配布Excel）の疑い。
    #     見出しが取れていないのに行数が多いときは、だいたいこれ。
    if unnamed and len(df) > 50:
        notes.append("2段見出しの配布Excelで見出しが取れていない疑い（結合に乗らない）")

    return notes


def code_column(df):
    """証券コードの列名（分かれば）。"""
    for c in df.columns:
        if str(c) in _CODE_ALIASES:
            return str(c)
    try:
        from core.merge import _code_column
        got = _code_column(df)
        return str(got) if got is not None else ""
    except Exception:
        return ""


# ── 取得先のメタ情報（URL・形式・解析方法）──────────────────────────
def build_meta():
    """シート名 → {url, filename, site, api, format, parser, how, page} の対応。

    コード内の定義リストから作る。手で表を持つと必ずずれるので持たない。
    """
    import core.bulk as B
    meta = {}

    def put(sheet, **kw):
        meta.setdefault(str(sheet), {}).update({k: v for k, v in kw.items() if v})

    J = "www.jpx.co.jp"
    for t in getattr(B, "JPX_FILE_TARGETS", []):
        put(t["sheet"], page=t.get("url"), site="JPX 日本取引所グループ",
            filename=t.get("pattern", ""), fmt="xlsx/xls/csv", parser="配布ファイルを直読み",
            how="掲載ページのHTMLからリンクを正規表現で選ぶ", host=J)
    for t in getattr(B, "JPX_HTML_TARGETS", []):
        put(t["sheet"], url=t.get("url"), page=t.get("url"), site="JPX 日本取引所グループ",
            fmt="html", parser="pandas.read_html（表をそのまま）",
            how="ページのHTMLの表を読む", host=J)
    for t in getattr(B, "JPX_JS_TARGETS", []):
        put(t["sheet"], url=t.get("url"), page=t.get("url"), site="JPX 日本取引所グループ",
            fmt="html(JS描画)", parser="ブラウザで描画後のDOMから表",
            how="JSで描くページなのでブラウザを使う", host=J)
    for t in getattr(B, "JPX_JSON_FILE_TARGETS", []):
        put(t["sheet"], api=t.get("json"), url=t.get("json"), page=t.get("referer"),
            site="JPX 日本取引所グループ", fmt="json→csv",
            parser=f"JSONの{t.get('file')}が実ファイル名・{t.get('date')}が日付",
            how="automationのJSONを読んで実ファイルを取る", host=J)
    for t in getattr(B, "JPX_PDF_TARGETS", []):
        put(t["sheet"], url=t.get("direct") or "", page=t.get("url") or "",
            site="JPX 日本取引所グループ", fmt="pdf",
            parser=f"pdfparse.parse_{t.get('parser', 'raw')}",
            how=("URLを日付で組む（直リンク）" if t.get("direct")
                 else "掲載ページのリンクから選ぶ"), host=J)
    for t in getattr(B, "JSDA_FILE_TARGETS", []):
        put(t["sheet"], page=t.get("url"), site="日本証券業協会",
            filename=t.get("pattern", ""), fmt="csv/xlsx", parser="配布ファイルを直読み",
            how="掲載ページのリンクを正規表現で選ぶ", host="market.jsda.or.jp")
    for t in getattr(B, "EXSTATS_TARGETS", []):
        put(t["sheet"], url=t.get("url"), page=t.get("url"),
            site={"jpx": "JPX", "fse": "福岡証券取引所", "nse": "名古屋証券取引所",
                  "sse": "札幌証券取引所"}.get(t.get("src"), t.get("src", "")),
            fmt="html", parser="pandas.read_html", how="統計ページの表を読む")
    host_jax = "www.japanalternativex.co.jp"
    for row in getattr(B, "JAX_CSV_TARGETS", []):
        sheet, path, fname = (list(row) + ["", ""])[:3]
        put(sheet, api=f"POST https://{host_jax}/api/download",
            url=f"https://{host_jax}{path}", filename=fname,
            site="JapanAlternativeX（PTS）", fmt="csv(cp932)",
            parser="CSVの見出し行を点数付けで選んで読む",
            how="POST /api/download に {url, filename} を投げる（GETは404）", host=host_jax)
    for row in getattr(B, "JAX_FILES", []):
        sheet, path = (list(row) + [""])[:2]
        put(sheet, url=f"https://{host_jax}{path}", site="JapanAlternativeX（PTS）",
            fmt="xlsx", parser="Excelを直読み", how="日付をURLに入れて直取り", host=host_jax)
    put("JAX_株式相場表",
        url="https://www.japanalternativex.co.jp/files/daily_quotes_reports/ohlc-report-{ymd}.pdf",
        page="https://www.japanalternativex.co.jp/ja/market-info",
        site="JapanAlternativeX（PTS）", fmt="pdf",
        parser="jaxquote.parse_pdf（コードを見つけて末尾10個の数値を取る）",
        how="Referer が無いと403。付けて直取り。無い日は前営業日へ", host=host_jax)
    host_jnx = "www.japannext.co.jp"
    for row in getattr(B, "JPTS_CSV", []):
        sheet, url = (list(row) + [""])[:2]
        put(sheet, url=url, site="Japannext証券（PTS）", fmt="csv",
            parser="CSVの見出し行を点数付けで選んで読む",
            how="配布CSVを直取り（セッション別のパスを組む）", host=host_jnx)
    for row in getattr(B, "JPTS_DATED_CSV", []):
        sheet, url = (list(row) + [""])[:2]
        put(sheet, url=url, site="Japannext証券（PTS）", fmt="csv",
            parser="CSVを読む（先頭のメタ行を外して日付を列にする）",
            how="日付をURLに入れて直取り", host=host_jnx)
    for row in getattr(B, "JPTS_DATED_XLSX", []):
        sheet, url = (list(row) + [""])[:2]
        put(sheet, url=url, site="Japannext証券（PTS）", fmt="xlsx",
            parser="Excelを直読み", how="日付をURLに入れて直取り", host=host_jnx)
    for row in getattr(B, "JPTS_INFO_JS", []):
        sheet, url = (list(row) + [""])[:2]
        put(sheet, url=url, site="Japannext証券（PTS）", fmt="js(配列代入文)",
            parser="正規表現で var[n]=[..]; を取り、csv.readerで列に割る",
            how="JSONではなくJSの配列代入文。夜間立会の最中でも取れる", host=host_jnx)
    for row in getattr(B, "JPTS_MASTER", []):
        sheet, url = (list(row) + [""])[:2]
        put(sheet, url=url, site="Japannext証券（PTS）", fmt="json",
            parser="JSONを直読み", how="銘柄マスターを直取り", host=host_jnx)
    for code, sheet in getattr(B, "ODX_CONTENTS", []):
        put(sheet, api=f"https://api.odx.co.jp/contents/file?contentsCode={code}",
            site="大阪デジタルエクスチェンジ（PTS）", fmt="xlsx/csv",
            parser="ポインタJSONのurlを辿って実ファイルを読む",
            how=f"contents/file?contentsCode={code} → {{url, filename}} → 実ファイル。"
                "Referer/Originが無いと403", host="api.odx.co.jp")
    for grp, kind in (("REGIONAL_FSE_DATED", "日付入り"), ("REGIONAL_FSE_MONTHLY", "月次"),
                      ("REGIONAL_FSE_STATIC", "固定URL"), ("REGIONAL_NSE_DATED", "日付入り"),
                      ("REGIONAL_NSE_MONTHLY", "月次"), ("REGIONAL_SSE_STATIC", "固定URL")):
        for row in getattr(B, grp, []):
            sheet, ext, url = (list(row) + ["", ""])[:3]
            site = ("福岡証券取引所" if "FSE" in grp else
                    "名古屋証券取引所" if "NSE" in grp else "札幌証券取引所")
            put(sheet, url=url, site=site, fmt=ext,
                parser=("pdfparse（文字位置で列を揃える）" if ext == "pdf" else "Excelを直読み"),
                how=f"{kind}のURLを組んで直取り")
    for sheet, (url, _x) in (getattr(B, "KABUTAN_RANKINGS", {}) or {}).items():
        put(sheet, url=url, page=url, site="株探（kabutan.jp）", fmt="html",
            parser="pandas.read_html（全ページ）", how="遅延の公開値のみ。全ページ辿る",
            host="kabutan.jp")
    for row in getattr(B, "KARAURI_PAGES", []):
        sheet, url = (list(row) + [""])[:2]
        put(f"空売り_{sheet}", url=url, page=url, site="karauri.net", fmt="html",
            parser="pandas.read_html", how="ページの表を読む", host="karauri.net")
    return meta


# ── 1モードを走らせる ────────────────────────────────────────────────
# ── 取得中に実URLを捕まえる ──────────────────────────────────────────
# 手書きの対応表はシート名でしか引けない。ところが払い出しのシート名には
# 日付やセッション（_夜 など）が付くので、定義リストのキーと一致しない。
# jpts 55枚・regional 100枚がそれで丸ごと空欄になっていた（2026-12-11に判明）。
# そこで本番が実際に叩いたURLを取得中に記録する。これなら名前合わせが要らない。

_SITES = (
    # 先に当たったものを使う。JSCCは jpx.co.jp/jscc/ の下にあるのでJPXより前に置く
    ("jpx.co.jp/jscc", "日本証券クリアリング機構"),
    ("jpx.co.jp", "JPX 日本取引所グループ"),
    ("port.jpx.co.jp", "JPX 日本取引所グループ"),
    ("www2.jpx.co.jp", "JPX 日本取引所グループ"),
    ("jsda.or.jp", "日本証券業協会"),
    ("japannext.co.jp", "Japannext証券（PTS）"),
    ("japanalternativex.co.jp", "JapanAlternativeX（PTS）"),
    ("odx.co.jp", "大阪デジタルエクスチェンジ（PTS）"),
    ("taisyaku.jp", "日本証券金融（日証金）"),
    ("jscc.co.jp", "日本証券クリアリング機構"),
    ("jasdec.com", "証券保管振替機構（JASDEC）"),
    ("fse.or.jp", "福岡証券取引所"),
    ("nse.or.jp", "名古屋証券取引所"),
    ("sse.or.jp", "札幌証券取引所"),
    ("kabutan.jp", "株探"),
    ("karauri.net", "karauri.net"),
    ("tradingview.com", "TradingView"),
    ("spglobal.com", "S&P Global"),
    ("lexis-asone.jp", "レクシスネクシス（JPX規則）"),
    ("release.tdnet.info", "TDnet（適時開示）"),
    ("tdnet.info", "TDnet（適時開示）"),
)
# 拡張子 → (形式, 解析方法)
_BY_EXT = {
    ".xlsx": ("xlsx", "openpyxlでExcelを読む（見出し行を探して整形）"),
    ".xls": ("xls", "xlrd/OLEでExcelを読む（見出し行を探して整形）"),
    ".csv": ("csv", "文字コードを判定して読み、見出し行を点数付けで選ぶ"),
    ".pdf": ("pdf", "pdfplumberで文字を取り、位置で列を揃える"),
    ".json": ("json", "JSONを読んで表にする"),
    ".js": ("js", "正規表現で配列代入文を取り、csv.readerで列に割る"),
    ".html": ("html", "pandas.read_htmlで表を読む"),
    ".htm": ("html", "pandas.read_htmlで表を読む"),
    ".zip": ("zip", "zipを展開して中のExcel/CSVを読む"),
    ".txt": ("txt", "テキストをそのまま読む"),
}


def _site_of(url):
    u = (url or "").lower()
    for frag, name in _SITES:
        if frag in u:
            return name
    m = re.match(r"https?://([^/]+)", u)
    return m.group(1) if m else ""


def _fmt_of(url, ext=""):
    e = (ext or "").lower()
    if not e:
        m = re.search(r"\.([a-z0-9]{2,5})(?:\?|#|$)", (url or "").lower())
        e = "." + m.group(1) if m else ""
    if not e.startswith("."):
        e = "." + e
    return _BY_EXT.get(e, ("", ""))


_DATE_IN_NAME = re.compile(r"[_\s]?(20\d{2}[-/]?\d{2}[-/]?\d{2}|20\d{2}[-/]\d{1,2})")


def _norm_sheet(name):
    """日付や連番を落として名前を突き合わせやすくする。"""
    n = _DATE_IN_NAME.sub("", str(name))
    n = re.sub(r"_(\d{1,3})$", "", n)
    return n.strip(" _-")


class Recorder:
    """本番の取得関数を包んで、シートごとの実URLを集める。

    触るのは bulk の2つだけ。終わったら必ず元に戻す（戻さないと以降の
    取得が全部記録されたままになる）。
    """

    def __init__(self, bulk):
        self.bulk = bulk
        self.by_sheet = {}     # シート名 → {url, ext, rows}
        self.urls = []         # 叩いた順にURL
        self._orig = {}

    def __enter__(self):
        b = self.bulk
        # 最下層も包む。fetcher ごとに取得の入口が違うので、ここを押さえないと
        # 取りこぼす（jpx 34枚・offexch 8枚などが空欄のままだった）。
        import urllib.request
        self._orig["urlopen"] = urllib.request.urlopen

        def urlopen(req, *a, **kw):
            try:
                u = req.full_url if hasattr(req, "full_url") else str(req)
                self.urls.append((u, 0))
            except Exception:
                pass
            return self._orig["urlopen"](req, *a, **kw)

        urllib.request.urlopen = urlopen
        self._urllib = urllib.request
        try:
            import requests
            self._orig["req_request"] = requests.Session.request

            def rrequest(sess, method, url, *a, **kw):
                self.urls.append((str(url), 0))
                return self._orig["req_request"](sess, method, url, *a, **kw)

            requests.Session.request = rrequest
            self._requests = requests
        except Exception:
            self._requests = None
        self._orig["fetch_public_url"] = b.fetch_public_url
        self._orig["_save_raw"] = b._save_raw
        for name in ("_get", "_get_text"):
            if hasattr(b, name):
                self._orig[name] = getattr(b, name)

        def fetch(url, *a, **kw):
            # 呼ぶ前に記録する。あとで足すと、例外になったURLが残らない。
            # 取れなかったURLこそ台帳に要る（株探の405がそれで空欄になっていた）。
            self.urls.append((str(url), 0))
            return self._orig["fetch_public_url"](url, *a, **kw)

        def wrap(name):
            orig = self._orig[name]

            def inner(url, *a, **kw):
                self.urls.append((str(url), 0))
                return orig(url, *a, **kw)
            return inner

        def save(source, sheet, ext, raw, rows, source_url=None, job=None, **kw):
            url = source_url or ""
            if not url and self.urls:
                url = self.urls[-1][0]      # 直前に叩いたURLが素性として一番近い
            self.by_sheet[str(sheet)] = {"url": url, "ext": str(ext or ""), "rows": rows}
            return self._orig["_save_raw"](source, sheet, ext, raw, rows,
                                           source_url=source_url, job=job, **kw)

        b.fetch_public_url = fetch
        b._save_raw = save
        for name in ("_get", "_get_text"):
            if name in self._orig:
                setattr(b, name, wrap(name))
        return self

    def __exit__(self, *exc):
        if "urlopen" in self._orig:
            self._urllib.urlopen = self._orig.pop("urlopen")
        if self._requests is not None and "req_request" in self._orig:
            self._requests.Session.request = self._orig.pop("req_request")
        for k, v in self._orig.items():
            setattr(self.bulk, k, v)
        return False

    def all_urls(self, limit=3):
        """そのモードが叩いたURL（重複を除いて順どおり）。"""
        seen, out = set(), []
        for u, _ in self.urls:
            if u not in seen and u.startswith("http"):
                seen.add(u)
                out.append(u)
        return out[:limit]

    def lookup(self, sheet):
        """シート名から {url, ext, rows}。日付違いも拾う。"""
        s = str(sheet)
        if s in self.by_sheet:
            return self.by_sheet[s]
        n = _norm_sheet(s)
        for k, v in self.by_sheet.items():
            if _norm_sheet(k) == n:
                return v
        for k, v in self.by_sheet.items():            # 部分一致まで緩める
            if n and (n in k or _norm_sheet(k) in n):
                # 名前が同じでなければ、1つのファイルを割った1枚とみなす
                return v if _norm_sheet(k) == n else dict(v, split=True)
        # 1つのファイルを複数シートに割ったもの（分布_…、貸借1204_…、立会外_日次 …）は
        # 払い出し名が生ファイル名と違う。頭から順に短くして当てる。
        parts = re.split(r"[_\s（(]", n)
        for cut in range(len(parts) - 1, 0, -1):
            head = "_".join(parts[:cut])
            if len(head) < 2:
                break
            for k, v in self.by_sheet.items():
                if _norm_sheet(k).startswith(head) or head.startswith(_norm_sheet(k)):
                    return dict(v, split=True)
        return {}

    def only_host(self):
        """そのグループで叩いたホストが1つだけならそれを返す。"""
        hosts = {re.sub(r"^https?://([^/]+).*", r"\1", u) for u, _ in self.urls}
        return next(iter(hosts)) if len(hosts) == 1 else ""


def _user_settings(g):
    """settings.json の値（鍵・リクエストの書き方）を読む。書かない。
    opts_if_empty は、その項目が空のときだけ使う（Alpha Vantage の見本の鍵など）。"""
    out = {}
    try:
        from core.settings import load_settings
        out.update({k: v for k, v in (load_settings() or {}).items() if v not in (None, "")})
    except Exception:
        pass
    for k, v in (g.get("opts_if_empty") or {}).items():
        if not str(out.get(k, "") or "").strip():
            out[k] = v
    return out


def audit_group(key, opts_extra=None):
    """1グループを本番の fetcher で取得して、記録のリストを返す。"""
    import pandas as pd
    from core import bulk
    from core.jobs import Job
    from core.settings import MODES

    g = GROUPS.get(key) or EXTRA_GROUPS[key]
    mode = g["mode"]
    fetcher = bulk.BULK.get(mode)
    if fetcher is None:
        return [{"グループ": key, "モード": mode, "概要": "fetcherが無い", "確認済み": "いいえ"}]

    # 既定オフのゲートを含め、全部オンにして確かめる。設定ファイルは書かない。
    opts = {}
    for m in MODES.values():
        if m.get("gate"):
            opts[m["gate"]] = True
    opts.update({"sleep_min": 1.5, "jpx_browser_pages": False, "jpx_optional": True})
    if key in EXTRA_GROUPS:
        opts.update(_user_settings(g))
    opts.update(g.get("opts") or {})
    opts.update(opts_extra or {})

    job = Job(mode, list(g.get("tickers") or []), opts)
    t0 = time.time()
    err = ""
    with Recorder(bulk) as rec:       # 取得中に実URLを捕まえる
        try:
            payload = fetcher(job)
        except Exception as e:
            payload = {}
            err = f"{type(e).__name__}: {e}"
            job.logs.append({"level": "error", "msg": err,
                             "trace": traceback.format_exc()[-800:]})
    took = time.time() - t0
    # runner.py と同じ整形パスを通す。通さないと台帳が本番とずれる。
    try:
        from core import twolevel
        twolevel.tidy_payload(job, payload)
    except Exception as e:
        job.logs.append({"level": "warn", "msg": f"列名の整えをスキップ: {e}"})

    meta = build_meta()
    logs = []
    for entry in job.logs:
        if isinstance(entry, dict):
            logs.append(f"[{entry.get('level', '')}] {entry.get('msg', entry.get('message', ''))}")
        else:
            logs.append(str(entry))
    errs_by_url = {str(e.get("url", "")): str(e.get("reason", ""))
                   for e in getattr(job, "error_urls", []) or []}

    recs = []
    if not isinstance(payload, dict):
        payload = {}
    from core.twolevel import TIDY_SUFFIX
    # 整形版の名前は31文字に収めるため元の名前を短くして付く（tidy_name）。
    # 「元の名前＋_整形」だけで探すと、長い名前の整形版を見落とす（JSCC_IRS月次_… 2026-12-15）
    from core.twolevel import tidy_name
    tidied = {k for k in payload if not str(k).endswith(TIDY_SUFFIX)
              and (str(k) + TIDY_SUFFIX in payload or tidy_name(str(k)) in payload)}
    _save_sheets(key, payload)      # あとで取り直さずに検査だけやり直せるように残す
    for sheet, df in payload.items():
        if not isinstance(df, pd.DataFrame):
            recs.append({"グループ": key, "モード": mode, "取得内容": str(sheet),
                         "概要": f"DataFrameではない（{type(df).__name__}）",
                         "確認済み": "いいえ"})
            continue
        m = dict(meta.get(str(sheet), {}))
        got = rec.lookup(sheet)                      # 実際に叩いたURL
        url = m.get("url") or got.get("url", "")
        many = False
        if not url:
            # 1枚の表を複数URLから作るもの（JSCCの一覧、JPXクオート、検索索引など）は
            # 1本に決められない。モードが叩いたURLを並べて、そう書く。
            lst = rec.all_urls()
            if lst:
                url = " ／ ".join(lst)
                many = True
        fname = m.get("filename") or (url.rsplit("/", 1)[-1].split("?")[0]
                                      if url and not many else "")
        fmt, parser = _fmt_of("" if many else url, got.get("ext", ""))
        site = m.get("site") or _site_of(url) or _site_of("https://" + rec.only_host())
        notes = check_notation(sheet, df)
        ok = len(df) > 0 and not any("0行" in n for n in notes)
        # 1行だけの表は中身を残す。「該当なし」か「失敗」かの判断に使う。
        first = ""
        if len(df) <= 1 and len(df.columns) <= 2 and len(df):
            first = " / ".join(str(v) for v in df.iloc[0] if str(v).strip())
        recs.append({
            "グループ": key,
            "モード": mode,
            "モード名": MODES.get(mode, {}).get("label", mode),
            "取得内容": str(sheet),
            "URL": url,
            "正規のファイル名": "" if many else fname,
            "サイト名": site,
            "取得API": m.get("api") or ("なし（URLを直接取得）" if url else ""),
            "取得時のファイル形式": m.get("fmt") or fmt,
            "解析方法": m.get("parser") or parser,
            "取得ページのURL": m.get("page") or ("直リンクのため掲載ページを経由しない"
                                             if url else ""),
            "スクレイピング手法": m.get("how") or (
                ("このモードが叩いた複数URLから作る表（URL欄に並べた）" if many
                 else "1つのファイルを複数シートに割ったうちの1枚" if got.get("split")
                 else "本番の取得関数が叩いたURLをそのまま読む") if url else ""),
            "行数": len(df),
            "列数": len(df.columns),
            "ヘッダー項目すべて": " / ".join(str(c) for c in df.columns),
            "先頭行": first,
            "コード列": code_column(df),
            "分析方法": ("証券コードで横結合できる" if code_column(df)
                        else "コード列が無いので単独シート"),
            "整形版": ("あり" if str(sheet) in tidied
                     else "これが整形版" if str(sheet).endswith(TIDY_SUFFIX) else ""),
            "概要": "；".join(notes) if notes else "ずれは見つからなかった",
            "確認済み": "はい" if ok else "いいえ",
            "UI側で使えるのか": "はい（項目として選べる）",
            "抽出ロイド君で使えるページ名": MODES.get(mode, {}).get("label", mode),
            "秒": round(took, 1),
        })

    if not recs:
        recs.append({
            "グループ": key, "モード": mode,
            "モード名": MODES.get(mode, {}).get("label", mode),
            "取得内容": "(1枚も取れなかった)",
            "概要": err or "payloadが空。" + "／".join(logs[-3:]),
            "確認済み": "いいえ",
            "UI側で使えるのか": "はい（項目としては出る）",
            "抽出ロイド君で使えるページ名": MODES.get(mode, {}).get("label", mode),
            "秒": round(took, 1),
        })
    for r in recs:
        r["ログ末尾"] = " ／ ".join(logs[-4:])
        if errs_by_url:
            r["失敗したURL"] = " ／ ".join(f"{u} → {why}"
                                      for u, why in list(errs_by_url.items())[:4])
    return recs


def _out_dir():
    from core.settings import OUT_DIR
    d = os.path.join(OUT_DIR, OUT_SUB)
    os.makedirs(d, exist_ok=True)
    return d


def _sheet_dir(group):
    d = os.path.join(_out_dir(), "sheets", group)
    os.makedirs(d, exist_ok=True)
    return d


def _save_sheets(group, payload):
    """取れた表をそのまま残す。検査項目を足したときに取り直さずに済む。"""
    import pandas as pd
    from core.utils import clean_file_stem
    d = _sheet_dir(group)
    for sheet, df in (payload or {}).items():
        if not isinstance(df, pd.DataFrame):
            continue
        try:
            name = clean_file_stem(str(sheet), ".csv")
            if not name.lower().endswith(".csv"):
                name += ".csv"          # 付かないことがある。recheck の glob が外れる
            df.to_csv(os.path.join(d, name), index=False, encoding="utf-8-sig")
        except Exception:
            pass


def recheck():
    """保存した表を読み直して、検査だけやり直す（取得はしない）。"""
    import glob

    import pandas as pd
    from core.settings import MODES
    base = os.path.join(_out_dir(), "sheets")
    if not os.path.isdir(base):
        print("保存した表がありません。先に --group を走らせてください。")
        return 1
    old = {(r.get("モード"), r.get("取得内容")): r for r in load()}
    meta = build_meta()
    # 保存した表が無いシート（名前が長くて保存に失敗した等）も落とさない。
    # 0件で上書きして記録を消したことがあるので、取りこぼしに敏感にしてある。
    out = []
    kept = set()
    for gdir in sorted(glob.glob(os.path.join(base, "*"))):
        group = os.path.basename(gdir)
        mode = GROUPS.get(group, {}).get("mode", group)
        paths = [q for q in sorted(glob.glob(os.path.join(gdir, "*")))
                 if not os.path.isdir(q)]
        for path in paths:
            try:
                df = pd.read_csv(path, dtype=str, keep_default_na=False,
                                 na_values=[""], low_memory=False)
            except Exception as e:
                print(f"  読めない: {path} {e}")
                continue
            sheet = os.path.splitext(os.path.basename(path))[0]
            prev = old.get((mode, sheet), {})
            # 保存した表の正しいシート名は、元の記録から拾う（ファイル名は整形済み）
            for (m, s) in old:
                if m == mode and s.replace("/", "_") == sheet:
                    sheet = s
                    prev = old[(m, s)]
                    break
            m = meta.get(sheet, {})
            notes = check_notation(sheet, df)
            cc = code_column(df)
            first = ""
            if len(df) <= 1 and len(df.columns) <= 2 and len(df):
                first = " / ".join(str(v) for v in df.iloc[0] if str(v).strip())
            r = dict(prev)
            r["先頭行"] = first
            r.update({
                "グループ": group, "モード": mode,
                "モード名": MODES.get(mode, {}).get("label", mode),
                "取得内容": sheet,
                "URL": m.get("url", "") or prev.get("URL", ""),
                "正規のファイル名": m.get("filename", "") or prev.get("正規のファイル名", ""),
                "サイト名": m.get("site", "") or prev.get("サイト名", ""),
                "取得API": m.get("api", "") or prev.get("取得API", ""),
                "取得時のファイル形式": m.get("fmt", "") or prev.get("取得時のファイル形式", ""),
                "解析方法": m.get("parser", "") or prev.get("解析方法", ""),
                "取得ページのURL": m.get("page", "") or prev.get("取得ページのURL", ""),
                "スクレイピング手法": m.get("how", "") or prev.get("スクレイピング手法", ""),
                "行数": len(df), "列数": len(df.columns), "コード列": cc,
                "ヘッダー項目すべて": " / ".join(str(c) for c in df.columns),
                "分析方法": ("証券コードで横結合できる" if cc else "コード列が無いので単独シート"),
                "概要": "；".join(notes) if notes else "ずれは見つからなかった",
    "確認済み": "はい" if len(df) > 0 else "いいえ",
                "UI側で使えるのか": "はい（項目として選べる）",
                "抽出ロイド君で使えるページ名": MODES.get(mode, {}).get("label", mode),
            })
            out.append(r)
    if not out:
        # 0件で上書きすると記録が消える。実際に消して作り直した（2026-12-11）。
        print("検査できる表が1枚も見つかりませんでした。記録は書き換えません。")
        return 1
    p = os.path.join(_out_dir(), JSONL)
    with open(p, "w", encoding="utf-8") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"{len(out)} 行を検査し直しました → {p}")
    return 0


def append(recs):
    p = os.path.join(_out_dir(), JSONL)
    with open(p, "a", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return p


def load():
    p = os.path.join(_out_dir(), JSONL)
    if not os.path.exists(p):
        return []
    out = []
    with open(p, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    return out


COLUMNS = ["グループ", "モード", "モード名", "取得内容", "URL", "正規のファイル名", "サイト名",
           "取得内容詳細", "取得API", "取得時のファイル形式", "解析方法", "分析方法",
           "取得ページのURL", "スクレイピング手法", "行数", "列数", "コード列",
           "ヘッダー項目すべて", "先頭行", "整形版", "概要", "原因（確認済み）", "直し方",
           "確認済み", "UI側で使えるのか",
           "抽出ロイド君で使えるページ名", "秒", "ログ末尾", "失敗したURL"]


# ── 取れなかったものの原因（2026-12-10に1件ずつ当たって確かめた）────────
# ログの文面だけでは「サイトが変わった」「この環境だけ」「その日は該当が無い」の
# 区別がつかないので、実際にURLを叩いて確かめた結果をここに置く。
# key はシート名、値は (原因, 直し方)。
DIAGNOSIS = {
    # 株探：本番の fetch_public_url は「検証したIPへ直結」する（SSRF対策）。
    # この環境の出口IPに対して株探が405を返す。プロキシ経由なら200で取れた。
    # 利用者のPCは直結でも家庭/社内のIPなので通る見込みだが、ここでは確かめられない。
    **{s: ("この環境の出口IPに405。プロキシ経由では200で取れた（69,412B）。"
           "サイト側の変更ではなくIP由来の可能性が高い",
           "利用者のPCで1回動かして確かめる。405が出るならヘッダ/間隔を見直す")
       for s in ("売買代金ランキング", "出来高ランキング", "52週高値更新", "52週安値更新",
                 "PTS昼_値上がり率", "PTS昼_値下がり率", "PTS昼_売買代金", "PTS昼_出来高",
                 "PTS夜_値上がり率", "PTS夜_値下がり率", "PTS夜_売買代金", "PTS夜_出来高",
                 "適時開示", "決算速報", "大株主ディレクトリ")},
    # 札証：ページは200で返るが <table> が1つも無い。中身はPDF。
    **{s: ("ページは200だが<table>が0個。中身はPDF（daily_report.pdf 等）。"
           "HTML対象として登録しているのが合っていない",
           "PDF対象に移してPDFを解析する")
       for s in ("札証_空売り集計日次", "札証_空売り集計月次", "札証_空売り残高情報",
                 "札証_月間出来高", "札証_時価総額")},
    # 名証：同じく中身はPDF（./files/zenba.pdf）。
    **{s: ("ページは200だが表は1行の飾り。中身は ./files/zenba.pdf",
           "PDF対象に移す")
       for s in ("名証_前場相場表", "名証_相場表速報")},
    # JPX市況：<table>の見出しはあるが行はJSで描く。HTML対象では空になる。
    **{s: ("<table>の見出し（市場名/出来高/売買代金/時価総額…）はあるが行が0。"
           "本文をJavaScriptで描くページ",
           "JPX_JS_TARGETS（ブラウザ描画）へ移す")
       for s in ("株式・債券市況", "市況_過去5営業日")},
    "外国人保有制限銘柄": (
        "JASDECのページがフォーム式のCSVダウンロードに変わっていた。"
        "対象会社と期間を選んで[CSVファイルダウンロード]を押す作りで、"
        "静的な .csv リンクは1本も無い（_jasdec_find_csv_url は .csv しか探さない）",
        "フォームへのPOST（対象会社=全て・期間指定）に作り替える"),
    **{s: ("日付入りURL。その日に該当が無ければファイル自体が置かれない（異常ではない見込み）",
           "該当のある日に取り直して確かめる")
       for s in ("福証_空売り規制翌日", "福証_空売り価格規制", "福証_空売り価格規制2")},
    "貸借1204_新規_その他": ("その週のこの区分が空（元ファイルに行が無い）",
                        "異常ではない。元ファイル側の都合"),
    "Japannext_2026-12-10_歩み値_夜": ("取得した時刻が夜間立会の前。まだ歩み値が無い",
                                   "夜間立会のあとに取る"),
    "エラー": ("jpxdetail は証券コードの指定が要るモード。銘柄なしで動かしたため",
             "銘柄を指定して動かす"),
    **{s: ("名証の月報PDFのうち、この表番号は該当ページが無いか1行だけ",
           "元PDFを見て表番号の対応を確かめる")
       for s in ("名証_月報株式投信_表11", "名証_月報株式投信_表12",
                 "名証_月報株式投信_表16", "名証_月報株式投信_表17")},
    **{s: ("福証の注意喚起ページ。該当が無い日は1行だけになる",
           "該当のある日に取り直して確かめる")
       for s in ("福証_注意喚起情報_1", "福証_注意喚起情報_2")},
    **{s: ("1行×2千列以上。見出し行だけを列として読み、本文が行になっていない",
           "索引の構造を見て行方向に読み直す")
       for s in ("検索索引", "検索索引static")},
    "JSDA_売買参考統計値": ("列名に改行が24個入り、20列が全行空。見出しが2段の配布ファイル",
                     "見出しの段組みをほどいてから読む"),
}

# 「その日は元から無い」と書いてある1行。失敗ではない。
# 「その日は元から無い」と書いてある1行。失敗ではない。
# 「データなし」も中身を取りに行けて中身が無かった場合の言い回しで、
# 取得に失敗したときは「取得できませんでした（…）」のように理由が書かれる。
_NONE_RE = re.compile(r"(該当なし|ございません|ありません|該当が無い|"
                      r"対象となる銘柄が|データなし|取得なし)")
_FAILED_RE = re.compile(r"(取得できませんでした|アクセス制限|HTTP\s*\d{3}|"
                        r"見つかりません|エラー|失敗)")

# 失敗したときに fetcher が1行だけ返す「お知らせ用」の表。列名がこれだけなら中身は無い。
_SENTINEL_HEADERS = {"Message", "メッセージ", "状態", "結果", "エラー", "note", "備考"}
_HTTP_RE = re.compile(r"(HTTP\s*\d{3}|403|404|405|アクセス制限|タイムアウト|検出できません|"
                      r"見つからない|データがありません|構成変更)")


_META_COLS = ("Market", "セッション", "Date", "TIME")


def meta_header(header):
    """「ヘッダー項目すべて」が先頭の覚え書き行なら True。

    Japannextの配布CSVは先頭に Market,セッション,Date,Update Time などの
    覚え書きが1〜2行あり、本当の見出しはその下にある。覚え書きを見出しに採ると
    本当の列名が1行目のデータに落ち、列もそこで打ち切られる。
    売買代金別 4,201行が SYMBOL / Security Name / Value (JPY) を失っていた。
    """
    cols = [c.strip() for c in (header or "").split(" / ") if c.strip()]
    if not cols or len(cols) > 5:
        return False
    # 「Update Time」「TIME」や日付そのものが列名にあるのが決め手。
    # これが無ければ本物の見出しとみなす（Date / Symbol は本物）。
    strong = [c for c in cols
              if c.startswith("Update Time") or c == "TIME"
              or re.fullmatch(r"20\d\d-\d\d-\d\d.*", c)]
    if not strong:
        return False
    return all(c in _META_COLS or c in strong for c in cols)


def refine(r):
    """1行しかない表が「取得失敗のお知らせ」か「本当に1件だけ」かを分ける。

    1行＝失敗とは限らない。制限値幅の該当銘柄は、その日に1銘柄だけなら1行で正しい。
    逆に取得に失敗した fetcher は Message 1列の表を返す。列名で見分ける。
    """
    rows = r.get("行数")
    header = [h.strip() for h in (r.get("ヘッダー項目すべて") or "").split(" / ") if h.strip()]
    notes = [n for n in (r.get("概要") or "").split("；") if n.strip()]
    notes = [n for n in notes if "1行だけ" not in n and n != "ずれは見つからなかった"]
    if meta_header(r.get("ヘッダー項目すべて")) and not any("覚え書き" in n for n in notes):
        notes.insert(0, "先頭の覚え書き行を見出しに採っている（本当の列名が下の行に落ちている）")
    if rows is None or rows > 1:
        r["概要"] = "；".join(notes) if notes else "ずれは見つからなかった"
        d = DIAGNOSIS.get(r.get("取得内容") or "")
        if d:
            r["原因（確認済み）"], r["直し方"] = d
        return r
    sentinel = len(header) <= 1 and (not header or header[0] in _SENTINEL_HEADERS)
    # 「該当なし」は失敗ではない。その日は元から無い・元ファイルに行が無い等。
    # 失敗に数えると本当の失敗が埋もれるので、第3の状態として分ける。
    body = (r.get("先頭行") or "")
    if sentinel and _NONE_RE.search(body) and not _FAILED_RE.search(body):
        notes.insert(0, body[:120])
        r["確認済み"] = "該当なし"
        r["概要"] = "；".join(notes)
        d = DIAGNOSIS.get(r.get("取得内容") or "")
        if d:
            r["原因（確認済み）"], r["直し方"] = d
        return r
    if rows == 0 or sentinel:
        why = ""
        m = _HTTP_RE.search(r.get("ログ末尾") or "")
        if m:
            why = f"（ログ: {m.group(1)}）"
        notes.insert(0, f"取得できていない{why}")
        r["確認済み"] = "いいえ"
    elif rows == 1 and len(header) >= 2 and all(re.fullmatch(r"\d{1,2}", h) for h in header):
        # <th> の無い表で、見出しの行だけが残ったもの（データの行は「-」で落ちた）。
        # 特別周知銘柄・信用規制銘柄_2 がこれだった（2026-12-15。ページは 銘柄名/コード/周知開始日 と「-」の行）
        notes = [n for n in notes if "見出しが取れていない" not in n]
        notes.insert(0, "見出しの行だけ（その日は該当なし）")
        r["確認済み"] = "該当なし"
    elif rows == 1:
        notes.insert(0, "1行だが列は揃っている（その日の該当が1件という読み方でよい）")
        r["確認済み"] = "はい"
    r["概要"] = "；".join(notes)
    d = DIAGNOSIS.get(r.get("取得内容") or "")
    if d:
        r["原因（確認済み）"], r["直し方"] = d
    return r


# URLを取りに行かないモード（コード内の表やDBから作る／銘柄指定が要る）。
# 空欄のままだと「調べ漏れ」と区別がつかないので、理由を書く。
# 原本の再利用で今回は通信していないモードの取得先。コードの定数から取った事実。
_MODE_SITE = {
    "jlist": "JPX 日本取引所グループ（www2.jpx.co.jp の銘柄検索）",
    "jquote": "JPX 日本取引所グループ（quote.jpx.co.jp）",
    "offexch": "off-exchange.jp（立会外取引）",
    "tvscan": "TradingView（scanner.tradingview.com）",
    "tvfx": "TradingView（scanner.tradingview.com）",
    "tvall": "TradingView（scanner.tradingview.com）",
    "edinet": "金融庁 EDINET（api.edinet-fsa.go.jp）",
    "estat": "e-Stat 政府統計の総合窓口（api.e-stat.go.jp）",
    "hyperliquid": "Hyperliquid（api.hyperliquid.xyz）",
}

_NO_URL = {
    "値幅制限表": "取得しない。東証の呼値・制限値幅の公式表を core/ticksize.py に持っていて、そこから作る",
    "銘柄別ストップ高安": "取得しない。手元のDBの終値と公式表から計算して作る",
    "案内": "取得していない。ダウ平均は dow_json_path か dow_cookie の指定が要るため、手順の案内だけを返した",
    "エラー": "取得していない。証券コードの指定が要るモードを銘柄なしで動かしたため",
}


def fill_blanks(r):
    """空欄に理由を入れる。空白のままだと調べ漏れと見分けがつかない。"""
    url = (r.get("URL") or "").strip()
    many = "複数URL" in (r.get("スクレイピング手法") or "")
    sheet = r.get("取得内容") or ""
    why = _NO_URL.get(sheet)
    if not url:
        r["URL"] = why or "この実行では通信していない（原本の再利用、またはページ送りで複数URL）"
        r["サイト名"] = (r.get("サイト名")
                      or ("取得先なし（コード内の表・手元のDBから作る）" if why else "")
                      or _MODE_SITE.get(r.get("モード") or "", "")
                      or "取得先を特定できなかった（モードの実装を参照）")
        r["スクレイピング手法"] = r.get("スクレイピング手法") or (
            "取得しない（計算で作る表）" if why else "この実行では通信していない")
    if not (r.get("正規のファイル名") or "").strip():
        r["正規のファイル名"] = ("ファイルではなくページ" if url.endswith(("/", ".html", ".htm"))
                          else "複数ファイル" if many
                          else "ファイルなし（計算で作る表）" if why
                          else "ファイル名なし")
    if not (r.get("取得API") or "").strip():
        r["取得API"] = "なし（APIを使わない）"
    if not (r.get("取得ページのURL") or "").strip():
        r["取得ページのURL"] = ("掲載ページを経由しない" if url.startswith("http")
                           else "なし")
    if not (r.get("取得時のファイル形式") or "").strip():
        r["取得時のファイル形式"] = ("html" if url.endswith(("/", ".html", ".htm"))
                            else "複数形式" if many
                            else "なし（表を計算で作る）" if why else "不明")
    if not (r.get("解析方法") or "").strip():
        r["解析方法"] = ("pandas.read_htmlで表を読む" if url.endswith(("/", ".html", ".htm"))
                     else "URLごとに形式が違うので個別（モードの実装を参照）" if many
                     else "計算して組み立てる（取得しない）" if why
                     else "モードの実装を参照")
    return r


_HEADER_NOTE = re.compile(r"(見出し|列名|覚え書き|同名の列|縦横|2段)")


def mark_tidied(r):
    """整形版があるシートは、見出しの指摘に「解決済み」と添える。

    原本の列名は**わざと**そのままにしてある（仲良し君が名前で読むので変えない）。
    整形版が隣にあるのに「見出しが取れていない」とだけ出ていると、
    直し残しと見分けがつかない。
    """
    if _replaced_by(str(r.get("取得内容") or "")):
        notes = [n for n in (r.get("概要") or "").split("；") if n.strip() and not n.startswith("※")]
        notes.append(f"※元の表は列名が崩れる。読むなら「{_replaced_by(r['取得内容'])}」を使う（元は残している）")
        r["概要"] = "；".join(notes)
        return r
    if (r.get("整形版") or "") != "あり":
        return r
    notes = [n for n in (r.get("概要") or "").split("；") if n.strip()]
    if any(_HEADER_NOTE.search(n) for n in notes):
        notes.append(f"※この指摘は隣の「{r.get('取得内容')}_整形」で解決済み"
                     "（原本の列名は仲良し君のために残している）")
        r["概要"] = "；".join(notes)
    return r


# 「気になる点」の分け方（2026-12-15）。前は「ずれは見つからなかった」以外を全部数えていて、
# 1件だけの日・該当なし・取得先のデータそのものの書き方・整形版で直っているものまで
# 「気になる点 282」に入っていた。直すべきものだけを数える。
_INFO_NOTE = re.compile(r"^(1行だが列は揃っている|該当なし|データなし|見出しの行だけ|その日に対象となる銘柄がありませんでした|※この指摘は隣の)")
_SHAPE_NOTE = re.compile(r"(日付の書き方が混在|全角英字と半角英字が混在|コードが5桁|コード列が複数|"
                         r"カンマ付き文字列|全角括弧|半角カタカナ|全角数字|列名に改行|見出しの無いCSV)")
_TIDY_NOTE = re.compile(r"(見出し|列名|覚え書き|同名の列|縦横|2段|全行が空|カンマ付き|col_)")
ISSUE_KINDS = ("直すもの", "整形版で解決", "取得先のデータの形", "異常ではない")
# 整形版でも列名が直らないと分かっているもの（検査では崩れを見抜けない）と、その代わりの版。
# 名証の月報PDFの表7は、日本語と英語の見出しが2段・縦書きで、罫線から読むと文字が細切れになる
# （「出所 / /Mon / th: / 20 / 26/10 …」2026-12-15）。文字の行から読んだ版を別のシートで足した。
KNOWN_BROKEN = {
    "名証_月報参考統計_表7": "名証_月報参考統計_発行済株式数増減",
    "名証_月報株式投信_表7": "名証_月報株式投信_売買高売買代金",
    # 行列の形の表。整った形は別のシート（2026-12-16）
    "呼値制限値幅OP": "呼値制限値幅OP表",
}


# 株式分布状況調査のPDF（報告・要綱・凡例）の1行1文の版「<名前>_本文」のシート名。report() で埋める
_PDF_DOCS = set()


def _replaced_by(name):
    """罫線から読んだPDFの元の表で、文字の位置から読み直した版があるもの（2026-12-16）。代わりの版の名前。"""
    if name in KNOWN_BROKEN:
        return KNOWN_BROKEN[name]
    m = re.fullmatch(r"(名証_月報.+)_表\d+", name)
    if m:
        return f"{m.group(1)}_p<ページ>"
    try:
        from core.jpxsources import JPX_PDF_TARGETS
        if name.startswith("月報") and name in {t["sheet"] for t in JPX_PDF_TARGETS}:
            return f"{name}_<表番号>（月報16・17 は {name}_一覧）"
        if name in {t["sheet"] for t in JPX_PDF_TARGETS if t.get("char_header")}:
            return f"{name}_表"
    except Exception:
        pass
    m = re.fullmatch(r"(福証_日報|札証_日報)_表\d+", name)
    if m:
        return f"{m.group(1)}_売買高売買代金・{m.group(1)}_相場表"
    if name == "札証_月間出来高":
        return "札証_月間出来高_相場表"
    if name.startswith("分布_") and _PDF_DOCS:
        from core.bulk import text_sheet_name
        if text_sheet_name(name) in _PDF_DOCS:
            return text_sheet_name(name)
    try:
        pass
    except Exception:
        pass
    return ""


def issue_kind(r):
    """1行（1シート）の指摘を分ける。指摘が無ければ空。"""
    base = str(r.get("取得内容") or "")
    if base.endswith("_整形"):
        base = base[:-3]
    if _replaced_by(base):
        return "整形版で解決"
    notes = [n.strip() for n in str(r.get("概要") or "").split("；") if n.strip()]
    notes = [n for n in notes if n != "ずれは見つからなかった"]
    if not notes:
        return ""
    real = [n for n in notes if not _INFO_NOTE.match(n)]
    if re.search(r"_(相場表|売買高売買代金)$", base):
        # 日報・月間相場表を文字の位置から読んだ版は、列を毎日そろえて残す。
        # その日に取引の無い列（当日決済取引・最終約定年月日など）は空のまま（2026-12-16）
        real = [n for n in real if not n.startswith("全行が空の列")]
    if not real:
        return "異常ではない"
    if (r.get("整形版") or "") in ("あり", "これが整形版"):
        real = [n for n in real if not _TIDY_NOTE.search(n)]
        if not real:
            return "整形版で解決"
    if all(_SHAPE_NOTE.search(n) for n in real):
        return "取得先のデータの形"
    return "直すもの"


def report():
    """記録から台帳（CSV・Markdown）を作る。"""
    import pandas as pd
    recs = [mark_tidied(fill_blanks(refine(dict(r)))) for r in load()]
    if not recs:
        print("記録がありません。先に --group を走らせてください。")
        return 1
    _PDF_DOCS.clear()
    _PDF_DOCS.update(str(r.get("取得内容")) for r in recs
                     if str(r.get("取得内容", "")).startswith("分布_") and str(r.get("取得内容")).endswith("_本文"))
    df = pd.DataFrame(recs)
    for c in COLUMNS:
        if c not in df.columns:
            df[c] = ""
    df = df[[c for c in COLUMNS if c in df.columns]]
    # ブラウザで描くページだけを取る jpx_browser でも小さな JPXマスター ができる。名前が同じなので、
    # 後から走らせると jpx の本物の JPXマスター を上書きしてしまう（2026-12-16）。台帳には載せない
    df = df[~((df["グループ"] == "jpx_browser") & df["取得内容"].astype(str).str.startswith("JPXマスター"))]
    df = df.drop_duplicates(subset=["モード", "取得内容"], keep="last")
    df = df.sort_values(["グループ", "取得内容"], kind="stable")

    d = _out_dir()
    csv = os.path.join(d, "抽出先台帳.csv")
    df.to_csv(csv, index=False, encoding="utf-8-sig")

    md = os.path.join(d, "抽出先台帳.md")
    ok = (df["確認済み"] == "はい").sum()
    none_n = (df["確認済み"] == "該当なし").sum()
    kinds = df.apply(lambda r: issue_kind(r.to_dict()), axis=1)
    issues = df[kinds == "直すもの"]
    with open(md, "w", encoding="utf-8") as f:
        f.write("# 抽出先の台帳\n\n")
        f.write(f"- 行数（確認したシート）: {len(df)}\n")
        f.write(f"- 取得できた: {ok} / 該当なし（異常ではない）: {none_n} / "
                f"取れなかった: {len(df) - ok - none_n}\n")
        f.write(f"- 気になる点（直すもの）: {len(issues)}\n")
        f.write("- 指摘の内訳: " + " / ".join(f"{k} {int((kinds == k).sum())}" for k in ISSUE_KINDS) + "\n")
        f.write("  - 整形版で解決：隣の「<名前>_整形」で列名・数・空の列が直っている（元は仲良し君のために残す）\n")
        f.write("  - 取得先のデータの形：日付の書き方・全角半角・5桁コードなど、配布元の書き方そのもの（変えずに残す）\n")
        f.write("  - 異常ではない：その日の該当が1件・該当なし\n\n")
        f.write("## グループごと\n\n| グループ | シート数 | 取得できた | 直すもの | 整形版で解決 | 取得先のデータの形 |\n|---|---|---|---|---|---|\n")
        for g, sub in df.groupby("グループ", sort=True):
            sk = kinds.loc[sub.index]
            f.write(f"| {g} | {len(sub)} | {(sub['確認済み'] == 'はい').sum()} | {int((sk == '直すもの').sum())} | "
                    f"{int((sk == '整形版で解決').sum())} | {int((sk == '取得先のデータの形').sum())} |\n")
        f.write("\n## 直すもの\n\n")
        for _, r in issues.iterrows():
            f.write(f"- **{r['取得内容']}**（{r['モード']}）: {r['概要']}\n")
        for k in ISSUE_KINDS[1:3]:
            f.write(f"\n## {k}\n\n")
            for _, r in df[kinds == k].iterrows():
                f.write(f"- **{r['取得内容']}**（{r['モード']}）: {r['概要']}\n")
    print(f"{csv}\n{md}\n{len(df)} 行 / 取得できた {ok} / 該当なし {none_n} / "
          f"取れなかった {len(df) - ok - none_n} / 直すもの {len(issues)}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="全抽出先を取得して中身まで確認する")
    ap.add_argument("--group", help="グループ名。all で全部")
    ap.add_argument("--report", action="store_true", help="記録から台帳を作る")
    ap.add_argument("--recheck", action="store_true",
                    help="保存した表を読み直して検査だけやり直す（取得しない）")
    ap.add_argument("--list", action="store_true", help="グループの一覧")
    a = ap.parse_args(argv)

    if a.list:
        for k, g in GROUPS.items():
            print(f"{k:16s} {g['desc']}")
        print("\n--group extra で走るもの（all には入らない）:")
        for k, g in EXTRA_GROUPS.items():
            print(f"  {k:16s} {g['desc']}")
        print("\n既定で走らせないもの（重い）:")
        for k, why in HEAVY.items():
            print(f"  {k:16s} {why}")
        print("鍵が要るもの:")
        for k, why in NEEDS_KEY.items():
            print(f"  {k:16s} {why}")
        return 0
    if a.recheck:
        return recheck()
    if a.report:
        return report()
    if not a.group:
        ap.print_help()
        return 2
    if a.group == "all":
        keys = list(GROUPS)
    elif a.group == "extra":
        keys = list(EXTRA_GROUPS)
    else:
        keys = [k.strip() for k in a.group.split(",")]
    for k in keys:
        if k not in GROUPS and k not in EXTRA_GROUPS:
            print(f"知らないグループ: {k}")
            return 2
        print(f"=== {k} ({(GROUPS.get(k) or EXTRA_GROUPS[k])['desc']}) ===", flush=True)
        recs = audit_group(k)
        append(recs)
        okc = sum(1 for r in recs if r.get("確認済み") == "はい")
        print(f"    {len(recs)} シート / 取得できた {okc} / {recs[0].get('秒', '?')}秒", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

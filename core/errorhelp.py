# -*- coding: utf-8 -*-
"""取れなかったファイルについて、何が取れなかったかと、代わりに使えるファイルを答える（通信しない）。

出すもの（1件ごと）
  ・ファイル名・サイト名・URL・理由
  ・そのファイルの列と、中身の例（前に取れたとき保存した表から。無ければ抽出先台帳の列名だけ）
  ・代わりのファイル（同じ種類のデータを別の所が出しているもの。FAMILIES で決めた範囲だけ）と、
    列が何％そろうか、値が何％同じか

「値の一致」は、両方のファイルが同じ日に取れている日の表どうしを、証券コードで突き合わせて数える。
手元にその組み合わせが無ければ「まだ比べられない」と出す（推測の数字は出さない）。
"""

import glob
import json
import os
import re
import threading
import unicodedata
from datetime import datetime, timedelta
from urllib.parse import unquote, urlsplit

import pandas as pd

from . import fetchresults, manifest, srcledger
from .freshness import canon
from .settings import MODES

MAX_ROWS = 6000                      # 比べるときに1つの表から読む行数
MAX_BYTES = 30 * 1024 * 1024         # これより大きい出力ファイルは開かない（画面を待たせないため）
MAX_ITEMS = 60                       # 1回に詳しく出す件数
MAX_ALTS = 3
_LOCK = threading.RLock()
_TABLES, _LEDGER = {}, {}

# ── 同じ種類のデータ（この中からだけ、代わりを探す）─────────────────────────
#   「モード:シート名」の正規表現。名前が似ているだけの別物を勧めないため、手で決めてある。
_PTS = "PTSは取引所ごとに値段が違います。同じ銘柄でも値は一致しないことがあります"
_DAY, _NIGHT = "(昼|昼X|Uマーケット昼)", "夜"
FAMILIES = [
    ("PTSの株価（昼）", _PTS, [
        f"jpts:(相場情報|FSA四本値|トップランキング|マーケットムーバー)_{_DAY}",
        "pts:(全銘柄|値上がり率TOP50|値下がり率TOP50|出来高TOP50)", "kabutan_night:PTS昼_.*",
        "jax:JAX_株式相場表", "odx:ODX日報_株券"]),
    ("PTSの株価（夜）", _PTS, [
        f"jpts:(相場情報|FSA四本値|トップランキング|マーケットムーバー)_{_NIGHT}",
        "kabutan_night:PTS夜_.*", "jax:JAX_株式相場表"]),
    ("東証の株価", "取る時刻が違うと、取引時間中は値がずれます", [
        "jpxquote:JPX株価_現在値", "jquote:JPXクオート", "tvscan:TradingView",
        "kabutan_night:(出来高|売買代金)ランキング"]),
    ("日足", "", ["jpxquote:JPX株価_日足", "ychart:Yahoo日足", "price_history:株価時系列"]),
    ("投資指標", "計算のもとになる決算期が違うと、値がずれます", [
        "jpxquote:JPX株価_投資指標", "jquote:JPXクオート", "tvscan:TradingView"]),
    ("基準値段と値幅", "", [
        "jpts:(Japannext銘柄マスター|銘柄ディレクトリ)_.*", "jax:JAX_(全銘柄|銘柄一覧API)_.*",
        "pricerange:銘柄別ストップ高安"]),
    ("空売り規制", "", ["jax:JAX_空売り規制トリガー抵触_.*", "jpts:空売り規制CB_.*",
                    "jpx:空売り規制_翌日適用"]),
    ("売買停止", "", ["jax:JAX_売買停止銘柄_.*", "jpts:歩み値_.*", "jpx:売買停止情報"]),
    ("信用残（銘柄ごと）", "取引所ごとの残高です。ほかの取引所の分は、列が同じでも値は別です", [
        "jax:JAX_銘柄別信用取引残高", "odx:ODX信用残高", "jpts:信用残高_全体",
        "jpx:銘柄別信用取引週末残高"]),
    ("信用残（日々公表）", "取引所ごとの残高です。ほかの取引所の分は、列が同じでも値は別です", [
        "jax:JAX_日々公表信用取引残高", "odx:ODX信用残_日々公表", "jpts:信用残高_日次"]),
    ("信用残（合計）", "取引所ごとの残高です。ほかの取引所の分は、列が同じでも値は別です", [
        "jax:JAX_信用取引現在高", "odx:ODX信用現在高", "jpts:信用残高_合計", "jpx:信用取引現在高"]),
    ("信用の規制", "", ["odx:ODX信用規制", "jpts:信用規制_.*", "taisyaku:制限措置等一覧",
                    "jax:JAX_PTS信用(取引禁止|残高日々公表)銘柄"]),
    ("貸借銘柄", "", ["taisyaku:貸借取引対象銘柄一覧", "odx:ODX信用銘柄一覧", "jpts:信用情報_選定.*"]),
    ("品貸料（逆日歩）", "", ["taisyaku:品貸料率一覧", "odx:ODX品貸料率", "jpx:品貸料"]),
    ("機関の空売り残高", "どちらも、もとは同じ報告です。増加・返済などの区分は、代わりのファイルにはありません", [
        "karauri:空売り_.*", "jpx:空売り残高"]),
    ("適時開示", "JPX詳細は、指定した銘柄の分だけです", ["tdnet:TDnet", "jpxdetail:JPX詳細_適時開示"]),
    ("銘柄の一覧", "", ["jpxdetail:.*基本情報", "jlist:JPX上場銘柄一覧", "jquote:JPXクオート",
                    "odx:ODX取扱銘柄一覧"]),
    ("売買単位の変更", "", ["odx:ODX売買単位変更", "jpts:売買単位調整_.*"]),
]

# 台帳に列が載っていない表の列（コードで決まっているもの）
_FIXED = {
    ("ychart", "Yahoo日足"): ["証券コード", "日付", "始値", "高値", "安値", "終値", "出来高", "調整後終値"],
    ("price_history", "株価時系列"): ["証券コード", "日付", "始値", "高値", "安値", "終値", "出来高", "調整後終値"],
}


def _fixed():
    from .jpxdetail import _SHEET_COLUMNS
    from .jpxquote import _HIST_COLUMNS, _INDEX_FIELDS, _QUOTE_FIELDS
    return {**_FIXED, **{("jpxdetail", s): cols for s, cols in _SHEET_COLUMNS.items()},
            ("jpxquote", "JPX株価_現在値"): ["証券コード"] + [n for n, _f in _QUOTE_FIELDS],
            ("jpxquote", "JPX株価_日足"): ["証券コード", *_HIST_COLUMNS],
            ("jpxquote", "JPX株価_投資指標"): ["証券コード"] + [n for n, _f in _INDEX_FIELDS]}


# 丸ごと取れなかったモードは、中心になる表が取れなかったものとして扱う
_MAIN = {"pts": "全銘柄", "tvscan": "TradingView", "tdnet": "TDnet", "jpxnews": "JPXお知らせ",
         "jpxquote": "JPX株価_現在値", "jpxdetail": "JPX詳細_基本情報", "karauri": "空売り_新規"}

# ── 列名のそろえ方（同じ意味の列を1つの名前に）──────────────────────────────
_SAME = {
    "証券コード": "コード 銘柄コード symbol seccode code listed_code",
    "銘柄名": "会社名 name securityname fullname stockshortname 銘柄名称 銘柄",
    "銘柄名(英)": "name_en 銘柄名_英語 英文名 銘柄名英語",
    "日付": "開示日 date 申込日 貸借申込日 約定日 対象日 計算年月日",
    "始値": "open", "高値": "high", "安値": "low",
    "終値": "close 現在値 直近値 株価 pts株価 price 最終値",
    "出来高": "volume trading_volume 売買高 売買数量 accumulatedvolume 総売買数量",
    "売買代金": "value trading_value accumulatedvalue 総売買代金 dv_売買代金推定",
    "前日比": "change", "前日比(%)": "%change 前日比率",
    "売買単位": "lot_size lotsize trading_unit roundlotsize",
    "基準値段": "base_px baseprice", "値幅上限": "max_px upperpricelimit maxpricelimit ストップ高",
    "値幅下限": "min_px lowerpricelimit minpricelimit ストップ安",
    "ISINコード": "isin", "理由": "reason 理由_理由 備考 note",
    "時刻": "trigger_time actiontime 日時",
    "停止開始": "start_dt starttime 売買停止時間_開始時刻", "停止終了": "resume_dt stoptime 売買停止時間_終了時刻",
    "業種": "33業種 産業部門 sector 業種分類", "市場区分": "市場 取引所区分 section",
    "残高割合": "空売り残高割合(%)", "残高数量": "空売り残高数量", "空売り機関等": "空売り者",
    "最高料率": "最高料率(円)", "品貸料率": "当日品貸料率 品貸料率(円)",
    "貸株超過株数": "", "表題": "見出し ヘッドライン", "url": "pdf_url リンク",
    "上場比": "発行済比 合計_発行済比 合計_上場比", "決算期": "",
}


def _key(col):
    s = unicodedata.normalize("NFKC", str(col or ""))
    s = re.sub(r"\((円|株|口|株・口|jpy|百万円|千株|注\d+)\)", "", s, flags=re.I)
    s = re.sub(r"_(tradedate|code|issuename|exchange|numberofover-lentissues|maximumpremiumcharge|premiumcharge)$",
               "", re.sub(r"\s+", "", s), flags=re.I)
    s = re.sub(r"^(.+)_\1$", r"\1", s)                   # 「コード_コード」（2段の見出し）
    return s.lower()


_ALIAS = {_key(n): head for head, names in _SAME.items() for n in [head] + names.split()}
_KEYS = {"証券コード", "銘柄名", "銘柄名(英)", "日付"}     # これだけ合っても、代わりにはならない
_UNNAMED = re.compile(r"^(nan([._]\d+)?|\d{1,3}|列\d+(_\d+)?|col_\d+|unnamed:.*|エラー|message|メッセージ|結果|)$", re.I)


def concept(col):
    k = _key(col)
    return "" if _UNNAMED.match(k) else _ALIAS.get(k, k)


def pair_columns(cols, others):
    """[(元の列, 代わりの列 または "")]。名前の無い列は入れない。"""
    pool = {}
    for c in others:
        pool.setdefault(concept(c), c)
    out, used = [], set()
    for c in cols:
        k = concept(c)
        if not k:
            continue
        hit = pool.get(k, "") if k not in used else ""
        used.add(k)
        out.append((str(c), str(hit)))
    return out


# ── 抽出先台帳（列名・URL・サイト名・ファイル名）─────────────────────────────
def _ledger():
    """{(モード, シート名): 台帳の1行}。新しい台帳を優先し、無い分を追加確認の台帳で補う。"""
    paths = sorted(glob.glob(os.path.join(srcledger.DOCS, "抽出先台帳_*.csv")), reverse=True)
    stamp = tuple((p, os.path.getmtime(p)) for p in paths)
    with _LOCK:
        if _LEDGER.get("stamp") != stamp:
            rows = {}
            for p in paths:
                for r in srcledger._read(p):
                    if (r.get("確認済み") or "") == "はい":
                        rows.setdefault((r.get("モード") or "", canon(r.get("取得内容"))), r)
            _LEDGER.update(stamp=stamp, rows=rows)
        return _LEDGER["rows"]


def _named(cols):
    return sum(1 for c in cols if concept(c))


def _ledger_cols(mode, sheet):
    best = []
    for name in (sheet, sheet + "_整形"):
        text = (_ledger().get((mode, name)) or {}).get("ヘッダー項目すべて") or ""
        cols = [c.strip() for c in text.split(" / ") if c.strip()]
        if _named(cols) > _named(best):
            best = cols
    return best


def _url(text):
    m = re.match(r"https?://\S+", str(text or ""))
    return m.group(0) if m else ""


def _path_key(url):
    """日付や番号の違いを無視して URL を比べるための鍵。"""
    try:
        return re.sub(r"\d+|\{\w+\}", "#", unquote(urlsplit(url).path)).rstrip("/").lower()
    except ValueError:
        return ""


def _filled(url):
    """台帳の URL は、日付の所が {ymd} のような印のことがある。画面では言葉にする。"""
    return re.sub(r"\{\w+\}", "（日付）", url)


def _dated(url):
    return bool(re.search(r"20\d{2}-?\d{2}(-?\d{2})?", url))


def _file_name(url, row):
    last = unquote(urlsplit(url).path.rsplit("/", 1)[-1]) if url else ""
    last = _filled(last)
    if re.search(r"\.\w{2,5}$", last):
        return last
    name = (row or {}).get("正規のファイル名") or ""
    if re.fullmatch(r"[^\\?*(){}|]+\.\w{2,5}", name):
        return name
    return "ファイルではなくページ（またはデータの窓口）"


def _site(mode, sheet, url):
    row = _ledger().get((mode, sheet)) or {}
    if row.get("サイト名") and "特定できなかった" not in row["サイト名"]:
        return row["サイト名"]
    try:
        host = urlsplit(url).hostname or ""
    except ValueError:
        host = ""
    label = MODES.get(mode, {}).get("label", mode)
    return f"{label}（{host}）" if host else label


# ── 取得が終わるたびに、取れなかった表を取得記録に残す ──────────────────────────
def _problem(df):
    """表の代わりに理由だけが入っているとき、その文。"""
    cols = [str(c) for c in getattr(df, "columns", [])]
    if "エラー" in cols and len(df):
        return str(df["エラー"].iloc[0])
    if len(cols) == 1 and cols[0] in ("Message", "メッセージ", "結果") and len(df):
        text = str(df.iloc[0, 0])
        if re.search(r"取得できません|取得失敗|失敗しました", text):
            return text
    return ""


def _no_rows(df):
    cols = [str(c) for c in getattr(df, "columns", [])]
    return len(df) == 0 or (len(cols) == 1 and cols[0] in ("エラー", "Message", "メッセージ", "結果"))


def capture(job, payload, crashed=""):
    """表・控えたURL・途中で止まった理由から、まだ記録に無い失敗を足す。"""
    rec = manifest.active()
    if rec is None:
        return
    mode, payload = job.mode, payload or {}
    done = {canon(r.get("sheet")) for r in rec.get("results") or [] if r.get("mode") == mode}
    urls = [(e["url"], e["reason"]) for e in job.error_urls]
    known = {s: _path_key(_url(r.get("URL"))) for (m, s), r in _ledger().items() if m == mode}

    def url_of(sheet):
        hit = [u for u, _w in urls if known.get(sheet) and _path_key(u) == known[sheet]]
        return hit[-1] if hit else (urls[-1][0] if len(urls) == 1 else "")

    if crashed:
        sheet = _MAIN.get(mode) or MODES.get(mode, {}).get("label", mode)
        if canon(sheet) not in done:
            manifest.failed(sheet, reason=crashed, url=url_of(sheet) or (urls[-1][0] if urls else ""),
                            source=mode)
        return
    for name, df in payload.items():
        why, sheet = _problem(df), canon(name)
        if why and sheet not in done:
            done.add(sheet)
            named = sheet if sheet != "エラー" else _MAIN.get(mode, sheet)
            manifest.failed(named, reason=why, url=url_of(named), source=mode)
    good = {canon(n) for n, df in payload.items() if not _no_rows(df)}
    for url, why in urls:                               # 表に何も出ずに抜けたもの
        for sheet, path in known.items():
            if path and path == _path_key(url) and not sheet.endswith("_整形") \
                    and sheet not in done and sheet not in good:
                done.add(sheet)
                manifest.failed(sheet, reason=why, url=url, source=mode)


# ── 前に取れた表 ───────────────────────────────────────────────────────────
def _load_records(days):
    since = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    recs = []
    for p in glob.glob(os.path.join(fetchresults._manifest_dir(), "*.json")):
        r = fetchresults._read(p)
        if isinstance(r, dict) and (r.get("started_at") or "") >= since:
            recs.append(r)
    return sorted(recs, key=lambda r: r.get("started_at") or "", reverse=True)


def _read_table(path, mode, sheet):
    """保存したファイルから、そのシートの表を読む。無ければ None。"""
    try:
        st = os.stat(path)
    except OSError:
        return None
    k = (path, st.st_mtime_ns, sheet)
    with _LOCK:
        if k in _TABLES:
            return _TABLES[k]
    df = None
    if path.lower().endswith(".xlsx") and st.st_size <= MAX_BYTES:
        try:
            with pd.ExcelFile(path) as book:
                names = [n for n in book.sheet_names if canon(n) == sheet]
                tidy = [n for n in book.sheet_names if canon(n) == sheet + "_整形"]
                got = [pd.read_excel(book, sheet_name=n, nrows=MAX_ROWS, dtype=str) for n in names[:1] + tidy[:1]]
            if got:
                df = max(got, key=lambda d: _named(d.columns))
        except Exception:
            df = None
    if df is not None and (_no_rows(df) or "エラー" in [str(c) for c in df.columns]):
        df = None
    with _LOCK:
        if len(_TABLES) > 200:
            _TABLES.clear()
        _TABLES[k] = df
    return df


class _Saved:
    """取得記録から、モードごとに日付つきの出力ファイルを引く。"""

    def __init__(self, recs):
        self.files = {}
        for r in recs:
            for f in r.get("files") or []:
                if f.get("kind") != "export":
                    continue
                path = f.get("path") or ""
                if not os.path.isabs(path):
                    path = os.path.join(r.get("out_dir") or "", path)
                self.files.setdefault(f.get("mode") or r.get("mode"), []).append(
                    ((f.get("saved_at") or r.get("started_at") or "")[:10], path))

    def tables(self, mode, sheet, limit=5):
        """新しい日から [(日付, 表)]。1日に何度も取っていれば、その日のいちばん新しいもの。"""
        out, tried = [], 0
        for day, path in self.files.get(mode, []):
            if tried >= limit * 2 or len(out) >= limit:
                break
            if any(d == day for d, _t in out):
                continue
            tried += 1
            df = _read_table(path, mode, sheet)
            if df is not None:
                out.append((day, df))
        return out


def _columns(mode, sheet, tables):
    """その表の列。前に取れた表があればそれ、無ければ台帳、それも無ければコードにある定義。"""
    cols = [str(c) for c in tables[0][1].columns] if tables else []
    led = _ledger_cols(mode, sheet)
    if _named(cols) >= _named(led) and cols:
        return cols
    if led:
        return led
    from . import fields
    return list(_fixed().get((mode, sheet)) or fields.catalog().get(mode, {}).get(sheet) or [])


def _samples(df, col, n=3):
    if df is None or col not in df.columns:
        return ""
    vals = [str(v) for v in df[col].dropna().head(200) if str(v).strip() not in ("", "nan")]
    return "、".join(v[:40] for v in list(dict.fromkeys(vals))[:n])


# ── 値の突き合わせ ─────────────────────────────────────────────────────────
def _code(v):
    s = re.sub(r"\.(T|0)$", "", unicodedata.normalize("NFKC", str(v or "")).strip().upper())
    return s[:4] if re.fullmatch(r"\d[0-9A-Z]{3}0?", s) else ""


def _norm(v):
    s = unicodedata.normalize("NFKC", str(v if v is not None else "")).strip()
    if s.lower() in ("", "nan", "none", "-", "--"):
        return None
    try:
        return round(float(s.replace(",", "").rstrip("%")), 4)
    except ValueError:
        return re.sub(r"\s+", "", s)


def _by_code(df):
    col = next((c for c in df.columns if concept(c) == "証券コード"), None)
    if col is None:
        return None
    out = {}
    for i, v in enumerate(df[col].tolist()):
        c = _code(v)
        if c:
            out.setdefault(c, i)
    return out


def compare_values(mine, other, pairs):
    """証券コードで突き合わせ、列ごとに同じ値だった割合を返す。比べられなければ None。"""
    a, b = _by_code(mine), _by_code(other)
    both = sorted(set(a or ()) & set(b or ()))
    if not both:
        return None
    per, same, total = {}, 0, 0
    for c, o in pairs:
        if not o or concept(c) in _KEYS or c not in mine.columns or o not in other.columns:
            continue
        x, y = mine[c].tolist(), other[o].tolist()
        got = [(_norm(x[a[k]]), _norm(y[b[k]])) for k in both]
        got = [(p, q) for p, q in got if p is not None and q is not None]
        if got:
            hit = sum(1 for p, q in got if p == q)
            per[c] = round(hit / len(got) * 100)
            same, total = same + hit, total + len(got)
    return {"codes": len(both), "percent": round(same / total * 100), "columns": per} if total else None


def _candidates(mode, sheet, saved):
    tag, out = f"{mode}:{sheet}", {}
    names = {k for k in _ledger() if not k[1].endswith("_整形")} | set(_fixed())
    for title, note, pats in FAMILIES:
        if not any(re.fullmatch(p, tag) for p in pats):
            continue
        for m, s in names:
            if (m, s) != (mode, sheet) and m in MODES and any(re.fullmatch(p, f"{m}:{s}") for p in pats):
                out.setdefault((m, s), (title, note))
    return out


def alternatives(mode, sheet, cols, tables, saved):
    """代わりのファイルを、列がそろう順に。"""
    site, rows = _site(mode, sheet, ""), []
    for (m, s), (title, note) in _candidates(mode, sheet, saved).items():
        other = saved.tables(m, s)
        pairs = pair_columns(cols, _columns(m, s, other))
        hit = [c for c, o in pairs if o]
        if not [c for c in hit if concept(c) not in _KEYS]:
            continue
        led = _ledger().get((m, s)) or {}
        url, values = _url(led.get("URL")), None
        for day, df in tables:                          # 同じ日に両方取れている、新しい日で比べる
            mate = next((o for d, o in other if d == day), None)
            values = compare_values(df, mate, pair_columns(df.columns, mate.columns)) if mate is not None else None
            if values:
                values["day"] = day
                break
        rows.append({
            "mode": m, "mode_label": MODES[m]["label"], "sheet": s, "site": _site(m, s, url),
            "url": _filled(url), "file": _file_name(url, led), "family": title, "note": note,
            "same_site": _site(m, s, url) == site, "old_date": _dated(url),
            "matched": len(hit), "total": len(pairs), "percent": round(len(hit) / len(pairs) * 100),
            "missing": [c for c, o in pairs if not o],
            "columns": [{"name": c, "alt": o, "alt_example": _samples(other[0][1] if other else None, o),
                         "same": (values or {}).get("columns", {}).get(c)} for c, o in pairs],
            "values": values,
        })
    # 別のサイトのものを先に。サイトごと止まっているときは、同じサイトの代わりも取れないため
    rows.sort(key=lambda r: (-r["percent"], r["same_site"], r["mode"], r["sheet"]))
    others = [r for r in rows if not r["same_site"]][:MAX_ALTS]
    return (others + [r for r in rows if r["same_site"]])[:MAX_ALTS]


# ── 画面用 ───────────────────────────────────────────────────────────────
def _is_code(sheet):
    return bool(re.fullmatch(r"\d[0-9A-Z]{3}", sheet))


def load(days=14, job_id=""):
    """いま取れていないもの（job_id を渡すと、その取得で失敗したもの）を、代わりのファイルつきで返す。"""
    recs = _load_records(max(days, 1))
    history = recs if days >= 30 else _load_records(30)  # 前に取れた表は、30日前まで探す
    picked, seen = [], set()
    for r in [x for x in recs if x.get("job_id") == job_id] if job_id else recs:
        bad, good = [], set()
        for f in r.get("files") or []:
            if f.get("kind") != "export":
                good.add((f.get("mode") or r.get("mode"), canon(f.get("sheet"))))
                continue
            for name in str(f.get("sheet") or "").split(","):
                good.add((f.get("mode") or r.get("mode"), canon(name)))
        for x in r.get("results") or []:
            key = (x.get("mode") or r.get("mode"), canon(x.get("sheet")))
            good.discard(key)
            if x.get("outcome") == manifest.OUTCOME_FAILED:
                bad.append((key, x))
        for key, x in bad:
            if key not in seen:
                picked.append((key, x, r))
        seen |= good | {k for k, _x in bad}
    ready = not job_id or any(r.get("job_id") == job_id for r in recs)
    groups = {}
    for (mode, sheet), x, r in picked:                   # 銘柄ごとの失敗は、1つにまとめる
        code = sheet if _is_code(sheet) else ""
        name = _MAIN.get(mode, sheet) if code else sheet
        g = groups.setdefault((mode, name), {"x": x, "r": r, "codes": []})
        if code:
            g["codes"].append(code)
    saved, items = _Saved(history), []
    for (mode, sheet), g in list(groups.items())[:MAX_ITEMS]:
        x, led = g["x"], _ledger().get((mode, sheet)) or {}
        url = _url(x.get("url")) or _url(led.get("URL"))
        tables = saved.tables(mode, sheet)
        cols = _columns(mode, sheet, tables)
        last = tables[0] if tables else ("", None)
        items.append({
            "mode": mode, "mode_label": MODES.get(mode, {}).get("label", mode), "sheet": sheet,
            "file": _file_name(url, led), "site": _site(mode, sheet, url),
            "url": _filled(url), "old_date": not _url(x.get("url")) and _dated(url),
            "reason": x.get("reason") or "", "at": x.get("at") or g["r"].get("started_at") or "",
            "codes": g["codes"][:20], "codes_n": len(g["codes"]),
            "columns": [{"name": c, "example": _samples(last[1], c)} for c in cols if concept(c)],
            "columns_from": f"{last[0]} に取れた中身" if last[1] is not None and list(last[1].columns) == cols
                            else ("抽出先台帳の列名（中身は、手元に保存が無い）" if cols else ""),
            "alternatives": alternatives(mode, sheet, cols, tables, saved) if cols else [],
        })
    return {"ok": True, "items": items, "total": len(groups), "days": days, "ready": ready}

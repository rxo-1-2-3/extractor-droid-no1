# -*- coding: utf-8 -*-
"""
Playwright を使う取得系（Yahoo!ファイナンス）。

理念1：1リクエストごとに必ず待機し、アクセス制限を検知したら即座に止める。
       最新分を持っている銘柄は、アクセスする前にスキップする。
理念3：1ページ取得するたびにDBへコミットする。
理念4：DBが持っている日付より新しいものだけを取りに行く。

ページの読み込みは core/browser.py（待ち方・作り直し・通信の横取り）、
表の読み取りは core/extract.py（表→JSON→DOM の自動切替と検証）が担当する。
"""

import re
import time
from datetime import date, timedelta

from . import store
from .extract import ExtractError
from .settings import YF
from .utils import bare_code, expected_margin_date, expected_price_date, jitter, to_num


def _over_budget(job, ticker, t0):
    """1銘柄がこの秒数を超えたら巡回を打ち切る（1銘柄で固まって全体が止まるのを防ぐ）。"""
    budget = float(job.opts.get("ticker_budget_sec", 180) or 0)
    if budget and (time.time() - t0) > budget:
        job.log("warn", f"{ticker} — {int(budget)}秒を超えたので、この銘柄の巡回を打ち切って次へ進みます")
        return True
    return False

INDICATOR_LABELS = {
    "PER": "PER", "PBR": "PBR", "配当利回り": "配当利回り", "信用倍率": "信用倍率",
    "時価総額": "時価総額", "ROE": "ROE", "自己資本比率": "自己資本比率",
    "発行済株式数": "発行済株式数", "単元株数": "単元株数",
    "年初来高値": "年初来高値", "年初来安値": "年初来安値",
}


def _fresh_skip(job):
    return bool(job.opts.get("incremental")) and bool(job.opts.get("freshness_skip", True))


def _holidays(job):
    return job.opts.get("holidays")


def _extract(sess, job, kind, html):
    rows, how = job.chain.run(kind, html, sess.page, sess.collect_json())
    return rows


# ── Yahooの新API（BFF/JSON）直接取得 ───────────────────────────────────────
# 2026-10〜のYahoo!ファイナンスはSPA化し、時系列はHTMLの表ではなく bff-quote-stocks の
# JSON API から配信される（DevTools/HAR＋フロントJSソースで確認）。画面(DOM)を読むより
# このJSONを直接取るのが最も確実（理念：確度の高い手法を先に）。
#   株価:  GET /bff-quote-stocks/v1/ajax/history/price?code=&fromDate=&toDate=&timeFrameId=d&page=N
#   信用残: GET /bff-quote-stocks/v1/ajax/history/margin?code=&page=N
# いずれも認証ヘッダ x-jwt-token が必須（ページが自分で投げる通信から横取りして使う）。
# 応答: {isSuccess, response:{history:{histories:[{date, values:[{value,isMask}...]} | {splitText}]},
#        pager:{...}}}  values順＝始値/高値/安値/終値/出来高/調整後終値(/PER/PBR)。
BFF_PRICE = "https://finance.yahoo.co.jp/bff-quote-stocks/v1/ajax/history/price"
BFF_MARGIN = "https://finance.yahoo.co.jp/bff-quote-stocks/v1/ajax/history/margin"
# values配列の並び（フロントのテーブル見出し順）
PRICE_COLS = ("open", "high", "low", "close", "volume", "adj_close")   # 以降 PER,PBR は無視
MARGIN_COLS = ("sell", "buy", "sell_wow", "buy_wow", "ratio")


def _ymd(iso):
    return iso.replace("-", "") if iso else ""


def _jst_today_ymd():
    from datetime import datetime, timezone, timedelta
    return datetime.now(timezone(timedelta(hours=9))).strftime("%Y%m%d")


def _val(cell):
    """values配列の1要素 {value, isMask} から数値を取る。マスク(VIP限定)は None。"""
    from .extract import _num
    if not isinstance(cell, dict) or cell.get("isMask"):
        return None
    return _num(cell.get("value"))


def _parse_history(data, cols):
    """新API応答 {response:{history|...:{histories|marginHistories:[...]}}} を行に整形。
    各行 {date, values:[...]} を、cols の並びで項目に割り当てる。分割行(splitText)は除く。"""
    from .extract import _json_date
    resp = (data or {}).get("response") or {}
    block = resp.get("history") or resp or {}
    items = (block.get("histories") or resp.get("marginHistories")
             or block.get("marginHistories") or [])
    rows = []
    for it in items:
        if not isinstance(it, dict) or it.get("splitText") or it.get("isSplit"):
            continue
        d = _json_date(it.get("date"))
        vals = it.get("values")
        if not d or not isinstance(vals, list):
            continue
        r = {"date": d}
        for i, field in enumerate(cols):
            r[field] = _val(vals[i]) if i < len(vals) else None
        rows.append(r)
    return rows


def _bff_get(sess, base, ticker, token, **params):
    """新APIを x-jwt-token 付きでGETしJSON(dict)を返す。失敗で None。"""
    from urllib.parse import urlencode
    q = {"code": ticker, **{k: v for k, v in params.items() if v not in (None, "")}}
    url = f"{base}?{urlencode(q)}"
    try:
        resp = sess.page.request.get(url, headers={
            "Accept": "application/json",
            "x-jwt-token": token or "",
            "Referer": f"{YF}/{ticker}/history",
        }, timeout=20000)
        if not resp.ok:
            return None
        return resp.json()
    except Exception:
        return None


def _bff_diag(sess, substr):
    """新APIが取れなかった理由を短く表す（token有無・応答横取り有無）。"""
    tok = "token=取得" if sess.api_token() else "token=未取得"
    seen = "応答=横取りあり" if sess.find_json(substr) is not None else "応答=横取りなし"
    return f"{tok} / {seen}"


def _seed_intercepted(sess, substr, cols, need_close):
    """SPA自身が投げた応答（横取り済み or 待受）を種として行に整形。"""
    data = sess.find_json(substr) or sess.wait_json(substr)
    out, seen = [], set()
    if data is not None:
        for r in _parse_history(data, cols):
            if r["date"] in seen:
                continue
            if need_close and r.get("close") is None:
                continue
            seen.add(r["date"]); out.append(r)
    return out, seen


def _bff_price_rows(sess, ticker, max_pages=1, to_date=None, from_date=None):
    """新API(JSON)から株価時系列を取り行リストで返す。取れなければ None（HTML/DOMへ退避）。
    SPAが投げた応答を種にしつつ、x-jwt-token で各ページを直接取得する。"""
    out, seen = _seed_intercepted(sess, "/ajax/history/price", PRICE_COLS, True)
    token = sess.api_token()
    if token:
        for pno in range(1, max_pages + 1):
            data = _bff_get(sess, BFF_PRICE, ticker, token, timeFrameId="d", page=pno,
                            fromDate=_ymd(from_date), toDate=_ymd(to_date))
            got = _parse_history(data, PRICE_COLS) if data else []
            new = [r for r in got if r["date"] not in seen and r.get("close") is not None]
            for r in new:
                seen.add(r["date"]); out.append(r)
            if not new:
                break
    return out or None


def _bff_margin_rows(sess, ticker, max_pages=1):
    """新API(JSON)から信用残時系列を取り行リストで返す。取れなければ None。"""
    out, seen = _seed_intercepted(sess, "/ajax/history/margin", MARGIN_COLS, False)
    token = sess.api_token()
    if token:
        for pno in range(1, max_pages + 1):
            data = _bff_get(sess, BFF_MARGIN, ticker, token, page=pno)
            got = _parse_history(data, MARGIN_COLS) if data else []
            new = [r for r in got if r["date"] not in seen]
            for r in new:
                seen.add(r["date"]); out.append(r)
            if not new:
                break
    return out or None


def _in_range(iso_d, start, end):
    d = date.fromisoformat(iso_d)
    if end and d > end:
        return "newer"
    if start and d < start:
        return "older"
    return "in"


# ── モード: daily ─────────────────────────────────────────────────────────
def scrape_daily(sess, ticker, job):
    code = bare_code(ticker)
    expect = expected_price_date(holidays=_holidays(job))
    if _fresh_skip(job) and store.has_indicator_on(code, expect):
        job.skipped += 1
        job.log("info", f"{ticker} — {expect} 分は取得済み。アクセスせずスキップ")
        return []

    rec = {"証券コード": code}
    sess.goto(f"{YF}/{ticker}", "top")
    page = sess.page
    try:
        rec["銘柄名"] = page.locator("h1").first.inner_text().strip()
    except Exception:
        rec["銘柄名"] = None
    attrs = (store.stock_attrs([code]) or {}).get(code) or {}
    if not rec["銘柄名"]:
        rec["銘柄名"] = attrs.get("銘柄名")          # 銘柄マスターから補完
    for k in ("市場区分", "33業種", "17業種", "規模区分"):
        if attrs.get(k):
            rec[k] = attrs[k]

    try:
        items = page.locator("li, dl, tr").all_inner_texts()
    except Exception:
        items = []
    for key, label in INDICATOR_LABELS.items():
        val = None
        for txt in items:
            t = txt.replace("\n", " ").strip()
            if t.startswith(label):
                m = re.search(r"([-+]?[\d,]+(?:\.\d+)?)\s*(兆|億|万)?\s*(倍|%|円|株)?",
                              t[len(label):])
                if m:
                    val = to_num((m.group(1) or "") + (m.group(2) or ""))
                    break
        rec[key] = val

    jitter(job.opts, job.stop_flag)
    # 新URL形式（2026-10）：?styl=stock。旧 /history でもSPAは開くが正規形で開く
    html = sess.goto(f"{YF}/{ticker}/history?styl=stock", "price")
    rows = _bff_price_rows(sess, ticker, max_pages=1)    # 最有力：新API(JSON)を先に試す
    if not rows:
        job.log("info", f"{ticker} — 新API不発（{_bff_diag(sess, '/ajax/history/price')}）。HTML/DOMを試します")
        try:
            rows = _extract(sess, job, "price", html)    # フォールバック：HTML表→JSON→DOM
        except ExtractError as e:
            job.log("warn", f"{ticker} — 株価を読めませんでした（API/表とも不可：{e}）。指標のみ保存します")
            rows = []
    if rows:
        r = max(rows, key=lambda x: x["date"])
        rec.update({"日付": r["date"], "始値": r.get("open"), "高値": r.get("high"),
                    "安値": r.get("low"), "終値": r.get("close"),
                    "出来高": r.get("volume"), "調整後終値": r.get("adj_close")})
        store.upsert_prices(code, [r])

    if rec.get("日付"):
        store.upsert_indicator(code, rec["日付"], rec.get("銘柄名"), rec)
    return [rec]


# ── モード: price_history ────────────────────────────────────────────────
def scrape_price_history(sess, ticker, job):
    code = bare_code(ticker)
    full = bool(job.opts.get("full_history"))        # 全期間：差分・期間を無視して全ページ取得
    start = None if full else job.opts.get("_start_date")
    end = job.opts.get("_end_date")
    since = None if full else (store.last_date("prices", code) if job.opts.get("incremental") else None)
    if _fresh_skip(job) and since and not end and not full:
        expect = expected_price_date(holidays=_holidays(job))
        if since >= expect:
            job.skipped += 1
            job.log("info", f"{ticker} — {since} まで取得済み（最新は {expect}）。アクセスせずスキップ")
            return []

    max_pages = int(job.opts.get("max_pages") or (400 if full else 60))
    out = []
    t0 = time.time()

    # 最有力：新API(JSON)。必要日数からページ数を見積もる（約20件/ページ）。
    from datetime import date as _date
    lo = max([d for d in (start, _date.fromisoformat(since) if since else None) if d], default=None)
    if lo:
        need = (end or _date.today()) - lo
        api_pages = min(max_pages, max(2, (need.days // 20) + 2))
    else:
        api_pages = max_pages
    # 新URL形式（2026-10）：?styl=stock&from=&to=&timeFrame=d。Cookie確立＋token横取り用
    _hist = f"{YF}/{ticker}/history?styl=stock&timeFrame=d"
    if lo:
        _hist += f"&from={_ymd(lo.isoformat())}"
    if end:
        _hist += f"&to={_ymd(end.isoformat())}"
    sess.goto(_hist, "price")
    api_rows = _bff_price_rows(sess, ticker, max_pages=api_pages,
                               to_date=end.isoformat() if end else None,
                               from_date=lo.isoformat() if lo else None)
    if api_rows:
        for r in sorted(api_rows, key=lambda x: x["date"], reverse=True):
            pos = _in_range(r["date"], start, end)
            if pos == "newer":
                continue
            if pos == "older" or (since and r["date"] <= since):
                break
            out.append(dict(r, code=code))
        store.upsert_prices(code, out)
        if since and not out:
            job.skipped += 1
            job.log("info", f"{ticker} — {since} まで取得済み。新しいデータはありません")
        return out

    # フォールバック：旧来のページ送り（HTML表→JSON→DOM）
    job.log("warn", f"{ticker} — 新APIで取れず（{_bff_diag(sess, '/ajax/history/price')}）、ページ解析にフォールバックします")
    for pno in range(1, max_pages + 1):
        if job.stop_flag.is_set() or _over_budget(job, ticker, t0):
            break
        html = sess.goto(f"{YF}/{ticker}/history?page={pno}", "price")
        try:
            page_rows = _extract(sess, job, "price", html)
        except ExtractError as e:
            if pno == 1:
                raise ExtractError(f"株価の表を読めません: {e}")
            break                                    # 最終ページを越えた
        rows, reached_old = [], False
        for r in sorted(page_rows, key=lambda x: x["date"], reverse=True):
            pos = _in_range(r["date"], start, end)
            if pos == "newer":
                continue
            if pos == "older" or (since and r["date"] <= since):
                reached_old = True
                break
            rows.append(dict(r, code=code))
        out.extend(rows)
        store.upsert_prices(code, rows)            # ページ単位で即コミット（理念3）
        if reached_old or not page_rows:
            break
        jitter(job.opts, job.stop_flag)

    if since and not out:
        job.skipped += 1
        job.log("info", f"{ticker} — {since} まで取得済み。新しいデータはありません")
    return out


# ── モード: margin_history ───────────────────────────────────────────────
def scrape_margin_history(sess, ticker, job):
    code = bare_code(ticker)
    full = bool(job.opts.get("full_history"))        # 全期間：差分・期間を無視して全ページ取得
    start = None if full else job.opts.get("_start_date")
    end = job.opts.get("_end_date")
    since = None if full else (store.last_date("margins", code) if job.opts.get("incremental") else None)
    if _fresh_skip(job) and since and not end and not full:
        expect = expected_margin_date()
        # 祝日で金曜が休みだと木曜付けになるため、2日の余裕を持たせる
        if date.fromisoformat(since) >= date.fromisoformat(expect) - timedelta(days=2):
            job.skipped += 1
            job.log("info", f"{ticker} — 信用残は {since} まで取得済み（最新は {expect} 付）。"
                            "アクセスせずスキップ")
            return []

    max_pages = int(job.opts.get("max_pages") or (400 if full else 60))
    out = []
    t0 = time.time()

    # 最有力：新API(JSON)。信用残ページを開いて token を横取りし、ページ送りで取得。
    sess.goto(f"{YF}/{ticker}/history?styl=margin", "margin")
    api_rows = _bff_margin_rows(sess, ticker, max_pages=max_pages)
    if api_rows:
        job.margin_empty_streak = 0
        for r in sorted(api_rows, key=lambda x: x["date"], reverse=True):
            pos = _in_range(r["date"], start, end)
            if pos == "newer":
                continue
            if pos == "older" or (since and r["date"] <= since):
                break
            out.append(dict(r, code=code))
        store.upsert_margins(code, out)
        if since and not out:
            job.skipped += 1
            job.log("info", f"{ticker} — 信用残は {since} まで取得済み。新しいデータはありません")
        return out

    # フォールバック：旧来のページ送り（HTML表→JSON→DOM）
    job.log("info", f"{ticker} — 信用残は新API不発（{_bff_diag(sess, '/ajax/history/margin')}）。HTML/DOMを試します")
    for pno in range(1, max_pages + 1):
        if job.stop_flag.is_set() or _over_budget(job, ticker, t0):
            break
        html = sess.goto(f"{YF}/{ticker}/history?styl=margin&page={pno}", "margin")
        try:
            page_rows = _extract(sess, job, "margin", html)
        except ExtractError as e:
            if pno == 1:
                job.margin_empty_streak = getattr(job, "margin_empty_streak", 0) + 1
                job.log("info", f"{ticker} — 信用残の表が見つかりません（信用銘柄でない可能性）")
                if job.margin_empty_streak == 10:
                    job.log("error", "信用残の表が10銘柄続けて読めません。"
                                     "サイトの構造が変わった可能性があります。ログを確認してください")
            break
        job.margin_empty_streak = 0
        rows, reached_old = [], False
        for r in sorted(page_rows, key=lambda x: x["date"], reverse=True):
            pos = _in_range(r["date"], start, end)
            if pos == "newer":
                continue
            if pos == "older" or (since and r["date"] <= since):
                reached_old = True
                break
            rows.append(dict(r, code=code))
        out.extend(rows)
        store.upsert_margins(code, rows)
        if reached_old or not page_rows:
            break
        jitter(job.opts, job.stop_flag)

    if since and not out:
        job.skipped += 1
        job.log("info", f"{ticker} — 信用残は {since} まで取得済み。新しいデータはありません")
    return out


SCRAPERS = {
    "daily": scrape_daily,
    "price_history": scrape_price_history,
    "margin_history": scrape_margin_history,
}


# ── 出力用の整形（DBの内部名 → 日本語列）──────────────────────────────────
PRICE_JP = {"code": "証券コード", "date": "日付", "open": "始値", "high": "高値",
            "low": "安値", "close": "終値", "volume": "出来高", "adj_close": "調整後終値"}
MARGIN_JP = {"code": "証券コード", "date": "日付", "sell": "信用売残", "buy": "信用買残",
             "sell_wow": "売残前週比", "buy_wow": "買残前週比", "ratio": "信用倍率"}


def to_jp(rows, mapping):
    return [{jp: r.get(en) for en, jp in mapping.items()} for r in rows]


def with_names(rows):
    """出力用に銘柄名を差し込む（証券コードの直後）。"""
    if not rows:
        return rows
    names = store.stock_names({r.get("証券コード") for r in rows if r.get("証券コード")})
    if not names:
        return rows
    out = []
    for r in rows:
        d = {"証券コード": r.get("証券コード"), "銘柄名": names.get(r.get("証券コード"))}
        d.update({k: v for k, v in r.items() if k != "証券コード"})
        out.append(d)
    return out

# -*- coding: utf-8 -*-
"""TradingView スクリーナー（tvscan モード）。

`scanner.tradingview.com/<市場>/scan` の公開スクリーナーAPIにPOSTし、
対象市場の全銘柄×任意指標を一括JSON取得する。レスポンスは
`{"data":[{"s":"TSE:7203","d":[列値...]}], "totalCount":N}` で、列は要求 columns と位置対応。

理念との整合：
  - 遅延・公開のスクリーナー値のみ（ログイン/リアルタイム配信は使わない）。
  - ホスト別1.5秒ゲート・429/403停止・受信上限・SSRF検証を通す（_scanで実装）。
  - 原本JSONは _save_raw で来歴保存。銘柄ごとの値は専用テーブル tv_screener に貯める（株価 prices には書かない）。
  - 日付は取った日ではなく相場の日（time_business_day）。土日に取っても金曜の値は金曜の日付になる。
  - 確認済みエンドポイント（添付ダンプで実リクエスト/レスポンスを確認）。列名は利用者が上書き可。

列を足すときは必ず最後に足す（今の列の名前と順番は、読む側のツールが使っているので変えない）。
"""
import json
import socket
import ssl
import time
import urllib.parse
from collections import Counter
from datetime import datetime, timezone

import pandas as pd

from . import bulk
from .bulk import _save_raw, HEADERS, _throttle

SCAN_URL = "https://scanner.tradingview.com/%s/scan"

# 既定の取得列（TradingViewスクリーナーの標準フィールド名）。tvscan_columns で上書き可。
DEFAULT_COLUMNS = [
    "name", "description", "close", "change", "change_abs", "volume",
    "market_cap_basic", "price_earnings_ttm", "price_book_fq",
    "earnings_per_share_basic_ttm", "dividends_yield_current", "sector", "industry",
    "open", "high", "low",
]
# 何日の相場か（取引所の日付の 0時を UTC の秒で返す）。列の指定に関係なく、いつも最後に付けて頼む
DATE_COLUMN = "time_business_day"
DATE_HEADER = "相場日"
# 列名 → 日本語ヘッダ（分かりやすさ用。未定義はそのまま）
_JP = {
    "name": "ティッカー", "description": "銘柄名", "close": "終値", "change": "前日比率",
    "change_abs": "前日比", "volume": "出来高", "market_cap_basic": "時価総額",
    "price_earnings_ttm": "PER", "price_book_fq": "PBR",
    "earnings_per_share_basic_ttm": "EPS", "dividends_yield_current": "配当利回り",
    "sector": "セクター", "industry": "業種",
    "open": "始値", "high": "高値", "low": "安値",
}
_SCAN_MAX_BYTES = 40 * 1024 * 1024  # スクリーナーJSONは大きいので上限を広めに


class ScanHTTPError(RuntimeError):
    """scanner が 400 以上を返した。status で見分ける（400＝その市場に無い項目を頼んだ など）。"""

    def __init__(self, status):
        super().__init__(f"HTTP {status}")
        self.status = status


def _scan(market, columns, rng_max, timeout=40, names=None):
    """scannerへJSON POST。SSRF検証・1.5秒ゲートを通し、生bytesを返す。
    names を渡すと、その名前（USDJPY など）のものだけに絞る。"""
    query = {
        "columns": columns,
        "range": [0, int(rng_max)],
        "sort": {"sortBy": "name", "sortOrder": "asc"},
        "ignore_unknown_fields": False,
    }
    if names:
        query["filter"] = [{"left": "name", "operation": "in_range", "right": list(names)}]
    return post_scan(market, query, timeout)


def post_scan(market, query, timeout=40):
    """query をそのまま POST する。SSRF検証・1.5秒ゲート・403/429 停止・受信上限はここで守る。"""
    url = SCAN_URL % urllib.parse.quote(market.strip() or "japan")
    bulk._assert_public_url(url)          # SSRF検証（既存ガードを再利用）
    _throttle(url)
    body = json.dumps(query).encode("utf-8")
    parts = urllib.parse.urlsplit(url)
    ctx = ssl.create_default_context()
    conn = __import__("http.client", fromlist=["HTTPSConnection"]).HTTPSConnection(
        parts.hostname, parts.port or 443, timeout=timeout, context=ctx)
    try:
        hdr = {**HEADERS, "Content-Type": "application/json",
               "Origin": "https://www.tradingview.com",
               "Referer": "https://www.tradingview.com/", "Host": parts.hostname}
        conn.request("POST", parts.path or "/", body=body, headers=hdr)
        resp = conn.getresponse()
        if resp.status in (403, 429):
            raise RuntimeError(f"HTTP {resp.status}（レート制限/拒否）→停止")
        if resp.status >= 400:
            raise ScanHTTPError(resp.status)
        raw = resp.read(_SCAN_MAX_BYTES + 1)
        if len(raw) > _SCAN_MAX_BYTES:
            raise RuntimeError("応答が上限超過")
        return raw
    finally:
        conn.close()


def _bare_code(sym):
    """'TSE:7203' → ('TSE','7203')。接頭辞が無ければ ('', sym)。"""
    if ":" in sym:
        mkt, code = sym.split(":", 1)
        return mkt, code
    return "", sym


def _cell(v):
    """複合値(dict/list)は簡約。スカラはそのまま。"""
    if isinstance(v, dict):
        return v.get("logoid") or v.get("style") or json.dumps(v, ensure_ascii=False)
    if isinstance(v, list):
        return "|".join(str(x) for x in v)
    return v


def business_day(v):
    """time_business_day（UTC の秒）→ YYYY-MM-DD。読めなければ空。"""
    try:
        return datetime.fromtimestamp(int(v), timezone.utc).strftime("%Y-%m-%d") if v else ""
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def _main_day(days):
    """いちばん多い日（全体として何日の相場か）。同じ数なら新しい日。日付が1つも無ければ空。"""
    count = Counter(d for d in days if d)
    return max(count, key=lambda d: (count[d], d)) if count else ""


def _to_frame(columns, data, days):
    """columns の列に、最後の列として相場日を足した表。days は data と同じ並びの日付。"""
    rows = []
    for item, day in zip(data, days):
        sym = item.get("s", "")
        d = item.get("d", []) or []
        mkt, code = _bare_code(sym)
        r = {"証券コード": code, "市場": mkt}
        for j, col in enumerate(columns):
            r[_JP.get(col, col)] = _cell(d[j]) if j < len(d) else None
        r[DATE_HEADER] = day
        rows.append(r)
    cols = ["証券コード", "市場"] + [_JP.get(c, c) for c in columns] + [DATE_HEADER]
    return pd.DataFrame(rows, columns=cols)


def fetch_tvscan(job):
    market = (job.opts.get("tvscan_market") or "japan").strip()
    raw_cols = str(job.opts.get("tvscan_columns", "") or "").strip()
    columns = [c.strip() for c in raw_cols.replace("、", ",").split(",") if c.strip()] or list(DEFAULT_COLUMNS)
    try:
        limit = int(job.opts.get("tvscan_limit") or 0)
    except (TypeError, ValueError):
        limit = 0
    rng_max = limit if limit > 0 else 10000     # 0＝全件（上限1万。JP市場は約4千）

    job.log("info", f"TradingViewスクリーナー({market})を取得します（列 {len(columns)}・上限 {rng_max}・外部送信なし/公開値）")
    try:
        raw = _scan(market, columns + [DATE_COLUMN], rng_max)
    except Exception as e:
        job.log("warn", f"取得停止: {e}")
        return {"TradingView": pd.DataFrame([{"エラー": str(e)}])}
    try:
        obj = json.loads(raw.decode("utf-8", errors="ignore") or "{}")
        data = obj.get("data") or []
        days = [business_day((item.get("d") or [None])[-1]) for item in data]
    except Exception as e:
        _save_raw("tvscan", market, ".json", raw, 1)
        return {"TradingView": pd.DataFrame([{"エラー": f"JSON解析失敗: {e}"}])}
    market_day = _main_day(days)
    _save_raw("tvscan", market, ".json", raw, 1, market_date=market_day,
              market_date_from="中身の相場日（time_business_day）")

    total = obj.get("totalCount")
    if not data:
        job.log("warn", "該当データなし（列名が不正だと全体が空になります。tvscan_columns を見直してください）")
        return {"TradingView": pd.DataFrame([{"Message": f"データなし（totalCount={total}）"}])}
    df = _to_frame(columns, data, days)
    # 統合マスター連結：生の列名→値 を専用テーブル tv_screener に蓄積（既存テーブルは不変）
    try:
        from . import store
        # 日付は銘柄ごとの相場日。商いが無かった銘柄は、最後に値が付いた日になる。
        # 相場日が無い銘柄だけ全体の相場日、それも無い市場（経済指標など）は取った日にする
        fallback = market_day or time.strftime("%Y-%m-%d")
        # 名証にもある銘柄は2行返る（東証が後）。前からの動きどおり後の行だけを残す。
        # 日付が違う日になることがあるので、先にまとめないと、名証の行が別の日の東証の値を上書きする
        latest = {}
        for item, day in zip(data, days):
            mkt, code = _bare_code(item.get("s", ""))
            if not code:
                continue
            d = item.get("d", []) or []
            payload = {col: _cell(d[j]) for j, col in enumerate(columns) if j < len(d)}
            latest[code] = (day or fallback, payload)
        saved = sum(store.upsert_tv(code, day, payload) for code, (day, payload) in latest.items())
        job.log("info", f"統合マスター連結用に {saved} 銘柄を tv_screener に保存")
    except Exception as e:
        job.log("warn", f"tv_screener保存をスキップ: {e}")
    job.rows = len(df)
    job.log("success", f"{len(df)} 銘柄を取得（totalCount={total}・相場日 {market_day or '不明'}）")
    return {"TradingView": df}

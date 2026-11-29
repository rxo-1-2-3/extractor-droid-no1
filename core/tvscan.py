# -*- coding: utf-8 -*-
"""TradingView スクリーナー（tvscan モード）。

`scanner.tradingview.com/<市場>/scan` の公開スクリーナーAPIにPOSTし、
対象市場の全銘柄×任意指標を一括JSON取得する。レスポンスは
`{"data":[{"s":"TSE:7203","d":[列値...]}], "totalCount":N}` で、列は要求 columns と位置対応。

理念との整合：
  - 遅延・公開のスクリーナー値のみ（ログイン/リアルタイム配信は使わない）。
  - ホスト別1.5秒ゲート・429/403停止・受信上限・SSRF検証を通す（_scanで実装）。
  - 原本JSONは _save_raw で来歴保存。既存DBには書かず出力ファイルのみ。
  - 確認済みエンドポイント（添付ダンプで実リクエスト/レスポンスを確認）。列名は利用者が上書き可。

注意：当サンドボックスは scanner.tradingview.com に到達できないため実レスポンス疎通は端末側で確認する。
"""
import json
import socket
import ssl
import time
import urllib.parse

import pandas as pd

from . import bulk
from .bulk import _save_raw, HEADERS, _throttle

SCAN_URL = "https://scanner.tradingview.com/%s/scan"

# 既定の取得列（TradingViewスクリーナーの標準フィールド名）。tvscan_columns で上書き可。
DEFAULT_COLUMNS = [
    "name", "description", "close", "change", "change_abs", "volume",
    "market_cap_basic", "price_earnings_ttm", "price_book_fq",
    "earnings_per_share_basic_ttm", "dividends_yield_current", "sector", "industry",
]
# 列名 → 日本語ヘッダ（分かりやすさ用。未定義はそのまま）
_JP = {
    "name": "ティッカー", "description": "銘柄名", "close": "終値", "change": "前日比率",
    "change_abs": "前日比", "volume": "出来高", "market_cap_basic": "時価総額",
    "price_earnings_ttm": "PER", "price_book_fq": "PBR",
    "earnings_per_share_basic_ttm": "EPS", "dividends_yield_current": "配当利回り",
    "sector": "セクター", "industry": "業種",
}
_SCAN_MAX_BYTES = 40 * 1024 * 1024  # スクリーナーJSONは大きいので上限を広めに


def _scan(market, columns, rng_max, timeout=40):
    """scannerへJSON POST。SSRF検証・1.5秒ゲートを通し、生bytesを返す。"""
    url = SCAN_URL % urllib.parse.quote(market.strip() or "japan")
    bulk._assert_public_url(url)          # SSRF検証（既存ガードを再利用）
    _throttle(url)
    body = json.dumps({
        "columns": columns,
        "range": [0, int(rng_max)],
        "sort": {"sortBy": "name", "sortOrder": "asc"},
        "ignore_unknown_fields": False,
    }).encode("utf-8")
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
            raise RuntimeError(f"HTTP {resp.status}")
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


def _to_frame(columns, data):
    rows = []
    for item in data:
        sym = item.get("s", "")
        d = item.get("d", []) or []
        mkt, code = _bare_code(sym)
        r = {"証券コード": code, "市場": mkt}
        for j, col in enumerate(columns):
            r[_JP.get(col, col)] = _cell(d[j]) if j < len(d) else None
        rows.append(r)
    cols = ["証券コード", "市場"] + [_JP.get(c, c) for c in columns]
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
        raw = _scan(market, columns, rng_max)
    except Exception as e:
        job.log("warn", f"取得停止: {e}")
        return {"TradingView": pd.DataFrame([{"エラー": str(e)}])}
    _save_raw("tvscan", market, ".json", raw, 1)
    try:
        obj = json.loads(raw.decode("utf-8", errors="ignore") or "{}")
    except Exception as e:
        return {"TradingView": pd.DataFrame([{"エラー": f"JSON解析失敗: {e}"}])}

    data = obj.get("data") or []
    total = obj.get("totalCount")
    if not data:
        job.log("warn", "該当データなし（列名が不正だと全体が空になります。tvscan_columns を見直してください）")
        return {"TradingView": pd.DataFrame([{"Message": f"データなし（totalCount={total}）"}])}
    df = _to_frame(columns, data)
    # 統合マスター連結：生の列名→値 を専用テーブル tv_screener に蓄積（既存テーブルは不変）
    try:
        from . import store
        today = time.strftime("%Y-%m-%d")
        saved = 0
        for item in data:
            mkt, code = _bare_code(item.get("s", ""))
            if not code:
                continue
            d = item.get("d", []) or []
            payload = {col: _cell(d[j]) for j, col in enumerate(columns) if j < len(d)}
            saved += store.upsert_tv(code, today, payload)
        job.log("info", f"統合マスター連結用に {saved} 銘柄を tv_screener に保存")
    except Exception as e:
        job.log("warn", f"tv_screener保存をスキップ: {e}")
    job.rows = len(df)
    job.log("success", f"{len(df)} 銘柄を取得（totalCount={total}）")
    return {"TradingView": df}

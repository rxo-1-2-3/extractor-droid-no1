# -*- coding: utf-8 -*-
"""Alpha Vantage API（alphavantage.co）取得（BULKモード alphav）。

取得先: https://www.alphavantage.co/query?function=<FUNCTION>&...&apikey=<KEY>
  単一のクエリエンドポイントで、関数名(function)を変えて130+のデータを取れる統一API。
  無料枠は 25req/日・5req/分。プレミアムは 150〜1200req/分。

理念：
  - ホスト別1.5秒ゲート(bulk._throttle)、429/403停止、生JSON/CSV保存、並列化しない
  - 制限メッセージ（Note/Information）を検知したら、そのリクエスト以降は停止
  - 既存の prices/margins/indicators 等には一切書かない（この経路は出力xlsx/csvのみ）
  - 認証キーは「利用者自身のアカウント」のもの＝許容範囲。settings.json に保存、送信は opts経由

このモードが読む設定：
  alphavantage_api_key : 必須。Alpha VantageのAPIキー（ユーザーのアカウントで発行したもの）
  alphav_requests      : 必須。行区切りで「ラベル=<クエリ文字列>」。
                         クエリ文字列は function=XXX&param1=v1&param2=v2 の形式（apikey不要）
                         例：
                           IBM日足=function=TIME_SERIES_DAILY&symbol=IBM&outputsize=compact
                           IBM見積=function=GLOBAL_QUOTE&symbol=IBM
                           USDJPY日足=function=FX_DAILY&from_symbol=USD&to_symbol=JPY
                           BTC日足=function=DIGITAL_CURRENCY_DAILY&symbol=BTC&market=USD
                           上昇=function=TOP_GAINERS_LOSERS
                           SMA_IBM=function=SMA&symbol=IBM&interval=daily&time_period=20&series_type=close
                           検索=function=SYMBOL_SEARCH&keywords=tesco
                           状況=function=MARKET_STATUS
                           ニュース=function=NEWS_SENTIMENT&tickers=AAPL,MSFT
  alphav_datatype      : "json"(既定・この実装はJSONのみ解釈) / "csv"(生CSVを保存するだけ)

出力：
  1リクエスト = 1シート。シート名はラベル。JSONの中身に応じて自動でDataFrame化：
    - 時系列 "Time Series (...)" → 日時昇順の行表
    - "Realtime Currency Exchange Rate" → 1行表
    - "Global Quote" → 1行表
    - "top_gainers/top_losers/most_actively_traded" → それぞれ行表（3シート分割）
    - "feed"(NEWS_SENTIMENT) → 行表
    - "bestMatches"(SYMBOL_SEARCH) → 行表
    - "data"(経済指標系) → 行表
    - Technical "Technical Analysis: XXX" → 行表
    - それ以外 → scan_fields で全キーを平坦化
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request

import pandas as pd

from .settings import UA

BASE_URL = "https://www.alphavantage.co/query"
_H = {"User-Agent": UA, "Accept": "application/json,text/csv,*/*"}


# ── 通信 ─────────────────────────────────────────────
def _get(query, timeout=30):
    """1リクエストを取り、生bytesを返す。1.5秒ゲート・429/403停止は bulk._throttle に合わせる。"""
    from .bulk import _throttle, _GET_MAX_BYTES
    url = f"{BASE_URL}?{query}"
    _throttle(url)
    req = urllib.request.Request(url, headers=_H)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(_GET_MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        if e.code in (429, 403):
            raise RuntimeError(f"アクセス制限({e.code})を検知。取得を停止します")
        raise


def _limit_notice(obj):
    """Alpha Vantageが制限時に返す Note/Information/Error Message を検知。
    返り値：制限メッセージ文字列 or 空文字（正常）。"""
    if not isinstance(obj, dict):
        return ""
    for k in ("Note", "Information", "Error Message"):
        v = obj.get(k)
        if v:
            return f"{k}: {str(v)[:260]}"
    return ""


# ── 入力（alphav_requests 行）のパース ─────────────────────────────────────────────
def parse_requests_spec(spec):
    """alphav_requests → [{"label": ラベル, "query": 'function=X&...'}, ...]
    改行・セミコロン区切り。各行は `ラベル=クエリ文字列`。`#` 始まりはコメント。
    `ラベル=` を省略するとクエリから function 名をラベルに採用。"""
    out = []
    if not spec:
        return out
    for line in str(spec).replace(";", "\n").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=function=" in line:                      # `ラベル=function=XXX...`
            label, query = line.split("=", 1)
            label, query = label.strip(), query.strip()
        elif line.startswith("function="):
            query = line
            # function=TIME_SERIES_DAILY&symbol=IBM → "TIME_SERIES_DAILY_IBM"
            parts = urllib.parse.parse_qs(line)
            fn = (parts.get("function", [""])[0] or "").strip()
            sym = (parts.get("symbol", [""])[0] or parts.get("keywords", [""])[0]
                   or parts.get("from_symbol", [""])[0] or "").strip()
            label = f"{fn}_{sym}" if sym else fn or "request"
        elif "=" in line:                             # `ラベル=中身`。中身が function= で始まらない場合も救う
            label, query = line.split("=", 1)
            label, query = label.strip(), query.strip()
            if not query.startswith("function="):
                query = "function=" + query
        else:
            # function 名そのものだけ
            label, query = line, f"function={line}"
        if label and query:
            out.append({"label": label[:31] or "request", "query": query})
    return out


# ── JSON → DataFrame ─────────────────────────────────────────────
def _timeseries_key(data):
    """Alpha Vantageの時系列レスポンスから、時系列キーを1つだけ探す。
    例：'Time Series (Daily)' / 'Weekly Adjusted Time Series' / 'Time Series Crypto (Daily)' / 'Time Series FX (Daily)'
    なければ空文字。"""
    if not isinstance(data, dict):
        return ""
    for k in data.keys():
        if "Time Series" in k:
            return k
    return ""


def _flatten(obj, prefix=""):
    """任意のdict/listを 列=値 の1行にする（ドット区切り・リストは[i]）。dow.pyと同様。"""
    rows = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            key = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, (dict, list)):
                rows.update(_flatten(v, key))
            else:
                rows[key] = v
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            key = f"{prefix}[{i}]"
            if isinstance(v, (dict, list)):
                rows.update(_flatten(v, key))
            else:
                rows[key] = v
    else:
        rows[prefix] = obj
    return rows


def _series_df(data, series_key):
    """{'日付': {'1. open': ...}} 形式 → 日付昇順の行表（ヘッダはキーそのもの）。"""
    series = data.get(series_key) or {}
    rows = []
    for date, item in series.items():
        if isinstance(item, dict):
            rows.append({"日付": date, **item})
    df = pd.DataFrame(rows)
    if not df.empty and "日付" in df.columns:
        df = df.sort_values("日付").reset_index(drop=True)
    return df


def _list_df(obj):
    """[{...}, {...}] のdictリスト → そのままDataFrame化。"""
    if not isinstance(obj, list):
        return pd.DataFrame()
    return pd.DataFrame([x for x in obj if isinstance(x, dict)])


def to_dataframe(data):
    """Alpha Vantage JSON（任意の形）→ 1つまたは複数の DataFrame。
    戻り値：[(ラベル候補, DataFrame), ...]。呼び出し側がラベルを被らないように付与する。"""
    out = []
    if not isinstance(data, dict):
        return [("結果", pd.DataFrame([{"値": str(data)[:300]}]))]
    # 1) 時系列
    tk = _timeseries_key(data)
    if tk:
        df = _series_df(data, tk)
        meta = data.get("Meta Data") or {}
        if meta and not df.empty:
            # メタ情報を別シートで
            out.append(("_meta", pd.DataFrame([meta])))
        out.append((tk, df))
        return out
    # 2) Global Quote / Realtime Currency Exchange Rate / Quote Endpoint の1行表
    for key in ("Global Quote", "Realtime Currency Exchange Rate"):
        if key in data and isinstance(data[key], dict):
            out.append((key, pd.DataFrame([data[key]])))
            return out
    # 3) Technical Analysis: XXX（テクニカル指標）
    for k in data.keys():
        if k.startswith("Technical Analysis:"):
            series = data[k] or {}
            rows = [{"日付": d, **v} for d, v in series.items() if isinstance(v, dict)]
            df = pd.DataFrame(rows).sort_values("日付").reset_index(drop=True) if rows else pd.DataFrame()
            out.append((k, df))
            if "Meta Data" in data:
                out.append(("_meta", pd.DataFrame([data["Meta Data"]])))
            return out
    # 4) TOP_GAINERS_LOSERS（3つのリストを別シートに）
    if "top_gainers" in data or "top_losers" in data or "most_actively_traded" in data:
        if "metadata" in data or "last_updated" in data:
            meta = {k: data[k] for k in ("metadata", "last_updated")
                    if k in data and not isinstance(data[k], (dict, list))}
            if meta:
                out.append(("_meta", pd.DataFrame([meta])))
        for k in ("top_gainers", "top_losers", "most_actively_traded"):
            if k in data:
                out.append((k, _list_df(data[k])))
        return out
    # 5) NEWS_SENTIMENT の feed
    if "feed" in data and isinstance(data["feed"], list):
        out.append(("feed", _list_df(data["feed"])))
        meta = {k: v for k, v in data.items() if k != "feed" and not isinstance(v, (dict, list))}
        if meta:
            out.append(("_meta", pd.DataFrame([meta])))
        return out
    # 6) SYMBOL_SEARCH の bestMatches
    if "bestMatches" in data and isinstance(data["bestMatches"], list):
        out.append(("bestMatches", _list_df(data["bestMatches"])))
        return out
    # 7) 経済指標系 "data":[{date, value}]
    if "data" in data and isinstance(data["data"], list):
        out.append(("data", _list_df(data["data"])))
        meta = {k: v for k, v in data.items() if k != "data" and not isinstance(v, (dict, list))}
        if meta:
            out.append(("_meta", pd.DataFrame([meta])))
        return out
    # 8) それ以外（MARKET_STATUS, FUNDAMENTALS, OPTIONS など）→ 可能なら縦展開
    # まず dict-of-list を探して横並びに
    for k, v in data.items():
        if isinstance(v, list) and v and isinstance(v[0], dict):
            out.append((k, _list_df(v)))
    if out:
        return out
    # 9) 最後は全フィールドを1行平坦化
    out.append(("フラット", pd.DataFrame([_flatten(data)])))
    return out


# ── BULKエントリポイント ─────────────────────────────────────────────
def fetch_alphav(job):
    """BULKモード alphav の本体。settings.json に書いた複数リクエストを順に投げる。"""
    opts = getattr(job, "opts", {}) or {}
    api_key = (opts.get("alphavantage_api_key") or "").strip()
    spec = opts.get("alphav_requests") or ""
    datatype = (opts.get("alphav_datatype") or "json").strip().lower()
    if datatype not in ("json", "csv"):
        datatype = "json"

    if not api_key:
        job.log("error", "Alpha Vantage には APIキーが必要です。設定 alphavantage_api_key を入れて再実行してください。")
        return {"案内": pd.DataFrame([
            {"手順": "APIキーの取得", "やり方": "https://www.alphavantage.co/support/#api-key から無料キーを取得"},
            {"手順": "キーの設定", "やり方": "設定 alphavantage_api_key に貼り付け（settings.json の中）"},
            {"手順": "リクエストの指定", "やり方": "設定 alphav_requests に 1行1リクエストで記述（下のサンプル参照）"},
        ])}

    requests_ = parse_requests_spec(spec)
    if not requests_:
        job.log("error", "alphav_requests が空です。1行1リクエストで指定してください（下記サンプル参照）。")
        return {"案内": pd.DataFrame([
            {"ラベル": "IBM日足", "クエリ": "function=TIME_SERIES_DAILY&symbol=IBM&outputsize=compact"},
            {"ラベル": "IBM見積", "クエリ": "function=GLOBAL_QUOTE&symbol=IBM"},
            {"ラベル": "USDJPY日足", "クエリ": "function=FX_DAILY&from_symbol=USD&to_symbol=JPY"},
            {"ラベル": "BTC日足", "クエリ": "function=DIGITAL_CURRENCY_DAILY&symbol=BTC&market=USD"},
            {"ラベル": "ダウ週足", "クエリ": "function=INDEX_DATA&symbol=DJI&interval=weekly"},
            {"ラベル": "上昇下落", "クエリ": "function=TOP_GAINERS_LOSERS"},
            {"ラベル": "SMA_IBM20", "クエリ": "function=SMA&symbol=IBM&interval=daily&time_period=20&series_type=close"},
            {"ラベル": "検索", "クエリ": "function=SYMBOL_SEARCH&keywords=tesco"},
            {"ラベル": "市場状況", "クエリ": "function=MARKET_STATUS"},
            {"ラベル": "ニュース", "クエリ": "function=NEWS_SENTIMENT&tickers=AAPL,MSFT&limit=50"},
            {"ラベル": "GDP", "クエリ": "function=REAL_GDP&interval=annual"},
            {"ラベル": "CPI", "クエリ": "function=CPI&interval=monthly"},
            {"ラベル": "損益計算書_IBM", "クエリ": "function=INCOME_STATEMENT&symbol=IBM"},
        ])}

    sheets = {}
    seen = {}
    for i, r in enumerate(requests_):
        label = r["label"]
        query = r["query"]
        # datatype は spec優先、無ければ既定を足す
        q = query
        if "datatype=" not in q:
            q += f"&datatype={datatype}"
        q += f"&apikey={urllib.parse.quote(api_key)}"
        job.log("info", f"[{i+1}/{len(requests_)}] {label} ← {query[:120]}")
        try:
            raw = _get(q)
        except RuntimeError as e:
            job.log("error", str(e))
            sheets[_uniq(seen, f"{label}_エラー")] = pd.DataFrame([{"ラベル": label, "エラー": str(e), "クエリ": query}])
            break
        except Exception as e:
            job.log("warn", f"[{label}] 取得失敗: {e}")
            sheets[_uniq(seen, f"{label}_エラー")] = pd.DataFrame([{"ラベル": label, "エラー": str(e)[:300], "クエリ": query}])
            continue

        # 原本を保存
        try:
            from .bulk import _save_raw
            ext = ".csv" if datatype == "csv" else ".json"
            _save_raw("alphav", label, ext, raw, 0)
        except Exception as e:
            job.log("warn", f"原本の保存に失敗（処理は続行）: {e}")

        # datatype=csv は中身をそのまま1列テキストとして記録（主用途は原本保存）
        if datatype == "csv":
            lines = raw.decode("utf-8", "replace").splitlines()
            sheets[_uniq(seen, label)] = pd.DataFrame({"CSV": lines})
            continue

        # JSON をパース
        try:
            data = json.loads(raw)
        except Exception as e:
            job.log("error", f"[{label}] JSON解析失敗: {e}")
            sheets[_uniq(seen, f"{label}_エラー")] = pd.DataFrame([{"ラベル": label, "エラー": f"JSON解析失敗: {str(e)[:200]}"}])
            continue

        notice = _limit_notice(data)
        if notice:
            # Note/Information は API制限時の典型挙動。1件記録して停止する（連打で消費しない）
            job.log("error", f"[{label}] Alpha Vantage 制限メッセージを検知: {notice}。以降のリクエストを停止します。")
            sheets[_uniq(seen, f"{label}_制限通知")] = pd.DataFrame([{"ラベル": label, "通知": notice, "クエリ": query}])
            break

        for sub_label, df in to_dataframe(data):
            name = label if sub_label in ("フラット", "") else f"{label}_{_short_sublabel(sub_label)}"
            sheets[_uniq(seen, name)] = df

    total = 0
    for n, df in sheets.items():
        total += len(df)
        job.log("success", f"{n} — {len(df)} 行")
    job.rows = total
    return sheets


def _short_sublabel(name):
    """Alpha Vantage 独特の長いキー名をシート名向けに短縮。"""
    s = name.replace("Time Series ", "TS").replace("Realtime Currency Exchange Rate", "為替")
    s = s.replace("Technical Analysis:", "TA").replace("Global Quote", "Quote")
    s = s.replace("(", "_").replace(")", "").replace(" ", "")
    return s[:16] or name[:16]


def _uniq(seen, name):
    """シート名が被らないよう、同名には _2, _3 ... を付ける。Excel互換の31文字制限も適用。"""
    base = (name or "sheet")[:31]
    if base not in seen:
        seen[base] = 1
        return base
    seen[base] += 1
    cand = f"{base[:28]}_{seen[base]}"
    return cand[:31]

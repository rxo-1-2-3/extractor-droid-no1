# -*- coding: utf-8 -*-
"""Alpha Vantage API（alphav モード）。

`alphavantage.co` の統一クエリAPI（query?function=<FUNCTION>&...）に function 名を変えて
130+ のデータを取得する一括抽出モード。1モードで任意の関数を複数まとめて実行できる。

理念との整合：
  - 公式API（要APIキー）。fetch_public_url（ホスト別1.5秒ゲート・429/403停止・受信上限・SSRF検証）で直列取得。
  - 原本JSONは _save_raw で来歴保存（上書きせず版管理）。
  - 制限時に返る Note / Information / Error Message を検知したら、その時点で停止（浪費防止）。
  - 既存DB/テーブルには書かず、出力ファイルのみ。APIキーはログ・プリセットに残さない。
"""
import json

import pandas as pd

from .bulk import fetch_public_url, _save_raw

BASE = "https://www.alphavantage.co/query"
# Alpha Vantage が制限/異常時に返すトップレベルキー（検知したら停止）
_STOP_KEYS = ("Note", "Information", "Error Message")


def _parse_line(line):
    """`ラベル=function=XXX&param=value...` を (label, query) に分解。`#` はコメント。"""
    s = line.strip()
    if not s or s.startswith("#"):
        return None
    if "=" not in s:
        return None
    label, query = s.split("=", 1)        # 最初の = だけでラベルと本体を分ける
    return label.strip(), query.strip()


def _build_url(query, api_key):
    # apikey / datatype は自動付与（利用者は書かない）
    q = query
    if "datatype=" not in q:
        q += "&datatype=json"
    q += "&apikey=" + str(api_key)
    return BASE + "?" + q


def _ts_key(data):
    """時系列/テクニカルのトップキー（'Time Series (Daily)' 等）を探す。"""
    for k in data:
        kl = k.lower()
        if kl.startswith("time series") or kl.startswith("technical analysis") or "weekly" in kl or "monthly" in kl:
            if isinstance(data[k], dict):
                return k
    return None


def _frames_from_json(label, data):
    """Alpha Vantage の9系統レスポンスを自動判別して {シート名: DataFrame} に。"""
    out = {}
    if not isinstance(data, dict):
        out[label] = pd.DataFrame([{"値": data}])
        return out

    # 4) TOP_GAINERS_LOSERS → 3シート分割
    if any(k in data for k in ("top_gainers", "top_losers", "most_actively_traded")):
        for key, suf in (("top_gainers", "値上り"), ("top_losers", "値下り"), ("most_actively_traded", "出来高")):
            if isinstance(data.get(key), list) and data[key]:
                out[f"{label}_{suf}"] = pd.DataFrame(data[key])
        if not out:
            out[label] = pd.DataFrame([{"Message": "データなし"}])
        return out

    # 5) NEWS_SENTIMENT feed
    if isinstance(data.get("feed"), list):
        out[label] = pd.DataFrame(data["feed"])
        return out
    # 6) SYMBOL_SEARCH bestMatches
    if isinstance(data.get("bestMatches"), list):
        out[label] = pd.DataFrame(data["bestMatches"])
        return out
    # 8) MARKET_STATUS markets
    if isinstance(data.get("markets"), list):
        out[label] = pd.DataFrame(data["markets"])
        return out
    # 7) 経済指標 data（REAL_GDP等）
    if isinstance(data.get("data"), list):
        df = pd.DataFrame(data["data"])
        meta = {k: v for k, v in data.items() if k != "data"}
        if meta:
            out[f"{label}_meta"] = pd.DataFrame([meta])
        out[label] = df
        return out
    # 2) GLOBAL_QUOTE
    if isinstance(data.get("Global Quote"), dict) and data["Global Quote"]:
        out[label] = pd.DataFrame([data["Global Quote"]])
        return out
    # 1)3) 時系列 / テクニカル指標
    tsk = _ts_key(data)
    if tsk:
        rows = []
        for dt, fields in data[tsk].items():
            r = {"日時": dt}
            r.update(fields if isinstance(fields, dict) else {"値": fields})
            rows.append(r)
        df = pd.DataFrame(rows).sort_values("日時").reset_index(drop=True)
        out[label] = df
        meta = data.get("Meta Data")
        if isinstance(meta, dict):
            out[f"{label}_meta"] = pd.DataFrame([meta])
        return out
    # 9) ファンダ：annual/quarterlyReports 配列 or フラット辞書
    for rep in ("annualReports", "quarterlyReports"):
        if isinstance(data.get(rep), list) and data[rep]:
            out[f"{label}_{rep}"] = pd.DataFrame(data[rep])
    if out:
        base = {k: v for k, v in data.items() if not isinstance(v, (list, dict))}
        if base:
            out[f"{label}_overview"] = pd.DataFrame([base])
        return out
    # フラットなファンダ（OVERVIEW等）
    flat = {k: v for k, v in data.items() if not isinstance(v, (list, dict))}
    if flat:
        out[label] = pd.DataFrame([flat])
        return out
    out[label] = pd.DataFrame([{"Message": "未知の形式（原本JSONを参照）"}])
    return out


def fetch_alphav(job):
    api_key = (job.opts.get("alphavantage_api_key") or "").strip()
    lines = str(job.opts.get("alphav_requests", "") or "").splitlines()
    reqs = [r for r in (_parse_line(ln) for ln in lines) if r]
    if not api_key:
        job.log("warn", "alphavantage_api_key が未設定です（公式サイトで無料取得可）")
        return {"Alpha Vantage": pd.DataFrame([{"Message": "APIキー(alphavantage_api_key)を設定してください"}])}
    if not reqs:
        job.log("warn", "alphav_requests が空です（例: IBM日足=function=TIME_SERIES_DAILY&symbol=IBM）")
        return {"Alpha Vantage": pd.DataFrame([{"Message": "リクエストを1行以上入力してください"}])}

    payload, total = {}, 0
    job.total = len(reqs)
    for i, (label, query) in enumerate(reqs, 1):
        url = _build_url(query, api_key)
        try:
            raw = fetch_public_url(url)
        except Exception as e:
            job.log("warn", f"[{label}] 取得停止: {e}")
            payload[label] = pd.DataFrame([{"エラー": str(e)}])
            break                                   # 429/403等は理念どおり停止
        # 原本保存（キーはURLに含むが原本は端末内のみ・外部送信なし）
        _save_raw("alphav", label, ".json", raw, 1)
        try:
            data = json.loads(raw.decode("utf-8", errors="ignore") or "{}")
        except Exception as e:
            payload[label] = pd.DataFrame([{"エラー": f"JSON解析失敗: {e}"}])
            continue
        # 制限/異常の検知 → その時点で停止（浪費防止）
        stop = next((k for k in _STOP_KEYS if k in data), None)
        if stop:
            msg = str(data.get(stop))[:300]
            job.log("warn", f"[{label}] {stop}: {msg} → 以降を停止します")
            payload[label] = pd.DataFrame([{stop: msg}])
            break
        frames = _frames_from_json(label, data)
        for sh, df in frames.items():
            payload[sh] = df
            total += len(df)
        job.done = i
        job.log("info", f"[{label}] 取得 {sum(len(d) for d in frames.values())} 行")
    job.rows = total
    if payload:
        job.log("success", f"Alpha Vantage を {len([k for k in payload])} シート・計 {total} 行取得")
    return payload or {"Alpha Vantage": pd.DataFrame([{"Message": "データなし"}])}

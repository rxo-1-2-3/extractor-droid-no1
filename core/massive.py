# -*- coding: utf-8 -*-
"""Massive（api.massive.com）REST API 取得（BULKモード massive）。

取得先の構造：
  https://api.massive.com/<path>?<query>&apiKey=<KEY>
  または Authorization: Bearer <KEY> ヘッダ（既定・URLにキーを残さず済む）
  158+ エンドポイント（株式50 / オプション24 / 先物9 / 指数13 / 外国為替20 /
  仮想通貨20 / 経済5 / 代替2 / パートナー15）。

レスポンスは全エンドポイント共通で JSON：
  {"status": "OK"/"ERROR", "count": N, "results": [...], "request_id": "...",
   "next_url": "..."  ← ある場合はページネーション用}
  一部のエンドポイントはバイナリ Apache Arrow も返せる（本実装は JSON のみ）。
  ページ送りはJSONの next_url か Link: rel="next" ヘッダで。

理念：
  - ホスト別1.5秒ゲート(bulk._throttle)、429/403停止、生JSON保存、並列化しない
  - status != "OK" を検知したら、そのリクエストで記録して次へ（または止める：policy）
  - 既存の prices/margins/indicators 等には一切書かない（この経路は出力xlsx/csvのみ）
  - 認証キーは「利用者自身のアカウント」のもの＝許容範囲。settings.json に保存
  - 既定で Authorization ヘッダ送信（URL にキーを残さない＝ログ漏れ防止）

このモードが読む設定：
  massive_api_key   : 必須。Massive の APIキー
  massive_requests  : 必須。行区切りで「ラベル=<path>?<query>」。
                      path は '/v3/reference/dividends' のように / 始まり
                      query は path に続く通常のクエリ（apikey は書かない）
                      例：
                        配当=path=/v3/reference/dividends?ticker=AAPL&limit=50
                        銘柄=path=/v3/reference/tickers?market=stocks&limit=100
                        AAPL日足=path=/v2/aggs/ticker/AAPL/range/1/day/2024-01-01/2024-12-31
                        FX=path=/v2/aggs/ticker/C:EURUSD/range/1/day/2024-01-01/2024-12-31
                        BTC日足=path=/v2/aggs/ticker/X:BTCUSD/range/1/day/2024-01-01/2024-12-31
                        財務=path=/vX/reference/financials?ticker=AAPL
  massive_pages_max : 1リクエストあたりの最大ページ送り回数（既定 1＝next_url を追わない）。
                      大量データが必要なときだけ 3〜5 等に設定。無料枠の浪費を防ぐための上限
  massive_auth_mode : "header"(既定・推奨。URLにキーを残さない) / "query"(?apiKey= で送る)

出力：
  1リクエスト = 1シート（ページ送り時は結合して1シート）。シート名はラベル。
  results が dict の list ならそのまま DataFrame化、単一 dict なら 1行表、空ならメタ情報だけ。
  原本JSONは bulk._save_raw に保存（既存を上書きしない）。
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request

import pandas as pd

from .settings import UA

BASE_URL = "https://api.massive.com"
_H_BASE = {"User-Agent": UA, "Accept": "application/json,*/*"}


# ── 通信 ─────────────────────────────────────────────
def _get(url, api_key, auth_mode="header", timeout=30):
    """1リクエストを取り、生bytesを返す。1.5秒ゲート・429/403停止は bulk._throttle に合わせる。
    auth_mode='header'(推奨)：Authorization: Bearer で送る。URLにキーが残らない＝ログ漏れ防止
    auth_mode='query'：URL末尾に &apiKey= を足す（レガシー互換・ログに残るため非推奨）"""
    from .bulk import _throttle, _GET_MAX_BYTES
    full = url
    headers = dict(_H_BASE)
    if auth_mode == "query":
        sep = "&" if "?" in full else "?"
        full = f"{full}{sep}apiKey={urllib.parse.quote(api_key)}"
    else:
        headers["Authorization"] = f"Bearer {api_key}"
    _throttle(full)
    req = urllib.request.Request(full, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(_GET_MAX_BYTES + 1)
            # ページネーションは Link: rel="next" ヘッダでも返る
            link = r.headers.get("Link", "") or ""
            return body, link
    except urllib.error.HTTPError as e:
        if e.code in (429, 403):
            raise RuntimeError(f"アクセス制限({e.code})を検知。取得を停止します")
        # 4xx 本体を読んでエラー内容を伝える（可能なら）
        try:
            err_body = e.read().decode("utf-8", "replace")
        except Exception:
            err_body = ""
        raise RuntimeError(f"HTTP {e.code}: {err_body[:200]}")


def _parse_next_url(link_header):
    """Link: <...>; rel="next" の next URL を抜く。無ければ空文字。"""
    if not link_header:
        return ""
    for part in link_header.split(","):
        part = part.strip()
        if 'rel="next"' in part:
            if part.startswith("<"):
                end = part.find(">")
                if end > 1:
                    return part[1:end]
    return ""


# ── 入力（massive_requests 行）のパース ─────────────────────────────────────────────
def parse_requests_spec(spec):
    """massive_requests → [{"label": ラベル, "path": '/v3/...', "query": 'a=1&b=2' or ''}]
    改行・セミコロン区切り。各行は `ラベル=path=/v3/foo?a=1&b=2` または `ラベル=/v3/foo?a=1`
    `#` 始まりはコメント。"""
    out = []
    if not spec:
        return out
    for line in str(spec).replace(";", "\n").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        # ラベル=中身 を切る
        if "=" in line:
            label, rest = line.split("=", 1)
            label, rest = label.strip(), rest.strip()
        else:
            label, rest = line, line
        # rest が 'path=/v3/...' なら path= を外す
        if rest.startswith("path="):
            rest = rest[5:]
        # URL直書き(https://api.massive.com/...)も許容
        if rest.startswith("http://") or rest.startswith("https://"):
            # ホスト部をを除いてpathだけ取り出す
            try:
                pr = urllib.parse.urlsplit(rest)
                rest = pr.path + (f"?{pr.query}" if pr.query else "")
            except Exception:
                pass
        # path と query を分離
        if "?" in rest:
            path, query = rest.split("?", 1)
        else:
            path, query = rest, ""
        if not path:
            continue
        if not path.startswith("/"):
            path = "/" + path
        out.append({"label": (label or path)[:31], "path": path, "query": query})
    return out


# ── JSON → DataFrame ─────────────────────────────────────────────
def _flatten(obj, prefix=""):
    """任意のdict/listを 列=値 の1行にする。他モジュールと同一方針。"""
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


def _results_df(obj):
    """Massive共通の results 配列 → DataFrame。中身が dict なら素直に、プリミティブなら 1列表。"""
    if obj is None:
        return pd.DataFrame()
    if isinstance(obj, list):
        if not obj:
            return pd.DataFrame()
        if all(isinstance(x, dict) for x in obj):
            return pd.DataFrame(obj)
        # プリミティブ混在
        return pd.DataFrame([{"値": x} for x in obj])
    if isinstance(obj, dict):
        return pd.DataFrame([obj])
    return pd.DataFrame([{"値": obj}])


def to_dataframe(data_list):
    """1つのラベル分（ページ送り後）→ 1つの DataFrame とメタ情報の2つを返す。
    data_list は各ページの JSON dict の list。results を縦結合し、status/request_id/count/
    その他のメタ情報は別シート化する。"""
    if not data_list:
        return pd.DataFrame(), pd.DataFrame()
    frames = []
    meta_rows = []
    for i, data in enumerate(data_list):
        if not isinstance(data, dict):
            frames.append(pd.DataFrame([{"値": str(data)[:300]}]))
            continue
        res = data.get("results")
        if res is not None:
            frames.append(_results_df(res))
        else:
            # results が無いエンドポイントは全フィールド平坦化
            frames.append(pd.DataFrame([_flatten(data)]))
        meta = {k: v for k, v in data.items()
                if k != "results" and not isinstance(v, (dict, list))}
        if meta:
            meta["_page"] = i + 1
            meta_rows.append(meta)
    df = pd.concat([f for f in frames if not f.empty], ignore_index=True) \
        if any(not f.empty for f in frames) else pd.DataFrame()
    meta_df = pd.DataFrame(meta_rows) if meta_rows else pd.DataFrame()
    return df, meta_df


# ── BULKエントリポイント ─────────────────────────────────────────────
def fetch_massive(job):
    """BULKモード massive の本体。settings.json に書いた複数リクエストを順に投げる。"""
    opts = getattr(job, "opts", {}) or {}
    api_key = (opts.get("massive_api_key") or "").strip()
    spec = opts.get("massive_requests") or ""
    try:
        pages_max = max(1, int(opts.get("massive_pages_max") or 1))
    except (TypeError, ValueError):
        pages_max = 1
    auth_mode = (opts.get("massive_auth_mode") or "header").strip().lower()
    if auth_mode not in ("header", "query"):
        auth_mode = "header"

    if not api_key:
        job.log("error", "Massive には APIキーが必要です。設定 massive_api_key を入れて再実行してください。")
        return {"案内": pd.DataFrame([
            {"手順": "APIキーの取得", "やり方": "Massive のダッシュボードから APIキーを発行"},
            {"手順": "キーの設定", "やり方": "設定 massive_api_key に貼り付け（settings.json の中）"},
            {"手順": "リクエストの指定", "やり方": "設定 massive_requests に 1行1リクエストで記述（下のサンプル参照）"},
            {"手順": "認証モード", "やり方": "massive_auth_mode = header(既定・推奨) / query"},
            {"手順": "ページ送り上限", "やり方": "massive_pages_max = 1(既定) 以上。next_url を追う回数"},
        ])}

    requests_ = parse_requests_spec(spec)
    if not requests_:
        job.log("error", "massive_requests が空です。1行1リクエストで指定してください（下記サンプル参照）。")
        return {"案内": pd.DataFrame([
            {"ラベル": "配当", "クエリ": "path=/v3/reference/dividends?ticker=AAPL&limit=50"},
            {"ラベル": "銘柄一覧", "クエリ": "path=/v3/reference/tickers?market=stocks&limit=100"},
            {"ラベル": "AAPL日足", "クエリ": "path=/v2/aggs/ticker/AAPL/range/1/day/2024-01-01/2024-12-31"},
            {"ラベル": "EURUSD日足", "クエリ": "path=/v2/aggs/ticker/C:EURUSD/range/1/day/2024-01-01/2024-12-31"},
            {"ラベル": "BTC日足", "クエリ": "path=/v2/aggs/ticker/X:BTCUSD/range/1/day/2024-01-01/2024-12-31"},
            {"ラベル": "銘柄詳細", "クエリ": "path=/v3/reference/tickers/AAPL"},
            {"ラベル": "取引所", "クエリ": "path=/v3/reference/exchanges"},
            {"ラベル": "分割", "クエリ": "path=/v3/reference/splits?ticker=AAPL"},
            {"ラベル": "財務", "クエリ": "path=/vX/reference/financials?ticker=AAPL&limit=10"},
            {"ラベル": "ニュース", "クエリ": "path=/v2/reference/news?ticker=AAPL&limit=20"},
            {"ラベル": "国債利回り", "クエリ": "path=/fed/v1/treasury-yields?limit=30"},
        ])}

    sheets = {}
    seen = {}
    for i, r in enumerate(requests_):
        label = r["label"]
        path = r["path"]
        query = r["query"]
        pages = []
        pages_taken = 0
        # 初回URL
        url = f"{BASE_URL}{path}"
        if query:
            url = f"{url}?{query}"
        job.log("info", f"[{i+1}/{len(requests_)}] {label} ← {path}{'?' + query[:120] if query else ''}")
        try:
            while url and pages_taken < pages_max:
                raw, link = _get(url, api_key, auth_mode=auth_mode)
                pages_taken += 1
                # 原本保存
                try:
                    from .bulk import _save_raw
                    _save_raw("massive", f"{label}_p{pages_taken}", ".json", raw, 0)
                except Exception as e:
                    job.log("warn", f"原本の保存に失敗（処理は続行）: {e}")
                try:
                    data = json.loads(raw)
                except Exception as e:
                    job.log("error", f"[{label}] JSON解析失敗: {e}")
                    data = {"_parse_error": str(e)[:200]}
                # status != OK を検知（記録して以降のページ送りは停止）
                status = str(data.get("status", "")).upper() if isinstance(data, dict) else ""
                if status and status != "OK":
                    err = data.get("error") or data.get("message") or data.get("errorMessage") or ""
                    job.log("warn", f"[{label}] status={status} {str(err)[:200]}")
                pages.append(data)
                if status and status != "OK":
                    break
                # 次ページ URL（JSON next_url 優先、無ければ Link ヘッダ）
                if pages_taken >= pages_max:
                    break
                nxt = (data.get("next_url") if isinstance(data, dict) else "") or _parse_next_url(link)
                url = nxt or ""
        except RuntimeError as e:
            job.log("error", str(e))
            sheets[_uniq(seen, f"{label}_エラー")] = pd.DataFrame([{"ラベル": label, "エラー": str(e), "path": path, "query": query}])
            break
        except Exception as e:
            job.log("warn", f"[{label}] 取得失敗: {e}")
            sheets[_uniq(seen, f"{label}_エラー")] = pd.DataFrame([{"ラベル": label, "エラー": str(e)[:300], "path": path, "query": query}])
            continue

        df, meta_df = to_dataframe(pages)
        if not df.empty or meta_df.empty:
            sheets[_uniq(seen, label)] = df if not df.empty else pd.DataFrame([{"結果": "0件"}])
        if not meta_df.empty:
            sheets[_uniq(seen, f"{label}_meta")] = meta_df

    total = 0
    for n, df in sheets.items():
        total += len(df)
        job.log("success", f"{n} — {len(df)} 行")
    job.rows = total
    return sheets


def _uniq(seen, name):
    """シート名が被らないよう _2/_3 ... を付ける。Excel互換の31文字制限も適用。"""
    base = (name or "sheet")[:31]
    if base not in seen:
        seen[base] = 1
        return base
    seen[base] += 1
    cand = f"{base[:28]}_{seen[base]}"
    return cand[:31]

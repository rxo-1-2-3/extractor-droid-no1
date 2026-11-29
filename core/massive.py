# -*- coding: utf-8 -*-
"""Massive API（massive モード）。

`api.massive.com` のREST API（158+ エンドポイント）を1モードで叩く。
全エンドポイント共通で {status, results[], count, next_url, request_id} のJSON。

理念との整合：
  - 公式API（要APIキー）。fetch_public_url（1.5秒ゲート・429/403停止・受信上限・SSRF検証）で直列取得。
  - 認証は header モード（既定・推奨：Authorization: Bearer でURLにキーを残さずログ漏れ防止）/
    query モード（?apiKey= のレガシー互換）を massive_auth_mode で切替。
  - ページ送りは JSON の next_url に対応（massive_pages_max で上限・既定1＝追わない）。複数ページは縦結合。
  - status != "OK" を検知したらそのリクエストのページ送りを停止。原本JSONは _save_raw で来歴保存。
  - 既存DBには書かず出力ファイルのみ。キーはログ・プリセットに残さない。
"""
import json

import pandas as pd

from .bulk import fetch_public_url, _save_raw

BASE = "https://api.massive.com"


def _parse_line(line):
    """`ラベル=path=/vN/...?a=1` または `ラベル=https://api.massive.com/...` を (label, target) に。"""
    s = line.strip()
    if not s or s.startswith("#"):
        return None
    if "=" not in s:
        return None
    label, body = s.split("=", 1)
    body = body.strip()
    if body.startswith("path="):
        body = body[len("path="):]
    return label.strip(), body


def _full_url(target):
    if target.startswith("http://") or target.startswith("https://"):
        return target
    if not target.startswith("/"):
        target = "/" + target
    return BASE + target


def _with_query_key(url, api_key):
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}apiKey={api_key}"


def _flatten_meta(data):
    return {k: v for k, v in data.items() if k != "results"}


def fetch_massive(job):
    api_key = (job.opts.get("massive_api_key") or "").strip()
    auth_mode = (job.opts.get("massive_auth_mode") or "header").strip().lower()
    try:
        pages_max = int(job.opts.get("massive_pages_max") or 1)
    except (TypeError, ValueError):
        pages_max = 1
    pages_max = max(1, min(pages_max, 50))
    lines = str(job.opts.get("massive_requests", "") or "").splitlines()
    reqs = [r for r in (_parse_line(ln) for ln in lines) if r]

    if not api_key:
        job.log("warn", "massive_api_key が未設定です")
        return {"Massive": pd.DataFrame([{"Message": "APIキー(massive_api_key)を設定してください"}])}
    if not reqs:
        job.log("warn", "massive_requests が空です（例: 配当=path=/v3/reference/dividends?ticker=AAPL&limit=50）")
        return {"Massive": pd.DataFrame([{"Message": "リクエストを1行以上入力してください"}])}

    headers = {"Authorization": f"Bearer {api_key}"} if auth_mode == "header" else None
    payload, total, meta_rows = {}, 0, []
    job.total = len(reqs)

    for i, (label, target) in enumerate(reqs, 1):
        url = _full_url(target)
        if auth_mode != "header":
            url = _with_query_key(url, api_key)
        results_all, page, stop = [], 0, False
        while url and page < pages_max and not stop:
            try:
                raw = fetch_public_url(url, headers=headers)
            except Exception as e:
                job.log("warn", f"[{label}] 取得停止: {e}")
                payload.setdefault(label, pd.DataFrame([{"エラー": str(e)}]))
                stop = True
                break
            _save_raw("massive", f"{label}_p{page+1}", ".json", raw, 1)
            try:
                data = json.loads(raw.decode("utf-8", errors="ignore") or "{}")
            except Exception as e:
                payload.setdefault(label, pd.DataFrame([{"エラー": f"JSON解析失敗: {e}"}]))
                break
            if not isinstance(data, dict):
                payload.setdefault(label, pd.DataFrame([{"値": data}]))
                break
            res = data.get("results")
            if isinstance(res, list):
                results_all.extend(res)
            elif isinstance(res, dict):
                results_all.append(res)
            meta = _flatten_meta(data)
            meta["_ラベル"] = label
            meta["_page"] = page + 1
            meta_rows.append(meta)
            # status != OK ならページ送り停止
            if str(data.get("status", "OK")).upper() != "OK":
                job.log("warn", f"[{label}] status={data.get('status')} → ページ送り停止")
                stop = True
                break
            nxt = data.get("next_url")                 # JSONのnext_urlを辿る（既定は追わない）
            if nxt and page + 1 < pages_max:
                # next_url にキーが無ければ認証を再付与
                if auth_mode != "header" and "apiKey=" not in nxt:
                    nxt = _with_query_key(nxt, api_key)
                url = nxt
                page += 1
            else:
                url = None
        if results_all:
            payload[label] = pd.DataFrame(results_all)
            total += len(results_all)
            job.log("info", f"[{label}] {len(results_all)} 行（{page+1}ページ）")
        else:
            payload.setdefault(label, pd.DataFrame([{"Message": "results が空"}]))
        job.done = i

    if meta_rows:
        payload["_meta"] = pd.DataFrame(meta_rows)
    job.rows = total
    if total:
        job.log("success", f"Massive を計 {total} 行取得（{len([k for k in payload if k != '_meta'])} リクエスト）")
    return payload

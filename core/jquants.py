# -*- coding: utf-8 -*-
"""J-Quants（JPX公式データAPI）日足。

取得先（公式）: https://api.jquants.com/v1
  認証: refreshToken → /token/auth_refresh → idToken（24h）。
        refreshToken が無ければ mailaddress+password → /token/auth_user で取得。
  データ: /prices/daily_quotes?code=<5桁コード> （四本値・出来高・調整後）

理念: 公式・標準UA・ホスト別1.5秒ゲート・429/403停止・生JSON保存・並列化しない。
認証は「利用者自身のアカウント」のためのもの（回避目的ではない）＝許容範囲。資格情報はUIで入力し
ブラウザ(localStorage)に保持、送信は options 経由。既定オフ（gate: jquants_enabled）。証券コード必須。
四本値は prices(J印＝公式優先) に格納。無料枠は配信遅延・対象制限があり得る。
"""

import json
import time
import urllib.error
import urllib.parse
import urllib.request

import pandas as pd

from . import store
from .settings import UA
from .utils import safe_sheet_name, to_num

JQ = "https://api.jquants.com/v1"
_H = {"User-Agent": UA, "Accept": "application/json"}


def _post(url, body=None, headers=None, timeout=30):
    from .bulk import _throttle
    _throttle(url)
    data = json.dumps(body).encode("utf-8") if body is not None else None
    h = dict(_H)
    h["Content-Type"] = "application/json"
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, data=data, headers=h, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code in (429, 403):
            raise RuntimeError(f"アクセス制限({e.code})を検知。取得を停止します")
        raise


def _get(url, headers=None, timeout=30):
    from .bulk import _throttle, _GET_MAX_BYTES
    _throttle(url)
    h = dict(_H)
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(_GET_MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        if e.code in (429, 403):
            raise RuntimeError(f"アクセス制限({e.code})を検知。取得を停止します")
        raise


def _id_token(opts):
    refresh = (opts.get("jquants_refresh_token") or "").strip()
    mail = (opts.get("jquants_mailaddress") or "").strip()
    pw = (opts.get("jquants_password") or "").strip()
    if not refresh and mail and pw:                      # メール＋パスワード → refreshToken
        j = _post(f"{JQ}/token/auth_user", {"mailaddress": mail, "password": pw})
        refresh = (j.get("refreshToken") or "").strip()
    if not refresh:
        raise RuntimeError("J-Quantsの認証情報が未入力です（リフレッシュトークン、またはメール＋パスワード）")
    j = _post(f"{JQ}/token/auth_refresh?refreshtoken={urllib.parse.quote(refresh)}")
    idt = (j.get("idToken") or "").strip()
    if not idt:
        raise RuntimeError("idToken を取得できません（トークン失効の可能性。再発行してください）")
    return idt


def _qcode(code):
    """J-Quants は5桁コード（4桁＋0）。4桁なら末尾0を補う。"""
    c = str(code).split(".")[0].strip()
    return c + "0" if len(c) == 4 and c.isalnum() else c


def fetch_jquants(job):
    """J-Quants公式APIで指定銘柄の日足OHLCを取得し prices(J印) に格納する。"""
    from .bulk import _save_raw
    opts = getattr(job, "opts", {}) or {}
    codes = [str(t).split(".")[0].strip() for t in (getattr(job, "tickers", None) or [])
             if str(t).strip() and str(t).strip().upper() != "BULK"]
    codes = [c for c in codes if c]
    if not codes:
        return {"エラー": pd.DataFrame([{"メッセージ": "証券コードを指定してください（例 7203,6758）"}])}
    sleep = max(float(opts.get("sleep_min", 2.0) or 2.0), 1.5)
    try:
        idt = _id_token(opts)
    except Exception as e:
        job.log("error", f"J-Quants認証に失敗（{e}）")
        return {"エラー": pd.DataFrame([{"エラー": str(e)}])}
    hb = {"Authorization": f"Bearer {idt}"}
    payload, price_n = {}, 0
    failed = {}        # 取れなかった銘柄 → 理由（最後に失敗として残す。KI-28）
    halted = False
    job.total = len(codes)
    job.done = 0

    def _url(code):
        return f"{JQ}/prices/daily_quotes?code={urllib.parse.quote(_qcode(code))}"

    def _one(code):
        """1銘柄の日足を取って prices と出力に入れる。取れなければ例外を出す。"""
        nonlocal price_n
        raw = _get(_url(code), hb)
        _save_raw("jquants", code, ".json", raw, 0)      # 理念：生JSON保存
        try:
            j = json.loads(raw.decode("utf-8", "replace"))
            dq = j.get("daily_quotes") or []
            rows = []
            for r in dq:
                d = (r.get("Date") or "").strip()
                if not d:
                    continue
                rows.append({"date": d, "open": to_num(r.get("Open")), "high": to_num(r.get("High")),
                             "low": to_num(r.get("Low")), "close": to_num(r.get("Close")),
                             "volume": to_num(r.get("Volume")),
                             "adj_close": to_num(r.get("AdjustmentClose"))})
            rows = [x for x in rows if x["close"] is not None]
        except Exception as e:
            raise ValueError(f"解析失敗（{str(e)[:60]}）") from e
        if rows:
            price_n += store.upsert_prices(code, rows, source="J")   # 公式＝JPX印
            df = pd.DataFrame(rows).rename(columns={
                "date": "日付", "open": "始値", "high": "高値", "low": "安値",
                "close": "終値", "volume": "出来高", "adj_close": "調整後終値"})
            payload[safe_sheet_name(f"{code}_日足")] = df
            job.log("success", f"{code}: {len(rows)}日 を保存（J-Quants公式・J印）")

    for ci, code in enumerate(codes):
        if job.stop_flag.is_set():
            job.log("warn", "停止要求を受けました。ここまでを保存します")
            break
        job.current = code
        try:
            _one(code)
        except RuntimeError as e:                        # 429/403＝停止
            job.log("error", f"{code}: {e}")
            failed[code] = e
            halted = True
            break
        except Exception as e:
            failed[code] = e
            job.log("warn", f"{code}: 取得失敗（{str(e)[:60]}）")
        job.done = ci + 1
        job.rows = price_n
        if ci < len(codes) - 1 and not job.stop_flag.is_set():
            time.sleep(sleep)                            # 理念1：必ず待つ

    # 一時的なエラー（502・503・接続切れ）の銘柄は、最後に1回だけ取り直す。だめなら失敗として残す（KI-28）
    from . import chunk
    chunk.retry_transient(job, failed, _one, label="J-Quants", opts=opts, sleep=sleep, halted=halted)
    job.rows = price_n
    chunk.record_failures(job, failed, source="J-Quants", label="J-Quants", url_of=_url)
    if not payload:
        return {"J-Quants日足": pd.DataFrame([{"結果": "取得なし（無料枠の遅延・対象外の可能性）"}])}
    job.log("info", f"J-Quants：{len(codes)}銘柄 / prices へ {price_n} 行（公式・J印）")
    return payload

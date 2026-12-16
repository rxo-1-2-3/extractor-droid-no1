# -*- coding: utf-8 -*-
"""Hyperliquid — 夜間・土日も動く無期限先物（パーペチュアル）の値を見る（hyperliquid モード）。値を見るだけ。

取得先（公式の公開 API・キー不要・読むだけ）：
  POST https://api.hyperliquid.xyz/info
    {"type":"perpDexs"}                              … 市場の作り手（dex）の一覧。先頭の null は本体
    {"type":"metaAndAssetCtxs","dex":"xyz"}          … その dex の全銘柄と、値・建玉・資金調達率
    {"type":"candleSnapshot","req":{"coin":"xyz:KIOXIA","interval":"1h","startTime":ms,"endTime":ms}}

中身について（2026-12-17 に確かめた）：
  - 株・指数の銘柄は、Hyperliquid の上に第三者が作った市場（HIP-3）。例：xyz:KIOXIA（キオクシア）、
    xyz:JP225（日経225）、km:JPN225、xyz:SOFTBANK、xyz:ADVANTEST、xyz:IBIDEN、xyz:EWJ、xyz:JPY。
  - 値はドル建て（USDC）。株そのものではない。夜間・土日も値が付く。
  - 売買はしない（注文の API は使わない）。

注意：
  - 1.5秒のホスト別ゲート・403/429 で停止。原本 JSON は _save_raw で残す。
  - 見る銘柄は hyperliquid_watch（カンマ区切り）。足の間隔は hyperliquid_interval、日数は hyperliquid_days。
"""
import http.client
import json
import ssl
import time
import urllib.parse
from datetime import datetime, timedelta, timezone

import pandas as pd

from . import bulk, manifest
from .chunk import ServerHTTPError

API = "https://api.hyperliquid.xyz/info"
JST = timezone(timedelta(hours=9))
DEFAULT_WATCH = ("xyz:JP225,km:JPN225,xyz:KIOXIA,xyz:SOFTBANK,xyz:ADVANTEST,"
                 "xyz:IBIDEN,xyz:EWJ,xyz:JPY")
INTERVALS = ("1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "8h", "12h", "1d", "3d", "1w", "1M")
_MAX_BYTES = 40 * 1024 * 1024


def post_info(payload, timeout=40):
    """info API に JSON を POST する。SSRF 検証・1.5秒ゲートを通し、生の bytes を返す。

    403・429 は RuntimeError（理念1で止める）、それ以外の 4xx・5xx は ServerHTTPError。
    """
    bulk._assert_public_url(API)
    bulk._throttle(API)
    parts = urllib.parse.urlsplit(API)
    body = json.dumps(payload).encode("utf-8")
    conn = http.client.HTTPSConnection(parts.hostname, parts.port or 443, timeout=timeout,
                                       context=ssl.create_default_context())
    try:
        conn.request("POST", parts.path, body=body,
                     headers={**bulk.HEADERS, "Content-Type": "application/json",
                              "Host": parts.hostname})
        res = conn.getresponse()
        if res.status in (403, 429):
            raise RuntimeError(f"アクセス制限({res.status})。Retry-After={res.getheader('Retry-After') or '不明'}")
        if res.status >= 400:
            raise ServerHTTPError(res.status)
        raw = res.read(_MAX_BYTES + 1)
        if len(raw) > _MAX_BYTES:
            raise RuntimeError("応答が受信の上限を超えました")
        return raw
    finally:
        conn.close()


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _jst(ms):
    try:
        return datetime.fromtimestamp(int(ms) / 1000, JST).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return ""


def snapshot_rows(dex, obj, at):
    """metaAndAssetCtxs の応答 [meta, ctxs] → 行のリスト。"""
    if not (isinstance(obj, list) and len(obj) == 2):
        return []
    meta, ctxs = obj
    rows = []
    for u, c in zip((meta or {}).get("universe") or [], ctxs or []):
        mark, prev = _num(c.get("markPx")), _num(c.get("prevDayPx"))
        rows.append({
            "取得時刻": at,
            "市場の作り手": dex or "（本体）",
            "銘柄": u.get("name", ""),
            "現在値": mark,
            "オラクル価格": _num(c.get("oraclePx")),
            "前日の値": prev,
            "前日比": (mark - prev) if mark is not None and prev is not None else None,
            "前日比(%)": round((mark / prev - 1) * 100, 3) if mark and prev else None,
            "24時間の売買代金(ドル)": _num(c.get("dayNtlVlm")),
            "建玉": _num(c.get("openInterest")),
            "資金調達率(1時間)": _num(c.get("funding")),
            "最大レバレッジ": u.get("maxLeverage"),
            "取引停止中": "停止中" if u.get("isDelisted") else "",
        })
    return rows


def candle_rows(coin, data):
    rows = []
    for k in data if isinstance(data, list) else []:
        rows.append({
            "銘柄": coin, "開始(日本時間)": _jst(k.get("t")), "終了(日本時間)": _jst(k.get("T")),
            "間隔": k.get("i", ""), "始値": _num(k.get("o")), "高値": _num(k.get("h")),
            "安値": _num(k.get("l")), "終値": _num(k.get("c")), "出来高": _num(k.get("v")),
            "約定回数": k.get("n"),
        })
    return rows


def watch_list(opts):
    text = str((opts or {}).get("hyperliquid_watch") or DEFAULT_WATCH)
    return [w.strip() for w in text.replace("、", ",").split(",") if w.strip()]


def fetch_hyperliquid(job):
    opts = job.opts or {}
    watch = watch_list(opts)
    interval = str(opts.get("hyperliquid_interval") or "1h").strip()
    if interval not in INTERVALS:
        job.log("warn", f"Hyperliquid：足の間隔「{interval}」は使えないので 1h にします")
        interval = "1h"
    try:
        days = max(1, min(int(opts.get("hyperliquid_days", 7) or 7), 60))
    except (TypeError, ValueError):
        days = 7
    at = datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S")
    job.log("info", "Hyperliquid：値を見るだけ（売買はしない）。公式の公開API・キー不要・1.5秒間隔")

    def _call(name, payload):
        raw = post_info(payload)
        bulk._save_raw("hyperliquid", name, ".json", raw, 1, source_url=API, job=job)
        return json.loads(raw.decode("utf-8", errors="replace") or "null")

    # 1) 市場の作り手（dex）の一覧。先頭の null が本体
    try:
        dexs = [None] + [d.get("name") for d in (_call("市場の作り手", {"type": "perpDexs"}) or [])
                         if isinstance(d, dict) and d.get("name")]
    except RuntimeError as e:
        job.log("error", f"Hyperliquid：アクセス制限を検知（{e}）。取得を止めます")
        manifest.failed("市場の作り手", reason=str(e), source="Hyperliquid", url=API)
        return {"Hyperliquid": pd.DataFrame([{"結果": "停止", "説明": str(e)}])}
    except Exception as e:
        job.log("warn", f"Hyperliquid：市場の一覧が取れませんでした（{e}）。本体と xyz だけ見ます")
        manifest.failed("市場の作り手", reason=str(e), source="Hyperliquid", url=API)
        dexs = [None, "xyz"]

    # 2) 全銘柄の値（dex ごとに1回）
    want = {w.split(":", 1)[0] for w in watch if ":" in w}
    job.total = len(dexs) + len(watch)
    snap = []
    halted = False                       # アクセス制限を見たら、そこで全部やめる（理念1）
    for i, dex in enumerate(dexs, 1):
        if job.stop_flag.is_set():
            break
        name = dex or "本体"
        job.current = f"Hyperliquid {name}"
        payload = {"type": "metaAndAssetCtxs"} if dex is None else {"type": "metaAndAssetCtxs", "dex": dex}
        try:
            snap.extend(snapshot_rows(dex, _call(f"全銘柄_{name}", payload), at))
        except RuntimeError as e:
            job.log("error", f"Hyperliquid：アクセス制限を検知（{e}）。取得を止めます")
            manifest.failed(f"全銘柄_{name}", reason=str(e), source="Hyperliquid", url=API)
            halted = True
            break
        except Exception as e:
            level = "warn" if (dex in want or dex is None) else "info"
            job.log(level, f"Hyperliquid：{name} の値が取れませんでした（{e}）")
            manifest.failed(f"全銘柄_{name}", reason=str(e), source="Hyperliquid", url=API)
        job.done = i

    sheets = {}
    if snap:
        df = pd.DataFrame(snap)
        sheets["Hyperliquid_全銘柄"] = df
        jp = df[df["銘柄"].isin(watch)]
        if len(jp):
            sheets["Hyperliquid_見る銘柄"] = jp.set_index("銘柄").loc[[w for w in watch if w in set(jp["銘柄"])]].reset_index()
        missing = [w for w in watch if w not in set(df["銘柄"])]
        if missing:
            job.log("warn", f"Hyperliquid：見る銘柄のうち {('・'.join(missing))} が見つかりません（名前を確かめてください）")

    # 3) 見る銘柄の足
    end = int(time.time() * 1000)
    start = end - days * 86400 * 1000
    bars = []
    for j, coin in enumerate(watch, len(dexs) + 1):
        if halted or job.stop_flag.is_set():
            break
        job.current = f"Hyperliquid {coin} の足"
        try:
            data = _call(f"足_{coin.replace(':', '_')}_{interval}",
                         {"type": "candleSnapshot",
                          "req": {"coin": coin, "interval": interval, "startTime": start, "endTime": end}})
            got = candle_rows(coin, data)
            bars.extend(got)
            if not got:
                manifest.none_today(f"足_{coin}", reason="この期間の足が無い", source="Hyperliquid", url=API)
        except RuntimeError as e:
            job.log("error", f"Hyperliquid：アクセス制限を検知（{e}）。取得を止めます")
            manifest.failed(f"足_{coin}", reason=str(e), source="Hyperliquid", url=API)
            break
        except Exception as e:
            job.log("warn", f"Hyperliquid：{coin} の足が取れませんでした（{e}）")
            manifest.failed(f"足_{coin}", reason=str(e), source="Hyperliquid", url=API)
        job.done = j
    if bars:
        sheets[f"Hyperliquid_足_{interval}"] = pd.DataFrame(bars)

    job.rows = sum(len(d) for d in sheets.values())
    if not sheets:
        return {"Hyperliquid": pd.DataFrame([{"結果": "取れませんでした", "説明": "ログを見てください"}])}
    job.log("success", f"Hyperliquid：全 {len(snap):,} 銘柄・見る銘柄 {len(watch)}・足 {len(bars):,} 本"
                       f"（{interval}・{days}日）")
    return sheets

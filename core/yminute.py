# -*- coding: utf-8 -*-
"""Yahoo Finance chart API の1分足（指定した銘柄・指定した1日だけ）。

仲良し君が ☆（場中に一度ストップ高・安になり、解除されて引けた銘柄）の解除時刻を出すのに使う。
`python cli.py minute --tickers 7203,6758 --date 2026-12-25`

- 1銘柄1リクエスト。待ち・UA・403/429 での停止は日足（core/ychart.py）の `_fetch` をそのまま使う。
- 生JSONを先に `Yahoo1分足_<日付>_<コード>` の名前で原本に保存する（仲良し君が読むのはこれ）。
- Yahoo が1分足を返すのは、だいたい直近30日だけ。古い日・約定の無い銘柄は「取れなかった」とする。
- 蓄積DB（prices は日足の表）には書かない。
"""

import datetime as _dt
import time

import pandas as pd

from . import ychart
from .utils import to_num

COLUMNS = ["証券コード", "銘柄名", "日付", "時刻", "始値", "高値", "安値", "終値", "出来高"]


def raw_name(code, day):
    return f"Yahoo1分足_{day.isoformat()}_{code}"


def read_bars(result, day):
    """その日の1分足（JST）。値の無い分は飛ばす。1分足以外が返ってきたら ValueError。"""
    gran = str((result.get("meta") or {}).get("dataGranularity") or "").lower()
    if gran and gran != "1m":
        raise ValueError(f"1分足ではない返却周期: {gran}")
    quotes = (result.get("indicators") or {}).get("quote") or []
    q = (quotes[0] or {}) if quotes else {}

    def value(key, i):
        items = q.get(key) or []
        return to_num(items[i]) if i < len(items) else None

    rows = {}
    for i, stamp in enumerate(result.get("timestamp") or []):
        at = _dt.datetime.fromtimestamp(int(stamp), tz=ychart._JST)
        close = value("close", i)
        if at.date() != day or close is None:
            continue
        rows[at.strftime("%H:%M")] = {
            "始値": value("open", i), "高値": value("high", i), "安値": value("low", i),
            "終値": close, "出来高": value("volume", i)}
    return [{"時刻": t, **rows[t]} for t in sorted(rows)]


def _day(opts):
    raw = str(opts.get("yminute_date") or "").strip()
    return _dt.date.fromisoformat(raw) if raw else _dt.datetime.now(ychart._JST).date()


def fetch_yminute(job):
    """返値: {シート名: DataFrame}。取れなかった銘柄は job.fail に残す。"""
    from .bulk import _save_raw
    opts = getattr(job, "opts", {}) or {}
    codes = list(dict.fromkeys(
        c for c in (ychart._bare(t) for t in (getattr(job, "tickers", None) or [])) if c and c != "BULK"))
    if not codes:
        return {"エラー": pd.DataFrame([{"メッセージ": "証券コードを指定してください"}])}
    day = _day(opts)
    begin, end = ychart._unix_jst(day), ychart._unix_jst(day + _dt.timedelta(days=1))
    sleep = max(float(opts.get("sleep_min", 2.0) or 2.0), 1.5)
    out, failed = [], {}
    job.total, job.done = len(codes), 0

    for i, code in enumerate(codes):
        if job.stop_flag.is_set():
            job.log("warn", "停止要求を受けました。保存済みデータは維持します")
            break
        job.current = code
        blocked = False
        try:
            raw = ychart._fetch(code, interval="1m", period1=begin, period2=end)
            _save_raw("yminute", raw_name(code, day), ".json", raw, 0, job=job, market_date=day.isoformat())
            result = ychart._extract_result(raw)
            meta = result.get("meta") or {}
            bars = read_bars(result, day)
            if not bars:
                raise ValueError(f"{day} の1分足がありません")
            name = meta.get("longName") or meta.get("shortName") or ""
            out += [{"証券コード": code, "銘柄名": name, "日付": day.isoformat(), **b} for b in bars]
            job.rows = len(out)
            job.log("success", f"{code}: {day} の1分足 {len(bars)}本（{bars[0]['時刻']}〜{bars[-1]['時刻']}）")
        except ychart._AccessBlocked as exc:
            blocked = True
            failed.update({c: "アクセス制限で停止" for c in codes[i:]})
            job.log("error", f"{code}: {exc}")
        except Exception as exc:
            failed[code] = f"1分足を取れませんでした（{str(exc)[:150]}）"
        job.done = i + 1
        if blocked:
            break
        if i < len(codes) - 1 and not job.stop_flag.is_set():
            time.sleep(sleep)

    for code, reason in failed.items():
        job.fail(code, reason)
    if not out:
        return {}
    return {f"Yahoo1分足_{day.isoformat()}": pd.DataFrame(out, columns=COLUMNS)}

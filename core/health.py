# -*- coding: utf-8 -*-
"""データの健康診断（DBを読むだけ・通信なし）。

/api/db/coverage は銘柄ごとの最古日・最新日・件数を返すが、
「どこが抜けているか」「どれが止まっているか」を見る画面が無かった。
ここはその材料を作る。cli.py refill と tools/db_quarantine.py を
叩かないと分からなかったことを、画面から見えるようにする。
"""
from collections import Counter
from datetime import date, timedelta

from . import store
from .settings import load_settings
from .utils import expected_price_date


def _expected():
    """いま入っているはずの最新営業日。"""
    try:
        return expected_price_date(holidays=load_settings().get("holidays"))
    except Exception:
        return date.today().isoformat()


def overview(stale_days=3):
    """全体の健康状態をひとまとめにして返す。

    stale_days: 最新日がこの日数より古ければ「止まっている」とみなす。
    """
    expect = _expected()
    cutoff = (date.fromisoformat(expect) - timedelta(days=max(0, stale_days))).isoformat()

    latest = store.latest_price_dates()           # {code: 最新日}
    master = set(store.all_stock_codes() or [])
    universe = master or set(latest)

    fresh, stale, missing = [], [], []
    for code in sorted(universe):
        last = latest.get(code)
        if last is None:
            missing.append(code)
        elif last < cutoff:
            stale.append({"code": code, "last": last})
        else:
            fresh.append(code)

    # 止まっている銘柄が「いつで止まったか」の多い順。
    # 同じ日に固まっていれば、その日の取得が転んだと分かる
    stopped_on = [{"date": d, "count": n}
                  for d, n in Counter(s["last"] for s in stale).most_common(10)]

    return {
        "expected_date": expect, "cutoff": cutoff, "stale_days": stale_days,
        "total": len(universe),
        "fresh": len(fresh), "stale": len(stale), "missing": len(missing),
        "stopped_on": stopped_on,
        "stale_sample": stale[:300],
        "missing_sample": missing[:300],
        "tables": store.summary(),
    }


def gaps(table="prices", limit=200, min_days=1):
    """銘柄ごとの「取れている期間と件数」を返し、抜けの多い順に並べる。

    営業日の数と件数の差を「抜けの目安」とする。
    （厳密な営業日判定は core/jpcal.py が持つが、ここは一覧の目安なので
      土日を除いた概算で足りる。多い順に見て当たりを付けるための数字）
    """
    rows = []
    for r in store.coverage(table):
        first, last, n = r.get("first"), r.get("last"), r.get("n") or 0
        if not first or not last:
            continue
        try:
            d0, d1 = date.fromisoformat(first), date.fromisoformat(last)
        except ValueError:
            continue
        span = (d1 - d0).days + 1
        weekdays = sum(1 for i in range(span)
                       if (d0 + timedelta(days=i)).weekday() < 5)
        miss = max(0, weekdays - n)
        if miss >= min_days:
            rows.append({"code": r["code"], "first": first, "last": last,
                         "rows": n, "weekdays": weekdays, "missing": miss,
                         "rate": round(n / weekdays * 100, 1) if weekdays else None})
    rows.sort(key=lambda x: x["missing"], reverse=True)
    return {"table": table, "total": len(rows), "rows": rows[:limit]}


def stale_codes(stale_days=3, include_missing=False, limit=500):
    """取り直しの対象にする銘柄コードだけを返す（画面の「取り直す」用）。"""
    info = overview(stale_days)
    codes = [s["code"] for s in info["stale_sample"]]
    if include_missing:
        codes += info["missing_sample"]
    return codes[:limit]

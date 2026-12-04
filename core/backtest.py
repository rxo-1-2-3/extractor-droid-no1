# -*- coding: utf-8 -*-
"""バックテスト（スクリーナーの条件を過去に当てはめて検証する・通信なし）。

やり方は単純で、前のめりにならないことだけを厳密に守る。
  1. ある営業日の「引け時点までに分かっている情報」だけで条件を判定する
  2. 当たった銘柄を翌日の始値で買う（売買できるのは判定の翌日から）
  3. hold 日後の終値で手じまう
  4. 勝率・平均損益・最大ドローダウン・同period の全銘柄平均との差を出す

先読みを避けるため、指標は「その日までの行」だけで計算し直す。
手数料・スリッページ・売買代金の制約は入れていないので、
出てくる数字は「条件に素質があるか」を見るための目安であって、
そのまま取引の期待値にはならない。この但し書きは画面にも出す。

理念との整合：DBを読むだけ。既存テーブルには書かない。外部通信なし。
"""
import math
from datetime import date

import pandas as pd

from . import store, techind

MAX_DAYS = 2000          # 1銘柄あたりに見る日足の上限
MAX_CODES = 500          # 一度に検証する銘柄数の上限（重くなりすぎないように）


def _num(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _passes(value, op, target):
    """スクリーナーと同じ判定。値が無ければ不一致。"""
    if value is None:
        return False
    if op == "==":
        return str(value) == str(target)
    if op == "!=":
        return str(value) != str(target)
    a, b = _num(value), _num(target)
    if a is None or b is None:
        return False
    return {">": a > b, ">=": a >= b, "<": a < b, "<=": a <= b}.get(op, False)


def _signals_for_code(rows, conditions, hold, start, end):
    """1銘柄について、条件に当たった日と、その後の成績を返す。"""
    df = techind.compute(rows)
    if df.empty or len(df) < 2:
        return []
    # 始値は techind が持たないので、日付で引けるようにしておく
    opens = {r["date"]: _num(r.get("open")) for r in rows}
    closes = {r["date"]: _num(r.get("close")) for r in rows}
    dates = list(df["date"])

    trades = []
    # 最後の hold+1 日は、手じまいまで見届けられないので判定しない
    for i in range(len(dates) - hold - 1):
        d = dates[i]
        if start and d < start:
            continue
        if end and d > end:
            continue
        row = df.iloc[i]
        if not all(_passes(row.get(f), o, v) for f, o, v in conditions):
            continue
        entry_date = dates[i + 1]                 # 翌日に買う（先読みを避ける）
        exit_date = dates[i + 1 + hold]
        entry = opens.get(entry_date) or closes.get(entry_date)
        exit_px = closes.get(exit_date)
        if not entry or not exit_px:
            continue
        trades.append({
            "code": rows[0]["code"], "signal_date": d,
            "entry_date": entry_date, "entry": entry,
            "exit_date": exit_date, "exit": exit_px,
            "ret": (exit_px / entry - 1) * 100,
        })
    return trades


def _baseline(all_rows, hold, start, end):
    """同じ条件で「全銘柄・全日」を買った場合の平均リターン（比較の土台）。
    条件に意味があるかは、これとの差で見る。"""
    rets = []
    for rows in all_rows:
        df = pd.DataFrame(rows)
        if len(df) < hold + 2:
            continue
        closes = pd.to_numeric(df["close"], errors="coerce").tolist()
        dates = df["date"].tolist()
        for i in range(len(dates) - hold - 1):
            if start and dates[i] < start:
                continue
            if end and dates[i] > end:
                continue
            a, b = closes[i + 1], closes[i + 1 + hold]
            if a and b and a > 0:
                rets.append((b / a - 1) * 100)
    return (sum(rets) / len(rets)) if rets else None


def run(conditions, hold=5, start=None, end=None, codes=None, max_codes=MAX_CODES):
    """条件を過去に当てはめて検証する。

    conditions: スクリーナーと同じ形 [{"field","op","value"}, …]
    hold: 何営業日持つか
    戻り値: 集計と、直近の取引サンプル
    """
    from . import screener

    checks = []
    for i, cond in enumerate(conditions or [], 1):
        if not isinstance(cond, dict):
            raise ValueError(f"{i}件目の条件の形式が違います")
        field, op = str(cond.get("field", "")), str(cond.get("op", ""))
        # 過去に遡れるのは日足から計算できる項目だけ。
        # 信用残や指標は「その日の値」を持たない日が多く、先読みにもなるので対象外にする
        if field not in techind.FIELDS:
            raise ValueError(f"{i}件目：「{field}」はバックテストに使えません"
                             "（過去に遡れるのは株価から計算する項目だけです）")
        if op not in screener.OPS or op == "contains":
            raise ValueError(f"{i}件目：条件「{op}」はバックテストに使えません")
        checks.append((field, op, cond.get("value")))
    if not checks:
        raise ValueError("条件を1つ以上入れてください")
    hold = max(1, min(int(hold), 120))

    target = list(codes) if codes else store.all_stock_codes()
    target = target[:max_codes]

    by_code, trades, scanned = {}, [], 0
    for p in store.fetch_prices(target or None, start=None, end=end):
        by_code.setdefault(p["code"], []).append(p)

    all_rows = []
    for code, rows in by_code.items():
        rows = rows[-MAX_DAYS:]
        if len(rows) < hold + 30:            # 指標が出ない短すぎる銘柄は飛ばす
            continue
        scanned += 1
        all_rows.append(rows)
        trades.extend(_signals_for_code(rows, checks, hold, start, end))

    if not trades:
        return {"trades": 0, "scanned": scanned, "hold": hold,
                "message": "条件に当たった日がありませんでした"}

    rets = [t["ret"] for t in trades]
    wins = [r for r in rets if r > 0]
    avg = sum(rets) / len(rets)
    base = _baseline(all_rows, hold, start, end)

    # 損益を時系列に積んで最大ドローダウンを見る（シグナル日の順）
    ordered = sorted(trades, key=lambda t: t["signal_date"])
    equity, peak, max_dd = 0.0, 0.0, 0.0
    for t in ordered:
        equity += t["ret"]
        peak = max(peak, equity)
        max_dd = min(max_dd, equity - peak)

    by_year = {}
    for t in ordered:
        y = t["signal_date"][:4]
        by_year.setdefault(y, []).append(t["ret"])

    return {
        "trades": len(trades), "scanned": scanned, "hold": hold,
        "win_rate": round(len(wins) / len(trades) * 100, 1),
        "avg_return": round(avg, 3),
        "median_return": round(sorted(rets)[len(rets) // 2], 3),
        "best": round(max(rets), 2), "worst": round(min(rets), 2),
        "total_return": round(sum(rets), 1),
        "max_drawdown": round(max_dd, 1),
        "baseline": round(base, 3) if base is not None else None,
        "edge": round(avg - base, 3) if base is not None else None,
        "by_year": [{"year": y, "trades": len(v), "avg": round(sum(v) / len(v), 3)}
                    for y, v in sorted(by_year.items())],
        "sample": sorted(trades, key=lambda t: t["signal_date"], reverse=True)[:50],
        "note": "手数料・スリッページ・売買代金の制約は入れていません。"
                "条件に素質があるかを見る目安で、そのままの期待値ではありません。",
    }


def usable_fields():
    """バックテストに使える項目（日足から計算できるものだけ）。"""
    return [{"key": k, "label": v[0], "help": v[1]} for k, v in techind.FIELDS.items()]

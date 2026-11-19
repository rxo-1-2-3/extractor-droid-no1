"""値幅制限（制限値幅）— 東証の公式ルール表にもとづく純計算。

第三者ライブラリ JPX.data.tse.price_range(price) と同じ役割を、外部サイトに依存せず
自前で実装したもの。理念1（公式一次情報）・理念5（外部送信なし）に沿う。ネット不要・即時。

出典：日本取引所グループ「値幅制限」制限値幅表（基準値段ごとの上下限幅）。
https://www.jpx.co.jp/equities/trading/domestic/07.html
"""
from __future__ import annotations

# (基準値段の下限[円, その値を含む], 制限値幅[円]) を昇順で。price がどの帯域かを下限で判定する。
_TABLE = [
    (0,            30),
    (100,          50),
    (200,          80),
    (500,         100),
    (700,         150),
    (1_000,       300),
    (1_500,       400),
    (2_000,       500),
    (3_000,       700),
    (5_000,     1_000),
    (7_000,     1_500),
    (10_000,    3_000),
    (15_000,    4_000),
    (20_000,    5_000),
    (30_000,    7_000),
    (50_000,   10_000),
    (70_000,   15_000),
    (100_000,  30_000),
    (150_000,  40_000),
    (200_000,  50_000),
    (300_000,  70_000),
    (500_000, 100_000),
    (700_000, 150_000),
    (1_000_000,   300_000),
    (1_500_000,   400_000),
    (2_000_000,   500_000),
    (3_000_000,   700_000),
    (5_000_000, 1_000_000),
    (7_000_000, 1_500_000),
    (10_000_000, 3_000_000),
    (15_000_000, 4_000_000),
    (20_000_000, 5_000_000),
    (30_000_000, 7_000_000),
    (50_000_000, 10_000_000),
]


def limit_width(price):
    """基準値段 price（円）に対する制限値幅（円）を返す。"""
    p = float(price)
    width = _TABLE[0][1]
    for lower, w in _TABLE:
        if p >= lower:
            width = w
        else:
            break
    return width


# 低位株でストップ安が0円以下になる場合の下限。JAX夜間の銘柄リスト（全4,180銘柄）で、
# 基準値段−制限値幅 が0以下になる20銘柄（例 8918ランド 基準9円）の下限が一律 0.1円 だったため。
STOP_LOW_FLOOR = 0.1


def price_range(price):
    """基準値段からストップ高・ストップ安を計算して返す。

    返り値: {"基準値段", "制限値幅", "ストップ高", "ストップ安"}
    ストップ安は0円以下にはならない（最小呼値の 0.1円 でクリップ）。"""
    p = float(price)
    w = limit_width(p)
    base = int(p) if float(p).is_integer() else p
    return {
        "基準値段": base,
        "制限値幅": w,
        "ストップ高": base + w,
        "ストップ安": max(STOP_LOW_FLOOR, base - w),
    }


def table_rows():
    """制限値幅表そのものを行リストで返す（参照用シート向け）。"""
    rows = []
    for i, (lower, w) in enumerate(_TABLE):
        upper = _TABLE[i + 1][0] if i + 1 < len(_TABLE) else None
        rows.append({
            "基準値段（以上）": lower,
            "基準値段（未満）": upper if upper is not None else "―",
            "制限値幅": w,
        })
    return rows


# A local normalized extract of the JPX eligibility list. ETF/ETN data goes through
# official notices because its rules differ and some foreign listings are excluded.
_STOP_SIDE = {"1": "上限", "2": "下限", "3": "上限", "4": "下限"}


def two_day_candidates(rows, as_of, holidays=None):
    """Return ordinary-stock candidates from two consecutive trading-day snapshots."""
    from datetime import date, timedelta
    from .utils import is_business_day, prev_business_day

    end = date.fromisoformat(as_of)
    if not is_business_day(end, holidays):
        raise ValueError("該当銘柄の最終日は東証営業日を指定してください")
    previous = prev_business_day(end, holidays).isoformat()
    upcoming = end + timedelta(days=1)
    while not is_business_day(upcoming, holidays):
        upcoming += timedelta(days=1)
    days = {previous: {}, as_of: {}}
    for row in rows:
        day = row["日付"]
        code = row["コード"].strip().upper()
        side = _STOP_SIDE[row["種別"].strip()]
        if day in days:
            days[day].setdefault(code, set()).add(side)
    return [{"コード": code, "方向": next(iter(sides)), "初日": previous,
             "2日目": as_of, "候補の適用日": upcoming.isoformat()}
            for code, sides in sorted(days[as_of].items())
            if len(sides) == 1 and sides == days[previous].get(code)]


def read_limit_csv(path, columns):
    import csv
    from pathlib import Path

    raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp932")
    reader = csv.DictReader(text.splitlines())
    if set(columns) - set(reader.fieldnames or []):
        raise ValueError(f"CSVに必要な列: {', '.join(columns)}")
    rows = list(reader)
    if any(not row.get(column, "").strip() for row in rows for column in columns):
        raise ValueError("CSVに必須項目が空の行があります")
    return rows


def published_limits(path):
    """Read verified notice values keyed by exact effective date and security code."""
    from datetime import date
    from math import isfinite

    columns = ("適用日", "コード", "基準値段", "ストップ高", "ストップ安")
    result = {}
    for row in read_limit_csv(path, columns):
        key = (date.fromisoformat(row["適用日"]).isoformat(), row["コード"].strip().upper())
        values = {field: float(row[field].replace(",", "")) for field in columns[2:]}
        base, up, down = (values[field] for field in columns[2:])
        if not all(map(isfinite, (base, up, down))) or not 0 < down < base < up:
            raise ValueError(f"告示の値段を確認してください: {key}")
        if key in result and result[key] != values:
            raise ValueError(f"同一日・銘柄の告示が矛盾しています: {key}")
        result[key] = values
    return result

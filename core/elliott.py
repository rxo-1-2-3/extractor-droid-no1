"""エリオット波動の日足候補。終値の反転率でピボットを確定する。"""
import math


def pivots(rows, reversal):
    points = []
    direction = 0
    high = low = extreme = rows[0]
    for point in rows[1:]:
        _, price = point
        if direction == 0:
            if price >= low[1] * (1 + reversal):
                points.append(low)
                extreme, direction = point, 1
            elif price <= high[1] * (1 - reversal):
                points.append(high)
                extreme, direction = point, -1
            if price >= high[1]:
                high = point
            if price <= low[1]:
                low = point
        elif direction == 1:
            if price >= extreme[1]:
                extreme = point
            elif price <= extreme[1] * (1 - reversal):
                points.append(extreme)
                extreme, direction = point, -1
        elif price <= extreme[1]:
            extreme = point
        elif price >= extreme[1] * (1 + reversal):
            points.append(extreme)
            extreme, direction = point, 1
    if direction:
        points.append(extreme)
    return points


def _impulse(points):
    prices = [point[1] for point in points]
    direction = 1 if prices[1] > prices[0] else -1
    a, b, c, d, e, f = [direction * price for price in prices]
    if a < c < b < e < d < f and d - c >= min(b - a, f - e):
        return direction
    return 0


def _candidate(kind, direction, points, labels, provisional, latest):
    if provisional:
        state = "進行中（最終ピボット未確定）"
    elif direction * latest < direction * points[-2][1]:
        state = "完了後の反転を確認"
    else:
        state = "完了候補"
    return {
        "kind": kind, "direction": "上昇" if direction > 0 else "下降",
        "state": state, "waves": list(zip(labels, points)),
    }


def analyze(rows, percent):
    """推進5波と、直後のジグザグ型ABCを候補として返す。"""
    candles = []
    for row in rows:
        price = row.get("close")
        if isinstance(price, (int, float)) and math.isfinite(price) and price > 0:
            candles.append((row["date"], price))
    if len(candles) < 6:
        return []
    points = pivots(candles, percent / 100)
    found = []
    for end in range(len(points) - 1, 4, -1):
        impulse = points[end - 5:end + 1]
        direction = _impulse(impulse)
        if not direction:
            continue
        if end + 3 < len(points):
            abc = points[end:end + 4]
            origin, a, b, c = [direction * point[1] for point in abc]
            if c < a < b < origin:
                found.append(_candidate("ジグザグ修正波", -direction, abc,
                                        "0ABC", end + 3 == len(points) - 1, candles[-1][1]))
        found.append(_candidate("推進5波", direction, impulse, "012345",
                                end == len(points) - 1, candles[-1][1]))
        break
    return found

# -*- coding: utf-8 -*-
"""テクニカル指標の計算（DBの株価から・通信なし）。

features.py は AutoML 用に「調整後終値・リターン・ボラ・移動平均」を出すが、
売買判断に使う RSI・MACD・ボリンジャーバンド・出来高急増は無い。
ここはその穴を埋める。スクリーナー（core/screener.py）と
変化通知（core/alerts.py）の両方から使う。

理念との整合：
  - DBを読むだけ。既存テーブルには一切書かない。外部通信もしない。
  - 計算は素のpandasのみ。追加ライブラリは要らない。
"""
import math

import pandas as pd

# 指標の既定の窓。settings から上書きできるようにはせず、ここを正とする
RSI_PERIOD = 14
MACD_FAST, MACD_SLOW, MACD_SIGNAL = 12, 26, 9
BB_WINDOW, BB_SIGMA = 20, 2.0
VOL_WINDOW = 20                 # 出来高急増の比較に使う平均の窓


def rsi(close, period=RSI_PERIOD):
    """RSI（Wilder法）。0〜100。計算できない区間は NaN。

    Wilder は「最初の period 本は単純平均で種を作り、以降はその種から平滑化」する。
    いきなり指数移動平均にすると値がずれるので、種を明示的に置いてから平滑化する。
    """
    delta = close.diff()
    gain, loss = delta.clip(lower=0), -delta.clip(upper=0)
    if len(close) <= period:
        return pd.Series([float("nan")] * len(close), index=close.index)

    seeded_gain, seeded_loss = gain.astype(float).copy(), loss.astype(float).copy()
    seeded_gain.iloc[:period] = float("nan")
    seeded_loss.iloc[:period] = float("nan")
    seeded_gain.iloc[period] = gain.iloc[1:period + 1].mean()   # 種＝最初のperiod本の単純平均
    seeded_loss.iloc[period] = loss.iloc[1:period + 1].mean()

    avg_gain = seeded_gain.ewm(alpha=1 / period, adjust=False).mean()
    avg_loss = seeded_loss.ewm(alpha=1 / period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, float("nan"))
    out = 100 - (100 / (1 + rs))
    # 下げが一度も無ければ RSI=100（0除算の明示的な扱い）
    return out.mask((avg_loss == 0) & (avg_gain > 0), 100.0)


def macd(close, fast=MACD_FAST, slow=MACD_SLOW, signal=MACD_SIGNAL):
    """MACD。戻り値は (macd線, シグナル線, ヒストグラム)。"""
    ema_fast = close.ewm(span=fast, min_periods=fast, adjust=False).mean()
    ema_slow = close.ewm(span=slow, min_periods=slow, adjust=False).mean()
    line = ema_fast - ema_slow
    sig = line.ewm(span=signal, min_periods=signal, adjust=False).mean()
    return line, sig, line - sig


def bollinger(close, window=BB_WINDOW, sigma=BB_SIGMA):
    """ボリンジャーバンド。戻り値は (中心, 上限, 下限, %B, バンド幅)。
    %B は 0=下限・1=上限。バンド幅は (上限-下限)/中心 で、収縮(スクイーズ)を見る。"""
    mid = close.rolling(window, min_periods=window).mean()
    sd = close.rolling(window, min_periods=window).std(ddof=0)
    upper, lower = mid + sd * sigma, mid - sd * sigma
    width = (upper - lower) / mid.replace(0, pd.NA)
    pct_b = (close - lower) / (upper - lower).replace(0, pd.NA)
    return mid, upper, lower, pct_b, width


def volume_surge(volume, window=VOL_WINDOW):
    """出来高が直近平均の何倍か。3.0 なら平均の3倍。
    当日を含めない平均と比べる（当日の急増で平均が薄まらないように）。"""
    base = volume.shift(1).rolling(window, min_periods=max(3, window // 2)).mean()
    return volume / base.replace(0, pd.NA)


def compute(rows):
    """1銘柄ぶんの日足（古い順）から指標を計算して DataFrame で返す。

    rows: [{date, open, high, low, close, volume, adj_close}, …]
    戻り値の列: date, close, volume, rsi, macd, macd_signal, macd_hist,
                bb_mid, bb_upper, bb_lower, bb_pct_b, bb_width, vol_ratio,
                ma_5, ma_25, ma_75, ret_1, ret_5, ret_20
    """
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows).sort_values("date").reset_index(drop=True)
    # 調整後終値があればそちらを使う（分割をまたぐと素の終値は段差になる）
    close = pd.to_numeric(df.get("adj_close"), errors="coerce")
    raw_close = pd.to_numeric(df.get("close"), errors="coerce")
    close = close.where(close.notna() & (close > 0), raw_close)
    vol = pd.to_numeric(df.get("volume"), errors="coerce")

    out = pd.DataFrame({"date": df["date"], "close": raw_close, "volume": vol})
    out["rsi"] = rsi(close)
    out["macd"], out["macd_signal"], out["macd_hist"] = macd(close)
    out["bb_mid"], out["bb_upper"], out["bb_lower"], out["bb_pct_b"], out["bb_width"] = bollinger(close)
    out["vol_ratio"] = volume_surge(vol)
    for w in (5, 25, 75):
        out[f"ma_{w}"] = close.rolling(w, min_periods=w).mean()
    for h in (1, 5, 20):
        out[f"ret_{h}"] = close.pct_change(h) * 100      # ％
    return out


def latest(rows):
    """最終日の指標だけを dict で返す。データが足りない項目は None。
    スクリーナーが銘柄ごとに1行欲しいときに使う。"""
    df = compute(rows)
    if df.empty:
        return {}
    last = df.iloc[-1]
    result = {}
    for key, value in last.items():
        if key == "date":
            result[key] = value
        elif isinstance(value, (int, float)) and value is not None and math.isfinite(float(value)):
            result[key] = round(float(value), 4)
        else:
            result[key] = None
    # ゴールデンクロス／デッドクロス（前日との位置関係の入れ替わり）
    if len(df) >= 2:
        prev, cur = df.iloc[-2], df.iloc[-1]
        result["macd_cross"] = _cross(prev.get("macd"), prev.get("macd_signal"),
                                      cur.get("macd"), cur.get("macd_signal"))
        result["ma_cross"] = _cross(prev.get("ma_5"), prev.get("ma_25"),
                                    cur.get("ma_5"), cur.get("ma_25"))
    return result


def _cross(prev_a, prev_b, cur_a, cur_b):
    """a が b を上抜けたら "golden"、下抜けたら "dead"、それ以外は None。"""
    vals = [prev_a, prev_b, cur_a, cur_b]
    if any(v is None or (isinstance(v, float) and not math.isfinite(v)) for v in vals):
        return None
    if prev_a <= prev_b and cur_a > cur_b:
        return "golden"
    if prev_a >= prev_b and cur_a < cur_b:
        return "dead"
    return None


# スクリーナーの画面に出す項目の説明（キー → 日本語名・説明）
FIELDS = {
    "close":       ("終値", "最終日の終値"),
    "volume":      ("出来高", "最終日の出来高"),
    "rsi":         ("RSI", f"{RSI_PERIOD}日。30以下で売られすぎ、70以上で買われすぎの目安"),
    "macd":        ("MACD", f"{MACD_FAST}日EMA − {MACD_SLOW}日EMA"),
    "macd_signal": ("MACDシグナル", f"MACDの{MACD_SIGNAL}日EMA"),
    "macd_hist":   ("MACDヒストグラム", "MACD − シグナル。正で上向き"),
    "macd_cross":  ("MACDのクロス", "golden＝上抜け、dead＝下抜け（前日比）"),
    "bb_pct_b":    ("ボリンジャー%B", f"{BB_WINDOW}日±{BB_SIGMA}σ。0で下限、1で上限"),
    "bb_width":    ("バンド幅", "(上限−下限)/中心。小さいほど収縮＝動き出す前の目安"),
    "vol_ratio":   ("出来高倍率", f"直近{VOL_WINDOW}日平均の何倍か。3なら3倍"),
    "ma_5":        ("5日移動平均", "終値の5日平均"),
    "ma_25":       ("25日移動平均", "終値の25日平均"),
    "ma_75":       ("75日移動平均", "終値の75日平均"),
    "ma_cross":    ("移動平均のクロス", "5日線が25日線を golden＝上抜け、dead＝下抜け"),
    "ret_1":       ("前日比(%)", "1日のリターン"),
    "ret_5":       ("5日リターン(%)", "5営業日のリターン"),
    "ret_20":      ("20日リターン(%)", "20営業日のリターン"),
}

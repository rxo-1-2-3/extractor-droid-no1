# -*- coding: utf-8 -*-
"""フィボナッチ・リトレースメント抽出（BULKモード fibo）。

やること：
  銘柄ごとに「スイング高値／スイング安値」からフィボナッチ水準
  （23.6% / 38.2% / 50% / 61.8% / 78.6%）を計算し、現在値がどれかの
  水準の±許容幅（既定0.5%）以内にある銘柄＝「フィボが効いている」を抽出する。

入力（opts。settings.json か /api/start の options に直接書く・DEFAULT_SETTINGS非登録）：
  fibo_json_path  : 保存したInvesting.comキャプチャJSON（推奨）。
                    各銘柄の symbol/name/last/high/low/changeOneMonth/changeOneYear が入った quote を再帰で拾う。
  fibo_tolerance  : 許容幅(%)。既定 0.5。現在値が水準±許容幅%以内なら「効いている」判定
  fibo_timeframe  : "intraday"(既定・当日high/low) / "month"(1ヶ月換算) / "year"(1年換算)
  fibo_min_range  : スイング幅の最小比率(%)。既定 0.5。レンジが小さすぎる銘柄は除外（ノイズ防止）

理念との整合：
  - 外部通信しない（保存JSONを読むだけ）。1リクエスト換算＝0。
  - 既存のprices/margins/indicators 等に一切書かない（出力xlsxのみ）。
  - 原本（取り込んだJSON）は core.bulk._save_raw で保存（既存を上書きしない）。
"""
import json
import os

import pandas as pd

# フィボナッチ・リトレースメント比率（上昇スイングで高値→安値へ戻る割合）
FIB_RATIOS = [0.236, 0.382, 0.5, 0.618, 0.786]
FIB_LABELS = ["23.6%", "38.2%", "50.0%", "61.8%", "78.6%"]

# 当モードの英語→日本語（既存の併記方針に沿う）
FIELD_JP = {
    "symbol": "証券コード", "name": "銘柄名", "last": "現在値",
    "high": "当日高値", "low": "当日安値",
    "swing_high": "スイング高値", "swing_low": "スイング安値",
    "range_pct": "スイング幅(%)", "position_pct": "レンジ内位置(%)",
    "nearest_label": "最近接水準", "nearest_price": "最近接水準の価格",
    "distance_pct": "最近接水準との距離(%)",
    "within_tolerance": "許容幅以内", "trend": "スイングの向き",
    "changeOneDayPercent": "前日比(%)", "changeOneMonth": "1ヶ月騰落(%)",
    "changeOneYear": "1年騰落(%)", "timeframe": "スイング範囲",
    "fib_000": "0% (安値)", "fib_236": "23.6%水準", "fib_382": "38.2%水準",
    "fib_500": "50.0%水準", "fib_618": "61.8%水準", "fib_786": "78.6%水準",
    "fib_1000": "100% (高値)",
}


# ── 入力JSONから quote を拾う ─────────────────────────────────────────────
def _as_float(v):
    """数値 or 数字文字列 → float。カンマ・空白を除去。読めなければ None。"""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).replace(",", "").replace(" ", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def _as_name(v):
    """銘柄名が文字列でも dict({label|title|name}) でも、表示用の文字列を返す。"""
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    if isinstance(v, dict):
        for k in ("label", "title", "name"):
            s = v.get(k)
            if isinstance(s, str) and s:
                return s
    return str(v)


def extract_quotes(data):
    """Investing.comキャプチャ形式のdict/list から、quote 相当のオブジェクトを再帰で拾う。
    quote の条件：symbol が有り、last/high/low が揃っている。重複はid or symbol+name で1件化。"""
    seen, out = set(), []

    def walk(o):
        if isinstance(o, dict):
            if ("symbol" in o and "last" in o and "high" in o and "low" in o):
                key = str(o.get("id") or (str(o.get("symbol")) + "|" + str(o.get("name"))))
                if key not in seen:
                    seen.add(key)
                    out.append(o)
                return                                     # quoteの中はこれ以上潜らない
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(data)
    return out


# ── フィボナッチ水準の計算 ─────────────────────────────────────────────
def _swing(quote, timeframe):
    """銘柄とスイング範囲 → (high, low, trend)。
    intraday: 当日のhigh/low。
    month/year: 「現在値・1ヶ月前推定・1年前推定」の3点のmin/maxをスイングとする。
      1ヶ月前=last/(1+chM/100)、1年前=last/(1+chY/100)。2点サンプリングだと last が必ず
      端点になりフィボ判定の意味がないため、3点にすることで途中の反転をレンジに乗せる。"""
    last = _as_float(quote.get("last"))
    if last is None:
        return None, None, ""
    if timeframe == "intraday":
        hi, lo = _as_float(quote.get("high")), _as_float(quote.get("low"))
    else:
        # month/year ともに 現在/1M/1Y の3点を使う。
        # year はこの3点から最大・最小を取ることで約1年のレンジを近似する。
        # month は 現在+1M の 2点だと last が必ず端点になり判定不能なので、1Yも補助に入れる。
        points = [last]
        for pct_key in ("changeOneMonth", "changeOneYear"):
            pct = _as_float(quote.get(pct_key))
            if pct is None:
                continue
            denom = 1 + pct / 100.0
            if denom:
                points.append(last / denom)
        if len(points) < 2:
            return None, None, ""
        hi, lo = max(points), min(points)
    if hi is None or lo is None or hi <= lo:
        return None, None, ""
    trend = "上昇" if last >= (hi + lo) / 2 else "下降"
    return hi, lo, trend


def fib_levels(high, low):
    """スイング高値・安値 → {ラベル: 価格} 。値の大きい順に並べる（高値→安値）。"""
    if high is None or low is None or high <= low:
        return {}
    span = high - low
    d = {"0% (高値)": high}
    for r, lab in zip(FIB_RATIOS, FIB_LABELS):
        d[lab] = high - span * r                           # 高値から比率分だけ下げた位置
    d["100% (安値)"] = low
    return d


def nearest_level(price, levels, fibo_only=False):
    """現在値 price に最も近い水準 → (ラベル, 価格, 距離%)。
    fibo_only=True なら 23.6〜78.6% の5水準のみを対象にする（端点 0%/100% は除外）。"""
    if price is None or not levels:
        return "", None, None
    pool = levels.items()
    if fibo_only:
        pool = [(k, v) for k, v in levels.items() if k in FIB_LABELS]
        if not pool:
            return "", None, None
    best = min(pool, key=lambda kv: abs(kv[1] - price))
    lab, lv = best
    dist_pct = abs(lv - price) / price * 100.0 if price else None
    return lab, lv, dist_pct


# ── 1銘柄→1行 ─────────────────────────────────────────────
def analyze_quote(q, timeframe="intraday", tolerance=0.5, min_range=0.5):
    """quote 1件 → 分析結果 1行(dict)。計算不能なら空dict。"""
    last = _as_float(q.get("last"))
    hi, lo, trend = _swing(q, timeframe)
    if last is None or hi is None or lo is None:
        return {}
    range_pct = (hi - lo) / last * 100.0 if last else 0
    if range_pct < min_range:                              # レンジが細すぎる＝判定の信頼度低い
        return {}
    pos_pct = (last - lo) / (hi - lo) * 100.0 if hi > lo else None
    levels = fib_levels(hi, lo)
    # 表示用：最も近い水準（端点含む・現在値がどの位置にあるかを示す）
    lab_all, lv_all, dist_all = nearest_level(last, levels, fibo_only=False)
    # 判定用：5水準の中で最も近いもの。端点ちょうどの銘柄を誤ヒットさせない
    lab_f, lv_f, dist_f = nearest_level(last, levels, fibo_only=True)
    lab, lv, dist = (lab_f, lv_f, dist_f) if lab_f else (lab_all, lv_all, dist_all)
    within = (lab in FIB_LABELS and dist is not None and dist <= tolerance)
    row = {
        "証券コード": q.get("symbol"), "銘柄名": _as_name(q.get("name")),
        "現在値": last, "当日高値": _as_float(q.get("high")), "当日安値": _as_float(q.get("low")),
        "スイング範囲": {"intraday": "当日", "month": "1ヶ月", "year": "1年"}.get(timeframe, timeframe),
        "スイング高値": hi, "スイング安値": lo, "スイングの向き": trend,
        "スイング幅(%)": round(range_pct, 3),
        "レンジ内位置(%)": round(pos_pct, 2) if pos_pct is not None else None,
        "最近接水準": lab, "最近接水準の価格": round(lv, 4) if lv is not None else None,
        "最近接水準との距離(%)": round(dist, 4) if dist is not None else None,
        "現在地(表示)": lab_all,
        "許容幅以内": within,
        "前日比(%)": _as_float(q.get("changeOneDayPercent")) or _as_float(q.get("changePercent")),
        "1ヶ月騰落(%)": _as_float(q.get("changeOneMonth")),
        "1年騰落(%)": _as_float(q.get("changeOneYear")),
    }
    # 水準そのものも列に展開（英+日併記ヘッダ）
    key_map = {"0% (高値)": "0% (高値=100%水準)", "23.6%": "23.6%水準",
               "38.2%": "38.2%水準", "50.0%": "50.0%水準",
               "61.8%": "61.8%水準", "78.6%": "78.6%水準",
               "100% (安値)": "100% (安値=0%水準)"}
    for k, v in levels.items():
        row[key_map.get(k, k)] = round(v, 4)
    return row


# ── BULKエントリポイント ─────────────────────────────────────────────
def build_sheets(quotes, timeframe="intraday", tolerance=0.5, min_range=0.5):
    """quote一覧 → {シート名: DataFrame}。
    "効いている銘柄"（許容幅以内）、"全銘柄一覧"、"水準表"の3シート。"""
    rows = [analyze_quote(q, timeframe, tolerance, min_range) for q in quotes]
    rows = [r for r in rows if r]
    df_all = pd.DataFrame(rows)
    df_hit = df_all[df_all["許容幅以内"]].copy() if not df_all.empty else df_all.copy()
    if not df_hit.empty:
        df_hit = df_hit.sort_values(["最近接水準との距離(%)", "証券コード"]).reset_index(drop=True)
    # 水準の説明表（人が読む用）
    desc = pd.DataFrame([
        {"水準": "0%", "意味": "スイング高値そのもの（上昇スイングの到達点）"},
        {"水準": "23.6%", "意味": "軽い押し目。短期の反発ゾーン"},
        {"水準": "38.2%", "意味": "一般的な押し目の浅い目安"},
        {"水準": "50.0%", "意味": "厳密にはフィボ数ではないが、半値押し／戻しとして広く使われる節目"},
        {"水準": "61.8%", "意味": "黄金比。深押し後の反発ゾーンとして最重要視される"},
        {"水準": "78.6%", "意味": "さらに深い戻り。ここを割ると上昇スイングは否定されやすい"},
        {"水準": "100%", "意味": "スイング安値そのもの（反発の最終防衛線）"},
    ])
    sheets = {"効いている銘柄": df_hit, "全銘柄一覧": df_all, "水準の意味": desc}
    return sheets


def fetch_fibo(job):
    """BULKモード fibo の本体。保存JSON(Investing.comキャプチャ)を読んで水準判定する。"""
    opts = getattr(job, "opts", {}) or {}
    json_path = (opts.get("fibo_json_path") or "").strip()
    try:
        tolerance = float(opts.get("fibo_tolerance") or 0.5)
    except (TypeError, ValueError):
        tolerance = 0.5
    timeframe = (opts.get("fibo_timeframe") or "intraday").strip()
    if timeframe not in ("intraday", "month", "year"):
        timeframe = "intraday"
    try:
        min_range = float(opts.get("fibo_min_range") or 0.5)
    except (TypeError, ValueError):
        min_range = 0.5

    if not json_path:
        job.log("error", "フィボナッチ抽出には fibo_json_path（Investing.com保存JSON）が必要です。")
        return {"案内": pd.DataFrame([
            {"手順": "推奨：保存JSON取り込み",
             "やり方": "Investing.comの銘柄一覧ページで Network または DOM から保存した JSON を用意し、そのパスを fibo_json_path に設定して再実行"},
            {"手順": "範囲切替", "やり方": "fibo_timeframe = intraday(既定) / month / year"},
            {"手順": "許容幅", "やり方": "fibo_tolerance = 0.5 (%)。小さくするほど厳しく判定"},
            {"手順": "最小レンジ", "やり方": "fibo_min_range = 0.5 (%)。小さすぎる値動きはノイズとして除外"},
        ])}
    if not os.path.isfile(json_path):
        job.log("error", f"保存JSONが見つかりません: {json_path}")
        return {"案内": pd.DataFrame([{"必要": "fibo_json_path のパスが存在しません", "指定値": json_path}])}

    job.log("info", f"保存JSONから取り込みます: {json_path}")
    raw = open(json_path, "rb").read()
    try:
        data = json.loads(raw)
    except Exception as e:
        job.log("error", f"JSONの解析に失敗しました: {e}")
        return {"案内": pd.DataFrame([{"エラー": f"JSONとして読めません: {str(e)[:200]}"}])}

    # 原本を保存（既存を上書きしない）
    try:
        from .bulk import _save_raw
        _save_raw("fibo", timeframe, ".json", raw, 0)
    except Exception as e:
        job.log("warn", f"原本の保存に失敗（処理は続行）: {e}")

    quotes = extract_quotes(data)
    job.log("info", f"銘柄 quote を {len(quotes)} 件抽出しました（スイング範囲={timeframe} / 許容幅={tolerance}% / 最小レンジ={min_range}%）")
    sheets = build_sheets(quotes, timeframe=timeframe, tolerance=tolerance, min_range=min_range)
    total = 0
    for name, df in sheets.items():
        n = len(df)
        total += n
        job.log("success", f"{name} — {n} 行")
    job.rows = total
    return sheets

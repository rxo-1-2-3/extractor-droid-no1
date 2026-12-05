# -*- coding: utf-8 -*-
"""フィボナッチ・リトレースメント抽出（BULKモード fibo）。

やること：
  銘柄ごとに「スイング高値／スイング安値」からフィボナッチ水準
  （23.6% / 38.2% / 50% / 61.8% / 78.6%）を計算し、現在値がどれかの
  水準の±許容幅（既定0.5%）以内にある銘柄＝「フィボが効いている」を抽出する。

対応する市場（Investing.comの保存JSONを「市場区分付き」で複数まとめて渡せる）：
  JP株 / 米株 / FX（為替）/ 先物 / ETF / 仮想通貨 など。構造は共通
  （quote: symbol/name/last/high/low と、あれば changeOneMonth / changeOneYear）。

入力（opts。settings.json か /api/start の options に直接書く・DEFAULT_SETTINGS非登録）：
  fibo_sources    : 複数ソース指定（改行区切り。各行は `ラベル=パス` もしくは `パス`）。
                    例：
                      JP株=/path/jp_investing.json
                      米株=/path/us_investing.json
                      FX=/path/fx_investing.json
                      先物=/path/futures_investing.json
                      ETF=/path/etfs_investing.json
                      仮想通貨=/path/crypto_investing.json
  fibo_json_path  : 単一ソース（従来互換）。fibo_sources が空のときに使う。ラベルは「銘柄」
  fibo_tolerance  : 許容幅(%)。既定 0.5。現在値が水準±許容幅%以内なら「効いている」判定
  fibo_timeframe  : "intraday"(既定・当日high/low) / "month"(1ヶ月換算) / "year"(1年換算)
  fibo_min_range  : スイング幅の最小比率(%)。既定 0.5。レンジが小さすぎる銘柄は除外（ノイズ防止）
  fibo_ratios     : 判定に使う比率をカンマ区切りで上書き（例 "0.236,0.382,0.5,0.618,0.786"）
                    既定は FIB_RATIOS。数値を変えると当たる銘柄も変わる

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


def _ratios_to_labels(ratios):
    """比率のlistから、対応するラベルlistを作る。例: 0.618 → '61.8%'。"""
    return [f"{r * 100:.1f}%" for r in ratios]


def parse_ratios(spec, default=None):
    """'0.236,0.382,0.5,0.618,0.786' 形式 → [0.236, ...]。読めなければ default。
    0〜1の範囲外や数値でない項目は除外。1つも拾えなければ default を返す。"""
    if spec is None or str(spec).strip() == "":
        return list(default or FIB_RATIOS)
    out = []
    for tok in str(spec).replace(";", ",").split(","):
        tok = tok.strip().rstrip("%")
        if not tok:
            continue
        try:
            v = float(tok)
        except ValueError:
            continue
        if v > 1:                      # 23.6 のような%表記も許容
            v = v / 100.0
        if 0 < v < 1:
            out.append(round(v, 6))
    out = sorted(set(out)) if out else list(default or FIB_RATIOS)
    return out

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


# ── 書き出しファイルからの取り込み ───────────────────────────────────────
# 書き出しの形式は取得元によって名前が違う（code/symbol、value/last など）。
# 名前の違いを吸収しつつ、計算に使えない行は捨て、捨てた数を必ず返す（理念3）。
_QUOTE_FIELDS = {
    "symbol": ("symbol", "code", "ticker", "銘柄コード", "コード"),
    "last": ("last", "value", "price", "close", "現在値", "終値"),
    "high": ("high", "dayHigh", "高値"),
    "low": ("low", "dayLow", "安値"),
}


def _pick_field(record, names):
    for name in names:
        if name in record and record[name] not in (None, ""):
            return record[name]
    return None


def _as_number(value):
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None


def quote_inputs(data):
    """書き出した JSON から、フィボナッチ計算に使える銘柄だけを取り出す。

    返り値は (使える quote のリスト, 捨てた件数)。
    現在値・高値・安値のどれかが欠けている行と、高値が安値を下回っていて
    辻褄が合わない行は捨てる。捨てた件数を返すので、黙って減らない。"""
    usable, rejected, seen = [], 0, set()

    def walk(node):
        nonlocal rejected
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, dict):
            return
        symbol = _pick_field(node, _QUOTE_FIELDS["symbol"])
        prices = {key: _as_number(_pick_field(node, names))
                  for key, names in _QUOTE_FIELDS.items() if key != "symbol"}
        if symbol is None or all(v is None for v in prices.values()):
            for value in node.values():                    # まだ入れ物の階層
                walk(value)
            return
        key = str(symbol)
        if key in seen:
            return
        seen.add(key)
        if any(prices[name] is None for name in ("last", "high", "low")):
            rejected += 1                                  # 値が足りない
            return
        if prices["high"] < prices["low"]:
            rejected += 1                                  # 高値と安値が逆
            return
        usable.append({**node, "symbol": key, "last": prices["last"],
                       "high": prices["high"], "low": prices["low"]})

    walk(data)
    return usable, rejected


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


def fib_levels(high, low, ratios=None):
    """スイング高値・安値 → {ラベル: 価格} 。値の大きい順に並べる（高値→安値）。
    ratios を指定すると判定に使う比率を差し替えられる（例：0.236,0.382,0.5,0.618,0.786）。"""
    if high is None or low is None or high <= low:
        return {}
    span = high - low
    ratios = sorted(ratios or FIB_RATIOS)
    labels = _ratios_to_labels(ratios)
    d = {"0% (高値)": high}
    for r, lab in zip(ratios, labels):
        d[lab] = high - span * r                           # 高値から比率分だけ下げた位置
    d["100% (安値)"] = low
    return d


def nearest_level(price, levels, fibo_labels=None):
    """現在値 price に最も近い水準 → (ラベル, 価格, 距離%)。
    fibo_labels が渡されたら、そのラベル集合の中でだけ探す（端点 0%/100% を除外する用）。"""
    if price is None or not levels:
        return "", None, None
    pool = list(levels.items())
    if fibo_labels is not None:
        pool = [(k, v) for k, v in pool if k in fibo_labels]
        if not pool:
            return "", None, None
    best = min(pool, key=lambda kv: abs(kv[1] - price))
    lab, lv = best
    dist_pct = abs(lv - price) / price * 100.0 if price else None
    return lab, lv, dist_pct


# ── 1銘柄→1行 ─────────────────────────────────────────────
def analyze_quote(q, timeframe="intraday", tolerance=0.5, min_range=0.5,
                  ratios=None, asset_class=""):
    """quote 1件 → 分析結果 1行(dict)。計算不能なら空dict。
    ratios を渡すと判定に使うフィボ比率を差し替えられる（数値を変えると当たる銘柄も変わる）。
    asset_class は出力の「市場区分」列に入る（例：JP株 / 米株 / FX / 先物 / ETF / 仮想通貨）。"""
    last = _as_float(q.get("last"))
    hi, lo, trend = _swing(q, timeframe)
    if last is None or hi is None or lo is None:
        return {}
    range_pct = (hi - lo) / last * 100.0 if last else 0
    if range_pct < min_range:                              # レンジが細すぎる＝判定の信頼度低い
        return {}
    pos_pct = (last - lo) / (hi - lo) * 100.0 if hi > lo else None
    ratios = sorted(ratios or FIB_RATIOS)
    fibo_labels = set(_ratios_to_labels(ratios))
    levels = fib_levels(hi, lo, ratios)
    # 表示用：最も近い水準（端点含む・現在値がどの位置にあるかを示す）
    lab_all, lv_all, dist_all = nearest_level(last, levels, fibo_labels=None)
    # 判定用：フィボ水準の中で最も近いもの。端点ちょうどの銘柄を誤ヒットさせない
    lab_f, lv_f, dist_f = nearest_level(last, levels, fibo_labels=fibo_labels)
    lab, lv, dist = (lab_f, lv_f, dist_f) if lab_f else (lab_all, lv_all, dist_all)
    within = (lab in fibo_labels and dist is not None and dist <= tolerance)
    row = {
        "市場区分": asset_class or "",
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
    # 水準そのものも列に展開（ラベル+水準 の形で統一）
    for k, v in levels.items():
        col = "0% (高値=100%水準)" if k == "0% (高値)" else (
              "100% (安値=0%水準)" if k == "100% (安値)" else f"{k}水準")
        row[col] = round(v, 4)
    return row


# ── BULKエントリポイント ─────────────────────────────────────────────
def build_sheets(quotes_or_sources, timeframe="intraday", tolerance=0.5, min_range=0.5,
                 ratios=None):
    """複数ソースから分析結果を作る。
    quotes_or_sources は次のどちらでも可：
      - [{"asset_class": "JP株", "quotes": [...]}, {"asset_class": "FX", "quotes": [...]}]
      - 単一のquote list（市場区分は "銘柄"）
    戻り: {"効いている銘柄", "全銘柄一覧", "市場別サマリ", "水準の意味"} の4シート。"""
    sources = _coerce_sources(quotes_or_sources)
    rows = []
    for s in sources:
        for q in s.get("quotes", []):
            r = analyze_quote(q, timeframe, tolerance, min_range,
                              ratios=ratios, asset_class=s.get("asset_class", ""))
            if r:
                rows.append(r)
    df_all = pd.DataFrame(rows)
    df_hit = df_all[df_all["許容幅以内"]].copy() if not df_all.empty else df_all.copy()
    if not df_hit.empty:
        df_hit = df_hit.sort_values(["市場区分", "最近接水準との距離(%)", "証券コード"]).reset_index(drop=True)
    # 市場別の件数サマリ
    if not df_all.empty:
        g = df_all.groupby("市場区分", dropna=False)
        summary = pd.DataFrame({
            "全銘柄数": g.size(),
            "効いている銘柄数": g["許容幅以内"].sum(),
        }).reset_index()
        summary["的中率(%)"] = (summary["効いている銘柄数"] / summary["全銘柄数"] * 100).round(2)
    else:
        summary = pd.DataFrame(columns=["市場区分", "全銘柄数", "効いている銘柄数", "的中率(%)"])
    # 水準の説明表（人が読む用）。判定に使う比率を反映。
    r_list = sorted(ratios or FIB_RATIOS)
    desc_rows = [{"水準": "0%", "意味": "スイング高値そのもの（上昇スイングの到達点）"}]
    meanings = {0.236: "軽い押し目。短期の反発ゾーン",
                0.382: "一般的な押し目の浅い目安",
                0.5:   "厳密にはフィボ数ではないが、半値押し／戻しとして広く使われる節目",
                0.618: "黄金比。深押し後の反発ゾーンとして最重要視される",
                0.786: "さらに深い戻り。ここを割ると上昇スイングは否定されやすい"}
    for r in r_list:
        desc_rows.append({"水準": f"{r * 100:.1f}%",
                          "意味": meanings.get(round(r, 3), "カスタム比率")})
    desc_rows.append({"水準": "100%", "意味": "スイング安値そのもの（反発の最終防衛線）"})
    sheets = {"効いている銘柄": df_hit, "全銘柄一覧": df_all,
              "市場別サマリ": summary, "水準の意味": pd.DataFrame(desc_rows)}
    return sheets


def _coerce_sources(obj):
    """build_sheets の入力を {asset_class, quotes} のlistに正規化する。"""
    if isinstance(obj, list) and obj and isinstance(obj[0], dict) and "quotes" in obj[0]:
        return obj                                         # 既に正規化済み
    return [{"asset_class": "銘柄", "quotes": obj or []}]


def parse_sources_spec(spec):
    """fibo_sources の文字列 → [{"asset_class": ラベル, "path": パス}, ...]
    改行またはセミコロン区切り、各行は `ラベル=パス` もしくは `パス` のみ（ラベルは "銘柄"）。"""
    out = []
    if not spec:
        return out
    for line in str(spec).replace(";", "\n").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            label, path = line.split("=", 1)
            label, path = label.strip(), path.strip()
        else:
            label, path = "銘柄", line
        if path:
            out.append({"asset_class": label or "銘柄", "path": path})
    return out


def load_sources(sources_spec, fallback_path=""):
    """fibo_sources のパース結果に沿って各JSONを読み、[{asset_class, quotes, path}] を返す。
    読めなかったパスは errors に積む。fallback_path は fibo_json_path 用。"""
    out, errors = [], []
    entries = parse_sources_spec(sources_spec)
    if not entries and fallback_path:
        entries = [{"asset_class": "銘柄", "path": fallback_path}]
    for e in entries:
        p = e["path"]
        if not os.path.isfile(p):
            errors.append({"市場区分": e["asset_class"], "パス": p, "エラー": "ファイルが存在しません"})
            continue
        try:
            data = json.loads(open(p, "rb").read())
        except Exception as ex:
            errors.append({"市場区分": e["asset_class"], "パス": p,
                           "エラー": f"JSON解析失敗: {str(ex)[:160]}"})
            continue
        quotes = extract_quotes(data)
        out.append({"asset_class": e["asset_class"], "quotes": quotes, "path": p})
    return out, errors


_ASSET_CLASS_HINTS = [
    ("JP株", "jp.investing.com / equities 系。日本株一覧"),
    ("米株", "www.investing.com/equities 系。米国株一覧"),
    ("FX", "www.investing.com/currencies 系。為替（主要・クロス・新興国）"),
    ("先物", "www.investing.com/commodities・/indices の先物"),
    ("ETF", "www.investing.com/etfs 系。米国・海外・国内ETF"),
    ("仮想通貨", "www.investing.com/crypto 系。ビットコイン等"),
]


def fetch_fibo(job):
    """BULKモード fibo の本体。保存JSON(Investing.comキャプチャ)を読んで水準判定する。"""
    opts = getattr(job, "opts", {}) or {}
    sources_spec = opts.get("fibo_sources") or ""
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
    ratios = parse_ratios(opts.get("fibo_ratios"), default=FIB_RATIOS)

    if not sources_spec and not json_path:
        job.log("error", "フィボナッチ抽出には fibo_sources か fibo_json_path（Investing.com保存JSON）が必要です。")
        return {"案内": pd.DataFrame([
            {"手順": "推奨：複数市場をまとめて取り込み",
             "やり方": "fibo_sources に次のような行を並べる（改行区切り）：\n"
                      "JP株=/path/jp.json\n米株=/path/us.json\nFX=/path/fx.json\n"
                      "先物=/path/futures.json\nETF=/path/etfs.json\n仮想通貨=/path/crypto.json"},
            {"手順": "単一ソース（従来互換）", "やり方": "fibo_json_path に1つのJSONのパスを入れる（ラベルは『銘柄』）"},
            {"手順": "範囲切替", "やり方": "fibo_timeframe = intraday(既定) / month / year"},
            {"手順": "許容幅", "やり方": "fibo_tolerance = 0.5 (%)。小さくするほど厳しく判定"},
            {"手順": "最小レンジ", "やり方": "fibo_min_range = 0.5 (%)。小さすぎる値動きはノイズとして除外"},
            {"手順": "比率変更", "やり方": "fibo_ratios = '0.236,0.382,0.5,0.618,0.786' のように比率をカンマ区切りで指定。数値を変えると当たる銘柄も変わる"},
            *[{"手順": f"市場ヒント：{a}", "やり方": h} for a, h in _ASSET_CLASS_HINTS],
        ])}

    loaded, errors = load_sources(sources_spec, fallback_path=json_path)
    for e in errors:
        job.log("error", f"[{e['市場区分']}] {e['パス']} : {e['エラー']}")

    if not loaded:
        return {"案内": pd.DataFrame([{"エラー": "読み込めたソースがありません。パスを確認してください"}] + errors)}

    # 原本を保存（既存を上書きしない）
    for s in loaded:
        try:
            raw = open(s["path"], "rb").read()
            from .bulk import _save_raw
            _save_raw("fibo", f"{s['asset_class']}_{timeframe}", ".json", raw, 0)
        except Exception as e:
            job.log("warn", f"原本の保存に失敗（処理は続行・{s['asset_class']}）: {e}")
        job.log("info", f"[{s['asset_class']}] quote {len(s['quotes'])} 件（{s['path']}）")

    job.log("info", f"分析：スイング範囲={timeframe} / 許容幅={tolerance}% / 最小レンジ={min_range}% / "
                    f"比率={[round(r,3) for r in ratios]}")
    sheets = build_sheets(loaded, timeframe=timeframe, tolerance=tolerance,
                          min_range=min_range, ratios=ratios)
    total = 0
    for name, df in sheets.items():
        n = len(df)
        total += n
        job.log("success", f"{name} — {n} 行")
    job.rows = total
    return sheets

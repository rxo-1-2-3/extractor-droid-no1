# -*- coding: utf-8 -*-
"""銘柄スクリーナー（自前DBに数値条件をかけて絞る・通信なし）。

tvscan は TradingView の外部スクリーナーで、こちらは「自分が集めたDB」に対して
条件をかける。prices / margins / indicators / stocks を横断し、
techind.py の指標（RSI・MACD・ボリンジャー・出来高倍率）も条件に使える。

理念との整合：
  - DBを読むだけ。既存テーブルには書かない。外部通信なし。
  - 条件はサーバ側で評価する（画面を書き換えても抜けられない）。
"""
import json
import math

from . import store, techind

# 条件に使える項目。キー → (日本語名, 説明, どこから来るか)
#   price  … 日足から techind が計算
#   margin … 信用残（margins）
#   ind    … 指標（indicators の payload。JPXクオート等が入れる）
#   stock  … 銘柄マスター（文字列の絞り込み用）
FIELDS = {
    # ── 株価・テクニカル ──
    "close":       ("終値", "最終日の終値", "price"),
    "volume":      ("出来高", "最終日の出来高", "price"),
    "vol_ratio":   ("出来高倍率", "直近20日平均の何倍か。3なら3倍", "price"),
    "rsi":         ("RSI", "14日。30以下で売られすぎ、70以上で買われすぎの目安", "price"),
    "macd_hist":   ("MACDヒストグラム", "MACD−シグナル。正で上向き", "price"),
    "bb_pct_b":    ("ボリンジャー%B", "0で下限、1で上限。1超えは上限を突破", "price"),
    "bb_width":    ("バンド幅", "小さいほど収縮＝動き出す前の目安", "price"),
    "ret_1":       ("前日比(%)", "1日のリターン", "price"),
    "ret_5":       ("5日リターン(%)", "5営業日のリターン", "price"),
    "ret_20":      ("20日リターン(%)", "20営業日のリターン", "price"),
    "ma_5":        ("5日移動平均", "終値の5日平均", "price"),
    "ma_25":       ("25日移動平均", "終値の25日平均", "price"),
    "ma_75":       ("75日移動平均", "終値の75日平均", "price"),
    # ── 信用残 ──
    "margin_buy":  ("信用買残", "直近の買い残", "margin"),
    "margin_sell": ("信用売残", "直近の売り残", "margin"),
    "margin_ratio": ("信用倍率", "買残÷売残。1未満は売り長", "margin"),
    "margin_buy_wow": ("買残の増減", "前週比", "margin"),
    "margin_sell_wow": ("売残の増減", "前週比", "margin"),
    # ── 指標 ──
    "per":         ("PER", "株価収益率", "ind"),
    "pbr":         ("PBR", "株価純資産倍率", "ind"),
    "roe":         ("ROE", "自己資本利益率", "ind"),
    "yield":       ("配当利回り", "％", "ind"),
    "market_cap":  ("時価総額", "", "ind"),
}

# 文字列で絞る項目（銘柄マスター）
TEXT_FIELDS = {
    "market": ("市場区分", "プライム／スタンダード／グロース等"),
    "sector33": ("33業種", ""),
    "sector17": ("17業種", ""),
    "scale": ("規模区分", "TOPIX Core30 等"),
    "name": ("銘柄名", "部分一致"),
}

# クロス条件（文字列の一致で見る）
CROSS_FIELDS = {
    "macd_cross": ("MACDのクロス", "golden＝上抜け／dead＝下抜け"),
    "ma_cross":   ("移動平均のクロス", "5日線が25日線を golden／dead"),
}

OPS = {
    ">": "より大きい", ">=": "以上", "<": "より小さい", "<=": "以下",
    "==": "と等しい", "!=": "と等しくない", "contains": "を含む",
}

# 指標payloadのキーは取得元でばらつくので、ここで吸収する
_IND_ALIASES = {
    "per": ["PER", "per", "ＰＥＲ", "per_ttm", "price_earnings_ttm"],
    "pbr": ["PBR", "pbr", "ＰＢＲ", "price_book_fq"],
    "roe": ["ROE", "roe", "ＲＯＥ"],
    "yield": ["配当利回り", "yield", "dividend_yield", "dividends_yield_current"],
    "market_cap": ["時価総額", "market_cap", "market_cap_basic"],
}


def _num(value):
    """数字に見えるものを float にする。カンマ・％・全角も拾う。読めなければ None。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(float(value)) else None
    text = str(value).strip().replace(",", "").replace("％", "").replace("%", "")
    text = text.translate(str.maketrans("０１２３４５６７８９．－", "0123456789.-"))
    if text in ("", "-", "—", "―", "N/A", "na"):
        return None
    try:
        out = float(text)
    except ValueError:
        return None
    return out if math.isfinite(out) else None


def _pick_indicator(payload, key):
    """指標payloadから、別名も見て値を取り出す。"""
    for alias in _IND_ALIASES.get(key, [key]):
        if alias in payload:
            got = _num(payload[alias])
            if got is not None:
                return got
    return None


def _passes(value, op, target):
    """1つの条件を判定する。値が無い銘柄は常に不一致（勝手に通さない）。"""
    if value is None:
        return False
    if op == "contains":
        return str(target).strip() != "" and str(target) in str(value)
    if op in ("==", "!="):
        # 数値どうしなら数値で、そうでなければ文字列で比べる
        a, b = _num(value), _num(target)
        same = (a == b) if (a is not None and b is not None) else (str(value) == str(target))
        return same if op == "==" else not same
    a, b = _num(value), _num(target)
    if a is None or b is None:
        return False
    return {">" : a > b, ">=": a >= b, "<" : a < b, "<=": a <= b}[op]


def build_rows(codes=None, lookback=260):
    """銘柄ごとに「条件判定に使う1行」を組み立てる。

    lookback は指標計算に使う日足の本数（75日移動平均とRSIに足りる長さ）。
    戻り値: {code: {項目: 値}}
    """
    # 1) 銘柄マスター（store.stock_attrs は日本語キーで返す）
    rows = {}
    for code, attrs in store.stock_attrs(codes).items():
        code = str(code).strip()
        if not code:
            continue
        rows[code] = {
            "code": code, "name": attrs.get("銘柄名"), "market": attrs.get("市場区分"),
            "sector33": attrs.get("33業種"), "sector17": attrs.get("17業種"),
            "scale": attrs.get("規模区分"),
        }

    # 2) 日足からテクニカルを計算（銘柄ごとにまとめてから渡す）
    by_code = {}
    for p in store.fetch_prices(list(rows) or None):
        by_code.setdefault(p["code"], []).append(p)
    for code, prices in by_code.items():
        if code not in rows:
            continue
        rows[code].update(techind.latest(prices[-lookback:]))

    # 3) 信用残（銘柄ごとの最新1件）
    latest_margin = {}
    for m in store.fetch_margins(list(rows) or None):
        latest_margin[m["code"]] = m          # 日付順なので最後が最新
    for code, m in latest_margin.items():
        if code not in rows:
            continue
        buy, sell = _num(m.get("buy")), _num(m.get("sell"))
        rows[code].update({
            "margin_buy": buy, "margin_sell": sell,
            "margin_ratio": (buy / sell) if (buy is not None and sell) else None,
            "margin_buy_wow": _num(m.get("buy_wow")),
            "margin_sell_wow": _num(m.get("sell_wow")),
            "margin_date": m.get("date"),
        })

    # 4) 指標（最新のみ）
    for ind in store.fetch_indicators(latest_only=True):
        code = ind.get("code")
        if code not in rows:
            continue
        payload = {k: v for k, v in ind.items()
                   if k not in ("code", "date", "name", "source", "updated_at")}
        for key in _IND_ALIASES:
            got = _pick_indicator(payload, key)
            if got is not None:
                rows[code][key] = got
    return rows


def screen(conditions, codes=None, limit=500, sort_by=None, desc=True):
    """条件をすべて満たす銘柄を返す（AND）。

    conditions: [{"field": "rsi", "op": "<", "value": 30}, …]
    戻り値: {"rows": [...], "total": 一致総数, "scanned": 判定した銘柄数, "errors": [...]}
    """
    errors = []
    checks = []
    for i, cond in enumerate(conditions or [], 1):
        if not isinstance(cond, dict):
            errors.append(f"{i}件目の条件の形式が違います")
            continue
        field = str(cond.get("field", "")).strip()
        op = str(cond.get("op", "")).strip()
        if field not in FIELDS and field not in TEXT_FIELDS and field not in CROSS_FIELDS:
            errors.append(f"{i}件目：項目「{field}」は選べません")
            continue
        if op not in OPS:
            errors.append(f"{i}件目：条件「{op}」は選べません")
            continue
        checks.append((field, op, cond.get("value")))
    if errors:
        return {"rows": [], "total": 0, "scanned": 0, "errors": errors}

    rows = build_rows(codes)
    hits = [r for r in rows.values() if all(_passes(r.get(f), o, v) for f, o, v in checks)]

    if sort_by:
        hits.sort(key=lambda r: (_num(r.get(sort_by)) is None,
                                 -(_num(r.get(sort_by)) or 0) if desc else (_num(r.get(sort_by)) or 0)))
    else:
        hits.sort(key=lambda r: r.get("code", ""))
    return {"rows": hits[:limit], "total": len(hits), "scanned": len(rows), "errors": []}


def fields_for_ui():
    """画面の項目プルダウン用。"""
    return {
        "numeric": [{"key": k, "label": v[0], "help": v[1], "from": v[2]} for k, v in FIELDS.items()],
        "text": [{"key": k, "label": v[0], "help": v[1]} for k, v in TEXT_FIELDS.items()],
        "cross": [{"key": k, "label": v[0], "help": v[1]} for k, v in CROSS_FIELDS.items()],
        "ops": OPS,
    }


# よく使う組み合わせ。画面のボタン1つで入る
PRESETS = {
    "出来高急増": [
        {"field": "vol_ratio", "op": ">=", "value": 3},
        {"field": "ret_1", "op": ">", "value": 0},
    ],
    "売られすぎ（RSI30以下）": [
        {"field": "rsi", "op": "<=", "value": 30},
    ],
    "バンド上限を突破": [
        {"field": "bb_pct_b", "op": ">", "value": 1},
        {"field": "vol_ratio", "op": ">=", "value": 1.5},
    ],
    "バンド収縮（動き出す前）": [
        {"field": "bb_width", "op": "<=", "value": 0.08},
    ],
    "MACDが上抜け": [
        {"field": "macd_cross", "op": "==", "value": "golden"},
    ],
    "売り長（信用倍率1未満）": [
        {"field": "margin_ratio", "op": "<", "value": 1},
    ],
    "割安（PER15未満・PBR1未満）": [
        {"field": "per", "op": "<", "value": 15},
        {"field": "pbr", "op": "<", "value": 1},
    ],
}

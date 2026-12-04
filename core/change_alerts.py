# -*- coding: utf-8 -*-
"""値の変化で知らせる（出来高急増・信用残の急増など）。

既存の alerts.py はシート名と件数でしか見られない。
こちらは DB に入っている「いまの値」を見て、前日・前週と比べた変化や
テクニカルの水準で引っかける。送信は alerts.post_webhook を使い回す。

理念との整合：
  - DBを読むだけ。判定も送信内容の組み立てもローカル。
  - 外部送信は alert_enabled と Webhook URL が両方そろったときだけ（理念5の例外）。
"""
from . import alerts, screener, store

# 使える条件。キー → (日本語名, 説明, 既定のしきい値, 向き)
#   向き ">=" … しきい値以上で該当／"<=" … 以下で該当
RULES = {
    "volume_surge":  ("出来高が急増", "直近20日平均の何倍か", 3.0, ">="),
    "price_jump":    ("株価が急騰", "前日比が何%以上か", 7.0, ">="),
    "price_drop":    ("株価が急落", "前日比が何%以下か", -7.0, "<="),
    "margin_buy_up": ("信用買残が急増", "前週比で何倍か", 2.0, ">="),
    "margin_sell_up": ("信用売残が急増", "前週比で何倍か", 2.0, ">="),
    "rsi_high":      ("RSIが高い", "何以上か（買われすぎ）", 75.0, ">="),
    "rsi_low":       ("RSIが低い", "何以下か（売られすぎ）", 25.0, "<="),
    "band_break":    ("ボリンジャー上限を突破", "%Bが何以上か", 1.0, ">="),
    "macd_golden":   ("MACDが上抜け", "しきい値は使わない", None, "cross"),
}

# ルール → 判定に使う項目
_FIELD = {
    "volume_surge": "vol_ratio", "price_jump": "ret_1", "price_drop": "ret_1",
    "margin_buy_up": "margin_buy_wow", "margin_sell_up": "margin_sell_wow",
    "rsi_high": "rsi", "rsi_low": "rsi", "band_break": "bb_pct_b",
    "macd_golden": "macd_cross",
}


def evaluate(rules, codes=None, limit_per_rule=20):
    """設定のルールを評価して、該当した銘柄を返す。

    rules: [{"rule": "volume_surge", "value": 3.0, "enabled": true}, …]
    戻り値: [{"rule","label","value","n","hits":[{code,name,value}…]}, …]
    """
    active = [r for r in (rules or [])
              if isinstance(r, dict) and r.get("enabled", True) is not False
              and r.get("rule") in RULES]
    if not active:
        return []

    rows = screener.build_rows(codes)
    out = []
    for rule in active:
        key = rule["rule"]
        label, _desc, default, direction = RULES[key]
        field = _FIELD[key]
        try:
            threshold = float(rule.get("value", default)) if default is not None else None
        except (TypeError, ValueError):
            threshold = default

        hits = []
        for code, row in rows.items():
            value = row.get(field)
            if value is None:
                continue
            if direction == "cross":
                ok = (value == "golden")
            elif direction == ">=":
                ok = isinstance(value, (int, float)) and value >= threshold
            else:
                ok = isinstance(value, (int, float)) and value <= threshold
            if ok:
                hits.append({"code": code, "name": row.get("name"), "value": value})

        if hits:
            hits.sort(key=lambda h: (h["value"] if isinstance(h["value"], (int, float)) else 0),
                      reverse=(direction != "<="))
            out.append({"rule": key, "label": label, "value": threshold,
                        "n": len(hits), "hits": hits[:limit_per_rule]})
    return out


def format_message(results):
    """通知の本文を組み立てる。銘柄は数件だけ添える（長くしすぎない）。"""
    lines = ["【抽出ロイド君1号】値の変化を検知しました"]
    for r in results:
        sample = "、".join(
            f"{h['code']}{('(' + h['name'] + ')') if h.get('name') else ''}"
            f"{_fmt(h['value'])}" for h in r["hits"][:5])
        more = f" ほか{r['n'] - 5}件" if r["n"] > 5 else ""
        lines.append(f"・{r['label']}（{r['n']}件）: {sample}{more}")
    return "\n".join(lines)


def _fmt(value):
    if isinstance(value, (int, float)):
        return f" {value:.2f}"
    return f" {value}" if value else ""


def run(job=None, codes=None):
    """設定のルールを評価し、必要なら通知する。
    job があれば経過をジョブのログにも残す（取得の直後に呼ぶ用）。"""
    from .settings import load_settings
    cfg = load_settings()

    def log(level, msg):
        if job is not None:
            job.log(level, msg)

    rules = cfg.get("change_alert_rules") or []
    if not rules:
        return {"results": [], "sent": False}
    try:
        results = evaluate(rules, codes)
    except Exception as e:
        log("warn", f"変化の判定でエラー: {str(e)[:60]}")
        return {"results": [], "sent": False, "error": str(e)[:200]}
    if not results:
        return {"results": [], "sent": False}

    summary = "／".join(f"{r['label']}{r['n']}件" for r in results)
    log("warn", f"値の変化を検知: {summary}")

    url = (cfg.get("alert_webhook") or "").strip()
    if not cfg.get("alert_enabled") or not url.lower().startswith("http"):
        return {"results": results, "sent": False}      # 既定オフ＝送らない
    try:
        alerts.post_webhook(url, format_message(results))
        log("success", f"変化を通知しました（{len(results)}種類）")
        return {"results": results, "sent": True}
    except Exception as e:
        log("warn", f"変化の通知に失敗（送信先を確認）: {str(e)[:60]}")
        return {"results": results, "sent": False, "error": str(e)[:200]}


def rules_for_ui():
    """設定画面のプルダウン用。"""
    return [{"key": k, "label": v[0], "help": v[1], "default": v[2], "direction": v[3]}
            for k, v in RULES.items()]

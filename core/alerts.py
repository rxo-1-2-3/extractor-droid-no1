# -*- coding: utf-8 -*-
"""イベント駆動アクション（規格書2.5）。取得結果がビジネスルールに該当したら Slack 等の
Webhook へ通知する。

理念5（ローカル完結・外部送信しない）の唯一の例外。ユーザーが明示的に Webhook URL を
設定し alert_enabled をオンにしたときだけ送信する。既定は完全オフ＝一切送らない。
送るのはテキストのみ（取得データ本体は送らない）。該当件数と銘柄コードの先頭だけ。
"""

import json
import urllib.request

import pandas as pd

_OPS = {
    ">": lambda a, b: a > b, ">=": lambda a, b: a >= b,
    "<": lambda a, b: a < b, "<=": lambda a, b: a <= b,
    "==": lambda a, b: a == b, "!=": lambda a, b: a != b,
}


def _to_num(s):
    return pd.to_numeric(
        s.astype(str).str.replace(",", "", regex=False).str.replace("　", "", regex=False),
        errors="coerce")


def _match_sheets(payload, name):
    """sheet 名が name と一致、または name で始まる（_1/_2 などの分割表も拾う）シートを返す。"""
    return [(k, v) for k, v in payload.items()
            if isinstance(v, pd.DataFrame) and (k == name or k.startswith(name))]


def _codes(df, limit=8):
    for c in df.columns:
        if "証券コード" in str(c) or str(c) in ("コード", "銘柄コード", "code", "Code"):
            vals = [str(x).strip() for x in df[c].tolist() if str(x).strip() not in ("", "nan")]
            return vals[:limit]
    return []


def evaluate(payload, rules):
    """payload={シート名:DataFrame} をルールで評価し、該当した通知を作る。
    ルール:
      {"sheet":"空売り規制_トリガー抵触","label":"…","op":"count>=","value":1}
      {"sheet":"…","column":"信用買残","op":">","value":1000000,"label":"…"}
    返り値: [{"label","n","codes"}]
    """
    hits = []
    for rule in (rules or []):
        name = rule.get("sheet")
        if not name:
            continue
        frames = _match_sheets(payload, name)
        if not frames:
            continue
        n, codes = 0, []
        for _, df in frames:
            if df is None or df.empty or "エラー" in list(df.columns):
                continue
            col = rule.get("column")
            if col and col in df.columns:                 # 数値しきい値ルール
                op = _OPS.get(rule.get("op", ">"))
                try:
                    mask = op(_to_num(df[col]), float(rule.get("value", 0)))
                except Exception:
                    continue
                sub = df[mask.fillna(False)]
                n += len(sub)
                codes += _codes(sub)
            else:                                         # 件数ルール（存在＝アラート）
                n += len(df)
                codes += _codes(df)
        thr = float(rule.get("value", 1)) if not rule.get("column") else 1
        if n >= thr and n > 0:
            hits.append({"label": rule.get("label", name), "n": n, "codes": codes[:8]})
    return hits


def format_message(mode, hits):
    lines = [f"【抽出ロイド君1号 アラート】{mode}"]
    for h in hits:
        tail = f"（例: {', '.join(h['codes'])}）" if h["codes"] else ""
        lines.append(f"・{h['label']}: {h['n']}件{tail}")
    return "\n".join(lines)


def post_webhook(url, text, timeout=15):
    """Slack 互換 Incoming Webhook（{"text": …}）へ送る。例外は呼び出し側で捕捉。"""
    data = json.dumps({"text": text}).encode("utf-8")
    req = urllib.request.Request(url, data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return res.status


def maybe_notify(job, mode, payload):
    """取得ジョブの payload を評価し、設定が有効なら Webhook 通知する。
    送信しなくても必ずログには残す（何が該当したかを手元で確認できるように）。"""
    from .settings import load_settings
    cfg = load_settings()
    try:
        hits = evaluate(payload or {}, cfg.get("alert_rules") or [])
    except Exception as e:
        job.log("warn", f"アラート評価でエラー: {str(e)[:60]}")
        return
    if not hits:
        return
    summary = "／".join(f"{h['label']}{h['n']}件" for h in hits)
    job.log("warn", f"アラート該当: {summary}")
    url = (cfg.get("alert_webhook") or "").strip()
    if not cfg.get("alert_enabled") or not url.lower().startswith("http"):
        return                                            # 既定オフ＝送信しない
    try:
        post_webhook(url, format_message(mode, hits))
        job.log("success", f"アラートを通知しました（{len(hits)}件のルール該当）")
    except Exception as e:
        job.log("warn", f"アラート通知に失敗（送信先を確認）: {str(e)[:60]}")

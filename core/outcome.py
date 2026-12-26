# -*- coding: utf-8 -*-
"""取得が「完了」か「一部だけ」か「失敗」かを、取れた中身で決める（通信しない）。

以前は最後まで動けば done（完了）にしていたので、JAX が全部 403 で0行でも完了になっていた
（2026-12-26 仲良し君からの指摘）。

  done    … 取れなかったものが無い。または、その日は該当が無いと分かっている
  partial … 取れたものと、取れなかったもの（または古い日のもの）がある。途中で止めたときも
  error   … 1つも取れていない。理由の分からない0行も入る
"""

import re

DONE, PARTIAL, ERROR = "done", "partial", "error"
FINISHED = (DONE, PARTIAL, ERROR, "blocked")
LABEL = {DONE: "完了", PARTIAL: "一部だけ", ERROR: "失敗", "blocked": "アクセス制限", "skipped": "見送り"}

# 表の代わりに理由だけが入っているとき、その文から「無くて当たり前」と「もう取ってある」を見分ける
_NONE = re.compile(r"該当なし|該当データなし|ございません|開示情報なし|対象となる銘柄がありません|書類は0件|時間外")
_HAVE = re.compile(r"取得済み|スキップ|分割して保存|生保存")
_NOTE_COLS = ("エラー", "Message", "メッセージ", "結果")
_FAILED_WORDS = re.compile(r"全件失敗|取得できません|取得失敗|失敗しました")


def _read(name, df):
    """("ok"|"bad"|"none"|"have"|"empty"|"", 理由)。"" は数えない（概要の表）。"""
    if df is None or getattr(df, "columns", None) is None:
        return "", ""
    if str(name).endswith("_概要"):
        return "", ""
    cols = [str(c) for c in df.columns]
    if str(name) == "スキップ一覧":
        return "have", ""
    if len(df) == 0:
        return "empty", ""
    if "エラー" in cols:
        return "bad", str(df["エラー"].iloc[0])
    col = next((c for c in cols if c in _NOTE_COLS), "")
    if len(df) > 1 or not col or (len(cols) > 1 and col != "結果") or len(cols) > 3:
        return "ok", ""
    text = str(df[col].iloc[0])
    if _FAILED_WORDS.search(text):
        return "bad", text
    if _HAVE.search(text):
        return "have", text
    if _NONE.search(text):
        return "none", text
    return "empty", text


def _short(items, n=5):
    text = "、".join(items[:n])
    return text + (f" ほか{len(items) - n}件" if len(items) > n else "")


def judge(job, payload):
    """(状態, 理由)。job.results は取得記録に残した「取れなかった・該当なし」（core/manifest.py）。"""
    from . import manifest
    from .freshness import canon
    kinds = {}
    for name, df in (payload or {}).items():
        kind, why = _read(name, df)
        if kind:
            kinds.setdefault(kind, []).append((canon(name), why))
    codes = {str(f.get("code")) for f in getattr(job, "failures", None) or []}
    bad, none = {}, bool(kinds.get("none"))
    for r in getattr(job, "results", None) or []:
        if r.get("outcome") == manifest.OUTCOME_NONE:
            none = True
        elif r.get("outcome") == manifest.OUTCOME_FAILED and r.get("sheet") not in codes:
            bad[canon(r["sheet"])] = r.get("reason") or ""
    for name, why in kinds.get("bad", []):
        if name != "エラー" or not bad:                    # 「エラー」は全体の一言。中身が分かっていれば要らない
            bad.setdefault(name, why)
    got = bool(kinds.get("ok") or kinds.get("have"))

    reasons = []
    if bad:
        reasons.append(f"取れなかった項目 {len(bad)} 件：" + _short(
            [f"{n}（{w[:60]}）" if w else n for n, w in bad.items()]))
    if codes:
        why = str(job.failures[-1].get("reason") or "")[:60]
        reasons.append(f"取れなかった銘柄 {len(codes)} 件：{_short(sorted(codes))}" + (f"（{why}）" if why else ""))
    if job.stop_flag.is_set():
        reasons.append("途中で止めました")
    if reasons:
        return (PARTIAL if got else ERROR), "／".join(reasons)
    if got:
        return DONE, ""
    if none and not [w for _n, w in kinds.get("empty", []) if w]:
        return DONE, "その日は該当なし（0行）"
    why = _short([w for _n, w in kinds.get("empty", []) if w], 2)
    return ERROR, "0行でした" + (f"（{why}）" if why else "（理由の記録はありません）")


def batch(steps):
    """一括の (状態, 理由)。steps は [(名前, 状態, 理由)]。"""
    bad = [(n, s, w) for n, s, w in steps if s != DONE]
    if not bad:
        return DONE, ""
    got = any(s in (DONE, PARTIAL) for _n, s, _w in steps)
    text = "／".join(f"{n}＝{LABEL.get(s, s)}" + (f"（{w[:160]}）" if w else "") for n, s, w in bad)
    return (PARTIAL if got else ERROR), f"{len(bad)} ステップで問題あり：{text}"

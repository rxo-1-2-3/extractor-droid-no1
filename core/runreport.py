# -*- coding: utf-8 -*-
"""取得が終わったときの「まとめ」（2026-12-24）。画面のログの下に表で出す。

  エラー（取れなかったもの）… ファイル名・サイト名・URL・列のデータ内容・代替えのファイル（列と値の一致）
  更新されていない・いつもと違う … 判定・中身・原因・取り直し（次の時刻・いつまで／取り直さない理由）
  取り直しの予定 …………………… いま待っている取り直し（ほかの取得で足されたものも）

エラーは取得記録（output/manifest）の「失敗」と、途中で止まったモード。
更新の確かめは core/freshness.py、取り直しの予定は core/refetch.py、代替えは core/altfiles.py。
"""

from .settings import MODES


def _mask(job, text):
    try:
        return job.redact(text)
    except Exception:
        return str(text or "")


def build(job, rec=None, now=None):
    """job.report を作って返す。ログにも数だけ出す。"""
    from . import altfiles, refetch
    cat = altfiles.catalog()
    errors = []
    for r in (rec or {}).get("results") or []:
        if r.get("outcome") != "失敗":
            continue
        d = altfiles.describe(r.get("mode") or job.mode, r.get("sheet", ""), r.get("source", ""),
                              _mask(job, r.get("url", "")), _mask(job, r.get("reason", "")), cat=cat)
        errors.append(d)
    crashes = list(getattr(job, "_crashes", []) or [])
    if job.state == "error" and not getattr(job, "is_child", False) and not MODES.get(job.mode, {}).get("engine") == "batch":
        urls = [u.get("url", "") for u in (job.error_urls or []) if u.get("url")]
        crashes.append({"mode": job.mode, "state": job.state, "note": job.note or "", "url": urls[-1] if urls else ""})
    for c in crashes:
        m = c["mode"]
        url = _mask(job, c.get("url", ""))
        sheets = [s for (mm, s) in cat if mm == m and not s.endswith("_整形")]
        errors.append({
            "mode": m, "label": MODES.get(m, {}).get("label", m), "sheet": "（このモードの表すべて）",
            "file": f"表 抽出roid君1号_{m}_<日時>（{len(sheets)} 枚）",
            "site": altfiles.site_of(url, m), "url": url, "reason": _mask(job, c.get("note") or c.get("state")),
            "columns": sheets[:30], "columns_from": "このモードが出す表（docs/取得一覧.md・前に取れたとき）",
            "alternatives": [], "alt_text": "表ごとの代替えは、取得結果のページ（/fetch-results）で表ごとに出ます",
        })
    findings = list(getattr(job, "freshness", []) or [])
    planned = []
    try:
        planned = refetch.plan(job, findings, now=now)
    except Exception as e:
        job.log("warn", f"取り直しの予定を作れませんでした: {str(e)[:80]}")
        planned = [{**f, "retry": False, "cause": "—", "text": "取り直しの予定を作れませんでした"} for f in findings]
    stale = []
    for f in planned:
        row = {"mode": f["mode"], "label": MODES.get(f["mode"], {}).get("label", f["mode"]), "sheet": f["sheet"],
               "kind": f["kind"], "detail": f.get("detail", ""), "cause": f.get("cause", ""),
               "retry": bool(f.get("retry")), "next_at": f.get("next_at", ""), "until": f.get("until", ""),
               "text": f.get("text", "")}
        if f["kind"] == "いつもと違う":
            d = altfiles.describe(f["mode"], f["sheet"], cat=cat)
            row.update(site=d["site"], columns=d["columns"], columns_from=d["columns_from"],
                       alternatives=d["alternatives"], alt_text=d["alt_text"])
        stale.append(row)
    rep = {"errors": errors, "stale": stale, "refetch": refetch.status()["plans"]}
    job.report = rep
    if errors:
        job.log("warn", f"[まとめ] 取れなかったもの {len(errors)} 件。ファイル名・サイト・URL・列・代替えはログの下の表に出します")
    if stale:
        n = sum(1 for s in stale if s["retry"])
        job.log("warn", f"[まとめ] 更新されていない・いつもと違う表 {len(stale)} 件（うち {n} 件は15分おきに取り直します）")
    return rep

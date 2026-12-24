# -*- coding: utf-8 -*-
"""取れなかった・該当なし・見送りの記録を、取得記録（manifest）から集めて見せる。

取得記録（output/manifest/<開始日時>_<モード>.json）の results[] には、
取れなかった（失敗）・その日は無かった（該当なし）・設定が無くて見送った（見送り）が
入っている。これまでは記録ファイルを開かないと見えなかった。

「いまの状態」はシートごとに、いちばん新しい記録で決める。
  ・新しい記録で files[] に出ていれば「取れた」
  ・results[] に出ていればその結果（失敗／該当なし／見送り）
古い失敗のあとで取れていれば、いまは「取れた」になる（終わった失敗で騒がない）。
"""
from __future__ import annotations

import glob
import json
import os
from datetime import datetime, timedelta

OUTCOMES = ("失敗", "該当なし", "見送り")


def _manifest_dir():
    from .settings import OUT_DIR
    return os.path.join(OUT_DIR, "manifest")


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def explain(rows):
    """失敗の行に、ファイル名・サイト名・列のデータ内容・代替えのファイル（列と値の一致）を足す（2026-12-24）。"""
    try:
        from . import altfiles
        cat = altfiles.catalog()
    except Exception:
        return rows
    for v in rows:
        if v.get("結果") != "失敗":
            continue
        try:
            d = altfiles.describe(v.get("_mode") or v.get("モード", ""), v.get("シート", ""), v.get("取得先", ""),
                                  v.get("URL", ""), v.get("理由", ""), cat=cat)
        except Exception:
            continue
        v.update({"ファイル名": d["file"], "サイト名": d["site"], "列": d["columns"], "列の出どころ": d["columns_from"],
                  "代替え": d["alternatives"], "代替えの説明": d["alt_text"]})
    return rows


def load(days=14, directory=None, now=None, with_alternatives=True):
    """直近 days 日の記録を読み、{ok, history, current, summary, files} を返す。
    with_alternatives なら、いまの失敗に列と代替えのファイルを足す（explain）。"""
    d = directory or _manifest_dir()
    now = now or datetime.now()
    since = (now - timedelta(days=days)).isoformat(timespec="seconds")
    recs = []
    for p in glob.glob(os.path.join(d, "*.json")):
        r = _read(p)
        if not isinstance(r, dict) or (r.get("started_at") or "") < since:
            continue
        r["_path"] = os.path.basename(p)
        recs.append(r)
    recs.sort(key=lambda r: r.get("started_at") or "", reverse=True)

    history, current = [], {}
    for r in recs:
        mode, when = r.get("mode", ""), r.get("started_at", "")
        for x in r.get("results") or []:
            row = {"日時": when, "モード": mode, "シート": x.get("sheet", ""),
                   "結果": x.get("outcome", ""), "理由": x.get("reason", ""),
                   "HTTP": x.get("status") or "", "URL": x.get("url", ""),
                   "取得先": x.get("source", ""), "記録": r["_path"], "_mode": x.get("mode") or mode}
            history.append(row)
            current.setdefault((mode, row["シート"]), row)
        for f in r.get("files") or []:
            sheet = f.get("sheet") or ""
            if sheet:
                current.setdefault((mode, sheet), {
                    "日時": when, "モード": mode, "シート": sheet, "結果": "取れた",
                    "理由": "", "HTTP": "", "URL": f.get("url", ""),
                    "取得先": f.get("source", ""), "記録": r["_path"]})
    now_bad = sorted((v for v in current.values() if v["結果"] in OUTCOMES),
                     key=lambda v: (OUTCOMES.index(v["結果"]), v["モード"], v["シート"]))
    summary = {k: sum(1 for v in current.values() if v["結果"] == k) for k in OUTCOMES + ("取れた",)}
    if with_alternatives:
        explain(now_bad)
    return {"ok": True, "days": days, "files": len(recs), "history": history,
            "current": now_bad, "summary": summary}

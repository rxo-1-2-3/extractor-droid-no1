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

from .outcome import LABEL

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


def load(days=14, directory=None, now=None):
    """直近 days 日の記録を読み、{ok, history, current, summary, files} を返す。"""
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

    history, current, runs = [], {}, []
    for r in recs:
        mode, when = r.get("mode", ""), r.get("started_at", "")
        if r.get("state") in ("partial", "error", "blocked"):
            runs.append({"日時": when, "モード": mode, "名前": r.get("label") or mode,
                         "結果": LABEL.get(r["state"], r["state"]), "理由": r.get("note") or "", "記録": r["_path"]})
        for x in r.get("results") or []:
            row = {"日時": when, "モード": mode, "シート": x.get("sheet", ""),
                   "結果": x.get("outcome", ""), "理由": x.get("reason", ""),
                   "HTTP": x.get("status") or "", "URL": x.get("url", ""),
                   "取得先": x.get("source", ""), "記録": r["_path"]}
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
    return {"ok": True, "days": days, "files": len(recs), "history": history,
            "current": now_bad, "summary": summary, "runs": runs}

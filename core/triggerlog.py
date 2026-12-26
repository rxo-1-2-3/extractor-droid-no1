# -*- coding: utf-8 -*-
"""時刻で動く自動取得（trigger_times・trigger_plan）が、動いたか・動かなかったならなぜかを残す。

以前は黒い画面に1行出すだけだったので、朝の「予想直前」の取得記録が無い日に、
ツールが閉じていたのか・ほかの取得と重なったのか・設定がオフだったのかが後から分からなかった
（2026-12-26 仲良し君からの指摘。12-22 の朝の分が無かった）。

data/trigger_log.json
  {"since": 今の設定（時刻とモード）になった日時, "plan": 今の設定,
   "events": [{"day", "time", "mode", "result", "reason", "at", "job_id"}]}   result は 実行／見送り／動かず
"""

import json
import os
import threading
from datetime import datetime

from .settings import DATA_DIR, MODES

PATH = os.path.join(DATA_DIR, "trigger_log.json")
KEEP = 400
RAN, SKIPPED, MISSED = "実行", "見送り", "動かず"
WHY_MISSED = "その時刻にツールが動いていませんでした（閉じていた、またはパソコンがスリープ・電源オフ）"
_LOCK = threading.RLock()


def load():
    try:
        with open(PATH, encoding="utf-8") as f:
            s = json.load(f)
        if isinstance(s, dict) and isinstance(s.get("events"), list):
            return s
    except (OSError, ValueError):
        pass
    return {"since": "", "plan": None, "events": []}


def _save(state):
    state["events"] = state["events"][-KEEP:]
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    tmp = PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    os.replace(tmp, PATH)


def _plan(cfg):
    from . import scheduler
    return [list(x) for x in scheduler.trigger_entries(cfg)] if cfg.get("trigger_enabled") else []


def add(day, time, mode, result, reason="", job_id="", now=None):
    with _LOCK:
        state = load()
        state["events"].append({"day": day, "time": time, "mode": mode, "result": result, "reason": reason,
                                "at": (now or datetime.now()).isoformat(timespec="seconds"), "job_id": job_id})
        _save(state)


def note_missed(cfg, now, is_business):
    """動いた記録の無い時刻を「動かず」として足す。足した分を返す。20秒ごとに呼ばれる（変わりが無ければ書かない）。"""
    from . import scheduler
    with _LOCK:
        state, plan = load(), _plan(cfg)
        if state.get("plan") != plan:                    # 入り切り・時刻を変えた。ここから数え直す
            state.update(plan=plan, since=now.isoformat(timespec="seconds"))
            _save(state)
            return []
        if not plan:
            return []
        since = datetime.fromisoformat(state["since"]) if state.get("since") else None
        have = {(e.get("day"), e.get("time")) for e in state["events"]}
        got = scheduler.missed_triggers(cfg, now, have, is_business, days=7, since=since)
        for m in got:
            state["events"].append({**m, "result": MISSED, "reason": WHY_MISSED, "job_id": "",
                                    "at": now.isoformat(timespec="seconds")})
        if got:
            _save(state)
        return got


def _outcomes(manifest_dir):
    """job_id → その取得の結果（取得記録から）。"""
    from .outcome import LABEL
    out = {}
    try:
        names = sorted(n for n in os.listdir(manifest_dir) if n.endswith(".json"))[-KEEP:]
    except OSError:
        return out
    for n in names:
        try:
            with open(os.path.join(manifest_dir, n), encoding="utf-8") as f:
                r = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(r, dict) and r.get("job_id"):
            state = str(r.get("state") or "")
            out[r["job_id"]] = (LABEL.get(state, "取得中" if state == "running" else state), str(r.get("note") or ""))
    return out


def status(cfg, days=14, now=None, is_business=None):
    """画面・コマンド用。いまの設定・次に動く時刻・これまでの記録（新しい順）。"""
    from . import manifest, scheduler
    now = now or datetime.now()
    first = (now.date().toordinal() - days)
    results = _outcomes(os.path.join(manifest._out_dir(), "manifest"))
    rows = []
    for e in reversed(load()["events"]):
        if datetime.fromisoformat(e["day"]).toordinal() < first:
            continue
        end, why = results.get(e.get("job_id") or "", ("", ""))
        rows.append({**e, "label": MODES.get(e["mode"], {}).get("label", e["mode"]),
                     "outcome": end, "reason": e.get("reason") or why})
    plan = [{"time": t, "mode": m, "label": MODES.get(m, {}).get("label", m)} for t, m in _plan(cfg)]
    nxt = scheduler.next_run_at(cfg, now, is_business)
    return {"enabled": bool(cfg.get("trigger_enabled")), "plan": plan,
            "pre_ready": any(p["mode"] == "batch_stop_pre" for p in plan),
            "next": nxt.strftime("%Y-%m-%d %H:%M") if nxt else "", "rows": rows}

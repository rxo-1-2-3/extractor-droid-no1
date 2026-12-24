# -*- coding: utf-8 -*-
"""いつもと違う中身（行が急に減った・いつもの列が無い・空だった）を見つける。

「ストップ高ストップ安予想 一覧」のボタンと自動抽出で取った表だけを見る。core/freshness.py から呼ばれ、
見つけたものは更新待ちと同じ仕組みで取り直す。原因が形の変更なら何度取っても同じなので、MAX_AGAIN 回でやめる。

いつもの形は、同じボタンで取った前の DAYS 日分（きょうを除く）。DAYS 日分たまるまでは見ない。
  行 … 前の日々の行数がそろっている（いちばん多い日が、少ない日の STABLE 倍まで）表で、半分より少ない
  列 … 前の日々にいつもあった列が、いまは無い（名前の無い列と、列名の中の日付・番号の違いは見ない）
日によって件数が変わるもの（適時開示・お知らせ・空売りの新規など）は、行を見ない。

状態は data/shape_state.json（stale_state.json と同じ場所）。
"""

import json
import os
import re

from . import freshness
from .settings import MODES

DAYS = 3
STABLE = 1.3
DROP = 0.5
MIN_ROWS = 20
MAX_AGAIN = 4
_COUNTED = ("tdnet", "jpxnews", "karauri")            # 件数そのものが、その日の出来事の数


def _path():
    return os.path.join(os.path.dirname(freshness.STATE_PATH), "shape_state.json")


def _load():
    try:
        with open(_path(), encoding="utf-8") as f:
            s = json.load(f)
        if isinstance(s, dict) and all(isinstance(s.get(k), dict) for k in ("shape", "odd")):
            return s
    except (OSError, ValueError):
        pass
    return {"shape": {}, "odd": {}}


def _save(state):
    tmp = _path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False)
    os.replace(tmp, _path())


def _cols(df):
    from .errorhelp import concept
    return {re.sub(r"\d+", "#", str(c)): str(c) for c in df.columns if concept(c)}


def _judge(past, df, empty, rows_matter):
    """past は [{day, lo, hi, cols}]。いつもと違えば、その理由。"""
    if len(past) < DAYS:
        return ""
    lo, hi = min(p["lo"] for p in past), max(p["hi"] for p in past)
    rows = 0 if empty else len(df)
    if rows_matter and lo >= MIN_ROWS and hi <= lo * STABLE and rows < lo * DROP:
        return f"いつもと違います：いつもは {lo:,}〜{hi:,}行なのに、" + (f"{rows:,}行しかありません" if rows else "空でした")
    if empty:
        return ""
    now = _cols(df)
    gone = [c for c in past[-1]["cols"] if c not in now and all(c in p["cols"] for p in past)]
    if gone:
        names = "・".join(past[-1]["cols"][c] for c in gone[:5])
        return f"いつもと違います：いつもある列がありません（{names}{' ほか' if len(gone) > 5 else ''}）"
    return ""


def _note(past, day, df):
    """きょうの形を書き足す。同じ日に何度も取ったら、行は幅で覚える（時間で増える表を見分けるため）。"""
    rows, old = len(df), next((p for p in past if p["day"] == day), None)
    new = {"day": day, "lo": min(rows, old["lo"]) if old else rows,
           "hi": max(rows, old["hi"]) if old else rows, "cols": _cols(df)}
    return ([p for p in past if p["day"] != day] + [new])[-(DAYS + 1):]


def again(mode, sheet):
    """そのシートだけ（または、そのモードごと）を取り直せるか。"""
    if mode != "jpts":
        return True
    from .bulk import MODE_ITEMS
    return sheet in MODE_ITEMS.get("jpts", ())


def check(job, sheets, now, skip=()):
    """{シート名: 理由}。sheets は {シート名: 表}。skip（まだ更新されていないもの）は見ない・覚えない。"""
    from .utils import is_business_day
    if not is_business_day(now.date()):
        return {}                                       # 休業日は、空や少ないのがふつう
    day, out = now.date().isoformat(), {}
    rows_matter = job.mode not in _COUNTED and not MODES[job.mode].get("tickers")
    state = _load()
    state["odd"] = {k: v for k, v in state["odd"].items() if v.get("day") == day}
    for sheet, df in sheets.items():
        if sheet in skip:
            continue
        key = f"{job.opts.get('list_mode')}|{job.mode}|{sheet}"
        past, empty = state["shape"].get(key) or [], freshness._empty(df)
        why = _judge([p for p in past if p["day"] != day], df, empty, rows_matter)
        if why:
            n = int((state["odd"].get(key) or {}).get("n") or 0) + 1
            stop = n > MAX_AGAIN or not again(job.mode, sheet)
            state["odd"][key] = {"day": day, "n": n, "why": why, "stop": stop,
                                 "site": MODES[job.mode]["label"], "sheet": sheet, "at": now.strftime("%H:%M")}
            if not stop:
                out[sheet] = why
                continue
            job.log("warn", f"{sheet}: {why}。もう取り直しません。取得先の形が変わったかもしれません")
        else:
            state["odd"].pop(key, None)
        if not empty:                                   # 取り直しても同じなら、次からはこの形がふつう
            state["shape"][key] = _note(past, day, df)
    _save(state)
    return out


def given_up(day):
    """その日に取り直しをあきらめたもの（画面用）。"""
    return [(k.split("|")[0], v) for k, v in _load()["odd"].items() if v.get("day") == day and v.get("stop")]

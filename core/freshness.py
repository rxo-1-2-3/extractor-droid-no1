# -*- coding: utf-8 -*-
"""取ったデータが「更新されているか」を見る（2026-12-24）。

取得が終わるたびに、出てきた表（シート）ごとに前に取ったときと比べる。
  A 中身が同じ   … 前に取った表と1つも違わない（行・列・値がすべて同じ）
  B 日付が同じ   … 前の日に取ったときと、表の中のいちばん新しい日付が同じ（今日取ったのに）
  C いつもと違う … 行が前の半分より少ない・前にあった列が無い・前は中身があったのに空
A・B は「更新されていない」、C は「イレギュラー」。どうするか（取り直すか）は core/refetch.py が決める。

前に取ったときの様子は data/freshness/state.json に残す（表ごとに 中身の指紋・行数・列・
いちばん新しい日付・取った日時）。証券コードの列がある表は、代替えのファイルと値を比べるため、
先頭 SAMPLE_ROWS 行を data/freshness/samples/ に残す（core/altfiles.py が使う）。

更新されていない表・いつもと違う表の様子では前の記録を書きかえない（比べる相手が
「前に取れた正しい表」のままになるように）。理念3：ここで失敗しても取得は止めない。
"""

import hashlib
import json
import os
import re
import threading
from datetime import date, datetime

from .settings import DATA_DIR

STATE_DIR = os.path.join(DATA_DIR, "freshness")
SAMPLE_ROWS = 200
MIN_ROWS_FOR_DROP = 20        # 前の行数がこれ以上のときだけ「行が大きく減った」を見る
DROP_RATIO = 0.5              # 前の行数のこの割合より少なければ「大きく減った」
_LOCK = threading.RLock()

SAME = "中身が同じ"
SAME_DATE = "日付が同じ"
IRREGULAR = "いつもと違う"

# 比べない表（ほかの表から作ったもの・まとめ）
_SKIP_SUFFIX = ("_整形",)
_SKIP_SHEETS = {"一括抽出サマリー"}
_MESSAGE_COLS = {"Message", "message", "結果", "エラー", "メッセージ"}
_CODE_COLS = ("証券コード", "銘柄コード", "コード", "code", "Code", "CODE", "銘柄ｺｰﾄﾞ")
_DATE_HINT = re.compile(r"(日付|年月日|基準日|公表日|取引日|売買日|申込日|日時|date|Date|DATE)$|^(日付|date)")


def _paths():
    return os.path.join(STATE_DIR, "state.json"), os.path.join(STATE_DIR, "samples")


def load_state():
    path, _ = _paths()
    with _LOCK:
        try:
            with open(path, encoding="utf-8") as f:
                s = json.load(f)
            return s if isinstance(s, dict) else {}
        except (OSError, ValueError):
            return {}


def _save_state(state):
    path, _ = _paths()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


_ISO = re.compile(r"(?<!\d)(19|20)\d{2}-\d{2}-\d{2}(?!\d)")
_YMD = re.compile(r"(?<!\d)(19|20)\d{6}(?!\d)")
_JPTS_PREFIX = re.compile(r"^(Japannext_<日付>_|JN<日付>_)")


def norm_sheet(sheet):
    """シート名の中の日付を <日付> にする（TDnet_20261224・Japannext_2026-12-24_… を日をまたいで比べるため）。"""
    return _YMD.sub("<日付>", _ISO.sub("<日付>", str(sheet)))


def item_name(mode, sheet):
    """取り直すときに項目を選ぶ名前。Japannext 詳細はシート名の頭の日付を外した項目名。"""
    s = norm_sheet(sheet)
    if mode == "jpts":
        s = _JPTS_PREFIX.sub("", s)
    return s


def key_of(mode, sheet):
    return f"{mode}|{norm_sheet(sheet)}"


# ── 表の見方 ───────────────────────────────────────────────────────────────
def is_message(df):
    """「取得できませんでした」「データなし」だけの表か。"""
    cols = [str(c) for c in getattr(df, "columns", [])]
    return not cols or (len(cols) <= 2 and set(cols) <= _MESSAGE_COLS)


def fingerprint(df):
    """表の中身の指紋。列名・行の並び・値がすべて同じなら同じ。"""
    h = hashlib.sha256()
    h.update("\x1f".join(map(str, df.columns)).encode("utf-8"))
    import pandas as pd
    try:
        h.update(pd.util.hash_pandas_object(df, index=False).values.tobytes())
    except Exception:                                   # 列に混ざった型（リストなど）があるとき
        try:
            h.update(pd.util.hash_pandas_object(df.astype(str), index=False).values.tobytes())
        except Exception:
            h.update(df.to_csv(index=False).encode("utf-8", errors="replace"))
    return h.hexdigest()[:24]


def code_column(cols):
    for c in cols:
        if str(c).strip() in _CODE_COLS:
            return c
    for c in cols:
        if "コード" in str(c) and "業種" not in str(c) and "市場" not in str(c):
            return c
    return None


_DATE_RE = re.compile(r"(20\d{2}|19\d{2})[-/年.]?\s*(\d{1,2})[-/月.]?\s*(\d{1,2})")


def _to_date(v):
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v).strip()
    if not s or s.lower() in ("nan", "nat", "none", "-"):
        return None
    m = _DATE_RE.search(s)
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def newest_date(df, today=None):
    """表の中のいちばん新しい日付（日付らしい名前の列から）。今日より後の日付は数えない
    （上場予定日などは「新しさ」ではないため）。見つからなければ ("", "")。"""
    today = today or date.today()
    best, col = None, ""
    n = len(df)
    for c in df.columns:
        if not _DATE_HINT.search(str(c).strip()):
            continue
        s = df[c]
        vals = list(s.head(3000)) + (list(s.tail(3000)) if n > 6000 else [])
        found = [d for d in (_to_date(v) for v in vals) if d and d <= today]
        if found:
            m = max(found)
            if best is None or m > best:
                best, col = m, str(c)
    return (best.isoformat() if best else ""), col


def _sample(df):
    cols = [str(c) for c in df.columns]
    rows = df.head(SAMPLE_ROWS).astype(str).values.tolist()
    return {"cols": cols, "rows": rows}


def _sample_name(key):
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16] + ".json"


def load_sample(mode, sheet):
    """残しておいた表の先頭（代替えのファイルと値を比べるため）。無ければ None。"""
    st = load_state().get(key_of(mode, sheet)) or {}
    name = st.get("sample")
    if not name:
        return None
    _, sdir = _paths()
    try:
        with open(os.path.join(sdir, name), encoding="utf-8") as f:
            s = json.load(f)
        s["day"] = st.get("day", "")
        return s
    except (OSError, ValueError):
        return None


def _write_sample(key, df):
    _, sdir = _paths()
    os.makedirs(sdir, exist_ok=True)
    name = _sample_name(key)
    tmp = os.path.join(sdir, name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(_sample(df), f, ensure_ascii=False)
    os.replace(tmp, os.path.join(sdir, name))
    return name


# ── 判定 ─────────────────────────────────────────────────────────────────
def judge(prev, now_info, today):
    """前の記録 prev と今の表の様子 now_info から、(判定, 中身の説明) を返す。問題なければ (None, "")。"""
    if not prev:
        return None, ""
    if now_info["empty"]:
        if int(prev.get("rows") or 0) > 0:
            return IRREGULAR, f"表が空です（前は {prev.get('rows')} 行。{prev.get('at', '')}）"
        return None, ""
    lost = [c for c in (prev.get("cols") or []) if c not in now_info["cols"]]
    if lost:
        return IRREGULAR, "前にあった列がありません：" + "・".join(lost[:8]) + ("ほか" if len(lost) > 8 else "")
    pr = int(prev.get("rows") or 0)
    if pr >= MIN_ROWS_FOR_DROP and now_info["rows"] < pr * DROP_RATIO:
        return IRREGULAR, f"行が大きく減りました（前 {pr:,} 行 → 今 {now_info['rows']:,} 行）"
    if prev.get("fp") and prev.get("fp") == now_info["fp"]:
        return SAME, f"前に取ったとき（{prev.get('at', '')}）と1つも違いません"
    nd, pd_ = now_info["date"], prev.get("date") or ""
    if (nd and pd_ and nd == pd_ and (prev.get("day") or "") < today.isoformat()
            and nd < today.isoformat()):
        return SAME_DATE, (f"表のいちばん新しい日付が {nd}（{now_info['date_col']}）のままです。"
                           f"前の日（{prev.get('day')}）に取ったときと同じです")
    return None, ""


def observe(job, payload, now=None):
    """取得が終わった表を前と比べ、見つけたものを job.freshness に足して返す。

    返すのは [{mode, sheet, kind, detail, rows, prev_rows, date, prev_at}]。
    更新されている表は記録を新しくする。
    """
    now = now or datetime.now()
    today = now.date()
    mode = getattr(job, "mode", "")
    found = []
    if not isinstance(payload, dict) or not mode:
        return found
    try:
        with _LOCK:
            state = load_state()
            changed = False
            for sheet, df in payload.items():
                sheet = str(sheet)
                if sheet in _SKIP_SHEETS or sheet.endswith(_SKIP_SUFFIX) or getattr(df, "columns", None) is None:
                    continue
                key = key_of(mode, sheet)
                prev = state.get(key)
                empty = is_message(df) or len(df) == 0
                info = {"empty": empty, "cols": [str(c) for c in df.columns], "rows": 0 if empty else len(df),
                        "fp": "" if empty else fingerprint(df), "date": "", "date_col": ""}
                if not empty:
                    info["date"], info["date_col"] = newest_date(df, today)
                kind, detail = judge(prev, info, today)
                fetched = getattr(job, "_fetched_sheets", None)
                if isinstance(fetched, set):
                    fetched.add((mode, norm_sheet(sheet)))
                if kind:
                    found.append({"mode": mode, "sheet": sheet, "key": norm_sheet(sheet),
                                  "item": item_name(mode, sheet), "kind": kind, "detail": detail,
                                  "rows": info["rows"], "prev_rows": int((prev or {}).get("rows") or 0),
                                  "date": info["date"], "prev_at": (prev or {}).get("at", ""),
                                  "tickers": [t for t in (getattr(job, "tickers", None) or [])
                                              if str(t) != "BULK"]})
                    if prev is not None:
                        prev["checked_at"] = now.isoformat(timespec="seconds")
                        changed = True
                    continue
                if empty:
                    continue                            # 中身の無い表は記録しない（前の正しい表を残す）
                rec = {"name": sheet, "fp": info["fp"], "rows": info["rows"], "cols": info["cols"], "date": info["date"],
                       "date_col": info["date_col"], "at": now.isoformat(timespec="seconds"),
                       "day": today.isoformat(), "checked_at": now.isoformat(timespec="seconds"),
                       "example": [str(v) for v in df.iloc[0].tolist()][:60] if len(df) else []}
                if code_column(info["cols"]) is not None:
                    rec["sample"] = _write_sample(key, df)
                state[key] = rec
                changed = True
            if changed:
                _save_state(state)
    except Exception as e:                              # 補助の仕組み。取得は止めない
        try:
            job.log("warn", f"更新の確かめをスキップ: {str(e)[:80]}")
        except Exception:
            pass
        return found
    lst = getattr(job, "freshness", None)
    if isinstance(lst, list):
        lst.extend(found)
    for f in found:
        try:
            job.log("warn", f"[更新の確かめ] {f['sheet']}：{f['kind']}（{f['detail']}）")
        except Exception:
            pass
    return found

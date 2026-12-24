# -*- coding: utf-8 -*-
"""取ったものが「まだ更新されていなかった」とき、15分ごとに取り直す（一覧のボタンと自動抽出）。

公表の時刻は日によって前後するので、時刻どおりに取っても前の日の中身が返ることがある。
取るたびに、毎営業日かならず変わるもの（CHECKS）だけを見て、古ければ「更新待ち」に入れる。
更新待ちは、新しい中身が出るまで、その取得先のそのファイルだけを取り直す。

古いかどうかの見方（how）
  name … シート名に入っている日付（例 Japannext_2026-12-24_FSA四本値_昼）
  列名 … その列のいちばん新しい日付
  same … 日付の無い表。前の営業日に取ったときと、中身が1つ残らず同じなら古い

理念1: 間隔は10分より短くしない。1日 MAX_TRIES 回まで。その日が終わったらやめる。
       403・429（アクセス制限）のときは取り直さない。ほかの取得が動いている間は待つ。

いつもと違う中身（行が急に減った・列が無い）は core/oddshape.py が見て、同じ仕組みで4回まで取り直す。

状態は data/stale_state.json に残す（起動し直しても続きから）。
"""

import hashlib
import json
import os
import re
import threading
from datetime import date, datetime, timedelta

from .listbatch import KABUTAN_DAY, KABUTAN_NIGHT, LIST_MODES, MERGES
from .settings import DATA_DIR, MODES

STATE_PATH = os.path.join(DATA_DIR, "stale_state.json")
MIN_INTERVAL = 10          # 分
MAX_TRIES = 40             # 1日に取り直す回数の上限（15分ごとなら10時間ぶん）
MAX_CODES = 200            # 銘柄ごとに取るものは、銘柄がこれより多ければ取り直さない（1回が長すぎる）
_LOCK = threading.RLock()

# (モード, シート名, 見方, 日の決まり)
#   日の決まり: day=ボタンが狙う日 / prev=いつも前の営業日（夜間や品貸料は翌日に出るため）
CHECKS = [
    ("jpts", "FSA四本値_昼", "name", "day"),
    ("jpts", "FSA日報_株式", "name", "day"),
    ("jpts", "FSA四本値_夜", "name", "prev"),
    ("taisyaku", "銘柄別残高一覧", "申込日", "day"),
    ("taisyaku", "品貸料率一覧", "貸借申込日", "prev"),
    ("odx", "ODX日報_株券", "name", "day"),
    ("karauri", "空売り_新規", "same", "day"),
    ("pts", "全銘柄", "same", "day"),
    ("tvscan", "TradingView", "same", "day"),
    ("jpxquote", "JPX株価_現在値", "日付", "day"),
] + [("kabutan_night", s, "same", "day") for s in KABUTAN_DAY + KABUTAN_NIGHT]

# 日付で見るファイルが「いつ出るか」（その日の分が、何営業日あとの何時に出るか）。
# ボタンが狙う日の分が、きょうのうちに出ないときは取り直さない（出る見込みのない取り直しで叩かない）。
# 出る時刻より前に押したときは、その時刻から取り直す（それより前に何度取っても同じため）。
#   出どころ：2026-12-16 04:37〜07:37 に取った実データ（その時点でどの日の分が出ていたか）と、
#   松井証券の説明（証金残は翌営業日に発表。確報は翌営業日12:00ごろ）、README（FSA四本値）。
PUBLISH = {
    ("taisyaku", "銘柄別残高一覧"): (1, "12:00"),   # 確報だけが入る。12-16 07:37 に 12-14 の分（12-15 は未公表）
    ("taisyaku", "品貸料率一覧"): (1, "12:00"),     # 12-16 07:37 に 12-14 の分。翌営業日の朝より後（時刻は未確認）
    ("jpts", "FSA四本値_昼"): (0, "18:00"),         # その日の 18〜19時台（README）
    ("jpts", "FSA日報_株式"): (1, "12:30"),         # 12-16 07:37 に 12-14 の分。翌営業日の昼より後（時刻は未確認）
    ("jpts", "FSA四本値_夜"): (1, "12:30"),         # 夜の分は翌日 2:28 未公表・12:20 公表済み（取得記録）
    ("odx", "ODX日報_株券"): (0, "17:00"),          # 12-16 07:37 に 12-15 の分。その日の夕方に出るかは未確認
    ("jpxquote", "JPX株価_現在値"): (0, "09:20"),   # 寄り付き（9:00）＋15分遅れ
}

_YMD = re.compile(r"(20\d{2})[-/.年]?(\d{1,2})[-/.月]?(\d{1,2})")
_NO_DATA = ("エラー", "Message", "メッセージ", "結果")


def canon(sheet):
    """シート名から日付などの飾りを外す（Japannext_2026-12-24_FSA四本値_昼 → FSA四本値_昼）。"""
    s = re.sub(r"^(JN\d{8}|Japannext_\d{4}-\d\d-\d\d)_", "", str(sheet or ""))
    return re.sub(r"_(\d{4}-\d\d-\d\d|20\d{6})(?=_整形$|$)", "", s)


def limited(text):
    return bool(re.search(r"アクセス制限|\b(403|429)\b", str(text)))


# ── 状態の読み書き ─────────────────────────────────────────────────────────
def _load():
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            s = json.load(f)
        if isinstance(s, dict) and all(isinstance(s.get(k, {}), dict) for k in ("seen", "pending")):
            return {"seen": s.get("seen", {}), "pending": s.get("pending", {})}
    except (OSError, ValueError):
        pass                                            # 無い・壊れている → 最初から
    return {"seen": {}, "pending": {}}


def _save(state):
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE_PATH)


# ── 狙う日 ───────────────────────────────────────────────────────────────
# その日の分が出はじめる時（時）。これより前に押したら、狙うのは前の営業日の分
_FROM = {"batch_list": 17, "batch_list_evening": 15, "batch_list_after": 15, "batch_list_morning": 24}


def expected(list_mode, now, rule="day"):
    """そのボタンで取れているはずの日付。休業日は前の営業日。"""
    from .utils import is_business_day, prev_business_day
    today = now.date()
    if rule == "prev" or not is_business_day(today) or now.hour < _FROM.get(list_mode, 9):
        return prev_business_day(today)
    return today


def _add_business(day, n):
    from .utils import is_business_day
    while n > 0:
        day += timedelta(days=1)
        if is_business_day(day):
            n -= 1
    return day


def published_at(mode, sheet, day):
    """その日（day）の分が出る見込みの日時。決めていなければ None。"""
    spec = PUBLISH.get((mode, sheet))
    if not spec:
        return None
    lag, hm = spec
    d = _add_business(day, lag)
    h, m = map(int, hm.split(":"))
    return datetime(d.year, d.month, d.day, h, m)


def reachable(mode, sheet, want, now):
    """きょうのうちに出る見込みのある日の分のうち、want にいちばん近いもの（want 以前）。
    返すのは (その日, 出る見込みの日時)。決めていないファイルは (want, None)。"""
    from .utils import prev_business_day
    pub = published_at(mode, sheet, want)
    if pub is None:
        return want, None
    end = datetime(now.year, now.month, now.day, 23, 59)
    day = want
    for _ in range(10):
        pub = published_at(mode, sheet, day)
        if pub <= end:
            return day, pub
        day = prev_business_day(day)
    return day, pub


def _dates(values):
    out = []
    for v in values:
        for y, m, d in _YMD.findall(str(v)):
            try:
                out.append(date(int(y), int(m), int(d)))
            except ValueError:
                pass
    return out


def _digest(df):
    body = df.astype(str).to_csv(index=False).encode("utf-8")
    return hashlib.sha256(body).hexdigest()[:20]


def _empty(df):
    cols = [str(c) for c in getattr(df, "columns", [])]
    return not cols or len(df) == 0 or (len(cols) == 1 and cols[0] in _NO_DATA)


def _judge(state, mode, sheet, how, want, name, df, now=None, ready=None):
    """古ければその理由、新しければ ""。ready（dict）があれば、取り直してよい時刻を入れる。"""
    if _empty(df):
        return "まだ取れません"
    if how == "same":
        key, dig = f"{mode}|{sheet}", _digest(df)
        old = state["seen"].get(key) or {}
        before = old.get("dig") if (old.get("day") or "") < want.isoformat() else old.get("before")
        if before == dig:
            return "前の営業日に取ったものと同じ中身です"
        state["seen"][key] = {"day": want.isoformat(), "dig": dig, "before": before}
        return ""
    got = _dates([name] if how == "name" else (df[how].dropna().unique() if how in df.columns else []))
    if not got:
        return ""                                       # 日付が読めないものは、古いと決めつけない
    now = now or datetime.now()
    aim, pub = reachable(mode, sheet, want, now)
    if max(got) >= aim:
        if aim < want and isinstance(ready, dict):     # 狙う日の分は、きょうは出ない（取り直さない）
            ready.setdefault("_note", {})[sheet] = (
                f"{want:%Y-%m-%d} の分は {pub_of(mode, sheet, want)} ごろに出る見込みです。"
                f"きょうは取り直しません（いまは {max(got):%Y-%m-%d} の分）")
        return ""
    if isinstance(ready, dict) and pub is not None and pub > now:
        ready[sheet] = pub.timestamp()                  # 出る見込みの時刻から取り直す
        return (f"{max(got):%Y-%m-%d} の分でした（{aim:%Y-%m-%d} の分を待っています。"
                f"{pub:%H:%M} ごろに出る見込みなので、そこから取り直します）")
    return f"{max(got):%Y-%m-%d} の分でした（{aim:%Y-%m-%d} の分を待っています）"


def pub_of(mode, sheet, day):
    p = published_at(mode, sheet, day)
    return f"{p:%m/%d %H:%M}" if p else "未確認"


def check(job, payload, now=None):
    """取得が1つ終わるたびに呼ぶ。job.fresh_result に {シート名: 理由（新しければ空）} を残す。"""
    list_mode = (job.opts or {}).get("list_mode")
    if list_mode not in LIST_MODES:
        return
    now = now or datetime.now()
    out = {}
    with _LOCK:
        state = _load()
        names = {}
        for name, df in (payload or {}).items():
            names.setdefault(canon(name), (name, df))
        ready = {}
        for mode, sheet, how, rule in CHECKS:
            if mode != job.mode or sheet not in names:
                continue
            name, df = names[sheet]
            want = expected(list_mode, now, rule)
            out[sheet] = _judge(state, mode, sheet, how, want, name, df, now, ready)
        _save(state)
        from . import oddshape                          # 行が急に減った・いつもの列が無い も取り直す
        tables = {s: df for s, (_n, df) in names.items() if s != "エラー"}
        odd = oddshape.check(job, tables, now, skip={s for s, why in out.items() if why})
        out = {**{s: "" for s in tables}, **out, **odd}
    notes = ready.pop("_note", {})
    for sheet, text in notes.items():
        job.log("info", f"{sheet}: {text}")
    codes = [t for t in (job.tickers or []) if t != "BULK"]
    if MODES[job.mode].get("tickers") and len(codes) > MAX_CODES:
        out = {}
    if any(limited(e.get("reason", "")) for e in job.error_urls):
        out = {s: "" for s in out}                      # アクセス制限。取り直して叩かない
    job.fresh_result = {job.mode: out} if out else {}
    job.fresh_ready = {job.mode: {s: t for s, t in ready.items() if out.get(s)}} if out else {}
    for sheet, why in out.items():
        if why:
            job.log("warn", f"{sheet}: {why}" if sheet in odd else f"{sheet}: まだ更新されていません（{why}）")


def retry_opts(mode, sheets):
    """そのシートだけを取り直すための、子ジョブへの指定。"""
    if mode in ("jpts", "taisyaku"):
        return {"include": list(sheets)}
    if mode == "kabutan_night":
        return {"kabutan_items": list(sheets)}
    return {}


def _every(cfg):
    return max(int(cfg.get("stale_retry_min", 15) or 15), MIN_INTERVAL)


def register(job, cfg, now=None):
    """取得が全部終わったら呼ぶ。古かったものを更新待ちに入れ、新しくなったものを外す。"""
    list_mode = job.mode if job.mode in LIST_MODES else (job.opts or {}).get("list_mode")
    if list_mode not in LIST_MODES or not cfg.get("stale_retry_enabled", True) or job.stop_flag.is_set():
        return
    now = now or datetime.now()
    today, results = now.date().isoformat(), getattr(job, "fresh_result", None) or {}
    readies = getattr(job, "fresh_ready", None) or {}
    ran = set((job.opts or {}).get("batch_include") or LIST_MODES[list_mode]["batch_modes"])
    merged = job.mode in LIST_MODES and set(MERGES) <= ran
    with _LOCK:
        state = _load()
        pending = {k: p for k, p in state["pending"].items() if p.get("day") == today}
        own = pending.get(list_mode) or {"day": today, "tries": 0, "items": {}, "merge": False}
        gone = False
        for p in [own] + [p for p in pending.values() if p is not own]:
            for mode, sheets in results.items():        # いま取ったものは、この結果で決め直す
                for sheet, why in sheets.items():
                    if (p["items"].get(mode) or {}).pop(sheet, None) is not None:
                        gone = gone or not why
                    (p.get("ready") or {}).pop(f"{mode}|{sheet}", None)
                if not p["items"].get(mode):
                    p["items"].pop(mode, None)
        for mode, sheets in results.items():
            late = {s: why for s, why in sheets.items() if why}
            if late:
                own["items"].setdefault(mode, {}).update(late)
                for s in late:                          # 出る見込みの時刻より前は取り直さない
                    t = (readies.get(mode) or {}).get(s)
                    if t:
                        own.setdefault("ready", {})[f"{mode}|{s}"] = float(t)
        own["merge"] = (own.get("merge") or gone) and not merged
        own["next_ts"] = (now + timedelta(minutes=_every(cfg))).timestamp()
        own["codes"] = [t for t in (job.tickers or []) if t != "BULK"] or own.get("codes") or []
        pending[list_mode] = own
        state["pending"] = {k: p for k, p in pending.items() if p["items"] or p.get("merge")}
        _save(state)
    if own["items"]:
        names = "・".join(s for v in own["items"].values() for s in v)
        job.log("warn", f"更新待ち：{names}。{_every(cfg)}分ごとに、出るまで取り直します"
                        "（このツールを起動している間だけ）")


def tick(cfg, now, start):
    """20秒ごとに1回呼ばれる。取り直しを1本始めたら、その一覧のモードを返す。

    start(mode, opts, codes) は app.py が渡す。ほかの取得が動いていれば None が返る。
    """
    if not cfg.get("stale_retry_enabled", True):
        return None
    with _LOCK:
        pending = _load()["pending"]
    for key, p in pending.items():
        if p.get("day") != now.date().isoformat() or key not in LIST_MODES:
            continue
        items = p.get("items") or {}
        if items:
            if now.timestamp() < float(p.get("next_ts") or 0) or int(p.get("tries") or 0) >= MAX_TRIES:
                continue
            ready = p.get("ready") or {}
            items = {m: [s for s in sheets if float(ready.get(f"{m}|{s}") or 0) <= now.timestamp()]
                     for m, sheets in items.items()}
            items = {m: s for m, s in items.items() if s}
            if not items:
                continue                                # 出る見込みの時刻をまだ過ぎていない
            opts = {"batch_include": list(items), "fresh_items": {m: list(s) for m, s in items.items()}}
        elif p.get("merge"):
            opts = {"batch_include": list(MERGES)}      # 全部そろった。まとめを作り直す
        else:
            continue
        job = start(key, opts, p.get("codes") or [])
        if job is None:
            return None
        with _LOCK:
            state = _load()
            q = state["pending"].get(key)
            if q:
                q["next_ts"] = (now + timedelta(minutes=_every(cfg))).timestamp()
                q["tries"] = int(q.get("tries") or 0) + (1 if items else 0)
                q["last_at"] = now.strftime("%H:%M")
                if not items:
                    q["merge"] = False
                _save(state)
        print(f"  [更新待ち] {MODES[key]['label']} を取り直します"
              f"（{'・'.join(s for v in items.values() for s in v) or 'まとめ'}）", flush=True)
        return key
    return None


def cancel():
    """更新待ちを全部やめる。"""
    with _LOCK:
        state = _load()
        state["pending"] = {}
        _save(state)


def status(cfg, now=None):
    """画面用。いま更新を待っているものを1件ずつ。"""
    now = now or datetime.now()
    with _LOCK:
        pending = _load()["pending"]
    rows = []
    for key, p in pending.items():
        if p.get("day") != now.date().isoformat() or key not in LIST_MODES:
            continue
        over = int(p.get("tries") or 0) >= MAX_TRIES
        ready = p.get("ready") or {}
        for mode, sheets in (p.get("items") or {}).items():
            for sheet, why in sheets.items():
                nxt = "きょうはもう取り直しません" if over else datetime.fromtimestamp(
                    max(float(p.get("next_ts") or 0), float(ready.get(f"{mode}|{sheet}") or 0))).strftime("%H:%M")
                rows.append({"button": LIST_MODES[key]["label"].replace("一覧 ", ""),
                             "site": MODES[mode]["label"], "sheet": sheet, "why": why,
                             "tries": int(p.get("tries") or 0), "last_at": p.get("last_at", ""),
                             "next_at": nxt})
    from . import oddshape
    for key, o in oddshape.given_up(now.date().isoformat()):
        rows.append({"button": LIST_MODES[key]["label"].replace("一覧 ", ""), "site": o["site"],
                     "sheet": o["sheet"], "why": o["why"], "tries": o["n"] - 1, "last_at": o["at"],
                     "next_at": "もう取り直しません"})
    return {"retry_enabled": bool(cfg.get("stale_retry_enabled", True)), "retry_min": _every(cfg),
            "pending": rows}

# -*- coding: utf-8 -*-
"""更新されていなかったデータを、15分おきに取り直す（2026-12-24）。

core/freshness.py が「更新されていない」「いつもと違う」と見た表（シート）だけを、
原因に合わせて取り直す。取り直すのはその表だけ（項目を選べるモードは項目を絞る。
選べないモードはそのモードを1回）。

原因と、どうするか（「原因次第」）
  休業日 …………………… 取り直さない（その日は更新されない）
  公開の時間より前 ……… 公開の時間帯の始まりから、15分おきに時間帯の終わりまで
  公開の時間帯の中 ……… 15分おきに時間帯の終わりまで
  公開の時間帯を過ぎた … 取り直さない（「出なかった」と残す）
  更新の時間が分からない  取り直さない（週1回・月1回の配布のことがある。毎日叩かない）
  表が空・行が大きく減った（いつもと違う）… 15分おきに4回まで（一時的なことが多い）
  前にあった列が無い（いつもと違う）……… 取り直さない（取得先の形が変わった。取り直しても同じ）
  銘柄が多い（HEAVY_CODES より多い）……… 取り直さない（1銘柄ずつ取るので重い）
  アクセス制限（403・429）……………… その日はそのモードを取り直さない（理念1）

予定は data/refetch_state.json に残す（起動し直しても続く）。本体を起動している間だけ動く。
ほかの取得が動いている間は始めない（1度に1つ）。取得先への間かく（1.5秒）は各モードがそのまま守る。
"""

import json
import os
import threading
from datetime import datetime, timedelta

from .settings import DATA_DIR, MODES

STATE_PATH = os.path.join(DATA_DIR, "refetch_state.json")
DEFAULT_EVERY = 15            # 分
MIN_EVERY = 10                # 分（これより短くはしない）
IRREGULAR_TRIES = 4
MAX_TRIES = 64                # 念のための上限（1日に何十回も叩かない）
HEAVY_CODES = 200
HISTORY = 60                  # 終わった予定を画面に残す数
_LOCK = threading.RLock()

# 表（シート）の名前で項目を絞れるモード（core/bulk.py の _included、株探は kabutan_items）
ITEM_MODES = {"jpx", "exstats", "jax", "jpts", "regional"}

# ── 公開の時間帯（取得先が更新を出す時間）。(はじめ, おわり, 日の決まり)
#    日の決まり biz=その日が営業日 / after=前の日が営業日（夜の分は翌朝に出る）
#    core/autoget.py の見張りの時間帯と、取引の時間（遅れの分を足す）から決めた。
_DAY = [("08:20", "16:15", "biz")]                       # PTS の昼（8:20〜16:00）＋遅れ
_NIGHT = [("16:30", "23:59", "biz"), ("00:00", "06:15", "after")]  # PTS の夜（16:30〜翌6:00）＋遅れ
WINDOWS = {
    "tdnet": [("07:00", "23:30", "biz")],
    "jpxnews": [("08:00", "20:00", "biz")],
    "taisyaku": [("08:00", "13:30", "biz"), ("16:00", "23:50", "biz")],
    "karauri": [("17:00", "23:50", "biz")],
    "odx": [("08:00", "10:00", "biz"), ("16:00", "23:50", "biz")],
    "pts": _DAY + _NIGHT,
    "tvscan": [("09:20", "15:50", "biz")],                 # 20分遅れ
    "jpxquote": [("08:30", "15:50", "biz")],               # 投資指標は8:30ごろ・株価は15分遅れ
    "jquote_detail": [("08:30", "15:50", "biz")],
    "jpxdetail": [("01:00", "10:00", "biz")],
}


def _jax_windows(sheet):
    if "デイ" in sheet:
        return [("07:00", "10:00", "biz")]
    return [("16:30", "23:50", "biz")]


def _jpts_windows(sheet):
    from . import listbatch
    if sheet in listbatch.JPTS_DAY_LIVE:
        return _DAY
    if sheet in listbatch.JPTS_NIGHT_LIVE:
        return _NIGHT
    if (sheet in listbatch.JPTS_NIGHT_BASE or sheet in listbatch.JPTS_FSA_NIGHT):
        return [("02:00", "13:00", "after")]
    if (sheet in listbatch.JPTS_DAY_BASE or sheet in listbatch.JPTS_FSA_DAY
            or sheet in listbatch.JPTS_CREDIT or sheet in listbatch.JPTS_STATS):
        return [("17:00", "23:50", "biz")]
    return []


def _kabutan_windows(sheet):
    if sheet.startswith("PTS昼"):
        return [("08:20", "16:45", "biz")]                 # 株探は15分遅れ。昼は16:30まで
    if sheet.startswith("PTS夜"):
        return [("16:30", "23:59", "biz"), ("00:00", "06:15", "after")]
    return [("09:15", "15:50", "biz")]                     # 売買代金・出来高・52週高安（場中）


def windows_for(mode, sheet):
    """その表の公開の時間帯。分からなければ []。sheet は項目名（freshness.item_name）。"""
    from .freshness import item_name
    sheet = item_name(mode, sheet)
    if mode == "jax":
        return _jax_windows(sheet)
    if mode == "jpts":
        return _jpts_windows(sheet)
    if mode == "kabutan_night":
        return _kabutan_windows(sheet)
    return list(WINDOWS.get(mode, []))


def _hm(dt):
    return dt.strftime("%H:%M")


def _at(day, hm):
    h, m = map(int, hm.split(":"))
    return datetime(day.year, day.month, day.day, h, m)


def _rule_ok(rule, day, is_business):
    return is_business(day if rule == "biz" else day - timedelta(days=1))


def every_min(cfg):
    try:
        return max(int((cfg or {}).get("refetch_interval_min", DEFAULT_EVERY) or DEFAULT_EVERY), MIN_EVERY)
    except (TypeError, ValueError):
        return DEFAULT_EVERY


def decide(finding, now, is_business, cfg=None):
    """1件の「更新されていない／いつもと違う」について、取り直すかを決める。

    返すのは {cause, retry(bool), next_at, until, max_tries, text}（時刻は ISO 文字列）。
    """
    every = timedelta(minutes=every_min(cfg))
    mode, sheet, kind, detail = finding["mode"], finding["sheet"], finding["kind"], finding.get("detail", "")
    n_codes = len(finding.get("tickers") or [])
    out = {"retry": False, "next_at": "", "until": "", "max_tries": 0}

    def no(cause, text):
        out.update(cause=cause, text=text)
        return out

    def yes(cause, text, first, until, tries):
        out.update(cause=cause, text=text, retry=True, next_at=first.isoformat(timespec="seconds"),
                   until=until.isoformat(timespec="seconds"), max_tries=tries)
        return out

    if MODES.get(mode, {}).get("tickers") and n_codes > HEAVY_CODES:
        return no("銘柄が多い", f"{n_codes:,} 銘柄あるので取り直しません（1銘柄ずつ取るので重い）")
    if kind == "いつもと違う":
        if "列がありません" in detail:
            return no("取得先の形が変わった", "前にあった列がありません。取り直しても同じなので取り直しません")
        return yes("いつもと違う", f"15分おきに{IRREGULAR_TRIES}回まで取り直します（一時的なことが多いため）",
                   now + every, now + every * IRREGULAR_TRIES, IRREGULAR_TRIES)
    wins = windows_for(mode, sheet)
    if not wins:
        return no("更新の時間が分からない",
                  "この取得先の更新の時間は登録していません（週1回・月1回のこともあります）。取り直しません")
    today = now.date()
    todays = [(a, b) for a, b, rule in wins if _rule_ok(rule, today, is_business)]
    if not todays:
        return no("休業日", "きょうは休業日なので更新されません。取り直しません")
    hm = _hm(now)
    for a, b in sorted(todays):
        if a <= hm <= b:
            until = _at(today, b)
            first = now + every
            if first > until:
                return no("公開の時間帯を過ぎる", f"公開の時間帯（〜{b}）がもうすぐ終わるので取り直しません")
            return yes("公開の時間帯の中", f"公開の時間帯（{a}〜{b}）ですが、まだ更新されていません。"
                       f"15分おきに {b} まで取り直します", first, until, MAX_TRIES)
    later = sorted((a, b) for a, b in todays if a > hm)
    if later:
        a, b = later[0]
        return yes("公開の時間より前", f"まだ公開の時間（{a}〜）より前です。{a} から15分おきに {b} まで取り直します",
                   _at(today, a), _at(today, b), MAX_TRIES)
    last = max(b for _a, b in todays)
    return no("公開の時間帯を過ぎた", f"きょうの公開の時間帯（〜{last}）を過ぎても更新されませんでした。取り直しません")


# ── 予定の読み書き ─────────────────────────────────────────────────────────
def load_state():
    with _LOCK:
        try:
            with open(STATE_PATH, encoding="utf-8") as f:
                s = json.load(f)
            if isinstance(s, dict):
                return {"plans": s.get("plans") or {}, "history": s.get("history") or [],
                        "paused": s.get("paused") or {}}
        except (OSError, ValueError):
            pass
        return {"plans": {}, "history": [], "paused": {}}


def _save(s):
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE_PATH)


def _key(mode, sheet):
    return f"{mode}|{sheet}"


def _end(s, key, result, now):
    p = s["plans"].pop(key, None)
    if p is not None:
        s["history"].insert(0, {"mode": p["mode"], "sheet": p["sheet"], "result": result,
                                "tries": p.get("tries", 0), "at": now.isoformat(timespec="seconds")})
        del s["history"][HISTORY:]


def plan(job, findings, now=None, is_business=None, cfg=None):
    """取得が終わったときに呼ぶ。見つけたものごとに取り直しの予定を足し・進め・やめる。

    job.mode / job の子モードで取った表のうち、前に予定があって今回は見つからなかった
    （＝更新された）ものは「更新されました」で終える。返すのは findings に decide の結果を足したもの。
    """
    from .utils import is_business_day
    now = now or datetime.now()
    is_business = is_business or is_business_day
    if cfg is None:
        from .settings import load_settings
        cfg = load_settings()
    out = []
    with _LOCK:
        s = load_state()
        day = now.date().isoformat()
        from .freshness import item_name, norm_sheet
        seen = {(f["mode"], norm_sheet(f["sheet"])) for f in findings}
        # 今回取った表で、予定があったのに見つからなかった＝更新された
        fetched = getattr(job, "_fetched_sheets", None) or set()
        for key in list(s["plans"]):
            m, sh = key.split("|", 1)
            if (m, sh) in fetched and (m, sh) not in seen:
                _end(s, key, "更新されました", now)
        for f in findings:
            d = decide(f, now, is_business, cfg)
            key = _key(f["mode"], norm_sheet(f["sheet"]))
            p = s["plans"].get(key)
            if (s["paused"].get(f["mode"]) or "") == day:
                d = {**d, "retry": False, "cause": "アクセス制限",
                     "text": "きょうはアクセス制限を受けたので取り直しません"}
            if not cfg.get("refetch_enabled", True):
                d = {**d, "retry": False, "text": d["text"] + "（取り直しは設定でオフです）"}
            if not d["retry"]:
                if p is not None:
                    _end(s, key, d["cause"] + "：" + d["text"], now)
                out.append({**f, **d})
                continue
            tries = int((p or {}).get("tries") or 0)
            if p is not None and tries >= int(p.get("max_tries") or MAX_TRIES):
                _end(s, key, f"{tries}回取り直しても更新されませんでした", now)
                out.append({**f, **d, "retry": False, "text": f"{tries}回取り直しても更新されませんでした"})
                continue
            if p is None:
                p = {"mode": f["mode"], "sheet": f["sheet"], "item": f.get("item") or item_name(f["mode"], f["sheet"]),
                     "tries": 0, "created_at": now.isoformat(timespec="seconds"),
                     "until": d["until"], "max_tries": d["max_tries"], "tickers": f.get("tickers") or [],
                     "kind": f["kind"]}
            else:
                nxt = now + timedelta(minutes=every_min(cfg))
                d["next_at"] = max(d["next_at"], nxt.isoformat(timespec="seconds"))
            if d["next_at"] > (p.get("until") or d["until"]):
                _end(s, key, "締め切りまでに更新されませんでした", now)
                out.append({**f, **d, "retry": False, "text": "締め切りまでに更新されませんでした"})
                continue
            p.update(cause=d["cause"], text=d["text"], next_at=d["next_at"], detail=f.get("detail", ""))
            s["plans"][key] = p
            out.append({**f, **d, "next_at": d["next_at"], "until": p["until"]})
        _save(s)
    return out


def due(now=None):
    """いま取り直す予定を、モードごとにまとめて返す（古い順）。[(mode, [sheet…], tickers)]"""
    now = now or datetime.now()
    s = load_state()
    stamp = now.isoformat(timespec="seconds")
    by = {}
    for key, p in s["plans"].items():
        if (p.get("next_at") or "") <= stamp:
            by.setdefault(p["mode"], []).append(p)
    out = []
    for mode, ps in sorted(by.items(), key=lambda kv: min(p["next_at"] for p in kv[1])):
        tickers = sorted({t for p in ps for t in (p.get("tickers") or [])})
        out.append((mode, [p.get("item") or p["sheet"] for p in ps], tickers))
    return out


def opts_for(mode, sheets):
    """取り直しのジョブに渡す指定。原本は使い回さない・当日取得済みでも取る・待たない。"""
    o = {"reuse_raw": False, "skip_fetched": False, "resume_enabled": False, "_refetch": True}
    if mode in ITEM_MODES:
        o["include"] = list(sheets)
    if mode == "kabutan_night":
        o["kabutan_items"] = list(sheets)
    gate = MODES.get(mode, {}).get("gate")
    if gate:
        o[gate] = True
    return o


def expire(now=None):
    """締め切りを過ぎた予定を終える。"""
    now = now or datetime.now()
    stamp = now.isoformat(timespec="seconds")
    with _LOCK:
        s = load_state()
        gone = [k for k, p in s["plans"].items() if (p.get("until") or "") < stamp]
        for k in gone:
            _end(s, k, "締め切りまでに更新されませんでした", now)
        if gone:
            _save(s)
    return gone


def _plans_of(s, mode, items):
    items = set(items)
    return [(k, p) for k, p in s["plans"].items()
            if p.get("mode") == mode and (p.get("item") or p.get("sheet")) in items]


def started(mode, sheets, now=None):
    """取り直しを始めたら回数を数える。sheets は項目名。"""
    now = now or datetime.now()
    with _LOCK:
        s = load_state()
        for _k, p in _plans_of(s, mode, sheets):
            if p is not None:
                p["tries"] = int(p.get("tries") or 0) + 1
                p["last_at"] = now.isoformat(timespec="seconds")
                # 次の予定は取り終わったときの plan で決める。終わらずに落ちたときのため仮に進める
                p["next_at"] = (now + timedelta(minutes=DEFAULT_EVERY)).isoformat(timespec="seconds")
        _save(s)


def finished(job, mode, sheets, now=None):
    """取り直しのジョブが終わったら呼ぶ。アクセス制限ならその日は止める。
    取れなかった表が残っていれば「失敗」として回数だけ進む（次は plan か expire が決める）。"""
    now = now or datetime.now()
    text = f"{getattr(job, 'note', '') or ''} {getattr(job, 'state', '')}"
    limited = getattr(job, "state", "") == "blocked" or any(w in text for w in ("アクセス制限", "403", "429"))
    with _LOCK:
        s = load_state()
        if limited:
            s["paused"][mode] = now.date().isoformat()
            for k, _p in _plans_of(s, mode, sheets):
                _end(s, k, "アクセス制限を受けたので、きょうはやめました", now)
        _save(s)


def tick(now, start, cfg=None):
    """20秒ごとに呼ぶ。取り直す予定があれば1本だけ始める。start(mode, tickers, opts, on_finish) → job か None。"""
    if cfg is not None and not cfg.get("refetch_enabled", True):
        return None
    expire(now)
    for mode, sheets, tickers in due(now):
        if mode not in MODES:
            cancel(f"{mode}|*")
            continue
        job = start(mode, tickers or ["BULK"], opts_for(mode, sheets),
                    lambda j, m=mode, sh=sheets: finished(j, m, sh))
        if job is None:
            return None                                 # ほかの取得が動いている。次の回に
        started(mode, sheets, now)
        try:
            job.log("info", f"[取り直し] 更新されていなかった {len(sheets)} 件を取り直します："
                            + "・".join(sheets[:10]) + ("ほか" if len(sheets) > 10 else ""))
        except Exception:
            pass
        return mode
    return None


def cancel(key="*"):
    """予定をやめる。key は 'モード|シート'・'モード|*'・'*'。"""
    now = datetime.now()
    with _LOCK:
        s = load_state()
        n = 0
        for k in list(s["plans"]):
            m = k.split("|", 1)[0]
            if key == "*" or k == key or (key.endswith("|*") and m == key[:-2]):
                _end(s, k, "やめました（画面から）", now)
                n += 1
        _save(s)
    return n


def status():
    s = load_state()
    plans = sorted(({"key": k, **{x: p.get(x, "") for x in ("mode", "sheet", "cause", "text", "next_at",
                                                              "until", "tries", "detail", "kind")},
                     "label": MODES.get(p.get("mode"), {}).get("label", p.get("mode"))}
                    for k, p in s["plans"].items()), key=lambda p: p["next_at"])
    return {"plans": plans, "history": s["history"][:20], "paused": s["paused"]}

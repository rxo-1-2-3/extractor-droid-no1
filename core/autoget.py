# -*- coding: utf-8 -*-
"""更新されたら自動で抽出する（「ストップ高ストップ安予想 一覧」の取得先だけ）。

2つのやり方を組み合わせる。
  1. 見張り（WATCHES）… 決まった時間帯に、取得先ごとに軽い1〜4本だけを読み、前に見たときと
     中身（更新日時・日付・件数など）が変わっていたら、その取得先だけを取る。
  2. 決まった時刻（TIMES）… 取引時間中ずっと動く値は「更新された」が毎回になってしまうので、
     区切りの時刻（前場の始まり・終わりなど）に1回ずつ取る。

RSS の見張り（core/watch.py。JPX・JSCC のお知らせを読む）とは別の仕組みで、両方同時に使える。

理念1: ほかの取得が動いている間は見に行かない。間隔の下限は10分。同じホストは1.5秒あける。
       403・429 が返った取得先は、その日はもう見に行かない。
理念3: 「取った」と記録するのは、取得が終わってから。途中で失敗したら次の回にもう一度取る。
理念5: 外部送信はしない。読むだけ。

状態は data/autoget_state.json に残す（起動し直しても、同じ更新を二度取らない）。
"""

import hashlib
import json
import os
import threading
import urllib.error
import urllib.request
from datetime import date, timedelta

from . import listbatch
from .settings import DATA_DIR, MODES

STATE_PATH = os.path.join(DATA_DIR, "autoget_state.json")
MIN_INTERVAL = 10          # 分
MAX_TRIES = 3              # 同じ更新を取り直す回数の上限（ずっと失敗し続けて叩かないように）
HEAVY_CODES = 200          # 証券コードがこれより多いとき、銘柄ごとに取るものは1日1回だけにする
_LOCK = threading.RLock()


# ── 見張りの1件ずつの見方。返すのは「中身が変わると変わる文字列」。まだ出ていなければ "" ──
def _sha(raw):
    if not isinstance(raw, bytes):
        raw = json.dumps(raw, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:20]


def _head(url):
    """HEAD で更新日時（ETag・Last-Modified）だけを読む。どちらも無い・HEAD 不可なら本体を読んで指紋にする。"""
    from . import bulk
    req = urllib.request.Request(url, headers=bulk.HEADERS, method="HEAD")
    bulk._throttle(url)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            tag, mod = r.headers.get("ETag"), r.headers.get("Last-Modified")
            if tag or mod:
                return f"{tag or ''}|{mod or ''}|{r.headers.get('Content-Length') or ''}"
    except urllib.error.HTTPError as e:
        if e.code in (403, 429):
            raise RuntimeError(f"アクセス制限({e.code})") from e
        if e.code not in (400, 405, 501):
            raise
    return _sha(bulk._get(url))


def _probe_taisyaku(today):
    from . import bulk
    return _sha([_head(bulk.TAISYAKU_BASE + p) for p in bulk.TAISYAKU_FALLBACK.values()])


def _probe_tdnet(today):
    from . import bulk, tdnet
    try:
        raw = bulk._get(tdnet.LIST_URL.format(page=1, date=today.strftime("%Y%m%d")))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return ""                                   # きょうの一覧がまだ無い
        raise
    p = tdnet._parse_list_page(raw.decode("utf-8", errors="replace"))
    return _sha([today.isoformat(), p.total_count, p.rows[:5]]) if p.rows else ""


def _probe_karauri(today):
    from . import bulk
    rows = bulk._karauri_parse(bulk._get(bulk.KARAURI_PAGES[0][1]).decode("utf-8", errors="ignore"))
    return _sha(rows) if rows else ""


def _probe_jpxnews(today):
    from . import bulk
    return _head(bulk.JPXNEWS_BASE + "news_ym_00.json")


def _probe_odx(today):
    from . import bulk
    upd, items = bulk._odx_list()
    sig = [upd, items[:1]]
    for code in ("F5020", "F4000"):                     # 信用残高・信用規制（ほかも同じ頃に変わる）
        bulk._throttle(bulk.ODX_CONTENTS_API)
        j = bulk._odx_json(bulk.ODX_CONTENTS_API + code)
        sig.append([j.get("filename"), j.get("updatetime")])
    return _sha(sig)


def _probe_jax(index):
    def probe(today):
        from . import bulk
        _name, _session, path, page = bulk.JAX_API_LISTS[index]
        data, _url = bulk._jax_api_json(path, page, {"page_size": 100, "page": 1, "search": ""})
        rows = data.get("results") if isinstance(data, dict) else None
        return _sha([data.get("count"), rows]) if rows else ""
    return probe


def _probe_jpts(sheet, prev):
    """日付入りのファイルが出たかを見る。無い日付は404か、サイトの普通のページが返る。"""
    def probe(today):
        from . import bulk
        from .utils import prev_business_day
        day = prev_business_day(today) if prev else today
        url = dict(bulk.JPTS_DATED_CSV)[sheet].format(date=day.isoformat())
        try:
            raw = bulk._get(url, timeout=60)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return ""
            raise
        return "" if not raw or bulk._looks_like_site_page(raw) else f"{day.isoformat()}|{_sha(raw)}"
    return probe


# (キー, 名前, モード, 見る時間帯, 日の決まり, 見方, 子ジョブへの指定)
#   日の決まり: biz=営業日 / after=前の日が営業日（夜間の分は翌朝に出る）
_JPTS_EVENING = (listbatch.JPTS_DAY_BASE + listbatch.JPTS_FSA_DAY + listbatch.JPTS_CREDIT
                 + listbatch.JPTS_STATS)
_JPTS_MORNING = listbatch.JPTS_NIGHT_LIVE + listbatch.JPTS_NIGHT_BASE + listbatch.JPTS_FSA_NIGHT
_JAX_NIGHT = ["JAX_全銘柄_ナイト", "JAX_売買停止銘柄_ナイト", "JAX_空売り規制トリガー抵触_ナイト",
              "JAX_PTS信用取引禁止銘柄", "JAX_PTS信用残高日々公表銘柄", "JAX_銘柄一覧API_ナイト",
              "JAX_銘柄別信用取引残高", "JAX_日々公表信用取引残高", "JAX_信用取引現在高",
              "JAX_株式相場表", "JAX_相場表一覧"]
WATCHES = [
    ("tdnet", "TDnet適時開示", "tdnet", [("07:00", "23:30")], "biz", _probe_tdnet, {}),
    ("jpxnews", "JPXニュース", "jpxnews", [("08:00", "20:00")], "biz", _probe_jpxnews, {}),
    ("taisyaku", "日証金", "taisyaku", [("08:00", "13:30"), ("16:00", "23:50")], "biz", _probe_taisyaku, {}),
    ("karauri", "空売り機関（karauri.net）", "karauri", [("17:00", "23:50")], "biz", _probe_karauri, {}),
    ("odx", "ODX 日報・信用残", "odx", [("08:00", "10:00"), ("16:00", "23:50")], "biz", _probe_odx, {}),
    ("jax_day", "JapanAlternativeX デイ", "jax", [("07:00", "10:00")], "biz", _probe_jax(0),
     {"include": listbatch.JAX_DAY}),
    ("jax_night", "JapanAlternativeX ナイト・信用残", "jax", [("16:30", "23:50")], "biz", _probe_jax(1),
     {"include": _JAX_NIGHT}),
    ("jpts_day", "Japannext 昼の確定分・信用残", "jpts", [("17:00", "23:50")], "biz",
     _probe_jpts("FSA四本値_昼", False), {"include": _JPTS_EVENING, "skip_fetched": False}),
    ("jpts_night", "Japannext 夜の確定分", "jpts", [("02:00", "13:00")], "after",
     _probe_jpts("FSA四本値_夜", True), {"include": _JPTS_MORNING, "skip_fetched": False}),
]

# (時刻, この時刻までなら追いかける, モード, 日の決まり, 取るもの)
_RT = ["pts", "kabutan_night", "tvscan", "jpts"]        # 取引時間中ずっと動くもの
_M = listbatch.MERGES
TIMES = [
    ("06:20", "08:30", "batch_list_morning", "after", ["kabutan_night", "jpxdetail"] + _M),
    ("08:45", "09:10", "batch_list_am_open", "biz", ["jpxquote"]),       # 投資指標は8:30ごろ更新
    ("09:20", "11:00", "batch_list_am_open", "biz", _RT + ["jpxquote"]),
    ("11:50", "12:25", "batch_list_am_close", "biz", _RT + ["jpxquote"] + _M),
    ("12:50", "14:30", "batch_list_pm", "biz", _RT + ["jpxquote"]),
    ("15:50", "23:00", "batch_list_close", "biz", ["pts", "tvscan", "jpts", "jpxquote"] + _M),
    ("16:50", "23:30", "batch_list_after", "biz", ["pts", "kabutan_night", "jpts"]),   # PTS昼は16:30まで
    ("20:40", "23:55", "batch_list_evening", "biz", _M),                 # 夕方に出た分をまとめに入れる
]
# 銘柄が多いとき（HEAVY_CODES より多い）に、銘柄ごとの取得を残す時刻。ほかの時刻では外す
_HEAVY_OK = {"jpxquote": {"15:50"}, "jpxdetail": set()}


# ── 状態の読み書き ─────────────────────────────────────────────────────────
def load_state():
    with _LOCK:
        try:
            with open(STATE_PATH, encoding="utf-8") as f:
                s = json.load(f)
            if isinstance(s, dict) and all(isinstance(s.get(k, {}), dict) for k in ("watch", "times")):
                return {"watch": s.get("watch", {}), "times": s.get("times", {})}
        except (OSError, ValueError):
            pass                                        # 無い・壊れている → 最初から
        return {"watch": {}, "times": {}}


def _update(section, key, **values):
    with _LOCK:
        s = load_state()
        s[section].setdefault(key, {}).update(values)
        tmp = STATE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(s, f, ensure_ascii=False, indent=1)
        os.replace(tmp, STATE_PATH)


# ── 判断 ─────────────────────────────────────────────────────────────────
def _day_ok(rule, day, is_business):
    return is_business(day if rule == "biz" else day - timedelta(days=1))


def _codes(cfg):
    return [c for c in (cfg.get("autoget_codes") or []) if str(c).strip()]


def _interval(cfg):
    return max(int(cfg.get("autoget_interval_min", 15) or 15), MIN_INTERVAL)


def _list_mode(key, now):
    """見張りで取ったものが、どのボタンと同じ日の分かの基準（core/freshness.py が使う）。"""
    morning = key in ("jax_day", "jpts_night") or now.hour < 16
    return "batch_list_morning" if morning else "batch_list_evening"


def include_for(cfg, hhmm, include):
    """その時刻に実際に取るもの。証券コードが空なら銘柄ごとの取得を外し、多いときは回数を減らす。"""
    n = len(_codes(cfg))
    out = []
    for m in include:
        if MODES[m].get("tickers") and (n == 0 or (n > HEAVY_CODES and hhmm not in _HEAVY_OK.get(m, ()))):
            continue
        out.append(m)
    return out


def due_time(cfg, now, state, is_business):
    """いま動かす「決まった時刻」の1件。無ければ None。"""
    hm = now.strftime("%H:%M")
    for at, until, mode, rule, include in TIMES:
        if not (at <= hm <= until) or not _day_ok(rule, now.date(), is_business):
            continue
        if (state["times"].get(at) or {}).get("day") == now.date().isoformat():
            continue
        got = include_for(cfg, at, include)
        if got:
            return at, mode, got
    return None


def due_watches(cfg, now, state, is_business):
    """いま見に行く取得先（前に見てから間隔があいたもの）。長く見ていない順。"""
    every = _interval(cfg) * 60
    hm, out = now.strftime("%H:%M"), []
    for w in WATCHES:
        key, _name, _mode, windows, rule, _probe, _opts = w
        st = state["watch"].get(key) or {}
        if not any(a <= hm <= b for a, b in windows) or not _day_ok(rule, now.date(), is_business):
            continue
        if st.get("paused_day") == now.date().isoformat():
            continue                                    # きょうはアクセス制限を受けた
        last = float(st.get("checked_ts") or 0)
        if 0 <= now.timestamp() - last < every:
            continue
        out.append((last, w))
    return [w for _t, w in sorted(out, key=lambda x: x[0])]


def _limited(text):
    return any(w in str(text) for w in ("アクセス制限", "403", "429"))


def _finish_watch(key, sig, tries, day):
    def done(job):
        text = job.note or ""
        good = job.state in ("done", "partial")
        v = {"result": "取得しました" if job.state == "done" else f"一部だけ取れました（{text}）" if good else f"失敗（{text or job.state}）", "job_id": job.id}
        if good or tries >= MAX_TRIES:
            v.update(sig=sig, tries=0)
        else:
            v.update(tries=tries)
        if _limited(text):
            v["paused_day"] = day
        _update("watch", key, **v)
    return done


def tick(cfg, now, start, is_business):
    """20秒ごとに1回呼ばれる。取得を1本始めたら、その印（時刻かキー）を返す。

    start(mode, opts, on_finish) は app.py が渡す。始められなければ None が返る。
    """
    state = load_state()
    stamp = now.strftime("%Y-%m-%d %H:%M")
    t = due_time(cfg, now, state, is_business)
    if t:
        at, mode, include = t
        job = start(mode, {"batch_include": include},
                    lambda j: _update("times", at, result="取得しました" if j.state == "done"
                                      else f"終わり（{j.note or j.state}）"))
        if job is None:
            return None                                 # ほかの取得が動いている。次の回に
        _update("times", at, day=now.date().isoformat(), ran_at=stamp, job_id=job.id)
        print(f"  [自動抽出] {at} {MODES[mode]['label']} を始めました", flush=True)
        return at

    for key, name, mode, _win, _rule, probe, opts in due_watches(cfg, now, state, is_business):
        st = state["watch"].get(key) or {}
        seen = {"checked_ts": now.timestamp(), "checked_at": stamp}
        try:
            sig = probe(now.date())
        except Exception as e:
            why = f"{type(e).__name__}: {str(e)[:120]}"
            _update("watch", key, **seen, result=f"見に行けませんでした（{why}）",
                    **({"paused_day": now.date().isoformat()} if _limited(why) else {}))
            continue
        if not sig or sig == st.get("sig"):
            _update("watch", key, **seen, **({"result": "まだ出ていません"} if not sig else {}))
            continue
        tries = (int(st.get("tries") or 0) if st.get("trying") == sig else 0) + 1
        job = start(mode, {**opts, "list_mode": _list_mode(key, now)}, _finish_watch(key, sig, tries, now.date().isoformat()))
        if job is None:
            return None                                 # 見た時刻を進めない＝次の回にもう一度
        _update("watch", key, **seen, trying=sig, ran_at=stamp, job_id=job.id)
        print(f"  [自動抽出] {name} が更新されたので取ります", flush=True)
        return key
    return None


def status(cfg):
    """画面用。取得先ごとに、見る時間帯・最後に見た時刻・最後に取った時刻・結果。"""
    state = load_state()
    n = len(_codes(cfg))
    today = date.today().isoformat()
    watches = [{"key": k, "label": name, "windows": "・".join(f"{a}〜{b}" for a, b in win),
                "checked_at": st.get("checked_at", ""), "ran_at": st.get("ran_at", ""),
                "result": ("アクセス制限のため、きょうは見に行きません"
                           if st.get("paused_day") == today else st.get("result", ""))}
               for k, name, _m, win, _r, _p, _o in WATCHES
               for st in [state["watch"].get(k) or {}]]
    times = [{"time": at, "label": "・".join(MODES[m]["label"] for m in include_for(cfg, at, inc)),
              "ran_at": st.get("ran_at", ""), "result": st.get("result", "")}
             for at, _u, _m, _r, inc in TIMES
             for st in [state["times"].get(at) or {}] if include_for(cfg, at, inc)]
    return {"enabled": bool(cfg.get("autoget_enabled")), "codes": n, "heavy_codes": HEAVY_CODES,
            "interval_min": _interval(cfg),
            "watches": watches, "times": times}

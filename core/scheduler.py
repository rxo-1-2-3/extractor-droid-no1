# -*- coding: utf-8 -*-
"""自動トリガーと銘柄マスター月次更新の「いま動かすべきか」だけを決める。

app.py の常駐ループから判断だけ切り出してある。理由は2つ。
  ・時刻を差し替えて試せる（通信もDBも触らない。必要なものは全部引数で受け取る）
  ・ループが遅れたときの取りこぼしを直せる（下記）

取りこぼしについて。常駐ループは20秒ごとに回るが、同じループの中でRSSの見張りも
しているため、1周に1分以上かかることがある（5フィード×間隔1.5秒＋通信待ち、
相手が無反応なら30秒×5）。時刻が「ちょうど一致」したときだけ動かす作りだと、
その1分を飛ばしたまま二度と動かない。そこで「設定時刻を過ぎてから
trigger_catchup_min 分までは追いかけて動かす」ようにしている。
"""

from datetime import datetime

CATCHUP_MIN = 10          # 既定の追いかけ時間（分）。設定 trigger_catchup_min で変えられる
MONTHLY_DAY_MAX = 28      # 月末のずれを避けるため28日までに丸める


def parse_hhmm(raw):
    """'8:45' '08:45' '0845' → (8, 45)。読めなければ None。"""
    s = str(raw or "").strip()
    if not s:
        return None
    if ":" in s:
        h, _, m = s.partition(":")
    elif len(s) == 4 and s.isdigit():
        h, m = s[:2], s[2:]
    else:
        return None
    try:
        hh, mm = int(h), int(m)
    except ValueError:
        return None
    return (hh, mm) if 0 <= hh <= 23 and 0 <= mm <= 59 else None


def _catchup(cfg):
    try:
        v = int(cfg.get("trigger_catchup_min", CATCHUP_MIN) or CATCHUP_MIN)
    except (TypeError, ValueError):
        v = CATCHUP_MIN
    if v <= 0:
        v = CATCHUP_MIN          # 0や負は書き間違い。既定に戻す（1分にすると取りこぼす）
    return min(v, 180)


def trigger_entries(cfg):
    """自動トリガーの (時刻の書き方, モード) の一覧。

    trigger_times の各時刻は trigger_mode（従来どおり）。trigger_plan の各行
    ["HH:MM", "モード"] はその行のモード。同じ時刻が両方にあれば trigger_plan が勝つ
    （1分に動かすのは1本だけ）。読めない行は時刻の書き方をそのまま返し、呼び元がスキップ理由を出す。
    """
    default = str(cfg.get("trigger_mode") or "batch")
    out, seen = [], {}
    for raw in (cfg.get("trigger_plan") or []):
        if isinstance(raw, (list, tuple)) and len(raw) == 2:
            t, m = str(raw[0]), str(raw[1] or default)
        elif isinstance(raw, dict):
            t, m = str(raw.get("time", "")), str(raw.get("mode") or default)
        else:
            t, m = str(raw), default
        hm = parse_hhmm(t)
        k = f"{hm[0]:02d}:{hm[1]:02d}" if hm else f"bad:{t}"
        if k in seen:
            continue
        seen[k] = len(out)
        out.append((t, m))
    for raw in (cfg.get("trigger_times") or []):
        hm = parse_hhmm(raw)
        k = f"{hm[0]:02d}:{hm[1]:02d}" if hm else f"bad:{raw}"
        if k in seen:
            continue
        seen[k] = len(out)
        out.append((str(raw), default))
    return out


def due_triggers(cfg, now, fired, running=False, is_business=None, mode_ok=None):
    """自動トリガーで動かすものを決める。

    返り値: [{"key", "mode", "time", "skip"}]
      skip が空なら動かす。入っていればその理由（動かさないがログに出す）。
      どちらも key を fired に入れて、同じ分で何度も繰り返さないようにする。

    引数で受け取るもの（この関数は自分では調べない）
      fired       … すでに処理した key の集合
      running     … ほかのジョブが動いているか
      is_business … 営業日judgment の関数（date -> bool）
      mode_ok     … そのモードを自動実行できるか（mode -> bool）
    """
    out = []
    if not cfg.get("trigger_enabled"):
        return out
    catchup = _catchup(cfg)
    for raw, mode in trigger_entries(cfg):
        hm = parse_hhmm(raw)
        if hm is None:
            key = f"{now:%Y-%m-%d} bad:{raw}"
            if key not in fired:
                out.append({"key": key, "mode": mode, "time": str(raw),
                            "skip": f"時刻の書き方が読めません（{raw}）"})
            continue
        sched = now.replace(hour=hm[0], minute=hm[1], second=0, microsecond=0)
        late_min = (now - sched).total_seconds() / 60.0
        if late_min < 0 or late_min > catchup:
            continue                       # まだ来ていない／追いかける時間を過ぎた
        key = f"{now:%Y-%m-%d} {hm[0]:02d}:{hm[1]:02d}"
        if key in fired:
            continue
        hhmm = f"{hm[0]:02d}:{hm[1]:02d}"
        if cfg.get("trigger_holiday_skip", True) and is_business and not is_business(now.date()):
            out.append({"key": key, "mode": mode, "time": hhmm, "skip": "休業日"})
        elif running:
            out.append({"key": key, "mode": mode, "time": hhmm, "skip": "ほかのジョブが実行中"})
        elif mode_ok and not mode_ok(mode):
            out.append({"key": key, "mode": mode, "time": hhmm,
                        "skip": f"モード {mode} は自動実行に対応していません"})
        else:
            out.append({"key": key, "mode": mode, "time": hhmm, "skip": ""})
    return out


def due_monthly(cfg, now, fired, running=False, is_business=None, done_this_month=False):
    """銘柄マスターの月次更新を動かすか決める。

    設定日が土日・休業日でも取り逃がさない。設定日以降の最初の営業日に動かす
    （「設定日かつ営業日」だけを見ると、その月はまるごと飛ぶ）。
    返り値: {"key", "mode", "day", "skip"} か None。
    """
    if not cfg.get("jlist_monthly_enabled"):
        return None
    try:
        day = int(cfg.get("jlist_monthly_day", 1) or 1)
    except (TypeError, ValueError):
        day = 1
    day = max(1, min(day, MONTHLY_DAY_MAX))
    if now.day < day:
        return None
    key = f"jlist-{now:%Y-%m}"
    if key in fired:
        return None
    if done_this_month:
        return {"key": key, "mode": "jlist", "day": day, "skip": "今月はすでに取得済み"}
    if is_business and not is_business(now.date()):
        return None                        # 次の営業日まで待つ（keyは消費しない）
    if running:
        return {"key": key, "mode": "jlist", "day": day, "skip": "ほかのジョブが実行中"}
    return {"key": key, "mode": "jlist", "day": day, "skip": ""}


def prune_fired(fired, keep=400):
    """fired が膨らみすぎたときに古い分だけ落とす。

    まるごと clear() にすると、同じ分のうちに消えた場合に二度動かしてしまう。
    key は先頭が日付（YYYY-MM-DD か jlist-YYYY-MM）なので、文字列順で古い方から落とす。
    """
    if len(fired) <= keep:
        return fired
    return set(sorted(fired)[-keep:])


def next_run_at(cfg, now=None, is_business=None):
    """次に自動トリガーが動く予定時刻（画面表示用）。無ければ None。"""
    if not cfg.get("trigger_enabled"):
        return None
    now = now or datetime.now()
    times = [parse_hhmm(t) for t, _m in trigger_entries(cfg)]
    times = sorted({t for t in times if t})
    if not times:
        return None
    for add_days in range(0, 14):
        day = (now + _days(add_days)).date()
        if cfg.get("trigger_holiday_skip", True) and is_business and not is_business(day):
            continue
        for hh, mm in times:
            when = datetime(day.year, day.month, day.day, hh, mm)
            if when > now:
                return when
    return None


def plan_summary(cfg):
    """画面・ログ用「05:30 ストップ予想 予想直前 / 17:30 …」。"""
    from .settings import MODES
    rows = []
    for t, m in trigger_entries(cfg):
        hm = parse_hhmm(t)
        if hm:
            rows.append((hm, MODES.get(m, {}).get("label", m)))
    return " / ".join(f"{h:02d}:{mm:02d} {label}" for (h, mm), label in sorted(rows))


def _days(n):
    from datetime import timedelta
    return timedelta(days=n)

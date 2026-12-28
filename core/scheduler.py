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

from datetime import date, datetime, timedelta

CATCHUP_MIN = 10          # 既定の追いかけ時間（分）。設定 trigger_catchup_min で変えられる
# 仲良し君用の2本を追いかける終わりの時刻（trigger_catchup_min より長く追いかける）。
#   朝  … 取得は7分ほど（2026-12-25 の実績）。当日の予想に使えるのは 8:30 までに終わった分
#   夕方 … 取得は2時間10分ほど。仲良し君の答え合わせは 22:20 まで待つ。15:50 に始まる
#          「一覧 大引け」（更新されたら自動で抽出）が 17:30 にまだ動いていることがあるため
CHASE_UNTIL = {"batch_stop_pre": (8, 15), "batch_stop": (20, 0)}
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


def _catchup_for(cfg, mode, hm):
    """その予定を追いかける時間（分）。

    仲良し君用の2本だけは CHASE_UNTIL まで追いかける。PCの起動が遅れた・ほかの取得が長引いた日も、
    間に合ううちは取るため。ほかの予定は trigger_catchup_min のまま。
    """
    base, until = _catchup(cfg), CHASE_UNTIL.get(mode)
    return max(base, until[0] * 60 + until[1] - (hm[0] * 60 + hm[1])) if until else base


# 仲良し君（ストップ高・安の予想）が読む2本。画面の「仲良し君用の自動取得を入れる」が入れる。
STOP_PLAN = [["05:30", "batch_stop_pre"], ["17:30", "batch_stop"]]


def stop_plan_patch(cfg):
    """仲良し君用の自動取得を入れるための設定の差分。

    ほかのモードの予定は残す。外すのは「一括抽出」（batch）の実行時刻だけ
    （何時間もかかり、その間はほかの取得を始められないため）。
    """
    stop_modes = {m for _t, m in STOP_PLAN}
    stop_times = {t for t, _m in STOP_PLAN}
    keep = []
    for row in (cfg.get("trigger_plan") or []):
        if not (isinstance(row, (list, tuple)) and len(row) == 2):
            continue
        hm = parse_hhmm(row[0])
        if hm is None or row[1] in stop_modes or row[1] == "batch" or "%02d:%02d" % hm in stop_times:
            continue
        keep.append(["%02d:%02d" % hm, row[1]])
    times = list(cfg.get("trigger_times") or [])
    if str(cfg.get("trigger_mode") or "batch") == "batch":
        times = []
    return {"trigger_enabled": True, "trigger_times": times,
            "trigger_plan": sorted([list(r) for r in STOP_PLAN] + keep)}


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
        catchup = _catchup_for(cfg, mode, hm)
        if late_min < 0 or late_min > catchup:
            continue                       # まだ来ていない／追いかける時間を過ぎた
        key = f"{now:%Y-%m-%d} {hm[0]:02d}:{hm[1]:02d}"
        if key in fired:
            continue
        hhmm = f"{hm[0]:02d}:{hm[1]:02d}"
        if cfg.get("trigger_holiday_skip", True) and is_business and not is_business(now.date()):
            out.append({"key": key, "mode": mode, "time": hhmm, "skip": "休業日"})
        elif running:
            # 追いかける時間が残っているうちは wait=True（呼び元は見送りにせず、終わるのを待つ）
            out.append({"key": key, "mode": mode, "time": hhmm, "skip": "ほかのジョブが実行中",
                        "wait": late_min < catchup - 1})
        elif mode_ok and not mode_ok(mode):
            out.append({"key": key, "mode": mode, "time": hhmm,
                        "skip": f"モード {mode} は自動実行に対応していません"})
        else:
            out.append({"key": key, "mode": mode, "time": hhmm, "skip": ""})
    return out


def missed_triggers(cfg, now, events, is_business=None, days=1, since=None):
    """時刻を過ぎたのに、動いた記録も見送った記録も無いもの（ツールが起動していなかった・スリープ中だった）。

    events … 記録してある (日付, 時刻) の集合（core/triggerlog.py）。days … きょうから何日前まで見るか。
    since  … 自動取得をオンにした・時刻を変えた日時。それより前の時刻は数えない。
    """
    out = []
    if not cfg.get("trigger_enabled"):
        return out
    for back in range(days - 1, -1, -1):
        day = now.date() - timedelta(days=back)
        if cfg.get("trigger_holiday_skip", True) and is_business and not is_business(day):
            continue
        for raw, mode in trigger_entries(cfg):
            hm = parse_hhmm(raw)
            if hm is None:
                continue
            at = datetime(day.year, day.month, day.day, *hm)
            late = timedelta(minutes=_catchup_for(cfg, mode, hm) + 1)
            hhmm = f"{hm[0]:02d}:{hm[1]:02d}"
            if at + late < now and (since is None or at >= since) and (day.isoformat(), hhmm) not in events:
                out.append({"day": day.isoformat(), "time": hhmm, "mode": mode})
    return out


# ── 週次トリガー（曜日を決めて週1回） ──────────────────────────────────────
# 日次トリガーとは別の仕組み。日次は「1つのモードを毎日」だが、週1回しか更新
# されないもの（株券等貸借の週間など）を取るには曜日で指定したい。両方同時に
# 使えるよう、日次の設定には手を付けずに足している。
WEEKDAY_JP = ("月", "火", "水", "木", "金", "土", "日")      # Python の weekday() と同じ並び
_WEEKDAY_ALIASES = {}
for _i, _ja in enumerate(WEEKDAY_JP):
    for _form in (_ja, _ja + "曜", _ja + "曜日", str(_i),
                  ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[_i],
                  ("monday", "tuesday", "wednesday", "thursday",
                   "friday", "saturday", "sunday")[_i]):
        _WEEKDAY_ALIASES[_form] = _i
WEEKLY_SHIFT_MAX = 6          # 休業日でずらすのは最大6日（翌週に食い込ませない）


def parse_weekday(raw):
    """'木' '木曜' '木曜日' 'thu' 'Thursday' '3' → 3。読めなければ None。"""
    s = str(raw or "").strip().lower()
    return _WEEKDAY_ALIASES.get(s)


def weekday_jp(n):
    """0→'月' …… 6→'日'。範囲外は '?'。"""
    return WEEKDAY_JP[n] if isinstance(n, int) and 0 <= n <= 6 else "?"


def parse_weekly_rule(raw):
    """週次トリガーの1件を読む。

    受け取る形: ['木', '09:00', 'kabutaiw'] / {'weekday':…, 'time':…, 'mode':…}
    戻り値: {'weekday': 3, 'time': (9, 0), 'mode': 'kabutaiw'} か
            {'error': '理由'}（書き間違いは黙って捨てずに画面へ出す）
    """
    if isinstance(raw, dict):
        wd, tm, mode = raw.get("weekday"), raw.get("time"), raw.get("mode")
    elif isinstance(raw, (list, tuple)) and len(raw) >= 3:
        wd, tm, mode = raw[0], raw[1], raw[2]
    else:
        return {"error": f"書き方が読めません（{raw}）"}
    day = parse_weekday(wd)
    if day is None:
        return {"error": f"曜日が読めません（{wd}）"}
    hm = parse_hhmm(tm)
    if hm is None:
        return {"error": f"時刻が読めません（{tm}）"}
    mode = str(mode or "").strip()
    if not mode:
        return {"error": "実行する内容が空です"}
    return {"weekday": day, "time": hm, "mode": mode}


def _shift_to_business(day, is_business, holiday):
    """休業日のときに実際に動かす日を返す。動かさないなら None。

    holiday: 'shift'＝次の営業日にずらす（既定）／'skip'＝その週は見送る／
             'run'＝休業日でも動かす
    週1回しか出ないものは、休業日にぶつかっただけで飛ばすとその週が丸ごと抜ける。
    だから既定はずらす方にしてある。
    """
    if holiday == "run" or not is_business:
        return day
    if is_business(day):
        return day
    if holiday == "skip":
        return None
    for add in range(1, WEEKLY_SHIFT_MAX + 1):
        nxt = day + timedelta(days=add)
        if is_business(nxt):
            return nxt
    return None


def due_weekly(cfg, now, fired, running=False, is_business=None, mode_ok=None):
    """週次トリガーで動かすものを決める。返り値は due_triggers と同じ形。

    key は「その週の1件」なので、休業日でずれても二度は動かない。
    """
    out = []
    if not cfg.get("weekly_enabled"):
        return out
    holiday = str(cfg.get("weekly_holiday") or "shift")
    catchup = _catchup(cfg)
    monday = now.date() - timedelta(days=now.weekday())
    for raw in (cfg.get("weekly_rules") or []):
        rule = parse_weekly_rule(raw)
        if "error" in rule:
            key = f"{now:%Y-%m-%d} weekly-bad:{raw}"
            if key not in fired:
                out.append({"key": key, "mode": "", "time": str(raw),
                            "skip": f"週次トリガーの{rule['error']}"})
            continue
        hh, mm = rule["time"]
        hhmm = f"{hh:02d}:{mm:02d}"
        # 今週と先週の分を見る。日曜指定が月曜へずれた場合も取りこぼさない。
        for back in (0, 7):
            base = monday + timedelta(days=rule["weekday"] - back)
            iso = base.isocalendar()
            key = f"weekly-{rule['mode']}-{iso[0]}W{iso[1]:02d}-{hhmm}"
            if key in fired:
                continue
            run_day = _shift_to_business(base, is_business, holiday)
            if run_day is None or run_day != now.date():
                continue
            sched = datetime(run_day.year, run_day.month, run_day.day, hh, mm)
            late_min = (now - sched).total_seconds() / 60.0
            if late_min < 0 or late_min > catchup:
                continue
            note = "" if run_day == base else f"（{weekday_jp(rule['weekday'])}曜が休業日のため）"
            if running:
                out.append({"key": key, "mode": rule["mode"], "time": hhmm,
                            "skip": "ほかのジョブが実行中"})
            elif mode_ok and not mode_ok(rule["mode"]):
                out.append({"key": key, "mode": rule["mode"], "time": hhmm,
                            "skip": f"モード {rule['mode']} は自動実行に対応していません"})
            else:
                out.append({"key": key, "mode": rule["mode"], "time": hhmm,
                            "skip": "", "note": note})
            break
    return out


def weekly_summary(cfg):
    """画面に出す用の一覧。[{'weekday':'木','time':'09:00','mode':…,'error':…}]"""
    out = []
    for raw in (cfg.get("weekly_rules") or []):
        rule = parse_weekly_rule(raw)
        if "error" in rule:
            out.append({"weekday": "", "time": "", "mode": "", "error": rule["error"]})
        else:
            out.append({"weekday": weekday_jp(rule["weekday"]),
                        "time": "%02d:%02d" % rule["time"],
                        "mode": rule["mode"], "error": ""})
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
    """次に自動トリガーが動く予定時刻（画面表示用）。無ければ None。

    日次と週次の両方を見て、早い方を返す。
    """
    now = now or datetime.now()
    best = None
    if cfg.get("trigger_enabled"):
        # 時刻ごとのモード（trigger_plan）の時刻も含める
        times = sorted({t for t in (parse_hhmm(t) for t, _m in trigger_entries(cfg)) if t})
        if times:
            for add_days in range(0, 14):
                day = (now + _days(add_days)).date()
                if cfg.get("trigger_holiday_skip", True) and is_business and not is_business(day):
                    continue
                for hh, mm in times:
                    when = datetime(day.year, day.month, day.day, hh, mm)
                    if when > now:
                        best = when
                        break
                if best:
                    break
    w = next_weekly_at(cfg, now, is_business)
    if w and (best is None or w < best):
        best = w
    return best


def next_weekly_at(cfg, now=None, is_business=None):
    """次に週次トリガーが動く予定時刻。無ければ None。"""
    if not cfg.get("weekly_enabled"):
        return None
    now = now or datetime.now()
    holiday = str(cfg.get("weekly_holiday") or "shift")
    best = None
    for raw in (cfg.get("weekly_rules") or []):
        rule = parse_weekly_rule(raw)
        if "error" in rule:
            continue
        hh, mm = rule["time"]
        monday = now.date() - timedelta(days=now.weekday())
        for week in range(0, 9):
            base = monday + timedelta(days=rule["weekday"] + 7 * week)
            run_day = _shift_to_business(base, is_business, holiday)
            if run_day is None:
                continue
            when = datetime(run_day.year, run_day.month, run_day.day, hh, mm)
            if when > now:
                if best is None or when < best:
                    best = when
                break
    return best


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

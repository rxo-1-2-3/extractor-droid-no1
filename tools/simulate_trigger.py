"""自動トリガーと月次更新を、時刻を動かして試す。

通信もDBも使わない。core/scheduler.py の判断だけを、場面を作って通す。
実機では「アプリを起動したまま待つ」しか確かめる方法がないので、ここで代わりに見る。

推測が混ざっている点を先に書いておく。
  ・営業日かどうかは core/utils.is_business_day をそのまま使う（祝日は設定の holidays）
  ・ループが遅れる場面は、時刻を飛ばして再現している（実際の通信待ちは起こさない）

使い方: python tools/simulate_trigger.py
"""

import sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import scheduler                                    # noqa: E402

OK, NG = "OK", "NG"
_fails = []


def check(name, got, want):
    ok = got == want
    print(f"  [{OK if ok else NG}] {name}")
    if not ok:
        print(f"        得た: {got}")
        print(f"        期待: {want}")
        _fails.append(name)


def biz(d):
    """月〜金を営業日とみなす簡易版（祝日は場面ごとに差し替える）。"""
    return d.weekday() < 5


def case_normal():
    print("\n■ 平日の設定時刻ちょうど")
    cfg = {"trigger_enabled": True, "trigger_times": ["15:30"], "trigger_mode": "batch"}
    now = datetime(2026, 12, 8, 15, 30, 5)            # 火曜
    got = scheduler.due_triggers(cfg, now, set(), is_business=biz, mode_ok=lambda m: True)
    check("1件、スキップなし", [(d["time"], d["skip"]) for d in got], [("15:30", "")])

    print("\n■ 同じ分に何度も回ってきても1回だけ")
    fired = {got[0]["key"]}
    again = scheduler.due_triggers(cfg, now + timedelta(seconds=20), fired,
                                   is_business=biz, mode_ok=lambda m: True)
    check("2回目は出ない", again, [])


def case_loop_delay():
    print("\n■ ループが遅れて設定時刻の分を飛ばした（見張りの通信待ち）")
    cfg = {"trigger_enabled": True, "trigger_times": ["15:30"], "trigger_mode": "batch"}
    # 15:29:50 に1周 → 見張りで2分かかる → 次に見るのは 15:31:55
    got = scheduler.due_triggers(cfg, datetime(2026, 12, 8, 15, 31, 55), set(),
                                 is_business=biz, mode_ok=lambda m: True)
    check("追いかけて実行する", [(d["time"], d["skip"]) for d in got], [("15:30", "")])

    print("\n■ 追いかける時間（既定10分）を過ぎたら動かさない")
    got = scheduler.due_triggers(cfg, datetime(2026, 12, 8, 15, 41, 0), set(),
                                 is_business=biz, mode_ok=lambda m: True)
    check("何も出ない", got, [])

    print("\n■ 追いかける時間は設定で変えられる")
    cfg2 = dict(cfg, trigger_catchup_min=30)
    got = scheduler.due_triggers(cfg2, datetime(2026, 12, 8, 15, 55, 0), set(),
                                 is_business=biz, mode_ok=lambda m: True)
    check("25分遅れでも実行", [d["time"] for d in got], ["15:30"])


def case_skips():
    print("\n■ 見送る場面")
    cfg = {"trigger_enabled": True, "trigger_times": ["15:30"], "trigger_mode": "batch"}
    sun = datetime(2026, 12, 6, 15, 30, 1)           # 日曜
    got = scheduler.due_triggers(cfg, sun, set(), is_business=biz, mode_ok=lambda m: True)
    check("休業日", [d["skip"] for d in got], ["休業日"])

    now = datetime(2026, 12, 8, 15, 30, 1)
    got = scheduler.due_triggers(cfg, now, set(), running=True,
                                 is_business=biz, mode_ok=lambda m: True)
    check("ほかのジョブが実行中", [d["skip"] for d in got], ["ほかのジョブが実行中"])

    got = scheduler.due_triggers(dict(cfg, trigger_mode="jpxdetail"), now, set(),
                                 is_business=biz, mode_ok=lambda m: m != "jpxdetail")
    check("銘柄コードが要るモード", [bool(d["skip"]) for d in got], [True])

    got = scheduler.due_triggers(dict(cfg, trigger_holiday_skip=False), sun, set(),
                                 is_business=biz, mode_ok=lambda m: True)
    check("休業日スキップを切れば動く", [d["skip"] for d in got], [""])

    got = scheduler.due_triggers(dict(cfg, trigger_enabled=False), now, set(),
                                 is_business=biz, mode_ok=lambda m: True)
    check("トリガーを切ってあれば何も出ない", got, [])


def case_times():
    print("\n■ 時刻の書き方")
    for raw, want in (("8:45", (8, 45)), ("08:45", (8, 45)), ("0845", (8, 45)),
                      ("23:59", (23, 59)), ("24:00", None), ("8:60", None),
                      ("", None), ("あさ", None), ("845", None)):
        check(f"{raw!r} → {want}", scheduler.parse_hhmm(raw), want)

    print("\n■ 読めない時刻は黙って捨てずに知らせる")
    cfg = {"trigger_enabled": True, "trigger_times": ["あさ"], "trigger_mode": "batch"}
    got = scheduler.due_triggers(cfg, datetime(2026, 12, 8, 9, 0), set(),
                                 is_business=biz, mode_ok=lambda m: True)
    check("理由が付く", [bool(d["skip"]) for d in got], [True])

    print("\n■ 複数時刻")
    cfg = {"trigger_enabled": True, "trigger_times": ["09:00", "15:30"], "trigger_mode": "batch"}
    got = scheduler.due_triggers(cfg, datetime(2026, 12, 8, 15, 30, 2), set(),
                                 is_business=biz, mode_ok=lambda m: True)
    check("来ている方だけ", [d["time"] for d in got], ["15:30"])


def case_monthly():
    print("\n■ 銘柄マスターの月次更新")
    cfg = {"jlist_monthly_enabled": True, "jlist_monthly_day": 1}
    d = scheduler.due_monthly(cfg, datetime(2026, 12, 1, 9, 0), set(), is_business=biz)
    check("1日が平日なら動く", (d or {}).get("skip"), "")

    print("\n■ 設定日が日曜（ここが直した点）")
    # 2026-11-01 は日曜。旧実装は「1日かつ営業日」を見ていたので11月はまるごと飛んだ。
    d = scheduler.due_monthly(cfg, datetime(2026, 11, 1, 9, 0), set(), is_business=biz)
    check("日曜は待つ（見送りではない）", d, None)
    d = scheduler.due_monthly(cfg, datetime(2026, 11, 2, 9, 0), set(), is_business=biz)
    check("翌営業日に動く", (d or {}).get("skip"), "")

    print("\n■ 今月すでに取れていれば動かさない")
    d = scheduler.due_monthly(cfg, datetime(2026, 12, 1, 9, 0), set(),
                              is_business=biz, done_this_month=True)
    check("理由が付いて見送り", (d or {}).get("skip"), "今月はすでに取得済み")

    print("\n■ 設定日より前には動かない")
    d = scheduler.due_monthly(dict(cfg, jlist_monthly_day=15), datetime(2026, 12, 8, 9, 0),
                              set(), is_business=biz)
    check("8日は何もしない", d, None)

    print("\n■ 設定日の丸め（31日→28日）")
    d = scheduler.due_monthly(dict(cfg, jlist_monthly_day=31), datetime(2026, 12, 28, 9, 0),
                              set(), is_business=biz)
    check("28日に動く", (d or {}).get("day"), 28)


def case_prune():
    print("\n■ 処理済みの記録が増えたとき")
    keys = {f"2026-01-{d:02d} 09:00" for d in range(1, 29)}
    keys |= {f"2026-02-{d:02d} 09:00" for d in range(1, 29)}
    pruned = scheduler.prune_fired(keys, keep=30)
    check("30件に絞る", len(pruned), 30)
    check("新しい方を残す", max(pruned), max(keys))
    check("古い方を落とす", min(keys) in pruned, False)
    small = {"a", "b"}
    check("少ないときはそのまま", scheduler.prune_fired(small, keep=30), small)


def case_next_run():
    print("\n■ 次の実行予定（画面表示用）")
    cfg = {"trigger_enabled": True, "trigger_times": ["09:00", "15:30"]}
    got = scheduler.next_run_at(cfg, datetime(2026, 12, 8, 10, 0), is_business=biz)
    check("同じ日の次の時刻", got, datetime(2026, 12, 8, 15, 30))
    got = scheduler.next_run_at(cfg, datetime(2026, 12, 8, 16, 0), is_business=biz)
    check("翌日の最初の時刻", got, datetime(2026, 12, 9, 9, 0))
    got = scheduler.next_run_at(cfg, datetime(2026, 12, 4, 16, 0), is_business=biz)
    check("金曜の夜は月曜へ飛ぶ", got, datetime(2026, 12, 7, 9, 0))
    check("切ってあれば無し", scheduler.next_run_at({}, datetime(2026, 12, 8, 10, 0)), None)


def case_weekly():
    """週次トリガー（曜日を決めて週1回）。"""
    print("\n■ 週次トリガー")
    # 2026-12 … 7(月) 8(火) 9(水) 10(木) 11(金) 12(土) 13(日)
    cfg = {"weekly_enabled": True, "weekly_rules": [["木", "09:00", "kabutaiw"]]}
    got = scheduler.due_weekly(cfg, datetime(2026, 12, 10, 9, 0), set(), is_business=biz)
    check("木曜9:00に動く", [(d["mode"], d["skip"]) for d in got], [("kabutaiw", "")])
    check("水曜は動かない",
          scheduler.due_weekly(cfg, datetime(2026, 12, 9, 9, 0), set(), is_business=biz), [])
    check("遅れても拾う（9:08）",
          len(scheduler.due_weekly(cfg, datetime(2026, 12, 10, 9, 8), set(), is_business=biz)), 1)
    fired = {scheduler.due_weekly(cfg, datetime(2026, 12, 10, 9, 0), set(),
                                  is_business=biz)[0]["key"]}
    check("同じ週に二度動かない",
          scheduler.due_weekly(cfg, datetime(2026, 12, 10, 9, 5), fired, is_business=biz), [])
    check("翌週はまた動く",
          len(scheduler.due_weekly(cfg, datetime(2026, 12, 17, 9, 0), fired,
                                   is_business=biz)), 1)

    print("\n■ 週次トリガー：休業日に当たったとき")
    # 木曜(12/10)を休業日にする
    nobiz = lambda d: biz(d) and d != date(2026, 12, 10)
    check("木曜が休業日なら動かない",
          scheduler.due_weekly(cfg, datetime(2026, 12, 10, 9, 0), set(), is_business=nobiz), [])
    got = scheduler.due_weekly(cfg, datetime(2026, 12, 11, 9, 0), set(), is_business=nobiz)
    check("翌営業日（金曜）にずれる", [(d["mode"], d["skip"]) for d in got], [("kabutaiw", "")])
    skip = dict(cfg, weekly_holiday="skip")
    check("見送る設定なら金曜も動かない",
          scheduler.due_weekly(skip, datetime(2026, 12, 11, 9, 0), set(), is_business=nobiz), [])
    run = dict(cfg, weekly_holiday="run")
    check("休業日でも実行する設定",
          len(scheduler.due_weekly(run, datetime(2026, 12, 10, 9, 0), set(),
                                   is_business=nobiz)), 1)

    print("\n■ 週次トリガー：8週間ぶん流す（年末年始を休業）")
    hol = {date(2026, 12, 31), date(2027, 1, 1), date(2027, 1, 2), date(2027, 1, 3)}
    nenmatsu = lambda d: d.weekday() < 5 and d not in hol
    fired2, runs = set(), []
    now, end = datetime(2026, 12, 7), datetime(2026, 12, 7) + timedelta(weeks=8)
    while now < end:
        for d in scheduler.due_weekly(cfg, now, fired2, is_business=nenmatsu):
            fired2.add(d["key"])
            if not d["skip"]:
                runs.append(now)
        now += timedelta(minutes=3)        # ループが遅れている想定
    check("8週間でちょうど8回", len(runs), 8)
    check("木曜が休業の週は月曜にずれる",
          [f"{t:%m-%d(%a)}" for t in runs][3], "01-04(Mon)")


def case_weekly_bad():
    """書き間違いを黙って捨てないこと。"""
    print("\n■ 週次トリガー：書き間違い")
    for rule, word in ((["ほ", "09:00", "kabutaiw"], "曜日"),
                       (["木", "99:99", "kabutaiw"], "時刻"),
                       ("まるごと文字列", "読めません")):
        cfg = {"weekly_enabled": True, "weekly_rules": [rule]}
        got = scheduler.due_weekly(cfg, datetime(2026, 12, 10, 9, 0), set(), is_business=biz)
        ok = len(got) == 1 and word in got[0]["skip"]
        check(f"{rule} は理由つきで止まる", ok, True)


def main():
    print("自動トリガー シミュレーション（通信なし・DBなし）")
    for fn in (case_normal, case_loop_delay, case_skips, case_times,
               case_weekly, case_weekly_bad,
               case_monthly, case_prune, case_next_run):
        fn()
    print()
    if _fails:
        print(f"NG {len(_fails)}件: " + " / ".join(_fails))
        return 1
    print("すべて想定どおり")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

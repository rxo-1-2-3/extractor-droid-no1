"""自動トリガーと銘柄マスター月次更新の判断（core/scheduler.py）。

常駐ループから切り出してあるので、時刻を差し替えて確かめられる。
場面を並べた確認は tools/simulate_trigger.py にもある（こちらは回帰防止用）。
"""

import unittest
from datetime import datetime

from core import scheduler


def biz(d):
    return d.weekday() < 5          # 月〜金


BASE = {"trigger_enabled": True, "trigger_times": ["15:30"], "trigger_mode": "batch"}
TUE = datetime(2026, 12, 8, 15, 30, 5)      # 火曜
SUN = datetime(2026, 12, 6, 15, 30, 5)      # 日曜


def due(cfg=None, now=TUE, fired=(), running=False, mode_ok=None):
    return scheduler.due_triggers(cfg or BASE, now, set(fired), running=running,
                                  is_business=biz, mode_ok=mode_ok or (lambda m: True))


class TestParseHhmm(unittest.TestCase):

    def test_accepted(self):
        for raw, want in (("8:45", (8, 45)), ("08:45", (8, 45)), ("0845", (8, 45)),
                          (" 9:05 ", (9, 5)), ("00:00", (0, 0)), ("23:59", (23, 59))):
            self.assertEqual(scheduler.parse_hhmm(raw), want, raw)

    def test_rejected(self):
        for raw in ("", None, "24:00", "8:60", "-1:00", "あさ", "845", "9", "9:", ":30"):
            self.assertIsNone(scheduler.parse_hhmm(raw), raw)


class TestDueTriggers(unittest.TestCase):

    def test_fires_at_the_time(self):
        self.assertEqual([(d["time"], d["skip"]) for d in due()], [("15:30", "")])

    def test_not_before(self):
        self.assertEqual(due(now=datetime(2026, 12, 8, 15, 29, 59)), [])

    def test_only_once_per_minute(self):
        first = due()
        self.assertEqual(due(fired={first[0]["key"]}), [])

    def test_catches_up_when_the_loop_is_late(self):
        """見張りの通信待ちでループが1分以上遅れても取りこぼさない。"""
        got = due(now=datetime(2026, 12, 8, 15, 32, 10))
        self.assertEqual([d["time"] for d in got], ["15:30"])

    def test_gives_up_after_the_catchup_window(self):
        self.assertEqual(due(now=datetime(2026, 12, 8, 15, 41)), [])

    def test_catchup_is_configurable(self):
        cfg = dict(BASE, trigger_catchup_min=30)
        self.assertEqual([d["time"] for d in due(cfg, datetime(2026, 12, 8, 15, 55))], ["15:30"])

    def test_bad_catchup_falls_back(self):
        for bad in (None, "", "abc", 0, -5):
            cfg = dict(BASE, trigger_catchup_min=bad)
            self.assertEqual([d["time"] for d in due(cfg, datetime(2026, 12, 8, 15, 35))],
                             ["15:30"], bad)

    def test_disabled(self):
        self.assertEqual(due(dict(BASE, trigger_enabled=False)), [])

    def test_holiday(self):
        self.assertEqual([d["skip"] for d in due(now=SUN)], ["休業日"])

    def test_holiday_skip_can_be_turned_off(self):
        self.assertEqual([d["skip"] for d in due(dict(BASE, trigger_holiday_skip=False),
                                                 now=SUN)], [""])

    def test_running(self):
        self.assertEqual([d["skip"] for d in due(running=True)], ["ほかのジョブが実行中"])

    def test_mode_that_needs_tickers(self):
        got = due(dict(BASE, trigger_mode="jpxdetail"), mode_ok=lambda m: m != "jpxdetail")
        self.assertIn("自動実行に対応していません", got[0]["skip"])

    def test_unreadable_time_is_reported_not_dropped(self):
        got = due(dict(BASE, trigger_times=["あさ"]), now=datetime(2026, 12, 8, 9, 0))
        self.assertEqual(len(got), 1)
        self.assertIn("読めません", got[0]["skip"])

    def test_unreadable_time_is_reported_once(self):
        got = due(dict(BASE, trigger_times=["あさ"]), now=datetime(2026, 12, 8, 9, 0))
        self.assertEqual(due(dict(BASE, trigger_times=["あさ"]),
                             now=datetime(2026, 12, 8, 9, 0), fired={got[0]["key"]}), [])

    def test_multiple_times(self):
        cfg = dict(BASE, trigger_times=["09:00", "15:30"])
        self.assertEqual([d["time"] for d in due(cfg)], ["15:30"])

    def test_two_times_in_the_catchup_window_both_fire(self):
        cfg = dict(BASE, trigger_times=["15:25", "15:30"])
        self.assertEqual([d["time"] for d in due(cfg, datetime(2026, 12, 8, 15, 31))],
                         ["15:25", "15:30"])

    def test_keys_are_per_day(self):
        a = due(now=datetime(2026, 12, 8, 15, 30, 1))[0]["key"]
        b = due(now=datetime(2026, 12, 9, 15, 30, 1))[0]["key"]
        self.assertNotEqual(a, b)

    def test_skipped_runs_still_carry_a_key(self):
        """理由付きで見送ったものも key を持つ。持たないと20秒ごとに同じログが出る。"""
        for d in due(now=SUN):
            self.assertTrue(d["key"])


class TestDueMonthly(unittest.TestCase):

    CFG = {"jlist_monthly_enabled": True, "jlist_monthly_day": 1}

    _KEEP = object()

    def monthly(self, now, cfg=_KEEP, fired=(), running=False, done=False):
        cfg = self.CFG if cfg is self._KEEP else cfg
        return scheduler.due_monthly(cfg, now, set(fired),
                                     running=running, is_business=biz, done_this_month=done)

    def test_fires_on_a_business_day(self):
        self.assertEqual(self.monthly(datetime(2026, 12, 1, 9, 0))["skip"], "")

    def test_waits_when_the_set_day_is_a_holiday(self):
        """2026-11-01は日曜。「設定日かつ営業日」を見ると11月はまるごと飛ぶ。"""
        self.assertIsNone(self.monthly(datetime(2026, 11, 1, 9, 0)))
        self.assertEqual(self.monthly(datetime(2026, 11, 2, 9, 0))["skip"], "")

    def test_waiting_does_not_consume_the_key(self):
        d = self.monthly(datetime(2026, 11, 1, 9, 0))
        self.assertIsNone(d)                      # keyを消費しないので翌営業日に動ける

    def test_not_before_the_day(self):
        cfg = dict(self.CFG, jlist_monthly_day=15)
        self.assertIsNone(self.monthly(datetime(2026, 12, 8, 9, 0), cfg))

    def test_already_done(self):
        d = self.monthly(datetime(2026, 12, 1, 9, 0), done=True)
        self.assertEqual(d["skip"], "今月はすでに取得済み")

    def test_running(self):
        d = self.monthly(datetime(2026, 12, 1, 9, 0), running=True)
        self.assertEqual(d["skip"], "ほかのジョブが実行中")

    def test_once_a_month(self):
        d = self.monthly(datetime(2026, 12, 1, 9, 0))
        self.assertIsNone(self.monthly(datetime(2026, 12, 2, 9, 0), fired={d["key"]}))

    def test_day_is_clamped(self):
        for raw, want in ((31, 28), (99, 28), (0, 1), (-3, 1), ("5", 5), (None, 1), ("x", 1)):
            cfg = dict(self.CFG, jlist_monthly_day=raw)
            d = scheduler.due_monthly(cfg, datetime(2026, 12, 28, 9, 0), set(), is_business=biz)
            self.assertEqual((d or {}).get("day"), want, raw)

    def test_disabled(self):
        self.assertIsNone(self.monthly(datetime(2026, 12, 1, 9, 0), cfg={}))

    def test_key_is_per_month(self):
        a = self.monthly(datetime(2026, 12, 1, 9, 0))["key"]
        b = self.monthly(datetime(2026, 11, 2, 9, 0))["key"]
        self.assertNotEqual(a, b)


class TestPruneFired(unittest.TestCase):

    def test_keeps_the_newest(self):
        keys = {f"2026-01-{d:02d} 09:00" for d in range(1, 29)}
        pruned = scheduler.prune_fired(keys, keep=10)
        self.assertEqual(len(pruned), 10)
        self.assertIn("2026-01-28 09:00", pruned)
        self.assertNotIn("2026-01-01 09:00", pruned)

    def test_small_set_untouched(self):
        s = {"a", "b"}
        self.assertEqual(scheduler.prune_fired(s, keep=10), s)

    def test_never_empties(self):
        """まるごと空にすると、同じ分のうちに消えた場合に二度動いてしまう。"""
        keys = {f"2026-01-{d:02d} 09:00" for d in range(1, 29)}
        self.assertTrue(scheduler.prune_fired(keys, keep=1))


class TestNextRunAt(unittest.TestCase):

    CFG = {"trigger_enabled": True, "trigger_times": ["09:00", "15:30"]}

    def test_later_today(self):
        self.assertEqual(scheduler.next_run_at(self.CFG, datetime(2026, 12, 8, 10, 0), biz),
                         datetime(2026, 12, 8, 15, 30))

    def test_tomorrow(self):
        self.assertEqual(scheduler.next_run_at(self.CFG, datetime(2026, 12, 8, 16, 0), biz),
                         datetime(2026, 12, 9, 9, 0))

    def test_skips_the_weekend(self):
        self.assertEqual(scheduler.next_run_at(self.CFG, datetime(2026, 12, 4, 16, 0), biz),
                         datetime(2026, 12, 7, 9, 0))

    def test_disabled_or_empty(self):
        self.assertIsNone(scheduler.next_run_at({}, datetime(2026, 12, 8, 10, 0), biz))
        self.assertIsNone(scheduler.next_run_at({"trigger_enabled": True, "trigger_times": []},
                                                datetime(2026, 12, 8, 10, 0), biz))

    def test_unreadable_times_only(self):
        cfg = {"trigger_enabled": True, "trigger_times": ["あさ", "24:00"]}
        self.assertIsNone(scheduler.next_run_at(cfg, datetime(2026, 12, 8, 10, 0), biz))


if __name__ == "__main__":
    unittest.main()

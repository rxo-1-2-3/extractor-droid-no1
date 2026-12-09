"""一括抽出の合計経過時間（サイトが切り替わってもリセットしない）。

もとの作りは、子ジョブが動いている間その子のスナップショットを親の進捗として
返していた。elapsed も子のものになるので、サイトが切り替わるたびに0秒へ戻り、
一括全体にかかった時間が分からなかった。サイト別は残したまま、全体を別に持つ。
"""

import time
import unittest
from unittest import mock

from core import jobs as jobmod
from core import runner


def job(mode="batch_stop", total=3):
    j = jobmod.Job(mode, ["BULK"], {})
    j.total = total
    return j


class TestHhmmss(unittest.TestCase):

    def test_format(self):
        for secs, want in ((0, "00時間00分00秒"), (5, "00時間00分05秒"),
                           (205, "00時間03分25秒"), (3725, "01時間02分05秒"),
                           (7384.9, "02時間03分04秒")):
            self.assertEqual(runner._hhmmss(secs), want, secs)

    def test_negative_and_none(self):
        self.assertEqual(runner._hhmmss(None), "00時間00分00秒")
        self.assertEqual(runner._hhmmss(-5), "00時間00分00秒")


class TestAddStep(unittest.TestCase):

    def test_records_label_rows_and_seconds(self):
        j = job()
        j.step_started = time.time() - 12
        secs = runner._add_step(j, "JPX 一括DL", "jpx", "done", 4545)
        self.assertAlmostEqual(secs, 12, delta=2)
        self.assertEqual(len(j.steps), 1)
        step = j.steps[0]
        self.assertEqual(step["label"], "JPX 一括DL")
        self.assertEqual(step["mode"], "jpx")
        self.assertEqual(step["state"], "done")
        self.assertEqual(step["rows"], 4545)
        self.assertEqual(step["elapsed_text"], runner._hhmmss(step["seconds"]))

    def test_works_without_a_start_time(self):
        j = job()
        j.step_started = None
        self.assertEqual(int(runner._add_step(j, "x", "jpx", "done", 0)), 0)


class TestBatchProgress(unittest.TestCase):

    def test_total_elapsed_does_not_reset_on_a_child(self):
        parent = job(total=3)
        parent.started = time.time() - 200          # 一括を始めて200秒
        parent.step_started = time.time() - 12      # いまのサイトは12秒
        child = jobmod.Job("jpx", ["BULK"], {})
        child.started = time.time() - 12
        child.state = "running"
        parent.state, parent.child, parent.current = "running", child, "JPX 一括DL"
        s = parent.snapshot()
        self.assertAlmostEqual(s["elapsed"], 12, delta=2)          # サイト別は残す
        self.assertAlmostEqual(s["batch"]["elapsed"], 200, delta=2)  # 全体は続く
        self.assertAlmostEqual(s["batch"]["site_elapsed"], 12, delta=2)
        self.assertEqual(s["batch"]["label"], "JPX 一括DL")
        self.assertEqual(s["batch"]["mode"], "jpx")

    def test_counts(self):
        parent = job(total=7)
        parent.steps = [{"label": f"s{i}", "mode": "jpx", "state": "done",
                         "rows": 1, "seconds": 1, "elapsed_text": "x", "at": "10:00:00"}
                        for i in range(3)]
        b = parent.batch_progress()
        self.assertEqual((b["done_steps"], b["steps"], b["left_steps"]), (3, 7, 4))
        self.assertEqual(b["percent"], 42)

    def test_step_number_counts_the_running_one(self):
        parent = job(total=7)
        parent.steps = [{"label": "s0", "mode": "jpx", "state": "done", "rows": 0,
                         "seconds": 1, "elapsed_text": "x", "at": "10:00:00"}]
        child = jobmod.Job("jpx", ["BULK"], {})
        self.assertEqual(parent.batch_progress(child)["step"], 2)
        self.assertEqual(parent.batch_progress()["step"], 1)

    def test_start_and_finish_times(self):
        parent = job()
        b = parent.batch_progress()
        self.assertRegex(b["started_at"], r"^\d\d:\d\d:\d\d$")
        self.assertIsNone(b["finished_at"])
        parent.finished = time.time()
        self.assertRegex(parent.batch_progress()["finished_at"], r"^\d\d:\d\d:\d\d$")

    def test_elapsed_freezes_after_finish(self):
        """中断・エラー終了でも、その時点までの経過時間が残る。"""
        parent = job()
        parent.started = time.time() - 100
        parent.finished = time.time() - 40
        first = parent.batch_progress()["elapsed"]
        time.sleep(0.05)
        self.assertEqual(parent.batch_progress()["elapsed"], first)
        self.assertAlmostEqual(first, 60, delta=2)

    def test_site_elapsed_is_none_after_finish(self):
        parent = job()
        parent.step_started = time.time() - 10
        parent.finished = time.time()
        self.assertIsNone(parent.batch_progress()["site_elapsed"])

    def test_history_is_capped(self):
        parent = job(total=60)
        parent.steps = [{"label": f"s{i}", "mode": "jpx", "state": "done", "rows": 0,
                         "seconds": 1, "elapsed_text": "x", "at": "10:00:00"}
                        for i in range(60)]
        self.assertEqual(len(parent.batch_progress()["history"]), 40)

    def test_zero_steps_does_not_divide_by_zero(self):
        parent = job(total=0)
        self.assertEqual(parent.batch_progress()["percent"], 0)


class TestSnapshotAfterFinish(unittest.TestCase):

    def test_batch_survives_completion(self):
        """終わったあとも合計経過時間と各サイトの所要時間を見られる。"""
        parent = job(total=2)
        parent.steps = [{"label": "JPX 一括DL", "mode": "jpx", "state": "done",
                         "rows": 4545, "seconds": 437, "elapsed_text": "00時間07分17秒",
                         "at": "17:47:47"}]
        parent.state, parent.finished = "done", time.time()
        s = parent.snapshot()
        self.assertIn("batch", s)
        self.assertEqual(s["batch"]["history"][0]["rows"], 4545)
        self.assertEqual(s["batch"]["finished_at"][:2].isdigit(), True)

    def test_single_mode_has_no_batch_block(self):
        j = jobmod.Job("jpxquote", ["1301"], {})
        j.state = "done"
        self.assertNotIn("batch", j.snapshot())


class TestRunnerRecordsSteps(unittest.TestCase):
    """run_batch を通したときに実績が残るか（通信はしない）。"""

    def test_steps_are_recorded_in_order(self):
        import pandas as pd

        from core.settings import MODES
        parent = job("batch_stop_pre", total=2)

        def fake_create(m, t, o):
            child = jobmod.Job(m, t, o)
            child.rows = 7
            return child

        def fake_run_job(child):
            child.state, child.rows = "done", 7

        with mock.patch.object(runner.jobmod, "create", fake_create), \
             mock.patch.object(runner, "run_job", fake_run_job), \
             mock.patch.object(runner, "export", lambda *a, **k: "/tmp/x.xlsx"), \
             mock.patch.object(runner.store, "fetch_prices", lambda *a, **k: pd.DataFrame()), \
             mock.patch.object(runner.store, "fetch_indicators", lambda *a, **k: pd.DataFrame()):
            runner.run_batch(parent, "xlsx")
        labels = [s["label"] for s in parent.steps]
        self.assertEqual(labels, [MODES[m]["label"] for m in ("jpx", "jax", "tdnet", "jpts")])
        for s in parent.steps:
            self.assertEqual(s["state"], "done")
            self.assertEqual(s["rows"], 7)
            self.assertIn("時間", s["elapsed_text"])

    def test_skipped_step_is_recorded(self):
        import pandas as pd
        parent = job("batch_stop", total=7)
        with mock.patch.object(runner, "batch_child_tickers", lambda j, m: None), \
             mock.patch.object(runner, "export", lambda *a, **k: "/tmp/x.xlsx"), \
             mock.patch.object(runner.store, "fetch_prices", lambda *a, **k: pd.DataFrame()), \
             mock.patch.object(runner.store, "fetch_indicators", lambda *a, **k: pd.DataFrame()):
            runner.run_batch(parent, "xlsx")
        self.assertTrue(parent.steps)
        self.assertTrue(all(s["state"] == "skipped" for s in parent.steps))


if __name__ == "__main__":
    unittest.main()

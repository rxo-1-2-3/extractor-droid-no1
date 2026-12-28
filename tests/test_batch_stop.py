"""ストップ高・ストップ安予想専用の一括（batch_stop / batch_stop_pre）。

構成が予想側の必要データ表どおりか、子モードへ渡す項目と銘柄が正しいかを見る。
実際の取得は行わない（子ジョブの実行だけ差し替える）。
"""

import unittest
from unittest import mock

from core import runner
from core.bulk import MODE_ITEMS
from core.settings import MODES


# 表で「不要（取得を止めてよい）」とされたモード。構成に混ざっていないことを見る
_UNWANTED = ("merge", "merge_pts", "merge_margin", "merge_ts", "jquote", "jpxnews",
             "pricerange", "pts", "odx", "taisyaku", "regional", "exstats",
             "jfut", "jscc", "offexch", "features")


class FakeJob:
    """run_batch に渡す親ジョブの最小形。"""

    def __init__(self, mode, opts=None, tickers=("BULK",)):
        import threading
        self.mode = mode
        self.opts = dict(opts or {})
        self.tickers = list(tickers)
        self.logs = []
        self.total = self.done = self.rows = 0
        self.current = ""
        self.file = None
        self.state = "queued"
        self.note = ""
        self.child = None
        self.is_child = False
        self.stop_flag = threading.Event()
        self.steps = []                  # 一括の各ステップの実績（本物の Job と同じ）
        self.step_started = None
        self.started = __import__("time").time()

    def log(self, level, msg):
        self.logs.append((level, msg))

    def finish(self, state, note=""):
        self.state, self.note = state, note


def run_batch_capture(mode, opts=None, codes=None, tickers=("BULK",)):
    """run_batch を走らせ、子ジョブに渡された (モード, 銘柄, opts) を集める。"""
    seen = []

    def fake_create(m, t, o):
        seen.append((m, list(t), dict(o)))
        return FakeJob(m, o, t)

    def fake_run_job(child):
        child.state, child.rows, child.file = "done", 1, ""

    job = FakeJob(mode, opts, tickers)
    with mock.patch.object(runner.jobmod, "create", fake_create), \
         mock.patch.object(runner, "run_job", fake_run_job), \
         mock.patch.object(runner, "export", lambda *a, **k: "/tmp/dummy.xlsx"), \
         mock.patch.object(runner.store, "filter_stocks",
                           lambda **kw: list(codes if codes is not None else [])), \
         mock.patch.object(runner.store, "fetch_prices", lambda *a, **k: __import__("pandas").DataFrame()), \
         mock.patch.object(runner.store, "fetch_indicators", lambda *a, **k: __import__("pandas").DataFrame()):
        runner.run_batch(job, "xlsx")
    return job, seen


class TestComposition(unittest.TestCase):
    """構成そのもの。必要データ表と突き合わせる。"""

    def test_modes_exist_and_order(self):
        self.assertEqual(MODES["batch_stop"]["batch_modes"],
                         ["jlist", "jpx", "jindex", "jax", "tdnet", "jpxquote"])
        self.assertEqual(MODES["batch_stop_pre"]["batch_modes"], ["jpx", "jax", "tdnet", "jpts"])

    def test_japannext_only_in_pre(self):
        """FSA四本値は昼の分が18〜19時台、夜の分が翌日未明以降に出る。大引け後（17時台）に
        取っても前の日の分しか無いので、Japannext は予想直前だけで取る。"""
        self.assertNotIn("jpts", MODES["batch_stop"]["batch_modes"])
        self.assertEqual(MODES["batch_stop_pre"]["batch_modes"][-1], "jpts")   # 待つので最後

    def test_pre_items_are_real_names(self):
        items = MODES["batch_stop_pre"]["batch_items"]
        for mode in ("jpx", "jax", "jpts"):
            for name in items[mode]:
                self.assertIn(name, MODE_ITEMS[mode], f"{mode}: {name}")
        self.assertEqual(items["jpts"], ["相場情報_夜", "FSA四本値_夜", "FSA四本値_昼"])

    def test_pre_waits_for_previous_business_day(self):
        extra = MODES["batch_stop_pre"]["batch_opts"]
        self.assertEqual(extra["jpts"]["jpts_require_prev"], ["FSA四本値_夜", "FSA四本値_昼"])
        self.assertEqual(extra["tdnet"]["tdnet_span"], "since_prev_business")

    def test_jax_items_cover_what_the_predictor_reads(self):
        """予想側 sources.toml の limit_master・short_sale_jax_*・lending_restriction と、
        翌営業日のマスターに使う 全銘柄_ナイト。"""
        for mode in ("batch_stop", "batch_stop_pre"):
            items = set(MODES[mode]["batch_items"]["jax"])
            for name in ("JAX_全銘柄_デイ", "JAX_全銘柄_ナイト", "JAX_空売り規制トリガー抵触_ナイト"):
                self.assertIn(name, items, mode)
            for name in items:
                self.assertIn(name, MODE_ITEMS["jax"])

    def test_jpxquote_runs_last(self):
        """1銘柄1リクエストで最も長いので最後。途中で止めても前の軽い分は残る。"""
        self.assertEqual(MODES["batch_stop"]["batch_modes"][-1], "jpxquote")

    def test_jlist_runs_first(self):
        """jpxquoteの対象銘柄を銘柄マスターから作るので、一覧の更新が先。"""
        self.assertEqual(MODES["batch_stop"]["batch_modes"][0], "jlist")

    def test_jpx_items_are_real_sheet_names(self):
        items = MODES["batch_stop"]["batch_items"]["jpx"]
        self.assertEqual(len(items), 12)
        for name in items:
            self.assertIn(name, MODE_ITEMS["jpx"])

    def test_required_jpx_items_are_present(self):
        items = set(MODES["batch_stop"]["batch_items"]["jpx"])
        for name in ("空売り規制_トリガー抵触", "制限値幅_該当銘柄", "売買停止情報",
                     "個別銘柄信用取引残高表", "権利落_価格調整", "日報_株式相場表",
                     "上場廃止銘柄一覧"):
            self.assertIn(name, items)

    def test_unwanted_modes_are_excluded(self):
        for mode in ("batch_stop", "batch_stop_pre"):
            got = set(MODES[mode]["batch_modes"])
            self.assertEqual(got & set(_UNWANTED), set(),
                             f"{mode} に不要なモードが入っている")

    def test_all_child_modes_exist(self):
        for mode in ("batch_stop", "batch_stop_pre"):
            for child in MODES[mode]["batch_modes"]:
                self.assertIn(child, MODES)


class TestChildTickers(unittest.TestCase):
    """子モードへ渡す証券コード。"""

    def test_bulk_modes_get_bulk(self):
        job = FakeJob("batch_stop")
        self.assertEqual(runner.batch_child_tickers(job, "jpx"), ["BULK"])

    def test_ticker_mode_uses_stock_master(self):
        job = FakeJob("batch_stop")
        with mock.patch.object(runner.store, "filter_stocks", lambda **kw: ["1301", "7203"]):
            self.assertEqual(runner.batch_child_tickers(job, "jpxquote"), ["1301", "7203"])

    def test_domestic_scope_is_passed_to_store(self):
        job = FakeJob("batch_stop")
        seen = {}
        with mock.patch.object(runner.store, "filter_stocks",
                               lambda **kw: seen.update(kw) or ["1301"]):
            runner.batch_child_tickers(job, "jpxquote")
        self.assertEqual(seen, {"domestic": True})

    def test_empty_master_returns_none(self):
        """空のときに ['BULK'] を渡すと「BULK」という銘柄を探して必ず失敗する。"""
        job = FakeJob("batch_stop")
        with mock.patch.object(runner.store, "filter_stocks", lambda **kw: []):
            self.assertIsNone(runner.batch_child_tickers(job, "jpxquote"))

    def test_given_tickers_win(self):
        job = FakeJob("batch_stop", tickers=["1301", "1305"])
        with mock.patch.object(runner.store, "filter_stocks", lambda **kw: ["9999"]):
            self.assertEqual(runner.batch_child_tickers(job, "jpxquote"), ["1301", "1305"])

    def test_batch_without_scope_returns_none(self):
        """batch_tickers を書いていない既存の一括の動きは変えない。"""
        job = FakeJob("batch")
        with mock.patch.object(runner.store, "filter_stocks", lambda **kw: ["1301"]):
            self.assertIsNone(runner.batch_child_tickers(job, "jpxquote"))


class TestRun(unittest.TestCase):
    """run_batch が子に何を渡すか。"""

    def test_include_goes_only_to_its_mode(self):
        _job, seen = run_batch_capture("batch_stop", codes=["1301"])
        by_mode = {m: o for m, _t, o in seen}
        self.assertEqual(len(by_mode["jpx"]["include"]), 12)
        self.assertEqual(len(by_mode["jax"]["include"]), 5)
        for mode in ("jlist", "jindex", "tdnet", "jpxquote"):
            self.assertNotIn("include", by_mode[mode],
                             f"{mode} に他モードの項目名が渡っている")

    def test_stale_include_is_dropped(self):
        """単体実行の項目選択が残っていても、該当しないモードには持ち込まない。"""
        _job, seen = run_batch_capture("batch_stop", opts={"include": ["品貸料"]},
                                       codes=["1301"])
        by_mode = {m: o for m, _t, o in seen}
        self.assertNotIn("include", by_mode["tdnet"])
        self.assertNotIn("品貸料", by_mode["jax"]["include"])
        self.assertEqual(len(by_mode["jpx"]["include"]), 12)

    def test_tickers_reach_jpxquote(self):
        _job, seen = run_batch_capture("batch_stop", codes=["1301", "7203", "9984"])
        by_mode = {m: t for m, t, _o in seen}
        self.assertEqual(by_mode["jpxquote"], ["1301", "7203", "9984"])
        self.assertEqual(by_mode["jpx"], ["BULK"])

    def test_missing_master_skips_jpxquote_but_keeps_going(self):
        job, seen = run_batch_capture("batch_stop", codes=[])
        ran = [m for m, _t, _o in seen]
        self.assertNotIn("jpxquote", ran)
        self.assertEqual(len(ran), 5)                    # 残り5ステップは実行する
        self.assertTrue(any("対象銘柄が無いため飛ばしました" in m for _l, m in job.logs))

    def test_eta_is_logged_before_the_long_step(self):
        """100分かかる前に、何分かかるか出す。"""
        _job2, _s = run_batch_capture("batch_stop", codes=[str(i) for i in range(1000, 1100)])
        job, _seen = run_batch_capture("batch_stop", codes=[str(i) for i in range(1000, 4900)])
        self.assertTrue(any("対象 3900 銘柄" in m and "約130分" in m for _l, m in job.logs))

    def test_gates_are_forced_on(self):
        """既定オフのモード（jpxquote/tdnet/jax/jpts/jindex）を一括では自動でオンにする。"""
        _job, seen = run_batch_capture("batch_stop", codes=["1301"])
        opts = dict(seen[-1][2])
        for gate in ("jpxquote_enabled", "tdnet_enabled", "jax_enabled", "jindex_enabled"):
            self.assertTrue(opts.get(gate), gate)

    def test_pre_mode_runs_four_steps(self):
        _job, seen = run_batch_capture("batch_stop_pre")
        self.assertEqual([m for m, _t, _o in seen], ["jpx", "jax", "tdnet", "jpts"])

    def test_pre_mode_passes_batch_opts_only_to_its_mode(self):
        _job, seen = run_batch_capture("batch_stop_pre")
        by_mode = {m: o for m, _t, o in seen}
        self.assertEqual(by_mode["tdnet"]["tdnet_span"], "since_prev_business")
        self.assertEqual(by_mode["jpts"]["jpts_require_prev"], ["FSA四本値_夜", "FSA四本値_昼"])
        self.assertTrue(by_mode["jpts"]["jpts_enabled"])
        self.assertNotIn("tdnet_span", by_mode["jpx"])
        self.assertNotIn("jpts_require_prev", by_mode["jax"])

    def test_batch_include_narrows_the_run(self):
        _job, seen = run_batch_capture("batch_stop", opts={"batch_include": ["jpx", "jindex"]},
                                       codes=["1301"])
        self.assertEqual([m for m, _t, _o in seen], ["jpx", "jindex"])


if __name__ == "__main__":
    unittest.main()

# -*- coding: utf-8 -*-
"""取得済みで飛ばした銘柄（ページを開かなかった銘柄）では待たない（KI-33）。

いちばん怖いのは「アクセスしたのに待たずに次へ行く」こと（取得先への間かくの決まり＝理念1が崩れる）。
なので、アクセスした銘柄・アクセスしてから「新しいデータが無い」と分かった銘柄・失敗した銘柄・
数えられないときは、今までどおり待つことを重点的に確かめる。
本物のブラウザ・通信は使わない。DB は作業用フォルダに逃がす。
"""
import contextlib
import time

import pytest

from core import browser as browsermod
from core import jobs as jobmod
from core import runner, store


class FakeSession:
    """BrowserSession の代わり。goto を数えるだけ。"""

    def __init__(self, p, job):
        self.job = job
        self.visits = 0
        self.recycled = []
        self.page = None

    def goto(self, url, kind):
        self.visits += 1
        return "<html></html>"

    def maybe_recycle(self, idx):
        every = int(self.job.opts.get("recycle_every", 50))
        if every > 0 and idx > 0 and idx % every == 0 and idx not in self.recycled:
            self.recycled.append(idx)

    def recycle(self, reason):
        pass

    def close(self):
        pass


class NoCountSession(FakeSession):
    """visits を持たない古い形のセッション（数えられないとき）。"""

    def __init__(self, p, job):
        super().__init__(p, job)
        del self.visits

    def goto(self, url, kind):
        return "<html></html>"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "db.sqlite"))
    store.init_db()
    calls = {"jitter": 0, "rest": []}
    monkeypatch.setattr(runner, "jitter", lambda opts, stop=None: calls.__setitem__("jitter", calls["jitter"] + 1))

    def fake_sleep(secs, stop=None):
        calls["rest"].append(secs)
        return True
    monkeypatch.setattr(runner, "sleep_interruptible", fake_sleep)
    import playwright.sync_api as sp
    monkeypatch.setattr(sp, "sync_playwright", lambda: contextlib.nullcontext(object()))
    monkeypatch.setattr(browsermod, "BrowserSession", FakeSession)
    holder = {}
    orig = FakeSession.__init__

    def keep(self, p, job):
        orig(self, p, job)
        holder["sess"] = self
    monkeypatch.setattr(FakeSession, "__init__", keep)
    calls["holder"] = holder
    return calls


def _job(n, monkeypatch, fn, **opts):
    monkeypatch.setitem(runner.SCRAPERS, "daily", fn)
    o = {"bulk_every": 50, "bulk_sleep": 30, "recycle_every": 50, "fail_streak": 0}
    o.update(opts)
    return jobmod.create("daily", [f"{1000 + i}.T" for i in range(n)], o)


def skip_fn(sess, ticker, job):
    job.skipped += 1
    return []


def access_fn(sess, ticker, job):
    sess.goto("https://example.invalid/" + ticker, "top")
    return [{"証券コード": ticker[:4]}]


def test_飛ばしただけの銘柄は待たない・休まない・作り直さない(env, monkeypatch):
    job = _job(120, monkeypatch, skip_fn)
    payload, blocked, aborted = runner._run_browser(job)
    assert env["jitter"] == 0
    assert env["rest"] == []
    assert env["holder"]["sess"].recycled == []
    assert job.skipped == 120 and job.done == 120 and not blocked and not aborted


def test_アクセスした銘柄は今までどおり毎回待つ(env, monkeypatch):
    job = _job(120, monkeypatch, access_fn)
    runner._run_browser(job)
    assert env["jitter"] == 120
    assert env["rest"] == [30, 30]                    # 50・100銘柄目のあと
    assert env["holder"]["sess"].recycled == [50, 100]


def test_混ざっているときはアクセスした銘柄だけで数える(env, monkeypatch):
    def mix(sess, ticker, job):
        return access_fn(sess, ticker, job) if int(ticker[:4]) % 3 == 0 else skip_fn(sess, ticker, job)
    job = _job(300, monkeypatch, mix)
    runner._run_browser(job)
    accessed = sum(1 for i in range(300) if (1000 + i) % 3 == 0)
    assert env["jitter"] == accessed == 100
    # アクセスは i=2,5,…,299 の100件。50件目（i=149）のあとに1回休む。100件目は最後の銘柄なので休まない
    assert env["rest"] == [30]
    assert env["holder"]["sess"].recycled == [50]


def test_アクセスしてから新しいデータが無いと分かった銘柄は待つ(env, monkeypatch):
    def opened_but_old(sess, ticker, job):
        sess.goto("https://example.invalid/" + ticker, "price")
        job.skipped += 1                              # 「新しいデータはありません」の形
        return []
    job = _job(10, monkeypatch, opened_but_old)
    runner._run_browser(job)
    assert env["jitter"] == 10


def test_失敗した銘柄は開く前の失敗でも待つ(env, monkeypatch):
    def boom(sess, ticker, job):
        raise ValueError("開く前に失敗")
    job = _job(5, monkeypatch, boom)
    runner._run_browser(job)
    assert env["jitter"] == 5
    assert len(job.failures) == 5


def test_数えられないセッションでは今までどおり待つ(env, monkeypatch):
    monkeypatch.setattr(browsermod, "BrowserSession", NoCountSession)
    job = _job(7, monkeypatch, skip_fn)
    runner._run_browser(job)
    assert env["jitter"] == 7


def test_止める要求が来たら飛ばしている途中でも止まる(env, monkeypatch):
    def stop_at_30(sess, ticker, job):
        if ticker.startswith("1030"):
            job.stop_flag.set()
        return skip_fn(sess, ticker, job)
    job = _job(100, monkeypatch, stop_at_30)
    runner._run_browser(job)
    assert job.done == 31 and env["jitter"] == 0


def test_空の銘柄リスト(env, monkeypatch):
    job = _job(0, monkeypatch, access_fn)
    payload, blocked, aborted = runner._run_browser(job)
    assert payload == [] and env["jitter"] == 0 and env["rest"] == []


def test_最新データの本物の飛ばしではページを開かない(env, monkeypatch):
    """scrape_daily そのもの：取得済みの銘柄は goto を呼ばず、待ちも入らない。
    取得済みでない銘柄は goto を呼ぶ（ここでは開いたところで失敗させる）ので待つ。"""
    from core import scrapers
    from core.utils import expected_price_date
    d = expected_price_date()
    for c in ("1301", "1305", "130A"):
        store.upsert_indicator(c, d, "テスト", {"PER": 1})

    def goto_fail(self, url, kind):
        self.visits += 1
        raise RuntimeError("テストでは開かない")
    monkeypatch.setattr(FakeSession, "goto", goto_fail)
    monkeypatch.setitem(runner.SCRAPERS, "daily", scrapers.scrape_daily)
    job = jobmod.create("daily", ["1301.T", "1305.T", "130A.T", "7203.T"],
                        {"incremental": True, "freshness_skip": True, "fail_streak": 0})
    runner._run_browser(job)
    assert job.skipped == 3
    assert env["holder"]["sess"].visits == 1          # 7203 だけ開こうとした
    assert env["jitter"] == 1
    assert len(job.failures) == 1


def test_4525銘柄が全部取得済みなら本物の待ちでもすぐ終わる(tmp_path, monkeypatch):
    """jitter・休止を本物のまま。前は 1銘柄 2〜4秒・50銘柄ごと30秒で、約4時間半かかっていた。"""
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "db.sqlite"))
    store.init_db()
    import playwright.sync_api as sp
    monkeypatch.setattr(sp, "sync_playwright", lambda: contextlib.nullcontext(object()))
    monkeypatch.setattr(browsermod, "BrowserSession", FakeSession)
    job = _job(4525, monkeypatch, skip_fn, sleep_min=2.0, sleep_max=4.0)
    t0 = time.time()
    runner._run_browser(job)
    assert job.done == 4525 and job.skipped == 4525
    assert time.time() - t0 < 10


def test_本物のセッションはページを開くたびに数える(monkeypatch):
    class Page:
        def __init__(self):
            self.n = 0

        def goto(self, url, wait_until=None, timeout=None):
            self.n += 1

        def content(self):
            return "<html><body>ok</body></html>"

        def wait_for_timeout(self, ms):
            pass
    monkeypatch.setattr(browsermod.BrowserSession, "_launch", lambda self: None)
    job = jobmod.Job("daily", [], {})
    s = browsermod.BrowserSession(None, job)
    assert s.visits == 0
    s.page = Page()
    monkeypatch.setattr(s, "_wait", lambda kind: None)
    s.goto("https://example.invalid/a", "top")
    s.goto("https://example.invalid/b", "top")
    assert s.visits == 2 and s.page.n == 2

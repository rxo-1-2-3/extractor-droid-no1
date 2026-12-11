"""RSS見張り（core/watch.py）の回帰防止。

見張っているフィードは公式のRSS一覧（6本）に合わせてある。
場面を並べた確認は tools/simulate_watch.py にもある。
"""

import unittest
import urllib.error
from unittest import mock

from core import watch

RFC = "Tue, 08 Dec 2026 15:30:00 +0900"


def feed(*items, title="サイト更新情報"):
    """公式と同じ形のRSS2.0（item は title/link/guid/pubDate のみ）。"""
    body = "".join(
        f"<item><title>{t}</title><link>{u}</link>"
        f'<guid isPermaLink="false">{i}</guid><pubDate>{d}</pubDate></item>'
        for i, (t, u, d) in enumerate(items))
    return (f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>'
            f"<title>{title}</title><link>https://www.jpx.co.jp/</link>"
            f"{body}</channel></rss>").encode("utf-8")


class TestFeedList(unittest.TestCase):
    """公式のRSS一覧は6本：markets_news / jpx-news / equities-suspended /
    derivatives-suspended / alerts / site-updates。
    derivatives-suspended は個別株のストップに無関係なので見張らない。"""

    def test_watch_feeds(self):
        self.assertEqual([u.rsplit("/", 1)[-1] for u in watch.WATCH_FEEDS],
                         ["site-updates.xml", "markets_news.xml", "equities-suspended.xml",
                          "alerts.xml", "feed.xml", "urgent_info.xml"])

    def test_derivatives_halt_is_excluded(self):
        self.assertFalse(any("derivatives" in u for u in watch.WATCH_FEEDS))

    def test_news_feeds_add_the_press_feed(self):
        self.assertTrue(any("jpx-news" in u for u in watch.NEWS_FEEDS))
        for u in watch.WATCH_FEEDS:
            self.assertIn(u, watch.NEWS_FEEDS)

    def test_interval_floor(self):
        self.assertEqual(watch.WATCH_MIN_INTERVAL, 10)
        self.assertEqual(watch._FEED_GAP, 1.5)


class TestParse(unittest.TestCase):
    """実機の構造：rss2.0 / channel/item / title・link・guid・pubDate（categoryは無い）。"""

    def test_reads_the_official_shape(self):
        rows = watch.parse_updates(
            feed(("制限値幅のページを更新しました", "/markets/a.html", RFC)),
            "https://www.jpx.co.jp/rss/site-updates.xml")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["date"], "2026-12-08")
        self.assertEqual(rows[0]["url"], "https://www.jpx.co.jp/markets/a.html")
        self.assertEqual(rows[0]["category"], "")

    def test_relative_links_use_the_feed_host(self):
        """相対リンクはJPX決め打ちにせず、そのフィードのホストを基準にする。"""
        rows = watch.parse_updates(feed(("お知らせ", "/news/x.html", RFC)),
                                   "https://www.fsa.go.jp/fsaNewsListAll_rss2.xml")
        self.assertEqual(rows[0]["url"], "https://www.fsa.go.jp/news/x.html")

    def test_jscc_feed_on_jpx(self):
        """JSCCは www.jpx.co.jp/jscc/ に移った。相対リンクもその下になる。"""
        rows = watch.parse_updates(feed(("清算のお知らせ", "/jscc/information/news/x.html", RFC)),
                                   "https://www.jpx.co.jp/jscc/feed/feed.xml")
        self.assertEqual(rows[0]["url"], "https://www.jpx.co.jp/jscc/information/news/x.html")

    def test_absolute_and_protocol_relative(self):
        self.assertEqual(watch._abs_url("https://a.example/x"), "https://a.example/x")
        self.assertEqual(watch._abs_url("//b.example/y"), "https://b.example/y")
        self.assertEqual(watch._abs_url(""), "")

    def test_broken_xml_does_not_raise(self):
        self.assertEqual(watch.parse_updates(b"<rss><channel>", "x"), [])
        self.assertEqual(watch.parse_updates(b"", "x"), [])

    def test_empty_link_and_date_survive(self):
        rows = watch.parse_updates(feed(("売買停止情報を更新しました", "", "")), "x")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["url"], "")

    def test_iso_dates(self):
        for raw, want in (("2026/10/30", "2026-10-30"), ("2026-10-30", "2026-10-30"),
                          ("Tue, 08 Dec 2026 15:30:00 +0900", "2026-12-08"),
                          ("30 Oct 2026", "2026-10-30")):
            self.assertEqual(watch._iso(raw), want, raw)


class TestRules(unittest.TestCase):

    def test_mapping(self):
        for title, want in (
                ("制限値幅のページを更新しました", "jpx"),
                ("信用取引に関する規制等を更新しました", "jpx"),
                ("銘柄別信用取引残高を更新しました", "jpx"),
                ("制度信用・貸借銘柄一覧を更新しました", "taisyaku"),
                ("新規上場のお知らせ", "jlist"),
                ("上場廃止銘柄一覧のページを更新しました", "jlist"),
                ("市場区分の変更銘柄一覧を更新しました", "jlist"),
                ("権利処理に関する情報を更新しました", "jpx"),
                ("自己株式立会外買付取引情報のページを更新しました", "jpx")):
            self.assertEqual((watch.match_rule(title) or {}).get("mode"), want, title)

    def test_derivatives_price_range_is_recorded_only(self):
        r = watch.match_rule("金先物取引等の制限値幅拡大について")
        self.assertIsNone(r["mode"])
        self.assertIn("内国株ではない", r["label"])

    def test_unrelated_titles_do_not_match(self):
        for title in ("アナリストレポートのページを更新しました",
                      "JPX Derivatives Market Highlights(2026年2Q版)を掲載しました",
                      "IFRSに関する東証の取組みを更新しました", ""):
            self.assertIsNone(watch.match_rule(title), title)

    def test_include_narrows_the_refetch(self):
        """1件のお知らせでJPXの全表（81項目）を取り直さない（理念4）。"""
        r = watch.match_rule("制限値幅のページを更新しました")
        self.assertEqual(watch.job_options(r),
                         {"include": ["制限値幅_該当銘柄", "制限値幅_該当ETF", "制限値幅_ルール表"]})

    def test_rule_without_include_runs_the_whole_mode(self):
        r = watch.match_rule("制度信用・貸借銘柄一覧を更新しました")
        self.assertEqual(watch.job_options(r), {})

    def test_no_mode_means_no_run(self):
        self.assertIsNone(watch.job_options({"mode": None, "include": ("x",)}))
        self.assertIsNone(watch.job_options(None))


class TestFeedRules(unittest.TestCase):
    """項目が銘柄名だけのフィードは、フィード単位で判定する。"""

    def test_lookup(self):
        for url, want in (("https://www.jpx.co.jp/rss/equities-suspended.xml",
                           "売買停止（株式・銘柄別）"),
                          ("https://www.jpx.co.jp/rss/alerts.xml",
                           "注意喚起（不明確な情報等）"),
                          ("https://www.jpx.co.jp/jscc/feed/urgent_info.xml", "JSCC緊急情報"),
                          ("https://www.jpx.co.jp/jscc/feed/feed.xml", "JSCC公式RSS更新"),
                          ("https://www.jscc.co.jp/rss/urgent_info.xml", "JSCC緊急情報"),
                          ("https://www.jpx.co.jp/rss/site-updates.xml", None)):
            self.assertEqual((watch._feed_rule(url) or {}).get("label"), want, url)

    def test_halt_feed_refetches_only_the_halt_sheet(self):
        res = watch.check(url="https://www.jpx.co.jp/rss/equities-suspended.xml",
                          raw=feed(("ある会社(3676)", "/x.html", RFC), title="売買停止"))
        self.assertEqual(len(res["hits"]), 1)
        self.assertEqual(res["hits"][0]["opts"], {"include": ["売買停止情報"]})

    def test_alerts_feed_refetches_only_the_alert_sheet(self):
        res = watch.check(url="https://www.jpx.co.jp/rss/alerts.xml",
                          raw=feed(("ある会社(1234)", "/y.html", RFC), title="注意喚起"))
        self.assertEqual(res["hits"][0]["opts"], {"include": ["注意喚起情報"]})

    def test_title_rule_wins_over_the_feed_rule(self):
        res = watch.check(url="https://www.jpx.co.jp/rss/equities-suspended.xml",
                          raw=feed(("制限値幅のページを更新しました", "/z.html", RFC)))
        self.assertIn("制限値幅", res["hits"][0]["label"])


class TestCheckFeeds(unittest.TestCase):

    PAGES = {
        "https://www.jpx.co.jp/rss/site-updates.xml":
            feed(("制限値幅のページを更新しました", "/a.html", RFC),
                 ("売買停止情報を更新しました", "/b.html", RFC)),
        "https://www.jpx.co.jp/rss/markets_news.xml":
            feed(("新規上場のお知らせ", "/c.html", RFC),
                 ("制限値幅のページを更新しました", "/a.html", RFC)),
    }

    def _run(self, sleep=None):
        def fake_fetch(url=None, timeout=30):
            return self.PAGES[url], url
        with mock.patch.object(watch, "fetch", fake_fetch), \
             mock.patch.object(watch.time, "sleep", sleep or (lambda *_a: None)):
            return watch.check_feeds(list(self.PAGES))

    def test_dedupes_across_feeds(self):
        res = self._run()
        self.assertEqual(res["total"], 4)
        self.assertEqual(len(res["hits"]), 3)
        self.assertEqual(len({h["key"] for h in res["hits"]}), 3)

    def test_gap_between_feeds(self):
        slept = []
        self._run(sleep=slept.append)
        self.assertEqual(slept, [watch._FEED_GAP])


class TestStop(unittest.TestCase):

    def _fetch_with(self, code):
        err = urllib.error.HTTPError("u", code, "x", None, None)
        with mock.patch.object(watch.urllib.request, "urlopen", side_effect=err):
            return watch.fetch("https://www.jpx.co.jp/rss/site-updates.xml")

    def test_429_and_403_stop_the_watch(self):
        for code in (429, 403):
            with self.assertRaises(RuntimeError) as cm:
                self._fetch_with(code)
            self.assertIn("見張りを止めます", str(cm.exception))

    def test_other_errors_bubble_up(self):
        with self.assertRaises(urllib.error.HTTPError):
            self._fetch_with(500)


class TestEntryKey(unittest.TestCase):

    def test_same_update_same_key(self):
        a = {"date": "2026-12-08", "title": "制限値幅のページを更新しました", "url": "/a.html"}
        self.assertEqual(watch.entry_key(a), watch.entry_key(dict(a)))
        self.assertEqual(len(watch.entry_key(a)), 32)

    def test_different_date_different_key(self):
        a = {"date": "2026-12-08", "title": "t", "url": "u"}
        self.assertNotEqual(watch.entry_key(a), watch.entry_key(dict(a, date="2026-12-09")))


if __name__ == "__main__":
    unittest.main()


class TestJsccMoved(unittest.TestCase):
    """旧ドメイン www.jscc.co.jp は名前が引けない。見張りは新しい場所を読む。"""

    def test_watch_feeds_use_new_host(self):
        self.assertFalse([u for u in watch.WATCH_FEEDS if "jscc.co.jp" in u])
        self.assertIn("https://www.jpx.co.jp/jscc/feed/feed.xml", watch.WATCH_FEEDS)
        self.assertIn("https://www.jpx.co.jp/jscc/feed/urgent_info.xml", watch.WATCH_FEEDS)

    def test_old_url_is_rewritten(self):
        self.assertEqual(watch.moved("https://www.jscc.co.jp/rss/feed.xml"),
                         "https://www.jpx.co.jp/jscc/feed/feed.xml")
        self.assertEqual(watch.moved(" https://www.jpx.co.jp/rss/alerts.xml "),
                         "https://www.jpx.co.jp/rss/alerts.xml")
        self.assertEqual(watch.moved(""), "")

    def test_fetch_reads_the_new_url(self):
        seen = []

        class R:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self, n): return b"<rss/>"

        def fake(req, timeout=30):
            seen.append(req.full_url)
            return R()

        orig = watch.urllib.request.urlopen
        watch.urllib.request.urlopen = fake
        try:
            _, used = watch.fetch("https://www.jscc.co.jp/rss/urgent_info.xml")
        finally:
            watch.urllib.request.urlopen = orig
        self.assertEqual(seen, ["https://www.jpx.co.jp/jscc/feed/urgent_info.xml"])
        self.assertEqual(used, "https://www.jpx.co.jp/jscc/feed/urgent_info.xml")

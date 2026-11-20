"""Offline regression checks for market imports, JPX dates and remote auth."""

import base64
from datetime import date, datetime
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from core import dow, fibo, jpx_limit_news, market225, store, watch
from core.utils import is_business_day, prev_business_day
from core.web_auth import OwnerAuth, password_digest


class MarketRegressions(unittest.TestCase):
    def test_dow_wrappers_produce_same_tables_as_raw_response(self):
        raw = {"constituentHolder": {"constituents": [{"ticker": "EXAMPLE", "indexWeight": 4}]}}
        reference = dow.build_sheets(raw)
        for captured in ({"indexData": raw}, {"originalResponse": raw}):
            actual = dow.build_sheets(captured)
            self.assertEqual(set(reference), set(actual))
            for name, sheet in reference.items():
                self.assertTrue(sheet.equals(actual[name]), name)

    def test_fibonacci_keeps_only_rows_with_the_required_prices(self):
        exported = {"schemaVersion": 1, "groups": [{"type": "quotes", "records": [
            {"code": "EXAMPLE", "value": 110, "high": 120, "low": 100},
            {"code": "INCOMPLETE", "value": 110},
            {"code": "REVERSED", "value": 110, "high": 100, "low": 120},
        ]}]}
        usable, rejected = fibo.quote_inputs(exported)
        self.assertEqual([item["symbol"] for item in usable], ["EXAMPLE"])
        self.assertEqual(rejected, 2)

    def test_us_capture_checks_symbol_order_and_deduplicates(self):
        # The two-element example uses the format observed in the saved browser response.
        def capture(name, data):
            return {"url": market225.SOURCES[name]["url"], "status": 200,
                    "contentType": "application/json", "body": {"data": data}}

        initial = capture("ajax_us_stock_init", {"q": {"market": "open", "items": {"BBB": {}, "AAA": {}}}})
        snapshot = capture("ajax_us_stock_now", {
            "n": 2, "f": 2, "m": "open", "v": [12, 42], "k": market225._ticker_hash(["AAA", "BBB"]),
        })
        with tempfile.TemporaryDirectory() as temp, patch.object(store, "DB_PATH", str(Path(temp) / "test.db")):
            store.init_db()
            store.market_register_sources(market225.SOURCES)
            standalone = market225.ingest_inspection_bundle({"apiResponses": [snapshot]}, store)
            self.assertEqual(standalone[0]["parse_status"], "error")
            saved = {"apiResponses": [snapshot, initial]}
            inserted = market225.ingest_inspection_bundle(saved, store)
            self.assertEqual([row["rows"] for row in inserted], [2, 2])
            prices = store.market_records("ajax_us_stock_now")
            self.assertEqual([(r["code"], r["payload"]["price"]) for r in prices], [("AAA", 12), ("BBB", 42)])
            self.assertTrue(all(x["skipped"] for x in market225.ingest_inspection_bundle(saved, store)))

    def test_legacy_chart_and_delta_chart_use_different_value_formats(self):
        points = [0, 1234, 1, -25, 2, 50]
        self.assertEqual(market225.decode_series({"t": 100, "d": points}), [[100, 1234], [60100, -25], [180100, 50]])
        self.assertEqual(market225.decode_series({"t": 100, "d": points, "c": 2}), [[100, 12.34], [60100, 12.09], [180100, 12.59]])

    def test_jpx_business_days_and_overrides(self):
        self.assertFalse(is_business_day(date(2026, 11, 23), []))
        self.assertFalse(is_business_day(date(2026, 12, 31), []))
        self.assertEqual(prev_business_day(date(2026, 11, 24), []), date(2026, 11, 20))
        self.assertFalse(is_business_day(date(2026, 11, 24), ["2026-11-24"]))

    def test_month_completion_only_counts_successful_nonempty_jobs(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(store, "DB_PATH", str(Path(temp) / "test.db")):
            store.init_db()
            start = datetime(2026, 11, 1)
            with sqlite3.connect(store.DB_PATH) as conn:
                conn.executemany("INSERT INTO jobs (id, mode, state, rows, finished_at) VALUES (?, ?, ?, ?, ?)", [
                    ("old", "jlist", "done", 7, "2026-10-31T09:00:00"),
                    ("failed", "jlist", "error", 7, "2026-11-02T09:00:00"),
                    ("empty", "jlist", "done", 0, "2026-11-02T09:10:00"),
                ])
                self.assertFalse(store.completed_mode_since("jlist", start))
                conn.execute("INSERT INTO jobs (id, mode, state, rows, finished_at) VALUES (?, ?, ?, ?, ?)",
                             ("success", "jlist", "done", 6, "2026-11-02T10:00:00"))
            self.assertTrue(store.completed_mode_since("jlist", start))

    def test_watch_config_only_requests_matching_sheets(self):
        rule = watch.match_rule("売買停止について")
        self.assertEqual(watch.job_options(rule)["include"], ["売買停止情報"])
        self.assertIsNone(watch.job_options(watch.match_rule("先物の制限値幅のお知らせ")))

    def test_jpx_notice_checks_both_date_and_count(self):
        url = "https://www.jpx.co.jp/news/1030/20261120-01.html"
        raw = ("<html><body>翌営業日（24日）（コード 123A）"
               "基準値段：1,000円、ストップ高：2,000円、ストップ安：700円</body></html>").encode()
        result = jpx_limit_news.parse_notice(raw, url, 1, holidays=[])
        self.assertEqual(result[("2026-11-24", "123A")]["ストップ高"], 2000)
        with self.assertRaises(ValueError):
            jpx_limit_news.parse_notice(raw, url, 2, holidays=[])
        with self.assertRaises(ValueError):
            jpx_limit_news.parse_notice(raw, url, 1, holidays=["2026-11-24"])

    def test_remote_api_requires_authentication_and_same_origin_writes(self):
        origin = "https://extractor.example.invalid"
        password = "fixture"
        salt = b"regression-tests"

        def downstream(environ, start):
            start("200 OK", [("Cache-Control", "public")])
            return [b"ok"]

        auth = OwnerAuth(downstream, origin, "tester",
                         salt.hex() + ":" + password_digest(password, salt).hex())
        credential = "Basic " + base64.b64encode(b"tester:fixture").decode()

        def call(**overrides):
            status = []
            headers = {}
            def start(value, fields, exc_info=None):
                status.append(value)
                headers.update(fields)
            env = {"wsgi.url_scheme": "https", "PATH_INFO": "/api/settings", "REQUEST_METHOD": "GET"}
            env.update(overrides)
            list(auth(env, start))
            return status[0], headers

        self.assertEqual(call()[0], "401 Unauthorized")
        self.assertEqual(call(**{"wsgi.url_scheme": "http"})[0], "403 Forbidden")
        self.assertEqual(call(HTTP_AUTHORIZATION=credential)[1]["Cache-Control"], "no-store")
        self.assertEqual(call(HTTP_AUTHORIZATION=credential, REQUEST_METHOD="POST",
                              HTTP_ORIGIN="https://other.invalid")[0], "403 Forbidden")
        self.assertEqual(call(HTTP_AUTHORIZATION=credential, REQUEST_METHOD="POST",
                              HTTP_ORIGIN=origin)[0], "200 OK")

"""Regression coverage for original-file lineage and interrupted imports."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sqlite3
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from core import bulk, market225, operations, operations_history, store
from core.utils import jst_now


class CaptureIntegrityTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(patch.object(store, "DB_PATH", str(self.root / "target.db")))
        store.init_db()

    def test_jpx_distribution_keeps_actual_file_url_and_digest(self):
        raw = "銘柄コード,件数\n7203,10\n".encode("utf-8")
        url = "https://example.test/distribution/report.csv"
        job = SimpleNamespace(opts={}, log=lambda *args: None, stop_flag=threading.Event())
        with patch.object(bulk, "RAW_DIR", str(self.root / "raw")), patch.object(
            bulk, "_fetch_dist_file", return_value=(url, "report.csv", raw, "掲載ページのリンク")
        ):
            bulk._fetch_jpx_files(job, {}, {}, targets=[{"sheet": "テスト", "url": "https://example.test/list",
                                                        "pattern": r"report\.csv"}])
        listing = operations_history.bulk_history(jst_now().date())["rows"]
        self.assertEqual(len(listing), 1)
        self.assertEqual(listing[0]["source_url"], url)
        self.assertEqual(listing[0]["sha256"], sha256(raw).hexdigest())

    def test_old_partial_capture_is_recovered_without_duplicating_concurrent_uploads(self):
        source = "ajax_us_stock_init"
        raw = '{"q":{"items":{"ABC":{"last":4}}}}'
        digest = sha256(raw.encode()).hexdigest()
        broken = store.market_log_fetch(source, "US", None, 200, None, digest, len(raw), "ok", 1, None)
        self.assertFalse(store.market_seen(source, digest))
        row = next(row for row in operations.dashboard(jst_now().date())["sources"] if row["name"] == source)
        self.assertEqual((row["status"], row["rows"]), ("failed", None))
        barrier = threading.Barrier(2)
        parser = market225.parse

        def parse_both(name, text):
            barrier.wait(timeout=4)
            return parser(name, text)

        with patch.object(market225, "parse", side_effect=parse_both), ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(lambda _: market225.ingest_raw(source, raw), range(2)))
        self.assertEqual(sorted(item["skipped"] for item in results), [False, True])
        self.assertTrue(store.market_seen(source, digest))
        rows = store.market_records(source, latest_only=False)
        self.assertEqual(len(rows), 1)
        self.assertNotEqual(rows[0]["fetch_id"], broken)

    def test_a_bad_row_rolls_back_all_rows_but_keeps_original_for_review(self):
        source = "ajax_us_stock_init"
        raw = '{"q":{"items":{"AAA":{},"BBB":{}}}}'
        with closing(sqlite3.connect(store.DB_PATH)) as conn, conn:
            conn.execute("""CREATE TRIGGER reject_row BEFORE INSERT ON market_record WHEN NEW.code='BBB'
                            BEGIN SELECT RAISE(ABORT, 'bad row'); END""")
        rejected = market225.ingest_raw(source, raw)
        self.assertEqual(rejected["parse_status"], "store_error")
        self.assertEqual(store.market_records(source, latest_only=False), [])
        self.assertEqual(operations_history.market_original(source, rejected["fetch_id"]), raw.encode())
        self.assertFalse(store.market_seen(source, sha256(raw.encode()).hexdigest()))
        with closing(sqlite3.connect(store.DB_PATH)) as conn, conn:
            conn.execute("DROP TRIGGER reject_row")
        self.assertEqual(market225.ingest_raw(source, raw)["rows"], 2)

    def test_legacy_db_retains_margin_detail_and_protects_official_prices(self):
        src = self.root / "legacy.db"
        with closing(sqlite3.connect(src)) as conn, conn:
            conn.execute("CREATE TABLE prices (code TEXT, date TEXT, close REAL)")
            conn.executemany("INSERT INTO prices VALUES (?,?,?)",
                             [("7203", "2026-11-18", 100), ("6758", "2026-11-18", 210)])
            conn.execute("CREATE TABLE margin_detail (code TEXT, date TEXT, payload TEXT)")
            conn.execute("INSERT INTO margin_detail VALUES ('7203','2026-11-18','{\"buy\":12}')")
        store.upsert_prices("7203", [{"date": "2026-11-18", "close": 105}], source="J")
        self.assertEqual(store.merge_database(src, overwrite=True), {"prices": 1, "margin_detail": 1})
        self.assertEqual(store.merge_database(src, overwrite=False), {"prices": 0, "margin_detail": 0})
        with closing(sqlite3.connect(store.DB_PATH)) as conn:
            price = conn.execute("SELECT close,source FROM prices WHERE code='7203'").fetchone()
        self.assertEqual(price, (105, "J"))
        self.assertEqual(store.fetch_margin_detail(["7203"])[0]["buy"], 12)
        with closing(sqlite3.connect(src)) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM prices").fetchone()[0], 2)

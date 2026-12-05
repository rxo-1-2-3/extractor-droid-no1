"""Operations workflow with saved input and a temporary database."""
from datetime import date
from importlib.util import find_spec
import io
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

from core import market225, operations, settings, store


class OperationsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.enterContext(patch.object(store, "DB_PATH", str(Path(temp.name) / "db.sqlite")))
        self.enterContext(patch.object(settings, "CFG_PATH", str(Path(temp.name) / "settings.json")))
        store.init_db()

    def test_failed_only_respects_terminal_state_and_leaves_remaining_out(self):
        job = SimpleNamespace(mode="daily", state="done",
                              failures=[{"code": "7203"}, {"code": "7203.T"}], remaining=["6758"])
        self.assertEqual(operations.retry_codes(job, failed_only=True), ["7203.T"])
        self.assertEqual(operations.retry_codes(job), ["7203.T", "6758.T"])
        job.state = "running"
        self.assertEqual(operations.retry_codes(job, failed_only=True), [])

    def test_dashboard_distinguishes_empty_failed_and_missing(self):
        today = operations.jst_now().date()
        names = list(market225.SOURCES)
        for name, status, rows in [(names[0], "ok", 0), (names[1], "fetch_error", None)]:
            store.market_log_fetch(name, "JP", "test", None, None, None, 0, status, rows, None)
        sources = {x["name"]: x for x in operations.dashboard(today)["sources"]}
        self.assertEqual((sources[names[0]]["status"], sources[names[0]]["rows"]), ("empty", 0))
        self.assertEqual((sources[names[1]]["status"], sources[names[1]]["rows"]), ("failed", None))
        self.assertIn(sources[names[2]]["status"], ("pending", "unavailable"))
        self.assertFalse(operations.dashboard(date(2026, 11, 23))["jpx_open"])

    def test_csv_preview_does_not_write_and_checks_official_priority(self):
        store.upsert_prices("7203", [{"date": "2026-11-18", "open": 100, "close": 120}], source="J")
        data = (b"code,date,open,close\n7203,2026-11-18,100,110\n6758,2026-11-18,200,220\n"
                b"6758,2026-11-18,200,220\n9999,,300,310\n")
        before = store.summary()["prices_rows"]
        result = operations.process_import(data, "input.csv", "overwrite")
        self.assertEqual(result["counts"], {"new": 1, "update": 0, "same": 1, "held": 2})
        self.assertEqual(result["details"][0]["changes"]["close"], [120, 110])
        self.assertEqual(store.summary()["prices_rows"], before)
        operations.process_import(data, "input.csv", "overwrite", apply=True)
        self.assertEqual(store.summary()["prices_rows"], before + 1)

    def test_excel_preview_distinguishes_skip_and_overwrite(self):
        store.upsert_margins("7203", [{"date": "2026-11-18", "sell": 10, "buy": 30}])
        data = io.BytesIO()
        pd.DataFrame([{"code": "7203", "date": "2026-11-18", "sell": 10, "buy": 40}]).to_excel(data, index=False)
        self.assertEqual(operations.process_import(data.getvalue(), "input.xlsx", "skip")["counts"]["held"], 1)
        self.assertEqual(operations.process_import(data.getvalue(), "input.xlsx", "overwrite")["counts"]["update"], 1)

    def test_saved_json_counts_skips_errors_and_identical_content(self):
        body = json.dumps({"results": [
            {"name": "ajax_us_stock_init", "raw": '{"q":{"items":{"XYZ":{"last":14}}}}'},
            {"name": "ajax_us_stock_init", "raw": "{}", "httpStatus": 404},
            {"name": "unknown", "raw": "{}"},
        ]}).encode()
        preview = operations.process_import(body, "capture.json", "skip")
        self.assertEqual(preview["counts"], {"new": 1, "update": 0, "same": 0, "held": 2})
        self.assertEqual(store.market_records("ajax_us_stock_init"), [])
        operations.process_import(body, "capture.json", "skip", apply=True)
        self.assertEqual(len(store.market_records("ajax_us_stock_init")), 1)
        self.assertEqual(operations.process_import(body, "capture.json", "skip")["counts"]["same"], 1)

    def test_browser_capture_explains_failed_and_unsupported_entries(self):
        url = market225.SOURCES["ajax_us_stock_init"]["url"]
        data = json.dumps({"apiResponses": [{"url": url, "status": 404},
                                             {"url": "https://example.invalid/", "status": 200},
                                             None]}).encode()
        report = operations.process_import(data, "capture.json", "skip")
        self.assertEqual(report["counts"]["held"], 3)
        self.assertEqual(report["details"][0]["reason"], "HTTP 404")

    @unittest.skipUnless(find_spec("flask"), "Flask is required for HTTP smoke tests")
    def test_confirm_rejects_changed_database_and_preserves_valid_preview(self):
        from app import app
        client = app.test_client()
        self.assertEqual(client.get("/operations").status_code, 200)
        # 他のページからデータの状態へ辿れること。ナビは「確かめる」グループ経由に
        # 変わったので、表示名ではなく行き先そのものを確かめる。
        self.assertIn(b'href="/operations"', client.get("/extract").data)
        self.assertEqual(client.get("/api/operations").status_code, 200)
        self.assertEqual(client.post("/api/operations/retry-source", json={}).status_code, 409)
        data = b"code,date,open,close\n7203,2026-11-18,100,110\n"

        def submit(token=None):
            form = {"file": (io.BytesIO(data), "test.csv"), "policy": "overwrite"}
            if token:
                form["preview_token"] = token
            return client.post("/api/operations/import", data=form)

        response = submit()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(store.summary()["prices_rows"], 0)
        token = response.get_json()["preview_token"]
        store.upsert_prices("7203", [{"date": "2026-11-18", "close": 120}])
        self.assertEqual(submit(token).status_code, 409)
        token = submit().get_json()["preview_token"]
        self.assertEqual(submit(token).get_json()["report"]["prices"], 1)

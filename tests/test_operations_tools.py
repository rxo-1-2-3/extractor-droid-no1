"""Check persisted presets, historical dates, source linkage, and workbook output."""
from datetime import date, datetime
from importlib.util import find_spec
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from openpyxl import load_workbook

from core import acquisition_presets, market225, operations_history, settings, store
from core.utils import JST


class OperationsToolsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.enterContext(patch.object(store, "DB_PATH", str(Path(temp.name) / "db.sqlite")))
        self.enterContext(patch.object(settings, "CFG_PATH", str(Path(temp.name) / "settings.json")))
        store.init_db()

    def test_preset_dates_selection_and_sensitive_fields(self):
        name, config = acquisition_presets.validate({
            "name": " 日次株価 ", "mode": "price_history", "tickers": "7203, 7203.T, 6758",
            "options": {"start_date": "2026-11-01", "end_date": "2026-11-18",
                        "export_format": "csv", "dow_cookie": "private", "yahoo_enabled": True},
        })
        self.assertEqual(config["tickers"], ["7203.T", "6758.T"])
        self.assertNotIn("dow_cookie", config["options"])
        self.assertNotIn("yahoo_enabled", config["options"])
        preset_id = store.save_acquisition_preset(name, config)
        self.assertEqual(acquisition_presets.public(store.acquisition_preset(preset_id))["options"], config["options"])
        store.init_db()
        self.assertEqual(len(store.acquisition_presets()), 1)
        self.assertEqual(store.save_acquisition_preset("変更", config, preset_id), preset_id)
        self.assertTrue(store.delete_acquisition_preset(preset_id))
        self.assertFalse(store.delete_acquisition_preset(preset_id))
        for options in ({"batch_include": []}, {"batch_include": ["unknown"]}):
            with self.assertRaises(ValueError):
                acquisition_presets.validate({"name": "仕事", "mode": "batch_jpx", "options": options})

    def test_source_provenance_keeps_exact_fetch_and_filters_historical_day(self):
        source = "ajax_us_stock_init"
        raw = '{"q":{"items":{"ABC":{"last":100}}}}'
        inserted = market225.ingest_raw(source, raw, url="https://user:pass@example.test/test?a=private")
        fetch_id = inserted["fetch_id"]
        with sqlite3.connect(store.DB_PATH) as conn:
            started = datetime(2026, 11, 21, 0, 15, tzinfo=JST).astimezone().replace(tzinfo=None).isoformat()
            conn.execute("UPDATE market_fetch SET fetched_at=? WHERE fetch_id=?", (started, fetch_id))
        self.assertEqual(operations_history.market_history(source, date(2026, 11, 20)), [])
        result, = operations_history.market_history(source, date(2026, 11, 21))
        self.assertEqual(result["request_url"], "https://example.test/test")
        self.assertEqual(result["fetch_id"], fetch_id)
        self.assertEqual(result["fetched_at"][:16], "2026-11-21T00:15")
        self.assertEqual(len(result["content_sha256"]), 64)
        self.assertEqual(operations_history.market_original(source, fetch_id), raw.encode())
        self.assertIsNone(operations_history.market_original("country_ny", fetch_id))

    def test_daily_report_uses_jst_day_and_quotes_formula_like_values_as_text(self):
        day = date(2026, 11, 21)
        sample = datetime(2026, 11, 21, 3, tzinfo=JST).astimezone().replace(tzinfo=None).isoformat()
        with sqlite3.connect(store.DB_PATH) as conn:
            conn.executemany(
                "INSERT INTO jobs (id,mode,state,started_at,finished_at,rows,note) VALUES (?,?,?,?,?,?,?)",
                [(f"job-{i}", "jpx", "done", sample, sample, i, "https://example.test/x?k=private") for i in range(55)],
            )
            conn.execute("INSERT INTO bulk_files (source,sheet,path,rows,fetched_at) VALUES (?,?,?,?,?)",
                         ("jpx", "=1+1", "/private/raw/sample.csv", 1, sample))
        workbook = load_workbook(operations_history.daily_workbook(day))
        self.assertEqual(workbook.sheetnames, ["概要", "市場データ225", "抽出ジョブ", "一括取得原本"])
        self.assertEqual(workbook["抽出ジョブ"].max_row, 56)
        self.assertEqual(workbook["抽出ジョブ"]["H2"].value, "https://example.test/x")
        cell = workbook["一括取得原本"]["B2"]
        self.assertEqual((cell.value, cell.data_type), ("=1+1", "s"))
        self.assertEqual(workbook["一括取得原本"]["C2"].value, "sample.csv")
        past = load_workbook(operations_history.daily_workbook(date(2026, 11, 20)))
        self.assertEqual(past["抽出ジョブ"].max_row, 1)
        self.assertEqual(past["一括取得原本"].max_row, 1)

    @unittest.skipUnless(find_spec("flask"), "Flask is required for HTTP smoke tests")
    def test_preset_runs_via_normal_start_and_report_is_an_xlsx_attachment(self):
        import app as web

        client = web.app.test_client()
        response = client.post("/api/operations/presets", json={
            "name": "JPX", "mode": "batch_jpx",
            "options": {"batch_include": ["jpx"], "export_format": "csv"},
        })
        self.assertEqual(response.status_code, 201)
        preset_id = response.get_json()["id"]
        with patch.object(web.jobmod, "running_job", return_value=None), patch.object(
            web.jobmod, "create"
        ) as create, patch.object(web.threading, "Thread") as thread:
            create.return_value.id = "stub"
            run = client.post(f"/api/operations/presets/{preset_id}/run")
            self.assertEqual(run.get_json()["job_id"], "stub")
            mode, tickers, opts = create.call_args.args
            self.assertEqual((mode, tickers), ("batch_jpx", ["BULK"]))
            self.assertEqual((opts["batch_include"], opts["export_format"]), (["jpx"], "csv"))
            thread.return_value.start.assert_called_once()
        self.assertEqual(client.delete(f"/api/operations/presets/{preset_id}").status_code, 200)
        report = client.get("/api/operations/report.xlsx")
        self.assertEqual(report.status_code, 200)
        self.assertEqual(report.headers["Cache-Control"], "no-store")
        self.assertIn(".xlsx", report.headers["Content-Disposition"])
        self.assertTrue(report.data.startswith(b"PK"))

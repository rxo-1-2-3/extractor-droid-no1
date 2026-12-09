"""Regression checks for standalone and portal settings, legacy data and Fibonacci."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from core import settings, store
from core.jobs import Job
from core.preferences import INTERNAL, LAYOUTS, SECRETS, settings_fields


class PreferencesTest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(settings, "CFG_PATH", str(Path(directory) / "settings.json")))
        self.enterContext(patch.object(store, "DB_PATH", str(Path(directory) / "test.sqlite")))
        from app import app

        store.init_db()
        self.client = app.test_client()

    def test_every_setting_has_one_control_except_internal_state(self):
        keys = [field["key"] for group in settings_fields().values() for field in group]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(set(keys), settings.DEFAULT_SETTINGS.keys() - INTERNAL)
        for mode in settings.JPX_REFERENCE_SOURCES:
            gate = settings.MODES[mode]["gate"]
            self.assertFalse(settings.DEFAULT_SETTINGS[gate])
            self.assertEqual(self.client.post("/api/start", json={"mode": mode}).status_code, 400)

    def test_retains_database_and_keeps_credentials_out_of_responses(self):
        secret = "fixture-test-secret-0123"
        settings.save_settings({"alphavantage_api_key": secret, "ui_width": 82})
        store.upsert_prices("7203", [{"date": "2026-12-01", "close": 2345}])
        for path in ("/", "/suite", "/extract", "/settings", "/api/settings", "/api/settings/backup"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, path)
            self.assertNotIn(secret.encode(), response.data, path)
            self.assertNotIn(b"{% set", response.data, path)
        backup = self.client.get("/api/settings/backup").get_json()
        self.assertFalse(backup["settings"].keys() & SECRETS)
        update = self.client.post("/api/settings", json={"ui_width": 99, "sleep_min": 0})
        self.assertEqual(update.status_code, 200)
        self.assertEqual(settings.load_settings()["sleep_min"], settings.SLEEP_FLOOR)
        self.assertEqual(self.client.post("/api/settings/restore", json=backup).status_code, 200)
        self.assertEqual(settings.load_settings()["ui_width"], 82)
        self.assertEqual(settings.load_settings()["alphavantage_api_key"], secret)
        self.assertEqual(self.client.post("/api/settings/reset", json={}).status_code, 400)
        self.assertEqual(self.client.post("/api/settings/reset", json={"confirm": True}).status_code, 200)
        self.assertEqual(settings.load_settings()["ui_width"], 100)
        self.assertEqual(store.summary()["prices_rows"], 1)

    def test_legacy_values_migrate_once_and_server_overrides_win(self):
        settings.save_settings({"ui_width": 82, "export_format": "json"})
        response = self.client.post("/api/settings/migrate", json={
            "ui_width": 90, "export_format": "csv", "jquants_enabled": True, "massive_api_key": "fixture",
        })
        self.assertEqual(response.status_code, 200)
        config = settings.load_settings()
        self.assertEqual(config["ui_width"], 82)
        self.assertEqual(config["export_format"], "json")
        self.assertTrue(config["jquants_enabled"])
        self.assertEqual(config["massive_api_key"], "fixture")
        self.client.post("/api/settings/migrate", json={"fibo_sources": "other-fixture.json"})
        self.assertEqual(settings.load_settings()["fibo_sources"], "")

    def test_navigation_settings_round_trip_and_named_routes_still_work(self):
        for layout in LAYOUTS:
            response = self.client.post("/api/settings", json={"ui_layout": layout})
            self.assertEqual(response.status_code, 200)
            self.assertIn(f'data-layout="{layout}"'.encode(), self.client.get("/suite").data)
        self.client.post("/api/settings", json={"ui_tab_order": ["stock"], "ui_hidden_tabs": ["catalog"]})
        page = self.client.get("/suite").data
        self.assertLess(page.index(b'data-tab="stock"'), page.index(b'data-tab="extract"'))
        self.assertNotIn(b'data-tab="catalog"', page)
        # 旧URLも生きていること。機能が -dl 側へ移ったものは転送になる
        # （統合ポータルを返していた頃は、開いても別の画面が出ていた）。
        for path in ("/explore", "/stock", "/market", "/fibonacci",
                     "/operations", "/manual"):
            self.assertEqual(self.client.get(path).status_code, 200, path)
        for path, goes_to, title in (
                ("/combine", "/combine-dl", "シート結合".encode()),
                ("/ledger", "/ledger-dl", "予想台帳".encode()),
                ("/sources", "/sources-dl", "データソース一覧".encode()),
                ("/catalog", "/catalog-dl", "日付指定ダウンロード".encode()),
                ("/convert", "/convert-dl", "PDF解析投入".encode()),
                ("/assoc", "/assoc-dl", "アソシエーション".encode()),
                ("/viz", "/viz-dl", "自動グラフ".encode()),
                ("/ml", "/ml-dl", "AutoML".encode())):
            moved = self.client.get(path)
            self.assertEqual(moved.status_code, 308, path)
            self.assertTrue(moved.headers["Location"].endswith(goes_to), path)
            landed = self.client.get(path, follow_redirects=True)
            self.assertEqual(landed.status_code, 200, path)
            self.assertIn(title, landed.data, path)        # 中身が本物のページか
        self.assertNotIn(b'id="fiboLiveForm"', self.client.get("/suite").data)
        self.assertNotIn(b'id="fiboLiveForm"', self.client.get("/extract").data)
        self.assertIn(b'id="fiboLiveForm"', self.client.get("/fibonacci").data)
        self.assertEqual(self.client.get("/api/fibo/preview").get_json()["hits"], [])

    def test_jscc_document_catalog_keeps_archives_and_downloads_first_per_column(self):
        from core.jpxreference import parse, _save_jscc_latest

        raw = """<h2>JSCC statistics</h2><table>
        <tr><td>2026-Q3</td><td><a href="/jscc/latest.xlsx"></a></td>
            <td><a href="/jscc/latest.pdf"></a></td></tr>
        <tr><td>2026-Q2</td><td><a href="/jscc/older.xlsx"></a></td>
            <td><a href="https://example.invalid/not-a-jpx-file.pdf"></a></td></tr></table>"""
        mode = "jscc_disclosure"
        frame = parse(raw.encode(), mode)["JSCC 定量開示"]
        self.assertEqual(list(frame["資料名"]), ["latest.xlsx", "latest.pdf", "older.xlsx"])
        job = Job(mode, ["BULK"], {})
        with patch("core.bulk._get", side_effect=[b"PK\x03\x04sample", b"%PDF-sample"]) as fetch:
            with patch("core.bulk._save_raw", side_effect=["latest-local.xlsx", "latest-local.pdf"]) as save:
                _save_jscc_latest(job, frame, fetch, save)
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(list(frame["原本"]), ["latest-local.xlsx", "latest-local.pdf", ""])

    def test_logs_redact_auth_parameters(self):
        job = Job("massive", ["BULK"], {"massive_api_key": "fixture key"})
        job.log("warn", "bad response for fixture key")
        job.note_error_url("https://example.invalid/?apiKey=fixture+key", "fixture key")
        job.finish("error", "fixture key")
        self.assertNotIn("fixture key", str(job.snapshot()))
        self.assertNotIn("fixture+key", str(job.snapshot()))

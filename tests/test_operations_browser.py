"""Exercise the operations page in Chromium against the actual Flask routes."""
from importlib.util import find_spec
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch


@unittest.skipUnless(os.environ.get("EXTRACTOR_BROWSER_SMOKE") == "1" and find_spec("flask"),
                     "Chromium smoke test is enabled separately")
class OperationsBrowserTest(unittest.TestCase):
    def test_mobile_preset_lineage_report_and_inspection(self):
        from playwright.sync_api import expect, sync_playwright
        from werkzeug.serving import make_server
        from core import market225, settings, store

        with tempfile.TemporaryDirectory() as temp, patch.object(
            store, "DB_PATH", str(Path(temp) / "db.sqlite")
        ), patch.object(settings, "CFG_PATH", str(Path(temp) / "settings.json")):
            from app import app

            store.init_db()
            market225.ingest_raw("ajax_us_stock_init", '{"q":{"items":{"ABC":{"last":100}}}}')
            server = make_server("127.0.0.1", 0, app)
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                with sync_playwright() as playwright, playwright.chromium.launch(
                    executable_path=os.environ.get("EXTRACTOR_CHROMIUM_EXECUTABLE") or None
                ) as browser:
                    page = browser.new_page(viewport={"width": 390, "height": 844}, accept_downloads=True)
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.goto(f"http://127.0.0.1:{server.server_port}/operations")

                    market = page.locator("#sources").get_by_role("row").filter(has_text="ajax_us_stock_init")
                    market.get_by_role("button", name="来歴").click()
                    dialog = page.get_by_role("dialog")
                    expect(dialog.get_by_text("SHA-256", exact=False)).to_be_visible()
                    with page.expect_download() as original:
                        dialog.get_by_role("link", name="保存原本をダウンロード").click()
                    self.assertRegex(original.value.suggested_filename, r"market-original-\d+\.txt")
                    dialog.get_by_role("button", name="閉じる").click()

                    page.get_by_text("新規プリセット", exact=True).click()
                    page.locator("#preset-name").fill("JPX確認用")
                    page.locator("#preset-mode").select_option("batch_jpx")
                    page.get_by_role("button", name="すべて解除").click()
                    page.locator('#preset-items input[value="jpx"]').check()
                    page.locator("#preset-save").click()
                    expect(page.locator("#preset-list")).to_contain_text("JPX確認用")
                    expect(page.locator("#preset-list")).to_contain_text("1 項目")

                    with page.expect_download() as report:
                        page.get_by_role("link", name="日次レポート（Excel）").click()
                    self.assertRegex(report.value.suggested_filename, r"operations-\d{4}-\d{2}-\d{2}\.xlsx")

                    page.locator("#file").set_input_files({
                        "name": "sample.csv", "mimeType": "text/csv",
                        "buffer": b"code,date,open,close\n7203,2026-11-18,100,110\n",
                    })
                    page.get_by_role("button", name="検品する").click()
                    expect(page.locator("#preview-result")).to_be_visible()
                    expect(page.locator("#apply")).to_be_disabled()
                    page.locator("#confirm").check()
                    page.locator("#apply").click()
                    expect(page.locator("#import-message")).to_contain_text("保存処理 1 件")
                    self.assertEqual(store.summary()["prices_rows"], 1)
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth === innerWidth"))
                    self.assertEqual(errors, [])
            finally:
                server.shutdown()
                worker.join(timeout=5)
                server.server_close()

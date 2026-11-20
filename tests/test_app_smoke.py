"""Exercise the Flask routes with an empty temporary database and no network."""

from importlib.util import find_spec
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from core import settings, store


@unittest.skipUnless(find_spec("flask"), "Flask is required for HTTP smoke tests")
class AppSmoke(unittest.TestCase):
    def test_primary_ui_and_market_routes(self):
        import importlib
        import os

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            cleared_env = dict(os.environ)
            for key in ("EXTRACTOR_WEB_ORIGIN", "EXTRACTOR_WEB_USER", "EXTRACTOR_WEB_PASSWORD_HASH"):
                cleared_env.pop(key, None)
            with patch.object(store, "DB_PATH", str(root / "test.db")), patch.object(
                settings, "CFG_PATH", str(root / "settings.json")
            ), patch.dict(os.environ, cleared_env, clear=True):
                app = importlib.import_module("app").app
                client = app.test_client()
                extract = client.get("/extract")
                self.assertEqual(extract.status_code, 200)
                self.assertIn(b'id="watchPanel"', extract.data)
                self.assertIn(b'id="priceLimitAutoNews"', extract.data)
                self.assertEqual(client.get("/").status_code, 200)
                response = client.get("/api/watch/log")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.get_json()["rows"], [])
                response = client.get("/api/fibo/preview")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.get_json()["hits"], [])
                self.assertEqual(client.get("/api/market/status").status_code, 200)

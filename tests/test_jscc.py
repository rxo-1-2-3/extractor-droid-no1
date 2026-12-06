"""JSCC モジュールのユニットテスト。"""

import io
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

import pandas as pd

from core import jscc, watch


# ── テスト用のダミー HTML ────────────────────────────────────────────────
SAMPLE_HTML = """
<html><body>
<table>
  <tr><td>
    <a href="/jscc/kaisya/cimhll0000000ouc-att/2026Q3_j.xlsx">xlsx</a>
  </td></tr>
  <tr><td>
    <a href="/jscc/kaisya/cimhll0000000ouc-att/summary_j_2026Q3.pdf">pdf</a>
  </td></tr>
  <tr><td>
    <a href="/jscc/toukei_irs_archive/abc-att/irs_toukei_getuji_202611.xlsx">xlsx</a>
  </td></tr>
  <tr><td>
    <a href="/jscc/index.html">ホーム</a>
  </td></tr>
</table>
</body></html>
"""


class TestLinkExtractor(unittest.TestCase):
    """HTML からダウンロードリンクを抽出するテスト。"""

    def test_extract_xlsx_pdf(self):
        links = jscc._extract_links(SAMPLE_HTML)
        self.assertEqual(len(links), 3)
        self.assertTrue(links[0].endswith("2026Q3_j.xlsx"))
        self.assertTrue(links[1].endswith("summary_j_2026Q3.pdf"))
        self.assertTrue(links[2].endswith("irs_toukei_getuji_202611.xlsx"))

    def test_absolute_url(self):
        links = jscc._extract_links(SAMPLE_HTML)
        for link in links:
            self.assertTrue(link.startswith("https://"), f"Not absolute: {link}")

    def test_no_non_download_links(self):
        links = jscc._extract_links(SAMPLE_HTML)
        for link in links:
            self.assertNotIn("index.html", link)

    def test_empty_html(self):
        self.assertEqual(jscc._extract_links(""), [])
        self.assertEqual(jscc._extract_links("<html></html>"), [])


class TestSortLinks(unittest.TestCase):
    """リンクの日付降順ソートのテスト。"""

    def test_sort_by_date(self):
        links = [
            "https://example.com/data_202601.xlsx",
            "https://example.com/data_202612.xlsx",
            "https://example.com/data_202606.xlsx",
        ]
        sorted_links = jscc._sort_links_newest(links)
        self.assertIn("202612", sorted_links[0])
        self.assertIn("202601", sorted_links[-1])

    def test_quarterly_sort(self):
        links = [
            "https://example.com/2025Q1_j.xlsx",
            "https://example.com/2026Q3_j.xlsx",
            "https://example.com/2026Q1_j.xlsx",
        ]
        sorted_links = jscc._sort_links_newest(links)
        self.assertIn("2026Q3", sorted_links[0])
        self.assertIn("2025Q1", sorted_links[-1])


class TestPages(unittest.TestCase):
    """PAGES 定義の整合性テスト。"""

    def test_all_pages_have_required_keys(self):
        for page in jscc.PAGES:
            self.assertIn("key", page)
            self.assertIn("url", page)
            self.assertIn("desc", page)
            self.assertTrue(page["url"].startswith("https://"))

    def test_unique_keys(self):
        keys = [p["key"] for p in jscc.PAGES]
        self.assertEqual(len(keys), len(set(keys)))

    def test_page_count(self):
        self.assertEqual(len(jscc.PAGES), 5)


class TestWatchJscc(unittest.TestCase):
    """watch.py に JSCC RSS フィードが追加されていることを確認。"""

    def test_jscc_feeds_in_watch(self):
        jscc_feeds = [f for f in watch.WATCH_FEEDS if "jscc" in f]
        self.assertEqual(len(jscc_feeds), 2)
        self.assertTrue(any("feed.xml" in f for f in jscc_feeds))
        self.assertTrue(any("urgent_info.xml" in f for f in jscc_feeds))

    def test_jscc_feed_rules(self):
        jscc_rules = {k: v for k, v in watch.FEED_RULES.items() if "jscc" in k}
        self.assertGreaterEqual(len(jscc_rules), 2)
        for key, rule in jscc_rules.items():
            self.assertEqual(rule["mode"], "jscc")

    def test_jscc_content_rules(self):
        jscc_rules = [r for r in watch.RULES if r.get("mode") == "jscc"]
        self.assertGreaterEqual(len(jscc_rules), 1,
                                "RULESにJSCCモードのルールが必要")


class TestFetchJscc(unittest.TestCase):
    """fetch_jscc の統合テスト（ネットワーク不要・モック使用）。"""

    def _make_job(self, **opts):
        return SimpleNamespace(
            mode="jscc", state="running", rows=0,
            opts=opts, done=0, stop_flag=threading.Event(),
            log=MagicMock(),
        )

    def test_fetch_returns_summary_on_network_error(self):
        """ページ取得がすべて失敗しても summary シートは返る。"""
        mock_bulk = MagicMock()
        mock_bulk._get.side_effect = RuntimeError("test: network error")

        with patch.object(jscc, "_bulk", mock_bulk):
            job = self._make_job()
            result = jscc.fetch_jscc(job)

        self.assertIn("JSCC_対象ページ一覧", result)
        self.assertEqual(len(result["JSCC_対象ページ一覧"]), len(jscc.PAGES))

    def test_fetch_downloads_xlsx(self):
        """xlsx リンクを見つけてダウンロード・読み込みする流れ。"""
        # Excel ファイルのダミーデータ
        buf = io.BytesIO()
        pd.DataFrame([{"A": 1, "B": 2}]).to_excel(buf, index=False)
        xlsx_bytes = buf.getvalue()

        def mock_get(url, **kw):
            if url.endswith(".html"):
                return SAMPLE_HTML.encode("utf-8")
            if url.endswith(".xlsx"):
                return xlsx_bytes
            if url.endswith(".pdf"):
                return b"%PDF-1.4 dummy"
            return b""

        mock_bulk = MagicMock()
        mock_bulk._get.side_effect = mock_get
        mock_bulk._save_raw = MagicMock()

        with patch.object(jscc, "_bulk", mock_bulk):
            job = self._make_job(jscc_pages="定量開示", jscc_max_files=2)
            result = jscc.fetch_jscc(job)

        # summary は必ず返る
        self.assertIn("JSCC_対象ページ一覧", result)
        # 1 ページのみ（定量開示）
        self.assertEqual(len(result["JSCC_対象ページ一覧"]), 1)
        # xlsx のシートが追加されている（2件ダウンロード、うち xlsx 2 件）
        xlsx_sheets = [k for k in result if k.startswith("JSCC_定量開示")]
        self.assertGreaterEqual(len(xlsx_sheets), 1)

    def test_stop_flag_aborts(self):
        """stop_flag が立っていたら即座にリターン。"""
        mock_bulk = MagicMock()
        with patch.object(jscc, "_bulk", mock_bulk):
            job = self._make_job()
            job.stop_flag.set()
            result = jscc.fetch_jscc(job)

        self.assertIn("JSCC_対象ページ一覧", result)
        # _get は呼ばれない
        mock_bulk._get.assert_not_called()

    def test_page_filter(self):
        """jscc_pages でページを絞り込めること。"""
        mock_bulk = MagicMock()
        mock_bulk._get.side_effect = RuntimeError("skip")

        with patch.object(jscc, "_bulk", mock_bulk):
            job = self._make_job(jscc_pages="IRS月次,CDS月次")
            result = jscc.fetch_jscc(job)

        # summary にはフィルタ対象のみ
        self.assertEqual(len(result["JSCC_対象ページ一覧"]), 2)


class TestBulkRegistration(unittest.TestCase):
    """bulk.py と settings.py に jscc が登録されているか確認。"""

    def test_bulk_dict_has_jscc(self):
        from core.bulk import BULK
        self.assertIn("jscc", BULK)
        self.assertTrue(callable(BULK["jscc"]))

    def test_settings_modes_has_jscc(self):
        from core.settings import MODES
        self.assertIn("jscc", MODES)
        self.assertEqual(MODES["jscc"]["engine"], "bulk")
        self.assertFalse(MODES["jscc"]["tickers"])


if __name__ == "__main__":
    unittest.main()

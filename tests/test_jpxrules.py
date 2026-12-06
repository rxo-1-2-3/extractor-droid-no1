"""JPX 規則改正モジュールのユニットテスト。"""

import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

from core import jpxrules


# ── テスト用のダミー HTML ────────────────────────────────────────────────
SAMPLE_REVISE_HTML = """
<html><body>
<table>
  <tr><td>
    <a href="/rules-participants/rules/revise/t13vrt000002gr1u-att/gaiyo.pdf">概要</a>
  </td></tr>
  <tr><td>
    <a href="/rules-participants/rules/revise/t13vrt000002gr1u-att/shinkyu.pdf">新旧対照表</a>
  </td></tr>
  <tr><td>
    <a href="/rules-participants/rules/revise/t13vrt000002abc-att/gaiyo_TSE.pdf">概要（TSE）</a>
  </td></tr>
  <tr><td>
    <a href="/rules-participants/rules/revise/t13vrt000002abc-att/sinkyu.pdf">新旧</a>
  </td></tr>
  <tr><td>
    <a href="/rules-participants/rules/revise/index.html">ホーム</a>
  </td></tr>
</table>
</body></html>
"""


class TestPdfLinkExtractor(unittest.TestCase):
    """PDF リンク抽出のテスト。"""

    def test_extract_pdf_links(self):
        parser = jpxrules._PdfLinkExtractor()
        parser.feed(SAMPLE_REVISE_HTML)
        self.assertEqual(len(parser.links), 4)
        for link in parser.links:
            self.assertTrue(link["href"].endswith(".pdf"))

    def test_link_text_captured(self):
        parser = jpxrules._PdfLinkExtractor()
        parser.feed(SAMPLE_REVISE_HTML)
        self.assertEqual(parser.links[0]["text"], "概要")
        self.assertEqual(parser.links[1]["text"], "新旧対照表")

    def test_non_pdf_excluded(self):
        parser = jpxrules._PdfLinkExtractor()
        parser.feed(SAMPLE_REVISE_HTML)
        for link in parser.links:
            self.assertNotIn("index.html", link["href"])

    def test_empty_html(self):
        parser = jpxrules._PdfLinkExtractor()
        parser.feed("")
        self.assertEqual(len(parser.links), 0)


class TestClassifyPdf(unittest.TestCase):
    """PDF 分類のテスト。"""

    def test_gaiyo(self):
        self.assertEqual(jpxrules._classify_pdf("http://x/gaiyo.pdf"), "概要")
        self.assertEqual(jpxrules._classify_pdf("http://x/gaiyo_TSE.pdf"), "概要")

    def test_shinkyu(self):
        self.assertEqual(jpxrules._classify_pdf("http://x/shinkyu.pdf"), "新旧対照表")
        self.assertEqual(jpxrules._classify_pdf("http://x/sinkyu.pdf"), "新旧対照表")

    def test_other(self):
        self.assertEqual(jpxrules._classify_pdf("http://x/document.pdf"), "その他")


class TestTabPages(unittest.TestCase):
    """TAB_PAGES 定義の整合性テスト。"""

    def test_all_tabs_have_required_keys(self):
        for tab in jpxrules.TAB_PAGES:
            self.assertIn("key", tab)
            self.assertIn("url", tab)
            self.assertIn("desc", tab)
            self.assertTrue(tab["url"].startswith("https://"))

    def test_unique_keys(self):
        keys = [t["key"] for t in jpxrules.TAB_PAGES]
        self.assertEqual(len(keys), len(set(keys)))

    def test_tab_count(self):
        self.assertEqual(len(jpxrules.TAB_PAGES), 4)


class TestFetchJpxRules(unittest.TestCase):
    """fetch_jpx_rules の統合テスト（モック使用）。"""

    def _make_job(self, **opts):
        return SimpleNamespace(
            mode="jpx_rules", state="running", rows=0,
            opts=opts, done=0, stop_flag=threading.Event(),
            log=MagicMock(),
        )

    def test_fetch_returns_pdf_list(self):
        """正常なHTMLからPDFリストを取得できる。"""
        mock_bulk = MagicMock()

        def mock_get(url, **kw):
            if url.endswith(".html"):
                return SAMPLE_REVISE_HTML.encode("utf-8")
            return b"%PDF-1.4 dummy"

        mock_bulk._get.side_effect = mock_get
        mock_bulk._save_raw = MagicMock()

        with patch.object(jpxrules, "_bulk", mock_bulk):
            job = self._make_job(jpxrules_tabs="東証")
            result = jpxrules.fetch_jpx_rules(job)

        # 東証タブのシートがある
        sheet_keys = [k for k in result if "東証" in k and k != "JPX規則_概要"]
        self.assertEqual(len(sheet_keys), 1)
        df = result[sheet_keys[0]]
        self.assertEqual(len(df), 4)  # 4 PDF links
        self.assertIn("種別", df.columns)

    def test_fetch_network_error(self):
        """ネットワークエラーでも概要シートは返る。"""
        mock_bulk = MagicMock()
        mock_bulk._get.side_effect = RuntimeError("network error")

        with patch.object(jpxrules, "_bulk", mock_bulk):
            job = self._make_job()
            result = jpxrules.fetch_jpx_rules(job)

        self.assertIn("JPX規則_概要", result)

    def test_stop_flag_aborts(self):
        """stop_flag で即座に停止。"""
        mock_bulk = MagicMock()
        with patch.object(jpxrules, "_bulk", mock_bulk):
            job = self._make_job()
            job.stop_flag.set()
            result = jpxrules.fetch_jpx_rules(job)

        mock_bulk._get.assert_not_called()

    def test_tab_filter(self):
        """タブ絞り込みが機能する。"""
        mock_bulk = MagicMock()
        mock_bulk._get.return_value = SAMPLE_REVISE_HTML.encode("utf-8")
        mock_bulk._save_raw = MagicMock()

        with patch.object(jpxrules, "_bulk", mock_bulk):
            job = self._make_job(jpxrules_tabs="東証,大証")
            result = jpxrules.fetch_jpx_rules(job)

        # 東証と大証のシートがある（+概要）
        tab_sheets = [k for k in result if k != "JPX規則_概要"]
        self.assertEqual(len(tab_sheets), 2)


class TestBulkRegistration(unittest.TestCase):
    """bulk.py と settings.py に jpx_rules が登録されているか確認。"""

    def test_bulk_dict_has_jpx_rules(self):
        from core.bulk import BULK
        self.assertIn("jpx_rules", BULK)
        self.assertTrue(callable(BULK["jpx_rules"]))

    def test_settings_modes_has_jpx_rules(self):
        from core.settings import MODES
        self.assertIn("jpx_rules", MODES)
        self.assertEqual(MODES["jpx_rules"]["engine"], "bulk")


if __name__ == "__main__":
    unittest.main()

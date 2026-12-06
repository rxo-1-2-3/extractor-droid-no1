"""lexis-asone JPX 諸規則モジュールのユニットテスト。"""

import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

from core import jpxregs


# ── テスト用のダミー HTML ────────────────────────────────────────────────
SAMPLE_INDEX_HTML = """
<html><body>
<ul>
  <li><a href="rule/tosho_regu_201305070007001.html">業務規程</a></li>
  <li><a href="rule/tosho_regu_201305070007002.html">業務規程施行規則</a></li>
  <li><a href="rule/dsho_dreg_201305070009001.html">業務規程（大証）</a></li>
  <li><a href="about.html">このサイトについて</a></li>
  <li><a href="rule/tosho_regu_201305070007003.html">受託契約準則</a></li>
</ul>
<iframe src="sub_page.html"></iframe>
</body></html>
"""

SAMPLE_SUB_HTML = """
<html><body>
<a href="rule/dsho_dreg_201305070009002.html">受託契約準則（大証）</a>
<a href="rule/tosho_regu_201305070007004.html">定款</a>
</body></html>
"""


class TestRuleLinkExtractor(unittest.TestCase):
    """規則リンク抽出のテスト。"""

    def test_extract_rule_links(self):
        parser = jpxregs._RuleLinkExtractor()
        parser.feed(SAMPLE_INDEX_HTML)
        self.assertEqual(len(parser.links), 4)

    def test_link_text_captured(self):
        parser = jpxregs._RuleLinkExtractor()
        parser.feed(SAMPLE_INDEX_HTML)
        self.assertEqual(parser.links[0]["text"], "業務規程")

    def test_non_rule_excluded(self):
        parser = jpxregs._RuleLinkExtractor()
        parser.feed(SAMPLE_INDEX_HTML)
        for link in parser.links:
            self.assertNotIn("about.html", link["href"])

    def test_empty_html(self):
        parser = jpxregs._RuleLinkExtractor()
        parser.feed("")
        self.assertEqual(len(parser.links), 0)


class TestSubpageLinkExtractor(unittest.TestCase):
    """サブページリンク抽出のテスト。"""

    def test_extract_subpage_links(self):
        parser = jpxregs._SubpageLinkExtractor()
        parser.feed(SAMPLE_INDEX_HTML)
        self.assertIn("sub_page.html", parser.links)

    def test_no_external_links(self):
        html = '<a href="https://external.com/page.html">外部</a>'
        parser = jpxregs._SubpageLinkExtractor()
        parser.feed(html)
        self.assertEqual(len(parser.links), 0)


class TestClassifyRule(unittest.TestCase):
    """規則分類のテスト。"""

    def test_tosho(self):
        self.assertEqual(jpxregs._classify_rule("rule/tosho_regu_001.html"), "東証/東商取")

    def test_dsho(self):
        self.assertEqual(jpxregs._classify_rule("rule/dsho_dreg_001.html"), "大阪取引所")

    def test_other(self):
        self.assertEqual(jpxregs._classify_rule("rule/unknown_001.html"), "その他")


class TestFetchJpxRegs(unittest.TestCase):
    """fetch_jpx_regs の統合テスト（モック使用）。"""

    def _make_job(self, **opts):
        return SimpleNamespace(
            mode="jpx_regs", state="running", rows=0,
            opts=opts, done=0, stop_flag=threading.Event(),
            log=MagicMock(),
        )

    def test_fetch_returns_catalog(self):
        """インデックス+サブページから規則カタログを取得できる。"""
        mock_bulk = MagicMock()

        call_count = [0]
        def mock_get(url, **kw):
            call_count[0] += 1
            if "sub_page" in url:
                return SAMPLE_SUB_HTML.encode("utf-8")
            return SAMPLE_INDEX_HTML.encode("utf-8")

        mock_bulk._get.side_effect = mock_get
        mock_bulk._save_raw = MagicMock()

        with patch.object(jpxregs, "_bulk", mock_bulk):
            job = self._make_job()
            result = jpxregs.fetch_jpx_regs(job)

        self.assertIn("JPX諸規則_一覧", result)
        df = result["JPX諸規則_一覧"]
        # index: 3 tosho + 1 dsho = 4, sub: 1 dsho + 1 tosho = 2 → total 6 unique
        self.assertEqual(len(df), 6)
        self.assertIn("分類", df.columns)
        self.assertIn("規則名", df.columns)

    def test_fetch_has_category_summary(self):
        """分類別集計シートがある。"""
        mock_bulk = MagicMock()
        mock_bulk._get.return_value = SAMPLE_INDEX_HTML.encode("utf-8")
        mock_bulk._save_raw = MagicMock()

        with patch.object(jpxregs, "_bulk", mock_bulk):
            job = self._make_job()
            result = jpxregs.fetch_jpx_regs(job)

        self.assertIn("JPX諸規則_分類別", result)

    def test_fetch_network_error(self):
        """ネットワークエラーでも結果シートは返る。"""
        mock_bulk = MagicMock()
        mock_bulk._get.side_effect = RuntimeError("network error")

        with patch.object(jpxregs, "_bulk", mock_bulk):
            job = self._make_job()
            result = jpxregs.fetch_jpx_regs(job)

        self.assertIn("JPX諸規則_結果", result)

    def test_stop_flag_aborts(self):
        """stop_flag で即座に停止。"""
        mock_bulk = MagicMock()
        with patch.object(jpxregs, "_bulk", mock_bulk):
            job = self._make_job()
            job.stop_flag.set()
            result = jpxregs.fetch_jpx_regs(job)

        # _get はインデックス取得の1回だけ（stop前に呼ばれる）
        # → stop_flag チェックはサブページループ内なのでindex取得は1回発生
        self.assertLessEqual(mock_bulk._get.call_count, 1)

    def test_dedup_links(self):
        """重複リンクが除去される。"""
        dup_html = """
        <a href="rule/tosho_regu_001.html">規則A</a>
        <a href="rule/tosho_regu_001.html">規則A（重複）</a>
        <a href="rule/tosho_regu_002.html">規則B</a>
        """
        mock_bulk = MagicMock()
        mock_bulk._get.return_value = dup_html.encode("utf-8")
        mock_bulk._save_raw = MagicMock()

        with patch.object(jpxregs, "_bulk", mock_bulk):
            job = self._make_job()
            result = jpxregs.fetch_jpx_regs(job)

        df = result["JPX諸規則_一覧"]
        self.assertEqual(len(df), 2)  # 重複除去済み


class TestBulkRegistration(unittest.TestCase):
    """bulk.py と settings.py に jpx_regs が登録されているか確認。"""

    def test_bulk_dict_has_jpx_regs(self):
        from core.bulk import BULK
        self.assertIn("jpx_regs", BULK)
        self.assertTrue(callable(BULK["jpx_regs"]))

    def test_settings_modes_has_jpx_regs(self):
        from core.settings import MODES
        self.assertIn("jpx_regs", MODES)
        self.assertEqual(MODES["jpx_regs"]["engine"], "bulk")


if __name__ == "__main__":
    unittest.main()

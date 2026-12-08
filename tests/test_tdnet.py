"""TDnet モジュールのユニットテスト。"""

import threading
import urllib.error
import unittest
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

from core import tdnet


# ── テスト用のダミー HTML ────────────────────────────────────────────────
SAMPLE_LIST_HTML = """
<html><body>
<div id="kaiji-date-1">2026年12月04日</div>
<div class="kaijiSum">1～3件&nbsp;/&nbsp;全3件</div>
<table>
  <tr class="oddnew-M oddnew-tit">
    <td class="kjTime">15:30</td>
    <td class="kjCode">1234</td>
    <td class="kjName">テスト株式会社</td>
    <td class="kjTitle"><a href="140120261204592040.pdf">決算短信</a></td>
    <td class="kjXbrl"><a href="091220261204592063.zip">XBRL</a></td>
    <td class="kjPlace">東</td>
    <td class="kjHistroy"></td>
  </tr>
  <tr class="evennew-M evennew-tit">
    <td class="kjTime">15:00</td>
    <td class="kjCode">5678</td>
    <td class="kjName">サンプル工業</td>
    <td class="kjTitle"><a href="140120261204592041.pdf">配当予想の修正</a></td>
    <td class="kjXbrl"></td>
    <td class="kjPlace">東 名</td>
    <td class="kjHistroy"></td>
  </tr>
  <tr class="oddnew-M oddnew-tit">
    <td class="kjTime">14:00</td>
    <td class="kjCode">9012</td>
    <td class="kjName">ABC Holdings</td>
    <td class="kjTitle">代表取締役の異動</td>
    <td class="kjXbrl"></td>
    <td class="kjPlace">東</td>
    <td class="kjHistroy"></td>
  </tr>
</table>
</body></html>
"""

EMPTY_HTML = """
<html><body>
<div id="kaiji-date-1">2026年12月07日</div>
<div class="kaijiSum">0件</div>
<table></table>
</body></html>
"""


class TestTdnetParser(unittest.TestCase):
    """HTML パーサーのテスト。"""

    def test_parse_rows(self):
        parsed = tdnet._parse_list_page(SAMPLE_LIST_HTML)
        self.assertEqual(len(parsed.rows), 3)

    def test_parse_columns(self):
        parsed = tdnet._parse_list_page(SAMPLE_LIST_HTML)
        row = parsed.rows[0]
        self.assertEqual(row["kjTime"], "15:30")
        self.assertEqual(row["kjCode"], "1234")
        self.assertEqual(row["kjName"], "テスト株式会社")
        self.assertIn("決算短信", row["kjTitle"])
        self.assertEqual(row["kjPlace"], "東")

    def test_parse_pdf_links(self):
        parsed = tdnet._parse_list_page(SAMPLE_LIST_HTML)
        self.assertEqual(len(parsed.pdf_links), 2)
        self.assertTrue(parsed.pdf_links[0].endswith(".pdf"))

    def test_parse_xbrl_links(self):
        parsed = tdnet._parse_list_page(SAMPLE_LIST_HTML)
        self.assertEqual(len(parsed.xbrl_links), 1)
        self.assertTrue(parsed.xbrl_links[0].endswith(".zip"))

    def test_parse_total_count(self):
        parsed = tdnet._parse_list_page(SAMPLE_LIST_HTML)
        self.assertEqual(parsed.total_count, 3)

    def test_parse_date(self):
        parsed = tdnet._parse_list_page(SAMPLE_LIST_HTML)
        self.assertEqual(parsed.date_str, "20261204")

    def test_pdf_url_in_row(self):
        parsed = tdnet._parse_list_page(SAMPLE_LIST_HTML)
        self.assertIn("pdf_url", parsed.rows[0])
        self.assertTrue(parsed.rows[0]["pdf_url"].endswith(".pdf"))

    def test_xbrl_url_in_row(self):
        parsed = tdnet._parse_list_page(SAMPLE_LIST_HTML)
        self.assertIn("xbrl_url", parsed.rows[0])
        self.assertTrue(parsed.rows[0]["xbrl_url"].endswith(".zip"))

    def test_empty_html(self):
        parsed = tdnet._parse_list_page(EMPTY_HTML)
        self.assertEqual(len(parsed.rows), 0)

    def test_empty_string(self):
        parsed = tdnet._parse_list_page("")
        self.assertEqual(len(parsed.rows), 0)
        self.assertIsNone(parsed.total_count)


class TestFetchTdnet(unittest.TestCase):
    """fetch_tdnet の統合テスト（モック使用）。"""

    def _make_job(self, **opts):
        return SimpleNamespace(
            mode="tdnet", state="running", rows=0,
            opts=opts, done=0, stop_flag=threading.Event(),
            log=MagicMock(),
        )

    def test_fetch_returns_data(self):
        """正常なHTMLからDataFrameを取得できる。"""
        mock_bulk = MagicMock()
        mock_bulk._get.return_value = SAMPLE_LIST_HTML.encode("utf-8")
        mock_bulk._save_raw = MagicMock()

        with patch.object(tdnet, "_bulk", mock_bulk):
            job = self._make_job(tdnet_date="20261204")
            result = tdnet.fetch_tdnet(job)

        # 一覧シートがある
        sheet_keys = [k for k in result if k.startswith("TDnet_2026")]
        self.assertEqual(len(sheet_keys), 1)
        df = result[sheet_keys[0]]
        self.assertEqual(len(df), 3)
        self.assertIn("コード", df.columns)
        self.assertIn("会社名", df.columns)

    def test_fetch_empty_day(self):
        """開示なしの日は結果シートが返る。"""
        mock_bulk = MagicMock()
        mock_bulk._get.return_value = EMPTY_HTML.encode("utf-8")

        with patch.object(tdnet, "_bulk", mock_bulk):
            job = self._make_job(tdnet_date="20261207")
            result = tdnet.fetch_tdnet(job)

        self.assertIn("TDnet_結果", result)

    def test_fetch_network_error(self):
        """ネットワークエラーでも結果シートは返る。"""
        mock_bulk = MagicMock()
        mock_bulk._get.side_effect = RuntimeError("network error")

        with patch.object(tdnet, "_bulk", mock_bulk):
            job = self._make_job(tdnet_date="20261204")
            result = tdnet.fetch_tdnet(job)

        self.assertIn("TDnet_結果", result)

    def test_stop_flag_aborts(self):
        """stop_flag が立っていたら即座にリターン。"""
        mock_bulk = MagicMock()
        with patch.object(tdnet, "_bulk", mock_bulk):
            job = self._make_job()
            job.stop_flag.set()
            result = tdnet.fetch_tdnet(job)

        mock_bulk._get.assert_not_called()

    def test_summary_sheet(self):
        """概要シートが常に含まれる。"""
        mock_bulk = MagicMock()
        mock_bulk._get.return_value = SAMPLE_LIST_HTML.encode("utf-8")
        mock_bulk._save_raw = MagicMock()

        with patch.object(tdnet, "_bulk", mock_bulk):
            job = self._make_job(tdnet_date="20261204")
            result = tdnet.fetch_tdnet(job)

        self.assertIn("TDnet_概要", result)
        summary = result["TDnet_概要"]
        self.assertEqual(summary["全件数"].iloc[0], 3)
        self.assertEqual(summary["取得件数"].iloc[0], 3)


class TestRealListPage(unittest.TestCase):
    """実機2026/12/08の一覧ページ（全154件・1ページ100件）で解析を確かめる。

    このページでは <tr> に class が無く、行の色分けは
    <td class="oddnew-L kjTime"> のように td 側に付いていた。
    tr の class を見ていた旧実装はここで0行になる。
    """

    @classmethod
    def setUpClass(cls):
        import pathlib
        cls.html = (pathlib.Path(__file__).parent / "fixtures"
                    / "tdnet_list_001_20261208.html").read_text(encoding="utf-8")
        cls.parsed = tdnet._parse_list_page(cls.html)

    def test_rows_are_found_without_tr_class(self):
        self.assertEqual(len(self.parsed.rows), 100)

    def test_header_and_pager_rows_are_not_picked_up(self):
        """見出し(header-L/M/R)とページャー(pagerTd)は kj* を持たないので入らない。"""
        for row in self.parsed.rows:
            self.assertIn("kjTime", row)
            self.assertNotIn("時刻", row.get("kjTime", ""))

    def test_total_and_date(self):
        self.assertEqual(self.parsed.total_count, 154)       # 「1～100件 / 全154件」
        self.assertEqual(self.parsed.date_str, "20261208")

    def test_first_row(self):
        row = self.parsed.rows[0]
        self.assertEqual(row["kjTime"], "17:20")
        self.assertEqual(row["kjCode"], "28590")
        self.assertEqual(row["kjName"], "ＳＴＯＸＸヘッジ有")   # 全角空白の詰めは落とす
        self.assertEqual(row["kjTitle"], "ETFの収益分配のお知らせ")
        self.assertEqual(row["pdf_url"], "140120261208593433.pdf")
        self.assertEqual(row["kjPlace"], "東")
        self.assertEqual(row["kjHistroy"], "")               # 全角空白だけの列

    def test_multi_exchange_listing(self):
        """複数市場は「東名」「東札」「東福」のように連なる。"""
        places = {r["kjPlace"] for r in self.parsed.rows}
        self.assertIn("東名", places)
        self.assertTrue({"東", "福"} <= places)

    def test_xbrl_rows(self):
        """XBRLがある行だけ zip のリンクを持つ。決算短信は0812、業績修正は0912。"""
        xbrl = [r for r in self.parsed.rows if r.get("xbrl_url")]
        self.assertEqual(len(xbrl), 10)
        self.assertEqual(len(self.parsed.xbrl_links), 10)
        self.assertTrue(all(r["xbrl_url"].endswith(".zip") for r in xbrl))
        self.assertIn("081220261208593290.zip", self.parsed.xbrl_links)

    def test_every_row_has_a_pdf(self):
        self.assertEqual(len(self.parsed.pdf_links), 100)
        self.assertTrue(all(r.get("pdf_url") for r in self.parsed.rows))

    def test_code4_is_added_for_joining(self):
        for raw, want in (("28590", "2859"), ("486A0", "486A"), ("13054", "1305"),
                          ("587A4", "587A"), ("", ""), ("1301", "1301")):
            self.assertEqual(tdnet._code4(raw), want)

    def test_dataframe_has_both_codes(self):
        logs = []
        job = SimpleNamespace(
            mode="tdnet", state="running", rows=0, opts={"tdnet_date": "20261208"},
            done=0, stop_flag=threading.Event(),
            log=lambda level, msg: logs.append((level, msg)))
        mock_bulk = MagicMock()
        mock_bulk._get.return_value = self.html.encode("utf-8")
        with patch.object(tdnet, "_bulk", mock_bulk):
            out = tdnet.fetch_tdnet(job)
        df = out["TDnet_20261208"]
        self.assertEqual(list(df.columns)[:3], ["時刻", "証券コード", "コード"])
        self.assertEqual(df.iloc[0]["証券コード"], "2859")
        self.assertEqual(df.iloc[0]["コード"], "28590")

    def test_paging_follows_total_count(self):
        """全154件なので1ページ100件では足りず、2ページ目を取りに行く。"""
        logs = []
        job = SimpleNamespace(
            mode="tdnet", state="running", rows=0, opts={"tdnet_date": "20261208"},
            done=0, stop_flag=threading.Event(),
            log=lambda level, msg: logs.append((level, msg)))
        mock_bulk = MagicMock()
        mock_bulk._get.return_value = self.html.encode("utf-8")
        with patch.object(tdnet, "_bulk", mock_bulk):
            tdnet.fetch_tdnet(job)
        urls = [m for _l, m in logs if "I_list_" in m]
        self.assertEqual(len(urls), 2)
        self.assertIn("I_list_002_20261208.html", urls[1])

    def test_revision_flag_from_tr_class(self):
        """表題の訂正・削除は tr の class で示される（赤=削除・緑=更新）。"""
        html = self.html.replace('<tr>\n<td class="oddnew-L kjTime" noWrap>17:20</td>',
                                 '<tr class="hyodaiUpd">\n'
                                 '<td class="oddnew-L kjTime" noWrap>17:20</td>', 1)
        rows = tdnet._parse_list_page(html).rows
        self.assertEqual(rows[0].get("変更区分"), "更新")
        self.assertNotIn("変更区分", rows[1])


class TestEndpoint(unittest.TestCase):
    """接続先。www.tdnet.info を見ていて名前解決に失敗していた（実行ログの Errno 11001）。

    正しいホストは release 付き。DNSでも www.tdnet.info は引けず、
    www.release.tdnet.info は引ける。日本証券業協会と金融経済教育推進機構の
    案内、および一覧ページの列クラス（kjTime/kjCode/kjName/kjTitle/kjXbrl/
    kjPlace/kjHistroy）が release 付きの構造と一致する。
    """

    def test_host_has_release(self):
        self.assertEqual(tdnet.BASE, "https://www.release.tdnet.info/inbs/")

    def test_list_url_shape(self):
        self.assertEqual(tdnet.LIST_URL.format(page=1, date="20261208"),
                         "https://www.release.tdnet.info/inbs/I_list_001_20261208.html")
        self.assertEqual(tdnet.LIST_URL.format(page=12, date="20261208"),
                         "https://www.release.tdnet.info/inbs/I_list_012_20261208.html")

    def test_day_selector_of_the_real_page(self):
        """実機2026/12/08のトップページHTMLから掲載日を読む。"""
        import pathlib
        html = (pathlib.Path(__file__).parent / "fixtures"
                / "tdnet_main_00.html").read_text(encoding="utf-8")
        dates = tdnet.available_dates(html)
        self.assertEqual(len(dates), 31)              # 掲載は31日分
        self.assertEqual(dates[0], "20261208")        # 新しい順
        self.assertEqual(dates[-1], "20261108")
        self.assertIn("20261206", dates)              # 土日のページもある
        self.assertIn('src="I_list_001_20261208.html"', html)   # iframeは相対パス

    def test_available_dates_on_junk(self):
        self.assertEqual(tdnet.available_dates(""), [])
        self.assertEqual(tdnet.available_dates("<html></html>"), [])

    def test_out_of_window_date_is_explained(self):
        """31日より前の日付を指定したとき、掲載期間を過ぎたことを知らせる。"""
        import pathlib
        main_html = (pathlib.Path(__file__).parent / "fixtures"
                     / "tdnet_main_00.html").read_bytes()
        logs = []
        job = SimpleNamespace(
            mode="tdnet", state="running", rows=0, opts={"tdnet_date": "20260401"},
            done=0, stop_flag=threading.Event(),
            log=lambda level, msg: logs.append((level, msg)))
        mock_bulk = MagicMock()
        mock_bulk._get.side_effect = [
            urllib.error.HTTPError("u", 404, "Not Found", None, None),   # 一覧ページ
            main_html,                                                   # トップページ
        ]
        with patch.object(tdnet, "_bulk", mock_bulk):
            tdnet.fetch_tdnet(job)
        self.assertTrue(any(lv == "error" and "掲載期間を過ぎています" in m
                            and "20261108" in m and "20261208" in m for lv, m in logs), logs)

    def test_transient_failure_is_distinguished(self):
        """掲載日の一覧に入っているなら、日付の誤りではなく一時的な失敗と言う。"""
        import pathlib
        main_html = (pathlib.Path(__file__).parent / "fixtures"
                     / "tdnet_main_00.html").read_bytes()
        logs = []
        job = SimpleNamespace(
            mode="tdnet", state="running", rows=0, opts={"tdnet_date": "20261208"},
            done=0, stop_flag=threading.Event(),
            log=lambda level, msg: logs.append((level, msg)))
        mock_bulk = MagicMock()
        mock_bulk._get.side_effect = [
            urllib.error.HTTPError("u", 503, "Service Unavailable", None, None),
            main_html,
        ]
        with patch.object(tdnet, "_bulk", mock_bulk):
            tdnet.fetch_tdnet(job)
        self.assertTrue(any("一時的な失敗" in m for _lv, m in logs), logs)
        self.assertFalse(any("掲載期間を過ぎています" in m for _lv, m in logs))

    def test_dns_failure_does_not_fetch_top_page(self):
        """名前解決できないのにトップページを取りに行っても無駄。"""
        logs = []
        job = SimpleNamespace(
            mode="tdnet", state="running", rows=0, opts={"tdnet_date": "20261208"},
            done=0, stop_flag=threading.Event(),
            log=lambda level, msg: logs.append((level, msg)))
        mock_bulk = MagicMock()
        mock_bulk._get.side_effect = OSError("[Errno 11001] getaddrinfo failed")
        with patch.object(tdnet, "_bulk", mock_bulk):
            tdnet.fetch_tdnet(job)
        self.assertEqual(mock_bulk._get.call_count, 1)

    def test_dns_failure_is_explained(self):
        """名前解決の失敗を「休日で開示なし」と取り違えないこと。"""
        logs = []
        job = SimpleNamespace(
            mode="tdnet", state="running", rows=0, opts={"tdnet_date": "20261208"},
            done=0, stop_flag=threading.Event(),
            log=lambda level, msg: logs.append((level, msg)))
        mock_bulk = MagicMock()
        mock_bulk._get.side_effect = OSError("[Errno 11001] getaddrinfo failed")
        with patch.object(tdnet, "_bulk", mock_bulk):
            tdnet.fetch_tdnet(job)
        self.assertTrue(any(lv == "error" and "ホスト名を解決できません" in m
                            for lv, m in logs), logs)
        self.assertFalse(any("開示情報がありません" in m for _lv, m in logs))


class TestBulkRegistration(unittest.TestCase):
    """bulk.py と settings.py に tdnet が登録されているか確認。"""

    def test_bulk_dict_has_tdnet(self):
        from core.bulk import BULK
        self.assertIn("tdnet", BULK)
        self.assertTrue(callable(BULK["tdnet"]))

    def test_settings_modes_has_tdnet(self):
        from core.settings import MODES
        self.assertIn("tdnet", MODES)
        self.assertEqual(MODES["tdnet"]["engine"], "bulk")
        self.assertFalse(MODES["tdnet"]["tickers"])


if __name__ == "__main__":
    unittest.main()

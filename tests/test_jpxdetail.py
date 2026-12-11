"""JPX 上場会社詳細モジュールのユニットテスト。"""

import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

from core import jpxdetail

# 実機（www2.jpx.co.jp）から返ってきた検索条件入力フォーム。
# 検索がこの画面に戻されると全銘柄が0件になるため、本物を固定して検査する。
def _fixture(name):
    return (Path(__file__).parent / "fixtures" / name).read_text(encoding="utf-8")


# 実機（www2.jpx.co.jp）が返したHTML。推測ではなく本物を置いて固定する。
FIXTURE_FORM_HTML = _fixture("jpx_search_form.html")              # 詳細検索
FIXTURE_SIMPLE_FORM_HTML = _fixture("jpx_simple_search_form.html")  # 簡易検索
FIXTURE_RESULT_HTML = _fixture("jpx_result_list.html")            # 検索結果一覧
FIXTURE_DETAIL_HTML = _fixture("jpx_detail_1301.html")            # 上場会社詳細


# ── テスト用のダミー HTML ────────────────────────────────────────────────

SAMPLE_ENTRY_HTML = """
<html><body>
<form name="JJK010010" action="JJK010020Action.do" method="POST">
  <input type="hidden" name="topFlg" value="1">
  <input type="hidden" name="Ession" value="abc123">
  <input type="text" name="eqMgrCd" value="">
  <input type="submit" value="検索">
</form>
</body></html>
"""

SAMPLE_SEARCH_HTML = """
<html><body>
<form name="JJK010020" action="JJK010020Action.do" method="POST">
  <input type="hidden" name="topFlg" value="0">
  <input type="hidden" name="Transition" value="">
  <input type="hidden" name="Show" value="">
  <input type="hidden" name="eqMgrCd" value="72030">
  <input type="hidden" name="lstDspPg" value="1">
  <input type="hidden" name="dspGs" value="100">
</form>
<script>
function gotoBaseJh(code) { /* ... */ }
</script>
<table>
  <tr>
    <td>7203</td><td>トヨタ自動車</td><td>プライム</td>
    <td><a href="javascript:gotoBaseJh('72030')">詳細</a></td>
  </tr>
</table>
<script>gotoBaseJh('72030')</script>
</body></html>
"""

SAMPLE_SEARCH_EMPTY_HTML = """
<html><body>
<form name="JJK010020" action="JJK010020Action.do" method="POST">
  <input type="hidden" name="topFlg" value="0">
</form>
<p>該当する銘柄はありません。</p>
</body></html>
"""

SAMPLE_DETAIL_HTML = """
<html><body>
<div id="body_basicInformation">
  <h1 class="fontsizeL">上場会社詳細（基本情報）</h1>
  <h3 class="fontsizeM">トヨタ自動車株式会社</h3>
  <table>
    <tr><th>市場区分</th><td>プライム</td><th>33業種</th><td>輸送用機器</td></tr>
  </table>
  <table>
    <tr><th>上場日</th><td>1949/05/16</td><th>決算期</th><td>3月</td></tr>
  </table>
</div>

<table>
  <tr id="1101_001">
    <td>2026/12/01</td>
    <td><a href="/disc/72030/2026120100001.pdf">決算短信</a></td>
    <td><a href="/disc/72030/2026120100001_ixbrl.htm">iXBRL</a></td>
  </tr>
  <tr id="1101_002">
    <td>2026/11/15</td>
    <td>配当予想の修正</td>
    <td></td>
  </tr>
</table>

<table>
  <tr id="hotei_001">
    <td>2026/06/30</td>
    <td>有価証券報告書</td>
  </tr>
  <tr id="hotei_002">
    <td>2026/03/31</td>
    <td>四半期報告書</td>
  </tr>
</table>

<div>
  <a href="/disc/72030/governance.pdf">ガバナンス報告書</a>
  <a href="/disc/72030/annual_2026.pdf">年次報告書</a>
  <a href="https://example.com/other.pdf">外部リンク</a>
</div>
</body></html>
"""

SAMPLE_DETAIL_H3_HTML = """
<html><body>
<div id="body_basicInformation">
  <h3 class="fontsizeM">ソニーグループ株式会社</h3>
  <table>
    <tr><th>市場区分</th><td>プライム</td></tr>
  </table>
</div>
</body></html>
"""

SAMPLE_DETAIL_EMPTY_HTML = """
<html><body>
<div id="body_basicInformation">
</div>
</body></html>
"""


class TestDetailPageParser(unittest.TestCase):
    """_DetailPageParser のテスト。"""

    def test_parse_basic_info(self):
        """基本情報（h3.fontsizeM の会社名、同じ行に並ぶ th-td）を抽出する。

        h1 は「上場会社詳細（基本情報）」という画面名で、会社名ではない。
        """
        p = jpxdetail._DetailPageParser("7203")
        p.feed(SAMPLE_DETAIL_HTML)
        info = p.build_basic_info()
        self.assertEqual(info["証券コード"], "7203")
        self.assertEqual(info["銘柄名"], "トヨタ自動車株式会社")
        self.assertEqual(info["市場区分"], "プライム")
        self.assertEqual(info["33業種"], "輸送用機器")
        self.assertEqual(info["上場日"], "1949/05/16")
        self.assertEqual(info["決算期"], "3月")

    def test_parse_code5_to_code4(self):
        """5桁コードは4桁に正規化される。"""
        p = jpxdetail._DetailPageParser("72030")
        p.feed(SAMPLE_DETAIL_HTML)
        info = p.build_basic_info()
        self.assertEqual(info["証券コード"], "7203")

    def test_parse_disclosures(self):
        """適時開示行（tr id=1101_*）を正しく抽出する。"""
        p = jpxdetail._DetailPageParser("7203")
        p.feed(SAMPLE_DETAIL_HTML)
        self.assertEqual(len(p.disclosures), 2)
        d0 = p.disclosures[0]
        self.assertEqual(d0["証券コード"], "7203")
        self.assertEqual(d0["開示日"], "2026/12/01")
        self.assertEqual(d0["表題"], "決算短信")
        self.assertIn(".pdf", d0["PDF_URL"])
        d1 = p.disclosures[1]
        self.assertEqual(d1["開示日"], "2026/11/15")
        self.assertEqual(d1["表題"], "配当予想の修正")

    def test_parse_xbrl_url(self):
        """iXBRL リンクを正しく抽出する。"""
        p = jpxdetail._DetailPageParser("7203")
        p.feed(SAMPLE_DETAIL_HTML)
        self.assertIn("ixbrl", p.disclosures[0]["XBRL_URL"])

    def test_parse_statutory(self):
        """法定開示行（tr id=hotei_*）を正しく抽出する。"""
        p = jpxdetail._DetailPageParser("7203")
        p.feed(SAMPLE_DETAIL_HTML)
        self.assertEqual(len(p.statutory), 2)
        self.assertEqual(p.statutory[0]["提出日"], "2026/06/30")
        self.assertEqual(p.statutory[0]["提出書類"], "有価証券報告書")
        self.assertEqual(p.statutory[1]["提出日"], "2026/03/31")
        self.assertEqual(p.statutory[1]["提出書類"], "四半期報告書")

    def test_parse_disc_files(self):
        """開示ファイルリンク（/disc/ 含むhref）を正しく抽出する。"""
        p = jpxdetail._DetailPageParser("7203")
        p.feed(SAMPLE_DETAIL_HTML)
        # /disc/ を含むリンクのみ（external の other.pdf は含まない）
        urls = [f["URL"] for f in p.disc_files]
        self.assertTrue(any("governance.pdf" in u for u in urls))
        self.assertTrue(any("annual_2026.pdf" in u for u in urls))
        self.assertFalse(any("example.com" in u for u in urls))

    def test_disc_files_dedup(self):
        """同一URLは重複しない。"""
        p = jpxdetail._DetailPageParser("7203")
        p.feed(SAMPLE_DETAIL_HTML)
        urls = [f["URL"] for f in p.disc_files]
        self.assertEqual(len(urls), len(set(urls)))

    def test_parse_h3_fontsizeM(self):
        """h3.fontsizeM から会社名を取得する。"""
        p = jpxdetail._DetailPageParser("6758")
        p.feed(SAMPLE_DETAIL_H3_HTML)
        self.assertEqual(p.company_name, "ソニーグループ株式会社")
        info = p.build_basic_info()
        self.assertEqual(info["市場区分"], "プライム")

    def test_parse_empty_detail(self):
        """空の詳細ページで例外を出さない。"""
        p = jpxdetail._DetailPageParser("9999")
        p.feed(SAMPLE_DETAIL_EMPTY_HTML)
        info = p.build_basic_info()
        self.assertEqual(info["証券コード"], "9999")
        self.assertEqual(info["銘柄名"], "")
        self.assertEqual(len(p.disclosures), 0)
        self.assertEqual(len(p.statutory), 0)
        self.assertEqual(len(p.disc_files), 0)


class TestSearchResultParser(unittest.TestCase):
    """_SearchResultParser のテスト。"""

    def test_find_codes(self):
        """gotoBaseJh('72030') からコードを抽出する。"""
        p = jpxdetail._SearchResultParser()
        p.feed(SAMPLE_SEARCH_HTML)
        self.assertIn("72030", p.found_codes)

    def test_codes_in_link_attributes(self):
        """実際のJPXは <script> ではなくリンク属性に gotoBaseJh を置く。

        属性を見ていないと1件も拾えず、全銘柄が「検索結果なし」になる。"""
        html = (
            "<table>"
            "<tr><td>7203</td><td>トヨタ</td>"
            "<td><a href=\"javascript:gotoBaseJh('72030')\">詳細</a></td></tr>"
            "<tr><td>1301</td><td>極洋</td>"
            "<td><a onclick=\"gotoBaseJh('13010')\">詳細</a></td></tr>"
            "</table>"
        )
        p = jpxdetail._SearchResultParser()
        p.feed(html)
        self.assertEqual(p.found_codes, ["72030", "13010"])

    def test_no_duplicate_codes(self):
        """同じコードが属性とscriptの両方にあっても1回だけ。"""
        html = ("<a href=\"javascript:gotoBaseJh('72030')\">詳細</a>"
                "<script>gotoBaseJh('72030')</script>")
        p = jpxdetail._SearchResultParser()
        p.feed(html)
        self.assertEqual(p.found_codes, ["72030"])

    def test_empty_search(self):
        """該当なしの検索結果ではコードが空。"""
        p = jpxdetail._SearchResultParser()
        p.feed(SAMPLE_SEARCH_EMPTY_HTML)
        self.assertEqual(p.found_codes, [])


class TestCanonCode(unittest.TestCase):
    """コード正規化のテスト。"""

    def test_5digit_to_4digit(self):
        self.assertEqual(jpxdetail._canon_code("72030"), "7203")
        self.assertEqual(jpxdetail._canon_code("13010"), "1301")

    def test_4digit_unchanged(self):
        self.assertEqual(jpxdetail._canon_code("7203"), "7203")
        self.assertEqual(jpxdetail._canon_code("130A"), "130A")

    def test_alpha_5digit(self):
        """英字混じり5桁(130A0)は対象外（数字末尾のみ正規化）。"""
        # 130A0 は最後が0（数字）だが先頭4桁に英字あり → パターンマッチ
        self.assertEqual(jpxdetail._canon_code("130A0"), "130A")

    def test_yahoo_suffix_is_dropped(self):
        """utils.normalize_ticker が付ける .T を落とす。

        これを残すとJPXの検索に一致せず、全銘柄が「検索結果なし
        （上場廃止等の可能性）」になり、1件も取れない。"""
        self.assertEqual(jpxdetail._canon_code("1301.T"), "1301")
        self.assertEqual(jpxdetail._canon_code("7203.T"), "7203")
        self.assertEqual(jpxdetail._canon_code("130A.T"), "130A")
        self.assertEqual(jpxdetail._canon_code("1301.JP"), "1301")
        self.assertEqual(jpxdetail._canon_code("  7203.t  "), "7203")

    def test_normalized_tickers_reach_jpx_as_4digit(self):
        """画面入力からの一気通貫。normalize_list を通した値がそのまま使えること。"""
        from core.utils import normalize_list
        codes = [jpxdetail._canon_code(t) for t in normalize_list("1301,1305,7203,130A")]
        self.assertEqual(codes, ["1301", "1305", "7203", "130A"])


class TestClean(unittest.TestCase):
    """空白正規化のテスト。"""

    def test_normalize_whitespace(self):
        self.assertEqual(jpxdetail._clean("  トヨタ 自動車  "), "トヨタ 自動車")

    def test_none_returns_empty(self):
        self.assertEqual(jpxdetail._clean(None), "")

    def test_empty_returns_empty(self):
        self.assertEqual(jpxdetail._clean(""), "")


class TestFetchJpxdetail(unittest.TestCase):
    """fetch_jpxdetail のテスト（ネットワークをモックで置換）。"""

    def _make_job(self, tickers, opts=None):
        return SimpleNamespace(
            tickers=tickers,
            opts=opts or {},
            stop_flag=threading.Event(),
            total=0, done=0, rows=0, current="",
            log=MagicMock(),
        )

    @patch.object(jpxdetail, "_b")
    @patch.object(jpxdetail, "todays_targets", return_value=[])
    def test_no_tickers_returns_none_today(self, mock_targets, mock_b):
        """証券コードなしで、その日の対象も0件なら「該当なし」。

        以前は「エラー」を返していたが、対象が無い日は異常ではない。
        失敗に数えると本当の失敗が埋もれるので、該当なしとして記録する。
        """
        job = self._make_job([])
        result = jpxdetail.fetch_jpxdetail(job)
        self.assertIn("該当なし", result)
        self.assertNotIn("エラー", result)

    @patch.object(jpxdetail, "_fetch_detail_for_ticker", return_value=None)
    @patch.object(jpxdetail, "todays_targets", return_value=["7203", "6758"])
    def test_no_tickers_uses_todays_targets(self, mock_targets, mock_fetch):
        """証券コードなしなら、その日のTDnetと制限値幅から対象を決める。"""
        job = self._make_job([])
        jpxdetail.fetch_jpxdetail(job)
        mock_targets.assert_called_once()
        self.assertEqual(mock_fetch.call_count, 2)

    @patch.object(jpxdetail, "_fetch_detail_for_ticker", return_value=None)
    def test_duplicate_tickers_fetched_once(self, mock_fetch):
        """1301 と 1301.T は同じ銘柄。二度取らない（理念4）。"""
        job = self._make_job(["1301", "1301.T", "13010", "7203", "1301"])
        jpxdetail.fetch_jpxdetail(job)
        got = [call.args[1] for call in mock_fetch.call_args_list]
        self.assertEqual(got, ["1301", "7203"])

    @patch.object(jpxdetail, "_b")
    def test_successful_fetch(self, mock_b):
        """正常な3段階遷移で1銘柄分の結果を返す。"""
        bulk = MagicMock()
        mock_b.return_value = bulk

        # _jlist_open: entry → search → detail の順に返す
        bulk._jlist_open.side_effect = [
            SAMPLE_ENTRY_HTML.encode("utf-8"),
            SAMPLE_SEARCH_HTML.encode("utf-8"),
            SAMPLE_DETAIL_HTML.encode("utf-8"),
        ]

        # _jlist_form_fields: 本物のパーサーを使う
        from core.bulk import _jlist_form_fields
        bulk._jlist_form_fields.side_effect = _jlist_form_fields

        # _save_raw: 何もしない
        bulk._save_raw = MagicMock()

        job = self._make_job(["7203"])
        result = jpxdetail.fetch_jpxdetail(job)

        # 基本情報シートが存在すること
        basic_key = [k for k in result if "基本情報" in k]
        self.assertTrue(basic_key, f"基本情報シートがない: {list(result.keys())}")
        df = result[basic_key[0]]
        self.assertEqual(len(df), 1)
        self.assertEqual(df.iloc[0]["証券コード"], "7203")

    @patch.object(jpxdetail, "_b")
    def test_search_no_result(self, mock_b):
        """検索結果なしの銘柄はスキップされ、warn ログが出る。"""
        bulk = MagicMock()
        mock_b.return_value = bulk

        bulk._jlist_open.side_effect = [
            SAMPLE_ENTRY_HTML.encode("utf-8"),
            SAMPLE_SEARCH_EMPTY_HTML.encode("utf-8"),
        ]
        from core.bulk import _jlist_form_fields
        bulk._jlist_form_fields.side_effect = _jlist_form_fields
        bulk._save_raw = MagicMock()

        job = self._make_job(["9999"])
        result = jpxdetail.fetch_jpxdetail(job)
        # 取得なしの結果
        self.assertTrue(any("JPX詳細" in k for k in result))
        # warn ログが出ていること
        warn_calls = [c for c in job.log.call_args_list if c[0][0] == "warn"]
        self.assertTrue(warn_calls)

    @patch.object(jpxdetail, "_b")
    def test_stop_flag_respected(self, mock_b):
        """stop_flag が立っていればすぐに停止する。"""
        bulk = MagicMock()
        mock_b.return_value = bulk

        job = self._make_job(["7203", "6758"])
        job.stop_flag.set()

        result = jpxdetail.fetch_jpxdetail(job)
        # _jlist_open が呼ばれない（即停止）
        bulk._jlist_open.assert_not_called()

    @patch.object(jpxdetail, "_b")
    def test_429_stops_immediately(self, mock_b):
        """429/403 RuntimeError で即停止する。"""
        bulk = MagicMock()
        mock_b.return_value = bulk

        bulk._jlist_open.side_effect = RuntimeError("アクセス制限(429)")
        from core.bulk import _jlist_form_fields
        bulk._jlist_form_fields.side_effect = _jlist_form_fields

        job = self._make_job(["7203", "6758"])
        result = jpxdetail.fetch_jpxdetail(job)
        # エラーログが出ること
        error_calls = [c for c in job.log.call_args_list if c[0][0] == "error"]
        self.assertTrue(error_calls)

    @patch.object(jpxdetail, "_b")
    def test_max_tickers_limit(self, mock_b):
        """jpxdetail_max で取得銘柄数を制限できる。"""
        bulk = MagicMock()
        mock_b.return_value = bulk

        bulk._jlist_open.side_effect = [
            SAMPLE_ENTRY_HTML.encode("utf-8"),
            SAMPLE_SEARCH_HTML.encode("utf-8"),
            SAMPLE_DETAIL_HTML.encode("utf-8"),
        ]
        from core.bulk import _jlist_form_fields
        bulk._jlist_form_fields.side_effect = _jlist_form_fields
        bulk._save_raw = MagicMock()

        job = self._make_job(["7203", "6758", "9984"], opts={"jpxdetail_max": 1})
        result = jpxdetail.fetch_jpxdetail(job)
        self.assertEqual(job.total, 1)


class TestRegistration(unittest.TestCase):
    """bulk.py / settings.py へのモード登録テスト。"""

    def test_bulk_dict_has_jpxdetail(self):
        from core.bulk import BULK
        self.assertIn("jpxdetail", BULK)

    def test_settings_modes_has_jpxdetail(self):
        from core.settings import MODES
        self.assertIn("jpxdetail", MODES)
        mode = MODES["jpxdetail"]
        self.assertTrue(mode["tickers"])
        self.assertEqual(mode["engine"], "bulk")
        self.assertEqual(mode["gate"], "jpxdetail_enabled")

    def test_default_settings_has_gate(self):
        """既定オン（初回起動から画面に出す）。settings.json に false を保存して
        あればそれが優先されるので、明示的に切った人の設定は変わらない。"""
        from core.settings import DEFAULT_SETTINGS
        self.assertIn("jpxdetail_enabled", DEFAULT_SETTINGS)
        self.assertTrue(DEFAULT_SETTINGS["jpxdetail_enabled"])
        self.assertTrue(DEFAULT_SETTINGS["jpxquote_enabled"])


if __name__ == "__main__":
    unittest.main()


class TestSaveRawSignature(unittest.TestCase):
    """原本保存の呼び出しが実際に通ること。

    _save_raw が source_url を受け取れないまま呼び出されていたため、
    詳細ページを取れても保存時に TypeError になり「取得失敗」で落ちていた。
    署名のずれはテストでしか気づけないので固定する。"""

    def test_save_raw_accepts_source_url(self):
        import inspect

        from core import bulk
        params = inspect.signature(bulk._save_raw).parameters
        self.assertIn("source_url", params,
                      "_save_raw は source_url を受け取れる必要がある（来歴 P1-01）")

    def test_every_call_site_matches_signature(self):
        """core/ の全 _save_raw 呼び出しが、実際の署名で束縛できること。"""
        import ast
        import inspect
        import pathlib

        from core import bulk
        sig = inspect.signature(bulk._save_raw)
        bad = []
        for path in pathlib.Path("core").glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                if name != "_save_raw":
                    continue
                try:                      # 値は見ず、引数の形だけ検査する
                    sig.bind(*["x"] * len(node.args),
                             **{kw.arg: "x" for kw in node.keywords if kw.arg})
                except TypeError as exc:
                    bad.append(f"{path.name}:{node.lineno} {exc}")
        self.assertEqual(bad, [], "署名に合わない _save_raw 呼び出しがある")


class TestRealDetailPage(unittest.TestCase):
    """実機が返した上場会社詳細ページ（極洋）で解析結果を固定する。

    合成HTMLだけだと、こちらの想像どおりに作った資料を自分で解析して
    通っただけになる。実機のページを置いて行数と値を固定する。
    """

    @classmethod
    def setUpClass(cls):
        cls.p = jpxdetail._DetailPageParser("1301")
        cls.p.feed(FIXTURE_DETAIL_HTML)
        cls.info = cls.p.build_basic_info()

    def test_company_name_is_not_the_page_title(self):
        """会社名は h3.fontsizeM。h1 は「上場会社詳細（基本情報）」という画面名。"""
        self.assertEqual(self.p.company_name, "極洋")

    def test_basic_info_from_header_row_and_value_row(self):
        """実機は th だけの行の次に td だけの行が来る。これを対にできること。"""
        self.assertEqual(self.info["証券コード"], "1301")
        self.assertEqual(self.info["コード"], "13010")
        self.assertEqual(self.info["ISINコード"], "JP3257200000")
        self.assertEqual(self.info["市場区分"], "プライム")
        self.assertEqual(self.info["業種"], "水産・農林業")
        self.assertEqual(self.info["代表者氏名"], "井上 誠")
        self.assertEqual(self.info["上場年月日"], "1949/05/16")
        self.assertEqual(self.info["発行済株式数 （10月末時点）"], "12,078,283")
        self.assertGreaterEqual(len(self.info), 25)

    def test_other_sections_do_not_leak_into_basic_info(self):
        """基本情報の節を抜けたことを見ていないと、他の節の表まで混ざる。"""
        for key in self.info:
            self.assertNotIn("開示", key, f"{key} は基本情報の項目ではない")

    def test_row_counts(self):
        """各表の行数を固定する。

        適時開示は「決算情報」65行と「決定事実 / 発生事実」72行で計137行。
        1101 の65行だけ見ていた頃は、残り164行を黙って捨てていた。
        """
        self.assertEqual(len(self.p.disclosures), 137)
        self.assertEqual(len(self.p.filings), 27)
        self.assertEqual(len(self.p.statutory), 75)
        self.assertEqual(len(self.p.governance), 6)
        self.assertEqual(len(self.p.disc_files), 235)

    def test_disclosure_categories(self):
        """分類ごとの件数。表が分類別に分かれているので全部拾う。"""
        from collections import Counter
        self.assertEqual(Counter(d["分類"] for d in self.p.disclosures),
                         {"決算情報": 65, "決定事実 / 発生事実": 72})
        self.assertEqual(Counter(d["分類"] for d in self.p.filings),
                         {"株主総会招集通知 / 株主総会資料": 16,
                          "ESGに関する報告書": 5,
                          "独立役員届出書": 4,
                          "定款": 2})

    def test_unknown_category_is_not_dropped(self):
        """知らない接頭辞が増えても捨てない。"""
        self.assertEqual(jpxdetail._disc_category("1199"), ("適時開示", "分類1199"))

    def test_statutory_keeps_edinet_doc_id(self):
        """法定開示は直接リンクが無く、EDINETの書類管理番号で開く。"""
        self.assertEqual(self.p.statutory[0]["書類管理番号"], "S100ZE0Y")
        self.assertTrue(all(r["書類管理番号"] for r in self.p.statutory))

    def test_xbrl_zip_from_onclick(self):
        """XBRLのzipは href ではなく doDownload() の中にある。"""
        row = next(d for d in self.p.disclosures if d["XBRL_ZIP_URL"])
        self.assertTrue(row["XBRL_ZIP_URL"].endswith(".zip"))
        self.assertIn("/disc/13010/", row["XBRL_ZIP_URL"])

    def test_governance_row(self):
        """ガバナンス情報の表（組織形態・筆頭株主・役員構成）を拾う。"""
        g = self.p.governance[0]
        self.assertEqual(g["組織形態"], "監査役")
        self.assertEqual(g["親会社"], "無")
        self.assertEqual(g["筆頭株主比率"], "11.86")
        self.assertEqual(g["取締役（独立社外）"], "14 (5)")
        self.assertTrue(g["報告書PDF_URL"].endswith(".pdf"))

    def test_disclosure_pdf_and_xbrl(self):
        """1行の中で PDF と iXBRL を取り分けられること。"""
        d = self.p.disclosures[1]
        self.assertEqual(d["開示日"], "2026/11/06")
        self.assertTrue(d["PDF_URL"].endswith(".pdf"))
        self.assertIn("ixbrl", d["XBRL_URL"])


class TestSearchFlow(unittest.TestCase):
    """検索から詳細までのリクエスト手順を、実機の画面構成で固定する。

    実機の画面は次の3段。全銘柄0件になった原因はここの取り違えだった。
      JJK010010Action.do … 検索条件入力「簡易検索」
      JJK010020Action.do … 検索条件入力「詳細検索」
      JJK010030Action.do … 検索結果一覧。ページ送りと「基本情報」ボタンの宛先
    詳細ページ自体は JJK010040Form を持つが、取得は JJK010030 への POST。
    """

    FORM = FIXTURE_SIMPLE_FORM_HTML.encode()
    RESULT = FIXTURE_RESULT_HTML.encode()
    DETAIL = FIXTURE_DETAIL_HTML.encode()

    def _run(self, code4="1301", search=None, detail=None):
        from core import bulk
        calls = []

        def fake_open(opener, url, data=None, timeout=25):
            calls.append((url, (data or b"").decode()))
            if "JJK010030" in url:
                return detail or self.DETAIL
            return (search or self.RESULT) if data else self.FORM

        with patch.object(bulk, "_jlist_open", fake_open), \
             patch.object(bulk, "_save_raw", lambda *a, **k: ""):
            try:
                jpxdetail._fetch_detail_for_ticker(None, code4, 0)
            except jpxdetail.SearchFormReturned:
                pass
        return calls

    def test_three_steps_in_order(self):
        calls = self._run()
        self.assertEqual(len(calls), 3)
        self.assertTrue(calls[0][0].endswith("JJK010010Action.do?Show=Show"))
        self.assertTrue(calls[1][0].endswith("JJK010010Action.do"))
        self.assertTrue(calls[2][0].endswith("JJK010030Action.do"))

    def test_search_uses_4digit_code(self):
        """検索は4桁（eqMgrCd）。ListShow が無いと検索が実行されない。"""
        body = self._run("1301")[1][1]
        self.assertIn("ListShow=ListShow", body)
        self.assertIn("eqMgrCd=1301", body)
        self.assertIn("dspSsuPd=10", body)

    def test_search_carries_form_hidden_fields(self):
        """実機のhidden(*MapOut等)を引き継ぐ。欠けると検索フォームへ戻される。"""
        body = self._run("1301")[1][1]
        self.assertIn("dspSsuPdMapOut=", body)
        self.assertIn("szkbuChkbxMapOut=", body)

    def test_search_does_not_send_unchecked_or_disabled(self):
        """未チェックのcheckboxやdisabledのhiddenは送らない。

        「上場廃止会社はこちら(jjHisiKbnChkbx)」や市場区分を送ると
        現役銘柄が1件もヒットしなくなる。Show/Switch も検索を壊す。
        """
        body = self._run("1301")[1][1]
        for key in ("jjHisiKbnChkbx=", "szkbuChkbx=011",
                    "Show=Show", "Switch=Switch", "searchButton="):
            self.assertNotIn(key, body)

    def test_detail_uses_5digit_code_and_flag(self):
        """詳細は一覧の5桁(mgrCd)と上場廃止フラグ(jjHisiFlg)。4桁では開かない。"""
        body = self._run("1301")[2][1]
        self.assertIn("BaseJh=BaseJh", body)
        self.assertIn("mgrCd=13010", body)
        self.assertIn("jjHisiFlg=1", body)

    def test_detail_keeps_result_page_fields(self):
        """詳細POSTは一覧ページのhiddenを引き継ぐ（総件数・遷移元画面IDなど）。"""
        body = self._run("1301")[2][1]
        self.assertIn("souKnsu=4449", body)
        self.assertIn("sniMtGmnId=JJK010010", body)

    def test_detail_picks_the_requested_code(self):
        """一覧に複数行あっても、頼んだ銘柄の行を選ぶ。"""
        self.assertIn("mgrCd=130A0", self._run("130A")[2][1])

    def test_search_form_returned_is_not_a_miss(self):
        """検索フォームが返ってきたら「該当なし」ではなく例外にする。"""
        from core import bulk
        saved = []
        with patch.object(bulk, "_jlist_open", lambda *a, **k: self.FORM), \
             patch.object(bulk, "_save_raw",
                          lambda source, *a, **k: saved.append(source) or ""):
            with self.assertRaises(jpxdetail.SearchFormReturned):
                jpxdetail._fetch_detail_for_ticker(None, "1301", 0)
        self.assertIn("JPX詳細_検索フォーム戻り", saved)

    def test_real_miss_returns_none(self):
        """結果ページで0件なら該当なし（上場廃止等）として None を返す。"""
        from core import bulk
        empty = "<html><body><p>該当する銘柄がありませんでした。</p></body></html>".encode()
        with patch.object(bulk, "_jlist_open",
                          lambda opener, url, data=None, timeout=25:
                          empty if data else self.FORM), \
             patch.object(bulk, "_save_raw", lambda *a, **k: ""):
            self.assertIsNone(jpxdetail._fetch_detail_for_ticker(None, "1301", 0))

    def test_detail_not_returned_is_reported(self):
        """詳細を頼んだのに一覧が返ってきたら、成功扱いにせず残して知らせる。"""
        from core import bulk
        saved = []
        with patch.object(bulk, "_jlist_open",
                          lambda opener, url, data=None, timeout=25:
                          self.RESULT if data else self.FORM), \
             patch.object(bulk, "_save_raw",
                          lambda source, *a, **k: saved.append(source) or ""):
            with self.assertRaises(jpxdetail.SearchFormReturned):
                jpxdetail._fetch_detail_for_ticker(None, "1301", 0)
        self.assertIn("JPX詳細_詳細取得できず", saved)

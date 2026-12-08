"""JPX上場銘柄一覧（jlist）の検索。

条件を1つも入れずに送ると、東証は検索を実行せず検索条件入力画面を返す。
実機2026/12/08の生HTMLに理由がそのまま書かれていた。

  <span id="cgTabError" ...>検索条件の入力が最低でも1つ必要です。</span>

「条件なし＝全件」ではない。市場区分を全部チェックすれば、条件1つ以上を
満たしつつ全銘柄になる。
"""

import pathlib
import unittest
import urllib.parse

from core import bulk

_FIX = pathlib.Path(__file__).parent / "fixtures"


def _read(name):
    return (_FIX / name).read_text(encoding="utf-8")


class TestErrorMessage(unittest.TestCase):

    def test_reads_the_exchange_message(self):
        html = _read("jpx_jlist_no_criteria_error.html")
        self.assertEqual(bulk._jlist_error_message(html),
                         "検索条件の入力が最低でも1つ必要です。")

    def test_no_message_on_a_clean_form(self):
        self.assertEqual(bulk._jlist_error_message(_read("jpx_simple_search_form.html")), "")

    def test_no_message_on_junk(self):
        self.assertEqual(bulk._jlist_error_message(""), "")
        self.assertEqual(bulk._jlist_error_message("<html></html>"), "")

    def test_tags_inside_the_message_are_stripped(self):
        html = '<span id="cgTabError" style="x"><b>だめ</b>です。</span>'
        self.assertEqual(bulk._jlist_error_message(html), "だめです。")


class TestMarketValues(unittest.TestCase):

    def test_twelve_markets_from_the_real_form(self):
        want = ["011", "012", "013", "008", "111", "112", "113",
                "ETF", "ETN", "RET", "IFD", "999"]
        self.assertEqual(bulk._jlist_market_values(_read("jpx_simple_search_form.html")), want)
        self.assertEqual(bulk._jlist_market_values(_read("jpx_jlist_no_criteria_error.html")),
                         want)

    def test_values_are_read_not_hardcoded(self):
        """区分が増えたら拾えること。決め打ちだと取りこぼす。"""
        html = ('<form name="JJK010010Form">'
                '<input type="checkbox" name="szkbuChkbx" value="011">'
                '<input type="checkbox" name="szkbuChkbx" value="NEW">'
                '</form>')
        self.assertEqual(bulk._jlist_market_values(html), ["011", "NEW"])

    def test_separators_in_mapout_are_not_picked_up(self):
        """szkbuChkbxMapOut には bj1/be1 など「－」の区切りが入るが、
        チェックボックスとしては存在しないので送らない。"""
        got = bulk._jlist_market_values(_read("jpx_simple_search_form.html"))
        for sep in ("bj1", "be1", "bj2", "be2"):
            self.assertNotIn(sep, got)

    def test_other_checkboxes_are_separate(self):
        html = _read("jpx_simple_search_form.html")
        p = bulk._FormFieldsParser()
        p.feed(html)
        self.assertEqual(p.choices.get("jjHisiKbnChkbx"), ["on"])   # 上場廃止は別物


class TestPayload(unittest.TestCase):
    """実際に送るボディ。"""

    def setUp(self):
        html = _read("jpx_simple_search_form.html")
        self.body = bulk._jlist_form_fields(html, strict=True)
        self.body["ListShow"] = "ListShow"
        self.body["dspSsuPd"] = "100"
        self.body["szkbuChkbx"] = bulk._jlist_market_values(html)
        self.encoded = urllib.parse.urlencode(self.body, doseq=True)

    def test_markets_are_sent_one_by_one(self):
        """doseq=True でないと「['011', '012'…]」という1個の文字列になる。"""
        pairs = urllib.parse.parse_qsl(self.encoded, keep_blank_values=True)
        markets = [v for k, v in pairs if k == "szkbuChkbx"]
        self.assertEqual(len(markets), 12)
        self.assertIn("011", markets)
        self.assertIn("ETF", markets)
        self.assertNotIn("[", self.encoded)

    def test_delisted_checkbox_is_not_sent(self):
        """上場廃止会社のみになってしまうので送らない。"""
        self.assertNotIn("jjHisiKbnChkbx", self.body)

    def test_listshow_not_show(self):
        """Show は「検索条件入力画面を表示」。検索は実行されない。"""
        self.assertEqual(self.body.get("ListShow"), "ListShow")
        self.assertNotIn("Show", self.body)
        self.assertNotIn("Switch", self.body)
        self.assertNotIn("searchButton", self.body)

    def test_criteria_fields_stay_empty(self):
        """銘柄名とコードは空のまま。市場区分だけで全銘柄を出す。"""
        self.assertEqual(self.body.get("mgrMiTxtBx"), "")
        self.assertEqual(self.body.get("eqMgrCd"), "")

    def test_mapout_fields_are_sent(self):
        for key in ("dspSsuPdMapOut", "szkbuChkbxMapOut", "sniMtGmnId"):
            self.assertIn(key, self.body)


if __name__ == "__main__":
    unittest.main()

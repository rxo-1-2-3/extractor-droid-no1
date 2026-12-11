# -*- coding: utf-8 -*-
"""サイトのクロール結果（2026-12-11）で見つけた配布を取り込む。

利用者が名証・福証・日証協・Japannextをクロールしたファイル（3,825本の
データファイル）を既存の取得先と突き合わせて、取っていなかったものを足した。

突き合わせで分かったこと
  ・日証協の貸借週間 j/s/z は3つとも既に取っていた（z だけ漏れていると
    思ったが誤り。KINDS に入っている）
  ・FSA日報（jnx_daily_report_EQUITIES）も既に取っていた
  ・日証協の psj（ＰＳＪ予測統計値）は**債券・証券化商品**の統計なので入れない
    （taishaku を株の統計と取り違えた前例があるので、中身を見て判断した）
"""
import sys

import pytest

sys.path.insert(0, ".")
from core import bulk          # noqa: E402


class TestFilesOnPageQuotes:
    """引用符はダブルだけではない。"""

    def test_シングルクォートのhref(self):
        """Japannextの権利処理お知らせは href='...' で書かれている。
        ダブルだけ見ていたら18本とも見つからなかった。"""
        html = "<a href='https://x.jp/a.pdf'>x</a>"
        assert bulk._files_on_page(html, "https://x.jp/") == ["https://x.jp/a.pdf"]

    def test_ダブルクォートも拾う(self):
        html = '<a href="/b.pdf">x</a>'
        assert bulk._files_on_page(html, "https://x.jp/") == ["https://x.jp/b.pdf"]

    def test_optionのシングルクォート(self):
        html = "<option value='/c.xlsx'>x</option>"
        assert bulk._files_on_page(html, "https://x.jp/") == ["https://x.jp/c.xlsx"]

    def test_引用符の食い違いは拾わない(self):
        """href="a.pdf' のような壊れた書き方で変なURLを作らない。"""
        assert bulk._files_on_page("""<a href="/a.pdf'>x</a>""", "https://x.jp/") == []


class TestJptsNotices:
    """Japannext 権利処理お知らせ（株式分割の権利落）。"""

    ROW = ("<tr class='data_row font_size_up2 top_align'><td>2026-12-01</td>"
           "<td><a class='dark_link_aux' href='https://www.japannext.co.jp/"
           "pub_data/notifications/2026/Margin_Notice_20261201_01.pdf' "
           "target='_blank'>株式分割に伴うPTS制度信用取引の取扱い（権利処理）"
           "について（基準日2026年12月13日）</td></tr>")

    def test_日付と表題とURLを取る(self):
        got = bulk._jpts_notices(self.ROW)
        assert len(got) == 1
        assert got[0]["日付"] == "2026-12-01"
        assert got[0]["URL"].endswith("Margin_Notice_20261201_01.pdf")
        assert "権利処理" in got[0]["表題"]

    def test_複数行(self):
        assert len(bulk._jpts_notices(self.ROW * 3)) == 3

    def test_表が無ければ空(self):
        assert bulk._jpts_notices("<html>何もない</html>") == []
        assert bulk._jpts_notices("") == []

    def test_見出し行は拾わない(self):
        head = "<tr class='headers uppercase'><th>Date</th><th>Title</th></tr>"
        assert bulk._jpts_notices(head) == []

    def test_項目として選べる(self):
        assert bulk.JPTS_NOTICE_SHEET in bulk.MODE_ITEMS["jpts"]

    def test_残す原本の本数(self):
        """全部落とすと毎回18本叩くことになる。"""
        assert 1 <= bulk.JPTS_NOTICE_KEEP <= 10

    def test_取れなければ記録してシートは残す(self, monkeypatch):
        import threading
        import types
        from core import manifest as M
        j = types.SimpleNamespace(mode="jpts", label="x", job_id="t", state="", note="",
                                  opts={}, items=[], logs=[], current="", done=0,
                                  total=0, rows=0, stop_flag=threading.Event())
        j.log = lambda lv, m: j.logs.append((lv, m))
        M.begin(j)
        monkeypatch.setattr(bulk, "fetch_public_url",
                            lambda *a, **k: (_ for _ in ()).throw(RuntimeError("HTTP 403")))
        p = {}
        bulk.fetch_jpts_notices(j, p)
        assert bulk.JPTS_NOTICE_SHEET in p, "取れなくてもシートは残す"
        assert M.active()["results"][-1]["outcome"] == "失敗"
        M._local.current = None

    def test_掲載0件は該当なし(self, monkeypatch):
        import threading
        import types
        from core import manifest as M
        j = types.SimpleNamespace(mode="jpts", label="x", job_id="t", state="", note="",
                                  opts={}, items=[], logs=[], current="", done=0,
                                  total=0, rows=0, stop_flag=threading.Event())
        j.log = lambda lv, m: None
        M.begin(j)
        monkeypatch.setattr(bulk, "fetch_public_url", lambda *a, **k: b"<html></html>")
        p = {}
        bulk.fetch_jpts_notices(j, p)
        assert M.active()["results"][-1]["outcome"] == "該当なし"
        M._local.current = None


class TestRegionalAdditions:
    @pytest.mark.parametrize("sheet,frag", [
        ("福証_月次取引状況", "cnt_inf/{ym}torihiki.pdf"),
        ("名証_ETF受益者調査", "statistics/table/files/ETF{ym}.xlsx"),
        ("名証_REIT投資主調査", "statistics/table/files/REIT{ym}.xlsx"),
    ])
    def test_月次に入っている(self, sheet, frag):
        rows = list(bulk.REGIONAL_FSE_MONTHLY) + list(bulk.REGIONAL_NSE_MONTHLY)
        got = [r for r in rows if r[0] == sheet]
        assert got, f"{sheet} が無い"
        assert frag in got[0][2], got[0][2]

    def test_項目として選べる(self):
        items = bulk.MODE_ITEMS.get("regional", [])
        for s in ("福証_月次取引状況", "名証_ETF受益者調査", "名証_REIT投資主調査"):
            assert s in items or not items, f"{s} が項目に無い"


class TestNotAdded:
    """入れないと決めたものを、あとから間違って足さないための覚え書き。"""

    def test_psjは入れない(self):
        """ＰＳＪ予測統計値は債券・証券化商品の統計。株とは関係ない。"""
        src = open("core/bulk.py", encoding="utf-8").read()
        assert "toukei/psj" not in src

    def test_貸借週間は3種とも既にある(self):
        from core.kabutaiw import KINDS
        assert set(KINDS) == {"j", "s", "z"}

    def test_FSA日報は既にある(self):
        src = open("core/bulk.py", encoding="utf-8").read()
        assert "jnx_daily_report_EQUITIES" in src


class TestCrawlDiff:
    """クロール結果と取得先を突き合わせる道具。"""

    def _tool(self):
        import tools.crawl_diff as C
        return C

    def test_CSVからURLを拾う(self, tmp_path):
        C = self._tool()
        p = tmp_path / "c.csv"
        p.write_text("URL,HTTPコード\nhttps://x.jp/a.xlsx,200\n"
                     "https://x.jp/b.html,200\n", encoding="utf-8-sig")
        got = C.read_urls([str(p)])
        assert got == {"x.jp": {"https://x.jp/a.xlsx"}}, got

    def test_404は拾わない(self, tmp_path):
        C = self._tool()
        p = tmp_path / "c.csv"
        p.write_text("URL,HTTPコード\nhttps://x.jp/a.xlsx,404\n", encoding="utf-8-sig")
        assert C.read_urls([str(p)]) == {}

    def test_sitemapからも拾う(self, tmp_path):
        C = self._tool()
        p = tmp_path / "s.xml"
        p.write_text("<urlset><url><loc>https://x.jp/a.pdf</loc></url></urlset>",
                     encoding="utf-8")
        assert C.read_urls([str(p)]) == {"x.jp": {"https://x.jp/a.pdf"}}

    def test_ページ列でも読める(self, tmp_path):
        C = self._tool()
        p = tmp_path / "c.csv"
        p.write_text("最終更新,ページ,サイズ\n2026-12-10,https://x.jp/a.csv,1\n",
                     encoding="utf-8-sig")
        assert C.read_urls([str(p)]) == {"x.jp": {"https://x.jp/a.csv"}}

    @pytest.mark.parametrize("url,want", [
        ("https://x.jp/files/20261209kakui.pdf", "/files/<日付>kakui.pdf"),
        ("https://x.jp/pub/2026/Margin_Notice_20261201_01.pdf",
         "/pub/<年>/Margin_Notice_<日付>_01.pdf"),
        ("https://x.jp/a/ETF202602.xlsx", "/a/ETF<日付>.xlsx"),
    ])
    def test_かたちにまとめる(self, url, want):
        assert self._tool().shape(url) == want

    def test_既知かどうか(self):
        C = self._tool()
        src = 'f"{_FSE}/files/cnt_inf/{ym}kakui.pdf"'
        assert C.known("https://x.jp/files/cnt_inf/202611kakui.pdf", src)
        assert not C.known("https://x.jp/files/cnt_inf/202611torihiki.pdf", src)

    def test_読めないファイルは飛ばす(self, tmp_path):
        assert self._tool().read_urls([str(tmp_path / "ない.csv")]) == {}

    def test_実際のクロール結果で動く(self):
        """利用者が渡したファイルがあるときだけ。"""
        import glob
        hits = glob.glob("/mnt/user-data/uploads/*webex*")
        if not hits:
            pytest.skip("クロール結果が手元に無い")
        got = self._tool().read_urls(hits)
        assert sum(len(v) for v in got.values()) > 1000


def test_ハイフン区切りの日付もかたちにまとめる():
    """JAX の jax-margin-daily.2026-12-10.xlsx を、取得済みと見分けられるように。"""
    sys.path.insert(0, "tools")
    import crawl_diff as cd
    a = cd.shape("https://www.japanalternativex.co.jp/files/margin_reports/jax-margin-daily.2026-12-10.xlsx")
    b = cd.shape("https://www.japanalternativex.co.jp/files/margin_reports/jax-margin-daily.2026-12-11.xlsx")
    assert a == b and "<日付>" in a
    assert cd.known("https://www.japanalternativex.co.jp/files/margin_reports/jax-margin-daily.2026-12-10.xlsx",
                    cd.code_text())

# -*- coding: utf-8 -*-
"""日証金（taisyaku.jp）のクロール結果で分かったこと。

1. 制限措置等一覧（seigenichiran.csv）が369行×1列に潰れていた
   表題・注記3行・見出しの順で、1セルしかない表題がヒント語「銘柄」の
   割合100%で見出しに選ばれていた。見出し候補を「表の幅の半分以上が
   埋まっている行」に絞って直した。
2. お知らせ一覧（制限措置・選定・権利処理）を足した
   CSVは申込停止と注意喚起しか持たず、増担保金徴収・選定取消・
   権利入札の結果は載らない。PDFの中身は取らない（CSVと重なるので）。
"""
import sys

import pytest

sys.path.insert(0, ".")
from core import bulk          # noqa: E402
import pandas as pd       # noqa: E402

SEIGEN = (
    "貸借取引銘柄別制限措置等一覧\n"
    "本資料は情報提供を目的に作成した参考資料ですので、実際の制限措置の実施・解除等については"
    "必ず社発にてご確認ください。\n"
    "（注１）注意喚起は通知日、申込制限および申込停止は当初実施日を記載。\n"
    "（注２）制限措置等は、当該銘柄が上場するまたは取扱いのある全ての市場において実施されます。\n"
    "直近発表,銘柄コード,銘柄名,実施措置,実施内容,通知日・実施日,後場停止\n"
    ",1309,ＮＥＸＴＦＵＮＤＳ中国株式上証５０連動型,申込停止,新規売り,2022/07/06,\n"
    "※,2216,カンロ,注意喚起,,2026/12/11,\n"
)


class TestHeaderNeedsWidth:
    def test_制限措置等一覧が7列で読める(self):
        df = bulk._df_from_csv_text(SEIGEN)
        assert list(df.columns) == ["直近発表", "銘柄コード", "銘柄名", "実施措置",
                                    "実施内容", "通知日・実施日", "後場停止"]
        assert len(df) == 2

    def test_注記は行に入らない(self):
        df = bulk._df_from_csv_text(SEIGEN)
        assert not df["銘柄コード"].astype(str).str.contains("注").any()

    def test_表題1行の表はそのまま(self):
        """幅の広い行が1つも無ければ、今までどおりのやり方に任せる。"""
        df = bulk._df_from_csv_text("ひとこと\n")
        assert df is not None

    def test_見出しが1行目の普通のCSV(self):
        df = bulk._df_from_csv_text("code,name,close\n1301,極洋,4599\n1332,ニッスイ,1134\n")
        assert list(df.columns) == ["code", "name", "close"] and len(df) == 2

    def test_覚え書き1行と空行のあとに見出し(self):
        """Japannext の 信用情報_選定 の形。これは Japannext 専用の読み方
        （_jpts_csv_df の _jpts_split_meta）が受け持つ。

        汎用の読み方で「半分より多く埋まった行」に締めると、覚え書きの無い
        Web信用情報でデータ行を見出しに食べて1銘柄消える（530本で試して
        確かめた）。汎用側は締めずに、専用側に任せる。
        """
        text = ("Update Time(JST),2026-12-09 18:36:11\n,\n"
                "Date,Symbol,Security Name,Delisting Date\n"
                "2026-12-10,1301,KYOKUYO,\n2026-12-10,1332,NISSUI,\n")
        df = bulk._jpts_csv_df(text.encode("utf-8"))
        assert list(df.columns)[:4] == ["Date", "Symbol", "Security Name", "Delisting Date"]
        assert len(df) == 2

    def test_見出しの無いCSVの1行目を食べない(self):
        """Web信用情報は TIME 行の次からいきなりデータが並ぶ。"""
        text = ("TIME,2026-12-10 20:22:03\n"
                "\"130A\",\"VIS\",100.0,\"STANDARDIZED\"\n"
                "\"1301\",\"KYOKUYO\",100.0,\"LOAN\"\n")
        df = bulk._jpts_csv_df(text.encode("utf-8"))
        assert len(df) == 2, "1銘柄も消してはいけない（理念3）"


class TestTaisyakuNews:
    ITEM = ('jsonString += JSON.stringify({ "date" : "2026年12月11日", '
            '"datetime" : "2026-12-11", "label" : "制限措置等", '
            '"title" : "貸借取引の銘柄別制限措置の実施等について（12/11）", '
            '"url" : "/media/20261211_seigen.pdf", "file_size" : "122.0 KB", '
            '"class" : "info__label--lightblue" }) + ",";')

    def test_JSから一覧を取る(self):
        got = bulk._taisyaku_news(self.ITEM)
        assert got == [{"日付": "2026-12-11", "区分": "制限措置等",
                        "表題": "貸借取引の銘柄別制限措置の実施等について（12/11）",
                        "URL": "https://www.taisyaku.jp/media/20261211_seigen.pdf",
                        "サイズ": "122.0 KB"}]

    def test_複数(self):
        assert len(bulk._taisyaku_news(self.ITEM * 3)) == 3

    def test_壊れたJSONは飛ばす(self):
        html = 'JSON.stringify({ "title" : "x", })' + self.ITEM
        assert len(bulk._taisyaku_news(html)) == 1

    def test_表題の無いものは飛ばす(self):
        assert bulk._taisyaku_news('JSON.stringify({"date":"x"})') == []

    def test_何も無ければ空(self):
        assert bulk._taisyaku_news("") == []

    def test_3種類のページ(self):
        labels = [x[0] for x in bulk.TAISYAKU_NEWS]
        assert labels == ["制限措置等", "選定関係", "権利処理"]

    def _job(self):
        import threading
        import types
        j = types.SimpleNamespace(mode="taisyaku", label="x", job_id="t", state="",
                                  note="", opts={}, items=[], logs=[], current="",
                                  done=0, total=0, rows=0, stop_flag=threading.Event())
        j.log = lambda lv, m: j.logs.append((lv, m))
        return j

    def test_二重を落とす(self, monkeypatch):
        """ページのJSは最新20件と全件の両方に同じ記事を持っている。"""
        monkeypatch.setattr(bulk, "fetch_public_url",
                            lambda *a, **k: (self.ITEM * 2).encode("utf-8"))
        monkeypatch.setattr(bulk.time, "sleep", lambda s: None)
        p = {}
        bulk.fetch_taisyaku_news(self._job(), p)
        df = p[bulk.TAISYAKU_NEWS_SHEET]
        assert not df.duplicated(subset=["日付", "表題", "URL"]).any()

    def test_取れなければシートは残して記録(self, monkeypatch):
        from core import manifest as M
        j = self._job()
        M.begin(j)
        monkeypatch.setattr(bulk, "fetch_public_url",
                            lambda *a, **k: (_ for _ in ()).throw(RuntimeError("HTTP 403")))
        monkeypatch.setattr(bulk.time, "sleep", lambda s: None)
        p = {}
        assert bulk.fetch_taisyaku_news(j, p) == 0
        assert bulk.TAISYAKU_NEWS_SHEET in p
        assert all(r["outcome"] == "失敗" for r in M.active()["results"])
        M._local.current = None

    def test_PDFの中身は取らない(self):
        """制限措置の銘柄はCSVと重なる。理念2で配布ファイルがあるものは重ねて取らない。"""
        import inspect
        src = inspect.getsource(bulk.fetch_taisyaku_news)
        assert "parse_pdf" not in src and "_parse_pdf_best" not in src


class TestSplitTally:
    """制限措置等一覧の末尾の件数行を本体から分ける。"""

    def _df(self):
        return pd.DataFrame(
            [["2026/12/11", "2216", "カンロ", "注意喚起", "", "2026/12/11", ""],
             ["2026/12/10", "130A", "ＶＩＳ", "申込停止", "新規売り停止", "2026/12/10", ""],
             ["注意喚起", "60", "", "", "", "", ""],
             ["申込停止", "302", "", "", "", "", ""],
             ["（うち新規売りのみ停止）", "239", "", "", "", "", ""]],
            columns=["直近発表", "銘柄コード", "銘柄名", "実施措置", "実施内容", "通知日・実施日", "後場停止"])

    def test_件数は別の表になる(self):
        body, tally = bulk._split_tally(self._df())
        assert body["銘柄コード"].tolist() == ["2216", "130A"]
        assert tally["区分"].tolist() == ["注意喚起", "申込停止", "（うち新規売りのみ停止）"]
        assert tally["件数"].tolist() == [60, 302, 239]

    def test_件数が無ければそのまま(self):
        df = self._df().iloc[:2]
        body, tally = bulk._split_tally(df)
        assert tally is None and len(body) == 2

    def test_銘柄名がある行は件数にしない(self):
        """4桁の数字でも銘柄名が入っていれば銘柄の行。"""
        df = self._df().iloc[:2].copy()
        df.loc[len(df)] = ["2026/12/09", "7962", "キングジム", "注意喚起", "", "2026/12/09", ""]
        body, tally = bulk._split_tally(df)
        assert tally is None and len(body) == 3

"""PDF解析中の進捗表示。

日報の株式相場表（stq_YYYYMMDD.pdf）は421ページ・約100秒かかる。
途中で何も出ないと壊れたと思われるので、進捗を出す仕組みを確かめる。
"""
import io
import sys
import types

import pytest

sys.path.insert(0, ".")
from core import bulk, jaxquote, pdfparse          # noqa: E402


def fake_job():
    """log と current だけ持つ job の代わり。"""
    j = types.SimpleNamespace(current="", logs=[])
    j.log = lambda level, msg: j.logs.append((level, msg))
    return j


def info(job):
    return [m for lv, m in job.logs if lv == "info"]


class TestPdfProgress:
    def test_jobが無ければNone(self):
        assert bulk.pdf_progress(None) is None
        assert bulk.pdf_progress(None, "日報_株式相場表") is None

    def test_画面には毎回出る(self):
        job = fake_job()
        f = bulk.pdf_progress(job, "日報_株式相場表")
        f(1, 421)
        assert job.current == "日報_株式相場表 解析中 1/421ページ"
        f(2, 421)
        assert job.current == "日報_株式相場表 解析中 2/421ページ"

    def test_ログは間隔を空ける(self):
        job = fake_job()
        f = bulk.pdf_progress(job, "日報", every_sec=9999)
        for i in (1, 2, 3):
            f(i, 421)
        assert len(info(job)) == 1          # 最初の1回だけ

    def test_最初の1回は必ず出る(self):
        """起動直後（monotonicが小さい）でも1本目を落とさない。"""
        job = fake_job()
        bulk.pdf_progress(job, "日報", every_sec=10 ** 9)(1, 421)
        assert len(info(job)) == 1

    def test_最後は必ずログに出る(self):
        job = fake_job()
        f = bulk.pdf_progress(job, "日報", every_sec=9999)
        f(1, 10)
        f(10, 10)
        assert len(info(job)) == 2
        assert "10/10ページ（100%）" in info(job)[-1]

    def test_パーセントが入る(self):
        job = fake_job()
        bulk.pdf_progress(job, "日報")(42, 421)
        assert "42/421ページ（9%）" in info(job)[0]

    def test_ラベル省略時はPDF(self):
        job = fake_job()
        bulk.pdf_progress(job)(1, 1)
        assert info(job)[0].startswith("PDF：")

    def test_0ページでも落ちない(self):
        job = fake_job()
        bulk.pdf_progress(job, "空")(0, 0)
        assert "（0%）" in info(job)[0]

    def test_currentが書けなくても進む(self):
        """job.current が読み取り専用でも、ログだけは出す。"""
        class J:
            logs = []

            def log(self, lv, m):
                self.logs.append((lv, m))

            @property
            def current(self):
                return ""

        j = J()
        bulk.pdf_progress(j, "日報")(1, 2)          # 例外にしない
        assert j.logs


class TestExtractTextLines:
    """pdfparse 側がページごとに progress を呼ぶか。"""

    def pdf(self, pages):
        import pypdf
        w = pypdf.PdfWriter()
        for _ in range(pages):
            w.add_blank_page(width=200, height=200)
        buf = io.BytesIO()
        w.write(buf)
        return buf.getvalue()

    def test_全体ページ数が渡る(self):
        seen = []
        pdfparse.extract_text_lines(self.pdf(3), progress=lambda d, t: seen.append((d, t)))
        assert seen[-1] == (3, 3)
        assert all(t == 3 for _, t in seen)

    def test_最後まで必ず呼ぶ(self):
        """20ページ超でも、最終ページの呼び出しは落とさない。"""
        seen = []
        pdfparse.extract_text_lines(self.pdf(25), progress=lambda d, t: seen.append(d))
        assert seen[-1] == 25

    def test_呼びすぎない(self):
        """長いPDFでも呼び出しは20回程度に抑える。"""
        seen = []
        pdfparse.extract_text_lines(self.pdf(100), progress=lambda d, t: seen.append(d))
        assert len(seen) <= 21          # 多くて20回＋最終
        assert seen[-1] == 100

    def test_progressが落ちても解析は続く(self):
        def boom(done, total):
            raise RuntimeError("進捗の失敗")

        lines = pdfparse.extract_text_lines(self.pdf(3), progress=boom)
        assert lines == []              # 空白ページなので行は無い。例外にしないことが大事

    def test_progress無しでも動く(self):
        assert pdfparse.extract_text_lines(self.pdf(2)) == []

    def test_parse_quotesがprogressを受ける(self):
        seen = []
        pdfparse.parse_quotes(self.pdf(2), progress=lambda d, t: seen.append(d))
        assert seen == [1, 2]

    def test_jaxのparse_pdfがprogressを受ける(self):
        seen = []
        jaxquote.parse_pdf(self.pdf(2), progress=lambda d, t: seen.append(d))
        assert seen == [1, 2]

    def test_jaxもprogressが落ちても続く(self):
        def boom(done, total):
            raise RuntimeError("進捗の失敗")

        assert jaxquote.parse_pdf(self.pdf(3), progress=boom) == []


class TestParsePdfBest:
    def pdf(self, pages=2):
        import pypdf
        w = pypdf.PdfWriter()
        for _ in range(pages):
            w.add_blank_page(width=200, height=200)
        buf = io.BytesIO()
        w.write(buf)
        return buf.getvalue()

    def test_シート名が進捗に入る(self):
        job = fake_job()
        bulk._parse_pdf_best(self.pdf(), "quotes", job=job, sheet="日報_株式相場表")
        assert job.logs, "進捗が1つも出ていない"
        assert all("日報_株式相場表" in m for lv, m in job.logs)

    def test_job無しでも落ちない(self):
        df, used = bulk._parse_pdf_best(self.pdf(), "quotes")
        assert df.empty and used is None

    def test_progressを受けないパーサでも落ちない(self):
        """PARSERS に progress を取らない関数があっても解析できる。"""
        import pandas as pd
        old = pdfparse.PARSERS.copy()
        try:
            pdfparse.PARSERS.clear()
            pdfparse.PARSERS["old"] = lambda raw: pd.DataFrame([{"a": 1}])
            df, used = bulk._parse_pdf_best(self.pdf(), "old", job=fake_job(), sheet="古い")
            assert used == "old" and len(df) == 1
        finally:
            pdfparse.PARSERS.clear()
            pdfparse.PARSERS.update(old)


@pytest.mark.skipif(True, reason="実物のPDFは手元にある時だけ")
def test_実物():
    pass

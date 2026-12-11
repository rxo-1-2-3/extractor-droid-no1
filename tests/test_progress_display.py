"""PowerShell と画面の「進み具合」がずれないこと（2026-12-12 の実行ログ）。

・JPXニュースで「13/1（1300%）」
・JPXクオート詳細で画面 4504件・PowerShell 9008件
・JPX一括DLで「日報_株式相場表 解析中 420/420ページ」が20分以上変わらない
・終わると全部「1 / 1」
"""
import threading
import time

from core import jobs


def _job(total=1):
    j = jobs.Job("jpxnews", ["BULK"] * total, {})
    return j


class TestProgress:
    def test_済が全体を超えたら全体を合わせる(self):
        j = _job()
        j.done = 13
        assert j.progress() == (13, 13, 100)
        assert "13/13" in j.status_line() and "1300" not in j.status_line()

    def test_数えていないときは割合を出さない(self):
        j = _job()
        j.done = 0
        assert j.progress()[2] is None
        assert "--%" in j.status_line()

    def test_画面とPowerShellが同じ数(self):
        j = _job(10)
        j.state = "running"
        j.done = 4
        s = j.snapshot()
        assert (s["done"], s["total"]) == (4, 10)
        assert f"{s['done']}/{s['total']}" in j.status_line()


class TestActivity:
    def test_取得中が古いままならログの方を出す(self):
        j = _job()
        j.current = "日報_株式相場表 解析中 420/420ページ"
        j.__dict__["_current_t"] = time.time() - 60
        j.log("info", "月報01_株式総括表 ← 01_sokatu2610.pdf")
        assert "月報01" in j.activity()

    def test_取得中が新しければそのまま(self):
        j = _job()
        j.log("info", "前のログ")
        j.current = "PDF 日報_株式相場表"
        assert j.activity() == "PDF 日報_株式相場表"


class TestSettle:
    def test_終わったら全体に合わせる_1に潰さない(self):
        from core.runner import _settle_progress
        j = _job()
        j.total, j.done = 4504, 4504
        _settle_progress(j)
        assert (j.done, j.total) == (4504, 4504)

    def test_止めたら済は残す(self):
        from core.runner import _settle_progress
        j = _job()
        j.total, j.done = 4504, 30
        j.stop_flag.set()
        _settle_progress(j)
        assert (j.done, j.total) == (30, 4504)

    def test_数えていないモードは1(self):
        from core.runner import _settle_progress
        j = _job()
        j.total, j.done = 0, 0
        _settle_progress(j)
        assert (j.done, j.total) == (1, 1)


class TestJpxStops:
    def test_停止を押したら次の段階に進まない(self, monkeypatch):
        from core import bulk
        calls = []
        j = _job()
        j.opts = {"jpx_browser_pages": False}

        def first(job, payload, *a, **k):
            calls.append("files")
            job.stop_flag.set()
        monkeypatch.setattr(bulk, "_fetch_jpx_files", first)
        for name in ("_fetch_jpx_json_files", "_fetch_jpx_html", "_fetch_jpx_pdf",
                     "_fetch_jpx_index_files"):
            monkeypatch.setattr(bulk, name, lambda *a, n=name, **k: calls.append(n))
        bulk.fetch_jpx(j)
        assert calls == ["files"]
        assert any("停止" in e["msg"] for e in j.logs)

    def test_PDFの解析中も止まる(self):
        from core import bulk
        j = _job()
        prog = bulk.pdf_progress(j, "日報")
        prog(1, 420)
        j.stop_flag.set()
        try:
            prog(2, 420)
        except bulk.PdfStopped:
            return
        raise AssertionError("止まらない")

"""ODX日報を全シート読む。

日報は5シート（概算表／株券／投資信託受益証券／投資証券／その他）あり、
**四本値は2枚目以降にしかない**。先頭シートだけ読むと概算表の8行で終わり、
株券3,690件の四本値を丸ごと捨てる（理念3に反する）。
"""
import io
import sys
import types

import openpyxl
import pytest

sys.path.insert(0, ".")
from core import bulk                      # noqa: E402
from core.settings import RAW_DIR          # noqa: E402


def book(sheets):
    """{シート名: [[行], …]} から xlsx の bytes を作る。"""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(title=name)
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


DAILY = {
    "概算表": [["大阪デジタルエクスチェンジ（株式PTS）　日報", None, "2026/12/09"],
             ["概算表"],
             [None, "売買高(株/口)", "売買代金(円)"],
             ["株券", 52364800, 213364651510]],
    "株券": [["株券", "2026/12/09"],
            ["コード", "売買単位", "産業部門（業種）", "銘柄名",
             "始値(円)", "高値(円)", "安値(円)", "終値(円)", "売買高(株)", "売買代金(円)"],
            ["1301", 100, "水産・農林業", "極洋", 4564.5, 4599.5, 4564.5, 4599.5, 300, 1376350],
            ["1332", 100, "水産・農林業", "ニッスイ", 1119, 1137.8, 1119, 1134.1, 18600, 21064550]],
    "投資証券": [["投資証券", "2026/12/09"],
              ["コード", "売買単位", "額面金額(円)", "銘柄名",
               "始値(円)", "高値(円)", "安値(円)", "終値(円)", "売買高(口)", "売買代金(円)"],
              ["2971", 1, "-", "エスコンジャパンリート投資法人　投資証券",
               95100, 95660, 95100, 95510, 13, 1242200]],
}


class TestOdxSheets:
    def test_全シート返す(self):
        sh = bulk._odx_sheets(book(DAILY))
        assert set(sh) == {"概算表", "株券", "投資証券"}

    def test_四本値のシートを落とさない(self):
        """これが本題。先頭シートだけ読むと株券が消える。"""
        sh = bulk._odx_sheets(book(DAILY))
        assert len(sh["株券"]) == 2
        assert "始値(円)" in sh["株券"].columns

    def test_見出し行を見つける(self):
        sh = bulk._odx_sheets(book(DAILY))
        assert list(sh["株券"].columns)[:4] == ["コード", "売買単位", "産業部門（業種）", "銘柄名"]

    def test_銘柄コードが先頭列(self):
        sh = bulk._odx_sheets(book(DAILY))
        assert sh["株券"]["コード"].tolist() == ["1301", "1332"]

    def test_概算表は見出しが無くても残す(self):
        """コード列が無い表でも捨てない。"""
        sh = bulk._odx_sheets(book(DAILY))
        assert len(sh["概算表"]) >= 1

    def test_シート名の前後の空白を取る(self):
        sh = bulk._odx_sheets(book({" 株券 ": DAILY["株券"]}))
        assert "株券" in sh

    def test_1シートでも動く(self):
        sh = bulk._odx_sheets(book({"株券": DAILY["株券"]}))
        assert len(sh) == 1 and len(sh["株券"]) == 2

    def test_壊れたバイト列は例外(self):
        with pytest.raises(Exception):
            bulk._odx_sheets(b"PK\x03\x04broken")


class TestFetchOdx:
    """payload のシート名の付き方。"""

    def job(self):
        import threading
        j = types.SimpleNamespace(current="", logs=[], opts={},
                                  stop_flag=threading.Event())
        j.log = lambda lv, m: j.logs.append((lv, m))
        return j

    def test_シートごとに分けて入る(self, monkeypatch, tmp_path):
        raw = book(DAILY)
        monkeypatch.setattr(bulk, "_odx_list",
                            lambda: ("2026-12-09 17:02:49",
                                     [("2026-12-09", "files/x/ODX_EQ_DAILY_REPORT_20261209.xlsx")]))
        monkeypatch.setattr(bulk, "_odx_get", lambda urls, timeout=60: (raw, urls[0]))
        monkeypatch.setattr(bulk, "_odx_json", lambda u: {})      # contents側は空で止める
        monkeypatch.setattr(bulk, "_save_raw",
                            lambda *a, **k: None)
        monkeypatch.setattr(bulk.time, "sleep", lambda s: None)
        j = self.job()
        payload = bulk.fetch_odx(j)
        names = sorted(payload)
        assert "ODX日報_株券_2026-12-09" in names, names
        assert "ODX日報_概算表_2026-12-09" in names, names
        assert "ODX日報_投資証券_2026-12-09" in names, names

    def test_行数は全シートの合計(self, monkeypatch):
        raw = book(DAILY)
        monkeypatch.setattr(bulk, "_odx_list",
                            lambda: ("x", [("2026-12-09", "files/x/a.xlsx")]))
        monkeypatch.setattr(bulk, "_odx_get", lambda urls, timeout=60: (raw, urls[0]))
        monkeypatch.setattr(bulk, "_odx_json", lambda u: {})
        monkeypatch.setattr(bulk, "_save_raw", lambda *a, **k: None)
        monkeypatch.setattr(bulk.time, "sleep", lambda s: None)
        j = self.job()
        payload = bulk.fetch_odx(j)
        got = sum(len(d) for k, d in payload.items() if k.startswith("ODX日報_"))
        assert got >= 5           # 概算表4 + 株券2 + 投資証券1
        assert j.rows >= got

    def test_シート名は31文字以内(self, monkeypatch):
        """Excelのシート名の上限。長い名前でも切り詰める。"""
        from core.utils import safe_sheet_name
        n = safe_sheet_name("ODX日報_投資信託受益証券_2026-12-09")
        assert len(n) <= 31


class TestRealReport:
    """手元に本物の日報があるときだけ。"""

    def raw(self):
        import glob
        import os
        hits = sorted(glob.glob(os.path.join(RAW_DIR, "**", "odx_ODX日報*.xlsx"),
                                recursive=True))
        if not hits:
            pytest.skip("手元にODX日報の生ファイルが無い")
        with open(hits[-1], "rb") as f:
            return f.read()

    def test_株券が3千件以上ある(self):
        sh = bulk._odx_sheets(self.raw())
        assert len(sh.get("株券", [])) > 3000

    def test_概算表だけで終わっていない(self):
        sh = bulk._odx_sheets(self.raw())
        assert sum(len(d) for d in sh.values()) > 4000

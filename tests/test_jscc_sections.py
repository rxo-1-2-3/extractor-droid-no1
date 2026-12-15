"""JSCC の統計Excel（区分ごとに2段見出し）を1枚の表にする（2026-12-15 の台帳で見出しが取れていなかった）。"""
import openpyxl

from core import jscc


def _book(path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "日次統計"
    rows = [["日次統計データ（金利スワップ）"], [], [None] * 6 + ["2026/12/14"], [],
            ["＜合計＞"],
            [None, "合計", None, "0-2Y", None],
            ["年/月/日", "債務負担件数", "債務負担金額", "債務負担件数", "債務負担金額"],
            ["2026-11-27", 3654, 104259114.7, 684, 76657052.2],
            ["2026-11-30", 3116, 80534475.5, 518, 51492816.2],
            [],
            ["＜OIS＞"],
            [None, "合計", None, "0-2Y", None],
            ["年/月/日", "債務負担件数", "債務負担金額", "債務負担件数", "債務負担金額"],
            ["2026-11-27", 10, 20.5, 1, 2.5]]
    for r in rows:
        ws.append(r)
    wb.save(path)


def test_区分ごとの2段見出しを1枚にする(tmp_path):
    p = tmp_path / "irs.xlsx"
    _book(p)
    df = jscc.parse_sectioned_stats(p)
    assert list(df.columns) == ["区分", "日付", "合計_債務負担件数", "合計_債務負担金額",
                                "0-2Y_債務負担件数", "0-2Y_債務負担金額"]
    assert df["区分"].tolist() == ["合計", "合計", "OIS"]
    assert df.iloc[0]["合計_債務負担件数"] == 3654
    assert df.iloc[2]["0-2Y_債務負担金額"] == 2.5


def test_形の違うExcelは作らない(tmp_path):
    p = tmp_path / "x.xlsx"
    wb = openpyxl.Workbook()
    wb.active.append(["コード", "銘柄名"])
    wb.active.append(["1301", "a"])
    wb.save(p)
    assert jscc.parse_sectioned_stats(p) is None


def test_表紙から始まる文書Excelは表にしない(tmp_path):
    p = tmp_path / "disc.xlsx"
    wb = openpyxl.Workbook()
    wb.active.title = "Cover"
    wb.active.append(["Nov. 2026 Disclosure"])
    wb.create_sheet("Executive summary").append(["JSCC is ..."])
    wb.save(p)
    logs = []

    class J:
        def log(self, lv, m):
            logs.append(m)
    assert jscc._read_xlsx(p, J()) is None
    assert any("表紙" in m for m in logs)

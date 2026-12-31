"""Excelの行上限を超えたときに行を落とさないこと。

_fit_excel は上限超過分を黙って捨てる（列は _切詰 列で知らせるのに、行は何も出ない）。
全銘柄の日足は約4,300銘柄×245営業日で1年ぶんが上限を超えるので、ここが効いてくる。
"""

import os
import tempfile
import unittest
from datetime import date
from unittest import mock

import pandas as pd
from openpyxl import load_workbook

from core import exporter


class TestSplitRows(unittest.TestCase):

    def setUp(self):
        self.limit = exporter.XL_MAX_ROWS - 1

    def test_short_table_is_untouched(self):
        df = pd.DataFrame({"a": range(10)})
        self.assertEqual(exporter._split_rows("日足", df), [("日足", df)])

    def test_exactly_at_limit_is_one_sheet(self):
        df = pd.DataFrame({"a": range(self.limit)})
        self.assertEqual(len(exporter._split_rows("日足", df)), 1)

    def test_one_over_limit_spills(self):
        df = pd.DataFrame({"a": range(self.limit + 1)})
        parts = exporter._split_rows("日足", df)
        self.assertEqual([n for n, _d in parts], ["日足", "日足_続き2"])
        self.assertEqual([len(d) for _n, d in parts], [self.limit, 1])

    def test_no_row_is_lost(self):
        df = pd.DataFrame({"a": range(self.limit * 2 + 5)})
        parts = exporter._split_rows("日足", df)
        self.assertEqual(sum(len(d) for _n, d in parts), len(df))
        joined = pd.concat([d for _n, d in parts])
        self.assertEqual(list(joined["a"]), list(df["a"]))

    def test_first_sheet_keeps_its_name(self):
        """続きだけ名前を変える。元の名前が消えると参照している側が壊れる。"""
        df = pd.DataFrame({"a": range(self.limit + 1)})
        self.assertEqual(exporter._split_rows("JPX株価_日足", df)[0][0], "JPX株価_日足")


class TestExportWritesEverything(unittest.TestCase):
    """実際に書き出して、行が残っているかを確かめる。上限は小さくして試す。"""

    def _export(self, frames, limit):
        with tempfile.TemporaryDirectory() as d, \
             mock.patch.object(exporter, "OUT_DIR", d), \
             mock.patch.object(exporter, "XL_MAX_ROWS", limit):
            path = exporter.export("test", frames, "xlsx")
            wb = load_workbook(path, read_only=True)
            got = {ws.title: ws.max_row - 1 for ws in wb.worksheets}   # 見出し行を除く
            wb.close()
            os.remove(path)
            return got

    def test_rows_spill_into_continuation_sheets(self):
        df = pd.DataFrame({"証券コード": [str(1000 + i) for i in range(25)]})
        got = self._export({"日足": df}, limit=11)        # 1枚10行まで
        self.assertEqual(got, {"日足": 10, "日足_続き2": 10, "日足_続き3": 5})
        self.assertEqual(sum(got.values()), 25)

    def test_year_split_then_row_split(self):
        """日付列がある表は年ごとに分かれ、それでも超える年がさらに分かれる。"""
        rows = [{"日付": "2025/06/13", "v": i} for i in range(12)]
        rows += [{"日付": "2026/01/05", "v": i} for i in range(3)]
        with mock.patch.object(exporter, "_split_by_period",
                               lambda df, **kw: {"2025年": df[df["日付"].str.startswith("2025")],
                                                 "2026年": df[df["日付"].str.startswith("2026")]}):
            got = self._export({"日足": pd.DataFrame(rows)}, limit=11)
        self.assertEqual(got, {"2025年": 10, "2025年_続き2": 2, "2026年": 3})
        self.assertEqual(sum(got.values()), 15)

    def test_short_table_stays_one_sheet(self):
        got = self._export({"現在値": pd.DataFrame({"a": range(5)})}, limit=11)
        self.assertEqual(got, {"現在値": 5})


class TestManySheets(unittest.TestCase):
    """シートが多い表（JPXクオート詳細は1銘柄3枚）。ふつうの書き出しと同じ中身を、固まらずに書く。"""

    def _both(self, frames):
        out = []
        for many in (10 ** 9, 0):              # ふつうの書き出し → 多いときの書き出し
            with tempfile.TemporaryDirectory() as d, \
                 mock.patch.object(exporter, "OUT_DIR", d), \
                 mock.patch.object(exporter, "MANY_SHEETS", many):
                path = exporter.export("test", frames, "xlsx")
                wb = load_workbook(path)
                out.append({ws.title: (
                    [[None if c == "" else c for c in r] for r in ws.iter_rows(values_only=True)],
                    ws.freeze_panes, ws["A1"].font.b,
                    [[c.number_format for c in r if c.value not in (None, "")] for r in ws.iter_rows()],
                    {k: v.width for k, v in ws.column_dimensions.items()}) for ws in wb.worksheets})
                wb.close()
        return out

    def test_ふつうの書き出しと中身が同じ(self):
        import numpy as np
        frames = {
            "1301_現在値": pd.DataFrame([{"証券コード": "1301", "値": 1.5, "数": np.int64(3), "空": None}]),
            "1301_時系列": pd.DataFrame({"日付": ["2026/12/04", "2026/12/05"], "終値": ["1,234", ""],
                                      "売買高": [np.nan, 7.0]}),
            "日時": pd.DataFrame({"d": pd.to_datetime(["2026-12-04 15:30", None]), "真": [True, False]}),
            "日付だけ": pd.DataFrame({"d": [date(2026, 12, 4)]}),
            "長い名前" * 10: pd.DataFrame({"a": [1]}),
            "長い名前" * 10 + "b": pd.DataFrame({"a": [2]}),
            "行の列": [],
            "=式": pd.DataFrame({"a": ["あ" * 60]}),
        }
        normal, many = self._both(frames)
        self.assertEqual(list(normal), list(many))
        for name in normal:
            with self.subTest(name):
                self.assertEqual(normal[name], many[name])

    def test_年ごとと続きのシートも同じ(self):
        df = pd.DataFrame({"日付": ["2025/01/01"] * 6 + ["2026/01/01"] * 3, "v": range(9)})
        with mock.patch.object(exporter, "XL_MAX_ROWS", 5), \
             mock.patch.object(exporter, "_split_by_period",
                               lambda d, f=exporter._split_by_period: f(d, threshold=5)):
            normal, many = self._both({"日足": df})
        self.assertEqual(normal, many)
        self.assertEqual(list(many), ["2025年", "2025年_続き2", "2026年"])

    def test_書けない文字があっても残りの表を失わない(self):
        with tempfile.TemporaryDirectory() as d, \
             mock.patch.object(exporter, "OUT_DIR", d), mock.patch.object(exporter, "MANY_SHEETS", 0):
            path = exporter.export("test", {"a": pd.DataFrame({"x": ["1\x002", "3"]}),
                                            "b": pd.DataFrame({"x": [4]})}, "xlsx")
            got = pd.read_excel(path, sheet_name=None)
        self.assertEqual([str(v) for v in got["a"]["x"]], ["12", "3"])
        self.assertEqual(list(got["b"]["x"]), [4])

    def test_シートが少なくても大きい表は一行ずつ書く(self):
        """時系列マスター（157万行×69列）は表が2枚なので、全部をメモリに持つ書き方に入り、
        30GBを超えて PC が固まった（KI-49）。表の大きさでも書き方を選ぶ。"""
        frames = {"時系列マスター": pd.DataFrame({"日付": ["2026/12/04"] * 30, "a": range(30), "b": [None] * 30}),
                  "品質レポート": pd.DataFrame({"種別": ["OK"]})}
        with tempfile.TemporaryDirectory() as d, mock.patch.object(exporter, "OUT_DIR", d), \
             mock.patch.object(exporter, "MANY_CELLS", 90), \
             mock.patch.object(exporter.pd, "ExcelWriter", side_effect=AssertionError("全部をメモリに持つ書き出しを使った")):
            got = pd.read_excel(exporter.export("merge_ts", frames, "xlsx"), sheet_name=None)
        self.assertEqual({k: v.shape for k, v in got.items()}, {"時系列マスター": (30, 3), "品質レポート": (1, 1)})

    def test_小さい表は今までの書き方のまま(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(exporter, "OUT_DIR", d), \
             mock.patch.object(exporter, "_write_many_sheets", side_effect=AssertionError("書き方が変わった")):
            exporter.export("test", {"a": pd.DataFrame({"x": range(100)})}, "xlsx")

    def test_表の大きさも書いておく(self):
        """読み取り専用で開く読み手が、行数と列数を知るのに使う。"""
        with tempfile.TemporaryDirectory() as d, mock.patch.object(exporter, "OUT_DIR", d), \
             mock.patch.object(exporter, "MANY_CELLS", 0):
            wb = load_workbook(exporter.export("test", {"a": pd.DataFrame({"x": range(5), "y": range(5)})}, "xlsx"),
                               read_only=True)
            self.assertEqual((wb["a"].max_row, wb["a"].max_column), (6, 2))
            wb.close()

    def test_300銘柄900枚を全部書く(self):
        """前の書き方では1分近くかかり、銘柄が増えると終わらなかった。"""
        frames = {f"{1300 + i}_{k}": pd.DataFrame({"日付": ["2026/12/04"], "値": [i]})
                  for i in range(300) for k in ("現在値", "時系列", "投資指標")}
        with tempfile.TemporaryDirectory() as d, mock.patch.object(exporter, "OUT_DIR", d), \
             mock.patch.object(exporter.pd, "ExcelWriter", side_effect=AssertionError("遅い書き出しを使った")):
            wb = load_workbook(exporter.export("jquote_detail", frames, "xlsx"), read_only=True)
            names = wb.sheetnames
            wb.close()
        self.assertEqual(names, list(frames))

    def _open_sheets(self, frames, **patches):
        """書き出し中に、次の表を作る時点で閉じていない表の数を数える（1つにつき一時ファイルを1つ開いている）。"""
        from openpyxl import Workbook
        real, seen = Workbook.create_sheet, []

        def create(wb, *a, **k):
            seen.append(sum(not ws.closed for ws in wb.worksheets))
            return real(wb, *a, **k)

        with tempfile.TemporaryDirectory() as d, mock.patch.object(exporter, "OUT_DIR", d), \
             mock.patch.object(exporter, "MANY_SHEETS", 0), mock.patch.object(Workbook, "create_sheet", create):
            got = pd.read_excel(exporter.export("test", frames, "xlsx"), sheet_name=None)
        return seen, got

    def test_表を書くたびに一時ファイルを閉じる(self):
        """保存まで開いたままだと、Windows では開けるファイルの上限を超えて1枚も残らない（KI-50）。"""
        seen, got = self._open_sheets({f"s{i}": pd.DataFrame({"a": [i]}) for i in range(5)})
        self.assertEqual(seen, [0] * 5)
        self.assertEqual([int(df["a"][0]) for df in got.values()], list(range(5)))

    def test_途中で書けない表があっても閉じて残りを書く(self):
        real = exporter._cell

        def cell(v):
            if v == "だめ":
                raise ValueError("書けない")
            return real(v)

        frames = {f"s{i}": pd.DataFrame({"a": range(2001), "b": ["だめ" if (i == 1 and n == 2000) else "x"
                                                               for n in range(2001)]}) for i in range(3)}
        with mock.patch.object(exporter, "_cell", cell):
            seen, got = self._open_sheets(frames)
        self.assertEqual(seen, [0] * 4)
        self.assertEqual(list(got), ["s0", "s1", "s1_err", "s2"])
        self.assertEqual((len(got["s0"]), len(got["s1"]), len(got["s2"])), (2001, 2000, 2001))


if __name__ == "__main__":
    unittest.main()

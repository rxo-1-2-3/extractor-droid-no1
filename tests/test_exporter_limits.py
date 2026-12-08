"""Excelの行上限を超えたときに行を落とさないこと。

_fit_excel は上限超過分を黙って捨てる（列は _切詰 列で知らせるのに、行は何も出ない）。
全銘柄の日足は約4,300銘柄×245営業日で1年ぶんが上限を超えるので、ここが効いてくる。
"""

import os
import tempfile
import unittest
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


if __name__ == "__main__":
    unittest.main()

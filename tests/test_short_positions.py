# -*- coding: utf-8 -*-
"""空売り残高（JPX 公衆縦覧・日次 YYYYMMDD_Short_Positions.xls）の読み方。

実物（2026/12/11 分）の形をそのまま小さく作って確かめる:
  ・上にタイトルと「公表年月日」
  ・見出しは日本語の行と英語の行の2段
  ・銘柄名は日本語・英語の2列（英語側の見出しは空）
  ・日付はExcelの日付、割合は 0.0174 のような小数
"""
import io
import os
import sys
from datetime import datetime

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import bulk, jpxsources  # noqa: E402

openpyxl = pytest.importorskip("openpyxl")

JP = ["", "計算年月日", "銘柄コード", "銘柄名\n（日本語／英語）", "", "商号・名称・氏名",
      "住所・所在地", "委託者・投資一任契約の相手方の商号・名称・氏名",
      "委託者・投資一任契約の相手方の住所・所在地", "信託財産・運用財産の名称",
      "空売り残高割合", "空売り残高数量", "空売り残高売買単位数", "直近計算年月日",
      "直近空売り残高割合", "備考"]
EN = ["", "Date of Calculation", "Code of Stock", "Name of Stock\n(Japanese/English)", "",
      "Name of Short Seller", "Address of Short Seller", "Name of Discretionary",
      "Address of Discretionary", "Name of Investment Fund", "Ratio of Short Positions",
      "Number of Short Positions", "Number of Short Positions in Trading Units",
      "Date of Calculation in Previous Reporting", "Ratio of Short Positions in Previous Reporting",
      "Notes"]


def _book(rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "20261211"
    ws.append([])
    ws.append(["", "空売り残高に関する情報"])
    ws.append(["", "Information on Outstanding Short Positions"])
    ws.append([])
    ws.append(["", "公表年月日\nDate of Disclosure", datetime(2026, 12, 11)])
    ws.append([])
    ws.append(JP)
    ws.append(EN)
    for r in rows:
        ws.append(r)
    bio = io.BytesIO()
    wb.save(bio)
    return bio.getvalue()


def _row(code, ratio, prev, qty=460051, name="ウエストホールディングス　普通株式",
         seller="モルガン・スタンレーMUFG証券株式会社", note=""):
    return ["", datetime(2026, 12, 10), code, name, "West Holdings Corporation", seller,
            "東京都千代田区", "", "", "", ratio, qty, qty // 100, datetime(2026, 12, 9), prev, note]


class TestParse:
    def test_1報告1行に揃う(self):
        raw = _book([_row(1407, 0.0099, 0.0101),
                     _row("604A", 0.0124, 0.0119, name="ビーエイブル　普通株式")])
        df = bulk.parse_short_positions(raw)
        assert len(df) == 2, "英語の見出し行をデータに混ぜない"
        r = df.iloc[0]
        assert r["公表日"] == "2026-12-11"
        assert r["計算年月日"] == "2026-12-10"
        assert r["直近計算年月日"] == "2026-12-09", "計算年月日と直近計算年月日を取り違えない"
        assert r["銘柄コード"] == "1407"
        assert r["銘柄名"].startswith("ウエスト")
        assert r["銘柄名_英語"] == "West Holdings Corporation", "英語の銘柄名も捨てない"
        assert r["空売り者"].startswith("モルガン")
        assert r["空売り残高割合(%)"] == pytest.approx(0.99)
        assert r["直近空売り残高割合(%)"] == pytest.approx(1.01)
        assert r["空売り残高数量"] == 460051

    def test_英字入りコードを崩さない(self):
        df = bulk.parse_short_positions(_book([_row("604A", 0.0124, 0.0119)]))
        assert df["銘柄コード"].tolist() == ["604A"]

    def test_0点5パーセントを割った報告も残す(self):
        """割合が 0.5% 未満になった報告も「残高が減った」という情報なので落とさない。"""
        df = bulk.parse_short_positions(_book([_row(1579, 0.0022, 0.027)]))
        assert df["空売り残高割合(%)"].tolist() == [pytest.approx(0.22)]

    def test_注記や空行は飛ばす(self):
        df = bulk.parse_short_positions(_book([_row(1407, 0.0099, 0.0101), [], ["", "（注）注記"]]))
        assert len(df) == 1

    def test_形が違えばNoneで汎用の読み方に任せる(self):
        wb = openpyxl.Workbook()
        wb.active.append(["コード", "銘柄名"])
        wb.active.append(["1407", "ウエスト"])
        bio = io.BytesIO()
        wb.save(bio)
        assert bulk.parse_short_positions(bio.getvalue()) is None
        assert bulk.parse_short_positions(b"not excel") is None


class TestTarget:
    def test_JPXの取得先に入っている(self):
        t = [x for x in jpxsources.JPX_FILE_TARGETS if x["sheet"] == bulk.SHORT_POS_SHEET]
        assert len(t) == 1
        assert t[0]["url"].endswith("/markets/public/short-selling/index.html")
        import re
        assert re.search(t[0]["pattern"], "20261211_Short_Positions.xls")
        assert not re.search(t[0]["pattern"], "Reporting_Format.xls"), "様式のファイルを拾わない"

    def test_仲良し君の読むファイルと名前がぶつからない(self):
        assert bulk.SHORT_POS_SHEET not in ("空売り規制_トリガー抵触", "空売り規制_翌日適用")


class TestMergeKeepsRows:
    """JPXの横結合で、1銘柄に何行もある表の行を落とさない。"""

    class _Job:
        def __init__(self):
            self.logs = []

        def log(self, level, msg):
            self.logs.append((level, msg))

    def test_複数行の表は個別シートで残る(self):
        import pandas as pd
        one = pd.DataFrame({"コード": ["1407", "1514"], "終値": ["100", "200"]})
        many = pd.DataFrame({"銘柄コード": ["1407", "1407", "1514"],
                             "空売り者": ["A証券", "B証券", "C証券"]})
        job = self._Job()
        master, used = bulk._merge_by_code(job, {"一覧": one, "空売り残高": many})
        assert used == ["一覧"], "複数行の表は横結合に入れない"
        assert len(master) == 2
        assert any("空売り残高" in m and "個別シート" in m for _, m in job.logs)

    def test_fetch_jpxの出力に全行が残る(self, monkeypatch):
        import pandas as pd
        many = pd.DataFrame({"銘柄コード": ["1407", "1407", "1514"],
                             "空売り者": ["A証券", "B証券", "C証券"]})
        job = self._Job()
        master, used = bulk._merge_by_code(job, {"空売り残高": many})
        assert master is None and used == []


class TestSapporoPages:
    """札証の売買停止情報・信用規制（クロール結果で見つけたページ）。"""

    HALTS = """<section id="market_noselling">
<h3><span>売買停止中の銘柄</span></h3>
<table class='statical'><tbody><tr><th>日付</th><td rowspan='4'>該当銘柄はございません</td></tr>
<tr><th>コード / 銘柄名</th></tr><tr><th>理由</th></tr><tr><th>再開時間</th></tr></tbody></table>
<h3><span>過去の売買停止情報</span></h3>
<table class='statical'><tbody><tr><th>日付</th><td>2026年3月3日午後3時45分～午後4時10分</td></tr>
<tr><th>コード / 銘柄名</th><td><span>4834</span>キャリアバンク㈱</td></tr>
<tr><th>理由</th><td>公開買付に関する公表</td></tr><tr><th>再開時間</th><td>2026年3月3日午後4時11分</td></tr></tbody></table>
<table class='statical'><tbody><tr><th>日付</th><td>2025年7月17日午後4時33分から終日停止</td></tr>
<tr><th>コード / 銘柄名</th><td><span>8798</span>（株）アドバンスクリエイト</td></tr>
<tr><th>理由</th><td>第三者割当増資</td></tr><tr><th>再開時間</th><td>－</td></tr></tbody></table>
</section>"""

    KISEI = """<table class="statical kisei"><thead><tr><th>コード / 銘柄名</th><th>実施日</th>
<th>規制の内容</th><th>該当基準</th></tr></thead><tbody><tr><td>―</td><td>―</td><td>―</td><td>―</td></tr></tbody></table>
<table class="statical kaijyo"><thead><tr><th>コード / 銘柄名</th><th>解除日</th><th>規制の内容</th></tr></thead>
<tbody><tr><td>3042/㈱セキュアヴェイル</td><td>2026年11月12日</td><td>委託保証金率を50％以上</td></tr></tbody></table>"""

    def test_停止1件を1行に並べ直す(self):
        df = bulk._parse_sse_halts(self.HALTS)
        assert df["コード"].tolist() == ["4834", "8798"], "「該当銘柄はございません」の表は行にしない"
        assert df["銘柄名"].tolist() == ["キャリアバンク㈱", "（株）アドバンスクリエイト"]
        assert set(df["区分"]) == {"過去の売買停止情報"}
        assert df.iloc[1]["再開時間"] == "－"

    def test_信用規制は1行だけの表も捨てない(self):
        df = bulk._parse_sse_margin_reg(self.KISEI)
        assert len(df) == 1, "「―」だけの行は入れず、解除の1行は残す"
        r = df.iloc[0]
        assert (r["区分"], r["コード"], r["銘柄名"], r["日付"]) == ("解除", "3042", "㈱セキュアヴェイル", "2026年11月12日")

    def test_何も無ければNone(self):
        empty = self.KISEI.split("<table class=\"statical kaijyo\">")[0]
        assert bulk._parse_sse_margin_reg(empty) is None

    def test_取得先に入っている(self):
        t = {x["sheet"]: x for x in bulk.EXSTATS_TARGETS}
        assert t["札証_売買停止情報"]["parser"] in bulk._EXSTATS_PARSERS
        assert t["札証_信用規制"]["parser"] in bulk._EXSTATS_PARSERS

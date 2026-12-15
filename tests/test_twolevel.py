# -*- coding: utf-8 -*-
"""2段見出しをほどく。

信用残高系の配布Excelはタイトル行のあとに見出しが2行あり、上の行は横に結合
されている。そのまま読むと列名が 0,1,2… になり、コード列も見つからない。
JAX 8,449行・ODX 8,442行・Japannext 8,393行の計25,284行がこれだった。

**元の表は書き換えない。** 整えた版を `<元の名前>_整形` として別に足す。
名前や列を変えると仲良し君が読めなくなる。
"""
import sys

import pandas as pd
import pytest

sys.path.insert(0, ".")
from core import twolevel as T          # noqa: E402

# 実物（ODX信用残高）と同じ形。タイトル3行＋2段見出し＋1銘柄2行。
GRID = pd.DataFrame([
    ["銘柄別信用取引残高\nOutstanding margin", None, None, None, None, None, None],
    [None, None, None, None, "(単位：一株、一円)", None, None],
    ["基準日/ As of:", "2026/12/09", None, None, None, None, None],
    ["銘　　柄\nIssue", "コード\nCode", "ISINコード\n ISIN Code", None,
     "合計 Total", None, None],
    [None, None, None, None, "売残高\nOutstanding Sales", "前日比\nDaily Change",
     "買残高\nOutstanding Purchases"],
    ["極　洋", "13010", "JP3257200000", "株数", "0", "0", "200"],
    [None, None, None, "金額", "0", "0", "908977"],
])


class TestCleanLabel:
    @pytest.mark.parametrize("raw,want", [
        ("合計 Total", "合計"),
        ("売残高 Outstanding Sales", "売残高"),
        ("銘　　柄\nIssue", "銘柄"),
        ("ISINコード\n ISIN Code", "ISINコード"),
        ("前日比\nDaily Change", "前日比"),
        ("Outstanding Sales", "OutstandingSales"),   # 英語だけなら残す
        ("", ""),
        (None, ""),
        ("nan", ""),
    ])
    def test_整える(self, raw, want):
        assert T.clean_label(raw) == want

    def test_数字は数字のまま(self):
        assert T.clean_label("13010") == "13010"


class TestFindHeaderRows:
    def test_2段見出しを見つける(self):
        assert T.find_header_rows(GRID) == [3, 4]

    def test_1段なら1行(self):
        df = pd.DataFrame([["コード", "銘柄名", "終値"], ["1301", "極洋", "4599"]])
        assert T.find_header_rows(df) == [0]

    def test_見出しが無ければ空(self):
        df = pd.DataFrame([[1, 2, 3], [4, 5, 6]])
        assert T.find_header_rows(df) == []


class TestBuildNames:
    def test_結合をほどいて右へ伸ばす(self):
        names = T.build_names(GRID, [3, 4])
        assert names[:4] == ["銘柄", "コード", "ISINコード", "列4"]
        assert names[4] == "合計_売残高"
        assert names[5] == "合計_前日比"
        assert names[6] == "合計_買残高"

    def test_同じ名前には番号を振る(self):
        """「合計」が2列に結合されていれば、下の「前日比」は両方に付く。
        同じ名前が2つできるので、2つ目に番号を振って見分けられるようにする。"""
        g = pd.DataFrame([["合計", None], ["前日比", "前日比"]])
        assert T.build_names(g, [0, 1]) == ["合計_前日比", "合計_前日比_2"]

    def test_名無しの列は列Nにする(self):
        g = pd.DataFrame([[None, "名前"], [None, "値"]])
        assert T.build_names(g, [0, 1])[0] == "列1"


class TestUnfold:
    def test_ほどける(self):
        out = T.unfold(GRID)
        assert out is not None
        assert list(out.columns)[:3] == ["銘柄", "コード", "ISINコード"]
        assert "合計_売残高" in out.columns

    def test_見出しより下だけが中身(self):
        out = T.unfold(GRID)
        assert len(out) == 2                      # 極洋の株数と金額
        assert out.iloc[0]["コード"] == "13010"

    def test_元の表を書き換えない(self):
        before = GRID.copy()
        T.unfold(GRID)
        pd.testing.assert_frame_equal(GRID, before)

    def test_空の表はNone(self):
        assert T.unfold(pd.DataFrame()) is None

    def test_1列ならNone(self):
        assert T.unfold(pd.DataFrame([["a"], ["b"]])) is None

    def test_見出しが無ければNone(self):
        assert T.unfold(pd.DataFrame([[1, 2], [3, 4]])) is None

    def test_全部空の列は落とす(self):
        g = pd.DataFrame([["コード", "空", "値"], ["1301", None, "5"]])
        out = T.unfold(g)
        assert "空" not in out.columns


class TestTidyName:
    def test_整形がつく(self):
        assert T.tidy_name("ODX信用残高") == "ODX信用残高_整形"

    def test_31文字に収まる(self):
        assert len(T.tidy_name("あ" * 40)) <= 31

    def test_重複を避ける(self):
        used = {"ODX信用残高_整形"}
        assert T.tidy_name("ODX信用残高", used) != "ODX信用残高_整形"


class TestAddTidySheet:
    def job(self):
        import types
        j = types.SimpleNamespace(logs=[])
        j.log = lambda lv, m: j.logs.append((lv, m))
        return j

    def _xlsx(self, grid):
        import io
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        for row in grid.values.tolist():
            ws.append([None if (v is None or str(v) == "nan") else v for v in row])
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    def test_別シートとして足す(self):
        from core import bulk
        p = {"ODX信用残高": pd.DataFrame([{"0": 1}])}
        assert bulk.add_tidy_sheet(self.job(), p, "ODX信用残高", self._xlsx(GRID))
        assert "ODX信用残高" in p, "元のシートを消していない"
        assert "ODX信用残高_整形" in p

    def test_二重に足さない(self):
        from core import bulk
        raw = self._xlsx(GRID)
        p = {}
        bulk.add_tidy_sheet(self.job(), p, "x", raw)
        assert bulk.add_tidy_sheet(self.job(), p, "x", raw) is False

    def test_CSVには何もしない(self):
        from core import bulk
        p = {}
        assert bulk.add_tidy_sheet(self.job(), p, "x", b"a,b\n1,2\n", ".csv") is False
        assert p == {}

    def test_空のbytesは何もしない(self):
        from core import bulk
        assert bulk.add_tidy_sheet(self.job(), {}, "x", b"") is False

    def test_壊れていても落ちない(self):
        from core import bulk
        j = self.job()
        assert bulk.add_tidy_sheet(j, {}, "x", b"PK\x03\x04broken") is False


class TestToNumber:
    """数値はカンマ付きの文字で来る。そのままだと並べ替えも足し算もできない。"""

    @pytest.mark.parametrize("raw,want", [
        ("1,376,350", 1376350), ("4599.5", 4599.5), ("0", 0),
        ("(1,234)", -1234),               # 括弧は負の数
        ("13010", 13010),
    ])
    def test_数にする(self, raw, want):
        assert T.to_number(raw) == want

    @pytest.mark.parametrize("raw", ["－", "―", "—", "-", "−", "", None, "nan",
                                     "株数", "プライム", "JP3257200000"])
    def test_数でないものはNone(self, raw):
        assert T.to_number(raw) is None

    def test_全角空白は詰める(self):
        assert T.to_number("1,234　") == 1234


class TestIsCodeColumn:
    """値段の列をコードと間違えない。"""

    @pytest.mark.parametrize("n", ["証券コード", "コード", "銘柄コード", "新証券コード",
                                   "localCode", "seccode", "ISINコード", "Symbol"])
    def test_コード列(self, n):
        assert T.is_code_column(n)

    @pytest.mark.parametrize("n", ["MinPriceLimit", "Value (JPY)", "権利行使価格",
                                   "時価総額", "売買代金", "終値", "銘柄名", "出来高"])
    def test_コード列ではない(self, n):
        assert not T.is_code_column(n)


class TestTidyColumns:
    def test_改行のあとの英訳は落とす(self):
        # 2026-12-16 から：日本語の見出しの下の英訳は落とす。日本語どうしの折り返しはつなぐ。
        # 日本語が無ければ今までどおり改行を下線にする
        assert T.tidy_columns(["日付\nDate"]) == ["日付"]
        assert T.tidy_columns(["当日\n建玉残高", "公表日/Publication Date"]) == ["当日建玉残高", "公表日"]
        assert T.tidy_columns(["Open\nPrice"]) == ["Open_Price"]

    def test_全角は半角にそろえる(self):
        assert T.tidy_columns(["始値（円）", "ＮＴＴ"]) == ["始値(円)", "NTT"]

    def test_前後の空白を落とす(self):
        assert T.tidy_columns(["　前日比 "]) == ["前日比"]

    def test_同じ名前には番号(self):
        assert T.tidy_columns(["前日比", "前日比", "前日比"]) == \
            ["前日比", "前日比_2", "前日比_3"]

    def test_空なら列(self):
        assert T.tidy_columns([""]) == ["列"]


class TestUnfoldTypes:
    def test_コードは文字のまま(self):
        """数にすると先頭の0が消える。"""
        g = pd.DataFrame([
            ["コード", "合計", None],
            [None, "売残高", "買残高"],
            ["01010", "1,234", "5,678"],
        ])
        out = T.unfold(g)
        assert out["コード"].iloc[0] == "01010"

    def test_数の列は数にする(self):
        g = pd.DataFrame([
            ["コード", "合計", None],
            [None, "売残高", "買残高"],
            ["1301", "1,234", "5,678"],
            ["1332", "2,345", "6,789"],
            ["1333", "3,456", "7,890"],
        ])
        out = T.unfold(g)
        assert out["合計_売残高"].iloc[0] == 1234
        assert str(out["合計_売残高"].dtype).startswith(("int", "float"))


class TestHeaderLost:
    @pytest.mark.parametrize("cols,lost", [
        (["0", "1", "2"], True),
        ([0, 1, 2], True),
        (["Unnamed: 0", "Unnamed: 1"], True),
        (["col_1", "col_2"], True),
        (["_シート", "0", "1", "2", "3"], True),      # 1つだけ名前がある形
        (["コード", "銘柄名", "終値"], False),
        (["コード", "0", "終値"], False),             # 1つ番号でも見出しは生きている
    ])
    def test_見出しを失っているか(self, cols, lost):
        assert T.header_lost(cols) is lost

    def test_空なら偽(self):
        assert T.header_lost([]) is False


class TestNeedsTidy:
    @pytest.mark.parametrize("cols,word", [
        (["日付\nDate", "終値"], "改行"),
        (["始値（円）", "売買高(株)"], "混在"),
        ([" 終値", "始値"], "空白"),
        (["前日比", "前日比"], "同じ名前"),
        (["0", "1", "2"], "見出しが取れていない"),
    ])
    def test_理由を返す(self, cols, word):
        assert word in T.needs_tidy(cols)

    @pytest.mark.parametrize("cols", [
        ["証券コード", "銘柄名", "終値"],
        ["Code", "Name", "Close"],
        [],
    ])
    def test_きれいなら空(self, cols):
        assert T.needs_tidy(cols) == ""


class TestTidyFrame:
    def test_列名をそろえる(self):
        df = pd.DataFrame({"日付\nDate": ["2026-12-11"], "始値（円）": ["4,599"]})
        out = T.tidy_frame(df)
        assert list(out.columns) == ["日付", "始値(円)"]

    def test_見出しが番号なら中から見つける(self):
        """PDFから読んだ表は見出し行が中身に紛れている。"""
        df = pd.DataFrame([["銘柄コード", "銘柄名", "終値"],
                           ["1301", "極洋", "4,599"],
                           ["1332", "ニッスイ", "1,134"]],
                          columns=[0, 1, 2])
        out = T.tidy_frame(df)
        assert list(out.columns) == ["銘柄コード", "銘柄名", "終値"]
        assert len(out) == 2

    def test_きれいならNone(self):
        assert T.tidy_frame(pd.DataFrame({"証券コード": ["1301"], "終値": [1]})) is None

    def test_元の表を書き換えない(self):
        df = pd.DataFrame({"始値（円）": ["4,599"], "売買高(株)": ["1"]})
        before = df.copy()
        T.tidy_frame(df)
        pd.testing.assert_frame_equal(df, before)

    def test_ほどけなければNone(self):
        """見出しが見つからない表は無理に作らない。"""
        df = pd.DataFrame([[1, 2], [3, 4]], columns=[0, 1])
        assert T.tidy_frame(df) is None


class TestTidyPayload:
    def job(self):
        import types
        j = types.SimpleNamespace(logs=[])
        j.log = lambda lv, m: j.logs.append(m)
        return j

    def test_整形版を足す(self):
        p = {"x": pd.DataFrame({"始値（円）": ["1,2"], "売買高(株)": ["3"]})}
        assert T.tidy_payload(self.job(), p) == 1
        assert "x_整形" in p and "x" in p

    def test_元のシートは触らない(self):
        orig = pd.DataFrame({"日付\nDate": ["a"], "終値": ["1"]})
        p = {"JAX_全銘柄_デイ": orig}
        T.tidy_payload(self.job(), p)
        assert p["JAX_全銘柄_デイ"] is orig
        assert list(orig.columns) == ["日付\nDate", "終値"]

    def test_きれいな表には足さない(self):
        p = {"x": pd.DataFrame({"証券コード": ["1301"], "終値": [1]})}
        assert T.tidy_payload(self.job(), p) == 0
        assert list(p) == ["x"]

    def test_お知らせの表には足さない(self):
        for col in ("エラー", "結果"):
            p = {"x": pd.DataFrame([{col: "データなし"}])}
            assert T.tidy_payload(self.job(), p) == 0

    def test_整形版が既にあれば足さない(self):
        """2段見出しをほどいた分と二重にならない。"""
        p = {"x": pd.DataFrame({"始値（円）": ["1"], "売買高(株)": ["2"]}),
             "x_整形": pd.DataFrame({"始値(円)": [1]})}
        assert T.tidy_payload(self.job(), p) == 0

    def test_整形版そのものは対象外(self):
        p = {"x_整形": pd.DataFrame({"始値（円）": ["1"], "売買高(株)": ["2"]})}
        assert T.tidy_payload(self.job(), p) == 0

    def test_上限で止まる(self):
        p = {f"s{i}": pd.DataFrame({"始値（円）": ["1"], "売買高(株)": ["2"]})
             for i in range(10)}
        assert T.tidy_payload(self.job(), p, limit=3) == 3

    def test_空なら0(self):
        assert T.tidy_payload(self.job(), {}) == 0
        assert T.tidy_payload(self.job(), None) == 0

    def test_理由をログに書く(self):
        j = self.job()
        T.tidy_payload(j, {"x": pd.DataFrame({"日付\nDate": ["a"], "終値": ["1"]})})
        assert "改行" in j.logs[0]


# ── 2026-12-15 の台帳の「気になる点」から ────────────────────────────────
import pandas as _pd
from core import twolevel as _T


def test_名前の無い列が1つでも整形版を足して列番号の名前にする():
    # 売買代金ランキング（JPX）：Unnamed: 0 / 銘柄 / 売買代金(百万円) / 現在値 / 前日比
    df = _pd.DataFrame([["1", "トヨタ", "1,234", "3,000", "+10"], ["2", "ソニー", "987", "2,500", "-5"],
                        ["3", "任天堂", "800", "9,000", "0"]],
                       columns=["Unnamed: 0", "銘柄", "売買代金(百万円)", "現在値", "前日比"])
    p = {"売買代金ランキング_1": df}
    assert _T.tidy_payload(None, p) == 1
    out = p["売買代金ランキング_1_整形"]
    # 2026-12-16 から、名前の無い列は中身から推す（1・2・3 と並ぶ列は「番号」）。
    # 推せないときは今までどおり「列1」
    assert list(out.columns)[0] == "番号"
    assert list(p["売買代金ランキング_1"].columns)[0] == "Unnamed: 0"      # 元はそのまま


def test_カンマ付きの数は整形版で数にする():
    # 札証_時価総額：数がカンマ付きの文字のまま
    df = _pd.DataFrame({"銘柄名": ["a", "b", "c"], "コード": ["1301", "1332", "1333"],
                        "時価総額": ["1,234,567", "2,000", "30,000"]})
    p = {"札証_時価総額": df}
    assert _T.tidy_payload(None, p) == 1
    out = p["札証_時価総額_整形"]
    assert list(out["時価総額"]) == [1234567, 2000, 30000]
    assert list(out["コード"]) == ["1301", "1332", "1333"]                 # コードは数にしない
    assert list(df["時価総額"]) == ["1,234,567", "2,000", "30,000"]        # 元はそのまま


def test_全行が空の列は整形版からだけ外す():
    df = _pd.DataFrame({"銘柄名": ["a", "b"], "事象": ["", ""], "区分": ["x", "y"]})
    p = {"月報16": df}
    assert _T.tidy_payload(None, p) == 1
    assert list(p["月報16_整形"].columns) == ["銘柄名", "区分"]
    assert list(df.columns) == ["銘柄名", "事象", "区分"]


def test_きれいな表には整形版を足さない():
    df = _pd.DataFrame({"銘柄名": ["a", "b", "c"], "終値": [1, 2, 3]})
    p = {"きれい": df}
    assert _T.tidy_payload(None, p) == 0


def test_整形版は60枚を超えても足す():
    p = {f"表{i}": _pd.DataFrame({"Unnamed: 0": ["1", "2"], "銘柄": ["a", "b"]}) for i in range(100)}
    assert _T.tidy_payload(None, p) == 100


def test_番号だけの列名も名前の無い列として整形版で名前を付ける():
    df = _pd.DataFrame([["TOPIX", "1,234"], ["JPX150", "2,345"], ["N400", "3,456"]], columns=[0, "指数値"])
    p = {"指数_TOPIX_2": df}
    assert _T.tidy_payload(None, p) == 1
    assert list(p["指数_TOPIX_2_整形"].columns) == ["列1", "指数値"]


def test_年の見出しは名前として残す():
    assert _T.tidy_columns(["区分", "2024", "2025"]) == ["区分", "2024", "2025"]


def test_年の見出しと複数シートを積んだ表をほどく():
    # 福証の株式分布状況（2026-12-15）：シートごとに「年度 / 2022 / / 2023 /」の見出しがある
    rows = []
    for sheet in ("全社 All", "プライム"):
        rows += [[sheet, "1-5 地方別単元株主数", None, None, None, None],
                 [sheet, None, None, None, None, "人, %"],
                 [sheet, "年度 Survey Year", "2022.0", None, "2023.0", None],
                 [sheet, "合 計", "71,401,186", "100.0", "76,092,201", "100.0"],
                 [sheet, "北海道", "1,303,428", "1.8", "1,416,187", "1.9"]]
    df = _pd.DataFrame(rows, columns=["_シート", "0", "1", "2", "3", "4"])
    out = _T.tidy_frame(df)
    assert out is not None
    # 値の右の名前の無い列は、中身が 0〜100 の小数なら「<左の列>_%」（2026-12-16）
    assert list(out.columns)[:4] == ["_シート", "年度", "2022", "2022_%"]
    assert out["_シート"].tolist() == ["全社 All", "全社 All", "プライム", "プライム"]
    assert out.iloc[0]["2022"] == 71401186


def test_欠損の記号が多い列も数にする():
    df = _pd.DataFrame({"区分": list("abcdef"), "件数": ["1,234", "-", "－", "56", "7", "-"],
                        "千株": ["-", "-", "7,000", "8", "9", "1,000"]})
    cols = _T.numeric_columns(df)
    assert "件数" in cols and "千株" in cols

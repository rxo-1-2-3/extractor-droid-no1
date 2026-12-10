"""JAXの株式相場表（銘柄別の四本値）。

夜間の約定値はこのPDFにしかない（`/api/web/instruments/.../list/csv/` は
基準値段と制限値幅だけ）。実物の行で解析を固定する。
"""
import re

import pytest

from core import jaxquote as J


class TestUrl:
    def test_日付を入れる(self):
        assert J.url_for("20261209").endswith("ohlc-report-20261209.pdf")
        assert J.url_for("2026-12-09").endswith("ohlc-report-20261209.pdf")

    def test_公式のfilesの下(self):
        u = J.url_for("20261209")
        assert u.startswith("https://www.japanalternativex.co.jp/files/daily_quotes_reports/")

    def test_Refererを付ける(self):
        # 付けないと403。以前「アクセス制限」と判断して見送った原因
        h = J.headers()
        assert h.get("Referer", "").endswith("/ja/market-info")


class TestParseLine:
    # 実物の行（2026-12-09 の相場表より）
    DAY_ONLY = ("株券 建設業 1721 コムシスホールディングス - - - - "
                "5,509.1 5,586.9 5,489 5,571.9 6,000 33,289,280")
    WITH_NIGHT = ("株券 建設業 1911 住友林業 1,087 1,087 1,087 1,087 "
                  "1,075 1,097 1,074.6 1,093.5 224,400 244,419,870")
    SPACED_NAME = ("投資信託の受益証券 - 1631 ＮＥＸＴ ＦＵＮＤＳ 銀行（ＴＯＰＩＸ-１７）上場投信 "
                   "- - - - 36,665 36,695 36,245 36,245 29 1,054,665")
    ALNUM_CODE = ("株券 サービス業 338A ＺｅｎｍｕＴｅｃｈ - - - - "
                  "1,200 1,250 1,190 1,240 5,000 6,150,000")
    SUBTOTAL = "株券 小計 16,947,460 714,354,678,380 714,371,625,840"
    HEADER = "上場株券等の種類等 産業部門 コード 銘柄名 （株、口） 総売買代金"

    def test_昼だけの行(self):
        r = J.parse_line(self.DAY_ONLY)
        assert r["コード"] == "1721" and r["銘柄名"] == "コムシスホールディングス"
        assert r["種類"] == "株券" and r["産業部門"] == "建設業"
        assert r["夜_終値"] is None
        assert r["昼_始値"] == 5509.1 and r["昼_終値"] == 5571.9
        assert r["総売買数量"] == 6000 and r["総売買代金"] == 33289280

    def test_夜間に約定した行(self):
        r = J.parse_line(self.WITH_NIGHT)
        assert r["夜_始値"] == r["夜_終値"] == 1087
        assert r["昼_終値"] == 1093.5

    def test_銘柄名に空白が入る(self):
        r = J.parse_line(self.SPACED_NAME)
        assert r["コード"] == "1631"
        assert r["銘柄名"].startswith("ＮＥＸＴ ＦＵＮＤＳ")
        assert r["種類"] == "投資信託の受益証券"
        assert r["総売買数量"] == 29

    def test_英字が入るコード(self):
        r = J.parse_line(self.ALNUM_CODE)
        assert r["コード"] == "338A" and r["銘柄名"] == "ＺｅｎｍｕＴｅｃｈ"

    def test_小計行と見出し行は拾わない(self):
        assert J.parse_line(self.SUBTOTAL) is None
        assert J.parse_line(self.HEADER) is None

    def test_空や短い行(self):
        for bad in ("", "   ", None, "株券 建設業 1721 なまえ 1,000"):
            assert J.parse_line(bad) is None

    def test_列がそろっている(self):
        r = J.parse_line(self.WITH_NIGHT)
        assert list(r.keys()) == list(J.COLUMNS)

    def test_ハイフンはNoneで0にしない(self):
        # 0円で約定したことにすると予想が狂う
        r = J.parse_line(self.DAY_ONLY)
        for k in ("夜_始値", "夜_高値", "夜_安値", "夜_終値"):
            assert r[k] is None, f"{k} が {r[k]}"


class TestUndouble:
    def test_重なった文字をほどく(self):
        assert J._undouble("22002266年年1122⽉⽉99⽇⽇") == "2026年12⽉9⽇"

    def test_普通の文字列は変えない(self):
        assert J._undouble("2026年12月9日") == "2026年12月9日"

    def test_空でも落ちない(self):
        assert J._undouble("") == "" and J._undouble(None) == ""


class TestFrame:
    def test_空でも列は出る(self):
        df = J.to_frame([])
        assert list(df.columns) == list(J.COLUMNS)
        assert df.empty

    def test_行を表にする(self):
        rows = [J.parse_line(TestParseLine.WITH_NIGHT),
                J.parse_line(TestParseLine.DAY_ONLY)]
        df = J.to_frame(rows)
        assert len(df) == 2 and list(df.columns) == list(J.COLUMNS)


class TestWiring:
    def test_項目選択に出る(self):
        from core.bulk import MODE_ITEMS
        assert J.SHEET in MODE_ITEMS["jax"]

    def test_形式カタログに出る(self):
        from core import formats
        assert formats.catalog()["jax"].get(J.SHEET) == {"pdf"}

    def test_シート名が31字に収まる(self):
        from core.utils import safe_sheet_name
        name = f"{J.SHEET}_2026-12-09"
        assert len(safe_sheet_name(name)) <= 31

    def test_選択から外れていれば取らない(self):
        import types
        job = types.SimpleNamespace(mode="jax", opts={"include": ["JAX_全銘柄_デイ"]},
                                    log=lambda *_a: None)
        payload = {}
        assert J.fetch(job, payload) == 0
        assert payload == {}


class TestRealPdf:
    """現物のPDFがあるときだけ動かす（保存済みの原本を使う）。"""

    def _raw(self):
        import glob
        import pathlib
        from core.settings import RAW_DIR
        hits = sorted(glob.glob(str(pathlib.Path(RAW_DIR) / "**"
                                    / "jax_株式相場表_*.pdf"), recursive=True))
        if not hits:
            pytest.skip("保存済みの株式相場表が無い（jax モードを一度流すと動く）")
        return pathlib.Path(hits[-1]).read_bytes()

    def test_合計が公表値と一致する(self):
        import re

        import pdfplumber
        raw = self._raw()
        df = J.to_frame(J.parse_pdf(raw))
        assert len(df) > 1000, f"{len(df)}銘柄しか取れていない"
        import io
        with pdfplumber.open(io.BytesIO(raw)) as pdf:
            head = pdf.pages[0].extract_text() or ""
        m = re.search(r"計\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)", head)
        assert m, "表紙の合計行が読めない"
        published = float(m.group(3).replace(",", ""))
        got = df["総売買代金"].dropna().astype(float).sum()
        assert abs(got - published) < 1, f"合計が合わない 計算{got} 公表{published}"

    def test_コードが重複しない(self):
        df = J.to_frame(J.parse_pdf(self._raw()))
        assert df["コード"].nunique() == len(df)

    def test_表紙の日付が読める(self):
        assert re.match(r"\d{4}-\d{2}-\d{2}", J.report_date(self._raw()) or "")


"""まとめ（横結合・時系列・信用残・PTS）の見直し（2026-12-12）。"""
import io
import threading

import pandas as pd
import pytest

from core import merge, store


class _Job:
    def __init__(self):
        self.logs, self.rows = [], 0
        self.stop_flag = threading.Event()
        self.opts = {}

    def log(self, lv, msg):
        self.logs.append((lv, msg))


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "db.sqlite"))
    from core import lendstore
    monkeypatch.setattr(lendstore, "DB_PATH", str(tmp_path / "lend.sqlite"))
    store.init_db()
    return tmp_path


def _reg(path, source, sheet, on):
    store.register_bulk_file(source, sheet, str(path), 0, on)


def _csv(path, rows):
    pd.DataFrame(rows).to_csv(path, index=False, header=False, encoding="cp932")
    return path


class TestLatestFiles:
    def test_取った日が違っても全部のソースを使う(self, db):
        a = _csv(db / "a.csv", [["コード", "終値"], ["1301", "100"]])
        b = _csv(db / "b.csv", [["コード", "PTS"], ["1301", "101"]])
        _reg(a, "jpx", "相場", "2026-12-11")
        _reg(b, "pts", "相場情報_昼", "2026-12-12")
        out = merge.build_master(_Job())["マスター"]
        assert {"J_終値", "P_PTS"} <= set(out.columns)

    def test_日付入りのシートは一番新しい日だけ(self, db):
        old = _csv(db / "o.csv", [["コード", "値"], ["1301", "1"]])
        new = _csv(db / "n.csv", [["コード", "値"], ["1301", "2"]])
        _reg(old, "pts", "Japannext_2026-12-10_FSA四本値_昼", "2026-12-10")
        _reg(new, "pts", "Japannext_2026-12-11_FSA四本値_昼", "2026-12-11")
        recs = store.bulk_files_latest()
        assert [r["path"] for r in recs] == [str(new)]

    def test_基準日までのものを使う(self, db):
        a = _csv(db / "a.csv", [["コード", "v"], ["1301", "1"]])
        b = _csv(db / "b.csv", [["コード", "v"], ["1301", "2"]])
        _reg(a, "jpx", "表", "2026-12-10")
        _reg(b, "jpx", "表", "2026-12-12")
        assert store.bulk_files_latest("2026-12-11")[0]["path"] == str(a)


class TestFrames:
    def test_全シートを読む(self, tmp_path):
        p = tmp_path / "x.xlsx"
        with pd.ExcelWriter(p) as w:
            pd.DataFrame([["概算"]]).to_excel(w, sheet_name="概算表", index=False, header=False)
            pd.DataFrame([["コード", "終値"], ["1301", "1"]]).to_excel(
                w, sheet_name="株券", index=False, header=False)
        assert len(merge._read_bulk_file(str(p))) == 2

    def test_2段見出しと英語の訳(self):
        df = pd.DataFrame([
            ["銘柄 Issue", "コード\nCode", "合計 Total", None, None],
            [None, None, "売残高\nOutstanding", "前日比\nDaily Change", "上場比\nRatio"],
            ["極洋", "13010", "100", "5", "0.1"],
        ])
        out = merge._normalize_frame(df, "O")
        assert {"O_合計_売残高", "O_合計_前日比", "O_合計_上場比"} <= set(out.columns)
        assert out.iloc[0]["証券コード"] == "1301"

    def test_株数と金額の2行を1行にする(self):
        df = pd.DataFrame([
            ["銘柄", "コード", "区分", "買残高"],
            ["極洋", "13010", "株数 Shs.", "200"],
            [None, None, "金額 Val.", "909224"],
            ["ＶＩＳ", "130A0", "株数 Shs.", "2500"],
            [None, None, "金額 Val.", "641486"],
        ])
        out = merge._normalize_frame(df, "O").set_index("証券コード")
        assert out.loc["1301", "O_買残高_株数"] == "200"
        assert out.loc["1301", "O_買残高_金額"] == "909224"
        assert out.loc["130A", "O_買残高_金額"] == "641486"

    def test_英字入りのコードのチェック桁を落とす(self):
        assert merge._canon_code("130A0") == "130A"
        assert merge._canon_code("13010") == "1301"
        assert merge._canon_code("130A") == "130A"

    def test_本物の5桁コードは切らない(self):
        # 優先株・種類株。切ると普通株（2593・9434）とぶつかる
        for c in ("25935", "94345", "94346", "92015", "50765", "75505"):
            assert merge._canon_code(c) == c

    def test_JPXマスターで優先株と普通株がぶつからない(self):
        from core import bulk
        df = pd.DataFrame([["コード", "終値"], ["2593", "4000"], ["25935", "1000"],
                           ["9434", "200"], ["94345", "100"]])
        class J:
            def log(self, *a):
                pass
        out = bulk._merge_by_code(J(), {"日報_株式相場表": df, "別の表": df.copy()})[0]
        assert out is not None
        assert {"2593", "25935", "9434", "94345"} <= set(out["証券コード"])

    def test_1銘柄に何行もある表は入れない(self):
        rows = [["コード", "担保", "残高"]] + [[f"{1300 + i}0", k, "1"]
                                          for i in range(50) for k in ("有担保", "無担保")]
        qa = merge._QA()
        assert merge._normalize_frame(pd.DataFrame(rows), "S", qa=qa) is None
        assert any("複数行" in i["種別"] for i in qa.items)

    def test_銘柄だけの行よりコードのある行を見出しにする(self):
        df = pd.DataFrame([["銘柄 Issue", None, None],
                           [None, "銘柄種別", "コード"],
                           [None, "制", "45860"]])
        out = merge._normalize_frame(df, "O")
        assert out is not None and out.iloc[0]["証券コード"] == "4586"


class TestSources:
    def test_知らないソースを先頭1文字にしない(self):
        assert merge._initial("jpts") == "P"
        assert merge._initial("jscc") != "J" and merge._initial("jasdec") != "J"
        assert merge._initial("なにか") == "なにか"

    def test_PTSまとめにJapannext詳細も入る(self):
        assert "jpts" in merge._PTS_SOURCES

    def test_信用残まとめに選定銘柄の一覧は入れない(self):
        assert merge._MARGIN_EXCLUDE.search("制度信用貸借_選定銘柄一覧")
        assert not merge._MARGIN_EXCLUDE.search("個別銘柄信用取引残高表")

    def test_株価はJPXかYahooかを残す(self):
        rows = [{"code": "1301", "date": "2026-12-11", "close": 100, "source": "J"},
                {"code": "7203", "date": "2026-12-11", "close": 200, "source": "Y"}]
        f = merge._db_frame(rows, merge.PRICE_INITIAL, "株価").set_index("証券コード")
        assert f.loc["1301", "株価_出所"] == "JPX" and f.loc["7203", "株価_出所"] == "Yahoo"
        assert "Y_close" not in f.columns

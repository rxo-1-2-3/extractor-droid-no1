# -*- coding: utf-8 -*-
"""監査で挙がった事故を、実際の処理に通して起きないようにする。

・横結合の `#2` を出所名に変える（どちらの板の値か分かるようにする）
・値幅が東証のものか2倍のものかを記録し、東証ルールの正解列を足す
・セッション名の末尾スペース（'DAY '）を吸収する
・名前違い・中身同じ（jaxナイト＝デイ、jsda債券関係の日付無視）を見つける
・中の日付が取得日と違うときに知らせる
"""

import types

import pandas as pd
import pytest

from core import bulk, merge


class FakeJob:
    def __init__(self):
        self.logs = []
        self.rows = 0

    def log(self, level, msg):
        self.logs.append((level, msg))

    def text(self):
        return "\n".join(m for _, m in self.logs)


class TestMergeSuffix:
    def test_衝突列に出所名が付く(self):
        a = pd.DataFrame({"証券コード": ["1301"], "P_Upper Price Limit": [5930]})
        b = pd.DataFrame({"証券コード": ["1301"], "P_Upper Price Limit": [5245]})
        qa = merge._QA()
        out = merge._merge_keep(a, b, ["証券コード"], "P:銘柄ディレクトリ_夜#0", qa)
        assert "P_Upper Price Limit_銘柄ディレクトリ_夜" in out.columns
        assert "P_Upper Price Limit#2" not in out.columns

    def test_出所が分からないときは従来どおり(self):
        a = pd.DataFrame({"証券コード": ["1301"], "値": [1]})
        b = pd.DataFrame({"証券コード": ["1301"], "値": [2]})
        out = merge._merge_keep(a, b, ["証券コード"], "", merge._QA())
        assert "値#2" in out.columns

    def test_同じ出所が2回来ても列が消えない(self):
        a = pd.DataFrame({"証券コード": ["1301"], "値": [1]})
        b = pd.DataFrame({"証券コード": ["1301"], "値": [2]})
        c = pd.DataFrame({"証券コード": ["1301"], "値": [3]})
        qa = merge._QA()
        out = merge._merge_keep(a, b, ["証券コード"], "P:同じ名前", qa)
        out = merge._merge_keep(out, c, ["証券コード"], "P:同じ名前", qa)
        assert len([c for c in out.columns if c.startswith("値")]) == 3

    def test_名札の記号を落とす(self):
        assert merge._suffix_from_tag("P:銘柄ディレクトリ_昼U#0") == "銘柄ディレクトリ_昼U"
        assert merge._suffix_from_tag("Y:株価") == "株価"
        assert merge._suffix_from_tag("") == ""

    def test_列は捨てずに品質レポートに残る(self):
        a = pd.DataFrame({"証券コード": ["1301"], "値": [1]})
        b = pd.DataFrame({"証券コード": ["1301"], "値": [2]})
        qa = merge._QA()
        merge._merge_keep(a, b, ["証券コード"], "P:夜", qa)
        kinds = [i["種別"] for i in qa.items]
        assert "結合時の列衝突を保持" in kinds


class TestPriceLimitAudit:
    def _master(self, upper, lower):
        return pd.DataFrame({"証券コード": ["1301"], "P_Base Price": [4530],
                             "P_Upper Price Limit": [upper],
                             "P_Lower Price Limit": [lower]})

    def test_2倍の列を警告する(self):
        job, qa = FakeJob(), merge._QA()
        merge._audit_price_limits(self._master(5930, 3130), qa, job)
        assert "東証の約2倍" in job.text()
        assert any(i["種別"] == "値幅の出どころ" for i in qa.items)

    def test_東証どおりなら警告しない(self):
        job, qa = FakeJob(), merge._QA()
        merge._audit_price_limits(self._master(5230, 3830), qa, job)
        assert "東証の約2倍" not in job.text()
        assert any(i["詳細"] == "東証どおり" for i in qa.items)

    def test_東証ルールの正解列が足される(self):
        m = self._master(5930, 3130)
        merge._audit_price_limits(m, merge._QA(), FakeJob())
        assert m.loc[0, "東証ストップ高"] == 5230
        assert m.loc[0, "東証ストップ安"] == 3830
        assert m.loc[0, "東証値幅"] == 700

    def test_元の列は消さない(self):
        m = self._master(5930, 3130)
        merge._audit_price_limits(m, merge._QA(), FakeJob())
        assert m.loc[0, "P_Upper Price Limit"] == 5930

    def test_基準値段の列が無ければ何もしない(self):
        m = pd.DataFrame({"証券コード": ["1301"], "値": [1]})
        qa = merge._QA()
        merge._audit_price_limits(m, qa, FakeJob())
        assert list(m.columns) == ["証券コード", "値"] and qa.items == []


class TestTidyMaster:
    def test_四本値が1系統になる(self):
        m = pd.DataFrame({"証券コード": ["1301", "1332"],
                          "Y_始値": [100, None], "Y_open": [None, 200]})
        job, qa = FakeJob(), merge._QA()
        out = merge._tidy_master(m, qa, job, "時系列マスター")
        assert "Y_open" not in out.columns
        assert out["Y_始値"].tolist() == [100, 200]
        assert "四本値の列名を統合" in job.text()

    def test_業種名が揃う(self):
        m = pd.DataFrame({"証券コード": ["1301", "1332"],
                          "33業種": ["ガラス土石製品", "ガラス・土石製品"]})
        job, qa = FakeJob(), merge._QA()
        out = merge._tidy_master(m, qa, job, "マスター")
        assert out["33業種"].nunique() == 1
        assert out.loc[0, "33業種"] == "ガラス・土石製品"
        assert any(i["種別"] == "業種名の表記を統一" for i in qa.items)

    def test_直すものが無ければ素通り(self):
        m = pd.DataFrame({"証券コード": ["1301"], "値": [1]})
        job = FakeJob()
        out = merge._tidy_master(m, merge._QA(), job, "マスター")
        assert list(out.columns) == ["証券コード", "値"] and job.logs == []


class TestJptsSession:
    def test_末尾スペースを吸収してセッション列を足す(self):
        df = pd.DataFrame({"Group": ["DAY ", "DAYU"], "x": [1, 2]})
        out = bulk._jpts_fix_session(df)
        assert out["Group"].tolist() == ["DAY", "DAYU"]
        assert out["セッション"].tolist()[1].startswith("U-Market")

    def test_CSV側のMarket列も通る(self):
        out = bulk._jpts_fix_session(pd.DataFrame({"Market": ["NGHT"], "x": [1]}))
        assert out["セッション"].tolist() == ["夜間（ナイト）"]

    def test_入れ子の列名でも見つける(self):
        out = bulk._jpts_fix_session(pd.DataFrame({"Orderbook.Group": ["DAY "]}))
        assert out["Orderbook.Group"].tolist() == ["DAY"]

    def test_セッション列が無ければそのまま(self):
        df = pd.DataFrame({"x": [1]})
        assert bulk._jpts_fix_session(df) is df

    def test_既にセッション列があれば足さない(self):
        df = pd.DataFrame({"Market": ["DAY "], "セッション": ["手で入れた値"]})
        out = bulk._jpts_fix_session(df)
        assert out["セッション"].tolist() == ["手で入れた値"]


class TestRenamedSheets:
    def test_旧名で保存された選択も効く(self):
        job = types.SimpleNamespace(opts={"include": ["銘柄ディレクトリ_昼U"]})
        assert bulk._included(job, "銘柄ディレクトリ_Uマーケット昼") is True

    def test_新名でも効く(self):
        job = types.SimpleNamespace(opts={"include": ["銘柄ディレクトリ_Uマーケット昼"]})
        assert bulk._included(job, "銘柄ディレクトリ_Uマーケット昼") is True

    def test_選んでいないものは通さない(self):
        job = types.SimpleNamespace(opts={"include": ["ほかの表"]})
        assert bulk._included(job, "銘柄ディレクトリ_Uマーケット昼") is False

    def test_選択なしなら全部通す(self):
        job = types.SimpleNamespace(opts={})
        assert bulk._included(job, "なんでも") is True

    def test_Uマーケットが名前に出ている(self):
        names = [n for n, _ in bulk.JPTS_CSV]
        assert "銘柄ディレクトリ_Uマーケット昼" in names
        assert "銘柄ディレクトリ_昼U" not in names


class TestSameContent:
    def test_中身が同じなら知らせる(self):
        job = FakeJob()
        bulk._same_content_warning(job, "JAX_全銘柄_デイ", "abc123")
        bulk._same_content_warning(job, "JAX_全銘柄_ナイト", "abc123")
        assert "中身が同一" in job.text()
        assert "JAX_全銘柄_デイ" in job.text()

    def test_同じ表の取り直しでは知らせない(self):
        job = FakeJob()
        bulk._same_content_warning(job, "同じ表", "abc")
        bulk._same_content_warning(job, "同じ表", "abc")
        assert job.logs == []

    def test_中身が違えば何も言わない(self):
        job = FakeJob()
        bulk._same_content_warning(job, "A", "aaa")
        bulk._same_content_warning(job, "B", "bbb")
        assert job.logs == []

    def test_jobが無くても落ちない(self):
        bulk._same_content_warning(None, "A", "aaa")


class TestInternalDate:
    def test_中の日付が違えば知らせる(self):
        job = FakeJob()
        df = pd.DataFrame({"Date": ["2026-11-20"], "x": [1]})
        got = bulk._note_internal_date(job, "市場シェア別", df, expect="2026-12-07")
        assert got == "2026-11-20"
        assert "中の日付は 2026-11-20" in job.text()

    def test_同じ日付なら黙っている(self):
        job = FakeJob()
        df = pd.DataFrame({"日付": ["2026-12-07"]})
        bulk._note_internal_date(job, "歩み値", df, expect="2026-12-07")
        assert job.logs == []

    def test_日付列が無ければNone(self):
        job = FakeJob()
        assert bulk._note_internal_date(job, "x", pd.DataFrame({"a": [1]})) is None
        assert job.logs == []

    def test_空の表で落ちない(self):
        assert bulk._note_internal_date(FakeJob(), "x", pd.DataFrame()) is None
        assert bulk._note_internal_date(FakeJob(), "x", None) is None

    def test_複数日あれば新しい方を見る(self):
        job = FakeJob()
        df = pd.DataFrame({"Date": ["2026-12-04", "2026-12-07"]})
        assert bulk._note_internal_date(job, "x", df, expect="2026-12-07") == "2026-12-07"


class TestRawFileName:
    def test_二重拡張子で保存しない(self, tmp_path, monkeypatch):
        import core.bulk as b
        monkeypatch.setattr(b, "RAW_DIR", str(tmp_path))
        monkeypatch.setattr(b.store, "register_bulk_file", lambda *a, **k: None)
        path = b._save_raw("jpx", "指数_topixyear_j.xls", ".xls", b"dummy", 0)
        assert path.endswith("jpx_指数_topixyear_j.xls")
        assert ".xls.xls" not in path

    def test_末尾アンダースコアと空白を直す(self, tmp_path, monkeypatch):
        import core.bulk as b
        monkeypatch.setattr(b, "RAW_DIR", str(tmp_path))
        monkeypatch.setattr(b.store, "register_bulk_file", lambda *a, **k: None)
        path = b._save_raw("pts", "マーケットムーバー_", ".csv", b"x", 0)
        assert path.endswith("pts_マーケットムーバー.csv")

    def test_キャッシュが同じ名前で探す(self, tmp_path, monkeypatch):
        # 保存名を整えたのに探す側が旧ルールだと、原本があるのに毎回取りに行く
        import core.bulk as b
        from core import cache
        monkeypatch.setattr(b, "RAW_DIR", str(tmp_path))
        monkeypatch.setattr(cache, "RAW_DIR", str(tmp_path))
        monkeypatch.setattr(b.store, "register_bulk_file", lambda *a, **k: None)
        saved = b._save_raw("JPX株価", "1301.json", ".json", b'{"status":0}', 1)
        assert cache.find("JPX株価", "1301.json", ".json", opts={}) == saved


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))

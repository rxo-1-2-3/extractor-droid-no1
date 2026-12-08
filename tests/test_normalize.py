# -*- coding: utf-8 -*-
"""表記ゆれの吸収（core/normalize.py）と、それを使った直しの固定。

監査で挙がった実例をそのまま検査に落とす。「エラーが出ないのに結果だけ間違う」
類なので、気づけるのはテストだけ。
"""

import pandas as pd
import pytest

from core import normalize as N
from core.utils import clean_file_stem, to_num


class TestSession:
    def test_末尾スペースを吸収する(self):
        # CSVは 'DAY'、JSONは 'DAY '。== 'DAY' で絞るとJSON側が0件になっていた
        assert N.canon_session("DAY ") == "DAY"
        assert N.canon_session(" DAY") == "DAY"
        assert N.canon_session("DAY\t") == "DAY"
        assert N.same_session("DAY ", "DAY")

    def test_大小文字と全角(self):
        assert N.canon_session("dayu") == "DAYU"
        assert N.canon_session("ＮＧＨＴ") == "NGHT"

    def test_空は一致扱いにしない(self):
        assert N.canon_session(None) == ""
        assert not N.same_session("", "")

    def test_Uマーケットは名前で値幅が違うと分かる(self):
        assert "東証の約2倍" in N.session_label("DAYU")
        assert N.session_label("DAY ") == "J-Market 昼"
        assert N.session_label("NGHT") == "夜間（ナイト）"

    def test_知らないセッションはそのまま(self):
        assert N.session_label("XYZ") == "XYZ"


class TestSector:
    def test_中黒の有無を吸収する(self):
        assert N.sector_key("ガラス・土石製品") == N.sector_key("ガラス土石製品")
        assert N.sector_key("石油・石炭製品") == N.sector_key("石油石炭製品")

    def test_末尾の業を吸収する(self):
        assert N.sector_key("倉庫・運輸関連業") == N.sector_key("倉庫運輸関連")
        assert N.sector_key("不動産業") == N.sector_key("不動産")
        assert N.sector_key("小売業") == N.sector_key("小売")

    def test_読点も吸収する(self):
        assert N.sector_key("証券、商品先物取引業") == N.sector_key("証券商品先物取引")

    def test_中黒ありの綴りに寄せる(self):
        table = N.unify_sectors(["ガラス土石製品", "ガラス・土石製品"])
        assert table["ガラス土石製品"] == "ガラス・土石製品"
        assert table["ガラス・土石製品"] == "ガラス・土石製品"

    def test_中黒が無ければ長い方に寄せる(self):
        table = N.unify_sectors(["倉庫運輸関連", "倉庫運輸関連業"])
        assert set(table.values()) == {"倉庫運輸関連業"}

    def test_列の表記が1つに揃う(self):
        s = pd.Series(["ガラス土石製品", "ガラス・土石製品", "鉄鋼", None])
        out = N.unify_sector_column(s)
        assert out.dropna().nunique() == 2         # 35種→33種になるのと同じ理屈
        assert out[0] == "ガラス・土石製品"

    def test_空や欠損で落ちない(self):
        assert N.unify_sectors([None, "", "  "]) == {}
        assert N.sector_key(None) == ""


class TestOhlc:
    def test_英名を和名に直す(self):
        assert N.ohlc_target("open") == "始値"
        assert N.ohlc_target("Y_close") == "終値"
        assert N.ohlc_target("adj_close") == "調整後終値"
        assert N.ohlc_target("始値") == "始値"
        assert N.ohlc_target("証券コード") is None

    def test_空欄が埋まって1列になる(self):
        # 和名1.63% / 英名42.4% で並存し「和名を掴むと98%欠損」だった状態
        df = pd.DataFrame({"証券コード": ["1301", "1332", "1333"],
                           "Y_始値": [100, None, None],
                           "Y_open": [None, 200, 300]})
        out, notes = N.unify_ohlc(df)
        assert list(out.columns) == ["証券コード", "Y_始値"]
        assert out["Y_始値"].tolist() == [100, 200, 300]
        assert any("空欄" in n for n in notes)

    def test_既にある値は書き換えない(self):
        df = pd.DataFrame({"Y_始値": [100], "Y_open": [999]})
        out, _ = N.unify_ohlc(df)
        assert out["Y_始値"].tolist() == [100]

    def test_英名だけなら改名する(self):
        df = pd.DataFrame({"J_open": [1], "J_high": [2]})
        out, notes = N.unify_ohlc(df)
        assert set(out.columns) == {"J_始値", "J_高値"}
        assert len(notes) == 2

    def test_接頭辞が違えば混ぜない(self):
        df = pd.DataFrame({"Y_始値": [100], "J_open": [1]})
        out, _ = N.unify_ohlc(df)
        assert out["Y_始値"].tolist() == [100] and out["J_始値"].tolist() == [1]

    def test_四本値が無ければそのまま(self):
        df = pd.DataFrame({"証券コード": ["1301"]})
        out, notes = N.unify_ohlc(df)
        assert out is df and notes == []


class TestCode:
    def test_英字コードを文字列で保つ(self):
        # 634A 型が混ざる列を int で読むとJOINが静かに0件になる
        for raw in ("634A", " 634a ", "634A\n"):
            assert N.canon_code(raw) == "634A"

    def test_5桁は4桁にする(self):
        assert N.canon_code("13010") == "1301"
        assert N.canon_code(13010) == "1301"

    def test_数値で来ても文字列になる(self):
        assert N.canon_code(1301) == "1301"
        assert isinstance(N.canon_code(1301), str)

    def test_接尾辞を外す(self):
        assert N.canon_code("7203.T") == "7203"

    def test_読めないものは空(self):
        for raw in ("", None, "abc", "12", "ＡＢＣＤＥＦ"):
            assert N.canon_code(raw) == ""

    def test_全角も読む(self):
        assert N.canon_code("１３０１") == "1301"

    def test_列ごと正規化できる(self):
        s = pd.Series([1301, "13010", "634A", None])
        assert N.read_codes(s).tolist() == ["1301", "1301", "634A", ""]


class TestLimitClassify:
    """監査の1301 極洋の実数をそのまま使う。"""

    def test_東証どおりを見分ける(self):
        assert N.classify_limit(4530, 5230, 3830) == "東証どおり"

    def test_2倍を見分ける(self):
        assert N.classify_limit(4530, 5930, 3130) == "東証の約2倍（Uマーケット等）"

    def test_片側だけでも判定する(self):
        assert N.classify_limit(4530, 5230, None) == "東証どおり"
        assert N.classify_limit(4530, None, 3130) == "東証の約2倍（Uマーケット等）"

    def test_基準値段が無ければ判定不能(self):
        assert N.classify_limit(None, 5230, 3830) == "判定不能"
        assert N.classify_limit("", 5230, 3830) == "判定不能"
        assert N.classify_limit(4530, None, None) == "判定不能"

    def test_どちらでもなければ不明(self):
        assert N.classify_limit(4530, 4530 + 123, 4530 - 123) == "不明"

    def test_カンマ付きの文字列も読む(self):
        assert N.classify_limit("4,530", "5,230", "3,830") == "東証どおり"

    def test_東証ルールの正解列を出せる(self):
        got = N.tse_limit_columns(4530)
        assert got == {"東証値幅": 700, "東証ストップ高": 5230, "東証ストップ安": 3830}

    def test_読めない基準値段ではNone(self):
        assert N.tse_limit_columns("—") is None
        assert N.tse_limit_columns(0) is None


class TestToNum:
    def test_全角数字を読む(self):
        # jfut先物で1,607回出ていた。これまでは文字列のまま返り列がobject型になっていた
        assert to_num("１２３，４５６") == 123456
        assert to_num("１．５") == 1.5

    def test_欠損の書き方を全部Noneにする(self):
        for v in ("-", "--", "---", "*", "ー", "なし", "該当なし", "N/A", ""):
            assert to_num(v) is None, v

    def test_会計表記の負数(self):
        assert to_num("△1,200") == -1200
        assert to_num("▲5") == -5

    def test_これまでの挙動を変えない(self):
        assert to_num("1,234") == 1234
        assert to_num("2.5倍") == 2.5
        assert to_num("1,234億円") == 123400000000
        assert to_num(5) == 5
        assert to_num("0") == 0
        assert to_num(None) is None

    def test_数値でないものは捨てない(self):
        assert to_num("プライム") == "プライム"


class TestFileStem:
    def test_二重拡張子を直す(self):
        assert clean_file_stem("jpx_指数_topixyear_j.xls", ".xls") == "jpx_指数_topixyear_j"
        assert clean_file_stem("fse_分布_1-1.xlsx", ".xlsx") == "fse_分布_1-1"

    def test_何重でも剥がす(self):
        assert clean_file_stem("a.xls.xls", ".xls") == "a"

    def test_元名の_csv残留を落とす(self):
        assert clean_file_stem("jsda_日次 債券関係（2026_12_03）_csv", ".csv") \
            == "jsda_日次_債券関係（2026_12_03）"

    def test_末尾アンダースコアを落とす(self):
        assert clean_file_stem("pts_マーケットムーバー_", ".csv") == "pts_マーケットムーバー"

    def test_空白をアンダースコアにする(self):
        assert clean_file_stem("odx_市況 概況　2026", ".csv") == "odx_市況_概況_2026"

    def test_閉じていない括弧を落とす(self):
        assert clean_file_stem("jpx_東証指数算出要領（JPXスタートアップ急成長10", ".pdf") \
            == "jpx_東証指数算出要領"

    def test_閉じている括弧は残す(self):
        assert clean_file_stem("jpx_要領（抜粋）", ".pdf") == "jpx_要領（抜粋）"

    def test_使えない文字を置き換える(self):
        assert clean_file_stem("a/b:c*d", ".csv") == "a_b_c_d"

    def test_普通の名前は変えない(self):
        for name in ("jax_全銘柄_デイ", "銘柄ディレクトリ_夜", "JPX株価_1301"):
            assert clean_file_stem(name, ".csv") == name

    def test_空なら既定名(self):
        assert clean_file_stem("", ".csv") == "data"
        assert clean_file_stem("___", ".csv") == "data"


class TestCodeColumns:
    def test_別名のコード列を見つける(self):
        for name in ("証券コード", "seccode", "銘柄コード", "TTCODE", "code"):
            df = pd.DataFrame({name: ["1301"], "値": [1]})
            assert N.code_columns(df) == [name]

    def test_intで来てもstrに直す(self):
        df = pd.DataFrame({"seccode": [1301, 13010], "値": [1, 2]})
        out, fixed = N.fix_code_columns(df)
        assert out["seccode"].tolist() == ["1301", "1301"]
        assert fixed == ["seccode"]

    def test_証券コード列を足す(self):
        df = pd.DataFrame({"seccode": ["634A"]})
        out, _ = N.fix_code_columns(df)
        assert list(out.columns)[0] == "証券コード"
        assert out["証券コード"].tolist() == ["634A"]

    def test_既に証券コードがあれば足さない(self):
        df = pd.DataFrame({"証券コード": ["1301"], "seccode": ["13010"]})
        out, _ = N.fix_code_columns(df)
        assert list(out.columns) == ["証券コード", "seccode"]

    def test_足さない指定もできる(self):
        df = pd.DataFrame({"seccode": ["1301"]})
        out, _ = N.fix_code_columns(df, add_canonical=False)
        assert list(out.columns) == ["seccode"]

    def test_コード列が無ければそのまま(self):
        df = pd.DataFrame({"値": [1]})
        out, fixed = N.fix_code_columns(df)
        assert out is df and fixed == []


class TestOutputPrefix:
    def test_既定は従来どおり(self):
        from core import exporter
        from core.settings import OUTPUT_PREFIX
        assert exporter._prefix() == OUTPUT_PREFIX

    def test_設定で変えられる(self, monkeypatch):
        from core import exporter
        monkeypatch.setattr(exporter, "load_settings",
                            lambda: {"output_prefix": "抽出ロイド君1号"})
        assert exporter._prefix() == "抽出ロイド君1号"

    def test_変な名前は整えてから使う(self, monkeypatch):
        from core import exporter
        monkeypatch.setattr(exporter, "load_settings",
                            lambda: {"output_prefix": "a/b c_"})
        assert exporter._prefix() == "a_b_c"

    def test_空なら既定に戻る(self, monkeypatch):
        from core import exporter
        from core.settings import OUTPUT_PREFIX
        monkeypatch.setattr(exporter, "load_settings", lambda: {"output_prefix": "   "})
        assert exporter._prefix() == OUTPUT_PREFIX


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))

"""全抽出先の棚卸しツール。

取得は本番の fetcher を呼ぶのでテストでは叩かない。
ここで確かめるのは「表記ずれ探し」と「1行の表の切り分け」。
"""
import sys

import pandas as pd
import pytest

sys.path.insert(0, ".")
from tools.audit_sources import (DIAGNOSIS, GROUPS, build_meta,  # noqa: E402
                                 check_notation, code_column, refine)


class TestCheckNotation:
    def test_ずれが無ければ空(self):
        df = pd.DataFrame({"証券コード": ["1301", "1332"], "終値": [4599.5, 1134.1]})
        assert check_notation("x", df) == []

    def test_見出しが取れていない列(self):
        df = pd.DataFrame([[1, 2, 3]], columns=[0, 1, 2])
        assert any("見出しが取れていない" in n for n in check_notation("x", df))

    def test_同名の列(self):
        df = pd.DataFrame([[1, 2]], columns=["前日比", "前日比"])
        assert any("同名の列" in n for n in check_notation("x", df))

    def test_全角半角の括弧の混在(self):
        df = pd.DataFrame([[1, 2]], columns=["始値（円）", "売買高(株)"])
        assert any("全角括弧" in n for n in check_notation("x", df))

    def test_列名の全角数字(self):
        df = pd.DataFrame([[1]], columns=["表１"])
        assert any("全角数字" in n for n in check_notation("x", df))

    def test_列名の前後の空白(self):
        df = pd.DataFrame([[1]], columns=[" 終値"])
        assert any("空白" in n for n in check_notation("x", df))

    def test_ダッシュの混在(self):
        df = pd.DataFrame({"a": ["－", "―", "1"], "b": ["2", "3", "4"]})
        assert any("ダッシュが混在" in n for n in check_notation("x", df))

    def test_日付の書き方の混在(self):
        df = pd.DataFrame({"日付": ["2026/12/09", "20261209", "2026-12-09"]})
        assert any("日付の書き方が混在" in n for n in check_notation("x", df))

    def test_カンマ付きの数値(self):
        df = pd.DataFrame({"売買代金": ["1,376,350", "21,064,550", "18,566,550", "1,773,620"]})
        assert any("カンマ付き" in n for n in check_notation("x", df))

    def test_銘柄名の全角半角の混在(self):
        df = pd.DataFrame({"銘柄名": ["ＮＴＴ", "NTT", "極洋"]})
        assert any("全角英字と半角英字が混在" in n for n in check_notation("x", df))

    def test_0行(self):
        assert any("0行" in n for n in check_notation("x", pd.DataFrame({"a": []})))

    def test_5桁のコード(self):
        """ODXの信用残高は 13010 のような5桁（4桁＋チェック桁）。"""
        df = pd.DataFrame({"コード": [f"{1300 + i}0" for i in range(30)]})
        assert any("5桁" in n for n in check_notation("x", df))

    def test_縦横が逆の疑い(self):
        """JPXの検索索引が1行×2,462列になっていた形。"""
        df = pd.DataFrame([list(range(200))], columns=[f"c{i}" for i in range(200)])
        assert any("縦横が逆" in n for n in check_notation("x", df))

    def test_全行が空の列(self):
        df = pd.DataFrame({"a": [1, 2], "出来高": [None, None]})
        assert any("全行が空の列" in n for n in check_notation("x", df))


class TestCodeColumn:
    @pytest.mark.parametrize("name", ["証券コード", "コード", "銘柄コード", "localCode"])
    def test_見つける(self, name):
        assert code_column(pd.DataFrame({name: ["1301"]})) == name

    def test_無ければ空(self):
        assert code_column(pd.DataFrame({"市場名": ["プライム"]})) == ""


class TestRefine:
    """1行の表が「取得失敗のお知らせ」か「本当に1件」かの切り分け。"""

    def test_Message1列は取得できていない(self):
        r = refine({"行数": 1, "ヘッダー項目すべて": "Message",
                    "概要": "1行だけ（取得失敗かメッセージ行の可能性）",
                    "ログ末尾": "[warn] 取得で停止: HTTP 405"})
        assert r["確認済み"] == "いいえ"
        assert "取得できていない" in r["概要"]
        assert "405" in r["概要"]

    def test_列が揃った1行は本物(self):
        """制限値幅の該当銘柄は、その日1銘柄なら1行で正しい。"""
        r = refine({"行数": 1,
                    "ヘッダー項目すべて": "日付(date) / 銘柄コード(code) / ストップ情報種別",
                    "概要": "1行だけ（取得失敗かメッセージ行の可能性）", "ログ末尾": ""})
        assert r["確認済み"] == "はい"
        assert "列は揃っている" in r["概要"]

    def test_0行は取得できていない(self):
        r = refine({"行数": 0, "ヘッダー項目すべて": "市場名 / 出来高",
                    "概要": "0行（中身が無い）", "ログ末尾": ""})
        assert r["確認済み"] == "いいえ"

    def test_2行以上はそのまま(self):
        r = refine({"行数": 100, "ヘッダー項目すべて": "a / b", "概要": "", "確認済み": "はい"})
        assert r["確認済み"] == "はい"
        assert r["概要"] == "ずれは見つからなかった"

    def test_1行だけという注記は消える(self):
        r = refine({"行数": 1, "ヘッダー項目すべて": "a / b / c",
                    "概要": "列名に全角数字；1行だけ（取得失敗かメッセージ行の可能性）",
                    "ログ末尾": ""})
        assert "1行だけ（取得失敗" not in r["概要"]
        assert "列名に全角数字" in r["概要"]

    def test_確認済みの原因が付く(self):

        r2 = refine({"行数": 1, "ヘッダー項目すべて": "Message", "概要": "",
                     "ログ末尾": "", "取得内容": "売買代金ランキング"})
        assert "405" in r2["原因（確認済み）"]
        assert r2["直し方"]


class TestMeta:
    def test_主要なシートのURLが引ける(self):
        m = build_meta()
        assert m["日報_株式相場表"]["url"].endswith("stq_{ymd}.pdf")
        assert "api/download" in m["JAX_全銘柄_デイ"]["api"]
        assert m["JAX_株式相場表"]["site"].startswith("JapanAlternativeX")

    def test_サイト名が入る(self):
        m = build_meta()
        got = [v.get("site") for v in m.values()]
        assert "JPX 日本取引所グループ" in got
        assert "日本証券業協会" in got

    def test_件数(self):
        """定義リストを足したらここが増える。減ったら消えた合図。"""
        assert len(build_meta()) >= 180


class TestGroups:
    def test_全グループが実在のモード(self):
        from core.settings import MODES
        for k, g in GROUPS.items():
            assert g["mode"] in MODES, f"{k} のモード {g['mode']} が無い"

    def test_全グループにfetcherがある(self):
        from core.bulk import BULK
        for k, g in GROUPS.items():
            assert g["mode"] in BULK, f"{k} に fetcher が無い"

    def test_診断は実在のシート名に付いている(self):
        """綴りを間違えると台帳に出ないので、空でないことだけ見る。"""
        assert len(DIAGNOSIS) >= 25
        for k, v in DIAGNOSIS.items():
            assert isinstance(v, tuple) and len(v) == 2 and all(v), k

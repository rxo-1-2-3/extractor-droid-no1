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


class TestFillBlanks:
    """空欄に理由を入れる。空白のままだと調べ漏れと見分けがつかない。"""

    def test_15列が空にならない(self):
        from tools.audit_sources import fill_blanks
        need = ("URL 正規のファイル名 サイト名 取得API 取得時のファイル形式 解析方法 "
                "取得ページのURL スクレイピング手法").split()
        r = fill_blanks({"取得内容": "なにか", "モード": "jpx"})
        for c in need:
            assert (r.get(c) or "").strip(), c

    def test_計算で作る表は理由が入る(self):
        from tools.audit_sources import fill_blanks
        r = fill_blanks({"取得内容": "値幅制限表", "モード": "pricerange"})
        assert "ticksize" in r["URL"]
        assert "取得先なし" in r["サイト名"]
        assert "取得しない" in r["スクレイピング手法"]

    def test_銘柄指定が要るものも理由が入る(self):
        from tools.audit_sources import fill_blanks
        r = fill_blanks({"取得内容": "エラー", "モード": "jpxdetail"})
        assert "証券コードの指定" in r["URL"]

    def test_原本の再利用はモードから取得先を出す(self):
        from tools.audit_sources import fill_blanks
        r = fill_blanks({"取得内容": "立会外_ダウンロード", "モード": "offexch"})
        assert "off-exchange.jp" in r["サイト名"]

    def test_URLがあるものは上書きしない(self):
        from tools.audit_sources import fill_blanks
        u = "https://www.jpx.co.jp/a.xlsx"
        r = fill_blanks({"取得内容": "x", "モード": "jpx", "URL": u,
                         "サイト名": "JPX 日本取引所グループ"})
        assert r["URL"] == u
        assert r["サイト名"] == "JPX 日本取引所グループ"

    def test_htmlはファイル名ではなくページと書く(self):
        from tools.audit_sources import fill_blanks
        r = fill_blanks({"取得内容": "x", "モード": "exstats",
                         "URL": "https://www.jpx.co.jp/markets/statistics/"})
        assert "ページ" in r["正規のファイル名"]


class TestRecorder:
    """取得中に実URLを捕まえる。名前合わせに頼らないのが肝。"""

    def test_叩いたURLを順に残す(self):
        import types
        from tools.audit_sources import Recorder
        b = types.SimpleNamespace(
            fetch_public_url=lambda u, *a, **k: b"x" * 10,
            _save_raw=lambda *a, **k: None)
        with Recorder(b) as rec:
            b.fetch_public_url("https://example.com/a.xlsx")
        assert rec.urls[0][0] == "https://example.com/a.xlsx"

    def test_例外になったURLも残す(self):
        """取れなかったURLこそ台帳に要る。"""
        import types
        from tools.audit_sources import Recorder

        def boom(u, *a, **k):
            raise RuntimeError("HTTP 405")

        b = types.SimpleNamespace(fetch_public_url=boom, _save_raw=lambda *a, **k: None)
        with Recorder(b) as rec:
            with pytest.raises(RuntimeError):
                b.fetch_public_url("https://kabutan.jp/x")
        assert rec.urls and "kabutan" in rec.urls[0][0]

    def test_シート名から引ける(self):
        import types
        from tools.audit_sources import Recorder
        b = types.SimpleNamespace(fetch_public_url=lambda u, *a, **k: b"x",
                                  _save_raw=lambda *a, **k: None)
        with Recorder(b) as rec:
            b._save_raw("s", "ODX日報_2026-12-10", ".xlsx", b"x", 1,
                        source_url="https://www.odx.co.jp/a.xlsx")
        assert rec.lookup("ODX日報_2026-12-10")["url"].endswith("a.xlsx")

    def test_日付が違っても引ける(self):
        import types
        from tools.audit_sources import Recorder
        b = types.SimpleNamespace(fetch_public_url=lambda u, *a, **k: b"x",
                                  _save_raw=lambda *a, **k: None)
        with Recorder(b) as rec:
            b._save_raw("s", "歩み値_2026-12-10_夜", ".csv", b"x", 1,
                        source_url="https://www.japannext.co.jp/a.csv")
        assert rec.lookup("歩み値_2026-12-11_夜")["url"].endswith("a.csv")

    def test_分割シートも引ける(self):
        """1ファイルを複数シートに割ったもの。"""
        import types
        from tools.audit_sources import Recorder
        b = types.SimpleNamespace(fetch_public_url=lambda u, *a, **k: b"x",
                                  _save_raw=lambda *a, **k: None)
        with Recorder(b) as rec:
            b._save_raw("s", "貸借1204", ".xlsx", b"x", 1,
                        source_url="https://www.jsda.or.jp/t.xlsx")
        got = rec.lookup("貸借1204_新規_上場")
        assert got.get("split") and got["url"].endswith("t.xlsx")

    def test_終わったら元に戻す(self):
        """戻さないと以降の取得が記録されたままになる。"""
        import types
        import urllib.request
        from tools.audit_sources import Recorder
        orig_f = lambda u, *a, **k: b"x"            # noqa: E731
        orig_u = urllib.request.urlopen
        b = types.SimpleNamespace(fetch_public_url=orig_f, _save_raw=lambda *a, **k: None)
        with Recorder(b):
            assert b.fetch_public_url is not orig_f
        assert b.fetch_public_url is orig_f
        assert urllib.request.urlopen is orig_u


class TestSiteAndFormat:
    def test_URLからサイト名(self):
        from tools.audit_sources import _site_of
        assert _site_of("https://www.jpx.co.jp/a.xlsx") == "JPX 日本取引所グループ"
        assert _site_of("https://www.odx.co.jp/a.xlsx").startswith("大阪デジタル")
        assert _site_of("https://kabutan.jp/x") == "株探"

    def test_知らないホストはホスト名を返す(self):
        from tools.audit_sources import _site_of
        assert _site_of("https://example.com/a") == "example.com"

    @pytest.mark.parametrize("url,fmt", [
        ("https://x/a.xlsx", "xlsx"), ("https://x/a.csv", "csv"),
        ("https://x/a.pdf", "pdf"), ("https://x/a.js", "js"),
    ])
    def test_URLから形式と解析方法(self, url, fmt):
        from tools.audit_sources import _fmt_of
        f, parser = _fmt_of(url)
        assert f == fmt and parser


class TestMetaHeader:
    """先頭の覚え書き行を見出しに採っていないか。

    Japannextの配布CSVは先頭に Market,セッション,Date,Update Time などの
    覚え書きが1〜2行あり、本当の見出しはその下にある。採り違えると本当の
    列名が1行目のデータに落ちて、列もそこで打ち切られる。
    """

    @pytest.mark.parametrize("header", [
        "Market / セッション / Date / Update Time (JST)",
        "Update Time(JST) / 2026-12-11 09:18:06",
        "Market / セッション / Date / TIME",
    ])
    def test_覚え書き行を見抜く(self, header):
        from tools.audit_sources import meta_header
        assert meta_header(header)

    @pytest.mark.parametrize("header", [
        "SYMBOL / Security Name / Value (JPY)",
        "証券コード / 銘柄名 / 終値 / 売買高",
        "Date / Symbol",
        "日付(date) / 銘柄コード(code) / ストップ情報種別",
    ])
    def test_本物の見出しは通す(self, header):
        from tools.audit_sources import meta_header
        assert not meta_header(header)

    def test_列が多ければ覚え書きではない(self):
        """Date だけ一致する広い表を誤判定しない。"""
        from tools.audit_sources import meta_header
        assert not meta_header("Date / a / b / c / d / e")

    def test_空なら偽(self):
        from tools.audit_sources import meta_header
        assert not meta_header("") and not meta_header(None)

    def test_概要に書き出される(self):
        from tools.audit_sources import refine
        r = refine({"行数": 4201, "確認済み": "はい",
                    "ヘッダー項目すべて": "Market / セッション / Date / Update Time (JST)",
                    "概要": "ずれは見つからなかった", "ログ末尾": ""})
        assert "覚え書き" in r["概要"]

    def test_二重に書かない(self):
        from tools.audit_sources import refine
        r = refine({"行数": 10, "確認済み": "はい",
                    "ヘッダー項目すべて": "Market / セッション / Date / TIME",
                    "概要": "先頭の覚え書き行を見出しに採っている（本当の列名が下の行に落ちている）",
                    "ログ末尾": ""})
        assert r["概要"].count("覚え書き") == 1


class TestRecheckSafety:
    def test_0件なら記録を書き換えない(self, monkeypatch, tmp_path, capsys):
        """0件で上書きして記録を消した。二度としない。"""
        import tools.audit_sources as A
        monkeypatch.setattr(A, "_out_dir", lambda: str(tmp_path))
        keep = tmp_path / "records.jsonl"
        keep.write_text('{"モード":"jpx","取得内容":"x"}\n', encoding="utf-8")
        (tmp_path / "sheets" / "jpx").mkdir(parents=True)
        assert A.recheck() == 1
        assert keep.read_text(encoding="utf-8").strip()      # 消えていない

    def test_保存する表には拡張子が付く(self, monkeypatch, tmp_path):
        """付かないと recheck の glob が外れる。"""
        import pandas as pd
        import tools.audit_sources as A
        monkeypatch.setattr(A, "_out_dir", lambda: str(tmp_path))
        A._save_sheets("g", {"歩み値_夜": pd.DataFrame({"a": [1]})})
        got = list((tmp_path / "sheets" / "g").iterdir())
        assert got and all(str(q).endswith(".csv") for q in got), got


class TestNoneToday:
    """「該当なし」を失敗と分ける。失敗に数えると本当の失敗が埋もれる。"""

    def test_該当なしは失敗にしない(self):
        from tools.audit_sources import refine
        r = refine({"行数": 1, "ヘッダー項目すべて": "結果",
                    "先頭行": "該当なし（その日は配布ファイルが置かれていません）",
                    "概要": "", "ログ末尾": ""})
        assert r["確認済み"] == "該当なし"

    @pytest.mark.parametrize("body", [
        "データなし", "ございません", "該当なし（元ファイルに行が無い）",
        "対象となる銘柄がありませんでした",
    ])
    def test_言い回しいろいろ(self, body):
        from tools.audit_sources import refine
        r = refine({"行数": 1, "ヘッダー項目すべて": "結果", "先頭行": body,
                    "概要": "", "ログ末尾": ""})
        assert r["確認済み"] == "該当なし", body

    @pytest.mark.parametrize("body", [
        "取得できませんでした（HTTP 405）",
        "取得できませんでした（アクセス制限(403)。Retry-After=不明）",
        "直近10営業日ぶんの相場表が見つかりませんでした",
    ])
    def test_理由が書いてあれば失敗(self, body):
        """「データなし」とだけ書くのは嘘。取得に失敗したら理由を書く。"""
        from tools.audit_sources import refine
        r = refine({"行数": 1, "ヘッダー項目すべて": "結果", "先頭行": body,
                    "概要": "", "ログ末尾": ""})
        assert r["確認済み"] == "いいえ", body

    def test_先頭行が無ければ失敗のまま(self):
        from tools.audit_sources import refine
        r = refine({"行数": 1, "ヘッダー項目すべて": "Message", "概要": "",
                    "ログ末尾": "HTTP 405"})
        assert r["確認済み"] == "いいえ"

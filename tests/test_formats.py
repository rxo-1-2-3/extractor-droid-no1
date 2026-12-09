# -*- coding: utf-8 -*-
"""原本の形式（PDF・xlsx・xls・CSV・JSON・HTML）での絞り込み。

形式の表は取得先の定義リストから導いているので、定義が増えたら自動で増える。
その「自動で増える」が本当に効いているか、項目選択の一覧と食い違っていないかを見る。
"""

import types

import pytest

from core import bulk
from core import formats as F


def job(mode, **opts):
    import threading
    return types.SimpleNamespace(mode=mode, opts=opts, stop_flag=threading.Event())


class TestFromText:
    def test_拡張子を読む(self):
        assert F.from_text("https://x/a.pdf") == {"pdf"}
        assert F.from_text("b.csv") == {"csv"}
        assert F.from_text("c.json") == {"json"}
        assert F.from_text("d.html") == {"html"}
        assert F.from_text("e.htm") == {"html"}

    def test_xlsx疑問符は両方に当たる(self):
        # JPXの定義は \.xlsx?$ で「xlsx でも xls でもよい」という意味
        assert F.from_text(r"\d{8}_mtdaily\.xlsx?$") == {"xlsx", "xls"}

    def test_xlsxだけとxlsだけ(self):
        assert F.from_text("a.xlsx") == {"xlsx"}
        assert F.from_text("a.xls") == {"xls"}

    def test_分からなければ空(self):
        assert F.from_text("") == set()
        assert F.from_text(None) == set()
        assert F.from_text("https://example.com/page") == set()


class TestCatalog:
    def test_形式が分かるモードが並ぶ(self):
        cat = F.catalog()
        assert set(cat) == {"jpx", "jax", "jpts", "exstats"}

    def test_jpxは6形式すべて持つ(self):
        assert set(F.available("jpx")) == set(F.FORMATS)

    def test_件数が出る(self):
        c = F.counts("jpx")
        assert c["pdf"] > 20 and c["html"] > 20 and c["csv"] >= 1 and c["json"] >= 1

    def test_並びはFORMATSの順(self):
        got = F.available("jpx")
        assert got == [f for f in F.FORMATS if f in got]

    def test_知らないモードは空(self):
        assert F.available("nosuch") == []
        assert F.formats_of("nosuch", "x") == set()

    @pytest.mark.parametrize("mode", ["jpx", "jax", "jpts", "exstats"])
    def test_項目一覧と形式表が一致する(self, mode):
        """ここがずれると、画面に出ない項目が黙って落ちる。

        実際に JPX のJSON対象（オプション理論価格）が MODE_ITEMS から漏れており、
        項目選択の画面に出ないのに _included で判定されていた。
        一部だけ選ぶと、見たことのない項目が落ちる状態だった。
        """
        assert set(F.catalog()[mode]) == set(bulk.MODE_ITEMS[mode]), mode

    def test_形式の分からない項目が無い(self):
        for mode, table in F.catalog().items():
            blank = [s for s, e in table.items() if not e]
            assert blank == [], f"{mode}: {blank}"


class TestChosen:
    def test_未指定なら絞らない(self):
        assert F.chosen({}, "jpx") is None
        assert F.chosen(None, "jpx") is None
        assert F.chosen({"formats": {}}, "jpx") is None
        assert F.chosen({"formats": {"jpx": []}}, "jpx") is None

    def test_指定した形式を返す(self):
        assert F.chosen({"formats": {"jpx": ["csv"]}}, "jpx") == {"csv"}

    def test_表記を揃える(self):
        assert F.chosen({"formats": {"jpx": [".CSV", "PDF"]}}, "jpx") == {"csv", "pdf"}

    def test_知らない形式は捨てる(self):
        assert F.chosen({"formats": {"jpx": ["docx"]}}, "jpx") is None
        assert F.chosen({"formats": {"jpx": ["docx", "csv"]}}, "jpx") == {"csv"}

    def test_全形式を選んだら絞らない(self):
        # 全部選んだ状態は「絞らない」と同じ。余計な判定を挟まない
        assert F.chosen({"formats": {"jpx": F.available("jpx")}}, "jpx") is None

    def test_別のモードの指定は効かない(self):
        assert F.chosen({"formats": {"jax": ["csv"]}}, "jpx") is None


class TestAllows:
    def test_指定が無ければ全部通す(self):
        assert F.allows({}, "jpx", "日報_株式相場表") is True

    def test_形式が合えば通る(self):
        assert F.allows({"formats": {"jpx": ["pdf"]}}, "jpx", "日報_株式相場表") is True

    def test_形式が違えば落ちる(self):
        assert F.allows({"formats": {"jpx": ["csv"]}}, "jpx", "日報_株式相場表") is False

    def test_xlsxでもxlsでも当たる(self):
        name = "個別銘柄信用取引残高表"
        assert F.formats_of("jpx", name) == {"xlsx", "xls"}
        assert F.allows({"formats": {"jpx": ["xls"]}}, "jpx", name) is True
        assert F.allows({"formats": {"jpx": ["xlsx"]}}, "jpx", name) is True

    def test_表に無い項目は落とさない(self):
        # 定義が増えたときに「増やしたのに取れない」を防ぐため、
        # 形式が分からないものは通す
        assert F.allows({"formats": {"jpx": ["csv"]}}, "jpx", "まだ無い項目") is True


class TestIncluded:
    """bulk._included に組み込まれているか（全モードで効く一箇所）。"""

    def test_形式で落とす(self):
        assert bulk._included(job("jpx", formats={"jpx": ["csv"]}),
                              "日報_株式相場表") is False

    def test_形式で通す(self):
        assert bulk._included(job("jpx", formats={"jpx": ["pdf"]}),
                              "日報_株式相場表") is True

    def test_項目名と形式の両方を満たす必要がある(self):
        j = job("jpx", include=["日報_株式相場表"], formats={"jpx": ["csv"]})
        assert bulk._included(j, "日報_株式相場表") is False       # 名前はOKだが形式が違う
        j2 = job("jpx", include=["日報_株式相場表"], formats={"jpx": ["pdf"]})
        assert bulk._included(j2, "日報_株式相場表") is True

    def test_形式の指定が無ければ今までどおり(self):
        assert bulk._included(job("jpx"), "日報_株式相場表") is True
        assert bulk._included(job("jpx", include=["ほか"]), "日報_株式相場表") is False

    def test_モードが違えば効かない(self):
        assert bulk._included(job("jax", formats={"jpx": ["csv"]}),
                              "JAX_全銘柄_デイ") is True

    def test_表が壊れていても取得を止めない(self, monkeypatch):
        monkeypatch.setattr(F, "catalog", lambda: (_ for _ in ()).throw(RuntimeError("x")))
        assert bulk._included(job("jpx", formats={"jpx": ["csv"]}),
                              "日報_株式相場表") is True


class TestDescribe:
    def test_絞っていなければ空(self):
        assert F.describe({}, "jpx") == ""

    def test_何件に絞ったか出す(self):
        got = F.describe({"formats": {"jpx": ["csv"]}}, "jpx")
        assert "CSV" in got and "/" in got and "項目" in got

    def test_複数形式を並べる(self):
        got = F.describe({"formats": {"jpx": ["csv", "pdf"]}}, "jpx")
        assert "PDF" in got and "CSV" in got


class TestValidate:
    def test_空は空(self):
        for v in (None, "", [], {}):
            assert F.validate(v) == {}

    def test_表記を揃えて並べ替える(self):
        got = F.validate({"jpx": ["CSV", ".xlsx", "htm"]})
        assert got == {"jpx": ["xlsx", "csv", "html"]}      # FORMATSの順

    def test_文字列1つでも受ける(self):
        assert F.validate({"jpx": "csv"}) == {"jpx": ["csv"]}

    def test_重複は1つにする(self):
        assert F.validate({"jpx": ["csv", "CSV", ".csv"]}) == {"jpx": ["csv"]}

    @pytest.mark.parametrize("bad,word", [
        ({"jpx": ["docx"]}, "形式"),
        ({"nosuch": ["csv"]}, "モード"),
        ({"jpx": 5}, "一覧"),
        ("csv", "モード"),
    ])
    def test_おかしい指定は断る(self, bad, word):
        with pytest.raises(ValueError, match=word):
            F.validate(bad)

    def test_設定として保存できる(self):
        from core.preferences import validate_preferences
        got = validate_preferences({"formats": {"jpx": ["CSV"]}})
        assert got["formats"] == {"jpx": ["csv"]}

    def test_保存前に断る(self):
        from core.preferences import validate_preferences
        with pytest.raises(ValueError):
            validate_preferences({"formats": {"jpx": ["docx"]}})

    def test_既定は空(self):
        from core.settings import DEFAULT_SETTINGS
        assert DEFAULT_SETTINGS["formats"] == {}


class TestOneItem:
    """「一つだけ抽出」が成り立つか（1項目だけ選んだ状態）。"""

    def test_1項目だけ通す(self):
        j = job("jpx", include=["日報_株式相場表"])
        items = bulk.MODE_ITEMS["jpx"]
        passed = [n for n in items if bulk._included(j, n)]
        assert passed == ["日報_株式相場表"]

    def test_形式で1項目に絞れる(self):
        # JSONは jpx に1件だけ。形式を選ぶだけで1項目になる
        j = job("jpx", formats={"jpx": ["json"]})
        passed = [n for n in bulk.MODE_ITEMS["jpx"] if bulk._included(j, n)]
        assert passed == ["オプション理論価格"]


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))


class TestTemplateNotBroken:
    """テンプレートがJinjaに食われていないか。

    CSSに `@media(...){#id{...}}` と書くと、`{#` がJinjaのコメント開始に
    なり、次の `#}` までを丸ごと飲み込む。実際にこれで画面が真っ白になった
    （bodyが空になり、JSエラーも出ないので気づきにくい）。
    """

    def _html(self, tmp_path, monkeypatch):
        from core import settings as sm
        monkeypatch.setattr(sm, "CFG_PATH", str(tmp_path / "s.json"))
        import app as appmod
        return appmod.app.test_client().get("/extract").get_data(as_text=True)

    def test_本文が消えていない(self, tmp_path, monkeypatch):
        html = self._html(tmp_path, monkeypatch)
        for marker in ('id="itemPickBox"', 'id="fmtChips"', 'id="modes"',
                       'id="bootData"', "batchClock"):
            assert marker in html, f"{marker} が消えている（Jinjaに食われた可能性）"

    def test_CSSの波カッコの直後にシャープを置かない(self):
        import pathlib
        for name in ("index.html", "settings.html", "technical.html"):
            path = pathlib.Path("templates") / name
            if not path.exists():
                continue
            for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if "{#" not in line:
                    continue
                # 行頭から始まる本物のJinjaコメントと、その注意書きだけ許す
                assert line.lstrip().startswith("{#") or "Jinja" in line, \
                    f"{name}:{i} に {{# がある（Jinjaのコメントとして食われる）: {line.strip()[:60]}"

    def test_形式の表が画面に渡っている(self, tmp_path, monkeypatch):
        import json
        import re
        html = self._html(tmp_path, monkeypatch)
        boot = json.loads(re.search(r'id="bootData"[^>]*>(.*?)</script>', html, re.S).group(1))
        mf = boot.get("mode_formats") or {}
        assert set(mf) == set(F.catalog())
        assert mf["jpx"]["counts"]["pdf"] > 0
        assert mf["jpx"]["order"] == F.available("jpx")

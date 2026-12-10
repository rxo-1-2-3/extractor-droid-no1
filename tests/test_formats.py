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


class TestJptsSheetName:
    """Japannextのシート名が31字で切られて昼夜の別を失わないか。

    実データで マーケットムーバー_夜 が「_夜」を落としていた。
    昼の分も取ると、昼と夜が同じ名前になって見分けられなくなる。
    """

    def test_31字に収まる(self):
        from core.bulk import (JPTS_CSV, JPTS_DATED_CSV, JPTS_DATED_XLSX,
                               _jpts_sheet_name)
        for sheet, _u in list(JPTS_CSV) + list(JPTS_DATED_CSV) + list(JPTS_DATED_XLSX):
            got = _jpts_sheet_name("2026-12-09", sheet)
            assert len(got) <= 31, f"{sheet} → {got}（{len(got)}字）"

    def test_末尾の昼夜が残る(self):
        from core.bulk import _jpts_sheet_name
        for sheet, tail in (("マーケットムーバー_夜", "夜"),
                            ("トップランキング_昼X", "昼X"),
                            ("銘柄ディレクトリ_Uマーケット昼", "Uマーケット昼"),
                            ("FSA四本値_Uマーケット昼", "Uマーケット昼")):
            got = _jpts_sheet_name("2026-12-09", sheet)
            assert got.endswith(tail), f"{sheet} → {got}"

    def test_昼と夜が別の名前になる(self):
        from core.bulk import _jpts_sheet_name
        a = _jpts_sheet_name("2026-12-09", "マーケットムーバー_夜")
        b = _jpts_sheet_name("2026-12-09", "マーケットムーバー_昼")
        assert a != b

    def test_収まる名前はこれまでどおり(self):
        # 予想ツールがこの名前で読んでいるので、変えると動かなくなる
        from core.bulk import _jpts_sheet_name
        for sheet in ("FSA四本値_夜", "FSA四本値_昼", "歩み値_夜", "空売り規制CB_夜",
                      "銘柄ディレクトリ_夜", "信用残高_日次"):
            assert _jpts_sheet_name("2026-12-09", sheet) == f"Japannext_2026-12-09_{sheet}"

    def test_長すぎても末尾を残す(self):
        from core.bulk import _jpts_sheet_name
        got = _jpts_sheet_name("2026-12-09", "とても長い項目名" * 5 + "_夜")
        assert len(got) <= 31 and got.endswith("_夜")


class TestNightPtsRealData:
    """実データで確かめた事実を固定する（2026-12-08の夜間立会で検算）。

    Japannext の 銘柄ディレクトリ_夜 が持つ Base/Upper/Lower Price Limit と、
    このツールの price_range() が4,190銘柄すべてで一致した。
    """

    def test_夜間の値幅は東証と同じ(self):
        # U-Market（昼U）は東証の約2倍だが、夜間（NGHT）は等倍だった
        from core.pricerange import limit_width, price_range
        for base, want in ((4585, 700), (271.6, 80), (11.0, 30), (2027, 500)):
            assert limit_width(base) == want
        r = price_range(4585)
        assert r["ストップ高"] == 5285 and r["ストップ安"] == 3885   # 実データと一致

    def test_下限は0_1円で止まる(self):
        # 実データでも低位株18件が 0.1 で止まっていた
        from core.pricerange import STOP_LOW_FLOOR, price_range
        assert STOP_LOW_FLOOR == 0.1
        assert price_range(11.0)["ストップ安"] == STOP_LOW_FLOOR
        assert price_range(16.0)["ストップ安"] == STOP_LOW_FLOOR


class TestJpxsMarginVariants:
    """Japannextの信用まわりは、URL末尾の種別で中身が変わる。

    STD=制度信用 / LOAN=貸借、SEL=選定・適用 / RMV=解除。
    ツールは片方しか見ておらず、貸借の選定1,685銘柄を丸ごと取りこぼしていた。
    """

    def _urls(self):
        from core.bulk import JPTS_CSV
        return dict(JPTS_CSV)

    def test_制度信用と貸借の両方を見る(self):
        u = self._urls()
        assert u["信用情報_選定"].endswith("/selected/STD")
        assert u["信用情報_選定_貸借"].endswith("/selected/LOAN")
        assert u["信用情報_除外"].endswith("/disqualified/STD")
        assert u["信用情報_除外_貸借"].endswith("/disqualified/LOAN")

    def test_選定と解除の両方を見る(self):
        u = self._urls()
        for kind, jp in (("daily", "日次"), ("collateral", "委託保証金"), ("loan", "貸株")):
            assert u[f"信用規制_{jp}"].endswith(f"/{kind}/SEL")
            assert u[f"信用規制_{jp}_解除"].endswith(f"/{kind}/RMV")

    def test_既存の名前を変えていない(self):
        # この名前で読んでいる予想ツール側が動かなくなるため
        u = self._urls()
        for name in ("信用情報_選定", "信用情報_除外", "信用規制_日次",
                     "信用規制_委託保証金", "信用規制_貸株", "信用規制_特別",
                     "FSA四本値_夜", "銘柄ディレクトリ_夜"):
            assert name in u or name in dict(__import__(
                "core.bulk", fromlist=["JPTS_DATED_CSV"]).JPTS_DATED_CSV)

    def test_URLが重複していない(self):
        from core.bulk import JPTS_CSV
        urls = [u for _s, u in JPTS_CSV]
        assert len(urls) == len(set(urls)), "同じURLを2回取りに行っている"

    def test_項目名が重複していない(self):
        from core.bulk import JPTS_CSV, JPTS_DATED_CSV, JPTS_DATED_XLSX, JPTS_MASTER
        names = [s for s, _ in list(JPTS_MASTER) + list(JPTS_CSV)
                 + list(JPTS_DATED_CSV) + list(JPTS_DATED_XLSX)]
        assert len(names) == len(set(names))

    def test_シート名が31字に収まる(self):
        from core.bulk import JPTS_CSV, _jpts_sheet_name
        for sheet, _u in JPTS_CSV:
            got = _jpts_sheet_name("2026-12-09", sheet)
            assert len(got) <= 31, f"{sheet} → {got}"

    def test_項目選択と形式表に出る(self):
        from core import bulk
        for name in ("信用情報_選定_貸借", "信用規制_貸株_解除"):
            assert name in bulk.MODE_ITEMS["jpts"]
            assert F.formats_of("jpts", name) == {"csv"}


class TestOdxContents:
    """ODXの contents/file（Fコード）。銘柄・信用まわりを取りこぼしていた。"""

    def test_銘柄と信用の区分を取る(self):
        from core.bulk import ODX_CONTENTS
        codes = dict(ODX_CONTENTS)
        assert codes["F3010"] == "ODX取扱銘柄一覧"      # 銘柄コード・銘柄名・売買単位
        assert codes["F3030"] == "ODX信用銘柄一覧"      # 制度信用取引区分・貸借取引区分
        assert codes["F4000"] == "ODX信用規制"          # 新規売り停止・貸株注意喚起ほか

    def test_既存のコードを消していない(self):
        from core.bulk import ODX_CONTENTS
        codes = dict(ODX_CONTENTS)
        for c, n in (("F5020", "ODX信用残高"), ("F5010", "ODX信用残_日々公表"),
                     ("F5030", "ODX信用現在高"), ("F5050", "ODX品貸料率"),
                     ("F6010", "ODX市況概況")):
            assert codes[c] == n

    def test_コードと名前が重複していない(self):
        from core.bulk import ODX_CONTENTS
        assert len(ODX_CONTENTS) == len({c for c, _ in ODX_CONTENTS})
        assert len(ODX_CONTENTS) == len({n for _, n in ODX_CONTENTS})


class TestOdxRules:
    """ODXが公表しているルール（取引説明ページ）。

    制限値幅は「原則として東証の基準価格および制限値幅を採用し、東証で拡大措置が
    実施された場合はODXでも同様の拡大措置を実施する」と明記されている。
    つまり core/pricerange.py と core/limitexpand.py の計算がODXにもそのまま使える。
    """

    def test_東証と同じ値幅が使える(self):
        from core.pricerange import price_range
        r = price_range(2027)
        assert r["制限値幅"] == 500 and r["ストップ高"] == 2527

    def test_拡大もODXに波及する前提(self):
        # ODXは東証の拡大措置に追随すると明記 → 4倍・片側の判定をそのまま当てられる
        from core import limitexpand as L
        g = L.expanded(2027, "up")
        assert g["拡大後の制限値幅"] == 2000 and 2027 - g["ストップ安"] == 500


class TestJptsSessionMatrix:
    """Japannextのセッション別の取りこぼし。

    6つのエンドポイントに DAY / DAYX / DAYU / NGHT の4セッションがあるのに、
    対応していたのは7通りだけで17通り落としていた。
    中身は全部違う（同じ銘柄でも基準値と値幅がセッションごとに違う）。
    """

    EPS = ("dnd_sec_directory", "dnd_ha", "dnd_ss_cb",
           "dnd_market_movers", "dnd_top_ranking", "dnd_trd_unit_adj")
    SESSIONS = ("DAY", "DAYX", "DAYU", "NGHT")

    def _matrix(self):
        import re

        from core import bulk
        got = {e: set() for e in self.EPS}
        for _name, url in bulk.JPTS_CSV:
            m = re.search(r"/(dnd_[a-z_]+)/(DAY|DAYX|DAYU|NGHT)$", str(url))
            if m and m.group(1) in got:
                got[m.group(1)].add(m.group(2))
        return got

    def test_24通りそろっている(self):
        for ep, have in self._matrix().items():
            missing = set(self.SESSIONS) - have
            assert not missing, f"{ep} に {sorted(missing)} が無い"

    def test_項目名が重複しない(self):
        from core import bulk
        names = [n for n, _u in bulk.JPTS_CSV]
        assert len(names) == len(set(names)), "項目名が重複している"

    def test_セッションの呼び方をそろえる(self):
        # 既存の名前に合わせる。DAYU は「Uマーケット昼」（_昼U は旧名）
        import re

        from core import bulk
        suffix = {"DAY": "_昼", "DAYX": "_昼X", "DAYU": "_Uマーケット昼", "NGHT": "_夜"}
        for name, url in bulk.JPTS_CSV:
            m = re.search(r"/(DAY|DAYX|DAYU|NGHT)$", str(url))
            if not m:
                continue
            assert name.endswith(suffix[m.group(1)]), f"{name} の呼び方が違う"

    def test_シート名が31字に収まる(self):
        from core import bulk
        for name, _u in bulk.JPTS_CSV:
            full = bulk._jpts_sheet_name("2026-12-09", name)
            assert len(full) <= 31, f"{full} が{len(full)}字"

    def test_項目選択と形式カタログに出る(self):
        from core import bulk, formats
        items, cat = bulk.MODE_ITEMS["jpts"], formats.catalog()["jpts"]
        for name, _u in bulk.JPTS_CSV:
            assert name in items, f"{name} が項目選択に出ない"
            assert cat.get(name), f"{name} の形式が分からない"


class TestInternalDateValue:
    """表の中の日付を読むとき、日付でない値を拾わないこと。"""

    def _note(self, rows, cols):
        import types

        import pandas as pd

        from core import bulk
        job = types.SimpleNamespace(log=lambda *_a: None)
        return bulk._note_internal_date(job, "x", pd.DataFrame(rows, columns=cols))

    def test_銘柄名を日付と読まない(self):
        # Japannext の2行メタが列見出しになると Date 列に銘柄名が入る。
        # そのまま最大値を取ると「TSE REIT L」を日付と読んでシート名が壊れていた
        got = self._note([["NGHT", "2026-12-09"], ["Symbol", "Security Name"],
                          ["1308", "TSE REIT L"], ["1309", "LISTED INDEX"]],
                         ["Market", "Date"])
        assert got == "2026-12-09", f"{got} を日付と読んでいる"

    def test_日付が無ければNone(self):
        assert self._note([["1308", "TSE REIT L"]], ["Market", "Date"]) is None

    def test_スラッシュ区切りも読む(self):
        assert self._note([["x", "2026/12/9"]], ["Market", "Date"]) == "2026/12/9"

    def test_複数あれば新しい方(self):
        got = self._note([["a", "2026-12-01"], ["b", "2026-12-09"], ["c", "名前"]],
                         ["Market", "Date"])
        assert got == "2026-12-09"


class TestPtsInfoJs:
    """相場情報（pts_info）。全銘柄の四本値＋売買高。

    掲載ページ pts_info_execution.html は中身をJSで描くので、以前
    「JS描画で重複」と判断して見送っていた。本体は pts_info_execution_<市場>.js で、
    日次CSVが出る前（夜間セッション中）でも取れる。
    """

    JS = (b'var mdata = new Array(); // market data\n'
          b'// mdata[ i ] = [ securityCode, securityState, ... ]\n'
          b'mdata[ 1 ] = [ "1301", "", "", "", "4557.0", "4560.0", "4550.0", "4557.0", "200.0" ];\n'
          b'mdata[ 2 ] = [ "130A", "H", "1", "100", "234.0", "241.3", "234.0", "241.3", "800.0" ];\n')
    REF = (b'var all_stock = new Array();\n'
           b'all_stock[ 1 ] = [ "1301", "KYOKUYO CO., LTD.", "1", "100" ];\n'
           b'all_stock[ 2 ] = [ "130A", "VERITAS IN SILICO INC.", "1", "100" ];\n')

    def test_4市場そろっている(self):
        from core import bulk
        got = {u.rsplit("_", 1)[-1] for _n, u in bulk.JPTS_INFO_JS}
        assert got == {"J.js", "X.js", "U.js", "N.js"}

    def test_呼び方が既存とそろっている(self):
        from core import bulk
        names = [n for n, _u in bulk.JPTS_INFO_JS]
        assert names == ["相場情報_昼", "相場情報_昼X", "相場情報_Uマーケット昼", "相場情報_夜"]

    def test_コメント行を拾わない(self):
        from core import bulk
        rows = bulk._jpts_js_rows(self.JS)
        assert len(rows) == 2
        assert rows[0][0] == "1301"

    def test_引用符の中のカンマで列がずれない(self):
        # "KYOKUYO CO., LTD." を素朴に split(",") すると名前が2つに割れ、
        # 以降の列が全部ずれる
        from core import bulk
        df = bulk._jpts_info_df(self.JS, self.REF)
        row = df[df["銘柄コード"] == "1301"].iloc[0]
        assert row["銘柄名"] == "KYOKUYO CO., LTD."
        assert row["始値"] == "4557.0"
        assert row["売買高"] == "200.0"

    def test_列がそろっている(self):
        from core import bulk
        df = bulk._jpts_info_df(self.JS, self.REF)
        assert list(df.columns) == ["銘柄コード", "銘柄名", "状態", "有価証券の種類",
                                    "売買単位", "始値", "高値", "安値", "直近値", "売買高"]

    def test_空の列を参照データで埋める(self):
        # mdata 側は種類と売買単位が空。掲載ページも参照データで埋めている
        from core import bulk
        df = bulk._jpts_info_df(self.JS, self.REF)
        row = df[df["銘柄コード"] == "1301"].iloc[0]
        assert row["有価証券の種類"] == "1" and row["売買単位"] == "100"

    def test_mdata側の値を参照データで上書きしない(self):
        from core import bulk
        df = bulk._jpts_info_df(self.JS, self.REF)
        row = df[df["銘柄コード"] == "130A"].iloc[0]
        assert row["状態"] == "H", "mdata の状態が消えている"

    def test_参照データが無くても表になる(self):
        from core import bulk
        df = bulk._jpts_info_df(self.JS, b"")
        assert len(df) == 2
        assert "銘柄コード" in df.columns

    def test_中身が無ければ空(self):
        from core import bulk
        assert bulk._jpts_info_df(b"var mdata = new Array();", b"").empty

    def test_項目選択と形式カタログに出る(self):
        from core import bulk, formats
        items, cat = bulk.MODE_ITEMS["jpts"], formats.catalog()["jpts"]
        for name, _u in bulk.JPTS_INFO_JS:
            assert name in items
            assert cat.get(name)

    def test_シート名が31字に収まる(self):
        from core import bulk
        for name, _u in bulk.JPTS_INFO_JS:
            full = bulk._jpts_sheet_name("2026-12-09", name)
            assert len(full) <= 31
            assert full.endswith(("_昼", "_昼X", "_Uマーケット昼", "_夜"))


class TestCsvHeaderDetection:
    """CSVの見出し行の判定。ヒント語を個数で数えると data 行に負ける。

    実際に JAX の全銘柄一覧（4,191銘柄）で起きていた：
      見出し  id,symbol,name,name_en,margin_class,…           → 3.000
      データ  13,1328,ＮＥＸＴ ＦＵＮＤＳ 金価格連動型上場投信,… → 4.667
    銘柄名の「価格」1語でデータ行が勝ち、列名が1行目のデータになっていた。
    割合で見れば 3.000 対 2.000 で見出しが勝つ。
    """

    JAX = ("id,symbol,name,name_en,margin_class,lot_size,base_px,max_px,min_px\n"
           "1,1301,極洋,KYOKUYO CO.,L,100,4585.0,5285.0,3885.0\n"
           "13,1328,ＮＥＸＴ　ＦＵＮＤＳ　金価格連動型上場投信,NEXT FUNDS GOLD,L,10,285.5,365.5,205.5\n"
           "14,1329,ｉシェアーズ・コア　日経２２５,ISHARES CORE,L,1,6187.0,7187.0,5187.0\n")

    def test_英語の見出しがデータ行に負けない(self):
        from core import bulk
        df = bulk._df_from_csv_text(self.JAX)
        assert list(df.columns) == ["id", "symbol", "name", "name_en", "margin_class",
                                    "lot_size", "base_px", "max_px", "min_px"]
        assert len(df) == 3, "行が失われている"

    def test_1行目のデータが行として残る(self):
        from core import bulk
        df = bulk._df_from_csv_text(self.JAX)
        assert "1301" in set(df["symbol"]), "見出しに吸われて消えている"

    def test_日本語の見出しは今も勝つ(self):
        from core import bulk
        text = ("説明の行\n"
                "コード,銘柄名,基準値段,制限値幅\n"
                "1301,極洋,4585,700\n")
        df = bulk._df_from_csv_text(text)
        assert list(df.columns) == ["コード", "銘柄名", "基準値段", "制限値幅"]

    def test_注記が先にあっても見出しを見つける(self):
        from core import bulk
        text = ("本資料は参考値です,,,\n"
                ",,,\n"
                "コード,銘柄名,価格,数量\n"
                "1301,極洋,4585,100\n")
        df = bulk._df_from_csv_text(text)
        assert list(df.columns) == ["コード", "銘柄名", "価格", "数量"]
        assert len(df) == 1


class TestJptsPreamble:
    """Japannext の `Market,Date` 2行メタ。

    本体の列数がメタと同じ2列だと（売買単位調整）見出しの判定が引き分けて
    メタ行が列名になり、列 `Market,Date` ／ 中身 `Symbol / Security Name`
    という表になっていた。
    """

    TWO_COL = ("Market,Date\n"
               "NGHT,2026-12-09\n"
               'Symbol,"Security Name"\n'
               '1308,"LISTED INDEX FUND TOPIX"\n'
               '130A,"VERITAS IN SILICO INC."\n')
    WIDE = ("Market,Date\n"
            "DAY,2026-12-09\n"
            "Symbol,Security Name,Base Price,Lower Price Limit\n"
            "1301,KYOKUYO,4535,3835\n")
    TIME_META = ("TIME,2026-12-09 15:00\n"
                 "Symbol,Security Name\n"
                 "1301,KYOKUYO\n")

    def test_2列の表でもメタ行を列名にしない(self):
        from core import bulk
        df = bulk._jpts_csv_df(self.TWO_COL.encode("utf-8"))
        assert "Symbol" in df.columns and "Market" not in df.columns
        assert len(df) == 2

    def test_メタの日付をDate列として残す(self):
        # 中の日付の検査が使うので捨てない
        from core import bulk
        df = bulk._jpts_csv_df(self.TWO_COL.encode("utf-8"))
        assert set(df["Date"]) == {"2026-12-09"}

    def test_本体にDate列があれば上書きしない(self):
        from core import bulk
        text = ("Market,Date\nDAY,2026-12-09\n"
                "Symbol,Date\n1301,2026-12-08\n")
        df = bulk._jpts_csv_df(text.encode("utf-8"))
        assert set(df["Date"]) == {"2026-12-08"}

    def test_列数が多い表はこれまでどおり(self):
        from core import bulk
        df = bulk._jpts_csv_df(self.WIDE.encode("utf-8"))
        assert list(df.columns)[:2] == ["Symbol", "Security Name"]
        assert len(df) == 1

    def test_TIMEメタも落とす(self):
        from core import bulk
        df = bulk._jpts_csv_df(self.TIME_META.encode("utf-8"))
        assert list(df.columns)[:2] == ["Symbol", "Security Name"]
        assert len(df) == 1

    def test_メタだけで中身が無くても落ちない(self):
        from core import bulk
        assert len(bulk._jpts_csv_df(b"Market,Date\nNGHT,2026-12-09\n")) <= 1

    def test_シート名が壊れない(self):
        # 以前は Date 列に銘柄名が入り Japannext_TSE REIT L_… になっていた
        import types

        from core import bulk
        df = bulk._jpts_csv_df(self.TWO_COL.encode("utf-8"))
        job = types.SimpleNamespace(log=lambda *_a: None)
        assert bulk._note_internal_date(job, "x", df) == "2026-12-09"


class TestHeaderlessCsv:
    """見出し行が無いCSV。選んだ行を食べると1行消える。

    Japannext の Web信用情報 は TIME 行の次からいきなりデータが並ぶ。
    これを見出しとして食べていたため、毎回1銘柄が消え、列名もその日の
    1銘柄の値（'1301','KYOKUYO','100.0','LOAN'）になっていた。
    """

    HEADERLESS = ('TIME,2026-12-10 14:44:02\n'
                  '"1301","KYOKUYO",100.0,"LOAN"\n'
                  '"1305","IF TPX",10.0,"LOAN"\n'
                  '"1306","NFTOPIX",10.0,"LOAN"\n')

    def test_1行も失わない(self):
        from core import bulk
        df = bulk._jpts_csv_df(self.HEADERLESS.encode("utf-8"))
        assert len(df) == 3, f"{len(df)}行（1行消えている）"
        assert "1301" in set(df["col_1"])

    def test_連番の列名になる(self):
        from core import bulk
        df = bulk._jpts_csv_df(self.HEADERLESS.encode("utf-8"))
        assert list(df.columns) == ["col_1", "col_2", "col_3", "col_4"]

    def test_列名が日によって変わらない(self):
        # 以前はその日の1銘柄の値が列名になっていた
        from core import bulk
        a = bulk._jpts_csv_df(self.HEADERLESS.encode("utf-8"))
        other = self.HEADERLESS.replace("1301", "9999").replace("KYOKUYO", "ZZZ")
        b = bulk._jpts_csv_df(other.encode("utf-8"))
        assert list(a.columns) == list(b.columns)

    def test_本物の見出しは食べる(self):
        from core import bulk
        text = "symbol,name,lot_size\n1301,KYOKUYO,100\n"
        df = bulk._df_from_csv_text(text)
        assert list(df.columns) == ["symbol", "name", "lot_size"]
        assert len(df) == 1


class TestJaxColumnsStayEnglish:
    """JAXの8本すべてで、列名が1行目のデータにならないこと。

    実物の見出し（すべて英語の短いラベル）を控えとして固定する。
    理由文の「銘柄」や「東証整理銘柄」でデータ行が勝っていた。
    """

    HEADS = {
        "list": "id,symbol,name,name_en,margin_class,lot_size,base_px,max_px,min_px",
        "suspension": "symbol,name,name_en,start_dt,resume_dt,reason",
        "margin_restriction": "symbol,name,name_en,state,reason",
        "ssr": "symbol,name,name_en,trigger_time",
    }
    ROWS = {
        "list": "13,1328,ＮＥＸＴ　ＦＵＮＤＳ　金価格連動型上場投信,NEXT FUNDS GOLD,L,10,285.5,365.5,205.5",
        "suspension": ("690A,ｉシェアーズ 日本株 半導体メーカー,ISHARES MSCI,"
                       "2026-12-10 08:20:00,,金融商品取引所における新規上場銘柄のため"),
        "margin_restriction": "1382,ホーブ,HOB CO. LTD.,PTS信用取引の新規売り・買い禁止,東証整理銘柄",
        "ssr": "338A,ＺｅｎｍｕＴｅｃｈ,ZENMUTECH,2026-12-10T01:52:23Z",
    }

    def test_どの表も見出しが勝つ(self):
        from core import bulk
        for key, head in self.HEADS.items():
            text = head + "\n" + self.ROWS[key] + "\n"
            df = bulk._df_from_csv_text(text)
            assert list(df.columns) == head.split(","), f"{key}: {list(df.columns)}"
            assert len(df) == 1, f"{key}: 行が消えている"

    def test_理由文のヒント語で負けない(self):
        from core import bulk
        text = (self.HEADS["suspension"] + "\n" + self.ROWS["suspension"] + "\n")
        assert bulk._df_from_csv_text(text).columns[0] == "symbol"

    def test_短くてヒント語を含むデータでも負けない(self):
        # 「東証整理銘柄」は6字でヒント語を含むが、見出しが勝つ必要がある
        from core import bulk
        text = (self.HEADS["margin_restriction"] + "\n"
                + self.ROWS["margin_restriction"] + "\n")
        assert bulk._df_from_csv_text(text).columns[0] == "symbol"

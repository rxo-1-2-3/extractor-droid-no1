# -*- coding: utf-8 -*-
"""仲良し君（ストップ高安予想ツール）との約束を固定する。

仲良し君は抽出ロイド君1号が出したファイルを**名前で**見つけ、**列名で**読む。
名前や列名を変えると、こちら側のテストが全部通っていても向こうが静かに壊れる。
だからここで名前と列名を書き留めておき、変わったら落ちるようにする。

**このテストが落ちたら、まず仲良し君側を確認すること。**
直し方は2つしかない。
  1. 変えない（既存の名前・列はそのまま残し、新しい名前・列として足す）
  2. どうしても変えるなら、仲良し君側も同時に直してから、ここを書き換える
「テストが落ちたからテストを直す」は禁止。
"""
import re
import sys

import pytest

sys.path.insert(0, ".")

# ── 仲良し君が名前で探すシート ────────────────────────────────────────
# bulk の払い出し（payload のキー）と、保存ファイル名の一部になる。
PROTECTED_SHEETS = (
    # JAX（JapanAlternativeX）
    "JAX_全銘柄_デイ", "JAX_全銘柄_ナイト",
    "JAX_空売り規制トリガー抵触_デイ", "JAX_空売り規制トリガー抵触_ナイト",
    "JAX_PTS信用取引禁止銘柄",
    # JPX
    "日報_株式相場表", "空売り規制_トリガー抵触", "制限値幅_該当銘柄",
    "売買停止情報", "自己株式立会外買付", "立会外分売", "注意喚起情報",
    "個別銘柄信用取引残高表", "権利落_価格調整",
)

# 「〜一覧」系は名前の一部で探す（JPX側の呼び方が長いことがある）
PROTECTED_PARTS = ("新規上場", "上場廃止", "市場区分の変更", "市場指数")

# ── 仲良し君が名前で探すファイル（形だけ決まっていればよい）──────────
# <> は変わる部分。正規表現にして、作る側の実装がこの形を崩さないか見る。
PROTECTED_FILE_SHAPES = {
    "JPX株価_<コード>.json": r"JPX株価_[0-9A-Z]{4,5}\.json",
    "tdnet_YYYYMMDD.csv": r"tdnet_\d{8}\.csv",
    "抽出roid君1号_jpxquote_*.xlsx": r".+_jpxquote_.+\.xlsx",
    "抽出roid君1号_jpxdetail_*.xlsx": r".+_jpxdetail_.+\.xlsx",
}

# Japannext の FSA四本値 は日付とセッションが名前に入る
JPTS_FSA = ("FSA四本値_夜", "FSA四本値_昼")


def _core_source():
    """core/ のソースを1つにつないだもの。

    定義リストに無く、関数の中で直接書いている名前（市場指数など）もあるので、
    レジストリだけ見ると「消えた」と誤判定する。文字列として残っているかも見る。
    """
    import glob
    out = []
    for p in sorted(glob.glob("core/*.py")):
        with open(p, encoding="utf-8") as f:
            out.append(f.read())
    return "\n".join(out)


def _all_sheet_names():
    """コードが知っているシート名を、出どころを問わず集める。"""
    import core.bulk as B
    names = set()
    for v in vars(B).values():
        if isinstance(v, (list, tuple)):
            for row in v:
                if isinstance(row, (list, tuple)) and row and isinstance(row[0], str):
                    names.add(row[0])
                elif isinstance(row, dict) and isinstance(row.get("sheet"), str):
                    names.add(row["sheet"])
        elif isinstance(v, dict):
            for k, item in v.items():
                if isinstance(k, str):
                    names.add(k)
                if isinstance(item, dict) and isinstance(item.get("sheet"), str):
                    names.add(item["sheet"])
    import core.jpxsources as J
    for v in vars(J).values():
        if isinstance(v, (list, tuple)):
            for row in v:
                if isinstance(row, dict) and isinstance(row.get("sheet"), str):
                    names.add(row["sheet"])
    for lst in B.MODE_ITEMS.values():
        names.update(x for x in lst if isinstance(x, str))
    return names


class TestSheetNames:
    """名前が消えていないか。"""

    @pytest.mark.parametrize("sheet", PROTECTED_SHEETS)
    def test_シート名がコードに残っている(self, sheet):
        assert sheet in _all_sheet_names() or f'"{sheet}"' in _core_source(), (
            f"仲良し君が読む「{sheet}」がコードから消えています。"
            "名前は変えず、新しい名前として足してください。")

    @pytest.mark.parametrize("part", PROTECTED_PARTS)
    def test_名前の一部で残っている(self, part):
        got = [n for n in _all_sheet_names() if part in n]
        assert got or part in _core_source(), f"「{part}」を含むシートがありません"

    @pytest.mark.parametrize("part", JPTS_FSA)
    def test_Japannextの四本値の名前が残っている(self, part):
        got = [n for n in _all_sheet_names() if part in n]
        assert got, f"「{part}」を含むシートがありません"

    def test_モードの項目一覧から選べる(self):
        """画面の項目として出ていること（選べないと取得されない）。"""
        import core.bulk as B
        flat = {x for lst in B.MODE_ITEMS.values() for x in lst}
        for sheet in ("JAX_全銘柄_デイ", "JAX_PTS信用取引禁止銘柄", "JAX_株式相場表"):
            assert sheet in flat, f"{sheet} が MODE_ITEMS に無い"


class TestFileShapes:
    """ファイル名の形が崩れていないか。"""

    def test_出力ファイルの接頭辞(self):
        from core.exporter import OUTPUT_PREFIX, _prefix
        assert OUTPUT_PREFIX == "抽出roid君1号"
        assert _prefix() == "抽出roid君1号"

    @pytest.mark.parametrize("label,pat", list(PROTECTED_FILE_SHAPES.items()))
    def test_形の見本が自分の正規表現に合う(self, label, pat):
        """正規表現の書き間違い自体を防ぐ（見本が合わなければ regex が悪い）。"""
        sample = {
            "JPX株価_<コード>.json": "JPX株価_7203.json",
            "tdnet_YYYYMMDD.csv": "tdnet_20261211.csv",
            "抽出roid君1号_jpxquote_*.xlsx": "抽出roid君1号_jpxquote_20261211_0930.xlsx",
            "抽出roid君1号_jpxdetail_*.xlsx": "抽出roid君1号_jpxdetail_20261211_0930.xlsx",
        }[label]
        assert re.fullmatch(pat, sample)

    def test_出力名はモードと日時でできている(self):
        """抽出roid君1号_<モード>_<日時>.xlsx の形。"""
        src = open("core/exporter.py", encoding="utf-8").read()
        assert "_prefix()" in src and "mode" in src

    def test_tdnetの保存名(self):
        """tdnet_<公開日YYYYMMDD>.csv。_save_raw に日付を渡して作る。"""
        src = open("core/tdnet.py", encoding="utf-8").read()
        assert '_save_raw("tdnet", kaiji_date, ".csv"' in src, (
            "tdnet_<日付>.csv の作り方が変わっています")


class TestColumns:
    """列名が変わっていないか。整えた版は別シート・別列として足す約束。"""

    def test_JAX株式相場表の列(self):
        from core.jaxquote import COLUMNS
        assert COLUMNS == ("種類", "産業部門", "コード", "銘柄名",
                           "夜_始値", "夜_高値", "夜_安値", "夜_終値",
                           "昼_始値", "昼_高値", "昼_安値", "昼_終値",
                           "総売買数量", "総売買代金"), (
            "JAX_株式相場表 の列名が変わっています。"
            "整えた列は別の名前で足してください。")

    def test_相場情報の列(self):
        import core.bulk as B
        assert B._PI_COLS == ("銘柄コード", "状態", "有価証券の種類", "売買単位",
                              "始値", "高値", "安値", "直近値", "売買高")

    def test_値幅拡大の列(self):
        """制限値幅_該当銘柄 から作る表の列。"""
        from core import limitexpand
        src = open("core/limitexpand.py", encoding="utf-8").read()
        for c in ("拡大の開始日", "通常に戻る日", "戻る判定の理由", "戻る判定に見た日"):
            assert c in src, f"{c} が消えています"
        assert limitexpand


class TestManifest:
    """取得記録は毎回出す。失敗も残す。"""

    def test_schemaは変えない(self):
        from core.manifest import SCHEMA
        assert SCHEMA == "extractor-manifest/1"

    def test_既定で有効(self):
        from core.settings import DEFAULT_SETTINGS
        assert DEFAULT_SETTINGS.get("manifest_enabled", True) is True

    def test_filesキーは残す(self):
        """仲良し君は files を読む。足すのはよいが消さない。"""
        src = open("core/manifest.py", encoding="utf-8").read()
        assert '"files"' in src


class TestTidySheetsAreAdditive:
    """整形版は**足すだけ**。元のシート名と列は触らない。"""

    def test_整形の接尾辞(self):
        from core.twolevel import TIDY_SUFFIX
        assert TIDY_SUFFIX == "_整形"

    def test_保護シートに整形版を作っても元は残る(self):
        import pandas as pd
        from core import bulk
        import types
        j = types.SimpleNamespace(logs=[])
        j.log = lambda lv, m: None
        orig = pd.DataFrame([{"a": 1}])
        p = {"JAX_全銘柄_デイ": orig}
        bulk.add_tidy_sheet(j, p, "JAX_全銘柄_デイ", b"", ".xlsx")
        assert p["JAX_全銘柄_デイ"] is orig

    def test_整形版は別名になる(self):
        from core.twolevel import tidy_name
        for s in PROTECTED_SHEETS:
            assert tidy_name(s) != s

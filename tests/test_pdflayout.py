"""統計PDFを文字の位置から読む（core/pdflayout.py・2026-12-15）。

見本の tests/fixtures/stat_table_sample.pdf は JPX・名証の月報の形をまねた架空の数字。
"""
from pathlib import Path

import pandas as pd
import pytest

from core import pdflayout as L

SAMPLE = (Path(__file__).parent / "fixtures" / "stat_table_sample.pdf").read_bytes()


def test_まとめの見出しと単位で列名を付け空欄もずれない():
    title, df = L.read_pdf(SAMPLE)[0]
    assert title.startswith("2-1")
    assert list(df.columns) == ["表題", "区分", "売買高_合計(千株)", "売買高_プライム(千株)", "売買高_グロース(千株)",
                                "売買代金_合計(百万円)", "売買代金_プライム(百万円)", "売買代金_グロース(百万円)"]
    assert df["区分"].tolist() == ["2024", "2025", "2025-10", "2025-11", "2025-12"]
    last = df.iloc[-1]
    assert pd.isna(last["売買高_プライム(千株)"])                # 空欄の列に隣の数が入らない
    assert last["売買高_グロース(千株)"] == "4,554,779"
    assert L.table_key(title, 0) == "2-1"


def test_離れた符号と左の項目と週の区切りを読む():
    title, df = L.read_pdf(SAMPLE)[1]
    assert df["差引き"].tolist() == ["-73", "-174", "-50", "-7"]
    assert df["区分"].tolist() == ["2026-05", "2026-06", "2026-07", "2026-10-05～2026-10-09"]
    assert df["項目"].tolist()[2:] == ["売買高", "売買高"]


def test_区分の年月日():
    ctx = {}
    assert L._label_parts("2025", ctx) == "2025"
    assert L._label_parts("2025 10", ctx) == "2025-10"
    assert L._label_parts("11", ctx) == "2025-11"
    assert L._label_parts("2021.4～2022.3", ctx) == "2021.4～2022.3"
    ctx = {"daily": True}
    assert L._label_parts("2026 10.1", ctx) == "2026-10-01"
    assert L._label_parts("2", ctx) == "2026-10-02"
    assert L._label_parts("水 産 ・ 農 林 業", {}) == "水産・農林業"


def test_文書のPDFを表と見分ける():
    doc = pd.DataFrame([["", "", ""]], columns=["指 数 で す 。", "に 上", "は 、_なし"])
    assert L.looks_like_document(doc)
    table = pd.DataFrame([["1301", "極洋", "スタンダード"]], columns=["コード", "銘柄名", "市場区分"])
    assert not L.looks_like_document(table)


def test_横に並んだ構成銘柄の組を縦に並べ直す():
    df = pd.DataFrame([["4911", "資生堂", "化学", "PBR", "", "7203", "トヨタ", "輸送用機器", "ES", "新"]],
                      columns=["コード_1878", "銘柄名_大東建託", "業種_不動産業", "選定基準_ES", "新",
                               "コード_4911", "銘柄名_資生堂", "業種_化学", "選定基準_PBR", "新_1"])
    out = L.unstack_code_groups(df)
    assert list(out.columns) == ["コード", "銘柄名", "業種", "選定基準", "新"]
    assert out["コード"].tolist() == ["1878", "4911", "4911", "7203"]


def test_細切れの旧新の列をつなぎ直す():
    df = pd.DataFrame([["1", "1301", "極洋", "TOPIX Small", "2", "TOPIX", "Small 1"],
                       ["2", "1332", "ニッスイ", "TOPIX Mid40", "0", "TOPIX", "Mid400"],
                       ["", "Research, I", "nc.", "", "", "", ""]],
                      columns=["No.", "コード", "銘柄名_旧（2", "銘柄名_025年10月7日", "銘柄名_時点） 新（20",
                               "銘柄名_25年10", "銘柄名_月31日"])
    out = L.fix_old_new_columns(df)
    assert list(out.columns) == ["No.", "コード", "銘柄名", "旧（2025年10月7日時点）", "新（2025年10月31日時点）"]
    assert out.values.tolist() == [["1", "1301", "極洋", "TOPIX Small 2", "TOPIX Small 1"],
                                   ["2", "1332", "ニッスイ", "TOPIX Mid400", "TOPIX Mid400"]]


class _Page:
    def __init__(self, text):
        self.text = text

    def extract_text(self):
        return self.text


class _Pdf:
    def __init__(self, text):
        self.pages = [_Page(text)]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _fake_pdf(monkeypatch, text):
    import pdfplumber
    monkeypatch.setattr(pdfplumber, "open", lambda *a, **k: _Pdf(text))


def test_月報16の異動一覧(monkeypatch):
    _fake_pdf(monkeypatch, "16 異動会社・異動銘柄等一覧 (2026年10月)\n新規上場\nNew Listings\n"
                           "プライム 2026.10.01 641A ＮＯＫ Ｇｒｏｕｐ NOK Group Corporation\n"
                           "Prime 2026.10.01 642A キューデンホールディングス KYUDEN Holdings Inc.\n"
                           "商号変更 ( )内は旧商号\n"
                           "プライム 2026.10.01 2108 ニッテン Nitten Co.,Ltd. (日本甜菜製糖 Nippon Beet Sugar Manufacturing Co.,Ltd.)\n"
                           "株式会社東京証券取引所\n")
    df = L.read_event_list(b"%PDF")
    assert df[["事象", "区分", "月日", "コード", "銘柄名"]].values.tolist() == [
        ["新規上場", "プライム", "2026-10-01", "641A", "ＮＯＫ Ｇｒｏｕｐ"],
        ["新規上場", "プライム", "2026-10-01", "642A", "キューデンホールディングス"],
        ["商号変更", "プライム", "2026-10-01", "2108", "ニッテン"]]
    assert df.iloc[2]["備考"].startswith("日本甜菜製糖")


def test_月報17の権利落一覧(monkeypatch):
    _fake_pdf(monkeypatch, "プライム 6036 ＫｅｅＰｅｒ技研 KeePer Technical Laboratory Co.,Ltd. 2026.10.29 2026.10.31 1:2 株式分割\n"
                           "6787 メイコー Meiko Electronics Co.,Ltd. 2026.10.29 2026.11.01 1:2 株式分割\n"
                           "スタンダード 7477 ムラキ MURAKI CORPORATION 2026.10.09 2026.10.13 臨時株主総会の議決権の行使\n")
    df = L.read_rights_list(b"%PDF")
    assert df[["区分", "コード", "銘柄名", "権利落ち日", "分割比率（割当率）"]].values.tolist() == [
        ["プライム", "6036", "ＫｅｅＰｅｒ技研", "2026-10-29", "1:2 株式分割"],
        ["プライム", "6787", "メイコー", "2026-10-29", "1:2 株式分割"],
        ["スタンダード", "7477", "ムラキ", "2026-10-09", "臨時株主総会の議決権の行使"]]


def test_読み直した版は横結合に入れない():
    from core import bulk

    class J:
        def log(self, *a):
            pass
    a = pd.DataFrame({"コード": ["1301", "1332"], "値": ["1", "2"]})
    b = a.copy()
    b.attrs["no_merge"] = True
    master, used = bulk._merge_by_code(J(), {"元": a, "元_一覧": b})
    assert used == ["元"]


def test_12月のあとの年の無い月は次の年にする():
    # 名証の月報債券：「2025 10・11・12・1・2…」の1月以降が2025年のままだった（2026-12-16）
    ctx = {}
    got = [L._label_parts(t, ctx) for t in ["2025 10", "11", "12", "1", "2"]]
    assert got == ["2025-10", "2025-11", "2025-12", "2026-01", "2026-02"]
    # 項目ごとに同じ年の月をくり返す表（5月に戻る）は年を進めない
    ctx = {}
    got = [L._label_parts(t, ctx) for t in ["2026 5", "6", "9", "5"]]
    assert got[-1] == "2026-05"


def test_項目の名前はまとまり全体に付け直す():
    import pandas as pd
    df = pd.DataFrame({"項目": ["", "", "売買高", "売買高", "売買高", "売買代金", "売買代金"],
                       "区分": ["2026-05", "2026-06", "2026-07", "2026-05", "2026-06", "2026-07", "2026-08"],
                       "値": list("abcdefg")})
    # 1つ目のまとまり（5〜7月）は「売買高」、2つ目（5月〜）は「売買代金」
    out = L.fix_sections(df)
    assert out["項目"].tolist() == ["売買高"] * 3 + ["売買代金"] * 4


def test_右端にくり返した年月の列は落とす():
    import pandas as pd
    df = pd.DataFrame({"区分": ["2025", "2025-10", "2026-01"], "値": ["1", "2", "3"],
                       "or Month": ["2025", "", ""], "列13": ["", "10", "1"]})
    assert list(L.drop_label_copies(df).columns) == ["区分", "値"]


def test_見出しが込み入った表は決まった名前を付ける():
    df = pd.DataFrame([["2-7 プログラム売買の状況", "2023"] + [str(i) for i in range(12)]],
                      columns=["表題", "区分"] + [f"c{i}" for i in range(12)])
    out = L.known_names("2-7", df)
    assert list(out.columns)[2] == "プログラム売買_売(A)(千株)" and list(out.columns)[-1] == "ポジション倍率_(D-C)/F(倍)"
    assert L.known_names("2-7", df.iloc[:, :5]) is not None           # 列の数が合わなければそのまま
    assert list(L.known_names("2-7", df.iloc[:, :5]).columns) == list(df.columns[:5])

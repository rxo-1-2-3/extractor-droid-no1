# -*- coding: utf-8 -*-
"""株券等貸借取引状況（週間）の取得（core/kabutaiw.py）。通信は差し替える。

本物の一覧ページ（tests/fixtures/jsda_kabutaiw_index.html）と、
本物と同じ2段ヘッダーの形に作ったExcelで検査する。
"""

import io
import threading
from pathlib import Path

import pandas as pd
import pytest

from core import kabutaiw as K

FIXTURE = Path(__file__).parent / "fixtures" / "jsda_kabutaiw_index.html"
INDEX_HTML = FIXTURE.read_text(encoding="utf-8")


def make_xlsx(sheets):
    """本物と同じ形（表題3行＋2段ヘッダー＋データ）のExcelを作る。"""
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        for name, rows in sheets.items():
            pd.DataFrame(rows).to_excel(w, sheet_name=name, index=False, header=False)
    return buf.getvalue()


# 本物の並び：銘柄名 / コード / 担保 / 貸付残高(数量,前週比,金額,前週比) / 借入残高（自己）…
HEAD_TOP = ["銘柄別株券等貸借週末残高", None, None, None, None, None, None, None]
HEAD_SUB = ["（令和 8年11月27日報告分）", None, None, None, None, None, None, None]
COLS_TOP = ["銘柄名", "コード", "担保", "貸付残高", None, None, None, "借入残高（自己）"]
COLS_SUB = [None, None, None, "数量", "前週比", "金額", "前週比", "数量"]
ROW_A = ["極          洋", 13010, "有担保", 200445, 7400, 905, 30, 31158]
ROW_B = ["ＮＧＫ株式会社", "53330", "無担保", 100, 10, 2, 1, 0]
ROW_SUM = ["合計", None, None, 300545, 7410, 907, 31, 31158]

BASIC = {"残高（株券等（上場））": [HEAD_TOP, HEAD_SUB, [None] * 8,
                            COLS_TOP, COLS_SUB, ROW_A, ROW_B, ROW_SUM]}


class TestParseIndex:
    def test_本物の一覧からリンクを拾う(self):
        got = K.parse_index(INDEX_HTML)
        assert len(got) == 9
        assert {r["kind"] for r in got} == {"j", "s", "z"}

    def test_新しい順に並ぶ(self):
        got = K.parse_index(INDEX_HTML)
        dates = [r["date"] for r in got]
        assert dates == sorted(dates, reverse=True)

    def test_絶対URLにする(self):
        got = K.parse_index(INDEX_HTML)
        assert got[0]["url"].startswith("https://www.jsda.or.jp/shiryoshitsu/toukei/kabu-taiw/")
        assert got[0]["url"].endswith(".xlsx")

    def test_種類の名前が付く(self):
        got = K.parse_index(INDEX_HTML)
        labels = {r["kind"]: r["label"] for r in got}
        assert labels["z"] == "銘柄別_週末残高"
        assert labels["s"] == "銘柄別_週間新規成約高"
        assert labels["j"] == "株券等貸借取引状況表"

    def test_重複を落とす(self):
        got = K.parse_index(INDEX_HTML + INDEX_HTML)
        assert len(got) == 9

    def test_リンクが無ければ空(self):
        assert K.parse_index("<html><body>なにもない</body></html>") == []


class TestSheetName:
    def test_31字に収まる(self):
        for sub in ("残高（株券等（上場））", "残高（株券等（その他））", "状況（株券等）"):
            for kind in "jsz":
                assert len(K.sheet_name("20261127", kind, sub)) <= 31

    def test_週と種類と内訳が残る(self):
        assert K.sheet_name("20261127", "z", "残高（株券等（上場））") == "貸借1127_残高_上場"
        assert K.sheet_name("20261127", "s", "新規（株券等（その他））") == "貸借1127_新規_その他"

    def test_種類と同じ意味の内訳は付けない(self):
        assert K.sheet_name("20261127", "j", "状況（株券等）") == "貸借1127_状況"

    def test_内訳が無いとき(self):
        assert K.sheet_name("20261127", "z") == "貸借1127_残高"

    def test_週が違えば名前も違う(self):
        a = K.sheet_name("20261127", "z", "残高（株券等（上場））")
        b = K.sheet_name("20261120", "z", "残高（株券等（上場））")
        assert a != b


class TestTidy:
    def test_2段ヘッダーを平らにする(self):
        df = K.tidy(K.read_sheets(make_xlsx(BASIC))["残高（株券等（上場））"])
        assert "貸付残高_数量" in df.columns
        assert "貸付残高_金額" in df.columns

    def test_前週比が何の前週比か分かる(self):
        # 素直に連結すると「貸付残高_前週比」が2つできて #2 になり意味が消える
        df = K.tidy(K.read_sheets(make_xlsx(BASIC))["残高（株券等（上場））"])
        assert "貸付残高_数量_前週比" in df.columns
        assert "貸付残高_金額_前週比" in df.columns
        assert not [c for c in df.columns if str(c).endswith("#2")]

    def test_コードを4桁の文字列にする(self):
        df = K.tidy(K.read_sheets(make_xlsx(BASIC))["残高（株券等（上場））"])
        assert df["証券コード"].tolist() == ["1301", "5333"]
        assert all(isinstance(v, str) for v in df["証券コード"])

    def test_証券コードが先頭に来る(self):
        df = K.tidy(K.read_sheets(make_xlsx(BASIC))["残高（株券等（上場））"])
        assert list(df.columns)[0] == "証券コード"

    def test_銘柄名の詰め物スペースを詰める(self):
        df = K.tidy(K.read_sheets(make_xlsx(BASIC))["残高（株券等（上場））"])
        assert df["銘柄名"].tolist()[0] == "極洋"

    def test_合計行を落とす(self):
        # コードが無い行（合計・注記）は残すと集計を二重に数える
        df = K.tidy(K.read_sheets(make_xlsx(BASIC))["残高（株券等（上場））"])
        assert len(df) == 2
        assert "合計" not in df["銘柄名"].tolist()

    def test_値はそのまま(self):
        df = K.tidy(K.read_sheets(make_xlsx(BASIC))["残高（株券等（上場））"])
        assert df.iloc[0]["貸付残高_数量"] == 200445
        assert df.iloc[0]["貸付残高_数量_前週比"] == 7400

    def test_ヘッダーが見つからなければそのまま返す(self):
        df = pd.DataFrame([[1, 2], [3, 4]])
        assert K.tidy(df) is df

    def test_空の表で落ちない(self):
        empty = pd.DataFrame()
        assert K.tidy(empty) is empty
        assert K.tidy(None) is None


class TestWeeks:
    def test_既定は1週(self):
        assert K.weeks_back({}) == 1
        assert K.weeks_back(None) == 1

    def test_指定できる(self):
        assert K.weeks_back({"kabutaiw_weeks": 4}) == 4
        assert K.weeks_back({"kabutaiw_weeks": "8"}) == 8

    def test_範囲に収める(self):
        assert K.weeks_back({"kabutaiw_weeks": 0}) == 1
        assert K.weeks_back({"kabutaiw_weeks": -5}) == 1
        assert K.weeks_back({"kabutaiw_weeks": 999}) == 52

    def test_読めない値は1(self):
        assert K.weeks_back({"kabutaiw_weeks": "たくさん"}) == 1


class FakeJob:
    def __init__(self, **opts):
        self.logs = []
        self.opts = opts
        self.done = 0
        self.total = 0
        self.rows = 0
        self.stop_flag = threading.Event()

    def log(self, level, msg):
        self.logs.append((level, msg))

    def text(self):
        return "\n".join(m for _, m in self.logs)


@pytest.fixture()
def net(monkeypatch, tmp_path):
    """通信を差し替える。一覧ページと3本のExcelを返す。"""
    from core import bulk, cache
    monkeypatch.setattr(bulk, "RAW_DIR", str(tmp_path), raising=False)
    monkeypatch.setattr(cache, "RAW_DIR", str(tmp_path), raising=False)
    monkeypatch.setattr(bulk.store, "register_bulk_file", lambda *a, **k: None)
    calls = []
    xlsx = make_xlsx(BASIC)

    def fake(url, timeout=30, max_hops=4, headers=None):
        calls.append(url)
        if url.endswith("index.html"):
            return INDEX_HTML.encode("utf-8")
        if url.endswith(".xlsx"):
            return xlsx
        raise OSError(f"404 {url}")

    monkeypatch.setattr(bulk, "fetch_public_url", fake)
    return calls


class TestFetch:
    def test_最新の週だけ取る(self, net):
        job = FakeJob(kabutaiw_weeks=1, reuse_raw=False, kabutaiw_timeseries=False)
        out = K.fetch_kabutaiw(job)
        assert len(out) == 3                       # j / s / z の3本
        assert net[0].endswith("index.html")
        assert len([u for u in net if u.endswith(".xlsx")]) == 3
        assert all("1127" in k for k in out)

    def test_週数を増やすと増える(self, net):
        job = FakeJob(kabutaiw_weeks=2, reuse_raw=False, kabutaiw_timeseries=False)
        K.fetch_kabutaiw(job)
        assert len([u for u in net if u.endswith(".xlsx")]) == 6

    def test_行数を数える(self, net):
        job = FakeJob(kabutaiw_weeks=1, reuse_raw=False, kabutaiw_timeseries=False)
        K.fetch_kabutaiw(job)
        assert job.rows == 6                       # 2行 × 3ファイル
        assert "合計 6行" in job.text()

    def test_一覧が開けないとき(self, monkeypatch, net):
        from core import bulk
        monkeypatch.setattr(bulk, "fetch_public_url",
                            lambda *a, **k: (_ for _ in ()).throw(OSError("つながらない")))
        job = FakeJob()
        out = K.fetch_kabutaiw(job)
        assert "エラー" in list(out["株券等貸借"].columns)
        assert "一覧ページが開けません" in job.text()

    def test_リンクが無いとき(self, monkeypatch, net):
        from core import bulk
        monkeypatch.setattr(bulk, "fetch_public_url",
                            lambda *a, **k: b"<html><body>none</body></html>")
        job = FakeJob()
        out = K.fetch_kabutaiw(job)
        assert "リンクなし" in str(out["株券等貸借"].to_dict())

    def test_1本失敗しても他を続ける(self, monkeypatch, net):
        from core import bulk
        real = bulk.fetch_public_url

        def flaky(url, timeout=30, max_hops=4, headers=None):
            if url.endswith("z.xlsx"):
                raise OSError("壊れている")
            return real(url, timeout, max_hops, headers)

        monkeypatch.setattr(bulk, "fetch_public_url", flaky)
        job = FakeJob(kabutaiw_weeks=1, reuse_raw=False, kabutaiw_timeseries=False)
        out = K.fetch_kabutaiw(job)
        assert len(out) == 3
        bad = [v for v in out.values() if "エラー" in list(v.columns)]
        assert len(bad) == 1

    def test_停止を聞く(self, net):
        job = FakeJob(kabutaiw_weeks=1, reuse_raw=False, kabutaiw_timeseries=False)
        job.stop_flag.set()
        K.fetch_kabutaiw(job)
        assert "中断" in job.text()
        assert len([u for u in net if u.endswith(".xlsx")]) == 0

    def test_原本を再利用すれば通信しない(self, net):
        job = FakeJob(kabutaiw_weeks=1, reuse_raw=True, kabutaiw_timeseries=False)
        K.fetch_kabutaiw(job)
        first = len([u for u in net if u.endswith(".xlsx")])
        job2 = FakeJob(kabutaiw_weeks=1, reuse_raw=True, kabutaiw_timeseries=False)
        K.fetch_kabutaiw(job2)
        second = len([u for u in net if u.endswith(".xlsx")]) - first
        assert first == 3 and second == 0
        assert "原本の再利用で 3件" in job2.text()


class TestMode:
    def test_モードとして登録されている(self):
        from core.bulk import BULK
        from core.settings import MODES
        assert "kabutaiw" in BULK
        assert MODES["kabutaiw"]["label"] == "株券等貸借 週間（日証協）"
        assert MODES["kabutaiw"]["gate"] == "kabutaiw_enabled"

    def test_既定でオン(self):
        from core.settings import DEFAULT_SETTINGS
        assert DEFAULT_SETTINGS["kabutaiw_enabled"] is True
        assert DEFAULT_SETTINGS["kabutaiw_weeks"] == 1

    def test_取得先は日証協だけ(self):
        assert K.INDEX_URL.startswith("https://www.jsda.or.jp/")


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))


class TestTimeseries:
    """週次集計の時系列（1ファイル・2011年から約830週）。

    一覧ページに並ぶ個別xlsxは直近5か月（約22週）しか残らないので、
    kabutaiw_weeks をいくら増やしても過去には届かない。
    過去はこの時系列ファイルと半期アーカイブにしかない。
    """

    def test_既定で取る(self):
        assert K.timeseries_on({}) is True
        assert K.timeseries_on(None) is True

    def test_切れる(self):
        for v in (False, "false", "0", "off", "no"):
            assert K.timeseries_on({"kabutaiw_timeseries": v}) is False

    def test_4つの表を読む(self):
        import io

        import pandas as pd
        buf = io.BytesIO()
        with pd.ExcelWriter(buf) as w:
            for name in K.TIMESERIES_SHEETS:
                pd.DataFrame([
                    ["株券等貸借取引状況表", None, None],
                    ["１．週間新規成約高", None, None],
                    [None, "取引所上場銘柄", "その他"],
                    ["平成23年1月7日報告分", "100", "200"],
                    ["2026年11月27日報告分", "300", "400"],
                ]).to_excel(w, sheet_name=name[:31], index=False, header=False)
        got = K.read_timeseries(buf.getvalue())
        assert len([k for k in got if not k.endswith("_整形")]) == 4
        for name in K.TIMESERIES_SHEETS.values():
            df = got[name]
            assert list(df["報告週"]) == ["平成23年1月7日報告分", "2026年11月27日報告分"]
            assert list(df.columns)[1] == "列1"            # 元のシートの列名は今までどおり
            # 見出しをつないだ版も足す（2026-12-16）
            tidy = got[name + "_整形"]
            assert list(tidy.columns) == ["報告週", "取引所上場銘柄", "その他"]
            assert tidy.iloc[0]["取引所上場銘柄"] == 100

    def test_見出しだけで中身が無ければ出さない(self):
        import io

        import pandas as pd
        buf = io.BytesIO()
        with pd.ExcelWriter(buf) as w:
            for name in K.TIMESERIES_SHEETS:
                pd.DataFrame([["株券等貸借取引状況表"], ["１．週間新規成約高"]]).to_excel(
                    w, sheet_name=name[:31], index=False, header=False)
        assert K.read_timeseries(buf.getvalue()) == {}

    def test_壊れたファイルでも落ちない(self):
        assert K.read_timeseries(b"not an excel") == {}
        assert K.read_timeseries(b"") == {}

    def test_URLは公式のfilesの下(self):
        assert K.TIMESERIES_URL.startswith("https://www.jsda.or.jp/")
        assert K.TIMESERIES_URL.endswith("kabutai_jikeiretsu.xlsx")


class TestArchives:
    """半期アーカイブzip（1本約40MB・2011年から）。"""

    def test_既定では取らない(self):
        assert K.archive_halves({}) == 0
        assert K.archive_halves(None) == 0

    def test_本数を指定できる(self):
        assert K.archive_halves({"kabutaiw_archives": 3}) == 3
        assert K.archive_halves({"kabutaiw_archives": "5"}) == 5

    def test_読めない値や範囲外は丸める(self):
        assert K.archive_halves({"kabutaiw_archives": "たくさん"}) == 0
        assert K.archive_halves({"kabutaiw_archives": -1}) == 0
        assert K.archive_halves({"kabutaiw_archives": 999}) == 32

    # 実物の一覧ページの形。2011〜2015上期の9本には (20150831r) が付き、
    # まだ締まっていない当期のzipは存在しない。日付から組み立てると404になる。
    INDEX = """
      <a href="./files/202601-06.zip">2026年1〜6月</a>
      <a href="./files/202507-12.zip">2025年7〜12月</a>
      <a href="./files/201507-12.zip">2015年7〜12月</a>
      <a href="./files/201501-06(20150831r).zip">2015年1〜6月</a>
      <a href="./files/201101-06(20150831r).zip">2011年1〜6月</a>
      <a href="./files/20261127j.xlsx">週別</a>
    """

    def test_一覧ページから拾う(self):
        got = K.archive_urls(self.INDEX)
        assert [l for l, _u in got] == ["202601-06", "202507-12", "201507-12",
                                        "201501-06", "201101-06"]

    def test_接尾辞つきの本物のURLを使う(self):
        got = dict(K.archive_urls(self.INDEX))
        assert got["201101-06"].endswith("201101-06(20150831r).zip")
        assert got["202601-06"].endswith("202601-06.zip")

    def test_ラベルに接尾辞を混ぜない(self):
        # 保存名に使うので (20150831r) が混ざると原本のファイル名が汚れる
        for label, _u in K.archive_urls(self.INDEX):
            assert "(" not in label and len(label) == 9

    def test_当期の存在しないzipを作らない(self):
        assert not any("202607-12" in u for _l, u in K.archive_urls(self.INDEX))

    def test_本数で絞れる(self):
        assert len(K.archive_urls(self.INDEX, limit=2)) == 2

    def test_週別xlsxをzipと間違えない(self):
        assert not any("20261127j" in u for _l, u in K.archive_urls(self.INDEX))

    def test_リンクが無ければ空(self):
        assert K.archive_urls("<p>準備中</p>") == []

    def test_URLは公式のfilesの下(self):
        for _l, u in K.archive_urls(self.INDEX):
            assert u.startswith("https://www.jsda.or.jp/shiryoshitsu/toukei/kabu-taiw/files/")
            assert u.endswith(".zip")

    def test_設定として保存できる(self):
        from core.preferences import validate_preferences
        got = validate_preferences({"kabutaiw_archives": 4, "kabutaiw_timeseries": False})
        assert got["kabutaiw_archives"] == 4
        assert got["kabutaiw_timeseries"] is False

    def test_設定画面にラベルと説明がある(self):
        from core.preferences import settings_fields
        found = {f["key"]: f for fs in settings_fields().values() for f in fs}
        for key in ("kabutaiw_weeks", "kabutaiw_timeseries", "kabutaiw_archives"):
            assert found[key]["label"] != key, f"{key} のラベルがキー名のまま"
            assert found[key]["help"], f"{key} の説明が無い"


class TestJsdaSeries:
    """日証協の15系列のうち、どれを取ってどれを取らないか。

    `taishaku` は名前が「貸借」だが中身は債券貸借取引残高等状況で、株ではない。
    一度 README に株向けと書いてしまったので、取り違えないよう控えを残す。
    """

    def test_株に効く2本が入っている(self):
        from core.jpxsources import JSDA_FILE_TARGETS
        sheets = [t["sheet"] for t in JSDA_FILE_TARGETS]
        assert "JSDA_個人の売買状況" in sheets
        assert "JSDA_外国株式信用取引" in sheets

    def test_公社債の系列は入れない(self):
        from core.jpxsources import JSDA_FILE_TARGETS
        urls = " ".join(t["url"] for t in JSDA_FILE_TARGETS)
        # taishaku＝債券貸借、psj＝期限前償還、tentoubaibai/hakkou/toushika/shurui＝公社債
        for series in ("taishaku", "psj", "tentoubaibai", "hakkou",
                       "toushika", "shurui", "jyouken", "sentaku", "kokunai"):
            assert f"/toukei/{series}/" not in urls, f"{series} は公社債の統計"

    def test_非上場やCFDも入れない(self):
        from core.jpxsources import JSDA_FILE_TARGETS
        urls = " ".join(t["url"] for t in JSDA_FILE_TARGETS)
        for series in ("kabucommunity", "cfd", "shin-nisa-chousa"):
            assert f"/toukei/{series}/" not in urls

    def test_市場外売買はoffexchが持つので重複させない(self):
        from core.jpxsources import JSDA_FILE_TARGETS
        urls = " ".join(t["url"] for t in JSDA_FILE_TARGETS)
        assert "/toukei/jyougai" not in urls
        from core.settings import MODES
        assert "offexch" in MODES

    def test_年別アーカイブは任意項目(self):
        from core.jpxsources import JSDA_FILE_TARGETS
        for t in JSDA_FILE_TARGETS:
            if t["sheet"].startswith("JSDA_外国株式信用取引_"):
                assert t.get("optional") is True, f"{t['sheet']} が既定オンになっている"

    def test_項目選択と形式カタログに出る(self):
        from core import formats
        from core.bulk import MODE_ITEMS
        from core.jpxsources import JSDA_FILE_TARGETS
        items, cat = MODE_ITEMS["jpx"], formats.catalog()["jpx"]
        for t in JSDA_FILE_TARGETS:
            assert t["sheet"] in items, f"{t['sheet']} が項目選択に出ない"
            assert cat.get(t["sheet"]), f"{t['sheet']} の形式が分からない"


class TestArchiveContents:
    """半期アーカイブの中身。古い週は旧 .xls で、2011〜2026の15年分が混ざる。"""

    def test_旧xlsでも読める(self):
        import io

        import pandas as pd
        buf = io.BytesIO()
        pd.DataFrame([["コード", "銘柄名"], ["1301", "極洋"]]).to_excel(
            buf, index=False, header=False)
        got = K.read_sheets(buf.getvalue())
        assert got and any(len(v) for v in got.values())

    def test_zipでないものに爆弾ガードをかけない(self):
        # アーカイブの古い週は旧 .xls（OLE）。zip前提のガードで BadZipFile になっていた
        try:
            K.read_sheets(b"\xd0\xcf\x11\xe0" + b"\x00" * 64)
        except Exception as e:
            assert "not a zip file" not in str(e).lower(), "OLEをzip扱いしている"

    def test_年をまたぐシート名が衝突しない(self):
        # 2011-01-07 と 2026-01-07 は月日が同じ。年を入れないと週が消える
        a = K.sheet_name("20110107", "j", with_year=True)
        b = K.sheet_name("20260107", "j", with_year=True)
        assert a != b and "2011" in a and "2026" in b

    def test_既存のシート名は変えない(self):
        # 下流（仲良し君）が読む名前なので既定の形を動かさない
        assert K.sheet_name("20261127", "j") == "貸借1127_状況"
        assert K.sheet_name("20261127", "z", "残高（株券等（上場））") == "貸借1127_残高_上場"

    def test_年ありでも31字に収まる(self):
        for sub in ("", "残高（株券等（上場））", "新規（株券等（その他））"):
            for kind in K.KINDS:
                n = K.sheet_name("20110107", kind, sub, with_year=True)
                assert len(n) <= 31, f"{n} が{len(n)}字"

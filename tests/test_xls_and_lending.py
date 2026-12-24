"""旧Excel（.xls）の読み込みと、日証協の貸借アーカイブの積み方。

2026-12-12 の実行ログ：利用者のPCは xlrd 1.2.0 で、pandas の read_excel は
「xlrd 2.0.1 以上が要る」と言って .xls を1つも読まなかった。
日証協の貸借アーカイブ（2011〜2025年）約2,300ファイル、JPXの空売り残高・裁定取引の
整形が、黙って読めないまま進んでいた。
"""
import io
import threading
import zipfile
from pathlib import Path

import pandas as pd
import pytest

from core import bulk, kabutaiw as K, lendstore
from core.utils import excel_kind, read_excel_frames

FIX = Path(__file__).parent / "fixtures"
ARB = (FIX / "jpx_arbitrage_261209.xls").read_bytes()


@pytest.fixture
def no_pandas_xls(monkeypatch):
    """xlrd 1.2.0 のPCと同じ状態：pandas の read_excel で .xls を開こうとすると落ちる。"""
    real = pd.read_excel

    def fake(src, *a, **k):
        head = src.getvalue()[:4] if hasattr(src, "getvalue") else b""
        if head == b"\xd0\xcf\x11\xe0" or k.get("engine") == "xlrd":
            raise ImportError("Pandas requires version '2.0.1' or newer of 'xlrd' "
                              "(version '1.2.0' currently installed).")
        return real(src, *a, **k)
    monkeypatch.setattr(pd, "read_excel", fake)


class TestReadExcel:
    def test_種類は中身で見分ける(self):
        assert excel_kind(ARB) == "xls"
        buf = io.BytesIO()
        pd.DataFrame([[1]]).to_excel(buf, index=False)
        assert excel_kind(buf.getvalue()) == "xlsx"
        assert excel_kind(b"<html>") is None

    def test_pandasが読めなくてもxlsを読む(self, no_pandas_xls):
        df = read_excel_frames(ARB, sheet_name=0, header=None, dtype=object)
        assert len(df) > 20
        sheets = read_excel_frames(ARB)
        assert isinstance(sheets, dict) and len(sheets) >= 1

    def test_空のセルはNaN(self):
        df = read_excel_frames(ARB, sheet_name=0, header=None)
        assert df.isna().any().any()
        assert not (df.astype(str) == "None").any().any()

    def test_裁定取引の整形がxlrd古くても動く(self, no_pandas_xls):
        got = bulk.parse_arbitrage(ARB)
        assert got is not None
        daily, firms = got
        assert len(daily) == 1 and len(firms) >= 3

    def test_貸借の週ファイルがxlrd古くても読める(self, no_pandas_xls):
        frames = K.read_sheets(ARB)
        assert frames and all(isinstance(v, pd.DataFrame) for v in frames.values())


# ── 貸借アーカイブ ─────────────────────────────────────────────
def _week(rows_top="貸付残高"):
    top = ["銘柄名", "コード", "担保", rows_top, None, None, None,
           "借入残高（自己）", None, None, None, "借入残高（転貸）", None, None, None]
    sub = [None, None, None] + ["数量", "前週比", "金額", "前週比"] * 3
    a = ["極洋", 13010, "有担保", 200, 10, 9, 1, 30, 3, 2, 0, 40, 4, 3, 1]
    b = ["極洋", 13010, "無担保", 5, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0]
    c = ["トヨタ自動車", 72030, "有担保", 1000, -50, 500, -20, 300, 1, 2, 3, 400, 5, 6, 7]
    return pd.DataFrame([["表題"] + [None] * 14, top, sub, a, b, c])


def _xlsx(sheets):
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        for name, df in sheets.items():
            df.to_excel(w, sheet_name=name, index=False, header=False)
    return buf.getvalue()


def _archive(weeks):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for d in weeks:
            zf.writestr(f"{d}z.xlsx", _xlsx({"残高（株券等（上場））": _week()}))
            zf.writestr(f"{d}s.xlsx", _xlsx({"新規（株券等（上場））": _week("新規貸付成約高")}))
            zf.writestr(f"{d}j.xlsx", _xlsx({"状況（株券等）": pd.DataFrame([["状況表"], ["a", 1]])}))
    return buf.getvalue()


class _Job:
    def __init__(self):
        self.opts = {}
        self.stop_flag = threading.Event()
        self.rows = self.total = self.done = 0
        self.current = ""
        self.logs = []

    def log(self, lv, msg):
        self.logs.append((lv, msg))


class TestLendStore:
    def test_週の明細を積んで推移を出す(self, tmp_path):
        con = lendstore.connect(str(tmp_path / "l.sqlite"))
        n = lendstore.ingest_frame(con, "20250704", "z", "上場", K.tidy(_week()))
        assert n == 3
        lendstore.ingest_frame(con, "20250711", "z", "上場", K.tidy(_week()))
        h = lendstore.history(con, "1301")
        assert list(h["週"]) == ["2025-07-04", "2025-07-11"]
        assert h.iloc[0]["貸付_数量"] == 205            # 有担保200 + 無担保5
        assert h.iloc[0]["銘柄名"] == "極洋"
        assert lendstore.span(con)["codes"] == 2

    def test_同じ週を入れ直しても増えない(self, tmp_path):
        con = lendstore.connect(str(tmp_path / "l.sqlite"))
        for _ in range(2):
            lendstore.ingest_frame(con, "20250704", "z", "上場", K.tidy(_week()))
        assert lendstore.span(con)["rows"] == 3


class TestArchives:
    def _run(self, tmp_path, monkeypatch, body, labels=("202507-12",)):
        db = str(tmp_path / "lend.sqlite")
        monkeypatch.setattr(K, "archive_urls",
                            lambda html, limit=None: [(lb, "http://x/" + lb) for lb in labels])
        calls = []

        def fake_body(job, label, url, opts, hits):
            calls.append(label)
            return body, True
        monkeypatch.setattr(K, "_archive_body", fake_body)
        job, payload = _Job(), {}
        from core import cache
        K._fetch_archives(job, payload, len(labels), {"kabutaiw_db": db}, cache.Counter(""), "")
        return job, payload, db, calls

    def test_明細はDBに入り出力は取込状況だけ(self, tmp_path, monkeypatch):
        job, payload, db, _ = self._run(tmp_path, monkeypatch, _archive(["20250704", "20250711"]))
        assert list(payload) == [lendstore.SUMMARY_SHEET]
        con = lendstore.connect(db)
        assert lendstore.span(con)["rows"] == 12         # 2週 × 新規/残高 × 3行
        assert con.execute("SELECT COUNT(*) FROM status").fetchone()[0] == 4

    def test_二度目は読まない(self, tmp_path, monkeypatch):
        body = _archive(["20250704"])
        self._run(tmp_path, monkeypatch, body)
        job, payload, db, _ = self._run(tmp_path, monkeypatch, body)
        assert any("読み込み済み" in m for _, m in job.logs)

    def test_停止を聞く(self, tmp_path, monkeypatch):
        db = str(tmp_path / "lend.sqlite")
        monkeypatch.setattr(K, "archive_urls", lambda html, limit=None: [("a", "u"), ("b", "u")])
        monkeypatch.setattr(K, "_archive_body",
                            lambda *a: (_archive(["20250704"]), True))
        job = _Job()
        job.stop_flag.set()
        from core import cache
        K._fetch_archives(job, {}, 2, {"kabutaiw_db": db}, cache.Counter(""), "")
        assert any("停止" in m for _, m in job.logs)

    def test_過去の半期は以前の原本を使う(self, tmp_path, monkeypatch):
        from core import cache
        seen = []
        monkeypatch.setattr(cache, "load", lambda *a, **k: None)
        monkeypatch.setattr(cache, "load_any", lambda *a, **k: seen.append(a) or b"ZIP")
        monkeypatch.setattr(bulk, "fetch_public_url",
                            lambda *a, **k: pytest.fail("通信してはいけない"))
        body, local = K._archive_body(_Job(), "201101-06", "http://x", {}, cache.Counter(""))
        assert body == b"ZIP" and local is True and seen


def test_pdのread_excelを直接使うのは新形式だけの所に限る():
    """旧xlsが来うる所で pd.read_excel を直に呼ぶと、xlrd 1.2.0 のPCで黙って読めなくなる。
    新しく足すときは core.utils.read_excel_frames を使うこと。"""
    import re
    root = Path(__file__).resolve().parents[1]
    allowed = {
        "core/utils.py",          # 本体
        "core/ledger.py",         # 予想台帳（自分で作るxlsx）
        "core/candidates.py",     # 抽出ロイド君の出力xlsx
        "core/jscc.py",           # openpyxl 指定（xlsxのみ）
        "core/importer.py",       # xlsx の分岐だけ（xls は上で xlrd 直読み）
        "core/bulk.py",           # ODX日報（openpyxl 指定）
        "core/errorhelp.py",      # 自分の出力xlsx（代わりのファイルとの突き合わせ）
        "app.py",                 # 自分の出力xlsx（feedfind）
    }
    hits = []
    for p in list((root / "core").glob("*.py")) + [root / "app.py"]:
        rel = p.relative_to(root).as_posix()
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"pd\.(read_excel|ExcelFile)\(", line) and rel not in allowed:
                hits.append(f"{rel}:{i}")
    assert not hits, hits

"""取れなかったファイルの詳しい中身と、代わりのファイル（core/errorhelp.py）。通信しない。"""

import json
import re
from datetime import datetime, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest

from core import errorhelp as eh
from core import fetchresults, manifest
from core.settings import MODES

FSA = pd.DataFrame({"seccode": ["1301", "1302", "1303"], "fullname": ["A", "B", "C"],
                    "open": ["100", "200", "300"], "close": ["110", "210", "310"], "vwap": ["1", "2", "3"]}
                   ).reindex(columns=eh._ledger_cols("jpts", "FSA四本値_昼"))
ODX = pd.DataFrame({"コード": ["1301", "1302", "9999"], "銘柄名": ["A", "B", "Z"],
                    "始値(円)": ["100.0", "200", "5"], "終値(円)": ["110", "999", "5"]})


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(fetchresults, "_manifest_dir", lambda: str(tmp_path / "m"))
    (tmp_path / "m").mkdir()

    def add(job_id, days_ago, files=(), results=(), mode="batch_list_evening"):
        when = (datetime.now() - timedelta(days=days_ago)).isoformat(timespec="seconds")
        rows = []
        for m, sheet, df in files:
            path = tmp_path / f"{job_id}_{m}.xlsx"
            df.to_excel(path, sheet_name=sheet, index=False)
            rows.append({"kind": "export", "mode": m, "sheet": sheet, "path": str(path), "saved_at": when})
        rec = {"job_id": job_id, "mode": mode, "started_at": when, "out_dir": str(tmp_path), "files": rows,
               "results": [{"outcome": manifest.OUTCOME_FAILED, "at": when, **r} for r in results]}
        (tmp_path / "m" / f"{job_id}.json").write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    return add


URL = "https://www.japannext.co.jp/jnx_daily_stock_quotation_DAY_2026-12-24.csv"
FAIL = {"mode": "jpts", "sheet": "FSA四本値_昼", "url": URL, "reason": "HTTP Error 503"}


def test_error_shows_file_site_url_columns_and_alternative(store):
    store("old", 1, [("jpts", "Japannext_2026-12-23_FSA四本値_昼", FSA), ("odx", "ODX日報_株券", ODX)])
    store("now", 0, results=[FAIL])
    d = eh.load(job_id="now")
    [x] = d["items"]
    assert d["ready"] and x["file"] == "jnx_daily_stock_quotation_DAY_2026-12-24.csv"
    assert (x["url"], x["reason"]) == (URL, "HTTP Error 503") and "Japannext" in x["site"]
    assert {"name": "open", "example": "100、200、300"} in x["columns"]
    [a] = [a for a in x["alternatives"] if a["mode"] == "odx"]
    # 列は、相手の保存した表（4列）より台帳（10列）のほうが詳しいので、台帳の列名で数える
    assert (a["matched"], a["total"], a["percent"]) == (9, 16, 56)
    assert "vwap" in a["missing"] and "open" not in a["missing"]
    # 値: 両方にある2銘柄で、始値2/2・終値1/2 → 3/4
    assert (a["values"]["codes"], a["values"]["percent"]) == (2, 75)
    assert a["values"]["columns"] == {"open": 100, "close": 50}


def test_values_are_not_guessed_without_the_same_day(store):
    store("d1", 1, [("jpts", "FSA四本値_昼", FSA)])
    store("d2", 2, [("odx", "ODX日報_株券", ODX)])
    store("now", 0, results=[FAIL])
    [x] = eh.load(job_id="now")["items"]
    assert x["alternatives"] and all(a["values"] is None for a in x["alternatives"])


def test_recovered_failures_disappear_from_the_recent_list(store):
    store("bad", 1, results=[FAIL])
    assert eh.load()["total"] == 1
    store("good", 0, [("jpts", "Japannext_2026-12-24_FSA四本値_昼", FSA)])
    assert eh.load()["total"] == 0
    assert eh.load(job_id="bad")["total"] == 1                               # その取得の画面には残る


def test_codes_are_grouped_and_unknown_job_is_not_ready(store):
    store("j", 0, results=[{"mode": "jpxquote", "sheet": c, "reason": "502"} for c in ("7203", "130A")])
    [x] = eh.load(job_id="j")["items"]
    assert (x["sheet"], x["codes"], x["codes_n"]) == ("JPX株価_現在値", ["7203", "130A"], 2)
    assert "tvscan" in [a["mode"] for a in x["alternatives"]]
    assert eh.load(job_id="none")["ready"] is False


def test_no_alternative_is_said_plainly(store):
    store("j", 0, results=[{"mode": "taisyaku", "sheet": "銘柄別残高一覧", "reason": "x"}])
    [x] = eh.load(job_id="j")["items"]
    assert x["alternatives"] == [] and x["file"] == "zandaka.csv" and x["columns"]


def test_families_point_at_real_tables():
    """代わりの候補の書き間違い（どの表にも当たらない指定）を見つける。"""
    names = set(eh._ledger()) | set(eh._fixed())
    for title, _note, pats in eh.FAMILIES:
        for p in pats:
            assert p.split(":")[0] in MODES, (title, p)
            assert any(re.fullmatch(p, f"{m}:{s}") for m, s in names), (title, p)


def test_column_names_pair_up():
    assert eh.pair_columns(["コード", "始値(円)", "独自"], ["seccode", "open", "x"]) == \
        [("コード", "seccode"), ("始値(円)", "open"), ("独自", "")]
    # 同じ意味の列が2つあっても、相手の1列を二重に数えない
    assert eh.pair_columns(["終値", "現在値"], ["close"]) == [("終値", "close"), ("現在値", "")]


def _job(mode, urls=()):
    return SimpleNamespace(mode=mode, error_urls=[{"url": u, "reason": w} for u, w in urls])


@pytest.fixture
def rec(monkeypatch):
    r = {"mode": "taisyaku", "results": []}
    out = []
    monkeypatch.setattr(manifest, "active", lambda: r)
    monkeypatch.setattr(manifest, "failed", lambda s, **k: out.append((s, k["reason"], k["url"])))
    return out


def test_capture_records_error_tables_and_missing_files(rec):
    z = "https://www.taisyaku.jp/data/zandaka.csv"
    ok = pd.DataFrame({"コード": ["1301"]})
    eh.capture(_job("taisyaku", [(z, "HTTP Error 503")]),
               {"品貸料率一覧": pd.DataFrame({"エラー": ["読めない"]}), "貸借取引対象銘柄一覧": ok})
    assert ("品貸料率一覧", "読めない", "") in [(s, w, "") for s, w, _u in rec]
    known = eh._url(eh._ledger()[("taisyaku", "銘柄別残高一覧")]["URL"])
    rec.clear()
    eh.capture(_job("taisyaku", [(known, "HTTP Error 503")]), {"貸借取引対象銘柄一覧": ok})
    assert rec == [("銘柄別残高一覧", "HTTP Error 503", known)]
    rec.clear()                                          # 取り直して取れていれば、失敗に数えない
    eh.capture(_job("taisyaku", [(known, "HTTP Error 503")]), {"銘柄別残高一覧": ok})
    assert rec == []


def test_capture_crash_and_no_data(rec):
    eh.capture(_job("tvscan", [("https://x/y", "e")]), {}, crashed="止まった")
    assert rec == [("TradingView", "止まった", "https://x/y")]
    rec.clear()
    eh.capture(_job("karauri"), {"空売り_新規": pd.DataFrame({"Message": ["データなし"]})})
    assert rec == []                                     # 該当なしは失敗ではない


def test_api_and_pages(store):
    from app import app
    store("now", 0, results=[FAIL])
    c = app.test_client()
    assert c.get("/api/errors/detail?job=now").get_json()["items"][0]["reason"] == "HTTP Error 503"
    assert c.get("/api/errors/detail?days=x").status_code == 200
    assert 'src="/static/error-help.js"' in c.get("/fetch-results").get_data(as_text=True)
    assert 'id="errorHelp"' in c.get("/extract").get_data(as_text=True)

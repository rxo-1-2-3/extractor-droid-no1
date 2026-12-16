# -*- coding: utf-8 -*-
"""EDINET（edinet モード）：書類一覧API v2 と EDINETコードリスト。通信はしない。"""

import io
import json
import threading
import zipfile
from datetime import datetime

import pandas as pd
import pytest

from core import bulk, edinet, manifest
from core.jobs import Job

KEY = "test-edinet-key-0123456789"

CODELIST = (
    "ダウンロード実行日,2026年12月16日現在,件数,3件\r\n"
    "ＥＤＩＮＥＴコード,提出者種別,上場区分,連結の有無,資本金,決算日,提出者名,提出者名（英字）,"
    "提出者名（ヨミ）,所在地,提出者業種,証券コード,提出者法人番号\r\n"
    '"E01234","内国法人・組合","上場","有","100","3月31日","株式会社ＬＩＸＩＬ","LIXIL","","","金属製品","59380",""\r\n'
    '"E05678","内国法人・組合","上場","有","100","3月31日","株式会社クラシル","x","","","情報・通信業","299A0",""\r\n'
    '"E09999","内国法人・組合","非上場","無","100","3月31日","ファンドＡ","x","","","","",""\r\n'
)


def _codelist_zip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("EdinetcodeDlInfo.csv", CODELIST.encode("cp932"))
    return buf.getvalue()


def _doc(doc_id, t, desc, filer, ec, sec="", issuer=None, subject=None, when="2026-12-16 15:00"):
    return {"seqNumber": 1, "docID": doc_id, "edinetCode": ec, "secCode": sec, "JCN": "",
            "filerName": filer, "fundCode": None, "ordinanceCode": "060", "formCode": "x",
            "docTypeCode": t, "periodStart": None, "periodEnd": None, "submitDateTime": when,
            "docDescription": desc, "issuerEdinetCode": issuer, "subjectEdinetCode": subject,
            "subsidiaryEdinetCode": None, "currentReportReason": None, "parentDocID": None,
            "opeDateTime": None, "withdrawalStatus": "0", "docInfoEditStatus": "0",
            "disclosureStatus": "0", "xbrlFlag": "1", "pdfFlag": "1", "attachDocFlag": "0",
            "englishDocFlag": "0", "csvFlag": "1", "legalStatus": "1"}


DAY1 = {"metadata": {"title": "提出された書類を把握するためのAPI", "status": "200", "message": "OK",
                     "resultset": {"count": 4}},
        "results": [
            _doc("S100AAA1", "350", "変更報告書", "ファンドＡ", "E09999", issuer="E01234"),
            _doc("S100AAA2", "240", "公開買付届出書", "買付者株式会社", "E09998", subject="E05678"),
            _doc("S100AAA3", "220", "自己株券買付状況報告書（法２４条の６第１項に基づくもの）",
                 "株式会社ＬＩＸＩＬ", "E01234", sec="59380"),
            _doc("S100AAA4", "120", "有価証券報告書－第1期", "株式会社クラシル", "E05678", sec="299A0"),
        ]}
EMPTY = {"metadata": {"status": "200", "message": "OK", "resultset": {"count": 0}}, "results": []}


@pytest.fixture
def rec():
    r = {"results": [], "files": [], "_mode_stack": ["edinet"]}
    manifest._local.current = r
    yield r
    manifest._local.current = None


@pytest.fixture
def saved(monkeypatch):
    out = []
    monkeypatch.setattr(bulk, "_save_raw", lambda source, sheet, ext, raw, rows, source_url=None, job=None:
                        out.append((source, sheet, source_url)) or "")
    return out


def _job(**opts):
    job = Job("edinet", ["BULK"], {"edinet_api_key": KEY, "edinet_days": 2, **opts})
    job.stop_flag = threading.Event()
    return job


def _serve(monkeypatch, days, codelist=None):
    seen = []

    def fake(url, timeout=30, max_hops=4, headers=None):
        seen.append(url)
        if "Edinetcode.zip" in url:
            if isinstance(codelist, Exception):
                raise codelist
            return codelist if codelist is not None else _codelist_zip()
        day = url.split("date=")[1].split("&")[0]
        got = days.get(day, EMPTY)
        if isinstance(got, Exception):
            raise got
        return json.dumps(got, ensure_ascii=False).encode("utf-8")

    monkeypatch.setattr(bulk, "fetch_public_url", fake)
    monkeypatch.setattr(edinet, "target_days", lambda opts, now=None: ["2026-12-16", "2026-12-15"])
    return seen


def test_コードリストを読む():
    codes = edinet.parse_codelist(_codelist_zip())
    assert codes["E01234"] == ("5938", "株式会社ＬＩＸＩＬ")
    assert codes["E05678"] == ("299A", "株式会社クラシル")
    assert codes["E09999"] == ("", "ファンドＡ")


def test_取る日付():
    now = datetime(2026, 12, 17, 9, 0, tzinfo=edinet.JST)
    assert edinet.target_days({"edinet_days": 3}, now) == ["2026-12-17", "2026-12-16", "2026-12-15"]
    assert edinet.target_days({"edinet_days": 0}, now) == ["2026-12-17", "2026-12-16", "2026-12-15"]
    assert len(edinet.target_days({"edinet_days": 99}, now)) == 31


def test_書類を種類ごとのシートに分け証券コードを付ける(monkeypatch, rec, saved):
    _serve(monkeypatch, {"2026-12-16": DAY1})
    job = _job()
    sheets = edinet.fetch_edinet(job)
    assert set(sheets) == {"EDINET_書類一覧", "EDINET_大量保有", "EDINET_公開買付", "EDINET_自己株買付"}
    assert len(sheets["EDINET_書類一覧"]) == 4
    big = sheets["EDINET_大量保有"].iloc[0]
    assert (big["証券コード"], big["関係する会社"], big["提出者"]) == ("5938", "株式会社ＬＩＸＩＬ", "ファンドＡ")
    tob = sheets["EDINET_公開買付"].iloc[0]
    assert (tob["証券コード"], tob["対象会社"], tob["書類の種類"]) == ("299A", "株式会社クラシル", "公開買付届出書")
    buy = sheets["EDINET_自己株買付"].iloc[0]
    assert (buy["証券コード"], buy["提出者の証券コード"]) == ("5938", "5938")
    assert list(sheets["EDINET_書類一覧"].columns) == list(edinet.COLUMNS)
    # 15日は0件：休日などの「該当なし」として残す（異常ではない）
    assert [(r["sheet"], r["outcome"]) for r in rec["results"]] == [("書類一覧_2026-12-15", "該当なし")]


def test_キーはログにも取得記録にも原本の来歴にも残さない(monkeypatch, rec, saved):
    _serve(monkeypatch, {"2026-12-16": DAY1, "2026-12-15": bulk._PublicHTTPError(500, None)})
    job = _job()
    edinet.fetch_edinet(job)
    text = json.dumps([job.logs, rec, saved, job.error_urls], ensure_ascii=False, default=str)
    assert KEY not in text
    assert any(s[2] and "date=2026-12-16" in s[2] for s in saved)


def test_キーが無ければ取りに行かない(monkeypatch, rec):
    seen = _serve(monkeypatch, {})
    sheets = edinet.fetch_edinet(_job(edinet_api_key=""))
    assert seen == []
    assert sheets["EDINET"].iloc[0]["結果"] == "APIキー未設定"
    assert rec["results"][0]["outcome"] == "失敗"


def test_キーが違えば残りの日は取りに行かない(monkeypatch, rec, saved):
    bad = {"StatusCode": 401, "message": "Access denied due to invalid subscription key."}
    seen = _serve(monkeypatch, {"2026-12-16": bad})
    job = _job()
    edinet.fetch_edinet(job)
    assert sum("documents.json" in u for u in seen) == 1
    assert rec["results"][0]["reason"].startswith("401")


def test_HTTPの401でも止める(monkeypatch, rec, saved):
    seen = _serve(monkeypatch, {"2026-12-16": bulk._PublicHTTPError(401, None)})
    edinet.fetch_edinet(_job())
    assert sum("documents.json" in u for u in seen) == 1
    assert "401" in rec["results"][0]["reason"]


def test_アクセス制限で止める(monkeypatch, rec, saved):
    seen = _serve(monkeypatch, {"2026-12-16": RuntimeError("アクセス制限(429)。Retry-After=不明")})
    edinet.fetch_edinet(_job())
    assert sum("documents.json" in u for u in seen) == 1


def test_一時的なエラーの日は飛ばして次の日を取る(monkeypatch, rec, saved):
    _serve(monkeypatch, {"2026-12-16": bulk._PublicHTTPError(502, None), "2026-12-15": DAY1})
    sheets = edinet.fetch_edinet(_job())
    assert len(sheets["EDINET_書類一覧"]) == 4
    assert rec["results"][0]["sheet"] == "書類一覧_2026-12-16" and rec["results"][0]["outcome"] == "失敗"


def test_コードリストが取れなくても一覧は出す(monkeypatch, rec, saved):
    _serve(monkeypatch, {"2026-12-16": DAY1}, codelist=bulk._PublicHTTPError(404, None))
    sheets = edinet.fetch_edinet(_job())
    assert len(sheets["EDINET_書類一覧"]) == 4
    assert sheets["EDINET_大量保有"].iloc[0]["証券コード"] == ""
    assert sheets["EDINET_自己株買付"].iloc[0]["証券コード"] == "5938"     # 提出者の証券コードは一覧にある


def test_全部0件なら該当なし(monkeypatch, rec, saved):
    _serve(monkeypatch, {})
    sheets = edinet.fetch_edinet(_job())
    assert list(sheets) == ["EDINET"]
    assert sheets["EDINET"].iloc[0]["結果"] == "該当なし"

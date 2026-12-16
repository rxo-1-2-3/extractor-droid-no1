# -*- coding: utf-8 -*-
"""e-Stat（estat モード）：統計データ取得 API 3.0（JSON）。通信はしない。"""

import json
import threading
import urllib.parse

import pytest

from core import bulk, estat, manifest
from core.jobs import Job

APP = "test-estat-appid-0123456789"


def _page(values, next_key=None, total=3, status=0):
    stat = {
        "RESULT_INF": {"TOTAL_NUMBER": total, "FROM_NUMBER": 1, "TO_NUMBER": len(values)},
        "TABLE_INF": {"@id": "0004052037", "STAT_NAME": {"@code": "00200573", "$": "消費者物価指数"},
                      "GOV_ORG": {"@code": "00200", "$": "総務省"},
                      "STATISTICS_NAME": "2025年基準消費者物価指数",
                      "TITLE": {"@no": "1", "$": "中分類指数（全国）"}, "CYCLE": "月次",
                      "SURVEY_DATE": "202611", "OPEN_DATE": "2026-12-19", "UPDATED_DATE": "2026-12-19"},
        "CLASS_INF": {"CLASS_OBJ": [
            {"@id": "tab", "@name": "表章項目", "CLASS": {"@code": "1", "@name": "指数", "@unit": ""}},
            {"@id": "cat01", "@name": "品目", "CLASS": [
                {"@code": "0001", "@name": "総合", "@level": "1"},
                {"@code": "0002", "@name": "生鮮食品を除く総合", "@level": "1"}]},
            {"@id": "area", "@name": "地域", "CLASS": {"@code": "00000", "@name": "全国"}},
            {"@id": "time", "@name": "時間軸（年・月）", "CLASS": [
                {"@code": "2026001010", "@name": "2026年10月"},
                {"@code": "2026001111", "@name": "2026年11月"}]},
        ]},
        "DATA_INF": {"NOTE": {"@char": "-", "$": "該当数値なし"}, "VALUE": values},
    }
    if next_key:
        stat["RESULT_INF"]["NEXT_KEY"] = next_key
    return {"GET_STATS_DATA": {"RESULT": {"STATUS": status, "ERROR_MSG": "正常に終了しました。"},
                               "PARAMETER": {}, "STATISTICAL_DATA": stat}}


def _v(cat, time, value):
    return {"@tab": "1", "@cat01": cat, "@area": "00000", "@time": time, "@unit": "", "$": value}


P1 = _page([_v("0001", "2026001010", "101.5"), _v("0001", "2026001111", "101.9")], next_key=3)
P2 = _page([_v("0002", "2026001111", "-")])


@pytest.fixture
def rec():
    r = {"results": [], "files": [], "_mode_stack": ["estat"]}
    manifest._local.current = r
    yield r
    manifest._local.current = None


@pytest.fixture
def saved(monkeypatch):
    out = []
    monkeypatch.setattr(bulk, "_save_raw", lambda source, sheet, ext, raw, rows, source_url=None, job=None:
                        out.append((source, sheet, source_url)) or "")
    return out


def _serve(monkeypatch, pages):
    seen = []

    def fake(url, timeout=30, max_hops=4, headers=None):
        seen.append(url)
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        got = pages.get((q["statsDataId"], q["startPosition"]))
        if isinstance(got, Exception):
            raise got
        return json.dumps(got, ensure_ascii=False).encode("utf-8")

    monkeypatch.setattr(bulk, "fetch_public_url", fake)
    return seen


def _job(**opts):
    job = Job("estat", ["BULK"], {"estat_app_id": APP, **opts})
    job.stop_flag = threading.Event()
    return job


def test_行の書き方():
    q = estat.parse_queries("# コメント\nCPI=statsDataId=0004052037&cdArea=00000&appId=x&limit=5\n\n"
                            "名前なし\n=statsDataId=0003343671\n家計=cdArea=00000\n")
    assert q == [("CPI", {"statsDataId": "0004052037", "cdArea": "00000"}),
                 ("0003343671", {"statsDataId": "0003343671"})]


def test_ページを送って名前を付ける(monkeypatch, rec, saved):
    seen = _serve(monkeypatch, {("0004052037", "1"): P1, ("0004052037", "3"): P2})
    job = _job(estat_queries="CPI=statsDataId=0004052037&cdArea=00000")
    sheets = estat.fetch_estat(job)
    df = sheets["e-Stat_CPI"]
    assert len(df) == 3 and len(seen) == 2
    first = df.iloc[0]
    assert (first["品目"], first["地域"], first["時間軸（年・月）"], first["値"]) == ("総合", "全国", "2026年10月", 101.5)
    assert first["時間軸（年・月）_コード"] == "2026001010"
    last = df.iloc[2]
    assert last["値"] is None or last["値"] != last["値"]          # 記号は値にしない
    assert last["値の記号"] == "該当数値なし"
    info = sheets["e-Stat_統計表"].iloc[0]
    assert (info["統計表ID"], info["統計名"], info["該当件数"], info["取ったページ数"]) == ("0004052037", "消費者物価指数", 3, 2)
    assert rec["results"] == []


def test_IDはログにも取得記録にも原本の来歴にも残さない(monkeypatch, rec, saved):
    _serve(monkeypatch, {("0004052037", "1"): P1, ("0004052037", "3"): P2,
                         ("0000000001", "1"): bulk._PublicHTTPError(500, None)})
    job = _job(estat_queries="CPI=statsDataId=0004052037\n壊れ=statsDataId=0000000001")
    estat.fetch_estat(job)
    text = json.dumps([job.logs, rec, saved], ensure_ascii=False, default=str)
    assert APP not in text
    assert saved and all("appId" not in (s[2] or "") for s in saved)


def test_ページ数の上限で打ち切って記録に残す(monkeypatch, rec, saved):
    _serve(monkeypatch, {("0004052037", "1"): P1, ("0004052037", "3"): P2})
    sheets = estat.fetch_estat(_job(estat_queries="CPI=statsDataId=0004052037", estat_max_pages=1))
    assert len(sheets["e-Stat_CPI"]) == 2
    assert sheets["e-Stat_統計表"].iloc[0]["打ち切り"]
    assert [(r["sheet"], r["outcome"]) for r in rec["results"]] == [("CPI_続き", "失敗")]


def test_該当データなしとエラー(monkeypatch, rec, saved):
    none = {"GET_STATS_DATA": {"RESULT": {"STATUS": 1, "ERROR_MSG": "正常に終了しましたが、該当データはありませんでした。"}}}
    bad = {"GET_STATS_DATA": {"RESULT": {"STATUS": 100, "ERROR_MSG": "認証に失敗しました。"}}}
    _serve(monkeypatch, {("1", "1"): none, ("2", "1"): bad})
    sheets = estat.fetch_estat(_job(estat_queries="無し=statsDataId=1\n壊れ=statsDataId=2"))
    assert list(sheets) == ["e-Stat_統計表"]
    assert [(r["sheet"], r["outcome"]) for r in rec["results"]] == [("無し", "該当なし"), ("壊れ", "失敗")]
    assert "認証" in rec["results"][1]["reason"]


def test_アクセス制限で止める(monkeypatch, rec, saved):
    seen = _serve(monkeypatch, {("1", "1"): RuntimeError("アクセス制限(429)"), ("2", "1"): P2})
    estat.fetch_estat(_job(estat_queries="一=statsDataId=1\n二=statsDataId=2"))
    assert len(seen) == 1


def test_IDが無ければ取りに行かない(monkeypatch, rec):
    seen = _serve(monkeypatch, {})
    sheets = estat.fetch_estat(_job(estat_app_id=""))
    assert seen == [] and sheets["e-Stat"].iloc[0]["結果"] == "アプリケーションID未設定"

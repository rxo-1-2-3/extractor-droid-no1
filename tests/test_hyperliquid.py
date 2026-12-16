# -*- coding: utf-8 -*-
"""Hyperliquid（hyperliquid モード）：公開 info API を読むだけ。通信はしない。

xyz の応答は 2026-12-17 に実際の API から取った一部（tests/fixtures/hyperliquid_meta_xyz.json）。
"""

import json
import threading
from pathlib import Path

import pytest

from core import bulk, hyperliquid, manifest
from core.chunk import ServerHTTPError
from core.jobs import Job

XYZ = json.loads((Path(__file__).parent / "fixtures" / "hyperliquid_meta_xyz.json").read_text(encoding="utf-8"))
MAIN = [{"universe": [{"name": "BTC", "szDecimals": 5, "maxLeverage": 40}]},
        [{"markPx": "90000.0", "prevDayPx": "88000.0", "oraclePx": "90010.0", "openInterest": "1",
          "funding": "0.0000125", "dayNtlVlm": "100"}]]
BARS = [{"t": 1797436800000, "T": 1797440399999, "s": "xyz:KIOXIA", "i": "1h", "o": "55.429",
         "c": "55.361", "h": "55.689", "l": "54.778", "v": "7336.378", "n": 2006}]


@pytest.fixture
def rec():
    r = {"results": [], "files": [], "_mode_stack": ["hyperliquid"]}
    manifest._local.current = r
    yield r
    manifest._local.current = None


def _serve(monkeypatch, overrides=None):
    calls = []
    overrides = overrides or {}

    def fake(payload, timeout=40):
        calls.append(payload)
        key = payload["type"] + ":" + str(payload.get("dex") or (payload.get("req") or {}).get("coin") or "")
        if key in overrides:
            got = overrides[key]
            if isinstance(got, Exception):
                raise got
            return json.dumps(got).encode()
        if payload["type"] == "perpDexs":
            return json.dumps([None, {"name": "xyz"}]).encode()
        if payload["type"] == "metaAndAssetCtxs":
            return json.dumps(XYZ if payload.get("dex") == "xyz" else MAIN).encode()
        if payload["type"] == "candleSnapshot":
            return json.dumps(BARS if payload["req"]["coin"] == "xyz:KIOXIA" else []).encode()
        raise AssertionError(payload)

    monkeypatch.setattr(hyperliquid, "post_info", fake)
    monkeypatch.setattr(bulk, "_save_raw", lambda *a, **k: "")
    return calls


def _job(**opts):
    job = Job("hyperliquid", ["BULK"], {"hyperliquid_watch": "xyz:KIOXIA,xyz:JP225,xyz:NOPE", **opts})
    job.stop_flag = threading.Event()
    return job


def test_全銘柄と見る銘柄と足(monkeypatch, rec):
    calls = _serve(monkeypatch)
    job = _job()
    sheets = hyperliquid.fetch_hyperliquid(job)
    assert set(sheets) == {"Hyperliquid_全銘柄", "Hyperliquid_見る銘柄", "Hyperliquid_足_1h"}
    allm = sheets["Hyperliquid_全銘柄"]
    assert set(allm["市場の作り手"]) == {"（本体）", "xyz"}
    watch = sheets["Hyperliquid_見る銘柄"]
    assert list(watch["銘柄"]) == ["xyz:KIOXIA", "xyz:JP225"]          # 書いた順
    k = watch.iloc[0]
    assert k["現在値"] > 0 and k["前日の値"] > 0
    assert k["前日比(%)"] == round((k["現在値"] / k["前日の値"] - 1) * 100, 3)
    bar = sheets["Hyperliquid_足_1h"].iloc[0]
    assert (bar["銘柄"], bar["開始(日本時間)"], bar["終値"]) == ("xyz:KIOXIA", "2026-12-17 01:00", 55.361)
    assert any("xyz:NOPE" in x["msg"] and "見つかりません" in x["msg"] for x in job.logs)
    # 注文の API は使わない
    assert {c["type"] for c in calls} == {"perpDexs", "metaAndAssetCtxs", "candleSnapshot"}
    assert [(r["sheet"], r["outcome"]) for r in rec["results"]] == [("足_xyz:JP225", "該当なし"), ("足_xyz:NOPE", "該当なし")]


def test_アクセス制限で止める(monkeypatch, rec):
    calls = _serve(monkeypatch, {"metaAndAssetCtxs:xyz": RuntimeError("アクセス制限(429)")})
    hyperliquid.fetch_hyperliquid(_job())
    assert [c["type"] for c in calls] == ["perpDexs", "metaAndAssetCtxs", "metaAndAssetCtxs"]
    assert rec["results"][0]["sheet"] == "全銘柄_xyz"


def test_サーバーのエラーは飛ばして続ける(monkeypatch, rec):
    _serve(monkeypatch, {"metaAndAssetCtxs:": ServerHTTPError(502)})
    sheets = hyperliquid.fetch_hyperliquid(_job())
    assert set(sheets["Hyperliquid_全銘柄"]["市場の作り手"]) == {"xyz"}
    assert rec["results"][0]["sheet"] == "全銘柄_本体"


def test_市場の一覧が取れなければ本体とxyzだけ見る(monkeypatch, rec):
    calls = _serve(monkeypatch, {"perpDexs:": ServerHTTPError(500)})
    hyperliquid.fetch_hyperliquid(_job())
    metas = [c.get("dex") for c in calls if c["type"] == "metaAndAssetCtxs"]
    assert metas == [None, "xyz"]


def test_足の間隔と日数(monkeypatch, rec):
    calls = _serve(monkeypatch)
    job = _job(hyperliquid_interval="2x", hyperliquid_days=999)
    hyperliquid.fetch_hyperliquid(job)
    req = next(c["req"] for c in calls if c["type"] == "candleSnapshot")
    assert req["interval"] == "1h"
    assert req["endTime"] - req["startTime"] == 60 * 86400 * 1000

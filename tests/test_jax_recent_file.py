# -*- coding: utf-8 -*-
"""JAXの日付入り配布ファイルのさかのぼり（bulk._jax_recent_file）。

前は urlopen を直に呼んでいて、1.5秒あけずに続けざまに叩き、403 でも次の日付を
試していた。_get（ホストごとの間隔・403/429で止める）を通すようにした。
"""
import os
import sys
import urllib.error

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import bulk  # noqa: E402


def test_無い日付は前の日へ進み_getを通す(monkeypatch):
    calls = []

    def fake_get(url, timeout=20, referer=None):
        calls.append((url, referer))
        if len(calls) < 3:
            raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
        return b"xlsx"
    monkeypatch.setattr(bulk, "_get", fake_get)
    raw, u = bulk._jax_recent_file("/files/margin_reports/jax-margin-daily.{d}.xlsx")
    assert raw == b"xlsx" and u == calls[-1][0]
    assert len(calls) == 3
    assert all(r == f"{bulk.JAX_HOST}/ja" for _, r in calls), "Refererは載っているページ"


def test_403ならそこで止める(monkeypatch):
    calls = []

    def fake_get(url, timeout=20, referer=None):
        calls.append(url)
        raise RuntimeError("アクセス制限(403)を検知。Retry-After=不明。取得を停止します")
    monkeypatch.setattr(bulk, "_get", fake_get)
    with pytest.raises(RuntimeError):
        bulk._jax_recent_file("/files/margin_reports/jax-margin-daily.{d}.xlsx")
    assert len(calls) == 1, "断られたら次の日付を試さない"


def test_見つからなければNone(monkeypatch):
    def fake_get(url, timeout=20, referer=None):
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
    monkeypatch.setattr(bulk, "_get", fake_get)
    assert bulk._jax_recent_file("/x.{d}.xlsx", back=3) == (None, None)

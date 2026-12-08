# -*- coding: utf-8 -*-
"""原本キャッシュ（core/cache.py）。理念4を1.5秒ルールを触らずに効かせる部分。"""

import os
from datetime import date, timedelta

import pytest

from core import cache


@pytest.fixture()
def raw(tmp_path, monkeypatch):
    """output/raw を作業用に差し替える。"""
    monkeypatch.setattr(cache, "RAW_DIR", str(tmp_path))

    def put(name, body=b"{}", on=None, mtime=None):
        d = tmp_path / (on or date.today().isoformat())
        d.mkdir(parents=True, exist_ok=True)
        p = d / name
        p.write_bytes(body)
        if mtime:
            os.utime(p, (mtime, mtime))
        return str(p)

    return put


class TestEnabled:
    def test_既定で有効(self):
        assert cache.enabled({}) is True
        assert cache.enabled(None) is True

    def test_設定で切れる(self):
        for v in (False, "false", "0", "no", "off", "FALSE"):
            assert cache.enabled({"reuse_raw": v}) is False

    def test_有効な値(self):
        for v in (True, "true", "1", "yes"):
            assert cache.enabled({"reuse_raw": v}) is True


class TestMaxAge:
    def test_既定は当日のみ(self):
        assert cache.max_age_days({}) == 0

    def test_日数を指定できる(self):
        assert cache.max_age_days({"reuse_raw_days": 3}) == 3
        assert cache.max_age_days({"reuse_raw_days": "2"}) == 2

    def test_負や読めない値は0(self):
        for v in (-5, "あ", None, ""):
            assert cache.max_age_days({"reuse_raw_days": v}) == 0


class TestFind:
    def test_当日の原本が見つかる(self, raw):
        p = raw("JPX株価_1301.json", b'{"status":0}')
        assert cache.find("JPX株価", "1301", ".json", opts={}) == p

    def test_無ければNone(self, raw):
        assert cache.find("JPX株価", "9999", ".json", opts={}) is None

    def test_空ファイルは使わない(self, raw):
        raw("JPX株価_1301.json", b"")
        assert cache.find("JPX株価", "1301", ".json", opts={}) is None

    def test_設定で切っていれば探さない(self, raw):
        raw("JPX株価_1301.json", b"{}")
        assert cache.find("JPX株価", "1301", ".json", opts={"reuse_raw": False}) is None

    def test_前日は既定では使わない(self, raw):
        y = (date.today() - timedelta(days=1)).isoformat()
        raw("JPX株価_1301.json", b"{}", on=y)
        assert cache.find("JPX株価", "1301", ".json", opts={}) is None

    def test_日数を伸ばせば前日も使う(self, raw):
        y = (date.today() - timedelta(days=1)).isoformat()
        p = raw("JPX株価_1301.json", b"{}", on=y)
        assert cache.find("JPX株価", "1301", ".json", opts={"reuse_raw_days": 1}) == p

    def test_当日が前日より優先される(self, raw):
        y = (date.today() - timedelta(days=1)).isoformat()
        raw("JPX株価_1301.json", b"old", on=y)
        today = raw("JPX株価_1301.json", b"new")
        assert cache.find("JPX株価", "1301", ".json", opts={"reuse_raw_days": 5}) == today

    def test_別版ファイルも拾う(self, raw):
        # _save_raw は内容が違う版を __HHMMSS_ハッシュ 付きで併存させる
        raw("JPX株価_1301__101010_abcd1234.json", b"v1", mtime=1000)
        new = raw("JPX株価_1301__120000_ffff0000.json", b"v2", mtime=2000)
        assert cache.find("JPX株価", "1301", ".json", opts={}) == new

    def test_素の名前が別版より優先(self, raw):
        raw("JPX株価_1301__120000_ffff0000.json", b"v2", mtime=9999)
        plain = raw("JPX株価_1301.json", b"v1")
        assert cache.find("JPX株価", "1301", ".json", opts={}) == plain

    def test_似た名前の別銘柄を拾わない(self, raw):
        raw("JPX株価_13011.json", b"{}")
        assert cache.find("JPX株価", "1301", ".json", opts={}) is None

    def test_日付を指定できる(self, raw):
        p = raw("JPX株価_1301.json", b"{}", on="2026-01-05")
        assert cache.find("JPX株価", "1301", ".json", opts={}, on="2026-01-05") == p


class TestLoad:
    def test_中身が返る(self, raw):
        raw("JPX株価_1301.json", b'{"status":0}')
        assert cache.load("JPX株価", "1301", ".json", opts={}) == b'{"status":0}'

    def test_無ければNone(self, raw):
        assert cache.load("JPX株価", "1301", ".json", opts={}) is None


class TestCounter:
    def test_数える(self):
        c = cache.Counter("テスト")
        c.hit(2.0)
        c.hit(2.0)
        c.miss()
        assert (c.hits, c.fetched, c.total) == (2, 1, 3)

    def test_短縮時間を足す(self):
        c = cache.Counter()
        for _ in range(30):
            c.hit(2.0)
        assert "1分00秒" in c.note()

    def test_使っていなければログを出さない(self):
        c = cache.Counter("テスト")
        c.miss()
        assert c.note() == ""

    def test_ログに件数が入る(self):
        c = cache.Counter("JPX株価情報")
        c.hit(1.5)
        c.miss()
        note = c.note()
        assert "JPX株価情報：" in note and "1件は通信しませんでした" in note and "取得 1件" in note

    def test_負の秒は無視(self):
        c = cache.Counter()
        c.hit(-5)
        assert c.saved_seconds == 0.0


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))

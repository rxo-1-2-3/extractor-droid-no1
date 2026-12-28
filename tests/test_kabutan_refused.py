# -*- coding: utf-8 -*-
"""株探に断られたら（403・405・429）、残りの表を取りに行かずに止まる（KI-46・通信しない）。"""

import pytest

from core import bulk, manifest, outcome
from core.jobs import Job

REFUSED = ["アクセス制限(403)。Retry-After=不明", "HTTP 405", "アクセス制限(429)。Retry-After=60"]
TABLE = """<html><head><title>一覧</title></head><body><table>
<tr><th>コード</th><th>銘柄名</th><th>市場</th><th>株価</th></tr>
<tr><td>7203</td><td>トヨタ</td><td>東Ｐ</td><td>3,000</td></tr></table></body></html>""".encode()
MODES = {"kabutan_night": bulk.fetch_kabutan_night, "kabutan_warn": bulk.fetch_kabutan_warn,
         "kabutan_info": bulk.fetch_kabutan_info}


@pytest.fixture
def run(monkeypatch):
    """answers の順に返す（文字列は失敗。尽きたら最後のものを繰り返す）。実際に出た通信の数も返す。"""
    monkeypatch.setattr(bulk, "_save_raw", lambda *a, **k: None)
    monkeypatch.setattr(bulk, "_save_unparsed_page", lambda *a, **k: None)
    monkeypatch.setattr(bulk.time, "sleep", lambda s: None)
    skipped = []
    monkeypatch.setattr(manifest, "skipped", lambda sheet, **k: skipped.append(sheet))

    def go(mode, answers, opts=None):
        urls = []

        def fetch(url, **k):
            v = answers[min(len(urls), len(answers) - 1)]
            urls.append(url)
            if isinstance(v, str):
                raise RuntimeError(v)
            return v
        monkeypatch.setattr(bulk, "fetch_public_url", fetch)
        job = Job(mode, [], opts or {})
        skipped.clear()
        return MODES[mode](job), urls, job, list(skipped)
    return go


@pytest.mark.parametrize("why", REFUSED)
@pytest.mark.parametrize("mode", list(MODES))
def test_最初に断られたら1回で止まる(run, mode, why):
    payload, urls, job, _skipped = run(mode, [why])
    assert len(urls) == 1, "断られたあとも送っている"
    assert payload and all("取得できませんでした" in df["Message"].iloc[0] for df in payload.values())
    assert outcome.judge(job, payload)[0] == outcome.ERROR


def test_残りのランキングには取っていない理由を書く(run):
    payload, _urls, _job, skipped = run("kabutan_night", ["HTTP 405"])
    names = list(bulk.KABUTAN_RANKINGS)
    assert list(payload) == names and skipped == names[1:]
    assert "取りに行っていません" in payload[names[-1]]["Message"].iloc[0]


def test_取れた分は残し_一部だけになる(run):
    names = list(bulk.KABUTAN_RANKINGS)[:3]
    # 1つ目：1ページ目は取れ、2ページ目は同じ内容（最終ページ）。2つ目で断られる
    payload, urls, job, skipped = run("kabutan_night", [TABLE, TABLE, "HTTP 405"], {"kabutan_items": names})
    assert len(urls) == 3 and list(payload) == names and skipped == names[2:]
    assert payload[names[0]]["証券コード"].tolist() == ["7203"]
    assert outcome.judge(job, payload)[0] == outcome.PARTIAL


def test_2ページ目で断られても止まる(run):
    names = list(bulk.KABUTAN_RANKINGS)[:2]
    payload, urls, _job, skipped = run("kabutan_night", [TABLE, "HTTP 405"], {"kabutan_items": names})
    assert len(urls) == 2 and skipped == names[1:] and len(payload[names[0]]) == 1


def test_注意報は途中の405でも止まり_残りに理由を書く(run):
    payload, urls, _job, skipped = run("kabutan_warn", [b"<html></html>", "HTTP 405"],
                                       {"kabutan_warn_modes": ["2_1", "2_2", "7_1"]})
    assert len(urls) == 2 and len(skipped) == 2
    assert all("取りに行っていません" in payload[s]["Message"].iloc[0] for s in skipped)


def test_混雑なら今までどおり1回待ち直して次へ進む(run):
    _payload, urls, _job, skipped = run("kabutan_info", ["HTTP 503"])
    assert len(urls) == 6 and skipped == []            # 3ページ × 2回


def test_待ち直しで断られたら止まる(run):
    _payload, urls, _job, skipped = run("kabutan_info", ["HTTP 503", "HTTP 405"])
    assert len(urls) == 2 and len(skipped) == 2


def test_404は断りではない(run):
    _payload, urls, _job, skipped = run("kabutan_info", ["HTTP 404"])
    assert len(urls) == 3 and skipped == []

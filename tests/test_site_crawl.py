# -*- coding: utf-8 -*-
"""サイト巡回の道具（tools/site_crawl.py）。通信の代わりに作り物のサイトを渡して確かめる。"""
import csv
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import site_crawl as sc  # noqa: E402

S = "https://www.odx.co.jp"
HTML = {"content-type": "text/html; charset=utf-8"}


def site(pages, robots="", files=None, codes=None):
    """{URL: HTML} の作り物のサイト。呼ばれた順を calls に残す。"""
    calls = []
    files = files or {}
    codes = codes or {}

    def opener(url, method="GET", referer=None):
        calls.append((method, url, referer))
        if url.endswith("/robots.txt"):
            return (200, {"content-type": "text/plain"}, robots.encode(), url) if robots else (404, {}, b"", url)
        if url in codes:
            return codes[url], {}, b"", url
        if url in files:
            return 200, {"content-type": files[url], "content-length": "123",
                         "last-modified": "Fri, 11 Dec 2026 08:00:00 GMT"}, b"", url
        if url in pages:
            return 200, HTML, pages[url].encode(), url
        return 404, HTML, b"", url
    return opener, calls


def crawl(opener, **kw):
    t = [0.0]
    waits = []

    def clock():
        return t[0]

    def sleep(sec):
        waits.append(sec)
        t[0] += sec
    c = sc.Crawler(f"{S}/", opener=opener, log=lambda *_: None, clock=clock, sleep=sleep, **kw)
    return c, c.run(), waits


def by_url(rows):
    return {r["URL"]: r for r in rows}


def test_ページとファイルと外部リンクを分けて記録する():
    opener, calls = site(
        {f"{S}/": '<title>トップ</title><a href="/equity/">株式</a><a href="https://www.jpx.co.jp/">JPX</a>',
         f"{S}/equity/": '<a href="/files/20261211_daily.pdf">日報</a><a href="/">戻る</a>'},
        files={f"{S}/files/20261211_daily.pdf": "application/pdf"})
    _, rows, _ = crawl(opener)
    r = by_url(rows)
    assert r[f"{S}/"]["title"] == "トップ"
    assert r[f"{S}/equity/"]["階層"] == 1
    pdf = r[f"{S}/files/20261211_daily.pdf"]
    assert (pdf["HTTPコード"], pdf["Content-Type"], pdf["サイズ(bytes)"]) == (200, "application/pdf", "123")
    assert pdf["検出元"] == f"{S}/equity/"
    assert r["https://www.jpx.co.jp/"]["内部/外部"] == "外部"
    assert ("GET", "https://www.jpx.co.jp/", f"{S}/") not in calls, "外部は開かない"
    assert ("HEAD", f"{S}/files/20261211_daily.pdf", f"{S}/equity/") in calls, \
        "配布ファイルは中身を落とさずHEAD。Refererはリンクがあったページ"


def test_同じホストには1点5秒以上あける():
    opener, _ = site({f"{S}/": '<a href="/a">a</a><a href="/b">b</a>', f"{S}/a": "", f"{S}/b": ""})
    _, _, waits = crawl(opener, interval=0.1)
    assert waits and min(waits) >= sc.SLEEP_FLOOR - 1e-9, "指定が短くても下限は割らない"


def test_403で巡回を止める():
    opener, calls = site({f"{S}/": '<a href="/a">a</a><a href="/b">b</a>', f"{S}/b": ""},
                         codes={f"{S}/a": 403})
    c, rows, _ = crawl(opener)
    assert c.stopped
    assert not any(u == f"{S}/b" and m == "GET" for m, u, _ in calls), "止めたあとは開かない"
    assert "アクセス制限" in by_url(rows)[f"{S}/a"]["ステータス"]


def test_robotsで禁止されたURLは開かない():
    opener, calls = site({f"{S}/": '<a href="/private/x">x</a><a href="/ok">ok</a>', f"{S}/ok": ""},
                         robots="User-agent: *\nDisallow: /private/\n")
    _, rows, _ = crawl(opener)
    assert not any(u == f"{S}/private/x" for _, u, _ in calls)
    assert "robots" in by_url(rows)[f"{S}/private/x"]["ステータス"]


def test_robots自体が403ならサイトごと巡回しない():
    calls = []

    def opener(url, method="GET", referer=None):
        calls.append(url)
        return 403, {}, b"", url
    c, rows, _ = crawl(opener)
    assert c.stopped and calls == [f"{S}/robots.txt"]
    assert "アクセス制限" in rows[0]["ステータス"]


def test_スクリプトに埋まったファイルとAPIも拾う():
    page = ('<script>var files=["/files/odx_daily_20261211.xlsx"];'
            'fetch("https://api.odx.co.jp/api/eq/daily-report?lang=JA")</script>')
    opener, _ = site({f"{S}/": page}, files={f"{S}/files/odx_daily_20261211.xlsx": "application/vnd.ms-excel"})
    _, rows, _ = crawl(opener)
    r = by_url(rows)
    assert f"{S}/files/odx_daily_20261211.xlsx" in r
    assert "https://api.odx.co.jp/api/eq/daily-report?lang=JA" in r
    assert r["https://api.odx.co.jp/api/eq/daily-report?lang=JA"]["内部/外部"] == "内部", \
        "api.odx.co.jp は同じサイトとして扱う"


def test_出力は今までのクローラーと同じ列(tmp_path):
    opener, _ = site({f"{S}/": "<title>t</title>"})
    _, rows, _ = crawl(opener)
    path = tmp_path / "out.csv"
    sc.write_csv(rows, str(path))
    with open(path, encoding="utf-8-sig", newline="") as f:
        head = next(csv.reader(f))
    assert head == ["URL", "階層", "title", "HTTPコード", "ステータス", "Content-Type",
                    "サイズ(bytes)", "最終更新", "種別", "内部/外部", "被リンク数", "検出元"]


def test_ページ数の上限を守る():
    links = "".join(f'<a href="/p{i}">{i}</a>' for i in range(10))
    pages = {f"{S}/": links, **{f"{S}/p{i}": "" for i in range(10)}}
    opener, calls = site(pages)
    crawl(opener, max_pages=3)
    assert sum(1 for m, u, _ in calls if m == "GET" and not u.endswith("robots.txt")) == 3


def test_robotsが読めないときも巡回しない():
    calls = []

    def opener(url, method="GET", referer=None):
        calls.append(url)
        return 503, {}, b"", url
    c, _, _ = crawl(opener)
    assert c.stopped and calls == [f"{S}/robots.txt"]


def test_CtrlCで止めてもそこまでを返す():
    """途中で止めても、それまでに集めた分は消さない。"""
    def opener(url, method="GET", referer=None):
        if url.endswith("/robots.txt"):
            return 404, {}, b"", url
        if url.endswith("/b"):
            raise KeyboardInterrupt
        return 200, HTML, b'<a href="/a">a</a><a href="/b">b</a>', url
    c, rows, _ = crawl(opener)
    assert c.interrupted
    urls = {r["URL"] for r in rows}
    assert f"{S}/" in urls and f"{S}/a" in urls


def test_1ページごとに進み具合を出す():
    opener, _ = site({f"{S}/": '<a href="/a">a</a>', f"{S}/a": ""})
    logs = []
    c = sc.Crawler(f"{S}/", opener=opener, log=logs.append, clock=lambda: 0.0, sleep=lambda s: None)
    c.run()
    assert sum(1 for m in logs if m.lstrip().startswith("[")) == 2


def test_日本語の入ったURLも送れる():
    """JAX の「PTS信用取引の新規注文停止に関するガイドライン.pdf」で UnicodeEncodeError になっていた。"""
    u = "https://www.japanalternativex.co.jp/files/disclosure/PTS信用取引の新規注文停止に関するガイドライン.pdf"
    a = sc.to_ascii_url(u)
    a.encode("ascii")
    assert a.startswith("https://www.japanalternativex.co.jp/files/disclosure/PTS%E4%BF%A1")
    assert sc.to_ascii_url("https://x.jp/a%20b.pdf?q=1&r=2") == "https://x.jp/a%20b.pdf?q=1&r=2", "二重にしない"


def test_Nextjsの下読み通信は記録しない():
    assert not sc.keep_response("https://x.jp/ja/market-info?_rsc=vWxQ", {"content-type": "text/x-component"})
    assert sc.keep_response("https://x.jp/api/stock-info/day/list?page=1", {"content-type": "application/json"})

# -*- coding: utf-8 -*-
"""RSSの自動探索（core/feedfinder.py）。通信はすべて差し替える。"""

import threading
from types import SimpleNamespace

import pytest

from core import feedfinder as F

LINKS = """<html><body>
<h2>証券諸団体</h2>
<a href="https://www.jsda.or.jp/">日本証券業協会</a>
<a href="https://www.toushin.or.jp/index.html">投資信託協会</a>
<a href="https://www.jsda.or.jp/about/">日本証券業協会について</a>
<a href="/sesc/page.html">内部リンク</a>
<a href="https://www.fsa.go.jp/other.html">同じホスト</a>
<a href="https://x.com/jpx">X</a>
<a href="https://www.boj.or.jp/doc.pdf">資料PDF</a>
<a href="https://www.sec.gov/">SEC(米国証券取引委員会)</a>
</body></html>"""

AUTO = """<html><head>
<link rel="alternate" type="application/rss+xml" title="新着情報" href="/rss/news.xml">
</head><body>本文</body></html>"""

ANCHOR = '<html><body><a href="/share/rss.xml">RSS配信</a></body></html>'
PLAIN = "<html><body>RSSの案内はありません</body></html>"

RSS = ("<?xml version='1.0'?><rss version='2.0'><channel><title>日本証券業協会</title>"
       "<item><title>お知らせ</title><link>https://www.jsda.or.jp/a.html</link>"
       "<pubDate>Tue, 09 Dec 2026 10:00:00 +0900</pubDate></item>"
       "</channel></rss>").encode()
RDF = ("<?xml version='1.0'?><rdf:RDF xmlns:dc='http://purl.org/dc/elements/1.1/'>"
       "<channel rdf:about='x'><title>日本銀行</title></channel>"
       "<item><title>公表</title><link>https://www.boj.or.jp/a.htm</link>"
       "<dc:date>2026-12-09T15:00:00+09:00</dc:date></item></rdf:RDF>").encode()


def fake(pages, calls=None):
    """URL→中身 の辞書で通信を差し替える。無いURLは例外。"""
    def get(url, timeout=20):
        if calls is not None:
            calls.append(url)
        if url in pages:
            return pages[url]
        raise OSError(f"404 {url}")
    return get


class TestOrganizations:
    def test_外部の組織だけ拾う(self):
        orgs = F.organizations("https://www.fsa.go.jp/sesc/links/links.html",
                               raw=LINKS.encode())
        names = [o["name"] for o in orgs]
        assert names == ["日本証券業協会", "投資信託協会", "SEC(米国証券取引委員会)"]

    def test_同じホストは1件にまとめる(self):
        orgs = F.organizations("https://www.fsa.go.jp/x.html", raw=LINKS.encode())
        hosts = [o["url"] for o in orgs]
        assert hosts.count("https://www.jsda.or.jp/") == 1

    def test_リンク集と同じホストは除く(self):
        orgs = F.organizations("https://www.fsa.go.jp/sesc/links/links.html",
                               raw=LINKS.encode())
        assert all("fsa.go.jp" not in o["url"] for o in orgs)

    def test_SNSとファイルは除く(self):
        orgs = F.organizations("https://www.fsa.go.jp/l.html", raw=LINKS.encode())
        urls = " ".join(o["url"] for o in orgs)
        assert "x.com" not in urls and ".pdf" not in urls

    def test_ホストのトップに正規化する(self):
        orgs = F.organizations("https://www.fsa.go.jp/l.html", raw=LINKS.encode())
        toushin = [o for o in orgs if "toushin" in o["url"]][0]
        assert toushin["url"] == "https://www.toushin.or.jp/"

    def test_壊れたHTMLでも落ちない(self):
        assert F.organizations("https://x.jp/", raw=b"<html><a href=") == []


class TestCandidates:
    def test_自動検出タグを最優先で拾う(self):
        got = F.feed_candidates("https://www.jsda.or.jp/", raw=AUTO.encode())
        assert got[0]["url"] == "https://www.jsda.or.jp/rss/news.xml"
        assert got[0]["how"] == "自動検出タグ"
        assert got[0]["title"] == "新着情報"

    def test_ページ内のリンクも拾う(self):
        got = F.feed_candidates("https://www.jsda.or.jp/", raw=ANCHOR.encode())
        assert got[0]["url"] == "https://www.jsda.or.jp/share/rss.xml"
        assert got[0]["how"] == "ページ内のリンク"

    def test_候補が無ければ空(self):
        assert F.feed_candidates("https://x.jp/", raw=PLAIN.encode()) == []

    def test_相対URLを絶対にする(self):
        html = '<link rel="alternate" type="application/rss+xml" href="../rss.xml">'
        got = F.feed_candidates("https://x.jp/a/b/", raw=html.encode())
        assert got[0]["url"] == "https://x.jp/a/rss.xml"


class TestVerify:
    def test_読めたら合格(self):
        got = F.verify("https://www.jsda.or.jp/rss/news.xml", raw=RSS)
        assert got["ok"] is True
        assert got["feed"] == "日本証券業協会"
        assert got["count"] == 1 and got["date"] == "2026-12-09"

    def test_RDFも読める(self):
        got = F.verify("https://www.boj.or.jp/rss/whatsnew.xml", raw=RDF)
        assert got["ok"] is True and got["feed"] == "日本銀行"

    def test_項目が無ければ不合格(self):
        # XMLが返ってきただけでは「読めた」とは言わない
        got = F.verify("https://x.jp/rss.xml",
                       raw=b"<?xml version='1.0'?><rss><channel><title>x</title></channel></rss>")
        assert got["ok"] is False and "項目" in got["reason"]

    def test_HTMLは不合格(self):
        assert F.verify("https://x.jp/", raw=b"<html><body>hi</body></html>")["ok"] is False

    def test_取得できなければ不合格(self):
        got = F.verify("https://x.jp/rss.xml", fetcher=fake({}))
        assert got["ok"] is False and "取得できません" in got["reason"]


class TestFindForSite:
    def test_自動検出タグから見つける(self):
        calls = []
        get = fake({"https://www.jsda.or.jp/": AUTO.encode(),
                    "https://www.jsda.or.jp/rss/news.xml": RSS}, calls)
        got = F.find_for_site("https://www.jsda.or.jp/", fetcher=get, sleep=0)
        assert got["url"] == "https://www.jsda.or.jp/rss/news.xml"
        assert got["how"] == "自動検出タグ" and got["feed"] == "日本証券業協会"
        assert len(calls) == 2

    def test_よくある置き場所まで試す(self):
        get = fake({"https://x.jp/": PLAIN.encode(), "https://x.jp/rss.xml": RSS})
        got = F.find_for_site("https://x.jp/", fetcher=get, sleep=0)
        assert got["url"] == "https://x.jp/rss.xml"
        assert got["how"] == "よくある置き場所"

    def test_無ければ無いと言う(self):
        got = F.find_for_site("https://x.jp/", fetcher=fake({"https://x.jp/": PLAIN.encode()}),
                              sleep=0)
        assert got["url"] == "" and got["reason"] == "RSSが見つかりません"

    def test_サイトが開けないとき(self):
        got = F.find_for_site("https://x.jp/", fetcher=fake({}), sleep=0)
        assert got["url"] == "" and "開けません" in got["reason"]

    def test_リクエスト数の上限を守る(self):
        calls = []
        get = fake({"https://x.jp/": PLAIN.encode()}, calls)
        F.find_for_site("https://x.jp/", fetcher=get, max_tries=3, sleep=0)
        assert len(calls) <= 3

    def test_候補が全部だめでも候補を返す(self):
        get = fake({"https://x.jp/": ANCHOR.encode()})
        got = F.find_for_site("https://x.jp/", fetcher=get, sleep=0)
        assert got["url"] == ""
        assert "https://x.jp/share/rss.xml" in got["candidates"]


class FakeJob:
    def __init__(self):
        self.logs = []
        self.done = 0
        self.total = 0
        self.rows = 0
        self.opts = {}
        self.stop_flag = threading.Event()

    def log(self, level, msg):
        self.logs.append((level, msg))

    def text(self):
        return "\n".join(m for _, m in self.logs)


class TestSweep:
    ORGS = [{"name": "A協会", "url": "https://a.jp/"},
            {"name": "B協会", "url": "https://b.jp/"}]

    def test_結果の表を作る(self):
        get = fake({"https://a.jp/": AUTO.encode(), "https://a.jp/rss/news.xml": RSS,
                    "https://b.jp/": PLAIN.encode()})
        job = FakeJob()
        rows = F.sweep(self.ORGS, job=job, fetcher=get, sleep=0)
        assert len(rows) == 2
        assert rows[0]["結果"] == "読めた" and rows[0]["RSSのURL"].endswith("news.xml")
        assert rows[1]["結果"] == "RSSが見つかりません"
        assert job.done == 2

    def test_進行をログに出す(self):
        get = fake({"https://a.jp/": AUTO.encode(), "https://a.jp/rss/news.xml": RSS,
                    "https://b.jp/": PLAIN.encode()})
        job = FakeJob()
        F.sweep(self.ORGS, job=job, fetcher=get, sleep=0)
        assert "○ A協会" in job.text() and "× B協会" in job.text()

    def test_停止を聞く(self):
        job = FakeJob()
        job.stop_flag.set()
        rows = F.sweep(self.ORGS, job=job, fetcher=fake({}), sleep=0)
        assert rows == []

    def test_件数の上限(self):
        rows = F.sweep(self.ORGS, fetcher=fake({}), limit=1, sleep=0)
        assert len(rows) == 1

    def test_設定に足せる形に直す(self):
        get = fake({"https://a.jp/": AUTO.encode(), "https://a.jp/rss/news.xml": RSS,
                    "https://b.jp/": PLAIN.encode()})
        rows = F.sweep(self.ORGS, fetcher=get, sleep=0)
        feeds = F.found_feeds(rows)
        assert len(feeds) == 1
        assert feeds[0]["url"] == "https://a.jp/rss/news.xml"
        assert feeds[0]["name"] == "日本証券業協会"        # フィード自身の名前を使う

    def test_足せる形は設定の検証を通る(self):
        from core.preferences import validate_preferences
        get = fake({"https://a.jp/": AUTO.encode(), "https://a.jp/rss/news.xml": RSS})
        feeds = F.found_feeds(F.sweep(self.ORGS[:1], fetcher=get, sleep=0))
        rows = [{k: v for k, v in f.items() if k != "why"} for f in feeds]
        assert len(validate_preferences({"custom_feeds": rows})["custom_feeds"]) == 1


class TestMode:
    def test_モードとして登録されている(self):
        from core.bulk import BULK
        from core.settings import MODES
        assert "feedfind" in BULK
        assert MODES["feedfind"]["label"] == "RSSを探す"
        assert MODES["feedfind"]["gate"] == "feedfind_enabled"

    def test_既定ではオフ(self):
        from core.settings import DEFAULT_SETTINGS
        assert DEFAULT_SETTINGS["feedfind_enabled"] is False

    def test_リンク集は公式ページだけ(self):
        for p in F.LINK_PAGES:
            assert p["url"].startswith("https://")
            assert any(h in p["url"] for h in ("fsa.go.jp", "jpx.co.jp"))


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))

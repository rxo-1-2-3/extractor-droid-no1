# -*- coding: utf-8 -*-
"""おすすめRSSと、JPX公式6本すべてを見ているかの確認。"""

import re

import pytest

from core import watch


@pytest.fixture()
def client(tmp_path, monkeypatch):
    import app as appmod
    appmod.app.config["TESTING"] = True
    with appmod.app.test_client() as c:
        yield c


class TestJpxFeeds:
    """JPX公式のRSSは6本。うち5本を既定で見ており、derivatives-suspended
    （先物・オプションの売買停止）は個別株の取り直しが起きないので既定では見張らない。
    代わりにおすすめから足せる。"""

    WATCHED = ("markets_news", "jpx-news", "equities-suspended",
               "alerts", "site-updates")

    def test_既定で5本を見ている(self):
        urls = " ".join(watch.NEWS_FEEDS)
        for name in self.WATCHED:
            assert f"/rss/{name}.xml" in urls, name

    def test_先物の売買停止は既定では見張らない(self):
        assert not any("derivatives" in u for u in watch.NEWS_FEEDS)

    def test_先物の売買停止はおすすめから足せる(self):
        urls = [f["url"] for f in watch.RECOMMENDED_FEEDS]
        assert "https://www.jpx.co.jp/rss/derivatives-suspended.xml" in urls

    def test_足した場合は知らせるだけ(self):
        # 足しても現物の売買停止情報を取り直したりはしない
        rule = watch._feed_rule("https://www.jpx.co.jp/rss/derivatives-suspended.xml")
        assert rule is not None and rule["mode"] is None
        assert "先物" in rule["label"]

    def test_現物の売買停止は取り直す(self):
        rule = watch._feed_rule("https://www.jpx.co.jp/rss/equities-suspended.xml")
        assert rule["mode"] == "jpx"
        assert rule["include"] == ("売買停止情報",)

    def test_フィード名が重複していない(self):
        assert len(watch.NEWS_FEEDS) == len(set(watch.NEWS_FEEDS))


class TestRecommended:
    # 公的機関・取引所・業界団体の公式ドメインだけ。探索で読めたものを足している
    HOSTS = {"www.fsa.go.jp", "www.boj.or.jp", "www.jpx.co.jp", "www.jscc.co.jp",
        # ODX（大阪デジタルエクスチェンジ）は免許を受けた公式PTS運営者
        "www.odx.co.jp",
             "www.jsda.or.jp", "www.nse.or.jp", "www.sse.or.jp", "www.t2fifa.or.jp",
             "www.zenginkyo.or.jp", "www.cftc.gov", "www.fca.org.uk"}

    def test_公式ドメインのhttpsだけ(self):
        for f in watch.RECOMMENDED_FEEDS:
            assert f["url"].startswith("https://"), f["url"]
            host = re.match(r"https://([^/]+)/", f["url"]).group(1)
            assert host in self.HOSTS, host

    def test_必要な項目がそろっている(self):
        # page / place は画面側の一覧（FEED_PAGES / FEED_PLACES）の値でなければ
        # 保存時に弾かれる。思い込みの値を書かないよう、本物の一覧と突き合わせる
        from core.preferences import FEED_PAGES, FEED_PLACES
        for f in watch.RECOMMENDED_FEEDS:
            assert f["name"] and f["why"] and f["url"]
            assert f["page"] in FEED_PAGES, (f["name"], f["page"])
            assert f["place"] in FEED_PLACES, (f["name"], f["place"])
            assert 1 <= f["limit"] <= 50

    def test_そのまま保存できる(self):
        # おすすめを全部足して保存しても設定の検証を通る（画面で足せる＝保存できる）
        from core.preferences import validate_preferences
        rows = [{"name": f["name"], "url": f["url"], "page": f["page"],
                 "place": f["place"], "limit": f["limit"], "enabled": True}
                for f in watch.RECOMMENDED_FEEDS]
        got = validate_preferences({"custom_feeds": rows})["custom_feeds"]
        assert len(got) == len(rows)

    def test_RSSの上限を超えない(self):
        # custom_feeds は20件まで。おすすめを全部足しても余裕を残す
        assert len(watch.RECOMMENDED_FEEDS) <= 15

    def test_理由が書いてある(self):
        # 「なぜ株に関係するのか」が無いおすすめは出さない
        for f in watch.RECOMMENDED_FEEDS:
            assert len(f["why"]) >= 15, f["name"]

    def test_URLが重複していない(self):
        urls = [f["url"] for f in watch.RECOMMENDED_FEEDS]
        assert len(urls) == len(set(urls))

    def test_既定で監視しているものは入れない(self):
        # 既定に入っているフィードをおすすめに出すと二重になる
        for f in watch.RECOMMENDED_FEEDS:
            assert f["url"] not in watch.NEWS_FEEDS

    def test_既定のフィードは増えていない(self):
        # おすすめは「足せる」だけ。勝手に取得先を増やさない
        assert all("fsa.go.jp" not in u and "boj.or.jp" not in u
                   for u in watch.NEWS_FEEDS)
        assert len(watch.WATCH_FEEDS) == 6

    def test_追加済みが分かる(self):
        url = watch.RECOMMENDED_FEEDS[0]["url"]
        got = {f["url"]: f["added"] for f in watch.recommended_feeds([url])}
        assert got[url] is True
        assert got[watch.RECOMMENDED_FEEDS[1]["url"]] is False

    def test_末尾のスラッシュ違いも追加済みと見る(self):
        url = watch.RECOMMENDED_FEEDS[0]["url"]
        got = {f["url"]: f["added"] for f in watch.recommended_feeds([url + "/"])}
        assert got[url] is True

    def test_空や変な値で落ちない(self):
        for cur in ([], None, ["", "   ", None]):
            assert len(watch.recommended_feeds(cur or [])) == len(watch.RECOMMENDED_FEEDS)

    def test_元の一覧を書き換えない(self):
        before = [dict(f) for f in watch.RECOMMENDED_FEEDS]
        watch.recommended_feeds([watch.RECOMMENDED_FEEDS[0]["url"]])
        assert [dict(f) for f in watch.RECOMMENDED_FEEDS] == before
        assert "added" not in watch.RECOMMENDED_FEEDS[0]


class TestRdfFeeds:
    """日銀・金融庁系は RSS 1.0（RDF）で来る。読めるかどうか。"""

    RDF = ('<?xml version="1.0" encoding="utf-8"?>'
           '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"'
           ' xmlns="http://purl.org/rss/1.0/"'
           ' xmlns:dc="http://purl.org/dc/elements/1.1/">'
           '<channel rdf:about="https://www.boj.or.jp/"><title>日本銀行</title></channel>'
           '<item rdf:about="https://www.boj.or.jp/a.htm">'
           '<title>当面の長期国債等の買入れの運営について</title>'
           '<link>https://www.boj.or.jp/a.htm</link>'
           '<dc:date>2026-12-09T15:00:00+09:00</dc:date></item>'
           '</rdf:RDF>')

    def test_RDFの項目を読める(self):
        rows = watch.parse_updates(self.RDF.encode())
        assert len(rows) == 1
        assert rows[0]["title"].startswith("当面の長期国債等")
        assert rows[0]["date"] == "2026-12-09"
        assert rows[0]["url"] == "https://www.boj.or.jp/a.htm"

    def test_RDFのフィード名を読める(self):
        # <channel rdf:about="..."> に属性が付くので、属性なし前提だと名前が出ない
        assert watch._feed_title(self.RDF.encode()) == "日本銀行"

    def test_普通のRSSも読める(self):
        rss = ("<rss version='2.0'><channel><title>JPX</title>"
               "<item><title>売買停止</title><link>https://x/</link>"
               "<pubDate>Tue, 09 Dec 2026 15:00:00 +0900</pubDate></item>"
               "</channel></rss>")
        assert watch._feed_title(rss.encode()) == "JPX"
        assert watch.parse_updates(rss.encode())[0]["date"] == "2026-12-09"


class TestApi:
    def test_一覧が取れる(self, client):
        d = client.get("/api/feeds/recommended").get_json()
        assert len(d["items"]) == len(watch.RECOMMENDED_FEEDS)
        assert all("why" in f and "added" in f for f in d["items"])

    def test_保存済みなら追加済みになる(self, client, monkeypatch):
        import app as appmod
        url = watch.RECOMMENDED_FEEDS[0]["url"]
        monkeypatch.setattr(appmod, "load_settings",
                            lambda: {"custom_feeds": [{"name": "x", "url": url}]})
        items = client.get("/api/feeds/recommended").get_json()["items"]
        assert items[0]["added"] is True

    def test_キャッシュさせない(self, client):
        res = client.get("/api/feeds/recommended")
        assert res.headers.get("Cache-Control") == "no-store"


class TestDateFormats:
    """探索で実際に出てきた日付の書き方（読めないと最新順が崩れる）。"""

    def test_月名が先に来る書き方(self):
        # 英国FCAのフィードがこの形
        assert watch._iso("Monday, December 7, 2026 - 08:34") == "2026-12-07"
        assert watch._iso("December 7, 2026") == "2026-12-07"
        assert watch._iso("Dec 7, 2026") == "2026-12-07"

    def test_日が先に来る書き方(self):
        assert watch._iso("Tue, 09 Dec 2026 15:00:00 +0900") == "2026-12-09"

    def test_年月日(self):
        assert watch._iso("2026年11月27日") == "2026-11-27"

    def test_令和(self):
        assert watch._iso("令和8年11月27日") == "2026-11-27"
        assert watch._iso("令和 8年 1月 5日") == "2026-01-05"

    def test_ISO形式(self):
        assert watch._iso("2026-12-09T15:00:00+09:00") == "2026-12-09"
        assert watch._iso("2026/12/09") == "2026-12-09"

    def test_読めなければそのまま(self):
        assert watch._iso("なにか") == "なにか"
        assert watch._iso("") == ""
        assert watch._iso(None) == ""


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))


class TestCdataTitles:
    """CDATAで囲まれたタイトルが読めるか。

    `<![CDATA[…]]>` は中に > を含まないので、タグを消す正規表現が
    中身ごと丸ごと食ってしまい、タイトルが空になって1件も読めなくなっていた。
    例外も出ず「更新なし」に見えるため、気づきにくい。
    ODXのRSS（196件）が0件になっていたのが発覚のきっかけ。
    """

    FEED = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <title><![CDATA[テスト お知らせ]]></title>
  <link>https://example.co.jp/news/</link>
  <item>
    <title><![CDATA[2026年11月の月次レポートを掲載しました]]></title>
    <link>https://example.co.jp/news/a/</link>
    <pubDate>Tue, 01 Dec 2026 06:30:00 GMT</pubDate>
  </item>
  <item>
    <title>CDATAなしのタイトル</title>
    <link>https://example.co.jp/news/b/</link>
    <pubDate>Mon, 30 Nov 2026 01:00:00 GMT</pubDate>
  </item>
</channel></rss>"""

    def test_CDATAのタイトルを読む(self):
        got = watch.parse_updates(self.FEED.encode("utf-8"), "https://example.co.jp/")
        assert len(got) == 2
        assert got[0]["title"] == "2026年11月の月次レポートを掲載しました"
        assert "CDATA" not in got[0]["title"]

    def test_CDATAなしも読める(self):
        got = watch.parse_updates(self.FEED.encode("utf-8"), "https://example.co.jp/")
        assert got[1]["title"] == "CDATAなしのタイトル"

    def test_日付とリンクも取れる(self):
        got = watch.parse_updates(self.FEED.encode("utf-8"), "https://example.co.jp/")
        assert got[0]["date"] == "2026-12-01"
        assert got[0]["url"] == "https://example.co.jp/news/a/"

    def test_タグ混じりのCDATAも中身だけ残す(self):
        feed = self.FEED.replace("2026年11月の月次レポートを掲載しました",
                                 "<b>強調</b>つきタイトル")
        got = watch.parse_updates(feed.encode("utf-8"), "https://example.co.jp/")
        assert got[0]["title"] == "強調つきタイトル"


class TestHostHeaders:
    """ホストごとに足すヘッダ。ODXは Referer/Origin が無いと403を返す。

    403は見張り全体を止める作りなので、ヘッダを足さずにODXのRSSを登録すると
    その時点で見張りが停止してしまう。
    """

    def test_ODXにはRefererとOriginを足す(self):
        h = watch._headers_for("https://www.odx.co.jp/rss-news-ja.xml")
        assert h["Referer"] == "https://www.odx.co.jp/"
        assert h["Origin"] == "https://www.odx.co.jp"

    def test_ほかのホストはそのまま(self):
        h = watch._headers_for("https://www.jpx.co.jp/rss/site-updates.xml")
        assert "Referer" not in h and "Origin" not in h
        assert "User-Agent" in h

    def test_Cookieは使わない(self):
        for u in ("https://www.odx.co.jp/x.xml", "https://www.jpx.co.jp/y.xml"):
            assert "Cookie" not in watch._headers_for(u)

    def test_読めないURLでも落ちない(self):
        for u in ("", None, "ftp://x", "not a url"):
            assert "User-Agent" in watch._headers_for(u)

    def test_おすすめに登録したODXのURLがヘッダ対象(self):
        f = [x for x in watch.RECOMMENDED_FEEDS if "ODX" in x["name"]][0]
        assert "Referer" in watch._headers_for(f["url"])

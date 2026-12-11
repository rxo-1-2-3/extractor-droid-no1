"""RSS見張りを、作ったフィードを食わせて試す。

外には一切出ない（fetch を差し替える）。見るのは次の点。
  ・公式と同じ形のXML（rss2.0 / channel/item / title・link・guid・pubDate）を読めるか
  ・どの更新がどのモードを動かすか（ルールの当たり方）
  ・同じ更新で二度動かさないか（理念4）
  ・1回の見張りで同じモードを何度も動かさないか
  ・相対リンクがフィードのホストで絶対化されるか
  ・429/403で止まるか（理念1）

推測が混ざっている点。フィードの中身は本物ではなく、公式の構造に合わせて作った見本。
タイトルの文言は実機のサイト更新情報の言い回し（「…を更新しました」）に寄せてある。
日付・リンクは架空。

使い方: python tools/simulate_watch.py
"""

import sys
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import watch                                        # noqa: E402

_fails = []


def check(name, got, want):
    ok = got == want
    print(f"  [{'OK' if ok else 'NG'}] {name}")
    if not ok:
        print(f"        得た: {got}")
        print(f"        期待: {want}")
        _fails.append(name)


def feed(*items, title="サイト更新情報", link="https://www.jpx.co.jp/"):
    """公式と同じ形のRSS2.0を作る（item は title/link/guid/pubDate のみ）。"""
    body = "".join(
        f"<item><title>{t}</title><link>{u}</link>"
        f'<guid isPermaLink="false">{i}</guid>'
        f"<pubDate>{d}</pubDate></item>"
        for i, (t, u, d) in enumerate(items))
    return (f'<?xml version="1.0" encoding="UTF-8"?>'
            f'<rss version="2.0"><channel><title>{title}</title>'
            f"<link>{link}</link><description></description>"
            f"{body}</channel></rss>").encode("utf-8")


RFC = "Tue, 08 Dec 2026 15:30:00 +0900"


def case_parse():
    print("\n■ 公式と同じ形のXMLを読む")
    raw = feed(("制限値幅のページを更新しました", "/markets/a.html", RFC))
    rows = watch.parse_updates(raw, "https://www.jpx.co.jp/rss/site-updates.xml")
    check("1件読む", len(rows), 1)
    check("日付をISOに直す", rows[0]["date"], "2026-12-08")
    check("相対リンクを絶対化", rows[0]["url"], "https://www.jpx.co.jp/markets/a.html")
    check("項目にcategoryは無い", rows[0]["category"], "")

    print("\n■ 相対リンクはフィードのホストを基準にする（JPX決め打ちにしない）")
    rows = watch.parse_updates(feed(("お知らせ", "/news/x.html", RFC)),
                               "https://www.fsa.go.jp/fsaNewsListAll_rss2.xml")
    check("金融庁のまま", rows[0]["url"], "https://www.fsa.go.jp/news/x.html")

    print("\n■ 日付が読めない・項目が空でも落ちない")
    rows = watch.parse_updates(feed(("売買停止情報を更新しました", "", "")), "x")
    check("1件は残る", len(rows), 1)
    check("URLは空のまま", rows[0]["url"], "")
    check("壊れたXMLでも例外にしない", watch.parse_updates(b"<rss><channel>", "x"), [])


def case_rules():
    print("\n■ どの更新がどのモードを動かすか")
    for title, want in (
            ("制限値幅のページを更新しました", "jpx"),
            ("信用取引に関する規制等を更新しました", "jpx"),
            ("銘柄別信用取引残高を更新しました", "jpx"),
            ("制度信用・貸借銘柄一覧を更新しました", "taisyaku"),
            ("新規上場のお知らせ", "jlist"),
            ("上場廃止銘柄一覧のページを更新しました", "jlist"),
            ("市場区分の変更銘柄一覧を更新しました", "jlist"),
            ("権利処理に関する情報を更新しました", "jpx"),
            ("立会外分売のお知らせ", "jpx"),
            ("自己株式立会外買付取引情報のページを更新しました", "jpx"),
            ("JSCCの清算に関する資料を掲載しました", "jscc"),
    ):
        r = watch.match_rule(title)
        check(f"{title[:22]} → {want}", (r or {}).get("mode"), want)

    print("\n■ 先物の値幅は内国株として動かさない（記録だけ）")
    r = watch.match_rule("金先物取引等の制限値幅拡大について")
    check("モードなし", (r or {}).get("mode"), None)
    check("ラベルは付く", "内国株ではない" in (r or {}).get("label", ""), True)

    print("\n■ 関係ない更新は当たらない")
    for title in ("JPX Derivatives Market Highlights(2026年2Q版)を掲載しました",
                  "アナリストレポートのページを更新しました",
                  "IFRSに関する東証の取組みを更新しました"):
        check(f"{title[:24]} → 当たらない", watch.match_rule(title), None)

    print("\n■ 当たった更新は関係する表だけ取り直す（理念4）")
    r = watch.match_rule("制限値幅のページを更新しました")
    check("includeが付く", watch.job_options(r),
          {"include": ["制限値幅_該当銘柄", "制限値幅_該当ETF", "制限値幅_ルール表"]})
    r = watch.match_rule("制度信用・貸借銘柄一覧を更新しました")
    check("includeが無いルールは全部取る", watch.job_options(r), {})


def case_feed_rules():
    print("\n■ 項目が銘柄名だけのフィード（フィード単位で判定）")
    for url, want in (("https://www.jpx.co.jp/rss/equities-suspended.xml", "売買停止（株式・銘柄別）"),
                      ("https://www.jpx.co.jp/rss/alerts.xml", "注意喚起（不明確な情報等）"),
                      ("https://www.jpx.co.jp/jscc/feed/urgent_info.xml", "JSCC緊急情報"),
                      ("https://www.jpx.co.jp/rss/site-updates.xml", None)):
        r = watch._feed_rule(url)
        check(f"{url.rsplit('/', 1)[-1]} → {want}", (r or {}).get("label"), want)

    print("\n■ 銘柄名だけの項目でも売買停止として拾う")
    raw = feed(("デジタルハーツホールディングス(3676)", "/x.html", RFC),
               title="売買停止（株式関連）")
    res = watch.check(url="https://www.jpx.co.jp/rss/equities-suspended.xml", raw=raw)
    check("1件当たる", len(res["hits"]), 1)
    check("jpxの売買停止情報を取り直す", res["hits"][0]["opts"], {"include": ["売買停止情報"]})

    print("\n■ 注意喚起フィードも同じ扱い")
    res = watch.check(url="https://www.jpx.co.jp/rss/alerts.xml",
                      raw=feed(("ある会社(1234)", "/y.html", RFC), title="注意喚起"))
    check("注意喚起情報を取り直す", res["hits"][0]["opts"], {"include": ["注意喚起情報"]})


def case_multi_feed():
    print("\n■ 複数フィードをまとめて見る")
    pages = {
        "https://www.jpx.co.jp/rss/site-updates.xml":
            feed(("制限値幅のページを更新しました", "/a.html", RFC),
                 ("売買停止情報を更新しました", "/b.html", RFC)),
        "https://www.jpx.co.jp/rss/markets_news.xml":
            feed(("新規上場のお知らせ", "/c.html", RFC),
                 # 同じ更新が2つのフィードに出ることがある
                 ("制限値幅のページを更新しました", "/a.html", RFC)),
    }

    def fake_fetch(url=None, timeout=30):
        return pages[url], url

    with mock.patch.object(watch, "fetch", fake_fetch), \
         mock.patch.object(watch.time, "sleep", lambda *_a: None):
        res = watch.check_feeds(list(pages))
    check("読んだ項目は4件", res["total"], 4)
    check("重複を除いて3件", len(res["hits"]), 3)
    keys = [h["key"] for h in res["hits"]]
    check("鍵が重複しない", len(set(keys)), 3)
    check("動かすモードはjpxとjlist", sorted({h["mode"] for h in res["hits"]}), ["jlist", "jpx"])

    print("\n■ フィードの間隔を空ける（理念1）")
    slept = []
    with mock.patch.object(watch, "fetch", fake_fetch), \
         mock.patch.object(watch.time, "sleep", lambda s: slept.append(s)):
        watch.check_feeds(list(pages))
    check("2本目の前に1.5秒", slept, [watch._FEED_GAP])


def case_stop():
    print("\n■ アクセス制限で止まる（理念1）")
    for code in (429, 403):
        err = urllib.error.HTTPError("u", code, "x", None, None)
        with mock.patch.object(watch.urllib.request, "urlopen", side_effect=err):
            try:
                watch.fetch("https://www.jpx.co.jp/rss/site-updates.xml")
                got = "例外なし"
            except RuntimeError as e:
                got = "止まる" if "見張りを止めます" in str(e) else f"別の理由:{e}"
            except Exception as e:                       # noqa: BLE001
                got = f"{type(e).__name__}"
        check(f"{code} で止まる", got, "止まる")

    print("\n■ 500はそのまま上に投げる（次回に再挑戦）")
    err = urllib.error.HTTPError("u", 500, "x", None, None)
    with mock.patch.object(watch.urllib.request, "urlopen", side_effect=err):
        try:
            watch.fetch("https://www.jpx.co.jp/rss/site-updates.xml")
            got = "例外なし"
        except urllib.error.HTTPError:
            got = "HTTPError"
        except Exception as e:                           # noqa: BLE001
            got = type(e).__name__
    check("HTTPErrorのまま", got, "HTTPError")


def case_dedupe():
    print("\n■ 同じ更新は同じ鍵になる（二度動かさないため）")
    a = {"date": "2026-12-08", "title": "制限値幅のページを更新しました", "url": "/a.html"}
    b = dict(a)
    c = dict(a, date="2026-12-09")
    check("同じ内容は同じ鍵", watch.entry_key(a), watch.entry_key(b))
    check("日付が違えば別の鍵", watch.entry_key(a) != watch.entry_key(c), True)
    check("鍵は32文字", len(watch.entry_key(a)), 32)


def case_feeds_list():
    print("\n■ 見張っているフィード")
    names = [u.rsplit("/", 1)[-1] for u in watch.WATCH_FEEDS]
    check("公式5本＋JSCC2本", names,
          ["site-updates.xml", "markets_news.xml", "equities-suspended.xml",
           "alerts.xml", "feed.xml", "urgent_info.xml"])
    check("デリバティブの売買停止は入れない（個別株に無関係）",
          any("derivatives" in u for u in watch.WATCH_FEEDS), False)
    check("ティッカー用にはお知らせも足す",
          any("jpx-news" in u for u in watch.NEWS_FEEDS), True)
    check("間隔の下限は10分", watch.WATCH_MIN_INTERVAL, 10)


def main():
    print("RSS見張り シミュレーション（外部通信なし）")
    for fn in (case_parse, case_rules, case_feed_rules, case_multi_feed,
               case_stop, case_dedupe, case_feeds_list):
        fn()
    print()
    if _fails:
        print(f"NG {len(_fails)}件: " + " / ".join(_fails))
        return 1
    print("すべて想定どおり")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

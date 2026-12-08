# -*- coding: utf-8 -*-
"""組織のサイトからRSSを探す。

なぜ探すのか
  「この一覧の組織を全部調べてRSSを足したい」というとき、URLを人の記憶や
  推測で書くと必ず間違いが混ざる（別のサイトを叩く事故にもなる）。
  そこで、リンク集のページから組織名とURLを読み取り、各サイトを実際に開いて
  RSSの在りかを自分で見つける。見つからなければ「無い」と書く。推測で埋めない。

探し方（上から順に、見つかった時点で止める）
  1. ページの <link rel="alternate" type="application/rss+xml"> （RSS自動検出。正式な方法）
  2. ページ中の <a href> で .xml / rss / feed を指すもの
  3. よくある置き場所（/rss.xml・/feed・/rss/index.xml …）を数か所だけ試す

守ること
  ・取得はすべて bulk.fetch_public_url 経由（SSRF対策と1.5秒ゲートを通る）
  ・1サイトあたりのリクエスト数に上限を設ける（相手に負荷をかけない）
  ・見つけたURLは、実際に読んで項目が1件以上あることを確かめてから「読めた」と言う
  ・ここでは設定を書き換えない。足すかどうかは人が決める
"""

from __future__ import annotations

import re
import time
import urllib.parse
from html.parser import HTMLParser

# リンク集のページ（組織名とURLの出どころ）。公式のページだけを置く。
LINK_PAGES = [
    {"name": "金融庁・証券取引等監視委員会 リンク集",
     "url": "https://www.fsa.go.jp/sesc/links/links.html"},
    {"name": "JPX提供サイト一覧",
     "url": "https://www.jpx.co.jp/news/related-sites/index.html"},
]

# 自分のサイト内や、調べても意味が無い行き先
_SKIP_HOST = re.compile(r"(?:^|\.)(?:google|facebook|twitter|x|youtube|instagram|"
                        r"linkedin|line|apple|microsoft)\.", re.I)
_SKIP_EXT = re.compile(r"\.(?:pdf|xlsx?|docx?|zip|csv|jpg|jpeg|png|gif|svg)$", re.I)

# よくあるRSSの置き場所（1〜3で見つからなかったときだけ試す）
COMMON_PATHS = ("/rss.xml", "/feed", "/rss/index.xml", "/index.xml", "/rss/")

MAX_TRIES_PER_SITE = 6          # 1サイトに投げるリクエストの上限
GAP = 1.5                       # 同じ相手に続けて投げるときの間隔（理念1）


# ── HTMLから拾う ─────────────────────────────────────────────────────────
class _LinkPageParser(HTMLParser):
    """リンク集ページから（表示名, URL）を拾う。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows: list[dict] = []
        self._href = None
        self._text: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        href = dict(attrs).get("href") or ""
        self._href = href.strip()
        self._text = []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag != "a" or self._href is None:
            return
        name = re.sub(r"[\s　]+", " ", "".join(self._text)).strip()
        if name and self._href.startswith(("http://", "https://")):
            self.rows.append({"name": name[:60], "url": self._href})
        self._href = None
        self._text = []


class _FeedLinkParser(HTMLParser):
    """ページから RSS自動検出タグと、RSSらしい <a href> を拾う。"""

    FEED_TYPES = ("application/rss+xml", "application/atom+xml", "application/rdf+xml",
                  "text/xml", "application/xml")

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.autodiscover: list[dict] = []
        self.anchors: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "link":
            rel = a.get("rel", "").lower()
            typ = a.get("type", "").lower()
            if "alternate" in rel and typ in self.FEED_TYPES and a.get("href"):
                self.autodiscover.append({"url": a["href"].strip(),
                                          "title": a.get("title", "").strip()})
        elif tag == "a" and a.get("href"):
            href = a["href"].strip()
            low = href.lower()
            if re.search(r"(?:rss|atom|feed)", low) or low.endswith((".xml", ".rdf")):
                self.anchors.append(href)


def _abs(href, base):
    try:
        return urllib.parse.urljoin(base, href)
    except ValueError:
        return href


def _host(url):
    try:
        return urllib.parse.urlparse(url).hostname or ""
    except ValueError:
        return ""


def organizations(page_url, raw=None, fetcher=None):
    """リンク集ページから組織の一覧（名前とサイトURL）を作る。

    同じホストは1件にまとめる（同じサイトを何度も調べない）。
    """
    if raw is None:
        raw = (fetcher or _get)(page_url)
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
    p = _LinkPageParser()
    try:
        p.feed(text)
    except Exception:
        pass
    base_host = _host(page_url)
    out, seen = [], set()
    for row in p.rows:
        url = row["url"]
        host = _host(url)
        if not host or host == base_host:
            continue                       # 自分のサイト内のリンクは組織ではない
        if _SKIP_HOST.search(host) or _SKIP_EXT.search(url):
            continue
        if host in seen:
            continue
        seen.add(host)
        out.append({"name": row["name"], "url": f"https://{host}/", "site": url})
    return out


# ── 1サイトを調べる ──────────────────────────────────────────────────────
def _get(url, timeout=20):
    from . import bulk
    return bulk.fetch_public_url(url, timeout=timeout)        # SSRF対策と間隔はこの中


def feed_candidates(site_url, raw=None, fetcher=None):
    """サイトのトップページから、RSSの候補URLを順番に並べる。"""
    get = fetcher or _get
    if raw is None:
        raw = get(site_url)
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
    p = _FeedLinkParser()
    try:
        p.feed(text)
    except Exception:
        pass
    out, seen = [], set()
    for hit in p.autodiscover:                 # 1. 自動検出タグ（いちばん確かな方法）
        u = _abs(hit["url"], site_url)
        if u not in seen:
            seen.add(u)
            out.append({"url": u, "how": "自動検出タグ", "title": hit["title"]})
    for href in p.anchors:                     # 2. ページ内のRSSらしいリンク
        u = _abs(href, site_url)
        if u not in seen:
            seen.add(u)
            out.append({"url": u, "how": "ページ内のリンク", "title": ""})
    return out


def verify(url, raw=None, fetcher=None):
    """そのURLが本当にRSS/Atomとして読めるか確かめる。

    「XMLが返ってきた」ではなく「項目が1件以上読めた」を合格にする。
    """
    from . import watch
    try:
        if raw is None:
            raw = (fetcher or _get)(url)
        items = watch.parse_updates(raw, url)
        if not items:
            return {"ok": False, "reason": "項目が読めません（RSSではないかもしれません）"}
        return {"ok": True, "feed": watch._feed_title(raw) or "", "count": len(items),
                "latest": items[0].get("title", "")[:60],
                "date": items[0].get("date", "")}
    except Exception as e:
        return {"ok": False, "reason": f"取得できません（{type(e).__name__}）"}


def find_for_site(site_url, fetcher=None, max_tries=MAX_TRIES_PER_SITE, sleep=GAP):
    """1サイトのRSSを探して、読めたものを返す。

    戻り値: {"url":…, "how":…, "feed":…, "count":…} / 見つからなければ
            {"url": "", "reason": …}
    """
    get = fetcher or _get
    tries = 0
    try:
        raw = get(site_url)
        tries += 1
    except Exception as e:
        return {"url": "", "reason": f"サイトが開けません（{type(e).__name__}）", "tries": tries}

    cands = feed_candidates(site_url, raw=raw)
    for c in cands:
        if tries >= max_tries:
            break
        if sleep:
            time.sleep(sleep)
        v = verify(c["url"], fetcher=get)
        tries += 1
        if v["ok"]:
            return {**c, **v, "tries": tries}

    for path in COMMON_PATHS:                   # 3. よくある置き場所
        if tries >= max_tries:
            break
        if sleep:
            time.sleep(sleep)
        u = urllib.parse.urljoin(site_url, path)
        v = verify(u, fetcher=get)
        tries += 1
        if v["ok"]:
            return {"url": u, "how": "よくある置き場所", "title": "", **v, "tries": tries}

    return {"url": "", "reason": "RSSが見つかりません", "tries": tries,
            "candidates": [c["url"] for c in cands[:5]]}


# ── 一覧をまとめて調べる ─────────────────────────────────────────────────
def sweep(orgs, job=None, fetcher=None, limit=200, sleep=GAP):
    """組織の一覧を順に調べて、結果の表を返す。

    job があれば進行をログに出す。1件ごとに間隔を空ける（理念1）。
    """
    rows = []
    orgs = list(orgs)[:limit]
    for i, org in enumerate(orgs, 1):
        if job is not None and getattr(job, "stop_flag", None) \
                and job.stop_flag.is_set():
            break
        got = find_for_site(org["url"], fetcher=fetcher, sleep=sleep)
        row = {"組織": org["name"], "サイト": org["url"],
               "RSSのURL": got.get("url", ""), "見つけ方": got.get("how", ""),
               "フィード名": got.get("feed", ""), "項目数": got.get("count", ""),
               "最新の日付": got.get("date", ""), "最新の見出し": got.get("latest", ""),
               "結果": "読めた" if got.get("url") else got.get("reason", "")}
        rows.append(row)
        if job is not None:
            job.done = i
            try:
                mark = "○" if got.get("url") else "×"
                job.log("info" if got.get("url") else "warn",
                        f"  {mark} {org['name']}：{got.get('url') or got.get('reason')}")
            except Exception:
                pass
        if i < len(orgs) and sleep:
            time.sleep(sleep)
    return rows


def found_feeds(rows):
    """sweep の結果から、設定に足せる形（custom_feeds の行）だけ取り出す。"""
    out = []
    for r in rows:
        if not r.get("RSSのURL"):
            continue
        out.append({"name": (r.get("フィード名") or r.get("組織") or "")[:40],
                    "url": r["RSSのURL"], "page": "all", "place": "side",
                    "limit": 5, "enabled": True,
                    "why": f"{r.get('組織', '')}（{r.get('見つけ方', '')}で発見）"})
    return out


# ── 抽出モードとして動かす ───────────────────────────────────────────────
def fetch_feedfind(job):
    """モード「RSSを探す」。リンク集の組織を順に調べて表にする。

    設定 feedfind_pages にページを並べれば、そこを調べる（空なら LINK_PAGES）。
    opts["include"] に組織名を入れると、その組織だけ調べる。
    """
    import pandas as pd

    from .settings import load_settings
    from .utils import safe_sheet_name

    cfg = load_settings()
    pages = [p for p in (job.opts.get("feedfind_pages")
                         or cfg.get("feedfind_pages") or []) if str(p).strip()]
    sources = ([{"name": str(u), "url": str(u)} for u in pages] if pages else LINK_PAGES)

    want = set(job.opts.get("include") or [])
    orgs, seen_host = [], set()
    for src in sources:
        try:
            raw = _get(src["url"])
        except Exception as e:
            job.log("warn", f"リンク集が開けません：{src['name']}（{type(e).__name__}）")
            continue
        found = organizations(src["url"], raw=raw)
        job.log("info", f"{src['name']}：{len(found)}組織のリンクを読みました")
        for o in found:
            host = _host(o["url"])
            if host in seen_host:
                continue
            if want and o["name"] not in want:
                continue
            seen_host.add(host)
            orgs.append(o)
        time.sleep(GAP)

    if not orgs:
        job.log("warn", "調べる組織がありません（リンク集が読めなかった可能性）")
        return {"RSS探索": pd.DataFrame([{"結果": "組織が見つかりませんでした"}])}

    job.total = len(orgs)
    job.done = 0
    job.log("info", f"RSSを探します：{len(orgs)}組織"
                    f"（1サイトあたり最大{MAX_TRIES_PER_SITE}リクエスト・{GAP}秒間隔）")

    rows = sweep(orgs, job=job)
    ok = [r for r in rows if r["RSSのURL"]]
    job.rows = len(rows)
    job.log("success", f"RSSを探し終えました：{len(ok)}組織で見つかり、"
                       f"{len(rows) - len(ok)}組織では見つかりませんでした")
    if ok:
        job.log("info", "見つかったRSSは設定ページの「RSSの追加と表示場所」から足せます")

    out = {safe_sheet_name("RSS探索"): pd.DataFrame(rows)}
    if ok:
        out[safe_sheet_name("RSS探索_見つかった分")] = pd.DataFrame(found_feeds(rows))
    return out

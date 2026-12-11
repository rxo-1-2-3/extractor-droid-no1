# -*- coding: utf-8 -*-
"""サイトを巡回して、ページ・配布ファイル・API の一覧をCSVに出す（手元のPCで動かす道具）。

何のためか
  取得先の漏れ探しには、サイトの「どこに何が置いてあるか」の一覧が要る。
  クラウド側からは JAX（403）など見えないサイトがあるので、利用者のPCで巡回して
  結果のCSVを渡してもらう。出力は今まで使ってきたクローラーと同じ列なので、
  そのまま tools/crawl_diff.py / tools/catalog_merge.py にかけられる。

使い方（Windows の PowerShell でも同じ）
  python tools/site_crawl.py https://www.odx.co.jp/ https://www.japanalternativex.co.jp/ --render

  --render      ブラウザ（Playwright）で描画してから読む。JSで中身を出すサイト向け。
                描画中にページが叩いた API（XHR/fetch）も「種別=API」で記録する。
                JAX・ODX はどちらも JS で表を出すので付けるのがおすすめ。
  --max-pages   1サイトで開くページ数の上限（既定 300）
  --max-found   1サイトで記録するURL数の上限（既定 3000）
  --no-head     配布ファイル（PDF/Excel/CSV…）の存在確認（HEAD）をしない。速いが HTTPコードが空になる
  --out         出力フォルダ（既定 output/crawl）

守っていること（理念1）
  ・同じホストへは 1.5 秒以上あけて1件ずつ。並列にしない
  ・robots.txt で禁止されたURLは開かない（記録だけ残す）
  ・403 / 429 が返ったら、そのサイトの巡回をそこで止める（回り道はしない）
  ・配布ファイルは中身を落とさず HEAD で存在と大きさだけ確かめる
  ・Referer は「そのリンクがあった自分のページ」をそのまま送る（ブラウザと同じ）
  ・画像・フォント・動画は読み込まない（--render のときも止める）

出力の列
  URL, 階層, title, HTTPコード, ステータス, Content-Type, サイズ(bytes), 最終更新,
  種別(リンク/API), 内部/外部, 被リンク数, 検出元
"""
from __future__ import annotations

import argparse
import collections
import csv
import html as _html
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

try:
    from core.settings import SLEEP_FLOOR, UA
except Exception:                                  # 単体で持ち出しても動くように
    SLEEP_FLOOR = 1.5
    UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"

COLS = ["URL", "階層", "title", "HTTPコード", "ステータス", "Content-Type", "サイズ(bytes)",
        "最終更新", "種別", "内部/外部", "被リンク数", "検出元"]
DATA_EXT = re.compile(r"\.(pdf|xlsx?|xlsm|csv|tsv|zip|json|xml|txt)$", re.I)
SKIP_EXT = re.compile(r"\.(png|jpe?g|gif|svg|webp|ico|bmp|css|js|mjs|map|woff2?|ttf|otf|eot|"
                      r"mp4|mp3|m4a|mov|avi|webm)$", re.I)
# HTML・スクリプトの中に文字列で埋まっているファイルやAPIのURL
EMBEDDED = re.compile(r"""["'(]((?:https?://|/)[^"'()<>\s]+?(?:\.(?:pdf|xlsx?|xlsm|csv|tsv|zip|json|xml)|/api/[^"'()<>\s]*))["')]""",
                      re.I)
LINK_ATTRS = (("a", "href"), ("area", "href"), ("iframe", "src"), ("frame", "src"),
              ("link", "href"), ("option", "value"), ("form", "action"))
MAX_HTML = 5 * 1024 * 1024
STOP_CODES = (403, 429)
SOURCES_KEEP = 20                                  # 検出元は先頭からこの数まで書く


def say(msg):
    """すぐ画面に出す（Windows の PowerShell でも溜めない）。"""
    print(msg, flush=True)


def base_domain(host):
    return host[4:] if host.startswith("www.") else host


def is_internal(url, host):
    h = (urllib.parse.urlsplit(url).hostname or "").lower()
    b = base_domain(host)
    return h == host or h == b or h.endswith("." + b)


def normalize(url, base):
    """相対URLを絶対にし、#以降を落とす。リンクでないもの（mailto: など）は None。"""
    u = _html.unescape((url or "").strip())
    if not u or u.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
        return None
    u = urllib.parse.urljoin(base, u)
    u, _ = urllib.parse.urldefrag(u)
    if not u.startswith(("http://", "https://")):
        return None
    return u


def path_of(url):
    return urllib.parse.urlsplit(url).path


def to_ascii_url(url):
    """日本語などの入ったURLを、送れる形（%エンコード）にする。すでに%のものは崩さない。
    例: /files/disclosure/PTS信用取引の….pdf"""
    p = urllib.parse.urlsplit(url)
    host = p.hostname.encode("idna").decode() if p.hostname else ""
    netloc = host + (f":{p.port}" if p.port else "")
    path = urllib.parse.quote(p.path, safe="/%:@!$&'()*+,;=-._~")
    query = urllib.parse.quote(p.query, safe="=&%/:?+,;@!$'()*-._~")
    return urllib.parse.urlunsplit((p.scheme, netloc, path, query, ""))


def keep_response(url, headers):
    """描画中の通信のうち記録するもの。Next.js がページ移動の下読みに使う
    ?_rsc= の通信（text/x-component）はデータではないので外す。"""
    ctype = (headers.get("content-type") or "").lower()
    if "_rsc=" in urllib.parse.urlsplit(url).query or "text/x-component" in ctype:
        return False
    return True


def looks_data(url):
    return bool(DATA_EXT.search(path_of(url)))


def looks_skip(url):
    return bool(SKIP_EXT.search(path_of(url)))


def extract_links(html_text, base):
    """HTMLからリンクを集める。属性のリンクに加え、スクリプト内に文字列で
    書かれたファイル・APIのURLも拾う（JSで一覧を描くサイトのため）。"""
    out = []
    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html_text, "html.parser")
        title = soup.title.get_text(" ", strip=True) if soup.title else ""
        for tag, attr in LINK_ATTRS:
            for el in soup.find_all(tag):
                v = el.get(attr)
                if not v:
                    continue
                if tag == "option" and not ("/" in v or looks_data(v)):
                    continue                        # 値が数字だけの選択肢は飛ばす
                if tag == "link" and not any(r in (el.get("rel") or []) for r in ("alternate",)):
                    continue                        # CSS などは要らない（RSSだけ拾う）
                out.append(v)
    except Exception:
        m = re.search(r"<title[^>]*>(.*?)</title>", html_text, re.S | re.I)
        title = re.sub(r"\s+", " ", _html.unescape(m.group(1))).strip() if m else ""
        out += re.findall(r"""href\s*=\s*["']([^"']+)["']""", html_text, re.I)
    out += [m.group(1) for m in EMBEDDED.finditer(html_text)]
    seen, links = set(), []
    for v in out:
        u = normalize(v, base)
        if u and u not in seen:
            seen.add(u)
            links.append(u)
    return title, links


class Crawler:
    """1サイトぶんの巡回。opener を差し替えれば通信なしで試せる。"""

    def __init__(self, start, max_pages=300, max_found=3000, head=True, render=False,
                 interval=SLEEP_FLOOR, opener=None, log=say, clock=time.monotonic,
                 sleep=time.sleep):
        self.start = start
        self.host = (urllib.parse.urlsplit(start).hostname or "").lower()
        self.max_pages, self.max_found = max_pages, max_found
        self.head, self.render = head, render
        self.interval = max(float(interval), SLEEP_FLOOR)      # 下限は割らない
        self.opener = opener or self._urlopen
        self.log, self.clock, self.sleep = log, clock, sleep
        self.rec = {}                                   # URL → 1行
        self.sources = collections.defaultdict(list)    # URL → 見つけたページ
        self.last = {}                                  # ホスト → 最後に叩いた時刻
        self.stopped = ""                               # 止めた理由
        self.interrupted = False                        # Ctrl+C で止めたか
        self.robots = None
        self._browser = None

    # ── 通信 ──────────────────────────────────────────────
    def _wait(self, url):
        h = urllib.parse.urlsplit(url).hostname
        t = self.last.get(h)
        if t is not None:
            left = self.interval - (self.clock() - t)
            if left > 0:
                self.sleep(left)
        self.last[h] = self.clock()

    def _urlopen(self, url, method="GET", referer=None):
        """(HTTPコード, ヘッダdict, 本文bytes, 最終URL)。本文は HTML のときだけ読む。"""
        hdr = {"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
               "Accept-Language": "ja,en;q=0.8"}
        if referer:
            hdr["Referer"] = referer
        req = urllib.request.Request(to_ascii_url(url), headers=hdr, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                h = {k.lower(): v for k, v in r.headers.items()}
                body = b""
                ctype = h.get("content-type", "").lower()
                if method == "GET" and ("html" in ctype or "text/plain" in ctype):
                    body = r.read(MAX_HTML + 1)[:MAX_HTML]      # 配布ファイルの中身は読まない
                return r.status, h, body, r.geturl()
        except urllib.error.HTTPError as e:
            return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, b"", url
        except Exception as e:
            return 0, {"x-error": f"{type(e).__name__}: {e}"[:200]}, b"", url

    def _fetch(self, url, method="GET", referer=None):
        self._wait(url)
        return self.opener(url, method=method, referer=referer)

    # ── 記録 ──────────────────────────────────────────────
    def _row(self, url, depth, kind="リンク"):
        r = self.rec.get(url)
        if r is None:
            r = {c: "" for c in COLS}
            r.update({"URL": url, "階層": depth, "種別": kind,
                      "内部/外部": "内部" if is_internal(url, self.host) else "外部"})
            self.rec[url] = r
        return r

    def _fill(self, r, code, headers, title=""):
        r["HTTPコード"] = code or ""
        r["Content-Type"] = (headers.get("content-type") or "").split(";")[0].strip()
        r["サイズ(bytes)"] = headers.get("content-length", "")
        r["最終更新"] = headers.get("last-modified", "")
        if title:
            r["title"] = title
        if code == 200:
            r["ステータス"] = "正常"
        elif code in (301, 302, 303, 307, 308):
            r["ステータス"] = "リダイレクト"
        elif code in STOP_CODES:
            r["ステータス"] = "アクセス制限（ここで巡回を止めた）"
        elif code == 0:
            r["ステータス"] = "つながらない " + headers.get("x-error", "")
        else:
            r["ステータス"] = "エラー"

    def _add_source(self, url, page):
        if page not in self.sources[url]:
            self.sources[url].append(page)

    # ── robots.txt ───────────────────────────────────────
    def _load_robots(self):
        rp = urllib.robotparser.RobotFileParser()
        robots = f"{urllib.parse.urlsplit(self.start).scheme}://{self.host}/robots.txt"
        code, _, body, _ = self._fetch(robots)
        if code in STOP_CODES or code == 0 or code >= 500:
            # 断られた・混んでいる・読めない。どれも「入らない」側に倒す
            self.stopped = f"robots.txt で {code or 'つながらない'}"
            rp.parse(["User-agent: *", "Disallow: /"])
        elif code == 200 and body:
            rp.parse(body.decode("utf-8", "replace").splitlines())
        else:
            rp.parse([])                            # 無ければ全部許可
        self.robots = rp

    def allowed(self, url):
        return self.robots is None or self.robots.can_fetch(UA, url)

    # ── 描画（--render）────────────────────────────────────
    def _render(self, url, referer):
        """Playwrightで開き、(HTTPコード, ヘッダ, HTML, 最終URL, [API])。"""
        if self._browser is None:
            from playwright.sync_api import sync_playwright
            self._pw = sync_playwright().start()
            self._browser = self._pw.chromium.launch(headless=True)
            self._ctx = self._browser.new_context(locale="ja-JP", user_agent=UA)
            self._ctx.route("**/*", lambda route: route.abort()
                            if route.request.resource_type in ("image", "font", "media")
                            else route.continue_())
        self._wait(url)
        apis = []
        pg = self._ctx.new_page()

        def on_resp(resp):
            rt = resp.request.resource_type
            if rt in ("xhr", "fetch") or looks_data(resp.url):
                try:
                    h = {k.lower(): v for k, v in resp.headers.items()}
                except Exception:
                    h = {}
                if keep_response(resp.url, h):
                    apis.append((resp.url, resp.status, h))
        pg.on("response", on_resp)
        try:
            # networkidle まで待つと、通信をつなぎっぱなしにするサイトでは毎ページ
            # 上限まで待たされて止まって見える。DOMができたら、通信が落ち着くのを
            # 最大8秒だけ待って先へ進む。
            resp = pg.goto(url, wait_until="domcontentloaded", timeout=30000,
                           referer=referer or None)
            try:
                pg.wait_for_load_state("networkidle", timeout=8000)
            except Exception:
                pass
            code = resp.status if resp else 0
            h = {k.lower(): v for k, v in (resp.headers.items() if resp else [])}
            text = pg.content()
            return code, h, text, pg.url, apis
        except Exception as e:
            return 0, {"x-error": f"{type(e).__name__}: {e}"[:200]}, "", url, apis
        finally:
            pg.close()

    def close(self):
        if self._browser is not None:
            try:
                self._ctx.close()
                self._browser.close()
                self._pw.stop()
            except Exception:
                pass
            self._browser = None

    # ── 巡回 ──────────────────────────────────────────────
    def run(self):
        self._load_robots()
        if self.stopped:
            r = self._row(self.start, 0)
            r["ステータス"] = f"アクセス制限（{self.stopped}）"
            self.log(f"  {self.host}: 巡回できません（{self.stopped}）")
            return self.rows()
        q = collections.deque([(self.start, 0, None)])
        queued = {self.start}
        pages = 0
        try:
            while q and not self.stopped:
                url, depth, ref = q.popleft()
                r = self._row(url, depth)
                if ref:
                    self._add_source(url, ref)
                if not is_internal(url, self.host) or looks_skip(url):
                    continue                        # 外部・画像などは記録だけ
                if not self.allowed(url):
                    r["ステータス"] = "robots.txtで禁止（開いていない）"
                    continue
                if looks_data(url):
                    if self.head:
                        code, h, _, _ = self._fetch(url, method="HEAD", referer=ref)
                        self._fill(r, code, h)
                        if code in (405, 501):
                            r["ステータス"] = "未確認（HEADに対応していない）"
                        elif code in STOP_CODES:
                            self.stopped = f"{url} で {code}"
                    else:
                        r["ステータス"] = "未確認（--no-head）"
                    continue
                if (urllib.parse.urlsplit(url).hostname or "").lower() != self.host:
                    continue                        # api.〜 などのページは開かない（記録だけ）
                if pages >= self.max_pages:
                    continue
                pages += 1
                apis = []
                t0 = time.monotonic()
                if self.render:
                    code, h, text, final, apis = self._render(url, ref)
                else:
                    code, h, body, final = self._fetch(url, referer=ref)
                    text = body.decode(_charset(h, body), "replace") if body else ""
                title, links = extract_links(text, final) if text else ("", [])
                self._fill(r, code, h, title)
                if code in STOP_CODES:
                    self.stopped = f"{url} で {code}"
                    break
                if final and final != url:
                    fr = self._row(final, depth)
                    self._fill(fr, code, h, title)
                    self._add_source(final, url)
                for au, acode, ah in apis:
                    ar = self._row(au, depth + 1, kind="API" if not looks_data(au) else "リンク")
                    if not ar["HTTPコード"]:
                        self._fill(ar, acode, ah)
                    self._add_source(au, url)
                for u in links:
                    self._add_source(u, url)
                    if u in queued:
                        continue
                    if len(self.rec) + len(q) >= self.max_found:
                        break
                    queued.add(u)
                    q.append((u, depth + 1, url))
                self.log(f"  [{pages}/{self.max_pages}] {code or '--'} {url[:90]}"
                         f"（{time.monotonic() - t0:.1f}秒・記録 {len(self.rec)} 件）")
        except KeyboardInterrupt:
            self.interrupted = True
            self.stopped = "Ctrl+C で止めた（ここまでを保存します）"
        finally:
            self.close()
        if self.stopped and not self.interrupted:
            self.log(f"  {self.host}: アクセス制限のため止めました（{self.stopped}）")
        return self.rows()

    def rows(self):
        out = []
        for u, r in self.rec.items():
            src = self.sources.get(u, [])
            r = dict(r)
            r["被リンク数"] = len(src)
            r["検出元"] = " / ".join(["(起点)"] if u == self.start else src[:SOURCES_KEEP])
            out.append(r)
        return out


def _charset(headers, body):
    m = re.search(r"charset=([\w-]+)", headers.get("content-type", ""), re.I)
    if m:
        return m.group(1)
    m = re.search(rb"""<meta[^>]+charset=["']?([\w-]+)""", body[:4096], re.I)
    return m.group(1).decode() if m else "utf-8"


def write_csv(rows, path):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        w.writerows(rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description="サイトを巡回してページ・配布ファイル・APIの一覧をCSVに出す")
    ap.add_argument("starts", nargs="+", help="起点のURL（サイトごとに1つ）")
    ap.add_argument("--render", action="store_true", help="ブラウザで描画してから読む（API も記録）")
    ap.add_argument("--max-pages", type=int, default=300)
    ap.add_argument("--max-found", type=int, default=3000)
    ap.add_argument("--no-head", action="store_true", help="配布ファイルの存在確認をしない")
    ap.add_argument("--interval", type=float, default=SLEEP_FLOOR, help="同じホストへの間隔（秒・1.5未満にはならない）")
    ap.add_argument("--out", default=os.path.join(ROOT, "output", "crawl"))
    a = ap.parse_args(argv)
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    for start in a.starts:
        c = Crawler(start, max_pages=a.max_pages, max_found=a.max_found, head=not a.no_head,
                    render=a.render, interval=a.interval)
        say(f"{c.host} を巡回します（ページ上限 {a.max_pages}・間隔 {c.interval} 秒"
            f"{'・ブラウザ描画' if a.render else ''}）。1ページごとに進み具合を出します。"
            "Ctrl+C で止めてもそこまでは保存します")
        rows = c.run()
        path = os.path.join(a.out, f"crawl_{c.host}_{stamp}.csv")
        write_csv(rows, path)
        n = collections.Counter(r["種別"] for r in rows)
        data = sum(1 for r in rows if looks_data(r["URL"]))
        say(f"  → {path}")
        say(f"     {len(rows)} 件（配布ファイル {data}・API {n.get('API', 0)}）"
            f"{'・途中で止めた: ' + c.stopped if c.stopped else ''}")
        if c.interrupted:
            say("Ctrl+C が押されたので、残りのサイトは巡回しません")
            break
    return 0


if __name__ == "__main__":
    sys.exit(main())

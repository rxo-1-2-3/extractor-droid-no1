"""JPX 規則改正 新旧対照表 自動取得モジュール。

対象: https://www.jpx.co.jp/rules-participants/rules/revise/
  ・規則改正の新旧対照表（概要 PDF + 新旧対照表 PDF）を取得
  ・4つの組織タブ: 東京証券取引所, 大阪取引所, 東京商品取引所,
    日本取引所自主規制法人
  ・年次アーカイブ 2011–現在

PDF ファイル名パターン:
  gaiyo.pdf / shinkyu.pdf （概要 / 新旧対照表）
  sinkyu.pdf（表記揺れ）
  gaiyo_TSE.pdf 等の接尾辞付きバリエーション
"""

from __future__ import annotations

import os
import re
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin

import pandas as pd

from .utils import safe_sheet_name

# ── 遅延 import ─────────────────────────────────────────────────────────
_bulk = None


def _b():
    global _bulk
    if _bulk is None:
        from . import bulk as _m
        _bulk = _m
    return _bulk


# ── 定数 ─────────────────────────────────────────────────────────────────
BASE = "https://www.jpx.co.jp"
TOP_URL = f"{BASE}/rules-participants/rules/revise/"

# サブページ（タブ別）
TAB_PAGES: list[dict[str, str]] = [
    {"key": "東証", "url": f"{TOP_URL}index.html",
     "desc": "東京証券取引所"},
    # 2026-12 時点のタブ（o-revise/ c-revise/ r-revise/ は 404 になった）。
    # 東証ページのタブのリンクで確かめた: 01=大阪 / 03=東京商品 / 02=自主規制法人
    {"key": "大証", "url": f"{TOP_URL}01.html",
     "desc": "大阪取引所"},
    {"key": "東商取", "url": f"{TOP_URL}03.html",
     "desc": "東京商品取引所"},
    {"key": "自主規制", "url": f"{TOP_URL}02.html",
     "desc": "日本取引所自主規制法人"},
]

# PDF リンクのパターン
_PDF_RE = re.compile(r"\.(pdf)$", re.I)

# ファイル分類（概要 or 新旧）
_GAIYO_RE = re.compile(r"gaiyo", re.I)
_SHINKYU_RE = re.compile(r"s[hi]*nkyu", re.I)


# ── HTML パーサー ────────────────────────────────────────────────────────
class _PdfLinkExtractor(HTMLParser):
    """HTML から PDF リンクとその前後テキストを収集する。"""

    def __init__(self):
        super().__init__()
        self.links: list[dict[str, str]] = []
        self._cur_href: str | None = None
        self._cur_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]):
        if tag != "a":
            return
        attr_d = dict(attrs)
        href = attr_d.get("href", "")
        if href and _PDF_RE.search(href):
            self._cur_href = href
            self._cur_text = []

    def handle_data(self, data: str):
        if self._cur_href is not None:
            self._cur_text.append(data)

    def handle_endtag(self, tag: str):
        if tag == "a" and self._cur_href is not None:
            text = "".join(self._cur_text).strip()
            self.links.append({"href": self._cur_href, "text": text})
            self._cur_href = None
            self._cur_text = []


def _classify_pdf(url: str) -> str:
    """PDF を「概要」「新旧対照表」「その他」に分類。"""
    fname = url.rsplit("/", 1)[-1].lower()
    if _GAIYO_RE.search(fname):
        return "概要"
    if _SHINKYU_RE.search(fname):
        return "新旧対照表"
    return "その他"


# ── メインフェッチ ───────────────────────────────────────────────────────
def discover_tabs(html) -> dict[str, str]:
    """東証の規則改正ページのタブのリンク → {組織名: URL}。
    タブのURLは何度か変わっている（o-revise/ → 01.html）ので、毎回ページから拾う。"""
    from bs4 import BeautifulSoup
    text = html.decode("utf-8", "replace") if isinstance(html, bytes) else (html or "")
    out = {}
    names = {t["desc"] for t in TAB_PAGES}
    for a in BeautifulSoup(text, "html.parser").find_all("a", href=True):
        label = a.get_text(" ", strip=True)
        href = a["href"]
        if label in names and "/rules-participants/rules/revise/" in href \
                and "/english/" not in href and label not in out:
            out[label] = urljoin(TOP_URL, href)
    return out


def fetch_jpx_rules(job: Any) -> dict[str, pd.DataFrame]:
    """JPX 規則改正 新旧対照表ページから PDF リンクを収集・DL する。

    opts:
      jpxrules_tabs     : 取得対象タブ（カンマ区切り、例: "東証,大証"）
      jpxrules_max_pdf  : タブあたりの PDF DL 上限（デフォルト 20）
      jpxrules_dl       : PDF を実際にダウンロードするか（デフォルト True）
    """
    b = _b()
    job.log("info", "JPX 規則改正 新旧対照表のデータを取得します")

    opts = getattr(job, "opts", {}) or {}
    max_pdf = int(opts.get("jpxrules_max_pdf", 20))
    do_dl = str(opts.get("jpxrules_dl", "true")).lower() not in ("0", "false", "no")

    # タブ絞り込み
    tab_filter = opts.get("jpxrules_tabs")
    targets = TAB_PAGES
    if tab_filter:
        keys = {k.strip() for k in tab_filter.split(",")}
        targets = [t for t in TAB_PAGES if t["key"] in keys]
        if not targets:
            job.log("warn", f"指定タブが見つかりません: {tab_filter}")
            targets = TAB_PAGES

    payload: dict[str, pd.DataFrame] = {}
    total_links = 0
    total_saved = 0
    pages: dict[str, Any] = {}
    found = {}
    if not job.stop_flag.is_set():         # 東証のページのタブから、ほかのタブの今のURLを拾う
        try:
            pages[TAB_PAGES[0]["url"]] = b._get(TAB_PAGES[0]["url"])
            found = discover_tabs(pages[TAB_PAGES[0]["url"]])
        except Exception:
            pass

    for tab in targets:
        if job.stop_flag.is_set():
            break

        key = tab["key"]
        url = found.get(tab["desc"]) or tab["url"]
        job.log("info", f"── {key}（{tab['desc']}）──")

        try:
            raw_html = pages.get(url) or b._get(url)
        except Exception as e:
            job.log("warn", f"  ページ取得失敗: {e}（{url}）")
            from . import manifest
            manifest.failed(f"JPX規則改正_{key}", reason=str(e), url=url, source="jpx_rules")
            continue

        html = raw_html.decode("utf-8", errors="replace") if isinstance(raw_html, bytes) else raw_html

        parser = _PdfLinkExtractor()
        parser.feed(html)

        if not parser.links:
            job.log("info", f"  PDFリンクなし")
            continue

        job.log("info", f"  {len(parser.links)} 件の PDF リンクを検出")

        # PDF 情報を収集
        rows = []
        for i, link in enumerate(parser.links):
            href = link["href"]
            # 相対パスを絶対 URL に
            if href.startswith("http"):
                full_url = href
            elif href.startswith("/"):
                full_url = BASE + href
            else:
                full_url = urljoin(url, href)

            fname = full_url.rsplit("/", 1)[-1].split("?")[0]
            category = _classify_pdf(full_url)

            rows.append({
                "タブ": key,
                "種別": category,
                "リンクテキスト": link["text"],
                "ファイル名": fname,
                "URL": full_url,
            })
            total_links += 1

        # DataFrame として追加
        df = pd.DataFrame(rows)
        sheet = safe_sheet_name(f"JPX規則_{key}")
        payload[sheet] = df
        job.rows = getattr(job, "rows", 0) + len(df)

        # PDF ダウンロード
        if do_dl:
            dl_count = 0
            for row in rows[:max_pdf]:
                if job.stop_flag.is_set():
                    break
                pdf_url = row["URL"]
                fname = row["ファイル名"]
                try:
                    data = b._get(pdf_url)
                    if data:
                        b._save_raw("jpx_rules", f"{key}_{fname}", ".pdf",
                                     data, 0, source_url=pdf_url)
                        dl_count += 1
                        total_saved += 1
                except Exception as e:
                    job.log("warn", f"  PDF DL 失敗 ({fname}): {e}")
            if dl_count:
                job.log("info", f"  {dl_count} 件の PDF を保存")

    # サマリシート
    payload["JPX規則_概要"] = pd.DataFrame([{
        "取得タブ数": len(targets),
        "総PDFリンク数": total_links,
        "保存ファイル数": total_saved,
    }])

    if not total_links:
        job.log("warn", "PDFリンクが見つかりませんでした")
    else:
        job.log("success",
                f"JPX規則改正 完了: {total_links} リンク検出 / {total_saved} 件保存")

    return payload

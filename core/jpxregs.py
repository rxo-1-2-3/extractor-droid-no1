"""lexis-asone JPX 定款等諸規則 自動取得モジュール。

対象: https://resource.lexis-asone.jp/jpx/index.html
  ・JPX グループの定款・諸規則・内規の HTML 規則文書カタログ
  ・93 件の tosho_regu_* URL（東証/東商取 規則）
  ・29 件の dsho_dreg_* URL（大阪取引所 規則）
  ・URL パターン: resource.lexis-asone.jp/jpx/rule/tosho_regu_NNNN.html

保存方式:
  ・規則一覧を DataFrame として返す
  ・各 HTML 規則文書を raw 保存（オプション）
"""

from __future__ import annotations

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
BASE = "https://resource.lexis-asone.jp/jpx/"
INDEX_URL = BASE + "index.html"

# 規則ページのパターン
_RULE_RE = re.compile(r"(tosho_regu_|dsho_dreg_)\d+\.html$", re.I)

# リンク分類
_TOSHO_RE = re.compile(r"tosho_regu_", re.I)
_DSHO_RE = re.compile(r"dsho_dreg_", re.I)


# ── HTML パーサー ────────────────────────────────────────────────────────
class _RuleLinkExtractor(HTMLParser):
    """HTML から規則文書へのリンクとテキストを収集する。"""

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
        if href and _RULE_RE.search(href):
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


class _SubpageLinkExtractor(HTMLParser):
    """index.html からサブページ（HTML リンク）を収集する。
    index.html は iframe や tabs で複数ページに分かれる場合がある。"""

    def __init__(self):
        super().__init__()
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]):
        if tag not in ("a", "frame", "iframe"):
            return
        attr_d = dict(attrs)
        href = attr_d.get("href") or attr_d.get("src", "")
        if href and href.endswith(".html") and not href.startswith("http"):
            self.links.append(href)


def _classify_rule(href: str) -> str:
    """規則の所属組織を分類。"""
    if _TOSHO_RE.search(href):
        return "東証/東商取"
    if _DSHO_RE.search(href):
        return "大阪取引所"
    return "その他"


# ── メインフェッチ ───────────────────────────────────────────────────────
def fetch_jpx_regs(job: Any) -> dict[str, pd.DataFrame]:
    """lexis-asone JPX 定款等諸規則の一覧を取得する。

    opts:
      jpxregs_dl_html   : 規則 HTML を個別にダウンロードするか（デフォルト False）
      jpxregs_max_files : DL 上限（デフォルト 30）
    """
    b = _b()
    job.log("info", "lexis-asone JPX 定款等諸規則の一覧を取得します")

    opts = getattr(job, "opts", {}) or {}
    dl_html = str(opts.get("jpxregs_dl_html", "")).lower() in ("1", "true", "yes")
    max_files = int(opts.get("jpxregs_max_files", 30))

    # ── インデックスページ取得 ──
    job.log("info", f"インデックスページを取得: {INDEX_URL}")
    try:
        raw_index = b._get(INDEX_URL)
    except Exception as e:
        job.log("warn", f"インデックスページ取得失敗: {e}")
        return {"JPX諸規則_結果": pd.DataFrame([{
            "結果": f"取得失敗: {e}",
        }])}

    index_html = (raw_index.decode("utf-8", errors="replace")
                  if isinstance(raw_index, bytes) else raw_index)

    # まず index.html 自体から規則リンクを探す
    rule_parser = _RuleLinkExtractor()
    rule_parser.feed(index_html)

    # サブページがあれば辿る（iframe / frame / 通常リンク）
    sub_parser = _SubpageLinkExtractor()
    sub_parser.feed(index_html)

    visited = {INDEX_URL}
    sub_pages = []
    for href in sub_parser.links:
        full = urljoin(INDEX_URL, href)
        if full not in visited:
            visited.add(full)
            sub_pages.append(full)

    for sub_url in sub_pages:
        if job.stop_flag.is_set():
            break
        try:
            raw_sub = b._get(sub_url)
            sub_html = (raw_sub.decode("utf-8", errors="replace")
                        if isinstance(raw_sub, bytes) else raw_sub)
            p = _RuleLinkExtractor()
            p.feed(sub_html)
            rule_parser.links.extend(p.links)
        except Exception:
            pass  # サブページ失敗は非致命的

    # 重複除去（href ベース）
    seen: set[str] = set()
    unique_links = []
    for link in rule_parser.links:
        href = link["href"]
        if href not in seen:
            seen.add(href)
            unique_links.append(link)

    job.log("info", f"規則文書リンク: {len(unique_links)} 件（重複除去済み）")

    # ── DataFrame 構築 ──
    payload: dict[str, pd.DataFrame] = {}

    rows = []
    for link in unique_links:
        href = link["href"]
        full_url = urljoin(INDEX_URL, href) if not href.startswith("http") else href
        fname = href.rsplit("/", 1)[-1]
        category = _classify_rule(href)
        rows.append({
            "分類": category,
            "規則名": link["text"],
            "ファイル名": fname,
            "URL": full_url,
        })

    if rows:
        df = pd.DataFrame(rows)
        payload["JPX諸規則_一覧"] = df
        job.rows = getattr(job, "rows", 0) + len(df)

        # 分類別の集計
        summary_by_cat = df.groupby("分類").size().reset_index(name="件数")
        payload["JPX諸規則_分類別"] = summary_by_cat

        # raw 保存（CSVテキストとして）
        csv_bytes = df.to_csv(index=False).encode("utf-8")
        try:
            b._save_raw("jpx_regs", "catalog", ".csv", csv_bytes, len(df),
                         source_url=INDEX_URL)
        except Exception:
            pass

    # ── 個別 HTML ダウンロード（オプション） ──
    if dl_html and rows:
        saved_count = 0
        for row in rows[:max_files]:
            if job.stop_flag.is_set():
                break
            html_url = row["URL"]
            fname = row["ファイル名"]
            try:
                data = b._get(html_url)
                if data:
                    b._save_raw("jpx_regs", fname, ".html", data, 0,
                                source_url=html_url)
                    saved_count += 1
            except Exception as e:
                job.log("warn", f"  HTML DL 失敗 ({fname}): {e}")
        if saved_count:
            job.log("info", f"規則 HTML {saved_count} 件を保存")

    if not payload:
        payload["JPX諸規則_結果"] = pd.DataFrame([{
            "結果": "規則文書リンクが見つかりませんでした",
        }])
    else:
        job.log("success",
                f"JPX諸規則 完了: {len(unique_links)} 件の規則文書を収集")

    return payload

"""JSCC（日本証券クリアリング機構）統計データ自動取得モジュール。

対象ページ（いずれも https://www.jpx.co.jp 配下）:
  1. 定量的な情報開示   /jscc/kaisya/fmi_pdf2.html   (xlsx/pdf/zip)
  2. 金利スワップ月次    /jscc/toukei_irs.html         (xlsx)
  3. CDS 月次           /jscc/toukei_cds.html          (pdf)
  4. 取引所取引統計      /jscc/torihikijyo.html         (pdf)
  5. 国債店頭取引統計    /jscc/tentou.html              (pdf)

各ページの HTML をスクレイピングし、ダウンロードリンクを収集して
xlsx / pdf / zip を ``data/raw/jscc/`` 配下に保存する。
Excel は読み込んで DataFrame シートとして返す。
"""

from __future__ import annotations

import hashlib
import os
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pandas as pd

from .settings import DATA_DIR
from .utils import safe_sheet_name

# bulk.py 内部ユーティリティの遅延 import（循環回避）
_bulk = None


def _b():
    global _bulk
    if _bulk is None:
        from . import bulk as _m
        _bulk = _m
    return _bulk


# ── 定数 ─────────────────────────────────────────────────────────────────
BASE = "https://www.jpx.co.jp"

# スクレイピング対象ページ
PAGES: list[dict[str, str]] = [
    {
        "key": "定量開示",
        "url": f"{BASE}/jscc/kaisya/fmi_pdf2.html",
        "desc": "定量的な情報開示（CPMI-IOSCO）",
    },
    {
        "key": "IRS月次",
        "url": f"{BASE}/jscc/toukei_irs.html",
        "desc": "金利スワップ取引 月次統計",
    },
    {
        "key": "CDS月次",
        "url": f"{BASE}/jscc/toukei_cds.html",
        "desc": "CDS 月次統計",
    },
    {
        "key": "取引所取引",
        "url": f"{BASE}/jscc/torihikijyo.html",
        "desc": "取引所取引 清算・決済統計",
    },
    {
        "key": "国債店頭",
        "url": f"{BASE}/jscc/tentou.html",
        "desc": "国債店頭取引 清算・決済統計",
    },
]

# ダウンロード対象の拡張子
_DL_EXTS = re.compile(r"\.(xlsx|pdf|zip|csv)$", re.I)

# ファイル名から日付を抽出するパターン
_DATE_RE = re.compile(r"(\d{4,6})")


# ── HTML パーサー ────────────────────────────────────────────────────────
class _LinkExtractor(HTMLParser):
    """HTML から href が指定拡張子のリンクを収集する。"""

    def __init__(self, extensions: re.Pattern = _DL_EXTS):
        super().__init__()
        self._ext = extensions
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]):
        if tag != "a":
            return
        for k, v in attrs:
            if k == "href" and v and self._ext.search(v):
                self.links.append(v)


def _extract_links(html: str) -> list[str]:
    """HTML テキストから xlsx/pdf/zip/csv のダウンロードリンクを抽出。"""
    p = _LinkExtractor()
    p.feed(html)
    # 相対パスを絶対 URL に変換
    out: list[str] = []
    for href in p.links:
        if href.startswith("http"):
            out.append(href)
        elif href.startswith("/"):
            out.append(BASE + href)
        else:
            out.append(href)
    return out


def _sort_links_newest(links: list[str]) -> list[str]:
    """リンクをファイル名中の数字で降順ソート（新しいものが先頭）。"""

    def _key(url: str) -> str:
        name = url.rsplit("/", 1)[-1]
        m = _DATE_RE.findall(name)
        return m[-1] if m else name

    return sorted(links, key=_key, reverse=True)


# ── ファイル保存 ─────────────────────────────────────────────────────────
def _save_dir() -> Path:
    """保存先ディレクトリを返す（data/raw/jscc/）。"""
    d = Path(DATA_DIR) / "raw" / "jscc"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


def _save_file(data: bytes, url: str, job: Any) -> Path | None:
    """ファイルを保存。SHA256 で重複スキップ。"""
    name = url.rsplit("/", 1)[-1].split("?")[0]
    dest = _save_dir() / name
    h = _sha256(data)
    if dest.exists():
        existing_h = _sha256(dest.read_bytes())
        if existing_h == h:
            job.log("info", f"  スキップ（同一）: {name}")
            return None
    dest.write_bytes(data)
    job.log("info", f"  保存: {name} ({len(data):,} bytes)")
    return dest


# ── Excel 読み込み ───────────────────────────────────────────────────────
def _read_xlsx(path: Path, job: Any) -> pd.DataFrame | None:
    """xlsx を DataFrame として読み込む。"""
    try:
        # 1枚目が表紙（Cover）のExcelは文書（定量開示など）で、表ではない。
        # 表紙を表として出すと「見出しが無い・全部空の列」だけの表になる（2026-12-15 の台帳）。
        # 原本はそのまま保存してあるので、表にはしない
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True)
        first = wb.sheetnames[0] if wb.sheetnames else ""
        wb.close()
        if first.strip().lower() in ("cover", "表紙"):
            job.log("info", f"  {path.name}: 文書（1枚目が表紙）なので表にはしません。原本は保存済み")
            return None
        df = pd.read_excel(path, engine="openpyxl")
        if df.empty:
            return None
        return df
    except Exception as e:
        job.log("warn", f"  Excel 読み込み失敗 ({path.name}): {e}")
        return None


def parse_sectioned_stats(path) -> pd.DataFrame | None:
    """JSCC の統計Excel（IRS日次・月次など）を1枚の表にする。

    1枚目のシートは「＜合計＞」などの区分ごとに、上の行に期間（合計・0-2Y …）、
    下の行に項目（債務負担件数・債務負担金額）、その下に日付ごとの行が並ぶ。
    先頭の行を見出しにすると「日次統計データ（金利スワップ）/ Unnamed: 1 …」になっていた
    （2026-12-15 の台帳）。左の列が「年/月/日」「年/月」の行を見出しの下の段として探す。
    返す表：区分 / 日付 / <期間>_<項目> …。読めなければ None（元の表だけ残る）。
    """
    try:
        raw = pd.read_excel(path, header=None, sheet_name=0, engine="openpyxl")
    except Exception:
        return None
    first = raw.iloc[:, 0].astype(str).str.strip()
    heads = [i for i, v in enumerate(first) if v in ("年/月/日", "年/月", "年月日", "年月")]
    if not heads:
        return None
    frames = []
    for h in heads:
        if h == 0:
            continue
        top, sub = raw.iloc[h - 1], raw.iloc[h]
        names, group = [], ""
        for j in range(1, raw.shape[1]):
            g = str(top.iloc[j]).strip()
            if g and g.lower() != "nan":
                group = g
            item = str(sub.iloc[j]).strip()
            if not item or item.lower() == "nan":
                names.append(None)
                continue
            names.append(f"{group}_{item}" if group else item)
        label = ""
        for k in range(h - 1, max(-1, h - 4), -1):           # 区分（＜合計＞など）は見出しの少し上
            v = str(raw.iloc[k, 0]).strip()
            if v and v.lower() != "nan":
                label = v.strip("＜＞<>")
                break
        rows = []
        for r in range(h + 1, len(raw)):
            d = raw.iloc[r, 0]
            if pd.isna(d) or not str(d).strip():
                break
            rec = {"区分": label, "日付": str(d)[:10] if hasattr(d, "year") else str(d).strip()}
            for j, n in enumerate(names, start=1):
                if n:
                    rec[n] = raw.iloc[r, j]
            rows.append(rec)
        if rows:
            frames.append(pd.DataFrame(rows))
    if not frames:
        return None
    from .twolevel import tidy_columns
    out = pd.concat(frames, ignore_index=True)
    out.columns = tidy_columns(out.columns)          # 列名の改行・全角半角をそろえる
    return out


# ── メインフェッチ ───────────────────────────────────────────────────────
def fetch_jscc(job: Any) -> dict[str, pd.DataFrame]:
    """JSCC 統計ページから xlsx/pdf/zip を一括ダウンロードし、
    Excel は DataFrame として返す。pdf/zip は raw 保存のみ。
    """
    b = _b()
    job.log("info", "JSCC（日本証券クリアリング機構）の統計データを取得します")

    opts = getattr(job, "opts", {}) or {}
    max_files = int(opts.get("jscc_max_files", 5))  # ページあたりDL上限

    # 対象ページの絞り込み（opts.jscc_pages で指定可能）
    page_filter = opts.get("jscc_pages")  # 例: "IRS月次,CDS月次"
    targets = PAGES
    if page_filter:
        keys = {k.strip() for k in page_filter.split(",")}
        targets = [p for p in PAGES if p["key"] in keys]
        if not targets:
            job.log("warn", f"指定ページが見つかりません: {page_filter}")
            targets = PAGES

    payload: dict[str, pd.DataFrame] = {}
    total_saved = 0
    total_excel = 0
    total_links = 0          # リンクが見つかったか（0ならページ構造が変わった疑い）

    for page in targets:
        if job.stop_flag.is_set():
            break
        key = page["key"]
        url = page["url"]
        job.log("info", f"── {key}（{page['desc']}）──")

        # ページ HTML を取得（_get は bytes を返す）
        try:
            raw_html = b._get(url)
        except Exception as e:
            job.log("warn", f"  ページ取得失敗: {e}")
            continue

        html = raw_html.decode("utf-8", errors="replace") if isinstance(raw_html, bytes) else raw_html

        # ダウンロードリンクを抽出・ソート
        links = _extract_links(html)
        if not links:
            job.log("info", f"  ダウンロードリンクなし")
            continue

        links = _sort_links_newest(links)
        total_links += len(links)
        job.log("info", f"  {len(links)} 件のリンクを検出（最新 {max_files} 件を取得）")

        # 最新 N 件をダウンロード
        downloaded = 0
        for dl_url in links[:max_files]:
            if job.stop_flag.is_set():
                break
            fname = dl_url.rsplit("/", 1)[-1].split("?")[0]
            ext = os.path.splitext(fname)[1].lower()
            try:
                data = b._get(dl_url)  # bytes を返す
            except Exception as e:
                job.log("warn", f"  DL失敗 ({fname}): {e}")
                continue

            if not data:
                continue

            path = _save_file(data, dl_url, job)
            if path is None:
                downloaded += 1  # スキップ（同一ファイル既存）
                continue

            downloaded += 1
            total_saved += 1

            # xlsx は DataFrame として読み込み
            if ext == ".xlsx":
                df = _read_xlsx(path, job)
                if df is not None:
                    sheet = safe_sheet_name(f"JSCC_{key}_{path.stem}")
                    payload[sheet] = df
                    total_excel += 1
                    job.rows = getattr(job, "rows", 0) + len(df)
                    # 区分ごとに2段見出しが並ぶ統計（IRS日次・月次）は、読める形にした版を足す。
                    # 元の表はそのまま（整形版の名前は他と同じ「<名前>_整形」）
                    tidy = parse_sectioned_stats(path)
                    if tidy is not None and not tidy.empty:
                        from .twolevel import tidy_name
                        payload[tidy_name(sheet, set(payload))] = tidy
                        job.log("info", f"  {sheet}: 区分ごとの見出しをほどいた版を足しました（{len(tidy)}行）")

            # raw 保存（bulk._save_raw 形式: source, sheet, ext, raw, rows）
            try:
                b._save_raw("jscc", key, ext, data, 0, source_url=dl_url)
            except Exception:
                pass  # 保存失敗は致命的でない

        job.log("info", f"  {key}: {downloaded} 件処理完了")

    # サマリ情報のシートを追加
    summary_rows = []
    for page in targets:
        summary_rows.append({
            "カテゴリ": page["key"],
            "説明": page["desc"],
            "URL": page["url"],
        })
    payload["JSCC_対象ページ一覧"] = pd.DataFrame(summary_rows)

    if total_saved == 0 and total_excel == 0:
        from . import manifest
        # 新しいファイルが1本も無い＝前回から更新が無かっただけのことが多い。
        # リンクが取れているなら「該当なし」、1本も見つからないなら「失敗」。
        found = total_links
        if found:
            job.log("info", f"新しいファイルはありません（リンクは{found}本あり。"
                            "前回から更新が無かったとみられます）")
            payload["JSCC_結果"] = pd.DataFrame(
                [{"結果": "該当なし（新しいファイルがありません）"}])
            manifest.none_today("JSCC", source="jscc",
                                reason="新しいファイルが無い（前回から更新なし）")
        else:
            job.log("warn", "ダウンロードしたファイルはありません")
            payload["JSCC_結果"] = pd.DataFrame(
                [{"結果": "ダウンロードなし（ページ構造変化の可能性）"}])
            manifest.failed("JSCC", source="jscc",
                            reason="リンクが1本も見つからない（ページ構造変化の可能性）")
    else:
        job.log("success",
                f"JSCC 完了: {total_saved} ファイル保存 / {total_excel} Excel読込")

    return payload

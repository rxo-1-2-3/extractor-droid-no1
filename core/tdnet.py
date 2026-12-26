"""TDnet（適時開示情報閲覧サービス）自動取得モジュール。

対象: https://www.release.tdnet.info/inbs/I_main_00.html
  ・ホストは release 付き。www.tdnet.info は存在しない（DNSが引けない）。
    日本証券業協会・金融経済教育推進機構の案内も release 付きを示している。
  ・適時開示の一覧ページ（iframe 内 HTML テーブル）をパースし、
    開示タイトル・コード・会社名・時刻・XBRL有無・取引所を収集。
  ・PDF / XBRL zip へのリンクも取得し、raw 保存する。

ページ構造:
  ・メインページ内 iframe が I_list_001_YYYYMMDD.html を読み込む
    （実機2026/12/08のHTMLで確認。src は同じディレクトリの相対パス）
  ・ページは 100 件ずつ、 I_list_002_... と連番
  ・トップページの「公開日」セレクタに、掲載されている31日分の日付が並ぶ
  ・テーブル行: kjTime, kjCode, kjName, kjTitle, kjXbrl, kjPlace, kjHistroy
  ・カウント: ``<div class="kaijiSum">1～100件&nbsp;/&nbsp;全219件</div>``
  ・日付: ``<div id="kaiji-date-1">2026年12月04日</div>``
"""

from __future__ import annotations

import os
import re
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin

import pandas as pd

from . import manifest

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
BASE = "https://www.release.tdnet.info/inbs/"
MAIN_URL = BASE + "I_main_00.html"

# トップページの「公開日」セレクタ。掲載されている日付が新しい順に31個並ぶ。
# <option value="I_list_001_20261208.html">2026/12/08(火)</option>
# 土日の分も入っている（開示が無くてもページ自体はある）。
_DAY_OPTION_RE = re.compile(r'value="I_list_001_(\d{8})\.html"')
LIST_URL = BASE + "I_list_{page:03d}_{date}.html"

# 開示件数を取得する正規表現  "全219件" など
_TOTAL_RE = re.compile(r"全\s*(\d[\d,]*)\s*件")

# 日付取得
_DATE_RE = re.compile(r"(\d{4})年(\d{1,2})月(\d{1,2})日")

# PDF / XBRL ダウンロード拡張子
_DL_EXTS = re.compile(r"\.(pdf|zip)$", re.I)

# TDnetのコードは5桁（4桁＋1桁）。実機では 28590・486A0・13054・587A4 などが出る。
# 他モードは4桁なので、突き合わせ用に4桁も持たせる。
_TD_CODE_RE = re.compile(r"^([0-9A-Za-z]{4})[0-9]$")


def _code4(raw: str) -> str:
    """TDnetの5桁コードを他モードと同じ4桁にする（28590→2859、486A0→486A）。"""
    s = str(raw or "").strip()
    m = _TD_CODE_RE.match(s)
    return m.group(1) if m else s


# ── HTML パーサー ────────────────────────────────────────────────────────
class _TdnetListParser(HTMLParser):
    """TDnet iframe 内の開示一覧テーブルをパースする。

    7列構成:
      kjTime  | kjCode | kjName | kjTitle | kjXbrl | kjPlace | kjHistroy
      時刻    | コード | 会社名 | 表題    | XBRL   | 取引所  | 更新履歴
    """

    # 実機2026/12/08のページでは <tr> に class が無く、行の色分けは
    # <td class="oddnew-L kjTime"> のように td 側に付いている。
    # そのため tr の class で行を見つけることはできない。
    # どの tr も行の候補として扱い、kj* 列を1つでも拾えたものだけ採用する。
    # 見出し行(header-L/M/R)やページャー(pagerTd)は kj* を持たないので入らない。
    _ROW_PREFIX = ("oddnew-", "evennew-")      # 旧版の tr class（残っていても動く）
    _COL_CLASSES = ("kjTime", "kjCode", "kjName", "kjTitle",
                    "kjXbrl", "kjPlace", "kjHistroy")
    # 表題の訂正・削除は tr の class で示される（赤=削除、緑=更新）
    _TR_FLAGS = {"hyodaiDel": "削除", "hyodaiUpd": "更新"}

    def __init__(self):
        super().__init__()
        self.rows: list[dict[str, str]] = []
        self.pdf_links: list[str] = []
        self.xbrl_links: list[str] = []
        self.total_count: int | None = None
        self.date_str: str = ""

        # 内部状態
        self._in_row = False
        self._cur_col: str | None = None
        self._cur_row: dict[str, str] = {}
        self._cur_text: list[str] = []
        self._in_kaiji_sum = False
        self._in_kaiji_date = False
        self._sum_text: list[str] = []
        self._date_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]):
        attr_d = dict(attrs)
        cls = attr_d.get("class", "") or ""

        # どの tr も行の候補にする。採用は </tr> で kj* 列の有無で決める
        if tag == "tr":
            self._in_row = True
            self._cur_row = {}
            for flag, label in self._TR_FLAGS.items():
                if flag in cls:
                    self._cur_row["変更区分"] = label
                    break

        # テーブルセル <td class="kjTitle">
        if tag == "td" and self._in_row:
            for col in self._COL_CLASSES:
                if col in cls:
                    self._cur_col = col
                    self._cur_text = []
                    break

        # <a href="...pdf"> or <a href="...zip">
        if tag == "a" and self._in_row:
            href = attr_d.get("href", "")
            if href:
                if href.lower().endswith(".pdf"):
                    self.pdf_links.append(href)
                    # kjTitle 列のリンクは表題PDF
                    if self._cur_col == "kjTitle":
                        self._cur_row["pdf_url"] = href
                elif href.lower().endswith(".zip"):
                    self.xbrl_links.append(href)
                    if self._cur_col == "kjXbrl":
                        self._cur_row["xbrl_url"] = href

        # kaijiSum
        if tag == "div" and "kaijiSum" in cls:
            self._in_kaiji_sum = True
            self._sum_text = []

        # kaiji-date-1
        if tag == "div" and attr_d.get("id", "") == "kaiji-date-1":
            self._in_kaiji_date = True
            self._date_text = []

    def handle_data(self, data: str):
        if self._cur_col is not None:
            self._cur_text.append(data)
        if self._in_kaiji_sum:
            self._sum_text.append(data)
        if self._in_kaiji_date:
            self._date_text.append(data)

    def handle_endtag(self, tag: str):
        if tag == "td" and self._cur_col is not None:
            text = "".join(self._cur_text).strip()
            self._cur_row[self._cur_col] = text
            self._cur_col = None
            self._cur_text = []

        if tag == "tr" and self._in_row:
            self._in_row = False
            # kj* 列を1つも拾えていない行は見出しやページャー。採らない
            if any(c in self._cur_row for c in self._COL_CLASSES):
                self.rows.append(self._cur_row)
            self._cur_row = {}

        if tag == "div" and self._in_kaiji_sum:
            self._in_kaiji_sum = False
            txt = "".join(self._sum_text)
            m = _TOTAL_RE.search(txt)
            if m:
                self.total_count = int(m.group(1).replace(",", ""))

        if tag == "div" and self._in_kaiji_date:
            self._in_kaiji_date = False
            txt = "".join(self._date_text)
            m = _DATE_RE.search(txt)
            if m:
                self.date_str = f"{m.group(1)}{int(m.group(2)):02d}{int(m.group(3)):02d}"


def _parse_list_page(html: str) -> _TdnetListParser:
    """iframe リストページの HTML をパースして結果を返す。"""
    p = _TdnetListParser()
    p.feed(html)
    return p


# ── メインフェッチ ───────────────────────────────────────────────────────
def _is_dns_error(err: Exception) -> bool:
    """名前解決の失敗か。Windowsは Errno 11001、Linuxは Errno -2/-5。"""
    s = str(err)
    return ("getaddrinfo" in s or "Name or service not known" in s
            or "11001" in s or "No address associated" in s)


def available_dates(html_text: str) -> list[str]:
    """トップページの「公開日」セレクタから掲載日を取り出す（新しい順・YYYYMMDD）。"""
    return list(dict.fromkeys(_DAY_OPTION_RE.findall(html_text or "")))


def _hint_available_dates(job: Any, b: Any, target_date: str) -> None:
    """一覧が取れなかったとき、掲載されている日付を調べて知らせる。

    掲載は31日分で、それを過ぎた日付のページは無い。日付の指定間違いと、
    通信そのものの失敗を分けるために、失敗したときだけトップページを見る
    （正常時は余計なリクエストを出さない）。
    """
    try:
        raw = b._get(MAIN_URL)
    except Exception as e:
        job.log("warn", f"TDnet：掲載日の確認もできませんでした（{e}）")
        return
    text = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw
    dates = available_dates(text)
    if not dates:
        job.log("warn", "TDnet：トップページに公開日の一覧が見つかりません。"
                        "ページの作りが変わった可能性があります")
        return
    if target_date in dates:
        job.log("warn", f"TDnet：{target_date} は掲載日の一覧に入っています。"
                        f"一時的な失敗の可能性があるので、時間をおいて試してください")
    else:
        job.log("error", f"TDnet：{target_date} は掲載期間を過ぎています。"
                         f"いま載っているのは {dates[-1]}〜{dates[0]} の{len(dates)}日分です")


def target_dates(opts: dict, today=None) -> list[str]:
    """取りに行く公開日（YYYYMMDD）の一覧。

    tdnet_span が "since_prev_business" なら、前営業日から今日までの各日（土日・祝日も含む）。
    翌朝の予想直前に取るとき、前営業日の大引け後〜夜と、休みの日に出た開示を拾うため。
    それ以外は tdnet_date（省略時は今日）の1日だけ（従来どおり）。
    """
    import datetime as _dt
    today = today or _dt.date.today()
    span = str(opts.get("tdnet_span") or "")
    if not span and not opts.get("tdnet_date"):
        # 土日・祝日に「今日」だけ見ると0件になる（2026-12-12 土曜の実行）。
        # 休みの日は前営業日から今日までを見る
        from .utils import is_business_day
        if not is_business_day(today):
            span = "since_prev_business"
    if span == "since_prev_business":
        from .utils import prev_business_day
        d = prev_business_day(today)
        out = []
        while d <= today:
            out.append(d.strftime("%Y%m%d"))
            d += _dt.timedelta(days=1)
        return out
    return [str(opts.get("tdnet_date") or "") or today.strftime("%Y%m%d")]


def fetch_tdnet(job: Any) -> dict[str, pd.DataFrame]:
    """TDnet 適時開示一覧をスクレイピングし、開示情報を DataFrame で返す。

    opts:
      tdnet_date   : 取得対象日 YYYYMMDD（省略時＝今日）
      tdnet_span   : "since_prev_business" なら前営業日〜今日の各日（target_dates）
      tdnet_max_pages : 最大ページ数（デフォルト 10）
      tdnet_dl_pdf : PDF をダウンロードするか（デフォルト False）
    """
    b = _b()
    job.log("info", "TDnet（適時開示情報閲覧サービス）のデータを取得します")

    opts = getattr(job, "opts", {}) or {}
    dates = target_dates(opts)
    if len(dates) > 1:
        job.log("info", f"対象日: {dates[0]}〜{dates[-1]}（{len(dates)}日）")

    payload: dict[str, pd.DataFrame] = {}
    summary: list[dict[str, Any]] = []
    for target_date in dates:
        if job.stop_flag.is_set():
            break
        summary.append(_fetch_day(job, b, opts, target_date, payload))

    if not any(k.startswith("TDnet_") for k in payload):
        payload["TDnet_結果"] = pd.DataFrame([{
            "対象日": "・".join(dates),
            "結果": "開示情報なし（休日等の可能性）",
        }])

    # サマリシート（1日1行）
    payload["TDnet_概要"] = pd.DataFrame(summary or [{
        "対象日": dates[0] if dates else "", "全件数": 0, "取得件数": 0,
        "PDFリンク数": 0, "XBRLリンク数": 0,
    }])

    return payload


def _record_first_page_error(target_date: str, err: Exception, url: str) -> None:
    """1ページ目が取れなかった理由を取得記録に残す。休業日のページが無い（404）のは「該当なし」。"""
    import datetime as _dt

    from .utils import is_business_day
    try:
        closed = not is_business_day(_dt.datetime.strptime(target_date, "%Y%m%d").date())
    except ValueError:
        closed = False
    sheet = f"TDnet_{target_date}"
    if closed and "404" in str(err):
        manifest.none_today(sheet, source="tdnet", url=url, reason="休業日でページがありません")
    else:
        manifest.failed(sheet, source="tdnet", url=url, reason=str(err))


def _fetch_day(job: Any, b: Any, opts: dict, target_date: str,
               payload: dict[str, pd.DataFrame]) -> dict[str, Any]:
    """1日分の一覧を取り、payload に TDnet_<公開日> のシートを足す。概要の1行を返す。"""
    job.log("info", f"対象日: {target_date}")

    max_pages = int(opts.get("tdnet_max_pages", 10))
    dl_pdf = str(opts.get("tdnet_dl_pdf", "")).lower() in ("1", "true", "yes")

    all_rows: list[dict[str, str]] = []
    all_pdf_links: list[str] = []
    all_xbrl_links: list[str] = []
    total_count: int | None = None
    kaiji_date = ""
    broken = False                        # 1ページ目から取れなかった（理由は記録済み）

    page_no = 1
    while page_no <= max_pages:
        if job.stop_flag.is_set():
            break

        url = LIST_URL.format(page=page_no, date=target_date)
        job.log("info", f"ページ {page_no} を取得: {url}")

        try:
            raw = b._get(url)
        except Exception as e:
            if page_no == 1:
                job.log("warn", f"最初のページ取得失敗: {e}")
                # 名前解決に失敗＝通信にも行けていない。接続先が変わった可能性が高いので
                # 「休日で開示なし」と取り違えないよう、切り分けを書いておく。
                if _is_dns_error(e):
                    job.log("error", f"TDnet：ホスト名を解決できませんでした。"
                                     f"接続先（{BASE}）が変わった可能性があります。"
                                     f"休日で開示が無いのとは別の原因です")
                else:
                    _hint_available_dates(job, b, target_date)
                _record_first_page_error(target_date, e, url)
                broken = True
                break
            if total_count and len(all_rows) < total_count and "404" not in str(e):
                job.log("warn", f"ページ {page_no} が取れませんでした: {e}")
                break                                  # 下で「一部だけ」と記録する
            # 2ページ目以降は「ページなし＝全件取得済み」と判断
            job.log("info", f"ページ {page_no} なし（全件取得済み）")
            break

        html = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw

        parsed = _parse_list_page(html)

        if page_no == 1:
            total_count = parsed.total_count
            kaiji_date = parsed.date_str or target_date
            if total_count is not None:
                job.log("info", f"全 {total_count} 件の開示があります")
            if not parsed.rows:
                job.log("info", "開示情報がありません（休日等の可能性）")
                break

        if not parsed.rows:
            job.log("info", f"ページ {page_no} にデータなし、取得終了")
            break

        all_rows.extend(parsed.rows)
        all_pdf_links.extend(parsed.pdf_links)
        all_xbrl_links.extend(parsed.xbrl_links)

        job.log("info", f"  {len(parsed.rows)} 件取得（累計 {len(all_rows)} 件）")

        # 全件取得済みチェック
        if total_count and len(all_rows) >= total_count:
            break

        page_no += 1

    if not broken and not job.stop_flag.is_set():
        sheet = f"TDnet_{kaiji_date or target_date}"
        if total_count and len(all_rows) < total_count:
            manifest.failed(sheet, source="tdnet", url=LIST_URL.format(page=1, date=target_date),
                            reason=f"全 {total_count} 件のうち {len(all_rows)} 件だけ取れました")
        elif not all_rows:
            manifest.none_today(sheet, source="tdnet", reason="開示が0件の日です")

    # ── DataFrame 構築 ──
    if all_rows:
        df = pd.DataFrame(all_rows)
        # カラム名を日本語に
        col_map = {
            "kjTime": "時刻",
            "kjCode": "コード",
            "kjName": "会社名",
            "kjTitle": "表題",
            "kjXbrl": "XBRL",
            "kjPlace": "取引所",
            "kjHistroy": "更新履歴",
            "pdf_url": "PDF_URL",
            "xbrl_url": "XBRL_URL",
        }
        df.rename(columns=col_map, inplace=True)
        if "コード" in df.columns:
            # 他モード（JPX株価情報・JAXなど）と突き合わせるための4桁を足す。
            # 元の5桁も残す（TDnetのPDF名などと対応を取るため）
            df.insert(1, "証券コード", df["コード"].map(_code4))
        sheet = safe_sheet_name(f"TDnet_{kaiji_date}")
        payload[sheet] = df
        job.rows = getattr(job, "rows", 0) + len(df)
        job.log("success", f"開示一覧: {len(df)} 件を取得")

        # raw 保存（CSVテキストとして）。ファイル名は tdnet_<公開日YYYYMMDD>.csv
        # （予想側 nakayoshikun はこの名前の日付と「時刻」列で開示日時を組み立てる）
        csv_bytes = df.to_csv(index=False).encode("utf-8")
        try:
            b._save_raw("tdnet", kaiji_date, ".csv", csv_bytes, len(df),
                         source_url=LIST_URL.format(page=1, date=target_date), job=job)
        except Exception:
            pass

    # ── PDF ダウンロード（オプション） ──
    if dl_pdf and all_pdf_links:
        saved_count = 0
        for href in all_pdf_links:
            if job.stop_flag.is_set():
                break
            pdf_url = urljoin(BASE, href)
            fname = href.rsplit("/", 1)[-1].split("?")[0]
            try:
                data = b._get(pdf_url)
                if data:
                    b._save_raw("tdnet", fname, ".pdf", data, 0,
                                source_url=pdf_url)
                    saved_count += 1
            except Exception as e:
                job.log("warn", f"  PDF DL 失敗 ({fname}): {e}")
        if saved_count:
            job.log("info", f"PDF {saved_count} 件を保存")

    return {
        "対象日": kaiji_date or target_date,
        "全件数": total_count or 0,
        "取得件数": len(all_rows),
        "PDFリンク数": len(all_pdf_links),
        "XBRLリンク数": len(all_xbrl_links),
    }

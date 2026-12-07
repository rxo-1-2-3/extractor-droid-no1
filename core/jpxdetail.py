"""JPX 上場会社詳細（JJK010030Action.do）自動取得モジュール。

対象: https://www2.jpx.co.jp/tseHpFront/JJK010030Action.do
  ・東証上場会社情報サービスの銘柄コード別「詳細」ページから
    基本情報・適時開示一覧・法定開示一覧・開示ファイルURLを収集。

ページ遷移フロー:
  ・JJK010010Action.do (エントリ: 検索入口) → GET で hidden を取得
  ・JJK010020Action.do (銘柄コード検索) → POST で eqMgrCd にコード指定
  ・JJK010030Action.do (銘柄詳細)       → POST で詳細ページへ遷移

理念: 公式(www2.jpx.co.jp)のみ・標準UA(settings.UA)・ホスト別1.5秒ゲート(_throttle)
      429/403で停止・生HTMLを全ページ保存・ログイン/認証は一切なし。
"""

from __future__ import annotations

import re
import time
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
_ENTRY_URL = "https://www2.jpx.co.jp/tseHpFront/JJK010010Action.do"
_SEARCH_URL = "https://www2.jpx.co.jp/tseHpFront/JJK010020Action.do"
_DETAIL_URL = "https://www2.jpx.co.jp/tseHpFront/JJK010030Action.do"

# コード正規化: 5桁 → 4桁（末尾チェック桁を落とす）
_CODE_RE = re.compile(r"^([0-9A-Za-z]{4})[0-9]$")
# 検索結果から詳細へ飛ぶJS呼出し。銘柄一覧モード(bulk)と同じ形。
_GOTO_CODE_RE = re.compile(r"gotoBaseJh\(\s*'([0-9A-Za-z]{4,5})'")

# 空白正規化
_WS_RE = re.compile(r"[  \s]+")


def _clean(val: str | None) -> str:
    """HTML テキストの空白を正規化して strip。"""
    if not val:
        return ""
    return _WS_RE.sub(" ", str(val)).strip()


def _canon_code(raw: str) -> str:
    """JPXの検索に渡せる4桁コードに正規化する。

      1301.T → 1301   utils.normalize_ticker がYahoo用に付ける接尾辞を落とす。
                      これを残すとJPXの検索に一致せず、全銘柄が
                      「検索結果なし」になる。
      13010  → 1301   JJKのチェック桁付き5桁を4桁にそろえる。
      1301   → 1301   そのまま。
    """
    raw = str(raw).strip().upper()
    if "." in raw:                      # 1301.T / 1301.JP などの市場接尾辞
        raw = raw.split(".", 1)[0].strip()
    m = _CODE_RE.match(raw)
    return m.group(1) if m else raw


# ── HTML パーサー群 ──────────────────────────────────────────────────────

class _DetailPageParser(HTMLParser):
    """JJK010030Action.do（銘柄詳細）の HTML から情報を抽出する。

    抽出対象:
      1. 会社名（h1 or h3.fontsizeM 内テキスト）
      2. 基本情報テーブル（#body_basicInformation 内 th→td ペア）
      3. 適時開示行（tr id="1101_*"）
      4. 法定開示行（tr id="hotei_*"）
      5. 開示ファイルリンク（a href に /disc/ を含む）
    """

    def __init__(self, expected_code: str):
        super().__init__()
        self.code4 = _canon_code(expected_code)
        self.company_name = ""

        # 基本情報: th のテキスト群 → td のテキスト群をペアリング
        self.basic_pairs: list[tuple[str, str]] = []

        # 適時開示行 (tr id="1101_*")
        self.disclosures: list[dict[str, str]] = []

        # 法定開示行 (tr id="hotei_*")
        self.statutory: list[dict[str, str]] = []

        # 開示ファイルリンク (a href に /disc/ を含む)
        self.disc_files: list[dict[str, str]] = []
        self._seen_urls: set[str] = set()

        # 内部状態
        self._in_basic = False          # #body_basicInformation 内
        self._in_h1 = False             # h1 タグ内
        self._in_h3_fontsizeM = False   # h3.fontsizeM 内
        self._in_disc_tr = False        # tr[id^="1101_"] 内
        self._in_hotei_tr = False       # tr[id^="hotei_"] 内
        self._in_th = False             # th 内
        self._in_td = False             # td 内
        self._in_a = False              # a 内
        self._a_href = ""               # 現在の a[href]

        # 行内セルの蓄積
        self._cur_ths: list[str] = []
        self._cur_tds: list[str] = []
        self._cur_text = ""

        # 開示行用
        self._disc_row_tds: list[str] = []
        self._disc_row_links: list[tuple[str, str]] = []  # (href, text)
        self._hotei_row_tds: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        tag_l = tag.lower()

        # #body_basicInformation div
        if tag_l == "div" and a.get("id") == "body_basicInformation":
            self._in_basic = True

        # h1（会社名候補1）
        if tag_l == "h1":
            self._in_h1 = True
            self._cur_text = ""

        # h3.fontsizeM（会社名候補2）
        if tag_l == "h3" and "fontsizeM" in (a.get("class") or ""):
            self._in_h3_fontsizeM = True
            self._cur_text = ""

        # 適時開示行
        if tag_l == "tr":
            tr_id = a.get("id", "")
            if tr_id.startswith("1101_"):
                self._in_disc_tr = True
                self._disc_row_tds = []
                self._disc_row_links = []
            elif tr_id.startswith("hotei_"):
                self._in_hotei_tr = True
                self._hotei_row_tds = []

        # th / td
        if tag_l == "th":
            self._in_th = True
            self._cur_text = ""
        elif tag_l == "td":
            self._in_td = True
            self._cur_text = ""

        # a[href]
        if tag_l == "a" and a.get("href"):
            self._in_a = True
            self._a_href = a["href"]
            self._cur_text = ""

            # /disc/ リンクを収集
            full_url = urljoin(_DETAIL_URL, a["href"])
            if "/disc/" in a["href"] and full_url not in self._seen_urls:
                self._seen_urls.add(full_url)
                # テキストは handle_data/handle_endtag で収集

    def handle_endtag(self, tag):
        tag_l = tag.lower()

        if tag_l == "h1" and self._in_h1:
            self._in_h1 = False
            name = _clean(self._cur_text)
            if name and not self.company_name:
                self.company_name = name

        if tag_l == "h3" and self._in_h3_fontsizeM:
            self._in_h3_fontsizeM = False
            name = _clean(self._cur_text)
            if name and not self.company_name:
                self.company_name = name

        if tag_l == "th" and self._in_th:
            self._in_th = False
            self._cur_ths.append(_clean(self._cur_text))

        if tag_l == "td" and self._in_td:
            self._in_td = False
            text = _clean(self._cur_text)
            self._cur_tds.append(text)
            if self._in_disc_tr:
                self._disc_row_tds.append(text)
            if self._in_hotei_tr:
                self._hotei_row_tds.append(text)

        if tag_l == "a" and self._in_a:
            self._in_a = False
            link_text = _clean(self._cur_text)
            full_url = urljoin(_DETAIL_URL, self._a_href)

            # /disc/ リンクとして記録
            if "/disc/" in self._a_href and full_url in self._seen_urls:
                ext_part = full_url.split("?")[0].rsplit(".", 1)
                ext = ext_part[-1].lower() if len(ext_part) > 1 else ""
                self.disc_files.append({
                    "証券コード": self.code4,
                    "リンクテキスト": link_text,
                    "URL": full_url,
                    "拡張子": ext,
                })

            # 開示行内リンク
            if self._in_disc_tr:
                self._disc_row_links.append((full_url, link_text))

            self._a_href = ""

        # tr 終了: 基本情報 th→td ペアリング / 開示行の確定
        if tag_l == "tr":
            if self._in_basic and self._cur_ths and self._cur_tds:
                for k, v in zip(self._cur_ths, self._cur_tds):
                    if k:
                        self.basic_pairs.append((k, v))
            self._cur_ths = []
            self._cur_tds = []

            if self._in_disc_tr:
                self._in_disc_tr = False
                self._finalize_disc_row()

            if self._in_hotei_tr:
                self._in_hotei_tr = False
                self._finalize_hotei_row()

        # div 終了は追跡しない（ネストが深いため body_basicInformation は
        # 一度入ったら最後まで維持する。次の大きなセクションで自然に切れる）

    def handle_data(self, data):
        if self._in_h1 or self._in_h3_fontsizeM or self._in_th or self._in_td or self._in_a:
            self._cur_text += data

    def _finalize_disc_row(self):
        """適時開示行を確定して disclosures に追加。"""
        tds = self._disc_row_tds
        if len(tds) < 2:
            return
        disc_date = tds[0]
        title = tds[1] if len(tds) > 1 else ""

        pdf_url = ""
        xbrl_url = ""
        for href, _text in self._disc_row_links:
            if href.lower().endswith(".pdf"):
                pdf_url = pdf_url or href
            elif "ixbrl" in href.lower() or "xbrl" in href.lower():
                xbrl_url = xbrl_url or href

        self.disclosures.append({
            "証券コード": self.code4,
            "開示日": disc_date,
            "表題": title,
            "PDF_URL": pdf_url,
            "XBRL_URL": xbrl_url,
        })

    def _finalize_hotei_row(self):
        """法定開示行を確定して statutory に追加。"""
        tds = self._hotei_row_tds
        if len(tds) < 2:
            return
        self.statutory.append({
            "証券コード": self.code4,
            "提出日": tds[0],
            "提出書類": tds[1],
        })

    def build_basic_info(self) -> dict[str, str]:
        """基本情報を辞書にまとめる。"""
        info: dict[str, str] = {
            "証券コード": self.code4,
            "銘柄名": self.company_name,
        }
        for k, v in self.basic_pairs:
            if k not in info:
                info[k] = v
        return info


class _SearchResultParser(HTMLParser):
    """JJK010020 検索結果から詳細遷移用の情報を取得する。

    gotoBaseJh('13010') のような JS呼出しからコードを抽出し、
    検索結果の有無を判定する。

    実際のJPXの検索結果では、この呼出しは <script> の中ではなく
    リンクの href="javascript:gotoBaseJh('13010')" や onclick 属性に入っている。
    script の中身だけを見ていると1件も拾えず、全銘柄が「検索結果なし」になるため、
    属性値も走査する（銘柄一覧モードは同じ正規表現をHTML全体に当てて4441件取れている）。
    """

    def __init__(self):
        super().__init__()
        self.found_codes: list[str] = []
        self._in_script = False
        self._script_text = ""

    def _collect(self, text):
        for code in _GOTO_CODE_RE.findall(str(text)):
            if code not in self.found_codes:
                self.found_codes.append(code)

    def handle_starttag(self, tag, attrs):
        for _name, value in attrs:          # href / onclick などの属性値
            if value:
                self._collect(value)
        if tag.lower() == "script":
            self._in_script = True
            self._script_text = ""

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag.lower() == "script" and self._in_script:
            self._in_script = False
            self._collect(self._script_text)

    def handle_data(self, data):
        if self._in_script:
            self._script_text += data


# ── メイン取得関数 ──────────────────────────────────────────────────────

def _jsessionid(opener, html: str) -> str:
    """セッションIDを取り出す。

    東証の画面は Cookie の JSESSIONID と、フォーム action の
    ;jsessionid=... を一致させないと検索フォームへ戻される。
    Cookie を優先し、無ければ HTML の action から拾う。
    """
    for handler in getattr(opener, "handlers", []):
        jar = getattr(handler, "cookiejar", None)
        if jar is None:
            continue
        for cookie in jar:
            if cookie.name.upper() == "JSESSIONID" and cookie.value:
                return cookie.value
    m = re.search(r";jsessionid=([0-9A-Za-z._-]+)", html, re.IGNORECASE)
    return m.group(1) if m else ""


def _with_session(url: str, sid: str) -> str:
    """URLのパス末尾に ;jsessionid=... を付ける（東証の画面はこれを見る）。"""
    if not sid:
        return url
    head, sep, query = url.partition("?")
    return f"{head};jsessionid={sid}{sep}{query}"


def _fetch_detail_for_ticker(opener, code4: str, sleep_sec: float) -> dict[str, Any] | None:
    """1銘柄の詳細ページを取得してパース結果を返す。

    遷移（実機で確認されている手順）:
      1. GET  JJK010010Action.do?Show=Show        … セッション確立
      2. POST JJK010010Action.do;jsessionid=…     … 4桁コードで検索
         body: ListShow=ListShow&eqMgrCd=<4桁>&mgrMiTxtBx=&dspSsuPd=10
      3. POST JJK010030Action.do;jsessionid=…     … 詳細へ遷移
         body: BaseJh=BaseJh&mgrCd=<5桁>&jjHisiFlg=1&lstDspPg=1&dspGs=10
               &souKnsu=1&sniMtGmnId=JJK010010&dspJnKbn=0&dspJnKmkNo=0

    検索は4桁（eqMgrCd=7203）、詳細は末尾に0を足した5桁（mgrCd=72030）を使う。
    セッションがずれると検索フォームに戻され、結果が0件に見えるので必ず引き継ぐ。
    """
    import urllib.parse

    b = _b()

    # Step 1: エントリページ(JJK010010)を GET → セッション確立
    entry_raw = b._jlist_open(opener, f"{_ENTRY_URL}?Show=Show")
    entry_html = entry_raw.decode("utf-8", errors="ignore")
    sid = _jsessionid(opener, entry_html)

    # Step 2: 同じ JJK010010 へ POST して検索
    search_body = urllib.parse.urlencode({
        "ListShow": "ListShow",
        "eqMgrCd": code4,
        "mgrMiTxtBx": "",
        "dspSsuPd": "10",
    }).encode("utf-8")
    search_raw = b._jlist_open(opener, _with_session(_ENTRY_URL, sid), data=search_body)
    search_html = search_raw.decode("utf-8", errors="ignore")

    # 検索結果にコードがあるか確認
    sp = _SearchResultParser()
    sp.feed(search_html)
    if not sp.found_codes:
        # 空振りの原因（廃止銘柄なのか、検索ページの仕様変更なのか）は
        # 返ってきたHTMLを見ないと分からない。捨てずに残す。
        b._save_raw("JPX詳細_検索空振り", safe_sheet_name(code4), ".html",
                    search_raw, 0, source_url=_ENTRY_URL)
        return None  # 該当銘柄なし

    # Step 3: 詳細ページ(JJK010030)へ POST
    target_code5 = sp.found_codes[0]          # 最初のヒット（5桁コード）
    detail_body = urllib.parse.urlencode({
        "BaseJh": "BaseJh",
        "mgrCd": target_code5,
        "jjHisiFlg": "1",
        "lstDspPg": "1",
        "dspGs": "10",
        "souKnsu": "1",
        "sniMtGmnId": "JJK010010",
        "dspJnKbn": "0",
        "dspJnKmkNo": "0",
    }).encode("utf-8")
    detail_raw = b._jlist_open(opener, _with_session(_DETAIL_URL, sid), data=detail_body)
    detail_html = detail_raw.decode("utf-8", errors="ignore")

    # 生 HTML 保存
    b._save_raw("JPX詳細", safe_sheet_name(code4), ".html", detail_raw, 0,
                source_url=_DETAIL_URL)

    # パース
    parser = _DetailPageParser(code4)
    parser.feed(detail_html)

    return {
        "basic_info": parser.build_basic_info(),
        "disclosures": parser.disclosures,
        "statutory": parser.statutory,
        "disc_files": parser.disc_files,
        "company_name": parser.company_name,
    }


def fetch_jpxdetail(job) -> dict[str, pd.DataFrame]:
    """JPX 上場会社詳細を銘柄コード別に取得する。

    理念: 公式のみ・標準UA・1.5秒以上の間隔・429/403停止・生HTML全保存・認証なし。
    opts: sleep_min（既定2.0秒）/ jpxdetail_max（既定0=全銘柄）。
    """
    import http.cookiejar
    import urllib.request

    b = _b()
    opts = getattr(job, "opts", {}) or {}
    tickers = getattr(job, "tickers", []) or []
    sleep_sec = max(float(opts.get("sleep_min", 2.0) or 2.0), 1.5)
    max_tickers = int(opts.get("jpxdetail_max", 0) or 0)

    if not tickers:
        job.log("error", "JPX詳細：対象の証券コードがありません")
        return {"エラー": pd.DataFrame([{"エラー": "対象の証券コードがありません"}])}

    if max_tickers > 0:
        tickers = tickers[:max_tickers]

    job.total = len(tickers)
    job.done = 0
    job.log("info", f"JPX詳細：{len(tickers)}銘柄を取得開始"
                     f"（{sleep_sec:.1f}秒間隔・公式/標準UA/認証なし）")

    all_basic: list[dict[str, str]] = []
    all_disc: list[dict[str, str]] = []
    all_stat: list[dict[str, str]] = []
    all_files: list[dict[str, str]] = []
    fail_count = 0
    miss_count = 0                      # 検索に当たらなかった件数
    fail_streak = int(opts.get("fail_streak", 10) or 10)

    for idx, raw_code in enumerate(tickers, start=1):
        if job.stop_flag.is_set():
            job.log("warn", "停止要求を受けました。ここまでを保存します")
            break

        code4 = _canon_code(str(raw_code).strip())
        job.current = f"{code4} ({idx}/{len(tickers)})"

        # 銘柄ごとに新しい CookieJar（セッション独立・安全）
        opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

        try:
            result = _fetch_detail_for_ticker(opener, code4, sleep_sec)
            if result is None:
                miss_count += 1
                job.log("warn", f"  {code4}：検索結果なし")
                fail_count = 0  # 検索結果なしはサーバーエラーではない
                # 1件も当たらないまま続くのは、廃止銘柄が並んでいるのではなく
                # コード書式か検索先の問題。延々と空振りする前に知らせる。
                if not all_basic and miss_count == 20:
                    job.log("error",
                            "JPX詳細：20銘柄続けて検索結果なし。コードの書式か"
                            "検索ページの仕様が変わった可能性があります"
                            f"（いま送っているコード例: {code4}）")
            else:
                all_basic.append(result["basic_info"])
                all_disc.extend(result["disclosures"])
                all_stat.extend(result["statutory"])
                all_files.extend(result["disc_files"])
                fail_count = 0
                if idx % 10 == 0 or idx == len(tickers):
                    job.log("info", f"  {idx}/{len(tickers)}銘柄"
                                    f"（累計: 基本{len(all_basic)} / "
                                    f"適時開示{len(all_disc)} / "
                                    f"法定{len(all_stat)} / "
                                    f"ファイル{len(all_files)}件）")

        except RuntimeError as e:
            # 429/403 等のアクセス制限 → 即停止
            job.log("error", f"JPX詳細：{code4} で停止（{e}）")
            break

        except Exception as e:
            fail_count += 1
            job.log("warn", f"  {code4}：取得失敗（{e}）")
            if fail_streak > 0 and fail_count >= fail_streak:
                job.log("error", f"JPX詳細：連続{fail_count}件失敗。取得を停止します")
                break

        job.done = idx
        job.rows = len(all_basic)

        if idx < len(tickers) and not job.stop_flag.is_set():
            time.sleep(sleep_sec)

    # 結果を DataFrame にまとめる
    sheets: dict[str, pd.DataFrame] = {}

    if all_basic:
        sheets[safe_sheet_name("JPX詳細_基本情報")] = pd.DataFrame(all_basic)
    if all_disc:
        sheets[safe_sheet_name("JPX詳細_適時開示")] = pd.DataFrame(all_disc)
    if all_stat:
        sheets[safe_sheet_name("JPX詳細_法定開示")] = pd.DataFrame(all_stat)
    if all_files:
        sheets[safe_sheet_name("JPX詳細_開示ファイル")] = pd.DataFrame(all_files)

    if not sheets:
        sheets["JPX詳細"] = pd.DataFrame([{"結果": "取得なし（銘柄なし or 全件失敗）"}])

    total_rows = len(all_basic) + len(all_disc) + len(all_stat) + len(all_files)
    job.log("success", f"JPX詳細：{len(all_basic)}銘柄 / 合計{total_rows}行を取得しました")
    return sheets

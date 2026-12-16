"""JPX 上場会社詳細（JJK010030Action.do）自動取得モジュール。

対象: https://www2.jpx.co.jp/tseHpFront/JJK010030Action.do
  ・東証上場会社情報サービスの銘柄コード別「詳細」ページから
    基本情報・適時開示一覧・法定開示一覧・開示ファイルURLを収集。

ページ遷移フロー:
  ・JJK010020Action.do (検索条件入力) → GET で hidden一式と匿名セッションを取得
  ・JJK010020Action.do (銘柄コード検索) → 同じ画面へ POST（ListShow＋eqMgrCd=4桁）
  ・JJK010030Action.do (銘柄詳細)       → POST で詳細ページへ遷移（mgrCd=5桁）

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

from . import cache, chunk, fields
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
# 実機の画面構成（保存したHTMLで確認済み）:
#   JJK010010Action.do … 検索条件入力「簡易検索」(form JJK010010Form)
#   JJK010020Action.do … 検索条件入力「詳細検索」(form JJK010020Form)
#   JJK010030Action.do … 検索結果一覧(form JJK010030Form)。ページ送りと
#                        「基本情報」ボタン(BaseJh)の宛先もここ。
#   応答として返る詳細ページ自体は form JJK010040Form を持つ。
_SEARCH_URL = "https://www2.jpx.co.jp/tseHpFront/JJK010010Action.do"
_DETAIL_URL = "https://www2.jpx.co.jp/tseHpFront/JJK010030Action.do"

# コード正規化: 5桁 → 4桁（末尾チェック桁を落とす）
_CODE_RE = re.compile(r"^([0-9A-Za-z]{4})[0-9]$")
# 検索結果から詳細へ飛ぶJS呼出し。実機は gotoBaseJh('13010', '1') の形で、
# 第1引数が5桁コード、第2引数が上場廃止フラグ。
_GOTO_CODE_RE = re.compile(r"gotoBaseJh\(\s*'([0-9A-Za-z]{4,5})'")
_GOTO_CALL_RE = re.compile(r"gotoBaseJh\(\s*'([0-9A-Za-z]{4,5})'\s*,\s*'([0-9])'")

# 開示行の tr id。接頭辞が分類を表す（例: 1101_0 / 1102_15）。
_DISC_ID_RE = re.compile(r"^(\d{4})_\d+$")
# XBRL の zip は href ではなく doDownload('/13010/0812….zip') の中にある。
_XBRL_ZIP_RE = re.compile(r"'(/[0-9A-Za-z]{4,5}/[^']+\.zip)'")
# 法定開示は displayPDF(…,'S100ZE0Y') の EDINET 書類管理番号で開く。
_EDINET_DOC_RE = re.compile(r"'(S[0-9A-Z]{7,})'")

# tr id の接頭辞 → (まとめるシート, 分類名)。実機のページに並ぶ分類。
_DISC_CATEGORIES = {
    "1101": ("適時開示", "決算情報"),
    "1102": ("適時開示", "決定事実 / 発生事実"),
    "1103": ("適時開示", "上場維持基準への適合に向けた計画"),
    "1104": ("適時開示", "その他"),
    "1105": ("縦覧書類", "株主総会招集通知 / 株主総会資料"),
    "1106": ("縦覧書類", "独立役員届出書"),
    "1107": ("縦覧書類", "定款"),
    "1108": ("縦覧書類", "その他"),
    "1109": ("縦覧書類", "ESGに関する報告書"),
    "1110": ("縦覧書類", "PR情報"),
}

# ガバナンス表の列（実機の見出しの順）
_CG_COLUMNS = ("組織形態", "親会社", "外国人株式所有比率", "筆頭株主",
               "筆頭株主比率", "取締役（独立社外）", "監査役（独立社外）", "縦覧日")


# ── 出力する表の列の並び（どの冊でも同じにする） ────────────────────────
# 基本情報は銘柄の種類（株式・ETF・REIT・外国株）でページの項目が違う。
# 行の辞書をそのまま表にすると、冊（分割01〜）ごとに列の数と並びが変わり、
# 同じ列の位置に別の項目が入る（2026-12-14 の分割01〜07で AF列から後ろがずれていた）。
# そこで列の並びを決めておき、どの冊にも全部の列を同じ並びで出す（無い項目は空）。
# ここに無い項目が来ても捨てない。決めた列の後ろに、出てきた順で足す。
BASIC_COLUMNS = (
    "証券コード", "銘柄名", "コード", "ISINコード", "市場区分", "業種", "決算期",
    "売買単位", "英文商号", "株主名簿管理人", "設立年月日", "本社所在地",
    "上場取引所", "月末投資単位", "決算発表（予定）", "第一四半期（予定）",
    "第二四半期（予定）", "第三四半期（予定）", "株主総会開催日（予定）",
    "代表者役職", "代表者氏名", "上場年月日", "注意情報",
    "上場株式数", "発行済株式数",
    "貸借銘柄", "信用銘柄", "財務会計基準機構への加入有無",
    "継続企業の前提の注記の有無", "支配株主等の有無", "その他お知らせ",
    # ETF・ETN
    "受益者総会開催日（予定）", "管理会社（発行会社）名称", "上場受益権口数",
    "発行済受益権口数", "発行者名称",
    # REIT・インフラファンド
    "決算期1", "決算期2", "投資主総会開催日（予定）", "権利落年月日",
    "執行役員氏名", "資産運用会社名称", "上場投資口数", "発行済投資口数",
    # 外国株
    "市場区分（国名）",
    # 足した列：上場株式数・発行済株式数が「何月末時点」の値か
    "株式数の時点",
)

# 「上場株式数 （10月末時点）」のように、ページの見出しに月が入っている項目。
# 月が変わると見出しも変わるので、そのままでは来月の表と列が合わない。
# 元の列は名前を変えずに表の後ろへ残し、値は「上場株式数」「発行済株式数」へ写して
# 時点を「株式数の時点」に書く（新規上場直後は見出しに月が無く、最初から「上場株式数」）。
_SHARE_MONTH_RE = re.compile(r"^(上場株式数|発行済株式数)\s*[（(]\s*(.+?)\s*時点\s*[）)]$")

_SHEET_COLUMNS = {
    "JPX詳細_基本情報": BASIC_COLUMNS,
    "JPX詳細_適時開示": ("証券コード", "分類", "開示日", "表題", "PDF_URL",
                        "XBRL_URL", "XBRL_ZIP_URL"),
    "JPX詳細_縦覧書類": ("証券コード", "分類", "縦覧日", "表題", "PDF_URL",
                        "XBRL_URL", "XBRL_ZIP_URL"),
    "JPX詳細_法定開示": ("証券コード", "提出日", "提出書類", "書類管理番号"),
    "JPX詳細_ガバナンス": ("証券コード", *_CG_COLUMNS, "報告書PDF_URL",
                          "報告書HTML_URL", "XBRL_ZIP_URL"),
    "JPX詳細_開示ファイル": ("証券コード", "リンクテキスト", "URL", "拡張子"),
}


def _blank(s: pd.Series) -> pd.Series:
    return s.isna() | (s.astype(str).str.strip() == "")


def _fill_share_counts(df: pd.DataFrame) -> pd.DataFrame:
    """月の入った見出しの株式数を「上場株式数」「発行済株式数」へ写し、時点を書く。"""
    found = [(c, m.group(1), m.group(2)) for c in df.columns
             if (m := _SHARE_MONTH_RE.match(str(c)))]
    if not found:
        return df
    df = df.copy()
    for col in ("上場株式数", "発行済株式数", "株式数の時点"):
        if col not in df.columns:
            df[col] = None
    for col, stable, when in found:
        take = ~_blank(df[col]) & _blank(df[stable])
        df.loc[take, stable] = df.loc[take, col]
        df.loc[take & _blank(df["株式数の時点"]), "株式数の時点"] = when
    return df


def to_frame(name: str, rows) -> pd.DataFrame:
    """行のリストを、決めた列の並びの表にする。

    決めた列は全部出す（無い項目は空）。決めていない列は捨てずに後ろへ足す。
    """
    df = pd.DataFrame(list(rows or []))
    fixed = _SHEET_COLUMNS.get(str(name))
    if fixed is None:
        return df
    if str(name) == "JPX詳細_基本情報":
        df = _fill_share_counts(df)
    for col in fixed:
        if col not in df.columns:
            df[col] = None
    extra = [c for c in df.columns if c not in fixed]
    return df[list(fixed) + extra]


def _disc_zip_url(path: str) -> str:
    """doDownload('/13010/0812….zip') の値から XBRL zip のURLを組む。

    ページ内の他のファイルは全て /disc/<5桁>/… に置かれているため
    先頭に /disc を足している。※この補完は実機で未確認。
    """
    if not path:
        return ""
    return urljoin(_DETAIL_URL, "/disc" + path)


def _disc_category(prefix: str) -> tuple[str, str]:
    """tr id の接頭辞から (シート, 分類名) を返す。

    知らない接頭辞が増えても捨てない。分類名に接頭辞をそのまま入れて
    「適時開示」側へ寄せる。1101だけ見て164行を落とした失敗の予防。
    """
    return _DISC_CATEGORIES.get(prefix, ("適時開示", f"分類{prefix}"))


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
    """上場会社詳細ページ（フォーム名 JJK010040Form）の HTML から情報を抽出する。

    抽出対象:
      1. 会社名（h3.fontsizeM 内テキスト）
         ※ h1 は「上場会社詳細（基本情報）」という画面名であって会社名ではない。
      2. 基本情報テーブル（#body_basicInformation 内）
         実機は th だけの行の次に td だけの行が来る形で、1行の中で th→td が
         対になっているわけではない。見出し行を覚えて次の値行と突き合わせる。
      3. 適時開示行（tr id="1101_*" ほか。分類ごとに接頭辞が違う）
      4. 縦覧書類・PR情報の行（tr id="1105_*" ほか）
      5. 法定開示行（tr id="hotei_*"）
      6. コーポレート・ガバナンス情報（#body_CorporateGovernance の表）
      7. 開示ファイルリンク（a href に /disc/ を含む）

    開示の表は分類ごとに別テーブルで、tr の id の接頭辞が分類を表す。
    1101 だけを見ていると、件数の半分以上（決定事実/発生事実の72行など）を
    黙って捨てることになる。

    1ページに基本情報・適時開示・縦覧書類・ガバナンスの4節が入っており、
    節は id="body_…" の div で区切られる。基本情報の節を抜けたことを
    見ていないと、他の節の表まで基本情報として取り込んでしまう。
    """

    def __init__(self, expected_code: str):
        super().__init__()
        self.code4 = _canon_code(expected_code)
        self.company_name = ""

        # 基本情報: th のテキスト群 → td のテキスト群をペアリング
        self.basic_pairs: list[tuple[str, str]] = []

        # 適時開示行 (tr id="1101_*" / "1102_*" ...)
        self.disclosures: list[dict[str, str]] = []

        # 縦覧書類・PR情報の行 (tr id="1105_*" ...)
        self.filings: list[dict[str, str]] = []

        # 法定開示行 (tr id="hotei_*")
        self.statutory: list[dict[str, str]] = []

        # コーポレート・ガバナンス情報 (#body_CorporateGovernance の表)
        self.governance: list[dict[str, str]] = []

        # 開示ファイルリンク (a href に /disc/ を含む)
        self.disc_files: list[dict[str, str]] = []
        self._seen_urls: set[str] = set()

        # 内部状態
        self._in_basic = False          # #body_basicInformation 内
        self._in_cg = False             # #body_CorporateGovernance 内
        self._disc_kind = ""            # 現在の開示行の種類（適時開示/縦覧書類）
        self._disc_label = ""           # 現在の開示行の分類名
        self._in_h1 = False             # h1 タグ内
        self._in_h3_fontsizeM = False   # h3.fontsizeM 内
        self._in_disc_tr = False        # 開示行の tr 内
        self._in_hotei_tr = False       # tr[id^="hotei_"] 内
        self._in_th = False             # th 内
        self._in_td = False             # td 内
        self._in_a = False              # a 内
        self._a_href = ""               # 現在の a[href]

        # 行内セルの蓄積
        self._cur_ths: list[str] = []
        self._cur_tds: list[str] = []
        self._cur_text = ""
        self._pending_ths: list[str] = []   # 直前の見出し行（td だけの次の行と対にする）

        # 開示行用
        self._disc_row_tds: list[str] = []
        self._disc_row_links: list[tuple[str, str]] = []  # (href, text)
        self._disc_row_zip = ""                           # doDownload の XBRL zip
        self._hotei_row_tds: list[str] = []
        self._hotei_row_doc = ""                          # displayPDF の書類管理番号
        self._cg_tds: list[str] = []                      # ガバナンス行のセル
        self._cg_links: list[str] = []                    # ガバナンス行のファイルURL
        self._cg_zip = ""                                 # ガバナンス行の XBRL zip

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        tag_l = tag.lower()

        # 節の切り替わり（基本情報・ガバナンスの節に入る／抜ける）
        if tag_l == "div" and (a.get("id") or "").startswith("body_"):
            self._in_basic = a["id"] == "body_basicInformation"
            self._in_cg = a["id"] == "body_CorporateGovernance"
            self._pending_ths = []

        # h1（会社名候補1）
        if tag_l == "h1":
            self._in_h1 = True
            self._cur_text = ""

        # h3.fontsizeM（会社名候補2）
        if tag_l == "h3" and "fontsizeM" in (a.get("class") or ""):
            self._in_h3_fontsizeM = True
            self._cur_text = ""

        # 開示行（分類ごとに tr id の接頭辞が違う）
        if tag_l == "tr":
            tr_id = a.get("id", "")
            m = _DISC_ID_RE.match(tr_id)
            if m:
                self._disc_kind, self._disc_label = _disc_category(m.group(1))
                self._in_disc_tr = True
                self._disc_row_tds = []
                self._disc_row_links = []
                self._disc_row_zip = ""
            elif tr_id.startswith("hotei_"):
                self._in_hotei_tr = True
                self._hotei_row_tds = []
                self._hotei_row_doc = ""

        # th / td
        if tag_l == "th":
            self._in_th = True
            self._cur_text = ""
        elif tag_l == "td":
            self._in_td = True
            self._cur_text = ""

        # onclick に埋まっている XBRL zip と EDINET 書類管理番号を拾う。
        # これらは href ではなく JS 呼び出しの中にある。
        if self._in_cg and not self._cg_zip:
            for _name, value in attrs:
                if value:
                    mz = _XBRL_ZIP_RE.search(value)
                    if mz:
                        self._cg_zip = mz.group(1)
                        break

        if self._in_disc_tr or self._in_hotei_tr:
            for _name, value in attrs:
                if not value:
                    continue
                if self._in_disc_tr and not self._disc_row_zip:
                    mz = _XBRL_ZIP_RE.search(value)
                    if mz:
                        self._disc_row_zip = mz.group(1)
                if self._in_hotei_tr and not self._hotei_row_doc:
                    md = _EDINET_DOC_RE.search(value)
                    if md:
                        self._hotei_row_doc = md.group(1)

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
            # h1 は「上場会社詳細（基本情報）」等の画面名。会社名ではないので使わない。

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
            if self._in_cg:
                self._cg_tds.append(text)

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
            if self._in_cg and "/disc/" in self._a_href:
                self._cg_links.append(full_url)

            self._a_href = ""

        # tr 終了: 基本情報 th→td ペアリング / 開示行の確定
        if tag_l == "tr":
            if self._in_basic:
                if self._cur_ths and self._cur_tds:
                    # 1行の中で見出しと値が並ぶ形
                    self._pair_basic(self._cur_ths, self._cur_tds)
                    self._pending_ths = []
                elif self._cur_ths:
                    # 見出しだけの行 → 次の値行と対にする（実機はこの形）
                    self._pending_ths = self._cur_ths
                elif self._cur_tds and self._pending_ths:
                    self._pair_basic(self._pending_ths, self._cur_tds)
                    self._pending_ths = []
            self._cur_ths = []
            self._cur_tds = []

            if self._in_disc_tr:
                self._in_disc_tr = False
                self._finalize_disc_row()

            if self._in_hotei_tr:
                self._in_hotei_tr = False
                self._finalize_hotei_row()

            if self._in_cg and len(self._cg_tds) >= len(_CG_COLUMNS):
                self._finalize_cg_row(self._cg_tds)
            self._cg_tds = []

        # div 終了は追跡しない（ネストが深いため body_basicInformation は
        # 一度入ったら最後まで維持する。次の大きなセクションで自然に切れる）

    def handle_data(self, data):
        if self._in_h1 or self._in_h3_fontsizeM or self._in_th or self._in_td or self._in_a:
            self._cur_text += data

    def _pair_basic(self, keys: list[str], vals: list[str]):
        """基本情報の見出しと値を突き合わせる。空の見出しは捨てる。"""
        for k, v in zip(keys, vals):
            if k:
                self.basic_pairs.append((k, v))

    def _finalize_disc_row(self):
        """開示行を確定する。分類によって適時開示／縦覧書類へ振り分ける。

        列の並びは分類によって違うが、どの分類も1列目が日付、2列目が表題。
        「掲載情報はありません。」の行は id が付かないので入ってこない。
        """
        tds = self._disc_row_tds
        if len(tds) < 2:
            return

        pdf_url = ""
        xbrl_url = ""
        for href, _text in self._disc_row_links:
            low = href.lower()
            if low.endswith(".pdf"):
                pdf_url = pdf_url or href
            elif "ixbrl" in low or "xbrl" in low:
                xbrl_url = xbrl_url or href

        row = {
            "証券コード": self.code4,
            "分類": self._disc_label,
            "開示日" if self._disc_kind == "適時開示" else "縦覧日": tds[0],
            "表題": tds[1],
            "PDF_URL": pdf_url,
            "XBRL_URL": xbrl_url,
            "XBRL_ZIP_URL": _disc_zip_url(self._disc_row_zip),
        }
        if self._disc_kind == "縦覧書類":
            self.filings.append(row)
        else:
            self.disclosures.append(row)

    def _finalize_hotei_row(self):
        """法定開示行を確定して statutory に追加。

        実機は直接リンクではなく displayPDF(…,'S100ZE0Y') で開くため、
        URLではなく EDINET の書類管理番号を残す。
        """
        tds = self._hotei_row_tds
        if len(tds) < 2:
            return
        self.statutory.append({
            "証券コード": self.code4,
            "提出日": tds[0],
            "提出書類": tds[1],
            "書類管理番号": self._hotei_row_doc,
        })

    def _finalize_cg_row(self, tds: list[str]):
        """コーポレート・ガバナンス情報の1行を確定する。"""
        row = {"証券コード": self.code4}
        row.update(dict(zip(_CG_COLUMNS, tds)))
        pdf = next((u for u in self._cg_links if u.lower().endswith(".pdf")), "")
        html = next((u for u in self._cg_links if u.lower().endswith((".html", ".htm"))), "")
        row["報告書PDF_URL"] = pdf
        row["報告書HTML_URL"] = html
        row["XBRL_ZIP_URL"] = _disc_zip_url(self._cg_zip)
        self.governance.append(row)
        self._cg_links = []
        self._cg_zip = ""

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

class SearchFormReturned(Exception):
    """検索が成立せず「検索条件入力」フォームが返ってきた。

    東証は検索が通らないと結果ページではなく検索フォームを返す。これを
    「該当銘柄なし」と同じ扱いにすると仕様変更に気づけないため、例外で分ける。
    """


def _is_search_form(html: str) -> bool:
    """返ってきたHTMLが「検索条件入力」フォームそのものかどうか。

    簡易検索(JJK010010Form)と詳細検索(JJK010020Form)の両方を見る。
    検索が通らないと東証はこの画面を返すため、結果0件と区別する目印にする。
    """
    return (("JJK010010Form" in html or "JJK010020Form" in html)
            and 'name="eqMgrCd"' in html)


def _search_payload(form_html: str, code4: str) -> dict[str, str]:
    """簡易検索フォームのHTMLから、コード検索のPOST本文を組む。

    実機のボタンは
      submitPage(document.forms['JJK010010Form'], ...ListShow)
    で、disabled で置かれた hidden のうち ListShow だけを有効化して
    JJK010010Action.do へ送る。*MapOut 類の hidden も実機は全部送るので
    フォームから丸ごと引き継ぐ。
    strict=True が無いと未チェックの「上場廃止会社はこちら」や市場区分まで
    送ってしまい、現役銘柄が1件も出なくなる。
    """
    payload = _b()._jlist_form_fields(form_html, strict=True)
    payload["ListShow"] = "ListShow"            # 検索の実行指示
    payload["eqMgrCd"] = code4                  # コードは4桁で入れる
    payload["dspSsuPd"] = "10"                  # 表示社数（10/50/100/200のみ）
    payload.setdefault("mgrMiTxtBx", "")
    payload.setdefault("sniMtGmnId", "")
    return payload


def _detail_payload(result_html: str, code5: str, hisi_flag: str = "1") -> dict[str, str]:
    """検索結果一覧のHTMLから、詳細ページへのPOST本文を組む。

    実機の「基本情報」ボタンは
      gotoBaseJh(code, jjhsFlg) → mgrCd と jjHisiFlg を書き込んで
      submitPage(JJK010030Form, JJK010030Form.BaseJh)
    なので、一覧のフォーム項目をそのまま引き継いで mgrCd / jjHisiFlg /
    BaseJh だけを載せ替える。件数やページ番号は一覧が持つ値を使う。
    """
    payload = _b()._jlist_form_fields(result_html, strict=True)
    payload["BaseJh"] = "BaseJh"                # 詳細へ遷移する指示
    payload["mgrCd"] = code5                    # 詳細は5桁
    payload["jjHisiFlg"] = hisi_flag
    for key, val in (("lstDspPg", "1"), ("dspGs", "10"), ("souKnsu", "1"),
                     ("sniMtGmnId", "JJK010010"), ("dspJnKbn", "0"),
                     ("dspJnKmkNo", "0")):
        payload.setdefault(key, val)
    return payload


def _pick_hit(html: str, found: list[str], code4: str) -> tuple[str, str]:
    """検索結果から目的の銘柄の5桁コードと上場廃止フラグを選ぶ。

    コード検索でも複数行返ることがあるため、4桁が前方一致する行を優先する。
    """
    flags = dict(_GOTO_CALL_RE.findall(html))
    want = code4.upper()
    for code5 in found:
        if code5.upper().startswith(want):
            return code5, flags.get(code5, "1")
    return found[0], flags.get(found[0], "1")


def _parse_detail(code4: str, detail_html: str):
    """詳細ページのHTMLからパース結果を作る。中身が無ければ None。"""
    parser = _DetailPageParser(code4)
    parser.feed(detail_html)
    if not parser.company_name and not parser.basic_pairs:
        return None
    return {
        "basic_info": parser.build_basic_info(),
        "disclosures": parser.disclosures,
        "filings": parser.filings,
        "statutory": parser.statutory,
        "governance": parser.governance,
        "disc_files": parser.disc_files,
        "company_name": parser.company_name,
    }


def _fetch_detail_for_ticker(opener, code4: str, sleep_sec: float,
                             opts=None, counter=None) -> dict[str, Any] | None:
    """1銘柄の詳細ページを取得してパース結果を返す。

    理念4：同じ日に取った詳細HTMLが output/raw に残っていれば、そこから読む。
    1銘柄につき3リクエスト（検索フォーム→検索→詳細）が丸ごと不要になる。

    遷移（実機の保存HTMLで確認した手順）:
      1. GET  JJK010010Action.do?Show=Show  … 簡易検索フォーム＋匿名セッション
      2. POST JJK010010Action.do            … 検索実行
         body: フォームのhidden一式 ＋ ListShow=ListShow ＋ eqMgrCd=<4桁>
         → 検索結果一覧(form JJK010030Form)が返る
      3. POST JJK010030Action.do            … 「基本情報」へ遷移
         body: 一覧のhidden一式 ＋ BaseJh=BaseJh ＋ mgrCd=<5桁> ＋ jjHisiFlg
         → 詳細ページ(form JJK010040Form)が返る

    検索は4桁（eqMgrCd=1301）、詳細は一覧の5桁（mgrCd=13010）を使う。
    セッションは Cookie(JSESSIONID) で引き継がれる。実機のフォームの action は
    素のURLなので、URLに ;jsessionid= を足す必要はない。
    """
    import urllib.parse

    b = _b()

    if opts is not None:
        cached = cache.load("JPX詳細", safe_sheet_name(code4), ".html", opts=opts)
        if cached:
            got = _parse_detail(code4, cached.decode("utf-8", errors="ignore"))
            if got is not None:
                if counter is not None:
                    counter.hit(float((opts or {}).get("sleep_min", 2.0) or 2.0) * 3)
                return got
    if counter is not None:
        counter.miss()

    # Step 1: 簡易検索フォームを GET
    form_raw = b._jlist_open(opener, f"{_SEARCH_URL}?Show=Show")
    form_html = form_raw.decode("utf-8", errors="ignore")

    # Step 2: 検索を実行
    search_body = urllib.parse.urlencode(_search_payload(form_html, code4)).encode("utf-8")
    search_raw = b._jlist_open(opener, _SEARCH_URL, data=search_body)
    search_html = search_raw.decode("utf-8", errors="ignore")

    # 検索結果にコードがあるか確認
    sp = _SearchResultParser()
    sp.feed(search_html)
    if not sp.found_codes:
        if _is_search_form(search_html):
            # 検索が成立していない（＝仕様変更か送信内容の不足）。
            # 上場廃止と取り違えないよう、別名で残して例外にする。
            b._save_raw("JPX詳細_検索フォーム戻り", safe_sheet_name(code4), ".html",
                        search_raw, 0, source_url=_SEARCH_URL)
            raise SearchFormReturned(
                "検索条件入力フォームが返ってきました"
                "（検索が成立していません。生HTML: JPX詳細_検索フォーム戻り）")
        # 本当に該当銘柄がない（上場廃止等）。捨てずに残す。
        b._save_raw("JPX詳細_検索空振り", safe_sheet_name(code4), ".html",
                    search_raw, 0, source_url=_SEARCH_URL)
        return None

    # Step 3: 「基本情報」へ遷移
    code5, hisi = _pick_hit(search_html, sp.found_codes, code4)
    detail_body = urllib.parse.urlencode(
        _detail_payload(search_html, code5, hisi)).encode("utf-8")
    detail_raw = b._jlist_open(opener, _DETAIL_URL, data=detail_body)
    detail_html = detail_raw.decode("utf-8", errors="ignore")

    # 詳細ページが返らず一覧や検索フォームに戻された場合は捨てずに残す
    got = _parse_detail(code4, detail_html)
    if got is None:
        b._save_raw("JPX詳細_詳細取得できず", safe_sheet_name(code4), ".html",
                    detail_raw, 0, source_url=_DETAIL_URL)
        raise SearchFormReturned(
            f"{code5} の詳細ページが返ってきませんでした"
            "（生HTML: JPX詳細_詳細取得できず）")

    # 生 HTML 保存
    b._save_raw("JPX詳細", safe_sheet_name(code4), ".html", detail_raw, 0,
                source_url=_DETAIL_URL)
    return got


def todays_targets(job=None, limit=400):
    """その日に見るべき銘柄コードを集める。通信はしない（保存済みを読むだけ）。

    一括取得から銘柄を指定せずに呼ばれたときの既定の対象。
    全銘柄を1件ずつ叩くと何時間もかかるので、動きがあったものだけに絞る。
      ・その日のTDnetに出た銘柄
      ・制限値幅_該当銘柄（値幅が広がった銘柄）
    どちらも無ければ空を返す（＝該当なし。失敗ではない）。
    """
    import re as _re
    out, seen = [], set()

    def add(v):
        c = _canon_code(str(v).strip())
        if c and c not in seen:
            seen.add(c)
            out.append(c)

    opts = getattr(job, "opts", {}) or {} if job else {}
    for source, sheet, ext, cols in (
            ("tdnet", None, ".csv", ("コード", "証券コード", "銘柄コード")),
            ("jpx", "制限値幅_該当銘柄", ".csv",
             ("銘柄コード(code)", "銘柄コード", "コード", "証券コード")),
    ):
        try:
            from . import cache
            if sheet is None:
                # tdnet は日付がシート名になる（tdnet_<YYYYMMDD>.csv）
                from datetime import date
                sheet = date.today().strftime("%Y%m%d")
            body = cache.load(source, sheet, ext, opts=opts)
            if not body:
                continue
            import io

            import pandas as _pd
            df = _pd.read_csv(io.BytesIO(body), dtype=str, keep_default_na=False)
            col = next((c for c in cols if c in df.columns), "")
            if not col:
                col = next((c for c in df.columns
                            if _re.search(r"コード|code", str(c), _re.I)), "")
            if col:
                for v in df[col]:
                    add(v)
        except Exception:
            continue
    return out[:limit]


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
        # 一括から呼ばれたときは銘柄が指定されない。全銘柄を1件ずつ叩くのは
        # 時間がかかりすぎるので、その日に動きがあった銘柄だけを対象にする。
        #   ・その日のTDnetに出た銘柄（適時開示が出た＝何かあった）
        #   ・制限値幅_該当銘柄（値幅が広がった＝ストップに絡む）
        tickers = todays_targets(job)
        if tickers:
            job.log("info", f"JPX詳細：銘柄の指定が無いので、"
                            f"その日のTDnetと制限値幅から {len(tickers)} 銘柄を対象にします")
    if not tickers:
        from . import manifest
        job.log("info", "JPX詳細：対象の銘柄がありません（該当なし）")
        manifest.none_today("JPX詳細", source="jpxdetail",
                            reason="その日のTDnetにも制限値幅にも銘柄が無い")
        return {"該当なし": pd.DataFrame(
            [{"結果": "その日に対象となる銘柄がありませんでした"}])}

    # 4桁に正規化してから重複を落とす（理念4：同じものを二度取らない）。
    # 銘柄マスターは 1301 と 1301.T のように同じ銘柄を別表記で持つことがあり、
    # そのまま回すと同じページを二度叩き、出力も二重になる。
    uniq, seen = [], set()
    for raw in tickers:
        code = _canon_code(str(raw).strip())
        if code and code not in seen:
            seen.add(code)
            uniq.append(code)
    if len(uniq) < len(tickers):
        job.log("info", f"JPX詳細：重複を除いて {len(tickers)}件 → {len(uniq)}銘柄にまとめました")
    tickers = uniq

    if max_tickers > 0:
        tickers = tickers[:max_tickers]

    def _frame(name, rows):
        # 分割の冊も最後の冊も同じ並び・同じ項目選択にする（冊ごとに列がずれない）
        return fields.apply_frames(opts, "jpxdetail", {name: to_frame(name, rows)})[name]

    sp = chunk.Splitter("jpxdetail", job, opts, tickers, label="JPX詳細", frame=_frame)
    all_n = len(tickers)
    tickers = sp.start(tickers)
    if not tickers:
        job.log("success", "JPX詳細：前回でぜんぶ取り終わっています（取る銘柄がありません）")
        sp.finish(complete=True)
        return {"JPX詳細": pd.DataFrame([{"結果": f"前回で{all_n}銘柄すべて取得済み"}])}
    hits = cache.Counter("JPX詳細")

    job.total = len(tickers)
    job.done = 0
    job.log("info", f"JPX詳細：{len(tickers)}銘柄を取得開始"
                     f"（{sleep_sec:.1f}秒間隔・公式/標準UA/認証なし）")

    all_basic: list[dict[str, str]] = []
    all_disc: list[dict[str, str]] = []
    all_filings: list[dict[str, str]] = []
    all_stat: list[dict[str, str]] = []
    all_gov: list[dict[str, str]] = []
    all_files: list[dict[str, str]] = []
    fail_count = 0
    miss_count = 0                      # 検索に当たらなかった件数
    fail_streak = int(opts.get("fail_streak", 10) or 10)
    failed: dict[str, Exception] = {}   # 取れなかった銘柄 → 最後のエラー（取り直しのあとで記録する）
    halted = False                      # アクセス制限・連続失敗で止めた（取り直さない）
    sp.add({safe_sheet_name("JPX詳細_基本情報"): all_basic,
            safe_sheet_name("JPX詳細_適時開示"): all_disc,
            safe_sheet_name("JPX詳細_縦覧書類"): all_filings,
            safe_sheet_name("JPX詳細_法定開示"): all_stat,
            safe_sheet_name("JPX詳細_ガバナンス"): all_gov,
            safe_sheet_name("JPX詳細_開示ファイル"): all_files})

    for idx, raw_code in enumerate(tickers, start=1):
        if job.stop_flag.is_set():
            job.log("warn", "停止要求を受けました。ここまでを保存します")
            break

        code4 = _canon_code(str(raw_code).strip())
        job.current = f"{code4} ({idx}/{len(tickers)})"

        # 銘柄ごとに新しい CookieJar（セッション独立・安全）
        opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

        ok = True                 # 失敗した銘柄は「済み」にしない（次回やり直す）
        try:
            result = _fetch_detail_for_ticker(opener, code4, sleep_sec,
                                              opts=opts, counter=hits)
            if result is None:
                miss_count += 1
                job.log("warn", f"  {code4}：該当銘柄なし（上場廃止等の可能性）")
                fail_count = 0  # 該当なしはサーバーエラーではない
                # 1件も当たらないまま続くのは、廃止銘柄が並んでいるのではなく
                # コード書式か検索先の問題。延々と空振りする前に知らせる。
                if not all_basic and miss_count == 20:
                    job.log("error",
                            "JPX詳細：20銘柄続けて該当なし。コードの書式か"
                            "検索ページの仕様が変わった可能性があります"
                            f"（いま送っているコード例: {code4}）")
            else:
                all_basic.append(result["basic_info"])
                all_disc.extend(result["disclosures"])
                all_filings.extend(result["filings"])
                all_stat.extend(result["statutory"])
                all_gov.extend(result["governance"])
                all_files.extend(result["disc_files"])
                fail_count = 0
                if idx % 10 == 0 or idx == len(tickers):
                    job.log("info", f"  {idx}/{len(tickers)}銘柄"
                                    f"（累計: 基本{len(all_basic)} / "
                                    f"適時開示{len(all_disc)} / "
                                    f"縦覧{len(all_filings)} / "
                                    f"法定{len(all_stat)} / "
                                    f"ガバナンス{len(all_gov)} / "
                                    f"ファイル{len(all_files)}件）")

        except RuntimeError as e:
            # 429/403 等のアクセス制限 → 即停止
            ok = False
            job.log("error", f"JPX詳細：{code4} で停止（{e}）")
            failed[code4] = e
            halted = True
            break

        except SearchFormReturned as e:
            # 検索自体が通っていない。全銘柄で同じことが起きるので早めに止める。
            ok = False
            fail_count += 1
            failed[code4] = e
            job.log("warn", f"  {code4}：{e}")
            if fail_count >= 3:
                job.log("error",
                        "JPX詳細：検索が成立していません（検索条件入力フォームが返ってきます）。"
                        f"保存した JPX詳細_検索フォーム戻り_{code4}.html を確認してください。"
                        "取得を停止します")
                halted = True
                break

        except Exception as e:
            ok = False
            fail_count += 1
            failed[code4] = e
            job.log("warn", f"  {code4}：取得失敗（{e}）")
            if fail_streak > 0 and fail_count >= fail_streak:
                job.log("error", f"JPX詳細：連続{fail_count}件失敗。取得を停止します")
                halted = True
                break

        job.done = idx
        # 出力する全シートの合計。基本情報だけを入れると、ジョブ一覧の「行数」が
        # 他モード（全シート合計）と意味が違ってしまい、取得量を読み違える。
        job.rows = (len(all_basic) + len(all_disc) + len(all_filings)
                    + len(all_stat) + len(all_gov) + len(all_files))

        if ok:
            sp.done(code4)             # 上限行数に達したら一旦ファイルに保存して続ける
        if idx < len(tickers) and not job.stop_flag.is_set():
            time.sleep(sleep_sec)

    # 一時的なエラー（502・503・接続切れ）で取れなかった銘柄を、最後に1回だけ取り直す。
    # アクセス制限（403・429）や連続失敗で止めたとき・停止ボタンのときは取り直さない。
    again = [c for c, e in failed.items() if chunk.is_transient(e)]
    if again and not halted and not job.stop_flag.is_set():
        wait = chunk.retry_wait_seconds(opts)
        job.log("info", f"JPX詳細：一時的なエラーで取れなかった {len(again)} 銘柄を、"
                        f"{wait}秒待ってからもう1回だけ取り直します")
        if chunk.wait_before_retry(job, wait):
            got_back = streak = 0
            for code4 in again:
                if job.stop_flag.is_set():
                    break
                job.current = f"{code4}（取り直し）"
                opener = urllib.request.build_opener(
                    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
                try:
                    result = _fetch_detail_for_ticker(opener, code4, sleep_sec,
                                                      opts=opts, counter=hits)
                except RuntimeError as e:
                    failed[code4] = e
                    job.log("error", f"JPX詳細：取り直し中に {code4} で停止（{e}）")
                    break
                except Exception as e:
                    failed[code4] = e
                    streak += 1
                    job.log("warn", f"  {code4}：取り直しても取れませんでした（{e}）")
                    if streak >= 5:
                        job.log("warn", "JPX詳細：取り直しも5件続けて失敗したので、ここでやめます")
                        break
                else:
                    streak = 0
                    got_back += 1
                    failed.pop(code4, None)
                    if result is not None:
                        all_basic.append(result["basic_info"])
                        all_disc.extend(result["disclosures"])
                        all_filings.extend(result["filings"])
                        all_stat.extend(result["statutory"])
                        all_gov.extend(result["governance"])
                        all_files.extend(result["disc_files"])
                    sp.done(code4)
                    job.rows = (len(all_basic) + len(all_disc) + len(all_filings)
                                + len(all_stat) + len(all_gov) + len(all_files))
                time.sleep(sleep_sec)
            job.log("success" if got_back == len(again) else "info",
                    f"JPX詳細：取り直し {len(again)} 銘柄のうち {got_back} 銘柄を取れました")

    # 最後まで取れなかった銘柄は「失敗」として残す（画面の失敗の数・取得記録・再実行ボタン）
    for code4, e in failed.items():
        chunk.record_failure(job, code4, e, source="JPX詳細")
    if failed:
        job.log("warn", f"JPX詳細：取れなかった銘柄 {len(failed)} 件"
                        f"（{'・'.join(list(failed)[:10])}{' ほか' if len(failed) > 10 else ''}）。"
                        "「失敗した銘柄だけ再実行」で取り直せます")

    sp.finish(complete=not (job.stop_flag.is_set() or job.done < len(tickers)))

    # 結果を DataFrame にまとめる
    sheets: dict[str, pd.DataFrame] = {}

    for name, rows in (("JPX詳細_基本情報", all_basic), ("JPX詳細_適時開示", all_disc),
                       ("JPX詳細_縦覧書類", all_filings), ("JPX詳細_法定開示", all_stat),
                       ("JPX詳細_ガバナンス", all_gov), ("JPX詳細_開示ファイル", all_files)):
        if rows:
            sheets[safe_sheet_name(name)] = to_frame(name, rows)

    sheets = fields.apply_frames(opts, "jpxdetail", sheets)
    fields.remember("jpxdetail", sheets)

    if hits.note():
        job.log("success", hits.note())
    if sp.note():
        job.log("info", sp.note())

    total_rows = (len(all_basic) + len(all_disc) + len(all_filings)
                  + len(all_stat) + len(all_gov) + len(all_files) + sp.flushed_rows)
    if not sheets:
        if sp.parts:
            job.rows = total_rows
            job.log("success", f"JPX詳細：合計{total_rows:,}行を{len(sp.parts)}本のファイルに保存しました")
            return {"JPX詳細": pd.DataFrame(
                [{"結果": f"{len(sp.parts)}本に分割して保存", "合計行数": total_rows}])}
        sheets["JPX詳細"] = pd.DataFrame([{"結果": "取得なし（銘柄なし or 全件失敗）"}])

    job.rows = total_rows
    done_note = f"（済み {sp.skipped}銘柄は前回ぶん）" if sp.skipped else ""
    job.log("success", f"JPX詳細：{len(all_basic)}銘柄 / 合計{total_rows:,}行を取得しました{done_note}")
    return sheets

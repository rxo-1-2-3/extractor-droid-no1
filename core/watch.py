# -*- coding: utf-8 -*-
"""JPXの更新を見張って、更新された項目だけを自動で取り直す（規格書2.7）。

監視元（既定）: https://www.jpx.co.jp/rss/site-updates.xml （JPXサイト更新情報のRSS。2026-11-17に取得・解析を確認）
  RSSのXMLは item（title/link/pubDate）を持つ。これを1リクエスト読むだけ。
  watch_url にHTML https://www.jpx.co.jp/site-updates/index.html を入れても
  同じ関数で読める（日付・分類・タイトル・リンク入りの静的HTML。item/entry でもHTML表でも解析可）。
  （トップページのお知らせ欄はJavaScriptで後から読み込むため静的HTMLには無い＝使えない）

理念1: 1回の見張りで1リクエストだけ。間隔の下限は WATCH_MIN_INTERVAL 分。429/403で停止。
理念3: 見つけた更新は watch テーブルに即記録し、同じ更新で二度実行しない。
理念5: 外部送信はしない。読むだけ。
"""

import hashlib
import re
import time
import urllib.error
import urllib.request
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import urljoin

from .settings import UA

WATCH_URL = "https://www.jpx.co.jp/rss/site-updates.xml"

# 自動抽出まで動かす見張り対象（抽出できる更新種別を含むJPX公式RSS。2026-11-18取得確認）
# JPXのRSS一覧（公式ページ）に載っているのは6本。
#   markets_news / jpx-news / equities-suspended / derivatives-suspended / alerts / site-updates
# このうち derivatives-suspended（先物・オプションの売買停止）は個別株のストップに
# 関係しないので見張らない。残り5本と、JSCCの2本を見る。
WATCH_FEEDS = [
    "https://www.jpx.co.jp/rss/site-updates.xml",     # サイト更新情報（各統計・一覧の更新）
    "https://www.jpx.co.jp/rss/markets_news.xml",     # マーケットニュース（新規上場・制限値幅拡大・上場廃止決定等）
    "https://www.jpx.co.jp/rss/equities-suspended.xml",  # 売買停止（株式関連）＝FEED_RULESでフィード単位に判定
    "https://www.jpx.co.jp/rss/alerts.xml",            # 注意喚起（不明確な情報等）＝同じくフィード単位
    "https://www.jpx.co.jp/jscc/feed/feed.xml",        # JSCC公式RSSフィード
    "https://www.jpx.co.jp/jscc/feed/urgent_info.xml", # JSCC緊急情報フィード
]

# JSCCのサイトは www.jpx.co.jp/jscc/ の下に移った。旧ドメイン www.jscc.co.jp は
# 名前が引けない（2026-12-12に確認）。保存済みの設定や画面から旧URLが来ても
# 新しい方を読むように、取得の入り口（fetch）で読み替える。
MOVED_FEEDS = {
    "https://www.jscc.co.jp/rss/feed.xml": "https://www.jpx.co.jp/jscc/feed/feed.xml",
    "https://www.jscc.co.jp/rss/urgent_info.xml": "https://www.jpx.co.jp/jscc/feed/urgent_info.xml",
}


def moved(url):
    """移転したフィードの旧URLを新URLに読み替える（知らないURLはそのまま）。"""
    u = (url or "").strip()
    return MOVED_FEEDS.get(u, u)
# JPX公式のRSSは6本。jpx-news は NEWS_FEEDS 側、
# derivatives-suspended（先物・オプションの売買停止）は個別株の取り直しが起きないので
# 既定では見張らず、おすすめ（RECOMMENDED_FEEDS）から足せるようにしている。
# ティッカー表示にも使う追加フィード（お知らせ）
NEWS_FEEDS = WATCH_FEEDS + [
    "https://www.jpx.co.jp/rss/jpx-news.xml",             # JPXからのお知らせ
]

# フィード単位のルール：項目タイトルにキーワードが無いフィード用（売買停止は項目が銘柄名のみ）。
# URLにこのキーを含むフィードの各項目は、内容ルールが当たらなければこのルールを当てる。
FEED_RULES = {
    "rss/alerts": {"mode": "jpx", "label": "注意喚起（不明確な情報等）",
                   "include": ("注意喚起情報",),
                   "note": "注意喚起フィードは項目が銘柄名のみ。フィード単位で判定し、"
                           "jpxの『注意喚起情報』を取り直します"},
    "equities-suspended": {"mode": "jpx", "label": "売買停止（株式・銘柄別）",
                           "include": ("売買停止情報",),
                           "note": "売買停止フィードは項目が銘柄名のみ。フィード単位で売買停止として"
                                   "記録し、jpxの『売買停止情報』を取り直します"},
    "derivatives-suspended": {"mode": None, "label": "売買停止（先物・オプション）",
                              "note": "先物・オプションの売買停止です。株式の取り直しは不要なので"
                                      "知らせるだけにしています（現物の停止は equities-suspended 側）"},
    "jpx.co.jp/jscc/feed/feed": {"mode": "jscc", "label": "JSCC公式RSS更新"},
    "jpx.co.jp/jscc/feed/urgent_info": {"mode": "jscc", "label": "JSCC緊急情報"},
    # 旧ドメインのURLで聞かれても同じルールを返す
    "jscc.co.jp/rss/feed": {"mode": "jscc", "label": "JSCC公式RSS更新"},
    "jscc.co.jp/rss/urgent_info": {"mode": "jscc", "label": "JSCC緊急情報"},
}

# ── おすすめのRSS ───────────────────────────────────────────────────────
# 既定で見ているのは取引所と清算機関（JPX・JSCC）だけ。
# 下は「株の値動きの理由になる側」を出している公的機関のRSSで、
# どれも各機関のRSS案内ページに載っている公式のもの。
# 既定には入れない（相手先を勝手に増やさない）。設定画面から1クリックで足せる。
#  page / place は core/preferences.py の FEED_PAGES / FEED_PLACES の値を使う
#  （画面名と出し方。ここが合っていないと保存時に弾かれる）
RECOMMENDED_FEEDS = [
    {"name": "ODX（大阪デジタルエクスチェンジ）お知らせ",
     "url": "https://www.odx.co.jp/rss-news-ja.xml",
     "why": "ODX PTSの制度変更・規程改定・月次レポートの掲載通知。"
            "個別銘柄の値動きは出ないので、取り直しの引き金にはしていません。"
            "PTS信用取引取扱規程や取扱い銘柄範囲が変わったときに気づくため",
     "page": "sources", "place": "bottom", "limit": 5, "osusume": ""},
    {"name": "JPX 売買停止（先物・オプション）",
     "url": "https://www.jpx.co.jp/rss/derivatives-suspended.xml",
     "why": "JPX公式6本のうち、既定で見ていない1本。先物の停止では個別株の取り直しが"
            "起きないため既定では外していますが、サーキットブレーカーなど地合いの"
            "急変を知りたいときに足してください",
     "page": "market", "place": "bottom", "limit": 5, "osusume": ""},
    {"name": "証券取引等監視委員会 報道発表",
     "url": "https://www.fsa.go.jp/sescReportList_rss2.xml",
     "why": "インサイダー・相場操縦の勧告と告発。個別銘柄が名前で出るので、"
            "ストップ安の理由になる情報がここに最初に出ます",
     "page": "all", "place": "ticker", "limit": 8, "osusume": "★"},
    {"name": "金融庁 新着情報",
     "url": "https://www.fsa.go.jp/fsaNewsListAll_rss2.xml",
     "why": "行政処分・制度変更・開示規制。上場企業への処分は株価に直結します",
     "page": "all", "place": "ticker", "limit": 8, "osusume": "★"},
    {"name": "日本銀行 更新情報",
     "url": "https://www.boj.or.jp/rss/whatsnew.xml",
     "why": "金融政策決定会合・国債買入れ・総裁会見。相場全体の地合いが変わる日が分かります",
     "page": "all", "place": "ticker", "limit": 8, "osusume": "★"},
    {"name": "日本銀行 統計",
     "url": "https://www.boj.or.jp/rss/statistics.xml",
     "why": "公表統計と統計の訂正。短観やマネタリーベースの公表日を取りこぼさなくなります",
     "page": "market", "place": "bottom", "limit": 10, "osusume": ""},
    # ここから下は探索（モード feedfind）で実際に見つけて読めたもの。
    # 2026-12-09 に40組織を調べ、7組織でRSSが読めた（日付は確認時の最新項目）。
    {"name": "日本証券業協会",
     "url": "https://www.jsda.or.jp/index.rss",
     "why": "自主規制規則の改正・統計の公表。株券等貸借取引状況（週間・銘柄別）の"
            "公表もここに出ます",
     "page": "all", "place": "ticker", "limit": 8, "osusume": "★"},
    {"name": "名古屋証券取引所",
     "url": "https://www.nse.or.jp/news/index.xml",
     "why": "名証の新規上場・売買停止・制度変更。名証単独上場銘柄はJPXのRSSに出ません",
     "page": "all", "place": "side", "limit": 8, "osusume": ""},
    {"name": "札幌証券取引所",
     "url": "https://www.sse.or.jp/rss.xml",
     "why": "札証の上場・売買停止・制度変更。アンビシャス銘柄はJPXのRSSに出ません",
     "page": "all", "place": "side", "limit": 8, "osusume": ""},
    {"name": "第二種金融商品取引業協会",
     "url": "https://www.t2fifa.or.jp/feed",
     "why": "第二種業者（ファンド・信託受益権）の自主規制。株価への影響は限定的",
     "page": "all", "place": "side", "limit": 5, "osusume": ""},
    {"name": "全国銀行協会 重要なお知らせ",
     "url": "https://www.zenginkyo.or.jp/topic/rss/",
     "why": "銀行業界の制度変更。銀行株に効く話が出ます",
     "page": "all", "place": "side", "limit": 5, "osusume": ""},
    {"name": "CFTC（米国商品先物取引委員会）",
     "url": "https://www.cftc.gov/rss.xml",
     "why": "米国の商品先物規制。日本株への影響は間接的です",
     "page": "market", "place": "bottom", "limit": 5, "osusume": ""},
    {"name": "FCA（英国金融行為監督機構）",
     "url": "https://www.fca.org.uk/news/rss.xml",
     "why": "英国の金融規制。日本株への影響は間接的です",
     "page": "market", "place": "bottom", "limit": 5, "osusume": ""},
    {"name": "証券取引等監視委員会 その他広報",
     "url": "https://www.fsa.go.jp/sescOtherList_rss2.xml",
     "why": "監視委の活動方針や注意喚起。報道発表より頻度は低めです",
     "page": "all", "place": "side", "limit": 10, "osusume": ""},
]


def recommended_feeds(current=()):
    """おすすめ一覧に「すでに足しているか」を付けて返す。

    すでに監視しているもの（WATCH_FEEDS / NEWS_FEEDS）も「追加済み」として扱う。
    """
    have = {str(u).strip().rstrip("/") for u in current if str(u or "").strip()}
    have |= {u.rstrip("/") for u in NEWS_FEEDS}
    out = []
    for f in RECOMMENDED_FEEDS:
        item = dict(f)
        item["added"] = f["url"].rstrip("/") in have
        out.append(item)
    return out
_FEED_GAP = 1.5          # 複数フィードを続けて取るときの間隔（秒・理念1）

WATCH_MIN_INTERVAL = 10          # 分。これより短い間隔にはしない（相手に負荷をかけない）
_HEADERS = {"User-Agent": UA, "Accept": "text/html,application/xml,*/*"}
# ホストごとに足すヘッダ。ODXはブラウザ用の Referer / Origin が無いと 403 を返す
# （core/bulk.py のODX取得と同じ事情）。Cookieは使わない。
# これが無いと、ODXのRSSを足した時点で見張り全体が「アクセス制限」で止まる。
_HOST_HEADERS = {
    "www.odx.co.jp": {"Referer": "https://www.odx.co.jp/",
                      "Origin": "https://www.odx.co.jp"},
}


def _headers_for(url):
    """そのURLに使うヘッダ。ホスト固有の指定があれば足す。"""
    from urllib.parse import urlparse
    extra = _HOST_HEADERS.get((urlparse(str(url or "")).hostname or "").lower())
    return {**_HEADERS, **extra} if extra else _HEADERS
_MAX_BYTES = 8 * 1024 * 1024


# 更新タイトル → 取り直すモード。上から順に見て、最初に当たったものを使う。
# mode が None の項目は「実行はせず知らせるだけ」（人の作業が必要なもの）。
RULES = [
    # 制限値幅ページは「本日拡大要件に該当した銘柄」の日次CSVと公式ルール表の両方を載せている。
    #  取得自体は jpx で自動化したが、ルール表そのものが変わっていた場合は人が
    #  core/pricerange.py を直す必要があるため、取得と同時に注意書きも出す。
    {"match": "制限値幅", "mode": "jpx", "label": "制限値幅（該当銘柄CSV・ルール表）",
     "include": ("制限値幅_該当銘柄", "制限値幅_該当ETF", "制限値幅_ルール表"),
     # 「呼値の制限値幅」はデリバティブの別ページ。内国株の制限値幅と混ざらないよう外す。
     "exclude": ("先物", "オプション", "呼値", "ＴＯＰＩＸ", "日経", "ゴールド", "白金", "ゴム"),
     "note": "ルール表そのものが変わった場合は core/pricerange.py の見直しが必要です。"
             "取り込んだ「制限値幅_ルール表」と突き合わせて確認してください"},
    {"match": "超大口約定", "mode": "jpx", "label": "ToSTNeT超大口約定（50億円以上）",
     "include": ("ToSTNeT超大口約定",)},
    # 先物・オプション（SQが株価を動かすので取り直す。作者の指定）
    {"match": "最終清算数値", "mode": "jpx", "label": "最終清算数値・最終決済価格（SQ値）",
     "include": ("最終清算数値",)},
    {"match": "取引最終日", "mode": "jpx", "label": "取引最終日・受渡決済期日（SQ日の一覧）",
     "include": ("取引最終日_指数先物OP", "取引最終日_国債先物OP金利",
                 "取引最終日_有価証券OP", "取引最終日_商品先物OP")},
    {"match": "オプション理論価格", "mode": "jpx", "label": "オプション理論価格等情報",
     "include": ("オプション理論価格",)},
    # 発行日決済取引は掲載が無い間は表が無く、取得対象に入れていない（jpxsources.py の注記参照）。
    {"match": "発行日決済取引", "mode": None, "label": "発行日決済取引の実施銘柄",
     "note": "掲載が始まった可能性があります。表が出ているなら core/jpxsources.py の "
             "JPX_HTML_TARGETS に when-issued/index.html を1行足してください"},
    {"match": "信用取引に関する規制等", "mode": "jpx", "label": "空売り規制・信用規制",
     "include": ("空売り規制_トリガー抵触", "空売り規制_翌日適用", "信用規制銘柄")},
    {"match": "信用取引に関する日々公表", "mode": "jpx", "label": "日々公表銘柄",
     "include": ("日々公表銘柄",)},
    {"match": "銘柄別信用取引残高", "mode": "jpx", "label": "個別銘柄の信用取引残高",
     "include": ("個別銘柄信用取引残高表", "銘柄別信用取引週末残高")},
    {"match": "信用取引残高等－品貸料", "mode": "jpx", "label": "品貸料",
     "include": ("品貸料",)},
    {"match": "信用取引現在高", "mode": "jpx", "label": "信用取引現在高",
     "include": ("信用取引現在高",)},
    # 制度信用・貸借銘柄一覧は日証金(taisyaku)を実行する（作者の指定。2026-11-01）。
    #  JPXの公式マスター(YYYYMMDD_list.xlsx)と3ページの表も jpxsources.py に登録済みだが、
    #  実務で使っているのは日証金の貸借取引対象銘柄一覧なので、ここは日証金を取り直す。
    {"match": "制度信用・貸借銘柄一覧", "mode": "taisyaku", "label": "貸借銘柄一覧（空売りできる銘柄）"},
    {"match": "貸借選定取消", "mode": "jpx", "label": "貸借選定取消（空売り不可になる銘柄）",
     "include": ("制度信用貸借_選定取消銘柄",)},
    {"match": "猶予期間", "mode": "jpx", "label": "貸借選定取消の猶予期間入り銘柄",
     "include": ("貸借猶予期間入り銘柄", "貸借猶予期間_ETF一覧")},
    {"match": "権利処理に関する情報", "mode": "jpx", "label": "権利落ち・価格調整",
     "include": ("権利落_価格調整", "価格調整銘柄", "分割比率調整銘柄")},
    {"match": "立会外分売", "mode": "jpx", "label": "立会外分売",
     "include": ("立会外分売",)},
    {"match": "自己株式立会外買付", "mode": "jpx", "label": "自己株式立会外買付",
     "include": ("自己株式立会外買付",)},
    {"match": "売買停止", "mode": "jpx", "label": "売買停止",
     "include": ("売買停止情報",)},
    {"match": "上場廃止銘柄一覧", "mode": "jlist", "label": "上場廃止（銘柄マスター更新）"},
    {"match": "新規上場", "mode": "jlist", "label": "新規上場（銘柄マスター更新）"},
    {"match": "市場区分の変更", "mode": "jlist", "label": "市場区分の変更（銘柄マスター更新）"},
    # 上の内国株ルールが exclude で外した制限値幅の話（先物・オプション等）を、
    #  実行はせず記録だけする。取りこぼしを無言で捨てないため（理念3）。
    {"match": "制限値幅", "mode": None, "label": "制限値幅（先物・オプション等。内国株ではない）",
     "note": "デリバティブの値幅の話なので内国株の取得は動かしていません。"
             "内容が内国株に関わるなら手で確認してください"},
    # JSCC清算・決済関連の更新
    {"match": "清算", "mode": "jscc", "label": "JSCC清算関連の更新"},
]


class _UpdatesParser(HTMLParser):
    """サイト更新情報のHTMLから 日付／分類／タイトル／リンク を取り出す。

    形： <li><a href="..."><span class="news-list-date">2026/10/30</span>
          <span class="news-list-category">マーケット情報</span>
          <span class="news-list-title">…を更新しました</span></a></li>
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows, self._cur, self._field = [], None, None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a" and a.get("href"):
            self._cur = {"url": a["href"], "date": "", "category": "", "title": ""}
        elif tag == "span" and self._cur is not None:
            cls = a.get("class") or ""
            for key, name in (("news-list-date", "date"), ("news-list-category", "category"),
                              ("news-list-title", "title")):
                if key in cls:
                    self._field = name
                    break

    def handle_data(self, data):
        if self._cur is not None and self._field:
            self._cur[self._field] = (self._cur[self._field] + " " + data.strip()).strip()

    def handle_endtag(self, tag):
        if tag == "span":
            self._field = None
        elif tag == "a" and self._cur is not None:
            if self._cur["title"] and self._cur["date"]:
                self.rows.append(self._cur)
            self._cur = None


def _iso(d):
    """'2026/10/30' や RSS の日付 → 'YYYY-MM-DD'。読めなければそのまま。"""
    s = (d or "").strip()
    m = re.search(r"(20\d{2})[/-](\d{1,2})[/-](\d{1,2})", s)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.search(r"(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*\s+(20\d{2})", s)
    if m:
        mon = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"].index(m.group(2)) + 1
        return f"{int(m.group(3)):04d}-{mon:02d}-{int(m.group(1)):02d}"
    # 月名が先に来る書き方（英国FCAの 'Monday, December 7, 2026 - 08:34' など）
    m = re.search(r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*\s+(\d{1,2}),?\s+(20\d{2})", s)
    if m:
        mon = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"].index(m.group(1)) + 1
        return f"{int(m.group(3)):04d}-{mon:02d}-{int(m.group(2)):02d}"
    # 和暦と「年月日」（令和8年11月27日 / 2026年11月27日）
    m = re.search(r"(20\d{2})年\s*(\d{1,2})月\s*(\d{1,2})日", s)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.search(r"(?:令和|令)\s*(\d{1,2})年\s*(\d{1,2})月\s*(\d{1,2})日", s)
    if m:
        return f"{2018 + int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return s


def _abs_url(u, base=None):
    """相対リンクを絶対URLにする。

    基準はそのフィード自身のURL。JPX決め打ちにすると、JSCCのフィードが
    相対リンクを返したときに jpx.co.jp の存在しないURLになる。
    """
    u = (u or "").strip()
    if not u:
        return ""
    if u.startswith("//"):
        return "https:" + u
    if u.startswith("/"):
        return urljoin(base or WATCH_URL, u)
    return u


def _parse_rss(text, base=None):
    """RSS/AtomのXMLから item/entry を取り出す（タグ名だけ見る簡易版）。"""
    rows = []
    for blk in re.findall(r"<(?:item|entry)\b.*?</(?:item|entry)>", text, re.S | re.I):
        def pick(*names):
            for n in names:
                m = re.search(rf"<{n}\b[^>]*>(.*?)</{n}>", blk, re.S | re.I)
                if m:
                    # CDATA を先に外す。<![CDATA[…]]> は中に > が無いので、
                    # タグを消す正規表現が中身ごと丸ごと食ってしまい、
                    # タイトルが空になって1件も読めなくなる（ODXのRSSで発覚）。
                    v = re.sub(r"<!\[CDATA\[(.*?)\]\]>", r"\1", m.group(1), flags=re.S)
                    return re.sub(r"<[^>]+>", "", v).strip()
            return ""
        link = pick("link")
        if not link:                                   # Atom は <link href="...">
            m = re.search(r"<link\b[^>]*href=[\"']([^\"']+)", blk, re.I)
            link = m.group(1) if m else ""
        title = pick("title")
        date = pick("pubDate", "updated", "published", "dc:date")
        if title:
            rows.append({"url": _abs_url(link, base), "date": _iso(date),
                         "category": pick("category"), "title": title})
    return rows


def parse_updates(raw, base=None):
    """監視元の中身（bytes）→ [{date, category, title, url}]。XMLでもHTMLでも読む。"""
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
    head = text[:400].lstrip().lower()
    if "<rss" in head or "<feed" in head or ("<?xml" in head and "<html" not in head):
        rows = _parse_rss(text, base)
        if rows:
            return rows
    p = _UpdatesParser()
    try:
        p.feed(text)
    except Exception:
        pass
    out, seen = [], set()
    for r in p.rows:
        r["date"] = _iso(r["date"])
        r["url"] = _abs_url(r["url"], base)
        k = (r["date"], r["title"], r["url"])
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out


def entry_key(e):
    """同じ更新を二度実行しないための鍵（日付＋タイトル＋リンク）。"""
    s = f"{e.get('date','')}|{e.get('title','')}|{e.get('url','')}"
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:32]


def match_rule(title, rules=None):
    """更新タイトルに当たる最初のルールを返す。
    exclude に挙げた語がタイトルに入っていたらそのルールは当たらない（次のルールへ）。
    例：「金先物取引等の制限値幅拡大について」は先物の話で内国株の取得先ではないため、
    内国株の制限値幅ルールは exclude で外し、後ろの通知のみルールが拾う。"""
    t = title or ""
    for r in (rules or RULES):
        if not r["match"] or r["match"] not in t:
            continue
        if any(x in t for x in (r.get("exclude") or ())):
            continue
        return r
    return None


def _feed_rule(url):
    """フィード単位の既定ルール。URLに FEED_RULES のキーを含めば返す（無ければNone）。
    売買停止フィードのように項目タイトルが銘柄名だけで内容ルールが当たらない場合に使う。"""
    u = url or ""
    for key, r in FEED_RULES.items():
        if key in u:
            return r
    return None


def fetch(url=None, timeout=30):
    """監視元を1回だけ取る。429/403はその場で止める（理念1）。"""
    u = moved(url) or WATCH_URL
    req = urllib.request.Request(u, headers=_headers_for(u))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(_MAX_BYTES + 1), u
    except urllib.error.HTTPError as e:
        if e.code in (429, 403):
            raise RuntimeError(f"アクセス制限({e.code})を検知。見張りを止めます")
        raise


def job_options(rule):
    """そのルールを自動実行するときのジョブ設定を返す。
    mode が無いルール（記録だけするもの）は実行しないので None。
    include を持つルールは、その更新に関係する表だけを取り直す（理念4：
    1件のお知らせのために JPX の全表を取り直さない）。"""
    if not rule or not rule.get("mode"):
        return None
    include = [name for name in (rule.get("include") or ()) if name]
    return {"include": include} if include else {}


def check(url=None, rules=None, raw=None):
    """監視元を読み、ルールに当たった更新を新しい順で返す（DBは見ない・判定だけ）。
    raw を渡すと通信せずそれを解析する（テスト・手元ファイル用）。"""
    used = url or WATCH_URL
    if raw is None:
        raw, used = fetch(url)
    entries = parse_updates(raw, used)
    feed_rule = _feed_rule(used)        # フィード単位ルール（例：売買停止フィード）
    hits = []
    for e in entries:
        # まずタイトルの内容ルールを見て、当たらなければフィード単位ルールを当てる
        r = match_rule(e["title"], rules) or feed_rule
        if not r:
            continue
        hits.append({**e, "key": entry_key(e), "mode": r["mode"],
                     "rule": r.get("match") or r["label"],
                     "label": r["label"], "note": r.get("note", ""),
                     "opts": job_options(r)})
    return {"url": used, "total": len(entries), "hits": hits,
            "checked_at": datetime.now().isoformat(timespec="seconds")}


def _feed_title(raw):
    """RSSの <channel><title> を取り出す（フィード名の表示用）。"""
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
    # RDF(RSS1.0) は <channel rdf:about="..."> なので属性付きも拾う
    m = re.search(r"<channel\b[^>]*>.*?<title>(.*?)</title>", text, re.S)
    return (m.group(1).strip() if m else "")


def check_feeds(feeds=None, rules=None):
    """複数の監視元を順に（間隔を空けて）読み、ルールに当たった更新を新しい順でまとめる。
    同じ更新（日付＋タイトル＋リンク）は1件に重複排除。429/403は fetch が停止させる。"""
    feeds = feeds or WATCH_FEEDS
    hits, seen, total, used = [], set(), 0, []
    for i, u in enumerate(feeds):
        if i:
            time.sleep(_FEED_GAP)               # 相手に負荷をかけない
        res = check(u, rules)                   # 失敗時は例外（上位で止める＝理念1）
        used.append(res["url"])
        total += res["total"]
        for h in res["hits"]:
            k = h.get("key") or entry_key(h)
            if k in seen:
                continue
            seen.add(k)
            hits.append(h)
    hits.sort(key=lambda h: h.get("date", ""), reverse=True)
    return {"urls": used, "total": total, "hits": hits,
            "checked_at": datetime.now().isoformat(timespec="seconds")}


def latest_items(feeds=None, limit=40):
    """ティッカー表示用。複数フィードの新着をまとめて新しい順に返す（ルール判定はしない）。
    返り値: [{date, title, url, feed}]。取得失敗したフィードは飛ばす。"""
    feeds = feeds or NEWS_FEEDS
    items, seen = [], set()
    for i, u in enumerate(feeds):
        if i:
            time.sleep(_FEED_GAP)
        try:
            raw, _ = fetch(u)
        except Exception:
            continue
        ftitle = _feed_title(raw) or u
        for e in parse_updates(raw, u):
            k = (e.get("date", ""), e.get("title", ""), e.get("url", ""))
            if k in seen:
                continue
            seen.add(k)
            items.append({"date": e.get("date", ""), "title": e.get("title", ""),
                          "url": e.get("url", ""), "feed": ftitle})
    items.sort(key=lambda x: x.get("date", ""), reverse=True)
    return items[:limit]

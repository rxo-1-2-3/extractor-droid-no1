# -*- coding: utf-8 -*-
"""
JPX ほかの取得先レジストリ。ここに1行足せば取得対象が増える。

kind:
  file … ページ内のダウンロードリンク（Excel/CSV）を pattern で特定して取る
  html … ページ内の <table> をそのまま読む
  pdf  … ページ内のPDFリンクを pattern で特定し、parser で解析する

JPXのダウンロードリンクはアンカーテキストがアイコン画像だけで空のことが多い。
よって「リンク文言」ではなく href のファイル名パターンで特定する。
ファイル名に日付（8桁YYYYMMDD or 6桁YYYYMM）が入るものは、最新の日付を自動で選ぶ。

parser（PDF用）:
  quotes … 相場表（1銘柄3行の定型。VWAP等）
  tables … 罫線のある集計表（pdfplumberの表抽出。読めなければ raw に自動切替）
  raw    … 行テキストをそのまま1列で出す
"""

MARKETS = "https://www.jpx.co.jp/markets"
EQ = f"{MARKETS}/equities"
ST = f"{MARKETS}/statistics-equities"
# 売買制度（内国株）＝制限値幅の公式ページ群／制度信用・貸借銘柄一覧
DOM = "https://www.jpx.co.jp/equities/trading/domestic"
MARGIN = "https://www.jpx.co.jp/listing/others/margin"
DRV = f"{MARKETS}/derivatives"                       # マーケット情報＞先物・オプション関連
LTD = "https://www.jpx.co.jp/derivatives/rules/last-trading-day"   # 取引最終日・受渡決済期日
LST = "https://www.jpx.co.jp/listing/stocks"          # 新規上場・市場区分の変更・上場廃止
EQT = "https://www.jpx.co.jp/equities"                # 株式・ETF・REIT等（TOKYO PRO Market）
JSDA = "https://market.jsda.or.jp/shijyo/saiken/baibai/baisanchi"
# 日報PDFの実体ファイルが置かれる固定ディレクトリ（JSON+JS描画ページの裏側）
_DAILY = "https://www.jpx.co.jp/automation/markets/statistics-equities/daily/files"

# ── ダウンロードファイル（Excel / CSV）──────────────────────────────────
JPX_FILE_TARGETS = [
    {"sheet": "個別銘柄信用取引残高表", "url": f"{ST}/margin/index.html",
     "pattern": r"\d{8}_mtdaily\.xlsx?$"},   # 旧 mtdailyk… → YYYYMMDD_mtdaily.xlsx に改称
    {"sheet": "品貸料", "url": f"{ST}/margin/02.html",
     "pattern": r"Premium_Charges\.xlsx?$"},  # 02.html の tvdivq…-att/Premium_Charges.xlsx
    # 信用取引現在高（mtcurrent）。2026-09-25 以降 JPX が旧「一般制度別(03.html)」「週次(06.html)」を
    # この 04.html の mtcurrent に一本化。旧2ページは配信停止のため削除した。
    {"sheet": "信用取引現在高", "url": f"{ST}/margin/04.html",
     "pattern": r"\.xlsx?$"},
    # 空売り規制
    {"sheet": "空売り規制_トリガー抵触", "url": f"{EQ}/ss-reg/index.html",
     "pattern": r"\d{8}_Triggered_Stocks\.xlsx?$"},
    {"sheet": "空売り規制_翌日適用", "url": f"{EQ}/ss-reg/index.html",
     "pattern": r"\d{8}_Stocks_Restricted_Nextday\.csv$"},
    # 権利落（分割・併合等の価格調整）。旧「分割比率調整/価格調整」HTMLの代替。日次 xls。
    {"sheet": "権利落_価格調整", "url": "https://www.jpx.co.jp/listing/others/ex-rights/index.html",
     "pattern": r"\d{8}\.xlsx?$"},
    # 制限値幅の拡大要件に本日該当した銘柄（日次CSV）。2営業日連続で該当すると翌営業日から
    #  値幅が拡大する＝ストップ値段が変わる。ファイル名は MMDD（例 1030.csv）で年が入らないため
    #  パターンだけで特定する（同ページに該当CSVは2本だけ。実HTMLで確認済み）。
    #  種別 1:ストップ高 2:ストップ安 3:ストップ高気配 4:ストップ安気配。
    #  【未実装】「2営業日連続」の判定。本機能は取得・保存までで、連続判定はしていない。
    {"sheet": "制限値幅_該当銘柄", "url": f"{DOM}/06.html",
     "pattern": r"\d{4}\.csv$"},
    {"sheet": "制限値幅_該当ETF", "url": f"{DOM}/06.html",
     "pattern": r"\d{4}_ETF\.csv$"},
    # ToSTNeT-1 の売買代金50億円以上の約定（翌営業日公表・日次xlsx・過去2週間分が並ぶ）。
    #  ファイル名に YYYYMMDD が入るので最新が自動で選ばれる（実HTMLで 20261029 を選ぶことを確認）。
    {"sheet": "ToSTNeT超大口約定", "url": f"{EQ}/tostnet/index.html",
     "pattern": r"\d{8}_ToSTNeT_Trading_Information\.xlsx?$"},
    # 制度信用銘柄・貸借銘柄の公式マスター（月次 YYYYMMDD_list.xlsx）。
    #  貸借銘柄＝空売りできる銘柄。candidates.py の貸借判定の出どころ。
    {"sheet": "制度信用貸借_選定銘柄一覧", "url": f"{MARGIN}/index.html",
     "pattern": r"\d{8}_list\.xlsx?$"},
    # ETFの貸借銘柄選定取消猶予期間入り銘柄一覧。ファイル名が日付無しの固定ID（t13vrt…xlsx）で
    #  公表のたび変わるため、ページ内の唯一のxlsxとして拾う。
    {"sheet": "貸借猶予期間_ETF一覧", "url": f"{MARGIN}/02.html",
     "pattern": r"\.xlsx?$"},
    # ── 取引最終日・受渡決済期日（SQ日の一覧。先物・オプションの限月ごと）───────────
    #  ファイル名は「<年>_<商品>_<1=取引最終日 / 2=取引開始日>_j.xlsx」。
    #  pattern の {year} は実行時に「今年」に置き換える。来年分も同じページに載っているが、
    #  今使うのは今年分なので、年を取り違えないよう明示的に今年だけを狙う（見つからなければ失敗）。
    #  【実物確認：2026/10/27 のHTMLに12本（2026年分8本・2027年分4本）】
    {"sheet": "取引最終日_指数先物OP", "url": f"{LTD}/index.html",
     "pattern": r"^{year}_indexfutures_options_1_j\.xlsx?$"},
    {"sheet": "取引最終日_国債先物OP金利", "url": f"{LTD}/index.html",
     "pattern": r"^{year}_jgbfutures_options_1_j\.xlsx?$"},
    {"sheet": "取引最終日_有価証券OP", "url": f"{LTD}/index.html",
     "pattern": r"^{year}_securitiesoptions_1_j\.xlsx?$"},
    {"sheet": "取引最終日_商品先物OP", "url": f"{LTD}/index.html",
     "pattern": r"^{year}_commodityfutures_options_1_j\.xlsx?$"},
    {"sheet": "取引開始日_指数先物OP", "url": f"{LTD}/index.html",
     "pattern": r"^{year}_indexfutures_options_2_j\.xlsx?$"},
    {"sheet": "取引開始日_国債先物OP金利", "url": f"{LTD}/index.html",
     "pattern": r"^{year}_jgbfutures_options_2_j\.xlsx?$"},
    {"sheet": "取引開始日_有価証券OP", "url": f"{LTD}/index.html",
     "pattern": r"^{year}_securitiesoptions_2_j\.xlsx?$"},
    {"sheet": "取引開始日_商品先物OP", "url": f"{LTD}/index.html",
     "pattern": r"^{year}_commodityfutures_options_2_j\.xlsx?$"},
    # 先物・オプション清算値段等（日次CSV。清算価格・理論価格・ボラティリティ）。
    #  先物のSQ・清算値は原資産（株価指数）に効くので取得する（作者の指定）。
    #  OSE・TOCOM上場商品が1ファイル。毎営業日16:45頃。rb<YYYYMMDD>.csv で最新が選ばれる。
    #  静的HTMLの /markets/.../-att/ 直リンクなので既存19件と同じ扱いで取れる（Referer不要）。
    {"sheet": "先物OP清算値段", "url": f"{DRV}/settlement-price/index.html",
     "pattern": r"^rb\d{8}\.csv$"},
    # 呼値の制限値幅（指数オプション）。四半期ごと見直しの参照表。日付無しの固定名xlsx。
    {"sheet": "呼値制限値幅OP", "url": f"{DRV}/price-limits/index.html",
     "pattern": r"PriceLimits.*\.xlsx?$"},
    # 当日取引高等ページのデリバティブ建玉残高表（日次xlsx）。20:00掲載。
    #  同ページの「デリバティブ取引市況」はJSON描画なので別（下の automation JSON 側で扱う候補）。
    {"sheet": "デリバ建玉残高表", "url": f"{DRV}/trading-volume/index.html",
     "pattern": r"\d{8}open_interest\.xlsx?$"},
]

# ── automation JSON がファイル一覧を配信するページ ─────────────────────────────
# JS描画ページのうち、裏の JSON が「日付＋ファイルパス」の一覧を返すもの。
# JSONを1回読んで date の一番新しい行の file を落とす（ブラウザ不要・2リクエスト）。
#   date … 日付のキー（YYYYMMDD の文字列）
#   file … ファイルパスのキー（サイト内の絶対パス）
JPX_JSON_FILE_TARGETS = [
    # オプション理論価格等情報（日次CSV。毎営業日16:45頃に掲載）。
    #  ページ(option-price/index.html)は静的HTMLに見出し行しか無く、JSが下のJSONを読んで
    #  日付とCSVリンクの表を組み立てる【実物確認：ページ内のJSに URL とキー名が書かれている】。
    #  【未確認】CSVの中身の列。祝日取引実施日のデータは掲載されない。
    {"sheet": "オプション理論価格", "parser": "csv",
     "json": "https://www.jpx.co.jp/automation/markets/derivatives/option-price/json/"
             "option_theoretical_price.json",
     "referer": f"{DRV}/option-price/index.html",
     "date": "TradeDate", "file": "File"},
]

# ── HTML表 ───────────────────────────────────────────────────────────────
JPX_HTML_TARGETS = [
    # 「売買代金ランキング」はJS描画で静的HTML表が無いため削除（毎回「表が見つかりません」になる）
    {"sheet": "立会外分売", "url": f"{EQ}/off-auction-distro/index.html"},
    {"sheet": "自己株式立会外買付", "url": f"{EQ}/off-auction-ownshares/index.html"},
    {"sheet": "日々公表銘柄", "url": f"{EQ}/margin-daily/index.html"},
    {"sheet": "特別周知銘柄", "url": f"{EQ}/margin-daily/01.html"},
    {"sheet": "信用規制銘柄", "url": f"{EQ}/margin-reg/index.html"},
    {"sheet": "委託保証金率", "url": f"{EQ}/margin-reg/02.html"},
    # 「分割比率調整/価格調整」HTML(rights)はJS描画で表が出ないため削除。
    #  同内容は配布ファイルの「権利落_価格調整」(ex-rights の日次 xls)で取得する。
    {"sheet": "売買停止情報", "url": f"{EQ}/suspended/index.html"},
    {"sheet": "注意喚起情報", "url": f"{EQ}/alerts/index.html"},
    {"sheet": "株式・債券市況", "url": f"{EQ}/summary/index.html"},
    {"sheet": "市況_過去5営業日", "url": f"{EQ}/summary/01.html"},
    {"sheet": "最終清算数値",
     "url": f"{MARKETS}/derivatives/special-quotation/index.html"},
    # 売買高・売買代金（市場全体の日次集計）と主要指数の情報ページ（仕様・改定ニュース等の表）。
    # いずれも静的HTMLの表。指数の「値」は jindex（realvalues/3.1.txt）で別途取得。
    {"sheet": "売買高売買代金", "url": f"{EQ}/volume-and-value/index.html"},
    {"sheet": "指数_JPXプライム150", "url": f"{MARKETS}/indices/jpx-prime150/index.html"},
    {"sheet": "指数_TOPIX", "url": f"{MARKETS}/indices/topix/index.html"},
    {"sheet": "指数_JPX日経400", "url": f"{MARKETS}/indices/jpx-nikkei400/index.html"},
    {"sheet": "指数_JPXスタートアップ100", "url": f"{MARKETS}/indices/jpx-startup100/index.html"},
    {"sheet": "指数_ラインナップ", "url": f"{MARKETS}/indices/line-up/index.html"},
    # 制限値幅の公式ルール表（基準値段→値幅。35行2列）。core/pricerange.py の表の出どころ。
    #  ここを取れるので、表が変わったら突き合わせて気づける。
    {"sheet": "制限値幅_ルール表", "url": f"{DOM}/06.html"},
    # 制度信用・貸借銘柄一覧の3ページ。いずれも静的HTML表（実HTMLで行数確認済み）。
    #  選定銘柄 … 制度信用選定119行＋貸借選定47行（上のxlsxマスターの当月追加分）
    #  選定取消 … 制度信用選定取消110行＋貸借選定取消51行（上場廃止日付き）
    #  猶予期間 … 猶予期間入り＋解除（各2行）。貸借＝空売り可否が近々変わる銘柄。
    {"sheet": "制度信用貸借_選定銘柄", "url": f"{MARGIN}/index.html"},
    {"sheet": "制度信用貸借_選定取消銘柄", "url": f"{MARGIN}/01.html"},
    {"sheet": "貸借猶予期間入り銘柄", "url": f"{MARGIN}/02.html"},
    # 新規上場・市場区分の変更・上場廃止（銘柄マスターを最新に保つための4ページ）。
    #  いずれも静的HTML表でコード列を持つので、横結合マスターに載る。
    #  上2つは2段見出し（_store_html_tables が「親_子」に畳む）。
    #  銘柄マスターそのものは jlist（www2の公式検索）が本命で、こちらは
    #  「いつ・なぜ」（上場日・廃止理由・以前の市場区分）を足す補助。
    #  【実物確認：2026/10/31 時点のHTMLで行数を数えた】
    # 呼値の制限値幅（指数オプション）の静的表。通常時/第一次拡大/第二次拡大の3段（5商品×4列）。
    #  上の配布xlsxと同内容だが、表はHTMLで直接読める。
    {"sheet": "呼値制限値幅OP表", "url": f"{DRV}/price-limits/index.html"},   # 5行4列
    {"sheet": "新規上場銘柄一覧", "url": f"{LST}/new/index.html"},            # 102行8列
    {"sheet": "TPM新規上場", "url": f"{EQT}/products/tpm/issues/index.html"},  # 84行8列
    {"sheet": "市場区分の変更銘柄一覧", "url": f"{LST}/transfers/index.html"},   # 55行7列
    {"sheet": "上場廃止銘柄一覧", "url": f"{LST}/delisted/index.html"},        # 141行5列
    # 「発行日決済取引 実施銘柄一覧」(equities/trading/when-issued/index.html) は入れていない。
    #  実HTMLを読んだ結果、掲載が無い間は「現在ありません」の1行2列しか無く、
    #  表の採用条件（2行超かつ2列超）を満たさないため毎回エラー表示になる。
    #  更新見張り(core/watch.py)の通知のみ対象にし、掲載が始まったらここに1行足す。
]

# ── JavaScript描画ページ（ヘッドレスブラウザで描画後に表を取る）────────────
# 静的HTMLに表が出ない＝JSで描画するページ。Playwrightで開いてから <table> を読む。
JPX_JS_TARGETS = [
    {"sheet": "売買代金ランキング", "url": f"{EQ}/ranking/index.html"},
    {"sheet": "分割比率調整銘柄", "url": f"{EQ}/rights/index.html"},
    {"sheet": "価格調整銘柄", "url": f"{EQ}/rights/01.html"},
    # 関連指数ページ（HAR確認：automation JSON もデータファイルも無し＝表は完全にJS描画。
    #  生HTML約22KB→描画後DOM約162KB。静的抽出ではタイトル1行しか取れないためJS描画で取る）。
    #  指数の「値」は jindex の related/value JSON が本命。これらは期間収益率/レポート一覧。
    {"sheet": "関連指数_期間投資収益率", "url": f"{MARKETS}/indices/related/ratio/index.html"},
    {"sheet": "関連指数_レポート", "url": f"{MARKETS}/indices/related/report/index.html"},
]

# ── PDF ──────────────────────────────────────────────────────────────────
_M = f"{ST}/monthly/index.html"
JPX_PDF_TARGETS = [
    # 日報（JPXがJSON+JS描画方式に変更したためHTMLにリンクが出ない。
    #  日付で決まる固定パスを直接組み立てて取る。{ym}=YYYYMM, {ymd}=YYYYMMDD）
    {"sheet": "日報_株式相場表",
     "direct": f"{_DAILY}/{{ym}}/stq_{{ymd}}.pdf", "parser": "quotes"},
    # 概算精算表は行名が縦書き＋和英2段で、汎用 tables だと表題と注記が列名に流れ込む。
    #  専用パーサ estset（座標で読む）に変更。列見出しが固定され、表の種類も分かれる。
    {"sheet": "日報_概算精算表",
     "direct": f"{_DAILY}/{{ym}}/est-set_{{ymd}}.pdf", "parser": "estset"},
    # 債券相場表は見出しが縦書きで、汎用 tables だと「始_(利」「値_回)」のように列名が割れる。
    #  1銘柄が2行（値の行＋利回の行）なのも tables では扱えない。専用パーサ boq に変更。
    {"sheet": "日報_債券相場表",
     "direct": f"{_DAILY}/{{ym}}/boq_{{ymd}}.pdf", "parser": "boq"},
    # 月間相場表（-2付き=株式相場表、-2なし=詳細版）。日報stqと桁組みが違い quotes では読めないため
    #  tables（罫線抽出→読めなければ行テキスト）で取り込む。
    {"sheet": "月間_株式相場表", "url": f"{ST}/price/index.html",
     "pattern": r"st_\d{6}-2\.pdf$", "parser": "tables"},
    {"sheet": "月間_株式相場表詳細版", "url": f"{ST}/price/index.html",
     "pattern": r"st_\d{6}\.pdf$", "parser": "tables"},
    # 銘柄別信用取引週末残高（mtall）。margin/index.html にリンクが出ない（JS）ため、
    #  配布先の固定フォルダに日付を当てて直取り（直近営業日からさかのぼる）。
    {"sheet": "銘柄別信用取引週末残高",
     "direct": f"{ST}/margin/tvdivq0000001rnl-att/{{ymd}}_mtall.pdf", "parser": "tables"},
    # 統計月報 1〜17（ファイル名 NN_xxxxYYMM.pdf、末尾4桁が年月）
    {"sheet": "月報01_株式総括表", "url": _M, "pattern": r"01_sokatu\d{4}\.pdf$", "parser": "tables"},
    {"sheet": "月報02_売買高売買代金", "url": _M, "pattern": r"02_baibai\d{4}\.pdf$", "parser": "tables"},
    {"sheet": "月報03_株価指数株価平均", "url": _M, "pattern": r"03_sisu\d{4}\.pdf$", "parser": "tables"},
    {"sheet": "月報04_上場株式数時価総額", "url": _M, "pattern": r"04_jikaso\d{4}\.pdf$", "parser": "tables"},
    {"sheet": "月報05_株式利回り", "url": _M, "pattern": r"05_yield\d{4}\.pdf$", "parser": "tables"},
    {"sheet": "月報06_PER_PBR", "url": _M, "pattern": r"06_perpbr\d{4}\.pdf$", "parser": "tables"},
    {"sheet": "月報07_投資信託", "url": _M, "pattern": r"07_etf\d{4}\.pdf$", "parser": "tables"},
    {"sheet": "月報08_債券", "url": _M, "pattern": r"08_saiken\d{4}\.pdf$", "parser": "tables"},
    {"sheet": "月報09_投資部門別株式", "url": _M, "pattern": r"09_t-kabu\d{4}\.pdf$", "parser": "tables"},
    {"sheet": "月報10_投資部門別ETF_REIT", "url": _M, "pattern": r"10_t-etf\d{4}\.pdf$", "parser": "tables"},
    {"sheet": "月報11_海外投資家地域別", "url": _M, "pattern": r"11_kaigai\d{4}\.pdf$", "parser": "tables"},
    {"sheet": "月報12_信用取引現在高", "url": _M, "pattern": r"12_sinyou\d{4}\.pdf$", "parser": "tables"},
    {"sheet": "月報13_発行済株式数増減", "url": _M, "pattern": r"13_kabusu\d{4}\.pdf$", "parser": "tables"},
    {"sheet": "月報14_決算短信集計", "url": _M, "pattern": r"14_tansin\d{4}\.pdf$", "parser": "tables"},
    {"sheet": "月報15_全国証券取引所統計", "url": _M, "pattern": r"15_allse\d{4}\.pdf$", "parser": "tables"},
    {"sheet": "月報16_異動会社異動銘柄", "url": _M, "pattern": r"16_idou\d{4}\.pdf$", "parser": "tables"},
    {"sheet": "月報17_新株落権利落", "url": _M, "pattern": r"17_kenri\d{4}\.pdf$", "parser": "tables"},
    # ── 過去の最終清算数値等（SQ値の履歴PDF。4本）─────────────────────────────
    #  同ページの最新値はHTML表（JPX_HTML_TARGETS の「最終清算数値」）で取る。こちらは履歴。
    #  sq_his.pdf と sq_com_his.pdf を取り違えないよう ^ で先頭から固定する。
    #  ファイル名に ( ) , が入るのでエスケープする。
    #  【実物確認：2026/10/30 のHTMLに4本】【未確認：PDFの中身が tables で読めるか】
    {"sheet": "SQ履歴_指数国債金利", "url": f"{DRV}/special-quotation/index.html",
     "pattern": r"^sq_his\.pdf$", "parser": "tables"},
    {"sheet": "SQ履歴_ミニWeeklyOP", "url": f"{DRV}/special-quotation/index.html",
     "pattern": r"^sq_his\(mini,weekly\)\.pdf$", "parser": "tables"},
    {"sheet": "SQ履歴_商品先物OP", "url": f"{DRV}/special-quotation/index.html",
     "pattern": r"^sq_com_his\.pdf$", "parser": "tables"},
    {"sheet": "SQ履歴_電力先物週間", "url": f"{DRV}/special-quotation/index.html",
     "pattern": r"^sq_com_his\(elec_weekly\)\.pdf$", "parser": "tables"},
]

# ── JSDA（日本証券業協会・公社債店頭売買参考統計値。別サイト・債券）──────────
JSDA_FILE_TARGETS = [
    {"sheet": "JSDA_売買参考統計値", "url": f"{JSDA}/index.html",
     "pattern": r"(?i).*\.(csv|xlsx?)$"},
]


JPX = "https://www.jpx.co.jp"
REVISE = f"{JPX}/rules-participants/rules/revise"
JPX_REFERENCE_SOURCES = {
    "jpxdata_issues": ("JPxData 銘柄情報カタログ",
                      "https://clientportal.jpx.co.jp/ClientPortal/s/Issue", "portal_snapshot"),
    "jscc_exchange": ("JSCC 取引所取引統計", f"{JPX}/jscc/torihikijyo.html", "jscc_files"),
    "jscc_jgb": ("JSCC 国債店頭取引統計", f"{JPX}/jscc/tentou.html", "jscc_files"),
    "jscc_irs": ("JSCC 金利スワップ", f"{JPX}/jscc/toukei_irs.html", "jscc_files"),
    "jscc_irs_archive": ("JSCC 金利スワップ月次", f"{JPX}/jscc/toukei_irs_archive/index.html", "jscc_files"),
    "jscc_cds": ("JSCC CDS", f"{JPX}/jscc/toukei_cds.html", "jscc_files"),
    "jscc_cds_archive": ("JSCC CDS月次", f"{JPX}/jscc/toukei_cds_archive/index.html", "jscc_files"),
    "jscc_disclosure": ("JSCC 定量開示", f"{JPX}/jscc/kaisya/fmi_pdf2.html", "jscc_files"),
    "jscc_certificates": ("JSCC 残高証明様式", f"{JPX}/jscc/jouhou/shoumei.html", "jscc_catalog"),
    "jscc_notices": ("JSCC お知らせ", f"{JPX}/jscc/information/index.html", "jscc_notices"),
    "jpx_site_menu": ("JPX サイトメニュー", f"{JPX}/tvdivq000000zpw5.xml", "menu"),
    "jpx_new_listings": ("JPX 新規上場", f"{JPX}/listing/stocks/new/index.html", "listing"),
    "jpx_delistings": ("JPX 上場廃止", f"{JPX}/listing/stocks/delisted/index.html", "listing"),
    "jpx_market_transfers": ("JPX 市場区分変更", f"{JPX}/listing/stocks/transfers/index.html", "listing"),
    "jpx_tse_rule_changes": ("東証 規則改正", f"{REVISE}/index.html", "revision"),
    "jpx_ose_rule_changes": ("大証 規則改正", f"{REVISE}/01.html", "revision"),
    "jpx_rule_catalog": ("JPX 定款・諸規則", "https://resource.lexis-asone.jp/jpx/index.html", "rules"),
    "jpx_institutional": ("JPX 機関投資家向け情報", f"{JPX}/institutional/index.html", "institutional"),
    "jpx_conneqtor": ("JPX CONNEQTOR", f"{JPX}/equities/products/etfs/rfq-platform/index.html", "rfq"),
}

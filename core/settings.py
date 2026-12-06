# -*- coding: utf-8 -*-
"""
Quant Sniper Engine PRO  /  設定・モード定義

【本ツールの理念】
  1. 相手のサーバーを壊さない
       - アクセス間隔には下限(SLEEP_FLOOR)を設け、UIから短くできない
       - 同一ホストへの並列アクセスはしない
       - WAF/アクセス制限を検知したら、その場で止めて保存する
  2. 公式が配布しているものはスクレイピングしない
       - 日証金・JPXは配布ファイルを直接ダウンロードする
       - HTML解析は、配布ファイルが無い場合の最後の手段
  3. 取ったデータは絶対に失わない
       - 1銘柄ごとにDBへ即コミット。強制終了しても消えない
  4. 同じものを二度取りに行かない
       - DBに存在する日付はスキップする(差分取得)
  5. ローカル完結
       - 外部への送信を行わない。127.0.0.1 でのみ待ち受ける
"""

import json
import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(BASE_DIR, "output")
RAW_DIR = os.path.join(OUT_DIR, "raw")
DATA_DIR = os.path.join(BASE_DIR, "data")
OUTPUT_PREFIX = "抽出roid君1号"      # 出力ファイル名の接頭辞（例 抽出roid君1号_merge_YYYYMMDD_HHMMSS.xlsx）
DB_PATH = os.path.join(DATA_DIR, "quantsniper.db")
CFG_PATH = os.path.join(BASE_DIR, "settings.json")

for _d in (OUT_DIR, RAW_DIR, DATA_DIR):
    os.makedirs(_d, exist_ok=True)

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

YF = "https://finance.yahoo.co.jp/quote"

# ── 理念1のハードフロア。ここより短い間隔では絶対にアクセスしない ──────────
SLEEP_FLOOR = 1.5          # 秒 / 1リクエストあたりの最小待機
PAGE_TIMEOUT = 45000       # ms
WAF_BACKOFF = (60, 180, 600)   # アクセス制限検知時の待機（回数=len）

WAF_MARKERS = (
    "ご覧になろうとしているページは現在表示できません",
    "現在表示できません",
    "アクセスが集中",
    "Access Denied",
    "Too Many Requests",
)

# ── モード定義（バックエンドとUIの唯一の正）──────────────────────────────
# tickers : 証券コードの入力が必要か
# engine  : browser=Playwright / bulk=公式ファイル直DL / local=DB内処理
MODES = {
    # 一括抽出：主要ソースを順番に全取得→まとめ→DB書き出しまで自動で回す
    "batch": {
        "label": "一括抽出", "desc": "公式・PTS・地方・HTML統計・ニュース・立会外・値幅・まとめ・特徴量まで全取得（項目は選択可）",
        "tickers": False, "engine": "batch", "period": False, "sec_per_item": 0,
        # 既定の全項目。取得系→まとめ→最後に特徴量（DBの株価から計算するため最後が正しい）。
        "batch_modes": ["jquote", "jpx", "jindex", "jfut", "taisyaku",
                        "pts", "odx", "jax", "jpts",
                        "regional", "exstats", "jpxnews", "offexch", "pricerange",
                        "merge_margin", "merge_pts", "merge", "merge_ts",
                        "features"],
    },
    # JPX系＋日証金だけの一括（PTSは含めない）
    "batch_jpx": {
        "label": "JPX系＋日証金 一括", "desc": "JPXクオート/配布/指数/先物＋日証金→まとめ→DB書き出し",
        "tickers": False, "engine": "batch", "period": False, "sec_per_item": 0,
        "batch_modes": ["jquote", "jpx", "jindex", "jfut", "taisyaku",
                        "merge_margin", "merge", "merge_ts"],
    },
    # PTS系だけの一括（Japannext/ODX/JapanAlternativeX/Japannext詳細）
    "batch_pts": {
        "label": "PTS系 一括", "desc": "Japannext/ODX/JapanAlternativeX/Japannext詳細→PTS・信用残まとめ",
        "tickers": False, "engine": "batch", "period": False, "sec_per_item": 0,
        "batch_modes": ["pts", "odx", "jax", "jpts", "merge_pts", "merge_margin"],
    },
    # Yahoo系3モードは既定オフ（SPA化で不安定なため）。設定 yahoo_enabled をオンにすると表示・実行可。
    "daily": {
        "label": "最新データ", "desc": "指標と当日株価を1行で",
        "tickers": True, "engine": "browser", "period": False, "sec_per_item": 7.0,
        "gate": "yahoo_enabled",
    },
    "price_history": {
        "label": "株価時系列", "desc": "四本値・出来高を期間指定で",
        "tickers": True, "engine": "browser", "period": True, "sec_per_item": 5.0,
        "gate": "yahoo_enabled",
    },
    "margin_history": {
        "label": "信用残高履歴", "desc": "週次の売残・買残を期間指定で",
        "tickers": True, "engine": "browser", "period": True, "sec_per_item": 9.0,
        "gate": "yahoo_enabled",
    },
    "pts": {
        "label": "Japannext PTS", "desc": "ジャパンネクストPTS 全銘柄ランキング",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
    },
    "taisyaku": {
        "label": "日証金 一括DL", "desc": "貸借残高・品貸料率・制限措置",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
    },
    "jpx": {
        "label": "JPX 一括DL", "desc": "配布ファイル・HTML表・相場表PDF",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
    },
    "jquote": {
        "label": "JPX クオート一括", "desc": "全上場銘柄の当日スナップ(現値・前日比・PER/PBR/ROE)",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
    },
    "dow": {
        "label": "ダウ平均(S&P Global)", "desc": "S&P GlobalのAPIからダウ平均等の指数データ(構成銘柄・日次・リスク等)。保存JSON取込かCookie要",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
    },
    "fibo": {
        "label": "フィボナッチ抽出",
        "desc": "Investing.com保存JSONから各銘柄のフィボナッチ水準(23.6/38.2/50/61.8/78.6%)を算出し、現在値が水準±許容幅に乗っている銘柄を抽出",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
    },
    "alphav": {
        "label": "Alpha Vantage API",
        "desc": "alphavantage.coの統一クエリAPIから株価/指数/オプション/FX/仮想通貨/商品/経済指標/テクニカル指標/ニュース等を取得。alphav_requestsに1行1リクエストで指定。要APIキー(alphavantage_api_key)",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
    },
    "massive": {
        "label": "Massive API",
        "desc": "api.massive.comのRESTから株(50)/オプション(24)/先物(9)/指数(13)/FX(20)/仮想通貨(20)/経済(5)/代替(2)/パートナー(15)の計158+エンドポイント。massive_requestsに1行1リクエストで指定。要APIキー(massive_api_key)",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
    },
    "jscc": {
        "label": "JSCC 一括DL",
        "desc": "日本証券クリアリング機構(JSCC)の統計データ(定量開示xlsx/pdf・IRS月次・CDS月次・取引所取引・国債店頭取引)を自動取得。jscc_max_filesでページあたりDL上限(既定5)、jscc_pagesで対象絞り込み可",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
    },
    "jquote_detail": {
        "label": "JPX クオート詳細",
        "desc": "指定銘柄の公式詳細(投資指標・決算・財務・CF・時系列OHLC)。時系列はJPX印でDB格納",
        "tickers": True, "engine": "bulk", "period": False, "sec_per_item": 3.0,
    },
    # JPX/TSE 上場銘柄一覧（銘柄マスター）。公式検索JJK010020から取得。標準UA・1.5s/頁・認証なし・生HTML保存
    "jlist": {
        "label": "JPX 上場銘柄一覧",
        "desc": "公式検索(JJK010020)から全上場銘柄一覧(コード・銘柄名・市場区分・業種)を取得し銘柄マスターを更新。生HTML保存",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
    },
    # Yahooチャート直叩き(軽量日足・Playwright不要)。自宅IP前提。既定オフ
    "ychart": {
        "label": "Yahoo日足(軽量)",
        "desc": "Yahooチャート直JSONで日足OHLCを取得(Playwright不要・自宅IP向け)。要・証券コード。prices(Y印)。既定オフ",
        "tickers": True, "engine": "bulk", "period": False, "sec_per_item": 2.0,
        "gate": "ychart_enabled",
    },
    # J-Quants(JPX公式API)日足。認証(リフレッシュトークン or メール+パス)が必要。既定オフ
    "jquants": {
        "label": "J-Quants 日足",
        "desc": "JPX公式 J-Quants API で日足OHLC(公式・J印でDB格納)。要・証券コード＋認証(設定でキー入力)。既定オフ",
        "tickers": True, "engine": "bulk", "period": False, "sec_per_item": 2.0,
        "gate": "jquants_enabled",
    },
    # JPX先物（日中/ナイト）の公式JSON。株式ではなくデリバティブ＝市場コンテキスト。既定オフ
    "jfut": {
        "label": "JPX 先物", "desc": "日経225/TOPIX等の先物を日中・ナイトで一括（既定オフ）",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "jfut_enabled",
    },
    # JPX指数の準リアルタイム値。公式S3配信JSONを1実行1回だけ取得。既定オフ
    "jindex": {
        "label": "JPX 指数値", "desc": "TOPIX等の指数を準リアルタイムで一括（1回のみ・既定オフ）",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "jindex_enabled",
    },
    # ODX（大阪デジタルエクスチェンジ・PTS）日報。公式配布Excelを一覧API経由で直DL。既定オフ
    "odx": {
        "label": "ODX 日報", "desc": "ODX(PTS)の日報・信用残・品貸料を公式配布から直DL（既定オフ）",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "odx_enabled",
    },
    "merge": {
        "label": "横結合マスター", "desc": "証券コードで全データを1枚に（最新値）",
        "tickers": False, "engine": "local", "period": False, "sec_per_item": 0,
    },
    "merge_ts": {
        "label": "時系列マスター", "desc": "証券コード×日付で株価・信用残・指標を並べる",
        "tickers": False, "engine": "local", "period": True, "sec_per_item": 0,
    },
    "merge_margin": {
        "label": "信用残まとめ", "desc": "全ソースの信用残を証券コードで1枚に（Yahoo/JPX/日証金/ODX）",
        "tickers": False, "engine": "local", "period": False, "sec_per_item": 0,
    },
    "merge_pts": {
        "label": "PTSまとめ", "desc": "各PTSの取得データを証券コードで1枚に（Japannext/ODX/JapanAlternativeX）",
        "tickers": False, "engine": "local", "period": False, "sec_per_item": 0,
    },
    # 日付指定ダウンロード：JPX配布ファイル目録(core/data/jpx_catalog.csv)を索引に、
    # ほしい日付・範囲・種類を選んで実在ファイルを直DLする。専用ページ /catalog から使う
    "catalog": {
        "label": "日付指定DL", "desc": "JPX配布ファイル目録から日付・種類を選んで直DL",
        "tickers": False, "engine": "catalog", "period": False, "sec_per_item": 0,
    },
    # JapanAlternativeX（PTS）。既定オフ＝設定 jax_enabled がオンの時だけ表示・実行する
    "jax": {
        "label": "JapanAlternativeX", "desc": "PTS昼/夜の気配（既定オフ・実証前）",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "jax_enabled",
    },
    # Japannext 詳細。公式配布のCSV/JSON/信用残高xlsxを網羅取得。既定オフ
    "jpts": {
        "label": "Japannext 詳細", "desc": "Japannext公式のCSV/JSON/信用残高xlsxを網羅取得（既定オフ）",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "jpts_enabled",
    },
    # 地方取引所（福証・札証）。日報PDF・空売り規制・月次相場表などを直DL。既定オフ
    "regional": {
        "label": "地方取引所", "desc": "福証・札証・名証の日報/空売り/相場表を直DL（PDFは自動表化・既定オフ）",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "regional_enabled",
    },
    "pricerange": {
        "label": "値幅制限", "desc": "東証の公式ルール表から制限値幅・ストップ高安を計算（ネット不要・既定オフ）",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "pricerange_enabled",
    },
    "exstats": {
        "label": "取引所HTML統計", "desc": "5取引所（東京・名古屋・大阪・札幌・福岡）の公式HTMLページから表を総取り（静的→JS描画・既定オフ）",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "exstats_enabled",
    },
    "features": {
        "label": "特徴量生成", "desc": "DBの株価から調整後終値・多期間リターン・ボラ等を自前計算しAutoML用の表を出力（ネット不要・既定オフ）",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "features_enabled",
    },
    "sitescan": {
        "label": "サイト調査", "desc": "取引所サイト(既定:福証)を巡回し配布データファイルを自動発見・一覧化（既定オフ）",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "sitescan_enabled",
    },
    "jpxnews": {
        "label": "JPXニュース", "desc": "JPX公式のお知らせ(JSON)を月別に取得して1枚にまとめる（既定オフ）",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "jpxnews_enabled",
    },
    "offexch": {
        "label": "立会外取引", "desc": "JSDAの立会外取引 月間報告を全時間帯スイープで取得（公式・既定オフ）",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "offexch_enabled",
    },
    # TDnet（適時開示情報閲覧サービス）。日付指定で適時開示一覧を取得。既定オフ
    "tdnet": {
        "label": "TDnet 適時開示",
        "desc": "TDnet(適時開示情報閲覧サービス)の開示一覧を取得。tdnet_dateで日付指定(YYYYMMDD)、tdnet_dl_pdfでPDFも保存(既定オフ)",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "tdnet_enabled",
    },
    # JPX 規則改正 新旧対照表。概要PDF + 新旧対照表PDFを収集・DL。既定オフ
    "jpx_rules": {
        "label": "JPX 規則改正",
        "desc": "JPX規則改正の新旧対照表(概要PDF+新旧対照表PDF)を4組織タブから収集・DL。jpxrules_tabsでタブ絞り込み可(既定オフ)",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "jpx_rules_enabled",
    },
    # lexis-asone JPX 定款等諸規則。規則文書カタログを収集。既定オフ
    "jpx_regs": {
        "label": "JPX 諸規則",
        "desc": "lexis-asone上のJPX定款等諸規則(東証93件+大証29件)の規則文書カタログを収集。jpxregs_dl_htmlで個別HTML保存可(既定オフ)",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "jpx_regs_enabled",
    },
    # JPX 上場会社詳細（JJK010030）。銘柄コード別に基本情報・適時開示・法定開示を収集。既定オフ
    "jpxdetail": {
        "label": "JPX 上場会社詳細",
        "desc": "JPX公式(JJK010030)から銘柄コード別に基本情報・適時開示一覧・法定開示一覧・開示ファイルURLを取得。要・証券コード(既定オフ)",
        "tickers": True, "engine": "bulk", "period": False, "sec_per_item": 6.0,
        "gate": "jpxdetail_enabled",
    },
}

BROWSER_MODES = [k for k, v in MODES.items() if v["engine"] == "browser"]
BULK_MODES = [k for k, v in MODES.items() if v["engine"] != "browser"]

# ── 取得項目の定義（実装済みのものだけを載せる）──────────────────────────
COLUMNS_DAILY = [
    "証券コード", "銘柄名", "日付", "始値", "高値", "安値", "終値",
    "出来高", "調整後終値", "前日比", "前日比率",
    "PER", "PBR", "配当利回り", "信用倍率", "時価総額",
    "ROE", "自己資本比率", "発行済株式数", "単元株数", "年初来高値", "年初来安値",
    "市場区分", "33業種", "17業種", "規模区分",
]
COLUMNS_PRICE_HISTORY = [
    "証券コード", "日付", "始値", "高値", "安値", "終値", "出来高", "調整後終値",
]
COLUMNS_MARGIN_HISTORY = [
    "証券コード", "日付", "信用売残", "信用買残", "売残前週比", "買残前週比", "信用倍率",
]
# PTSは基準値段（前日終値）が配布されないため、騰落率は「始値比」で算出する
COLUMNS_PTS = [
    "証券コード", "銘柄名", "始値", "高値", "安値", "現在値",
    "始値比", "始値比(%)", "出来高", "売買単位",
]

DEFAULT_SETTINGS = {
    "sleep_min": 2.0,
    "sleep_max": 4.0,
    "bulk_every": 50,
    "bulk_sleep": 30,
    "headless": True,
    "incremental": True,       # 理念4：DBにある日付はスキップ
    "waf_retry": 2,            # アクセス制限時の自動リトライ回数
    "fail_streak": 10,         # 連続失敗がこの数に達したら打ち切る（0で無効）
    "freshness_skip": True,    # 最新分を持っている銘柄はアクセスせずにスキップ（理念1・4）
    "skip_fetched": False,     # 本日すでに取得済みの一括データは再取得しない（重複スキップ）
    "recycle_every": 50,       # 何銘柄ごとにブラウザを作り直すか（メモリ解放。0で無効）
    "wait_timeout_ms": 8000,   # 表が出るまで待つ上限（ミリ秒）
    "wait_switch_after": 5,    # 表待ちが何回続けてタイムアウトしたら固定待機に切り替えるか
    "extract_switch_after": 3, # 抽出方式が何回続けて失敗したら次の方式を優先するか
    "max_pages": 60,
    "daily_split_xlsx": False,  # 最新データのExcelを「基本・指標」と「株価」に分ける
    "export_format": "xlsx",   # xlsx / csv / parquet
    "job_ttl_hours": 24,
    # 市場休業日。"2026-01-01" 形式。土日は自動で除外されるので祝日だけ入れる。
    # 正確な一覧は JPX のカレンダーで確認して追記する。
    "holidays": ["2026-09-21", "2026-09-22", "2026-09-23"],
    "jlist_monthly_enabled": False,
    "jlist_monthly_day": 1,      # この日以降の最初の稼働中の営業日（JST）
    "schedule": ["15:20", "16:50"],
    "schedule_modes": ["taisyaku", "jpx"],
    # 自動トリガー（アプリ内スケジューラ。python app.py を起動したままで動く）
    "trigger_enabled": False,          # 常時オン/オフ
    "trigger_times": ["08:45"],        # 実行時刻（24時間表記 HH:MM。複数可）
    "trigger_mode": "batch",           # 実行するモード（既定は一括抽出）
    "trigger_holiday_skip": True,      # 土日・休業日(holidays)はスキップ
    # JPXクオート一括（jquote モード）
    "jquote_maxdisp": 25,      # 1ページの件数。25超を受け付けるかは未確認（既定は実績値25）
    "jquote_max_pages": 300,   # 取得ページ数の上限（暴走よけ。全銘柄で約179ページ）
    # JPX一括DLの任意項目（旧・一本化済みの信用取引現在高 一般制度別/週次）。既定オフ
    "jpx_optional": False,
    # JapanAlternativeX（PTS）モードの有効化。既定オフ＝ボタン非表示・実行不可
    "jax_enabled": False,
    # JPX指数値（jindex モード）の有効化。既定オフ＝ボタン非表示・実行不可
    "jindex_enabled": False,
    # JPX先物（jfut モード）の有効化。既定オフ＝ボタン非表示・実行不可
    "jfut_enabled": False,
    # ODX日報（odx モード）の有効化。既定オフ＝ボタン非表示・実行不可
    "odx_enabled": False,
    # Japannext 詳細（jpts モード）の有効化。既定オフ＝ボタン非表示・実行不可
    "jpts_enabled": False,
    # 地方取引所（regional モード）の有効化。既定オフ＝ボタン非表示・実行不可
    "regional_enabled": False,
    # 値幅制限（pricerange モード）の有効化。既定オフ＝ボタン非表示・実行不可
    "pricerange_enabled": False,
    "price_limit_auto_news": False,       # JPXニュースRSSから対応形式の告示を確認
    "price_limit_eligibility_path": "",   # 正規化した内国株の該当履歴CSV（任意）
    "price_limit_notices_path": "",       # 確認済みのJPX告示値CSV（任意）
    # 取引所HTML統計（exstats モード）の有効化。既定オフ＝ボタン非表示・実行不可
    "exstats_enabled": False,
    # 特徴量生成（features モード）の有効化。既定オフ＝ボタン非表示・実行不可
    "features_enabled": False,
    # Yahoo系3モード（daily/price_history/margin_history）の有効化。既定オフ＝非表示・実行不可
    # （SPA化で不安定。株価はファイル取り込みで補える）
    "yahoo_enabled": False,
    # サイト調査（sitescan モード）の有効化。既定オフ＝非表示・実行不可
    "sitescan_enabled": False,
    # JPXニュース（jpxnews モード）の有効化。既定オフ＝非表示・実行不可
    "jpxnews_enabled": False,
    # 立会外取引（offexch モード）の有効化。既定オフ＝非表示・実行不可
    "offexch_enabled": False,
    # TDnet 適時開示（tdnet モード）の有効化。既定オフ＝非表示・実行不可
    "tdnet_enabled": False,
    # JPX 規則改正（jpx_rules モード）の有効化。既定オフ＝非表示・実行不可
    "jpx_rules_enabled": False,
    # JPX 諸規則（jpx_regs モード）の有効化。既定オフ＝非表示・実行不可
    "jpx_regs_enabled": False,
    # JPX 上場会社詳細（jpxdetail モード）の有効化。既定オフ＝非表示・実行不可
    "jpxdetail_enabled": False,
    # JPXで追加取得する配布ファイル。[["シート名","ページURL","ファイル名パターン"], …]
    # 例 [["立会外分売_旧","https://www.jpx.co.jp/…/index.html","\\d{8}.*\\.xlsx?$"]]
    "jpx_extra_files": [],
    # JPXで追加取得するHTML表。[["シート名","ページURL"], …]
    "jpx_extra_html": [],
    # JS描画のJPXページをヘッドレスブラウザ(Playwright)で取得する（売買代金ランキング等）
    "jpx_browser_pages": True,
    # ブラウザ描画で追加取得するJSページ。[["シート名","ページURL"], …]
    "jpx_extra_js": [],
    # ODXで追加取得する contents/file（Fコード）。例 [["F4000","〇〇"]]。組み込み分に追加される
    "odx_file_codes": [],
    # ODXで追加取得する contents/table（Tコード）。例 [["T4030","信用銘柄一覧"]]
    "odx_table_codes": [],
    "custom_sources": [],
    # 日付指定ダウンロード（catalog モード）の既定条件。/catalog の操作で上書きされる
    "catalog_from": "",              # 取得開始日(YYYY-MM-DD)。空なら全期間
    "catalog_to": "",                # 取得終了日(YYYY-MM-DD)
    "catalog_query": "",             # 内容説明・ファイル名の部分一致フィルタ
    "catalog_categories": [],        # 取得する分類（空＝全分類）
    "catalog_construct": False,      # 目録に無い日付もフォルダ一定の種類だけ試行する
    # ダウンロードしたPDFを自動でスプレッドシート(xlsx)に変換して隣に保存する（日付指定DL）
    "pdf_autoconvert": True,
    # イベント駆動アラート（規格書2.5）。理念5の例外＝URL設定かつ有効時だけ外部送信する
    "alert_enabled": False,              # 既定オフ＝一切送信しない（該当はログには残す）
    "alert_webhook": "",                 # Slack互換 Incoming Webhook URL
    "alert_rules": [                     # 取得結果が該当したら通知するルール
        {"sheet": "空売り規制_トリガー抵触", "label": "空売り規制トリガー抵触",
         "op": "count>=", "value": 1},
        {"sheet": "信用規制銘柄", "label": "信用規制銘柄", "op": "count>=", "value": 1},
        {"sheet": "売買停止情報", "label": "売買停止", "op": "count>=", "value": 1},
        {"sheet": "注意喚起情報", "label": "注意喚起", "op": "count>=", "value": 1},
    ],
    # JPXの更新見張り（規格書2.7）。サイト更新情報を定期的に読み、更新された項目だけ取り直す
    "watch_enabled": False,              # 既定オフ。オンにするとアプリ起動中だけ動く
    "watch_interval_min": 20,            # 見に行く間隔（分）。10分より短くはならない
    "watch_url": "",                     # 空なら core/watch.py の既定（JPXサイト更新情報RSS）。別URL/HTMLページも可
    "watch_autorun": True,               # 当たった更新のモードを自動実行する（オフなら記録だけ）
    # Alpha Vantage API（モード alphav）
    "alphavantage_api_key": "",          # APIキー（利用者のアカウント）。空なら alphav モードは案内のみ返す
    "alphav_requests": "",               # 行区切りで「ラベル=function=XXX&...」。例は core/alphav.py 参照
    # Massive REST API（モード massive）
    "massive_api_key": "",               # APIキー。空なら massive モードは案内のみ返す
    "massive_requests": "",              # 行区切りで「ラベル=path=/vN/...?a=1&b=2」。例は core/massive.py 参照
    "massive_pages_max": 1,              # 1リクエスト当たりの next_url 追跡の上限（既定1＝追わない）
    "massive_auth_mode": "header",       # 認証方法：header(既定・URLにキーを残さない) / query
}


def load_settings():
    cfg = dict(DEFAULT_SETTINGS)
    if os.path.exists(CFG_PATH):
        try:
            with open(CFG_PATH, "r", encoding="utf-8") as f:
                cfg.update(json.load(f) or {})
        except (json.JSONDecodeError, OSError):
            pass
    return cfg


def save_settings(patch):
    cfg = load_settings()
    cfg.update({k: v for k, v in (patch or {}).items() if k in DEFAULT_SETTINGS})
    with open(CFG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    return cfg

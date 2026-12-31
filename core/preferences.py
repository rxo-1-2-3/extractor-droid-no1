"""Settings form schema, validation and safe values for client-side rendering."""

import math
import re
from datetime import date

from .settings import DEFAULT_SETTINGS, MODES, SLEEP_FLOOR

LAYOUTS = {
    "top": "上部メニュー型", "left": "左サイドバー型", "right": "右サイドバー型",
    "dashboard": "ダッシュボード型", "compact": "コンパクト型", "focus": "全画面集中型",
}
# 共通ヘッダーのツールタブ。並び順（ui_tab_order）と非表示（ui_hidden_tabs）の対象。
# ここに無いページはタブに出ないので、ページを足したらここにも足す。
TABS = {
    "extract": "一括抽出", "catalog": "日付指定DL", "sources": "データソース一覧",
    "convert": "PDF解析変換", "combine": "シート結合", "assoc": "3色連想",
    "viz": "自動グラフ", "ml": "AutoML", "ledger": "予想台帳",
    "tradingview": "TradingView",
    "explore": "データ目録", "stock": "銘柄ステータス", "market": "市場データ225",
    "screener": "スクリーナー", "watchlist": "ウォッチリスト", "health": "データ健康診断",
    "backtest": "バックテスト", "scrapetest": "スクレイプテスト",
    "operations": "データの状態", "technical": "テクニカル分析", "fibonacci": "フィボナッチ",
}
# ナビの束ね方。「何をしたいか」で5つに分け、常に見える行き先を減らす。
# 1つの行き先＝1つの仕事。ここを直せばヘッダーの構成が変わる。
#   確かめる … 取得・検品／健康診断／エラーURL は目的が同じなので
#              「データの状態」1つにまとめ、中でサブタブ切り替えにしている。
TAB_GROUPS = {
    "集める":   ["extract", "tradingview", "catalog", "sources", "market", "scrapetest"],
    "確かめる": ["operations", "explore", "stock"],
    "探す":     ["screener", "watchlist"],
    "調べる":   ["technical", "fibonacci", "backtest", "viz", "assoc", "ml"],
    "加工する": ["convert", "combine", "ledger"],
}
# サブタブでまとめたページ（ヘッダーには親だけ出すが、開いているときは親を強調する）
TAB_ALIASES = {"health": "operations", "errors": "operations", "watchlog": "operations",
               "sourceledger": "operations", "fetchresults": "operations"}

# タブのキー → 実際のURL
TAB_LINKS = {
    "extract": "/extract", "catalog": "/catalog-dl", "sources": "/sources-dl",
    "convert": "/convert-dl", "combine": "/combine-dl", "assoc": "/assoc-dl",
    "viz": "/viz-dl", "ml": "/ml-dl", "ledger": "/ledger-dl",
    "tradingview": "/tradingview",
    "explore": "/explore", "stock": "/stock", "market": "/market",
    "screener": "/screener", "watchlist": "/watchlist", "health": "/health",
    "backtest": "/backtest", "scrapetest": "/scrape-test",
    "operations": "/operations", "technical": "/technical", "fibonacci": "/fibonacci",
}
SECRETS = frozenset({
    "jquants_refresh_token", "jquants_mailaddress", "jquants_password",
    "alphavantage_api_key", "massive_api_key", "dow_cookie", "alert_webhook",
    "edinet_api_key", "estat_app_id",
})
CHOICES = {
    "ui_layout": LAYOUTS,
    "ui_start": {"suite": "統合ポータル", **TABS},
    "ui_theme": {"dark": "ダーク", "light": "ライト", "midnight": "ミッドナイト",
                 "black": "ブラック", "custom": "カスタム"},
    "ui_palette": {"gold": "ゴールド", "emerald": "エメラルド", "crimson": "クリムゾン",
                   "navy": "ネイビー", "cyber": "シアン"},
    "ui_font": {"system": "標準", "serif": "明朝", "mono": "等幅"},
    "guide_mode": {"open": "開いた状態で出す", "closed": "折りたたんで出す（既定）",
                   "off": "出さない"},
    "ui_art": {"auto": "ページごとに変える", "aurora": "オーロラ", "particles": "粒子",
               "waves": "波紋", "nebula": "星雲", "crystals": "結晶",
               "constellation": "星座", "plasma": "プラズマ", "flowfield": "流れ場",
               "none": "なし（背景を使わない）"},
    "export_format": {k: label for k, label in
                      [("xlsx", "Excel"), ("csv", "CSV"), ("json", "JSON"), ("parquet", "Parquet")]},
    "gmode": {"append": "追記", "replace": "置換"},
    "fibo_timeframe": {"intraday": "当日", "month": "1か月", "year": "1年"},
    "dow_index": {"dow": "DJI", "dow_tr": "DJITR", "dow_ntr": "DJINR", "sp500": "S&P 500"},
    "ychart_range": {key: key for key in ("6mo", "1y", "2y", "5y", "max")},
    "jpxquote_range": {"all": "取得できる日付のすべて", "range": "ほしい日付（範囲で指定）",
                       "latest": "現在の最新データだけ"},
    "massive_auth_mode": {"header": "Bearer ヘッダー", "query": "クエリパラメーター"},
    "trigger_mode": {k: v["label"] for k, v in MODES.items() if not v["tickers"] and k != "catalog"},
    "weekly_holiday": {"shift": "次の営業日にずらす（おすすめ）",
                       "skip": "その週は見送る", "run": "休業日でも実行する"},
}
LABELS = {
    # 株券等貸借：kabutaiw_weeks は元からラベルが無く、設定画面に
    # キー名がそのまま出ていた
    "kabutaiw_weeks": "株券等貸借：さかのぼる週数",
    "kabutaiw_timeseries": "株券等貸借：時系列（2011年から）も取る",
    "kabutaiw_archives": "株券等貸借：半期アーカイブの本数（1本15〜40MB）",
    "ui_layout": "レイアウト", "ui_start": "「/」を開いたときのページ", "ui_theme": "カラーテーマ",
    "ui_palette": "アクセントの配色", "ui_font": "フォント", "ui_font_size": "文字サイズ（px）",
    "ui_width": "表示幅（%）", "ui_bg": "カスタム背景色", "ui_ink": "カスタム文字色",
    "ui_accent": "カスタムアクセント", "ui_sticky": "ヘッダーを固定する",
    "ui_button_padding": "ボタンの余白（px）", "ui_spacing": "コンテンツの余白（px）",
    "ui_table_spacing": "表の行間（px）", "ui_tab_order": "メニューの並び順",
    "ui_hidden_tabs": "メニューから隠すページ",
    "sleep_min": "待機の下限（秒）", "sleep_max": "待機の上限（秒）",
    "bulk_every": "休憩を挟む間隔（銘柄）", "bulk_sleep": "休憩の長さ（秒）",
    "waf_retry": "アクセス制限時の再試行", "fail_streak": "連続失敗で停止する件数",
    "headless": "取得中のブラウザを非表示にする", "incremental": "取得済み日付をスキップ",
    "freshness_skip": "最新データがある銘柄はスキップ", "skip_fetched": "当日取得済みをスキップ",
    "reuse_raw": "原本を再利用して通信しない（2回目が速い）", "reuse_raw_days": "原本を使う日数（0＝当日のみ）",
    "chunk_rows": "この行数で一旦保存して続ける（0で無効）", "resume_enabled": "途中で止まったら続きから取る",
    "fields": "抽出する項目の選択",
    "formats": "原本の形式での絞り込み",
    "output_prefix": "出力ファイル名の接頭辞", "export_format": "出力形式", "auto_download": "完了時に自動ダウンロード", "desktop_notify": "完了時にデスクトップ通知",
    "gsave": "Googleに送信", "gmode": "Googleへの書き込み方式", "pdf_autoconvert": "PDFを自動でExcelに変換",
    "weekly_enabled": "週次トリガー（曜日を決めて週1回）",
    "weekly_rules": "週次トリガーの予定", "weekly_holiday": "週次トリガーが休業日に当たったら",
    "trigger_enabled": "自動トリガー", "trigger_mode": "自動取得のモード", "trigger_times": "実行時刻",
    "trigger_holiday_skip": "休業日は実行しない", "holidays": "追加休業日",
    "trigger_plan": "時刻ごとのモード",
    "autoget_enabled": "更新されたら自動で抽出する",
    "autoget_interval_min": "更新を見に行く間隔（分）",
    "autoget_codes": "自動抽出で使う証券コード",
    "stale_retry_enabled": "更新されていなかったら取り直す",
    "stale_retry_min": "取り直す間隔（分）",
    "jpts_wait_until": "Japannext 前営業日分を待つ締め切り（HH:MM）",
    "jpts_wait_every_min": "Japannext 前営業日分を取り直す間隔（分）",
    "manifest_enabled": "取得記録（output/manifest）を残す",
    "manifest_hash_enabled": "取得記録の全ファイルに照合用の値（sha256）を付ける",
    "run_ticket_enabled": "統合運転の間は、予約の取得を見送る",
    "fetch_lock_enabled": "取得を1度に1つにする（画面とコマンドの両方）",
    "tne_enabled": "T_N_E に保存する（原本と加工）", "tne_root": "T_N_E の場所（空＝デスクトップの T_N_E）",
    "alert_enabled": "条件に一致したらWebhookへ通知", "alert_webhook": "通知のWebhook URL",
    "alert_rules": "通知条件", "watch_enabled": "JPXの更新監視", "watch_interval_min": "監視間隔（分）",
    "watch_url": "監視するRSSまたは公開ページ", "watch_autorun": "更新時に再取得",
    "jpxdata_catalog_path": "JPxData 銘柄情報カタログの保存JSONパス",
    "custom_sources": "任意URLの取得先", "fibo_sources": "フィボナッチの保存JSON（複数）",
    "fibo_json_path": "フィボナッチの保存JSON（単一）", "fibo_timeframe": "スイング範囲",
    "fibo_tolerance": "許容幅（%）", "fibo_min_range": "最小レンジ（%）", "fibo_ratios": "比率",
    "jquants_refresh_token": "J-Quants リフレッシュトークン", "jquants_mailaddress": "J-Quants メールアドレス",
    "jlist_monthly_enabled": "JPX銘柄マスターを月次更新する", "jlist_monthly_day": "月次更新の開始日",
    "price_limit_auto_news": "JPX公式告示を確認する",
    "price_limit_eligibility_path": "内国株の該当履歴CSV",
    "price_limit_notices_path": "確認済みのJPX告示値CSV",
    "jquants_password": "J-Quants パスワード", "alphavantage_api_key": "Alpha Vantage APIキー",
    "massive_api_key": "Massive APIキー", "dow_cookie": "S&P Global 取得用Cookie",
    "edinet_api_key": "EDINET APIキー", "estat_app_id": "e-Stat アプリケーションID",
    "edinet_days": "EDINET 何日ぶん取るか",
    "estat_queries": "e-Stat 取る統計", "estat_max_pages": "e-Stat 1つの統計の最大ページ数",
    "hyperliquid_watch": "Hyperliquid 見る銘柄", "hyperliquid_interval": "Hyperliquid 足の間隔",
    "hyperliquid_days": "Hyperliquid 足を何日ぶん",
    # ── これまで英語キーのまま出ていた項目 ──────────────────────────────
    "jquote_maxdisp": "JPXクオート 1ページの表示件数",
    "jquote_max_pages": "JPXクオート 取得ページ数の上限",
    "jpx_optional": "JPX一括DLの任意項目も取る",
    "chart_codes": "株探チャートで取る証券コード",
    "tvscan_market": "TradingView 対象市場",
    "tvscan_columns": "TradingView 取得する列",
    "tvscan_limit": "TradingView 取得上限件数",
    "tvfx_pairs": "TradingView 為替の通貨ペア",
    "jpx_extra_files": "JPXで追加取得する配布ファイル",
    "jpx_extra_html": "JPXで追加取得するHTML表",
    "jpx_browser_pages": "JS描画のJPXページも取る",
    "jpx_extra_js": "ブラウザ描画で追加取得するページ",
    "odx_file_codes": "ODX 追加するファイル番号（Fコード）",
    "odx_table_codes": "ODX 追加する表番号（Tコード）",
    "catalog_from": "日付指定DL 取得開始日",
    "catalog_to": "日付指定DL 取得終了日",
    "catalog_query": "日付指定DL 絞り込みの語",
    "catalog_categories": "日付指定DL 取得する分類",
    "catalog_construct": "目録に無い日付も試す",
    "dow_enabled": "ダウ平均の取得を使う",
    "dow_index": "ダウ平均 取得する指数",
    "ychart_range": "yChart 取得する期間",
    "jpxquote_tv_first": "ストップ予想の株価を TradingView で先に取る",
    "jpxquote_range": "JPX株価情報 日足の日付",
    "jpxquote_from": "JPX株価情報 ほしい日付（開始）",
    "jpxquote_to": "JPX株価情報 ほしい日付（終了）",
    "gspread_key": "Googleスプレッドシートのキー",
    "gsheet_name": "書き込み先のシート名",
    "recycle_every": "ブラウザを作り直す間隔（銘柄）",
    "wait_timeout_ms": "表が出るまで待つ上限（ミリ秒）",
    "wait_switch_after": "固定待機へ切り替える連続回数",
    "extract_switch_after": "抽出方式を変える連続失敗回数",
    "max_pages": "1モードあたりの最大ページ数",
    "job_ttl_hours": "ジョブ履歴を保つ時間",
    "max_upload_mb": "アップロードの上限（MB）",
    "schedule": "予約実行の時刻", "schedule_modes": "予約実行するモード",
    "alphav_requests": "Alpha Vantage のリクエスト",
    "massive_requests": "Massive のリクエスト",
    "massive_auth_mode": "Massive の認証方式",
    "massive_pages_max": "Massive のページ送り上限",
    # ── 画面まわりの追加設定 ────────────────────────────────────────
    "ui_art": "背景のアート", "ui_sound": "操作音を鳴らす",
    "manual_width": "取説の本文幅（px）", "manual_font_size": "取説の文字サイズ（px）",
    "manual_line_height": "取説の行間", "manual_toc": "取説に目次を出す",
    "guide_mode": "各ページの「使い方」の出し方",
    "ticker_enabled": "JPX新着を流す",
    "ticker_size": "JPX新着の文字サイズ（px）",
    "ticker_speed": "JPX新着の流れる速さ（秒）",
    "custom_feeds": "追加するRSS",
    "change_alert_rules": "値の変化で知らせる条件",
    "change_alert_after_job": "取得のたびに変化を見る",
}

# 各項目が何をするものかの説明。設定画面でラベルの下に出す。
HELP = {
    "autoget_enabled": "「ストップ高ストップ安予想 一覧」の取得先を順に見て、前と変わっていたら、その取得先だけを取ります。"
                       "取引時間中ずっと動く値（PTS・TradingView・JPX株価情報など）は、決まった時刻に取ります。"
                       "このツールを起動している間だけ動きます。",
    "autoget_interval_min": "10分より短くはなりません（相手のサーバーに負担をかけないため）。",
    "stale_retry_enabled": "「ストップ高ストップ安予想 一覧」のボタンと自動抽出で取ったものが、まだ前の日の中身だったとき、"
                           "新しい中身が出るまで、そのファイルだけを取り直します。その日のうちだけ続け、40回でやめます。",
    "stale_retry_min": "10分より短くはなりません（相手のサーバーに負担をかけないため）。",
    "autoget_codes": "JPX株価情報・JPX銘柄詳細を自動で取る銘柄です。一括抽出の画面の"
                     "「いまの証券コード欄を自動抽出に使う」で入れられます。空ならこの2つは取りません。",
    "trigger_plan": "時刻ごとに別のモードを自動で動かします。"
                    '[["05:30", "batch_stop_pre"], ["17:30", "batch_stop"]] のように書きます'
                    "（ストップ高安予想の推奨。大引け後に重い取得、翌朝に夜間PTSなどの取り直し）。"
                    "上の「実行時刻」と同じ時刻があるときはこちらが優先されます。",
    "jpts_wait_until": "一括「ストップ予想 予想直前」で、Japannext の FSA四本値（夜・昼）の"
                       "前営業日分が出るまで待つ締め切りです。夜の分は翌日の未明以降に出るため、"
                       "早く取ると前々営業日の分になります。空にすると待ちません。",
    "jpts_wait_every_min": "前営業日分を待つ間、何分おきに取り直すかです（2分より短くはなりません）。",
    "run_ticket_enabled": "統合コントローラーが T_N_E/連携/運転の札.json を置いている間（今日の日付で期限内）、"
                          "時刻の自動取得・見張り・更新待ちの取り直しを見送ります。札が無い日は今までどおり動きます。"
                          "札が壊れているときも見送って知らせます。画面とコマンドからの取得は止めません。",
    "fetch_lock_enabled": "オンにすると、画面で取得中にコマンド（cli.py）から始めたり、その逆をしたりしても、"
                          "2つ目は始めずに理由を出して終わります（コマンドの終了コードは3）。"
                          "同じ取得先に2つ同時につながないためです。オフにすると、画面の中だけを確かめます。",
    "tne_enabled": "T_N_E のフォルダがあるとき、抽出したままの原本を T_N_E/抽出ロイド君out/Raw/<日付>原本 に、"
                   "output に入る表（Excel など）を T_N_E/抽出ロイド君out/Raw/<日付>加工 に置きます。"
                   "output の中身は今までどおり残ります。T_N_E が無ければ何もしません（「セット」で作れます）。",
    "tne_root": "T_N_E を別の場所にしたいときだけ書きます（例 D:/T_N_E）。空ならデスクトップの T_N_E です。"
                "3つのツール（抽出ロイド君・仲良し君・erume）で同じ場所にそろえてください。",
    "manifest_hash_enabled": "取得が終わるときに、取得記録に載る各ファイルの sha256 を計算して書きます。"
                             "受け取った側が、途中で壊れたり入れ替わったりしていないかを確かめるためのものです。"
                             "オフにすると、原本だけに付きます（前の動き）。",
    "manifest_enabled": "実行ごとに、保存したファイルの一覧を output/manifest/ に JSON で残します。"
                        "予想側（仲良し君）はこれを読んで予想日のフォルダにファイルを集めます。",
    "kabutaiw_weeks": "日本証券業協会の株券等貸借取引状況（週間）を、直近何週分取るかです。"
                      "1週あたり3ファイル（集計表・銘柄別の新規成約高・銘柄別の週末残高）で、"
                      "銘柄別は約8,600行あります。過去をまとめて取るときだけ増やしてください。",
    "output_prefix": "出力ファイル名の先頭に付く名前です。空のままなら「抽出roid君1号」。"
                     "アプリ名と同じ「抽出ロイド君1号」にしたいときはそう入れてください。"
                     "既に出力したファイルの名前は変わりません。",
    "reuse_raw": "抽出した生データ（output/raw）は毎回そのまま残しています。同じ日に同じものを"
                 "取り直すとき、残っている原本を読んで通信しません。相手サーバーへの負荷が"
                 "ゼロになり、2回目の実行がほぼ待ち時間なしで終わります。"
                 "待機時間の下限（1.5秒）は一切変えません。",
    "reuse_raw_days": "何日前までの原本を使うかです。0なら当日ぶんだけ。"
                      "1以上にすると前日以前の原本も使うので、その日からの値動きは反映されません。"
                      "過去分の日足をもう一度並べ直したいときだけ伸ばしてください。",
    "chunk_rows": "全銘柄×過去全期間のように行数が多いとき、この行数に達した時点で"
                  "いったんファイルに保存し、メモリを空にして続きを取ります。"
                  "Excelの1シート上限は1,048,576行です。0にすると分割しません。",
    "weekly_enabled": "曜日を決めて週1回だけ実行します。毎日の自動トリガーとは別で、"
                      "両方いっしょに使えます。週1回しか公表されないもの"
                      "（株券等貸借の週間など）に使ってください。",
    "weekly_rules": "予定の一覧です。[[\"曜日\",\"時刻\",\"モード\"], …] の形で、"
                    "例 [[\"木\",\"09:00\",\"kabutaiw\"]]。"
                    "画面「自動トリガー」から足すほうが簡単です。",
    "weekly_holiday": "指定した曜日が土日や休業日に当たったときの動きです。"
                      "週1回しか出ないものは見送るとその週が丸ごと抜けるので、"
                      "既定は次の営業日にずらします。",
    "resume_enabled": "途中で止まった（停止・エラー・パソコンを閉じた）とき、どこまで取ったかを"
                      "記録しておき、次に同じ条件で動かすと済みの銘柄を飛ばして続きから取ります。"
                      "条件（銘柄・日付の絞り込み・項目の選択）を変えると最初から取り直します。",
    "jquote_maxdisp": "JPXのクオート一覧を1ページあたり何件で読むか。既定の25は実績のある値で、"
                      "増やして受け付けるかは未確認です。",
    "jquote_max_pages": "何ページまで読んだら打ち切るか。暴走よけです。全銘柄でおよそ179ページになります。",
    "jpx_optional": "JPX一括DLで、既に一本化された旧い項目（信用取引現在高の一般制度別・週次）も取ります。"
                    "ふだんは不要です。",
    "chart_codes": "株探のチャートAPIで取りにいく証券コード。カンマ区切りで書きます。例 7203,6758",
    "tvscan_market": "TradingViewのスクリーナーで見る市場。japan、america など、"
                     "scanner.tradingview.com の市場スラッグを入れます。",
    "tvscan_columns": "取得する列をカンマ区切りで指定します。空なら既定の列。"
                      "列名はTradingViewのスクリーナーの呼び名に合わせます。",
    "tvscan_limit": "何件まで取るか。0 で全件（上限1万件）。",
    "jpx_extra_files": "JPXのページから追加で落としたい配布ファイル。"
                       '[["シート名","ページURL","ファイル名の形"], …] の形で書きます。',
    "jpx_extra_html": "JPXのページに表として載っているものを追加で取ります。"
                      '[["シート名","ページURL"], …] の形です。',
    "jpx_browser_pages": "JavaScriptで描かれるJPXのページ（売買代金ランキングなど）を、"
                         "ブラウザを起動して取ります。切ると取れない表があります。",
    "jpx_extra_js": "ブラウザ描画で追加取得したいページ。[[\"シート名\",\"ページURL\"], …] の形です。",
    "odx_file_codes": "ODX日報で追加したい contents/file のFコード。"
                      '[["F4000","名前"], …] の形。組み込み分に足されます。',
    "odx_table_codes": "ODX日報で追加したい contents/table のTコード。"
                       '[["T4030","信用銘柄一覧"], …] の形です。',
    "custom_sources": "好きなURLの表を取り込みます。データソース一覧の画面に並びます。",
    "catalog_from": "日付指定ダウンロードの既定の開始日（YYYY-MM-DD）。空なら全期間です。"
                    "画面で操作すると上書きされます。",
    "catalog_to": "日付指定ダウンロードの既定の終了日（YYYY-MM-DD）。画面で操作すると上書きされます。",
    "catalog_query": "内容説明やファイル名に、この語が含まれるものだけに絞ります。",
    "catalog_categories": "取得する分類を配列で指定します。空なら全分類が対象です。",
    "catalog_construct": "目録に載っていない日付でも、フォルダの形が一定の種類だけURLを組み立てて試します。"
                         "外れることがあります。",
    "dow_enabled": "ダウ平均（dowモード）を使えるようにします。切ると画面にボタンが出ません。",
    # ── 画面に説明が無かったもの（2026-12 の棚卸しで補った） ──────────────
    "headless": "ブラウザを画面に出さずに動かします。切ると実際の画面が開くので、"
                "うまく取れないときに何が起きているかを目で見られます。",
    "incremental": "前回より後のぶんだけ取りに行きます。切ると毎回すべて取り直すので、"
                   "相手への負荷も時間も増えます。",
    "kabutaiw_enabled": "日本証券業協会の「株券等貸借取引状況（週間）」を使えるようにします。"
                        "公表は金曜締めで翌週木曜ごろなので、自動で回すなら週次トリガーで"
                        "木曜以降に置いてください。",
    "feedfind_enabled": "団体のサイトを巡ってRSSの配信元を探すモードを使えるようにします。"
                        "1サイトにつき最大6回まで、1.5秒ずつ空けて試します。",
    "jpxref_enabled": "制度・開示資料の掲載場所を控えるモード（参照資料）を使えるようにします。"
                      "ファイルの中身ではなく「どこにあるか」の記録です。",
    "kabutan_enabled": "株探から銘柄情報を取るモードを使えるようにします。",
    "karauri_enabled": "karauri.net の機関別空売りを使えるようにします。"
                       "遅れて公開される値だけで、いまの残高ではありません。",
    "jasdec_fol_enabled": "証券保管振替機構(JASDEC)の外国人保有制限銘柄を使えるようにします。"
                          "放送・航空・通信など、法律で外国人の持ち分に上限がある銘柄です。",
    "alphav_enabled": "Alpha Vantage のAPIを使えるようにします。"
                      "別途 alphavantage_api_key が要ります。",
    "massive_enabled": "Massive のAPIを使えるようにします。別途 massive_api_key が要ります。",
    "tvscan_enabled": "TradingViewのスクリーナーを使えるようにします。",
    "tvfx_enabled": "TradingViewから為替（ドル円など）の値を取るモードを使えるようにします。"
                    "株のスクリーナーとは別のファイルに出します。",
    "tvall_enabled": "TradingView 全ジャンルを、一括抽出の画面のボタンにも出します。"
                     "内容は「TradingView」の画面で選びます。その画面はここがオフでも使えます。",
    "tvfx_pairs": "取る通貨ペアをカンマ区切りで。USDJPY・USD/JPY・ドル円 のどれでも書けます。",
    "edinet_enabled": "金融庁EDINETの書類一覧（大量保有・TOB・自社株買いなど）を使えるようにします。"
                      "別途 edinet_api_key が要ります（EDINET の API 利用登録で無料）。",
    "edinet_api_key": "EDINET の API 利用登録で取れるキー（無料）。ログ・取得記録には残しません。",
    "edinet_days": "今日を含めて何日ぶんの書類一覧を取るか。休日を挟んでも取りこぼさないよう既定は3日。",
    "estat_enabled": "e-Stat（政府統計の総合窓口）のAPIを使えるようにします。"
                     "別途 estat_app_id が要ります（e-Stat の API 利用登録で無料）。",
    "estat_app_id": "e-Stat の API 利用登録で取れるアプリケーションID（無料）。ログ・取得記録には残しません。",
    "estat_queries": "1行に1つ、`名前=statsDataId=統計表ID&絞り込み…` の形で書きます。"
                     "統計表IDは基準改定で変わります（2025年基準の消費者物価指数は 0004052037）。",
    "estat_max_pages": "1つの統計で何ページまで取るか（1ページ10万件）。超えたら打ち切って記録に残します。",
    "hyperliquid_enabled": "Hyperliquid の公開APIで、夜間・土日も動く無期限先物の値を見ます。"
                           "値を見るだけで、売買はしません。キーは要りません。",
    "hyperliquid_watch": "見る銘柄をカンマ区切りで。株や指数は「作り手:銘柄」（例 xyz:KIOXIA、xyz:JP225）。",
    "hyperliquid_interval": "足の間隔。1m・5m・15m・1h・4h・1d など。",
    "hyperliquid_days": "足を何日ぶん取るか。",
    "tdnet_enabled": "TDnetの適時開示を使えるようにします。",
    "jpx_rules_enabled": "JPXの規則改正情報を使えるようにします。",
    "jpx_regs_enabled": "JPXの制度一覧・要綱ページを使えるようにします。",
    "jscc_enabled": "日本証券クリアリング機構(JSCC)の清算・決済統計を使えるようにします。",
    "jpxdetail_enabled": "JPXの上場銘柄詳細ページを銘柄ごとに取ります。"
                         "1銘柄ずつ1.5秒空けるので、全銘柄だとかなり時間がかかります。",
    "jquants_enabled": "J-Quants API を使えるようにします。"
                       "下の3つ（リフレッシュトークン、またはメールと合言葉）が要ります。",
    "jquants_refresh_token": "J-Quants のリフレッシュトークン。これがあればメールと合言葉は要りません。",
    "jquants_mailaddress": "J-Quants に登録したメールアドレス。トークンが空のときに使います。",
    "jquants_password": "J-Quants の合言葉。画面には出さず settings.json にだけ保存します。",
    "ychart_enabled": "Yahooのチャートデータを使えるようにします。",
    "ui_bg": "背景の色。カラーテーマで「カスタム」を選んだときだけ効きます。",
    "ui_ink": "文字の色。カラーテーマで「カスタム」を選んだときだけ効きます。",
    "ui_accent": "ボタンや選択中の印に使う色。",
    "ui_sticky": "画面を下にたどってもヘッダーを上に貼り付けておきます。",
    "ui_button_padding": "ボタンの内側の余白（px）。押しにくいときは増やしてください。",
    "ui_spacing": "部品どうしの間隔（px）。",
    "ui_table_spacing": "表のマス目の内側の余白（px）。行を詰めたいときは減らします。",
    "auto_download": "取得が終わったら、できたファイルを自動で保存します。",
    "desktop_notify": "取得が終わったときにブラウザの通知を出します。"
                      "ブラウザ側で通知を許可しておく必要があります。",
    "gsave": "取得結果をGoogleスプレッドシートにも送ります。"
             "Apps Scriptの配置と GSCRIPT_URL / GSCRIPT_SECRET が要ります。",
    "gmode": "Googleへ送るときの入れ方。append=末尾に足す / replace=入れ替える。",
    "max_upload_mb": "画面から投入できるファイルの上限（MB）。大きくすると重い原本も読めますが、"
                     "そのぶんメモリを使います。",
    "kabutaiw_timeseries": "週次の集計値を1ファイルでまとめた時系列（2011年から約830週）も"
                           "取ります。個別のExcelは直近5か月ぶんしか残らないので、"
                           "それより古い週はこちらにしかありません。1ファイルなので"
                           "通信は1回だけです。",
    "kabutaiw_archives": "過去の銘柄別明細が入った半期ごとのzipを、何本さかのぼるかです。"
                         "1本あたり15〜40MB（古いほど小さい）で、中に週×3種で75ファイル入っています。"
                         "既定は0（取りません）。全31本で約1,300万行あるので、明細は出力のExcelではなく "
                         "data/jsda_lending.sqlite に積みます（全部で約750MB）。"
                         "一度読んだファイルは二度読まず、一度取ったzipは取り直しません。",
    "ewscan_enabled": "保存済みの日足からエリオット波動を判定して、条件に合う銘柄だけを書き出します。"

                      "通信しないので1.5秒の間隔は関係なく、何度でも回せます。"
                      "スコアは形の整い方の目安で、値動きの予想ではありません。",
    "dow_index": "ダウ平均で取る指数。DJI は価格指数、DJITR は配当込み、DJINR は税引後配当込みです。",
    "ychart_range": "yChartで取る期間の長さ。max は取れるだけ全部です。",
    "jpxquote_tv_first": "一括「ストップ予想 大引け後」で、当日の4本値を TradingView から1回で取り、"
                         "TradingView に無い銘柄だけを JPX で取ります。10銘柄を JPX と突き合わせ、合わない日は全銘柄を JPX で取ります。"
                         "日足・信用残・投資指標は、週の最後の営業日に JPX で全銘柄ぶん取ります（その日は約100〜150分）。"
                         "オフにすると、毎日全銘柄を JPX で取ります。",
    "jpxquote_range": "JPX株価情報の「JPX株価_日足」に出す日付です。"
                      "絞り込みは取得したあとで行います。1銘柄1リクエストで日足が全部返る作りなので、"
                      "日付を狭めてもJPXへのリクエスト数は変わりません。"
                      "応答のJSONは全期間ぶん生保存されるので、あとから別の日付がほしくなっても取り直さずに作れます。",
    "jpxquote_from": "「ほしい日付」を選んだときの開始日です。空なら画面の「取得期間」の開始日を使います。",
    "jpxquote_to": "「ほしい日付」を選んだときの終了日です。開始日と同じ日を入れればその1日だけになります。",
    "gspread_key": "【要準備】Apps Scriptを配置し、GSCRIPT_URL と GSCRIPT_SECRET を環境変数に入れてある場合のみ効きます。書き込み先のキー（URLの /d/ と /edit の間）。空ならモードごとにスプレッドシートを作ります。",
    "gsheet_name": "そのスプレッドシートの中の、書き込むシート（タブ）の名前です。",
    "jpxdata_catalog_path": "JPxDataの銘柄情報カタログを保存したJSONの置き場所。"
                            "パソコン内のパスを入れます。通信はしません。",
    "jlist_monthly_enabled": "毎月決めた日に、JPXの銘柄マスター（上場・廃止・市場区分の変更）を"
                             "自動で取り直します。その月にもう成功していれば実行しません。"
                             "アプリを起動している間だけ動きます。",
    "jlist_monthly_day": "月次更新を実行する日（1〜28）。29〜31日は月によって無い日があるため選べません。",
    "price_limit_auto_news": "【要準備】値幅制限モードの実行時に、JPXのお知らせから公式の"
                             "ストップ高・安を読み、計算値と突き合わせます。食い違う銘柄は名指しで出します。"
                             "ネットに出るので既定はオフです。",
    "price_limit_notices_path": "読んだ公式告示を保存しておくJSONファイルのパス。同じ日はここから読み、"
                                "読み直しません。空なら毎回読みに行きます。",
    "price_limit_eligibility_path": "【要準備】JPXが配る「制限値幅拡大の該当銘柄」CSVを手元に"
                                    "落としてある場合、そのパス。結果の表に足します。ネットには出ません。",
    "ui_start": "アドレス欄に 127.0.0.1:5000 だけ入れて開いたとき、どのページを出すかです。統合ポータル以外を選んでも、ヘッダーの「統合ポータル」からいつでも戻れます。",
    "ui_art": "全ページの背景に流れるアートを選びます。ページごとに自動で変える場合は「ページごと」を選びます。",
    "ui_sound": "一部のツール画面で、実行したとき・終わったとき・失敗したときに短い音が鳴ります。切ると鳴りません。",
    "manual_width": "取扱説明書の本文の横幅です。狭くすると1行が短くなり読みやすくなります。",
    "manual_font_size": "取扱説明書の文字の大きさです。画面の他の部分の文字サイズとは別に決められます。",
    "manual_line_height": "取扱説明書の行と行の間隔です。大きくすると余裕のある見た目になります。",
    "manual_toc": "取扱説明書の左に章の目次を出します。画面が狭いときは切ると本文が広く使えます。",
    "guide_mode": "各ページの上に出る「このページの使い方」の出し方です。"
                  "慣れてきたら「出さない」にできます。",
    "ticker_enabled": "ヘッダーの下にJPXの新着を流すかどうか。",
    "ticker_size": "流れる文字の大きさ。小さいほど一度に多く読めます。",
    "ticker_speed": "端から端まで流れきるのにかかる秒数。数が大きいほどゆっくりになります。",
    "custom_feeds": "好きなRSSを足して、どのページのどこに出すかまで決められます。"
                    "下の「RSSの追加と表示場所」で編集してください。",
    "change_alert_rules": "出来高や信用残が急に動いた銘柄を知らせます。"
                          "下の「値の変化で知らせる」で編集してください。"
                          "通知を実際に送るには、通知のWebhook URLと「条件に一致したらWebhookへ通知」も要ります。",
    "change_alert_after_job": "取得が終わるたびに自動で見ます。"
                              "オフのときは設定画面の「いま確かめる」を押したときだけ見ます。",
}
LIMITS = {
    "ui_font_size": (11, 22), "ui_width": (65, 100), "ui_button_padding": (3, 18),
    "ui_spacing": (8, 36), "ui_table_spacing": (3, 18), "sleep_min": (SLEEP_FLOOR, None),
    "sleep_max": (SLEEP_FLOOR, None), "watch_interval_min": (10, None), "autoget_interval_min": (10, None), "stale_retry_min": (10, None), "waf_retry": (0, 3),
    "jlist_monthly_day": (1, 28), "max_upload_mb": (32, None),
    "ticker_size": (9, 24), "ticker_speed": (10, 300),
    "manual_width": (520, 1400), "manual_font_size": (12, 24), "manual_line_height": (1.3, 2.6),
    "scan_max_pages": (1, 500), "scan_depth": (1, 4), "tvscan_limit": (0, 10000),
    "edinet_days": (1, 31), "estat_max_pages": (1, 50), "hyperliquid_days": (1, 60),
}
COLORS = {"ui_bg", "ui_ink", "ui_accent"}
LIST_INPUTS = {"holidays", "trigger_times", "schedule", "schedule_modes", "ui_tab_order", "ui_hidden_tabs",
               "autoget_codes"}
# 外部の準備（Apps Scriptの配置、公式ファイルの入手など）が要る項目。
# 普段は使わないので、設定画面では折りたたみの中に入れて目立たせない。
ADVANCED = {
    "gspread_key", "gsheet_name",
    "price_limit_auto_news", "price_limit_eligibility_path", "price_limit_notices_path",
    "jlist_monthly_enabled", "jlist_monthly_day",
}

# 画面に出さない内部の印（設定項目ではない）
INTERNAL = {"ui_migrated", "ui_start_migrated",
            "tvall_select",    # 専用の画面（/tradingview）で選ぶ
            "fields",          # 専用の画面（抽出する項目を選ぶ）で設定する
            "formats"}         # 同じ画面の「形式でまとめて選ぶ」で設定する

GROUPS = {
    "外観と起動": [k for k in DEFAULT_SETTINGS if k.startswith("ui_") and k not in INTERNAL],
    "取扱説明書と使い方の表示": ["guide_mode", "manual_toc", "manual_width",
                                "manual_font_size", "manual_line_height"],
    "ニュースの表示（ティッカーとRSS）": ["ticker_enabled", "ticker_size", "ticker_speed", "custom_feeds"],
    "取得モード": sorted({v["gate"] for v in MODES.values() if v.get("gate")}),
    "アクセス制御と重複取得防止": [
        "sleep_min", "sleep_max", "bulk_every", "bulk_sleep", "headless", "incremental", "waf_retry",
        "fail_streak", "freshness_skip", "skip_fetched", "reuse_raw", "reuse_raw_days",
        "recycle_every", "wait_timeout_ms",
        "wait_switch_after", "extract_switch_after", "max_pages",
    ],
    "大量抽出（分割保存と続きから）": ["chunk_rows", "resume_enabled"],
    "自動取得と営業日": ["trigger_enabled", "trigger_mode", "trigger_times", "trigger_plan",
                       "trigger_holiday_skip",
                       "weekly_enabled", "weekly_rules", "weekly_holiday",
                       "jlist_monthly_enabled", "jlist_monthly_day",
                       "holidays", "schedule", "schedule_modes",
                       "jpts_wait_until", "jpts_wait_every_min", "run_ticket_enabled", "fetch_lock_enabled", "manifest_enabled", "manifest_hash_enabled"],
    "T_N_E（3つのツールの受け渡しフォルダ）": ["tne_enabled", "tne_root"],
    "出力・PDF・保存先": ["output_prefix", "export_format", "pdf_autoconvert", "auto_download", "desktop_notify",
                      "gsave", "gmode", "job_ttl_hours", "max_upload_mb"],
    "通知・見張り": ["alert_enabled", "alert_webhook", "alert_rules",
                  "change_alert_rules", "change_alert_after_job",
                  "watch_enabled", "watch_interval_min", "watch_url", "watch_autorun"],
    "更新されたら自動で抽出（一覧）": ["autoget_enabled", "autoget_interval_min", "autoget_codes",
                         "stale_retry_enabled", "stale_retry_min"],
    "APIと認証": sorted(SECRETS - {"alert_webhook"}) + [
        "alphav_requests", "massive_requests", "massive_auth_mode", "massive_pages_max",
        "edinet_days", "estat_queries", "estat_max_pages",
    ],
    "値幅制限": ["price_limit_auto_news", "price_limit_eligibility_path", "price_limit_notices_path"],
    "フィボナッチ": [k for k in DEFAULT_SETTINGS if k.startswith("fibo_")],
}


def public_settings(settings):
    return {key: "" if key in SECRETS else settings.get(key, default)
            for key, default in DEFAULT_SETTINGS.items()}


def settings_fields():
    gate_labels = {}
    for mode in MODES.values():
        if mode.get("gate"):
            gate_labels.setdefault(mode["gate"], []).append(mode["label"])
    groups = dict(GROUPS)
    used = {key for keys in groups.values() for key in keys} | INTERNAL
    groups["データソースと詳細条件"] = [key for key in DEFAULT_SETTINGS if key not in used]
    return {
        title: [
            {"key": key, "label": LABELS.get(key, "・".join(gate_labels.get(key, [])) or key),
             "help": HELP.get(key, ""),
             "kind": "secret" if key in SECRETS else "choice" if key in CHOICES else
                     "color" if key in COLORS else "toggle" if isinstance(DEFAULT_SETTINGS[key], bool)
                     else "number" if isinstance(DEFAULT_SETTINGS[key], (int, float))
                     else "list" if key in LIST_INPUTS else "json" if isinstance(DEFAULT_SETTINGS[key], list)
                     else "text",
             "choices": CHOICES.get(key, {}), "range": LIMITS.get(key, (None, None)),
             "advanced": key in ADVANCED}
            for key in keys
        ] for title, keys in groups.items()
    }


def validate_preferences(patch):
    if not isinstance(patch, dict):
        raise ValueError("設定はJSONオブジェクトで指定してください")
    valid = {}
    for key, value in patch.items():
        if key not in DEFAULT_SETTINGS:
            continue
        sample = DEFAULT_SETTINGS[key]
        if isinstance(sample, float) and type(value) is int:
            value = float(value)
        if type(value) is not type(sample):
            raise ValueError(f"{key}: 設定値の型が違います")
        if key in CHOICES and value not in CHOICES[key]:
            raise ValueError(f"{key}: 選択肢にない値です")
        if key in COLORS and not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            raise ValueError(f"{key}: 色は #RRGGBB 形式です")
        if type(value) in (int, float):
            low, high = LIMITS.get(key, (0, None))
            if not math.isfinite(value) or (low is not None and value < low) or (high is not None and value > high):
                raise ValueError(f"{key}: 設定範囲外です")
        if key in {"trigger_times", "schedule"}:
            if any(not isinstance(v, str) or not re.fullmatch(r"(?:[01]?\d|2[0-3]):[0-5]\d", v) for v in value):
                raise ValueError(f"{key}: 時刻は HH:MM 形式です")
            value = list(dict.fromkeys(v.zfill(5) for v in value))
        if key == "autoget_codes":
            from .utils import normalize_list
            if any(not isinstance(v, str) for v in value):
                raise ValueError("autoget_codes: 証券コードの一覧で指定してください")
            value = normalize_list(value)
        if key == "trigger_plan":
            value = _clean_trigger_plan(value)
        if key == "jpts_wait_until" and value.strip() and not re.fullmatch(
                r"(?:[01]?\d|2[0-3]):[0-5]\d", value.strip()):
            raise ValueError("jpts_wait_until: 時刻は HH:MM 形式です（空なら待たない）")
        if key == "weekly_rules":
            # 書き間違いは保存前に止める。読めないまま入れると、動かない理由が
            # 画面のどこにも出ないので気づけない。
            from .scheduler import WEEKDAY_JP, parse_weekly_rule
            cleaned = []
            for item in value:
                rule = parse_weekly_rule(item)
                if "error" in rule:
                    raise ValueError(f"週次トリガー: {rule['error']}"
                                     f"（曜日は {'・'.join(WEEKDAY_JP)} のどれか、"
                                     f"時刻は HH:MM）")
                if rule["mode"] not in MODES:
                    raise ValueError(f"週次トリガー: 知らないモードです（{rule['mode']}）")
                if MODES[rule["mode"]]["tickers"]:
                    raise ValueError(f"週次トリガー: {MODES[rule['mode']]['label']} は"
                                     "銘柄の指定が要るので自動実行できません")
                row = [WEEKDAY_JP[rule["weekday"]], "%02d:%02d" % rule["time"], rule["mode"]]
                if row not in cleaned:
                    cleaned.append(row)
            value = cleaned
        if key == "holidays":
            for day in value:
                try:
                    if not isinstance(day, str) or date.fromisoformat(day).isoformat() != day:
                        raise ValueError
                except ValueError:
                    raise ValueError("holidays: 休業日は YYYY-MM-DD 形式です") from None
        if key in {"ui_tab_order", "ui_hidden_tabs"}:
            if any(not isinstance(v, str) or v not in TABS for v in value):
                raise ValueError(f"{key}: メニュー名が不明です")
            value = list(dict.fromkeys(value))
            if key == "ui_hidden_tabs" and len(value) == len(TABS):
                raise ValueError("少なくとも1つのメニューを表示してください")
        if key == "custom_feeds":
            value = _clean_feeds(value)
        if key == "change_alert_rules":
            value = _clean_change_rules(value)
        if key == "fields":
            value = _clean_fields(value)
        if key == "tvall_select":
            from .tvall import clean as _clean_tv
            value = _clean_tv(value)
        if key == "formats":
            from .formats import validate as _vf
            value = _vf(value)
        valid[key] = value
    return valid


# RSSを出せるページと、出し方
FEED_PAGES = {"all": "すべてのページ", **TABS, "suite": "統合ポータル",
              "fibonacci": "フィボナッチ", "technical": "テクニカル分析",
              "errors": "エラーURL", "operations": "検品", "settings": "設定"}
FEED_PLACES = {
    "ticker": "ヘッダー下を流れる（ティッカー）",
    "top": "本文のいちばん上に一覧で出す",
    "bottom": "本文のいちばん下に一覧で出す",
    "side": "画面の右下に小さく出す",
}


def _clean_trigger_plan(plan):
    """[["HH:MM", "モード"], …] を確かめて整える。モードは銘柄指定の要らないものだけ。"""
    out, seen = [], set()
    for row in plan:
        if not (isinstance(row, list) and len(row) == 2
                and all(isinstance(v, str) for v in row)):
            raise ValueError('trigger_plan: [["HH:MM", "モード"], …] の形で指定してください')
        t, mode = row[0].strip(), row[1].strip()
        if not re.fullmatch(r"(?:[01]?\d|2[0-3]):[0-5]\d", t):
            raise ValueError(f"trigger_plan: 時刻は HH:MM 形式です（{t}）")
        if mode not in MODES or MODES[mode]["tickers"] or mode == "catalog":
            raise ValueError(f"trigger_plan: 自動実行できないモードです（{mode}）")
        t = t.zfill(5)
        if t in seen:
            raise ValueError(f"trigger_plan: 同じ時刻が2回あります（{t}）")
        seen.add(t)
        out.append([t, mode])
    return out


def _clean_fields(conf):
    """抽出する項目の選択を {モード: {表名: [列...]}} に整える。

    画面から来た値をそのまま設定に入れないための関門。
    形の違うものは落とし、空になった枝は残さない（空＝全項目の意味を保つ）。
    """
    if not isinstance(conf, dict):
        raise ValueError("fields: モードごとの辞書で指定してください")
    if len(conf) > 80:
        raise ValueError("fields: モードが多すぎます")
    out = {}
    for mode, sheets in conf.items():
        if not isinstance(mode, str) or not mode.strip():
            raise ValueError("fields: モード名が不正です")
        if not isinstance(sheets, dict):
            raise ValueError(f"fields: {mode} は表ごとの辞書で指定してください")
        per = {}
        for sheet, cols in sheets.items():
            if not isinstance(sheet, str) or not sheet.strip():
                raise ValueError(f"fields: {mode} の表名が不正です")
            if not isinstance(cols, (list, tuple)):
                raise ValueError(f"fields: {mode}/{sheet} は列名のリストで指定してください")
            if len(cols) > 400:
                raise ValueError(f"fields: {mode}/{sheet} の列が多すぎます")
            names = []
            for col in cols:
                if not isinstance(col, str):
                    raise ValueError(f"fields: {mode}/{sheet} の列名は文字列です")
                name = col.strip()[:120]
                if name and name not in names:
                    names.append(name)
            if names:
                per[sheet.strip()[:120]] = names
        if per:
            out[mode.strip()[:60]] = per
    return out


def _clean_change_rules(rules):
    """値の変化で知らせるルールを整える。知らない条件名は弾く。"""
    from .change_alerts import RULES
    if len(rules) > 20:
        raise ValueError("change_alert_rules: 条件は20件までです")
    cleaned = []
    for i, rule in enumerate(rules, 1):
        if not isinstance(rule, dict):
            raise ValueError(f"change_alert_rules: {i}件目の形式が違います")
        key = str(rule.get("rule", ""))
        if key not in RULES:
            raise ValueError(f"change_alert_rules: {i}件目の条件「{key}」は選べません")
        default = RULES[key][2]
        value = default
        if default is not None:
            try:
                value = float(rule.get("value", default))
            except (TypeError, ValueError):
                raise ValueError(f"change_alert_rules: {i}件目のしきい値が数字ではありません") from None
            if not math.isfinite(value):
                raise ValueError(f"change_alert_rules: {i}件目のしきい値が不正です")
        cleaned.append({"rule": key, "value": value,
                        "enabled": rule.get("enabled", True) is not False})
    return cleaned


def _clean_feeds(feeds):
    """追加RSSの設定を整える。壊れた行は弾き、足りない項目は既定で埋める。"""
    if len(feeds) > 20:
        raise ValueError("custom_feeds: RSSは20件までです")
    cleaned = []
    for i, feed in enumerate(feeds, 1):
        if not isinstance(feed, dict):
            raise ValueError(f"custom_feeds: {i}件目の形式が違います")
        url = str(feed.get("url", "")).strip()
        if not url:
            continue                       # URLが空の行は無かったことにする
        if not re.match(r"https?://", url):
            raise ValueError(f"custom_feeds: {i}件目のURLは http:// か https:// で始めてください")
        page = str(feed.get("page", "all"))
        place = str(feed.get("place", "ticker"))
        if page not in FEED_PAGES:
            raise ValueError(f"custom_feeds: {i}件目の表示ページが不明です")
        if place not in FEED_PLACES:
            raise ValueError(f"custom_feeds: {i}件目の表示方法が不明です")
        try:
            limit = max(1, min(int(feed.get("limit", 10) or 10), 50))
        except (TypeError, ValueError):
            limit = 10
        cleaned.append({
            "name": str(feed.get("name", "")).strip()[:40] or "RSS",
            "url": url[:500], "page": page, "place": place, "limit": limit,
            "enabled": feed.get("enabled", True) is not False,
        })
    return cleaned


def appearance_settings(settings):
    """CSS や画面に入る値を、手動編集された settings.json からも検証する。"""
    appearance = {}
    keys = (GROUPS["外観と起動"] + GROUPS["ニュースの表示（ティッカーとRSS）"]
            + GROUPS["取扱説明書と使い方の表示"])
    for key in keys:
        try:
            appearance.update(validate_preferences({key: settings[key]}))
        except (KeyError, ValueError, OverflowError):
            appearance[key] = DEFAULT_SETTINGS[key]
    return appearance


def feeds_for(appearance, page):
    """そのページに出す追加RSSだけを、出し方ごとに分けて返す。"""
    out = {place: [] for place in FEED_PLACES}
    for feed in appearance.get("custom_feeds") or []:
        if not feed.get("enabled", True):
            continue
        if feed.get("page") in ("all", page):
            out.setdefault(feed.get("place", "ticker"), []).append(feed)
    return out


def portal_tabs(appearance):
    """共通ヘッダーに出すツールタブを、設定の並び順と非表示を反映して返す。
    返り値は (キー, 表示名, 通し番号, URL) の並び。
    通し番号は TABS の定義順で固定（番号そのものは画面に出していない）。"""
    hidden = set(appearance.get("ui_hidden_tabs") or ())
    # 起動ページとナビゲーション順は独立している。
    order = list(dict.fromkeys([*(appearance.get("ui_tab_order") or ()), *TABS]))
    keys = list(TABS)
    return [(key, TABS[key], keys.index(key), TAB_LINKS.get(key, "/"))
            for key in order if key in TABS and key not in hidden]


def nav_groups(appearance, page=None):
    """ヘッダーの2段ナビを組み立てる。

    返り値: (グループ一覧, いま開いているグループ名)
      グループ一覧 … [(グループ名, 先頭ページのURL, 自分が居るか, [(キー,表示名,URL,選択中), ...])]

    自分で並び順を決めた（ui_tab_order を設定した）場合は、その意図を優先して
    束ねず1列で出す。グループ分けは「まだ決めていない人のための既定」という扱い。
    """
    tabs = portal_tabs(appearance)
    # サブタブにまとめたページは、親の中から辿るので独立した行き先には出さない
    visible = {key: (label, href) for key, label, _num, href in tabs
               if key not in TAB_ALIASES}
    here = TAB_ALIASES.get(page, page)          # サブタブなら親ページ扱い

    # 「自分で並べ替えた」と言えるのは、既定の並びと違うときだけ。
    # 設定ページは保存のたびに今の並びを書き戻すので、中身が既定と同じなら
    # 触っていない扱いにする（保存しただけでグループ表示が消えないように）。
    saved_order = [key for key in (appearance.get("ui_tab_order") or ()) if key in TABS]
    customized = bool(saved_order) and saved_order != list(TABS)[:len(saved_order)]
    if customized:                              # 自分で並べた人はその順のまま1列で出す
        items = [(key, label, href, key == here) for key, label, _n, href in tabs]
        return [("", items[0][2] if items else "/", True, items)], ""

    groups, current = [], ""
    grouped = set()
    for name, keys in TAB_GROUPS.items():
        items = [(key, visible[key][0], visible[key][1], key == here)
                 for key in keys if key in visible]
        grouped.update(keys)
        if not items:
            continue
        mine = any(selected for _k, _l, _h, selected in items)
        if mine:
            current = name
        groups.append((name, items[0][2], mine, items))
    # どのグループにも書いていないページは最後の「その他」へ（入れ忘れても消えない）
    rest = [(key, visible[key][0], visible[key][1], key == here)
            for key in visible if key not in grouped]
    if rest:
        mine = any(selected for _k, _l, _h, selected in rest)
        if mine:
            current = "その他"
        groups.append(("その他", rest[0][2], mine, rest))
    return groups, current

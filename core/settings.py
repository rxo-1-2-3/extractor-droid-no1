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
# 出力ファイル名の接頭辞（例 抽出roid君1号_merge_YYYYMMDD_HHMMSS.xlsx）。
# アプリ名は「抽出ロイド君1号」だがファイル名は半角の「抽出roid君1号」で出してきた。
# 既存の出力やスクリプトが前者の名前で並んでいるため既定は変えない。
# 設定「出力ファイル名の接頭辞」で変更できる（空にすると既定値に戻る）。
OUTPUT_PREFIX = "抽出roid君1号"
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
from .jpxsources import JPX_REFERENCE_SOURCES

MODES = {
    # 一括抽出：主要ソースを順番に全取得→まとめ→DB書き出しまで自動で回す
    "batch": {
        "label": "一括抽出", "desc": "公式・PTS・地方・HTML統計・ニュース・立会外・値幅・まとめ・特徴量まで全取得（項目は選択可）",
        "tickers": False, "engine": "batch", "period": False, "sec_per_item": 0,
        # 既定の全項目。取得系→まとめ→最後に特徴量（DBの株価から計算するため最後が正しい）。
        # jlist を先頭に：まとめに付ける銘柄名・市場区分を最新にしてから結合する。
        # tdnet・kabutaiw（日証協の株券等貸借）も公式なので全取得に入れる。
        "batch_modes": ["jlist", "jquote", "jpx", "jindex", "jfut", "taisyaku",
                        "pts", "odx", "jax", "jpts",
                        "regional", "exstats", "jpxnews", "offexch", "pricerange",
                        "tdnet", "kabutaiw",
                        "merge_margin", "merge_pts", "merge", "merge_ts",
                        "features"],
    },
    # JPX系＋日証金だけの一括（PTSは含めない）
    "batch_jpx": {
        "label": "JPX系＋日証金 一括", "desc": "JPXクオート/配布/指数/先物＋日証金→まとめ→DB書き出し",
        "tickers": False, "engine": "batch", "period": False, "sec_per_item": 0,
        "batch_modes": ["jlist", "jquote", "jpx", "jindex", "jfut", "taisyaku",
                        "merge_margin", "merge", "merge_ts"],
    },
    # PTS系だけの一括（Japannext/ODX/JapanAlternativeX/Japannext詳細）
    "batch_pts": {
        "label": "PTS系 一括", "desc": "Japannext/ODX/JapanAlternativeX/Japannext詳細→PTS・信用残まとめ",
        "tickers": False, "engine": "batch", "period": False, "sec_per_item": 0,
        "batch_modes": ["pts", "odx", "jax", "jpts", "merge_pts", "merge_margin"],
        # 最後の「株価DB・指標DBの書き出し」はPTSと関係が無いので省く（DB全件で重い）
        "batch_db_export": False,
    },
    # ── ストップ高・ストップ安予想専用の一括 ────────────────────────────
    # 構成は予想側（仲良し君 nakayoshikun の config/sources.toml）が読むファイルに合わせてある。
    # 予想側が読まないもの（merge系・jquote・taisyaku・pts・odx・地方・デリバ等）は入れない。
    # 公開時刻が2つに分かれるので、モードも2つに分ける（自動トリガーは trigger_plan で時刻ごとに選ぶ）。
    #   大引け後（D日 17:30 ごろ） … 当日が確定してから取るもの（重いjpxquoteを含む）
    #   予想直前（翌営業日 5:30 ごろ） … 夜間PTS・日中PTSの確定値・夜間の空売り規制・夜のうちの開示
    # Japannext の FSA四本値は、D日の昼の分が D日 18〜19時台、D日の夜の分が翌日の未明以降に出る
    # （2:28 時点では未公開、12:20 には公開済みだった取得記録あり）。大引け後の 17時台には
    # どちらも前の日の分しか無いので、Japannext は予想直前だけで取り、出るまで待つ（jpts_wait_until）。
    "batch_stop": {
        "label": "ストップ予想 大引け後",
        "desc": "ストップ高安予想の材料を大引け後にまとめて取得。銘柄一覧→JPX配布12項目→指数→JAX（マスター・空売り規制）→TDnet（当日）→JPX株価情報（内国株全銘柄）。株価情報だけで約100〜130分かかる",
        "tickers": False, "engine": "batch", "period": False, "sec_per_item": 0,
        # 軽いものから順に。最後のjpxquoteが最も長い（1銘柄1リクエスト）。
        # jlistを先頭に置くのは、jpxquoteの対象銘柄をstocksテーブルから作るため。
        "batch_modes": ["jlist", "jpx", "jindex", "jax", "tdnet", "jpxquote"],
        # モード別の取得項目。jpxは81項目あるので、予想側が読むものだけに絞る。
        "batch_items": {
            "jpx": [
                "空売り規制_トリガー抵触",      # 必須: 条件④（東証の確定分）
                "制限値幅_該当銘柄",            # 必須: v3.3 ストップ配分・連続日数
                "売買停止情報",                  # 推奨: 材料(TOB/統合)・停止中の除外
                "注意喚起情報",                  # 推奨: 材料
                "自己株式立会外買付",            # 推奨: 材料(自社株買い)
                "立会外分売",                    # 推奨: 材料(需給)
                "個別銘柄信用取引残高表",        # 推奨: 新C 踏み上げ（取組比率・売残前日比）
                "新規上場銘柄一覧",              # 推奨: IPO除外
                "市場区分の変更銘柄一覧",        # 推奨: 区分補正
                "上場廃止銘柄一覧",              # 推奨: 上場廃止予定の除外（予想側 delisting）
                "権利落_価格調整",              # 推奨: 権利落ち日の条件②の補正
                "日報_株式相場表",              # 正解用: 後場4本値・前日比
            ],
            # JAXは予想側が読む5本だけ。全銘柄_ナイトは夜間の取引が始まった後に取ると
            # 基準値段＝当日終値（翌営業日の値幅表として使える。12/08 の取得で 99.8% 一致）
            "jax": [
                "JAX_全銘柄_デイ", "JAX_全銘柄_ナイト",
                "JAX_空売り規制トリガー抵触_デイ", "JAX_空売り規制トリガー抵触_ナイト",
                "JAX_PTS信用取引禁止銘柄",
            ],
        },
        # 証券コードが要る子モード（jpxquote）に渡す対象。domestic=内国株式のみ。
        "batch_tickers": "domestic",
        # 予想が読むのは各モードの出力ファイル。DB全件の書き出しは時間がかかるだけなので省く
        "batch_db_export": False,
    },
    "batch_stop_pre": {
        "label": "ストップ予想 予想直前",
        "desc": "翌朝、予想の直前に夜の間に出た値だけを取り直す。JPX配布5項目→JAX（マスター・夜間の空売り規制）→TDnet（前営業日〜今日）→Japannext（前営業日の FSA四本値 夜・昼。出るまで待つ）",
        "tickers": False, "engine": "batch", "period": False, "sec_per_item": 0,
        # 待つ可能性があるJapannextを最後に置く（待っている間に他の取得が遅れないように）
        "batch_modes": ["jpx", "jax", "tdnet", "jpts"],
        "batch_items": {
            "jpx": [
                "空売り規制_トリガー抵触",      # 大引け後の取得が公開前だった日の取り直し
                "制限値幅_該当銘柄",
                "売買停止情報",                  # 夜のうちに決まった売買停止
                "注意喚起情報",
                "日報_株式相場表",              # jpxquote が取れなかった日の代用
            ],
            "jax": [
                "JAX_全銘柄_デイ", "JAX_全銘柄_ナイト",
                "JAX_空売り規制トリガー抵触_デイ", "JAX_空売り規制トリガー抵触_ナイト",
            ],
            "jpts": ["FSA四本値_夜", "FSA四本値_昼"],
        },
        # モード別に子へ渡す追加の指定。
        #   tdnet: 前営業日から今日までの各日（土日・祝日の開示も拾う）
        #   jpts : 前営業日の日付のファイルが出るまで待つ（締め切りは設定 jpts_wait_until）
        "batch_opts": {
            "tdnet": {"tdnet_span": "since_prev_business"},
            "jpts": {"jpts_require_prev": ["FSA四本値_夜", "FSA四本値_昼"]},
        },
        "batch_db_export": False,          # 予想の直前。急ぐので書き出しは省く
    },
    # ── ストップ高ストップ安予想 一覧（2026-12-24）────────────────────────────
    # 利用者の「ストップ高ストップ安予想 一覧」（15モード・147枚）を取るボタン。
    # 一括と、取得先の更新の時間に合わせた6つ。証券コードが要るモード（JPX株価情報・
    # JPX クオート詳細・JPX銘柄詳細）は画面の証券コード欄のコードを使う（入れなければ飛ばす）。
    # jpxquote を jquote_detail より前に置く。クオート詳細は、その日に JPX株価情報が
    # 保存した原本（JPX株価_<コード>.json）を読み直すので、同じ所へ2回は行かない。
    # PTSまとめ・横結合マスターは、その回に取ったものが入るように最後に置く。
    # 取引時間中の回（前場・後場・大引け後）は、JPX株価情報が朝の原本を使い回さないよう
    # reuse_raw を切る（その日の新しい値を取りに行く）。
    "batch_yoso_all": {
        "label": "一覧 一括",
        "desc": "「ストップ高ストップ安予想 一覧」の15モードを全部取る。証券コードは画面の欄から（JPX株価情報・"
                "クオート詳細・銘柄詳細）。PTSまとめ・横結合マスターは最後に作る",
        "tickers": False, "engine": "batch", "period": False, "sec_per_item": 0,
        "batch_modes": ["taisyaku", "pts", "odx", "jax", "jpts", "kabutan_night", "tvscan", "jpxnews",
                        "karauri", "tdnet", "jpxquote", "jquote_detail", "jpxdetail", "merge_pts", "merge"],
        "batch_items": {"kabutan_night": ["PTS夜_値上がり率", "PTS夜_値下がり率", "PTS夜_出来高", "PTS夜_売買代金",
                                          "PTS昼_値上がり率", "PTS昼_値下がり率", "PTS昼_出来高", "PTS昼_売買代金"]},
        "batch_opts": {"jpxquote": {"reuse_raw": False}, "jpts": {"skip_fetched": False}},
        "batch_screen_tickers": True, "batch_db_export": False,
    },
    "batch_yoso_morning": {
        "label": "一覧 翌朝（6:00〜8:20）",
        "desc": "夜の間に出たもの：株探の夜間PTS（翌6:00ごろまで更新）・Japannext PTS（夜間）・Japannext 詳細・"
                "JAX・日証金・TDnet（前営業日〜今日）・JPXニュース・JPX銘柄詳細（毎日1:00ごろ更新）→ PTSまとめ・横結合マスター",
        "tickers": False, "engine": "batch", "period": False, "sec_per_item": 0,
        "batch_modes": ["kabutan_night", "pts", "jpts", "jax", "taisyaku", "tdnet", "jpxnews", "jpxdetail",
                        "merge_pts", "merge"],
        "batch_items": {"kabutan_night": ["PTS夜_値上がり率", "PTS夜_値下がり率", "PTS夜_出来高", "PTS夜_売買代金"]},
        "batch_opts": {"tdnet": {"tdnet_span": "since_prev_business"}, "jpts": {"skip_fetched": False}},
        "batch_screen_tickers": True, "batch_db_export": False,
    },
    "batch_yoso_open": {
        "label": "一覧 前場の始まり（9:15〜）",
        "desc": "寄り付きのあと：Japannext PTS・株探の日中PTS・TradingView（20分遅れ）・TDnet・"
                "JPX株価情報（15分遅れの現在値）",
        "tickers": False, "engine": "batch", "period": False, "sec_per_item": 0,
        "batch_modes": ["pts", "kabutan_night", "tvscan", "tdnet", "jpxquote"],
        "batch_items": {"kabutan_night": ["PTS昼_値上がり率", "PTS昼_値下がり率", "PTS昼_出来高", "PTS昼_売買代金"]},
        "batch_opts": {"jpxquote": {"reuse_raw": False}},
        "batch_screen_tickers": True, "batch_db_export": False,
    },
    "batch_yoso_am_end": {
        "label": "一覧 前場の終わり（11:30〜）",
        "desc": "前場の引けのあと：Japannext PTS・株探の日中PTS・TradingView・TDnet・JPX株価情報（前場の値）",
        "tickers": False, "engine": "batch", "period": False, "sec_per_item": 0,
        "batch_modes": ["pts", "kabutan_night", "tvscan", "tdnet", "jpxquote"],
        "batch_items": {"kabutan_night": ["PTS昼_値上がり率", "PTS昼_値下がり率", "PTS昼_出来高", "PTS昼_売買代金"]},
        "batch_opts": {"jpxquote": {"reuse_raw": False}},
        "batch_screen_tickers": True, "batch_db_export": False,
    },
    "batch_yoso_pm": {
        "label": "一覧 後場（12:30〜15:30）",
        "desc": "後場の間：Japannext PTS・株探の日中PTS・TradingView・TDnet・JPX株価情報・"
                "日証金（逆日歩と証金残の確報は12:00ごろ）",
        "tickers": False, "engine": "batch", "period": False, "sec_per_item": 0,
        "batch_modes": ["pts", "kabutan_night", "tvscan", "tdnet", "taisyaku", "jpxquote"],
        "batch_items": {"kabutan_night": ["PTS昼_値上がり率", "PTS昼_値下がり率", "PTS昼_出来高", "PTS昼_売買代金"]},
        "batch_opts": {"jpxquote": {"reuse_raw": False}},
        "batch_screen_tickers": True, "batch_db_export": False,
    },
    "batch_yoso_close": {
        "label": "一覧 大引け後（15:45〜）",
        "desc": "大引けのあと：Japannext PTS・株探の日中PTS（16:30の分が最後）・TradingView・TDnet（当日）・"
                "JPX株価情報（引けの値）→ JPX クオート詳細（DBに株価を入れる）→ PTSまとめ・横結合マスター",
        "tickers": False, "engine": "batch", "period": False, "sec_per_item": 0,
        "batch_modes": ["pts", "kabutan_night", "tvscan", "tdnet", "jpxquote", "jquote_detail",
                        "merge_pts", "merge"],
        "batch_items": {"kabutan_night": ["PTS昼_値上がり率", "PTS昼_値下がり率", "PTS昼_出来高", "PTS昼_売買代金"]},
        "batch_opts": {"jpxquote": {"reuse_raw": False}},
        "batch_screen_tickers": True, "batch_db_export": False,
    },
    "batch_yoso_evening": {
        "label": "一覧 夕方（17:30〜20:30）",
        "desc": "夕方に出るもの：空売り機関（元のJPX空売り残高は17:00目処）・日証金（貸借取引対象は18:30ごろ、"
                "証金残の速報は20:00ごろ）・Japannext 詳細（昼の四本値は18〜19時台）・JAX（夜間の全銘柄）・"
                "ODX 日報・Japannext PTS と株探の夜間PTS（夜間の取引は16:30から）・TDnet・JPXニュース → "
                "PTSまとめ・横結合マスター",
        "tickers": False, "engine": "batch", "period": False, "sec_per_item": 0,
        "batch_modes": ["karauri", "taisyaku", "jpts", "jax", "odx", "pts", "kabutan_night", "tdnet",
                        "jpxnews", "merge_pts", "merge"],
        "batch_items": {"kabutan_night": ["PTS夜_値上がり率", "PTS夜_値下がり率", "PTS夜_出来高", "PTS夜_売買代金"]},
        "batch_opts": {"jpts": {"skip_fetched": False}},
        "batch_screen_tickers": True, "batch_db_export": False,
    },
    "batch_custom": {
        "label": "カスタム一括",
        "desc": "好きなモードを選んで順に取得（例：JASDEC・JPX制度要綱・JPX規則改正・株券等貸借・株探の2つ）。"
                "組み合わせは名前を付けて保存できる",
        "tickers": False, "engine": "batch", "period": False, "sec_per_item": 0,
        "batch_modes": [],                 # 下で全モードから作る
        "require_include": True,           # 選ばずに始めても全部は取らない
        "batch_db_export": False,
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
        "gate": "dow_enabled",      # 設定の説明どおり、オフのときはボタンを出さず実行もしない
    },
    "fibo": {
        "label": "フィボナッチ抽出",
        "desc": "Investing.com保存JSONから各銘柄のフィボナッチ水準(23.6/38.2/50/61.8/78.6%)を算出し、現在値が水準±許容幅に乗っている銘柄を抽出",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
    },
    "jquote_detail": {
        "label": "JPX クオート詳細",
        "desc": "指定銘柄の公式詳細(現在値・時系列OHLC・投資指標)。詳細ページが使う公式JSONから取る。時系列はJPX印でDB格納",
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
    # 制度・開示資料の所在を控えるページ群（相場データではない）。既定オフ
    **{mode: {
        "label": f"参照資料 {label}", "desc": "制度・開示資料の掲載場所を控える（既定オフ）",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "jpxref_enabled",
    } for mode, (label, _url, _kind) in JPX_REFERENCE_SOURCES.items()},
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
    "kabutan_night": {
        "label": "株探ランキング", "desc": "株探の警告ランキング12種（売買代金・出来高・52週高安・PTS昼夜の騰落/代金/出来高）を全ページ取得。遅延の公開値のみ・既定オフ",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "kabutan_enabled",
    },
    "kabutan_warn": {
        "label": "株探 株価注意報", "desc": "株探の株価注意報（決算発表予定・信用残の増減ランキング・寄与度など約40種）。名前はトップのリンクから取る。遅延の公開値のみ・既定オフ（株探ランキングと同じ有効化）",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "kabutan_enabled",
    },
    "kabutan_info": {
        "label": "株探 情報系", "desc": "株探の適時開示・決算速報・日本の大株主ディレクトリを取得（公開値のみ・既定オフ）",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "kabutan_info_enabled",
    },
    "karauri": {
        "label": "空売り機関(karauri.net)", "desc": "karauri.netの機関別空売り（新規/増加/返済/解消）を証券コード×機関で取得。遅延の公開値のみ・既定オフ",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "karauri_enabled",
    },
    "jasdec_fol": {
        "label": "外国人保有制限銘柄(JASDEC)", "desc": "証券保管振替機構(JASDEC)の外国人保有制限銘柄 期中公表CSVを取得（放送/航空/通信等の法定上限銘柄・公開値のみ・既定オフ）",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "jasdec_fol_enabled",
    },
    "jpxquote": {
        "label": "JPX株価情報", "desc": "JPX公式(quote.jpx.co.jp)の株価JSONを銘柄ごとに取得。現在値・日足約360営業日・PER/PBR/ROE/配当。日足は「すべて／ほしい日付／最新だけ」で絞れる。既定オン",
        "tickers": True, "engine": "bulk", "period": False, "sec_per_item": 2,
        "gate": "jpxquote_enabled",
    },
    "kabutan_chart": {
        "label": "株探チャートAPI(未検証)", "desc": "株探チャートAPIの機能枠。chart_codesの各コードで生レスポンス保存のみ。未検証・既定オフ",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "kabutan_chart_enabled",
    },
    "alphav": {
        "label": "Alpha Vantage API", "desc": "alphavantage.co の統一クエリAPIから130+のデータ（株価/指数/FX/仮想通貨/経済/テクニカル/ニュース等）。要APIキー・既定オフ",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "alphav_enabled",
    },
    "massive": {
        "label": "Massive API", "desc": "api.massive.com のREST APIから158+エンドポイント。全共通JSON。要APIキー・既定オフ",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "massive_enabled",
    },
    "edinet": {
        "label": "EDINET（大量保有・TOB・自社株買い）", "desc": "金融庁EDINETの書類一覧APIから、日付ごとの全書類と、大量保有報告書・公開買付・自己株券買付状況報告書を一覧（発行会社・対象会社の証券コード付き）。要APIキー（無料登録）・既定オフ",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "edinet_enabled",
    },
    "estat": {
        "label": "e-Stat（国の統計）", "desc": "政府統計の総合窓口(e-Stat)のAPIから、指定した統計表を取得（既定：2025年基準 消費者物価指数の全国）。要アプリケーションID（無料登録）・既定オフ",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "estat_enabled",
    },
    "hyperliquid": {
        "label": "Hyperliquid（夜間・土日の先物の値）", "desc": "Hyperliquidの公開APIから、日経225・キオクシアなどの無期限先物（ドル建て・24時間）の値と足を取得。値を見るだけ・キー不要・既定オフ",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "hyperliquid_enabled",
    },
    "tvscan": {
        "label": "TradingViewスクリーナー", "desc": "scanner.tradingview.com の公開スクリーナーに対象市場の全銘柄×任意指標をPOST取得（遅延・公開値）。キー不要・既定オフ",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "tvscan_enabled",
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
    "master_unified": {
        "label": "統合マスター", "desc": "全銘柄×全期間を正準スキーマ1枚に統合。JPX最優先・JPX印・年別シート（DB読取のみ）",
        "tickers": False, "engine": "unified", "period": True, "sec_per_item": 0,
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
    "tdnet": {
        "label": "TDnet適時開示", "desc": "TDnetから適時開示情報を取得（既定オフ）",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "tdnet_enabled",
    },
    "jpx_rules": {
        "label": "JPX規則改正", "desc": "JPX規則改正情報一覧を取得（既定オフ）",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "jpx_rules_enabled",
    },
    "jpx_regs": {
        "label": "JPX制度要綱", "desc": "JPX制度一覧・要綱ページを取得（既定オフ）",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "jpx_regs_enabled",
    },
    "ewscan": {
        "label": "エリオット波動スキャン",
        "desc": "保存済みの日足から波動カウントを判定して銘柄を絞る（通信しない）",
        "tickers": False, "engine": "local", "period": False, "sec_per_item": 0,
        "gate": "ewscan_enabled",
    },
    "kabutaiw": {
        "label": "株券等貸借 週間（日証協）",
        "desc": "日本証券業協会の株券等貸借取引状況（週間）。銘柄別の新規成約高と週末残高",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "kabutaiw_enabled",
    },
    "feedfind": {
        "label": "RSSを探す",
        "desc": "リンク集の組織のサイトを順に開いてRSSの在りかを探す（既定オフ・調査用）",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 2,
        "gate": "feedfind_enabled",
    },
    "jscc": {
        "label": "JSCC統計", "desc": "JSCC清算・決済統計データを取得（既定オフ）",
        "tickers": False, "engine": "bulk", "period": False, "sec_per_item": 0,
        "gate": "jscc_enabled",
    },
    "jpxdetail": {
        "label": "JPX銘柄詳細", "desc": "JPX上場銘柄詳細ページを個別取得（既定オン・銘柄ごとに1.5秒空けるので全銘柄は時間がかかる）",
        "tickers": True, "engine": "bulk", "period": False, "sec_per_item": 5,
        "gate": "jpxdetail_enabled",
    },
}

# カスタム一括で選べるモード。一括そのもの・日付指定DL（条件の入力が要る）・
# 調査用（サイト調査・RSSを探す）・保存JSONが要るフィボナッチは外す。
CUSTOM_EXCLUDE = {"catalog", "sitescan", "feedfind", "fibo"}
MODES["batch_custom"]["batch_modes"] = [
    k for k, v in MODES.items()
    if v["engine"] not in ("batch", "catalog") and k not in CUSTOM_EXCLUDE]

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
    # 理念4：同じ日に取った原本（output/raw）があれば読んで通信しない。2回目がほぼ0秒になる
    "ewscan_enabled": True,     # エリオット波動スキャン（通信しないので既定オン）
    "kabutaiw_enabled": True,   # 既定オン（銘柄別・週次で予想に効くため）
    "kabutaiw_weeks": 1,        # さかのぼる週数（1〜52）
    # 個別xlsxは直近5か月（約22週）しか残らない。それより古い週は
    # 半期zip（2011年〜）にしか無いので、kabutaiw_weeks では過去に届かない。
    "kabutaiw_timeseries": True,   # 週次集計の時系列（1ファイル・約830週）も取る
    "kabutaiw_archives": 0,        # 半期アーカイブzipを何本さかのぼるか（1本約40MB）
    "feedfind_enabled": False,  # RSS探索（調査用。普段は不要なので既定オフ）
    "feedfind_pages": [],       # 調べるリンク集のページ（空＝feedfinder.LINK_PAGES）
    "reuse_raw": True,
    "reuse_raw_days": 0,       # 何日前の原本まで使うか（0＝当日のみ）
    # 大量抽出：溜まった行がこの数に達したら一旦ファイルに保存して続きを取る（0で無効）
    "chunk_rows": 300000,
    "resume_enabled": True,    # 途中で止まったら、次回は済みの銘柄を飛ばして続きから
    "output_prefix": "",       # 出力ファイル名の接頭辞（空＝既定の「抽出roid君1号」）
    "fields": {},              # 抽出する項目の選択 {"モード": {"表名": ["列", ...]}}。空＝全項目
    # 原本の形式での絞り込み {"モード": ["csv", "xlsx", ...]}。空＝全形式
    # 「PDFだけ」「CSVだけ」という選び方をしたいとき用。
    "formats": {},
    "recycle_every": 50,       # 何銘柄ごとにブラウザを作り直すか（メモリ解放。0で無効）
    "wait_timeout_ms": 8000,   # 表が出るまで待つ上限（ミリ秒）
    "wait_switch_after": 5,    # 表待ちが何回続けてタイムアウトしたら固定待機に切り替えるか
    "extract_switch_after": 3, # 抽出方式が何回続けて失敗したら次の方式を優先するか
    "max_pages": 60,
    "export_format": "xlsx",   # xlsx / csv / parquet
    "job_ttl_hours": 24,
    # 市場休業日。"2026-01-01" 形式。土日は自動で除外されるので祝日だけ入れる。
    # 正確な一覧は JPX のカレンダーで確認して追記する。
    "holidays": ["2026-09-21", "2026-09-22", "2026-09-23"],
    "schedule": ["15:20", "16:50"],
    "schedule_modes": ["taisyaku", "jpx"],
    # 自動トリガー（アプリ内スケジューラ。python app.py を起動したままで動く）
    # 週次トリガー（曜日を決めて週1回）。日次トリガーとは別で、両方同時に使える。
    # 週1回しか出ないもの（株券等貸借の週間など）は曜日で指定しないと取りに行けない。
    "weekly_enabled": False,
    "weekly_rules": [],                # [["木","09:00","kabutaiw"], …]
    "weekly_holiday": "shift",         # 休業日のとき shift=次の営業日/skip=見送る/run=実行
    "trigger_enabled": False,          # 常時オン/オフ
    "trigger_times": ["08:45"],        # 実行時刻（24時間表記 HH:MM。複数可）
    "trigger_mode": "batch",           # 実行するモード（既定は一括抽出）
    "trigger_holiday_skip": True,      # 土日・休業日(holidays)はスキップ
    # 設定時刻を過ぎても、この分数までは追いかけて実行する。
    # 常駐ループはRSSの見張りと同じ周回なので、通信待ちで1分以上遅れることがある。
    # 「ちょうど一致」だけを見ると、その1分を飛ばしたまま二度と動かない。
    "trigger_catchup_min": 10,
    # 時刻ごとに別のモードを動かす（trigger_times・trigger_mode と併用できる）。
    # [["HH:MM", "モード"], …]。同じ時刻が trigger_times にもあるときはこちらが勝つ。
    # ストップ予想なら [["05:30", "batch_stop_pre"], ["17:30", "batch_stop"]]
    "trigger_plan": [],
    # Japannext 詳細（jpts）で「前営業日の日付のファイル」を待つ締め切り（HH:MM）。
    # 一括「ストップ予想 予想直前」が FSA四本値_夜・昼 の前営業日分を待つのに使う。空なら待たない
    "jpts_wait_until": "06:15",
    "jpts_wait_every_min": 5,          # 待つ間に取り直す間隔（分）。2分より短くはならない
    # 取得記録（output/manifest/）。1回の実行で保存したファイルの一覧を JSON で残す。
    # 予想側（仲良し君の stoppred collect）はこれを読んで、予想日のフォルダに必要な分を集める
    "manifest_enabled": True,
    # T_N_E（3つのツールの受け渡しフォルダ。core/tne.py）。T_N_E のフォルダがあるときだけ、
    # 原本を T_N_E/抽出ロイド君out/Raw/<日付>原本、表を …/<日付>加工 にも置く
    "tne_enabled": True,
    "tne_root": "",            # 空＝デスクトップの T_N_E。別の場所にするときだけ書く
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
    # 参照資料ページ（JSCC 定量開示など）の有効化。既定オフ＝実行不可
    "jpxref_enabled": False,
    # ODX日報（odx モード）の有効化。既定オフ＝ボタン非表示・実行不可
    "odx_enabled": False,
    "kabutan_enabled": False,
    # 株探 情報系（kabutan_info モード）の有効化。既定オフ＝ボタン非表示・実行不可
    "kabutan_info_enabled": False,
    # 株探 株価注意報（kabutan_warn）。空なら /warning/ トップにある mode を全部取る。
    #  例 ["5_1", "7_1", "7_2"]。ページ数は1種あたり（多いと相手に負担なので既定1）
    "kabutan_warn_modes": [],
    "kabutan_warn_pages": 1,
    # 空売り機関 karauri.net（karauri モード）の有効化。既定オフ＝ボタン非表示・実行不可
    "karauri_enabled": False,
    # 外国人保有制限銘柄 JASDEC（jasdec_fol モード）の有効化。既定オフ＝ボタン非表示・実行不可
    "jasdec_fol_enabled": False,
    # JPX株価情報（jpxquote モード）の有効化。既定オン＝初回起動から画面に出る。
    # 公式JSONを1銘柄1リクエストで取る（現在値・日足・投資指標）。
    # すでに settings.json に false を保存している場合はその設定が優先される
    # （明示的に変えた設定は尊重する）。出したいときは設定画面でオンにする。
    "jpxquote_enabled": True,
    # JPX株価情報の日足をどの日付で出すか。
    #   all=取得できる日付のすべて / range=ほしい日付（下の2つで指定）/ latest=現在の最新データだけ
    # 絞り込みは取得後に行う。1銘柄1リクエストで日足が全部返るため、
    # 日付を狭めてもJPXへのリクエスト数は変わらず、原本JSONも全期間ぶん残る。
    "jpxquote_range": "all",
    # ほしい日付の開始・終了（YYYY-MM-DD）。片方だけでも効く。同じ日を入れれば単日。
    # 空のままなら、画面の「取得期間」の開始日・終了日を使う。
    "jpxquote_from": "",
    "jpxquote_to": "",
    # 株探チャートAPI（kabutan_chart モード・未検証）の有効化。既定オフ
    "kabutan_chart_enabled": False,
    # 株探チャートAPIで取得する証券コード（カンマ区切り。例: 7203,6758）
    "chart_codes": "",
    # Alpha Vantage API（alphav モード）の有効化。既定オフ＝ボタン非表示・実行不可
    "alphav_enabled": False,
    # Alpha Vantage APIキー（公式サイトで無料取得可。ログ・プリセットには残さない）
    "alphavantage_api_key": "",
    # Alpha Vantage リクエスト（1行1件 `ラベル=function=XXX&param=value...`。#はコメント）
    "alphav_requests": "",
    # Massive API（massive モード）の有効化。既定オフ＝ボタン非表示・実行不可
    "massive_enabled": False,
    # Massive APIキー（ログ・プリセットには残さない）
    "massive_api_key": "",
    # Massive リクエスト（1行1件 `ラベル=path=/vN/...?a=1`。#はコメント）
    "massive_requests": "",
    # Massive 認証モード: header（既定・推奨＝Bearer）/ query（?apiKey= レガシー互換）
    "massive_auth_mode": "header",
    # Massive ページ送り上限（既定1＝next_urlを追わない）
    "massive_pages_max": 1,
    # EDINET（edinet モード）の有効化。既定オフ＝ボタン非表示・実行不可
    "edinet_enabled": False,
    # EDINET の APIキー（EDINET の API 利用登録で無料。ログ・取得記録には残さない）
    "edinet_api_key": "",
    # EDINET 何日ぶんの書類一覧を取るか（今日を含む。休日を挟んでも取りこぼさないよう既定3日）
    "edinet_days": 3,
    # e-Stat（estat モード）の有効化。既定オフ＝ボタン非表示・実行不可
    "estat_enabled": False,
    # e-Stat のアプリケーションID（e-Stat の API 利用登録で無料。ログ・取得記録には残さない）
    "estat_app_id": "",
    # e-Stat 取る統計（1行1件 `名前=statsDataId=統計表ID&絞り込み…`。#はコメント）
    "estat_queries": "消費者物価指数_全国=statsDataId=0004052037&cdArea=00000",
    # e-Stat 1つの統計で取る最大ページ数（1ページ10万件）
    "estat_max_pages": 5,
    # Hyperliquid（hyperliquid モード）の有効化。既定オフ＝ボタン非表示・実行不可
    "hyperliquid_enabled": False,
    # Hyperliquid 見る銘柄（カンマ区切り。HIP-3 の市場は「作り手:銘柄」）
    "hyperliquid_watch": "xyz:JP225,km:JPN225,xyz:KIOXIA,xyz:SOFTBANK,xyz:ADVANTEST,xyz:IBIDEN,xyz:EWJ,xyz:JPY",
    # Hyperliquid 足の間隔（1m/5m/15m/1h/4h/1d など）
    "hyperliquid_interval": "1h",
    # Hyperliquid 足を何日ぶん取るか
    "hyperliquid_days": 7,
    # TradingViewスクリーナー（tvscan モード）の有効化。既定オフ＝ボタン非表示・実行不可
    "tvscan_enabled": False,
    # tvscan 対象市場（japan/america/... scanner.tradingview.com の市場スラッグ）
    "tvscan_market": "japan",
    # tvscan 取得列（カンマ区切り。空＝既定列。TradingViewのスクリーナー列名）
    "tvscan_columns": "",
    # tvscan 取得上限件数（0＝全件／上限1万）
    "tvscan_limit": 0,
    # Japannext 詳細（jpts モード）の有効化。既定オフ＝ボタン非表示・実行不可
    "jpts_enabled": False,
    # 地方取引所（regional モード）の有効化。既定オフ＝ボタン非表示・実行不可
    "regional_enabled": False,
    # 値幅制限（pricerange モード）の有効化。既定オフ＝ボタン非表示・実行不可
    "pricerange_enabled": False,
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
    # TDnet適時開示の有効化。既定オフ
    "tdnet_enabled": False,
    # JPX規則改正情報の有効化。既定オフ
    "jpx_rules_enabled": False,
    # JPX制度要綱の有効化。既定オフ
    "jpx_regs_enabled": False,
    # JSCC統計データの有効化。既定オフ
    "jscc_enabled": False,
    # JPX銘柄詳細の有効化。既定オン＝初回起動から画面に出る。
    # 上場会社詳細（基本情報・適時開示・縦覧書類・法定開示・ガバナンス）。
    # すでに settings.json に false を保存している場合はその設定が優先される。
    "jpxdetail_enabled": True,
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
    # J-Quants API（jquants モード）の有効化。既定オフ＝ボタン非表示・実行不可
    "jquants_enabled": False,
    "jquants_refresh_token": "",
    "jquants_mailaddress": "",
    "jquants_password": "",
    # DowJones API（dow モード）の有効化。既定オフ
    "dow_enabled": False,
    "dow_cookie": "",
    "dow_index": "dow",
    # yChart（ychart モード）の有効化。既定オフ
    "ychart_enabled": False,
    "ychart_range": "1y",
    # フィボナッチ設定
    "fibo_sources": "",
    "fibo_json_path": "",
    "fibo_tolerance": 0.5,
    "fibo_timeframe": "intraday",
    "fibo_min_range": 0.5,
    "fibo_ratios": "",
    # Google Sheets 連携
    "gspread_key": "",
    "gsheet_name": "",
    # JPxData カタログ
    "jpxdata_catalog_path": "",
    # 上場銘柄一覧（月次更新）
    "jlist_monthly_enabled": False,
    "jlist_monthly_day": 1,
    # 値幅制限・制限値幅関連
    "price_limit_auto_news": False,
    "price_limit_eligibility_path": "",
    "price_limit_notices_path": "",
    # UIレイアウト・外観
    "ui_layout": "top",
    "ui_theme": "dark",
    "ui_palette": "gold",
    "ui_font": "system",
    "ui_font_size": 14,
    "ui_width": 100,
    "ui_bg": "#0b0d14",
    "ui_ink": "#e4ebf7",
    "ui_accent": "#e8c26a",
    "ui_sticky": True,  # 既定でヘッダーを画面上部に固定する（従来の挙動）
    "ui_sound": True,   # 操作音（押した・終わった・失敗した の短い音）
    # ── 取扱説明書と、各ページの使い方の表示 ──────────────────────────
    "manual_width": 860,          # 取説の本文幅（px）
    "manual_font_size": 15,       # 取説の文字の大きさ（px）
    "manual_line_height": 1.9,    # 取説の行の間隔
    "manual_toc": True,           # 取説の左に目次を出す
    "guide_mode": "closed",       # 各ページの使い方 open=開いた状態 closed=折りたたみ off=出さない
    "ui_button_padding": 8,
    "ui_spacing": 16,
    "ui_table_spacing": 8,
    "ui_tab_order": [],
    "ui_hidden_tabs": [],
    "ui_start": "suite",          # 「/」を開いたときに出すページ
    "ui_start_migrated": False,   # 旧既定(extract)を一度だけ統合ポータルへ寄せた印
    "ui_migrated": False,
    # 背景のジェネレイティブアート。"auto" はページごとに変える
    "ui_art": "auto",
    # ヘッダー下を流れるJPX新着ティッカー
    "ticker_enabled": True,
    "ticker_size": 12,       # 文字サイズ(px)
    "ticker_speed": 60,      # 端から端まで流れきる秒数。大きいほどゆっくり
    # 値の変化で知らせるルール（出来高急増・信用残急増など）。既定は空＝評価しない
    # [{"rule":"volume_surge","value":3.0,"enabled":true}, …]
    "change_alert_rules": [],
    # 取得が終わるたびに値の変化を見るか（オフなら手動・設定画面の「いま確かめる」のみ）
    "change_alert_after_job": False,
    # 追加のRSS。1件ずつ出す場所まで指定できる
    # [{"name":表示名, "url":RSSのURL, "page":出すページ, "place":出し方, "limit":件数}]
    "custom_feeds": [],
    "auto_download": True,
    "desktop_notify": False,
    "gsave": False,
    "gmode": "append",
    "max_upload_mb": 512,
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


def save_settings(patch, *, only_missing=False):
    cfg = load_settings()
    if only_missing:
        try:
            with open(CFG_PATH, encoding="utf-8") as handle:
                explicit = json.load(handle) or {}
        except (OSError, json.JSONDecodeError):
            explicit = {}
        if explicit.get("ui_migrated"):
            return cfg
        patch = {key: value for key, value in patch.items()
                 if key not in explicit or explicit[key] == DEFAULT_SETTINGS.get(key)}
    cfg.update({k: v for k, v in (patch or {}).items() if k in DEFAULT_SETTINGS})
    with open(CFG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    return cfg

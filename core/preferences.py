"""Settings form schema, validation and safe values for client-side rendering."""

import math
import re
from datetime import date

from .settings import DEFAULT_SETTINGS, MODES, SLEEP_FLOOR

LAYOUTS = {
    "top": "上部メニュー型", "left": "左サイドバー型", "right": "右サイドバー型",
    "dashboard": "ダッシュボード型", "compact": "コンパクト型", "focus": "全画面集中型",
}
TABS = {
    "extract": "一括抽出", "catalog": "日付指定DL", "sources": "データソース一覧",
    "convert": "PDF解析変換", "combine": "シート結合", "assoc": "3色連想",
    "viz": "自動グラフ", "ml": "AutoML", "ledger": "予想台帳",
    "explore": "データ目録", "stock": "銘柄ステータス", "market": "市場データ225",
}
SECRETS = frozenset({
    "jquants_refresh_token", "jquants_mailaddress", "jquants_password",
    "alphavantage_api_key", "massive_api_key", "dow_cookie", "alert_webhook",
})
CHOICES = {
    "ui_layout": LAYOUTS, "ui_start": TABS,
    "ui_theme": {"dark": "ダーク", "light": "ライト", "midnight": "ミッドナイト",
                 "black": "ブラック", "custom": "カスタム"},
    "ui_palette": {"gold": "ゴールド", "emerald": "エメラルド", "crimson": "クリムゾン",
                   "navy": "ネイビー", "cyber": "シアン"},
    "ui_font": {"system": "標準", "serif": "明朝", "mono": "等幅"},
    "export_format": {k: label for k, label in
                      [("xlsx", "Excel"), ("csv", "CSV"), ("json", "JSON"), ("parquet", "Parquet")]},
    "gmode": {"append": "追記", "replace": "置換"},
    "fibo_timeframe": {"intraday": "当日", "month": "1か月", "year": "1年"},
    "dow_index": {"dow": "DJI", "dow_tr": "DJITR", "dow_ntr": "DJINR", "sp500": "S&P 500"},
    "ychart_range": {key: key for key in ("6mo", "1y", "2y", "5y", "max")},
    "massive_auth_mode": {"header": "Bearer ヘッダー", "query": "クエリパラメーター"},
    "trigger_mode": {k: v["label"] for k, v in MODES.items() if not v["tickers"] and k != "catalog"},
}
LABELS = {
    "ui_layout": "レイアウト", "ui_start": "起動時の表示ページ", "ui_theme": "カラーテーマ",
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
    "export_format": "出力形式", "auto_download": "完了時に自動ダウンロード", "desktop_notify": "完了時にデスクトップ通知",
    "gsave": "Googleに送信", "gmode": "Googleへの書き込み方式", "pdf_autoconvert": "PDFを自動でExcelに変換",
    "trigger_enabled": "自動トリガー", "trigger_mode": "自動取得のモード", "trigger_times": "実行時刻",
    "trigger_holiday_skip": "休業日は実行しない", "holidays": "追加休業日",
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
}
LIMITS = {
    "ui_font_size": (11, 22), "ui_width": (65, 100), "ui_button_padding": (3, 18),
    "ui_spacing": (8, 36), "ui_table_spacing": (3, 18), "sleep_min": (SLEEP_FLOOR, None),
    "sleep_max": (SLEEP_FLOOR, None), "watch_interval_min": (10, None), "waf_retry": (0, 3),
    "jlist_monthly_day": (1, 28), "max_upload_mb": (32, None),
    "scan_max_pages": (1, 500), "scan_depth": (1, 4), "tvscan_limit": (0, 10000),
}
COLORS = {"ui_bg", "ui_ink", "ui_accent"}
LIST_INPUTS = {"holidays", "trigger_times", "schedule", "schedule_modes", "ui_tab_order", "ui_hidden_tabs"}
GROUPS = {
    "外観と起動": [k for k in DEFAULT_SETTINGS if k.startswith("ui_") and k != "ui_migrated"],
    "取得モード": sorted({v["gate"] for v in MODES.values() if v.get("gate")}),
    "アクセス制御と重複取得防止": [
        "sleep_min", "sleep_max", "bulk_every", "bulk_sleep", "headless", "incremental", "waf_retry",
        "fail_streak", "freshness_skip", "skip_fetched", "recycle_every", "wait_timeout_ms",
        "wait_switch_after", "extract_switch_after", "max_pages",
    ],
    "自動取得と営業日": ["trigger_enabled", "trigger_mode", "trigger_times", "trigger_holiday_skip", "jlist_monthly_enabled", "jlist_monthly_day",
                       "holidays", "schedule", "schedule_modes"],
    "出力・PDF・保存先": ["export_format", "pdf_autoconvert", "auto_download", "desktop_notify",
                      "gsave", "gmode", "job_ttl_hours", "max_upload_mb"],
    "通知・見張り": ["alert_enabled", "alert_webhook", "alert_rules", "watch_enabled", "watch_interval_min",
                  "watch_url", "watch_autorun"],
    "APIと認証": sorted(SECRETS - {"alert_webhook"}) + [
        "alphav_requests", "massive_requests", "massive_auth_mode", "massive_pages_max",
    ],
    "値幅制限": ["price_limit_auto_news", "price_limit_eligibility_path", "price_limit_notices_path"],
    "フィボナッチ": [k for k in DEFAULT_SETTINGS if k.startswith("fibo_")],
}
INTERNAL = {"ui_migrated"}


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
             "kind": "secret" if key in SECRETS else "choice" if key in CHOICES else
                     "color" if key in COLORS else "toggle" if isinstance(DEFAULT_SETTINGS[key], bool)
                     else "number" if isinstance(DEFAULT_SETTINGS[key], (int, float))
                     else "list" if key in LIST_INPUTS else "json" if isinstance(DEFAULT_SETTINGS[key], list)
                     else "text",
             "choices": CHOICES.get(key, {}), "range": LIMITS.get(key, (None, None))}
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
        valid[key] = value
    return valid


def appearance_settings(settings):
    """CSS に入る値を、手動編集された settings.json からも検証する。"""
    appearance = {}
    for key in GROUPS["外観と起動"]:
        try:
            appearance.update(validate_preferences({key: settings[key]}))
        except (KeyError, ValueError, OverflowError):
            appearance[key] = DEFAULT_SETTINGS[key]
    return appearance


def portal_tabs(appearance):
    hidden = set(appearance["ui_hidden_tabs"])
    # 起動ページとナビゲーション順は独立している。
    order = list(dict.fromkeys([*appearance["ui_tab_order"], *TABS]))
    return [(key, TABS[key], list(TABS).index(key)) for key in order if key not in hidden]

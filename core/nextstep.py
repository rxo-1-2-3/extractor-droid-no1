# -*- coding: utf-8 -*-
"""いまのDBの中身から「次にやること」を決める。

多くのページは、株価などが入っていないと何も出ない。それをページを開いてから
知るのではなく、入口（統合ポータル）で先に伝えるためのもの。
判定はDBを数えるだけで、通信はしない。
"""

from . import store
from .utils import expected_price_date, jst_now


def _count(summary, key):
    try:
        return int(summary.get(key) or 0)
    except (TypeError, ValueError):
        return 0


def suggestions(limit=3):
    """次にやることを新しい順ではなく「困る順」に返す。

    返り値: [{"level", "title", "detail", "href", "action"}]
      level … "start"（まず最初に）/ "warn"（直した方がよい）/ "ok"（順調）
    """
    try:
        summary = store.summary()
    except Exception:
        return [{
            "level": "warn", "title": "データベースを読めませんでした",
            "detail": "ファイルが壊れているか、別のプログラムが掴んでいる可能性があります。",
            "href": "/operations", "action": "データの状態を見る",
        }]

    stocks = _count(summary, "stocks")
    price_rows = _count(summary, "prices_rows")
    price_codes = _count(summary, "prices_codes")
    latest = str(summary.get("prices_latest") or "-")
    out = []

    # 1. 銘柄一覧が無い＝何も始められない
    if not stocks:
        out.append({
            "level": "start", "title": "まず銘柄の一覧を取り込んでください",
            "detail": "銘柄コードと名前の対応が無い状態です。"
                      "一括抽出の「JPX 上場銘柄一覧」から取り込めます。",
            "href": "/extract", "action": "一括抽出を開く",
        })
        return out[:limit]

    # 2. 株価が無い＝分析系のページが全部空振りする
    if not price_rows:
        out.append({
            "level": "start", "title": "株価データがまだありません",
            "detail": f"銘柄は {stocks:,} 件ありますが、日足が1件も入っていません。"
                      "スクリーナー・テクニカル分析・バックテストは、"
                      "株価が入るまで結果が出ません。",
            "href": "/extract", "action": "一括抽出を開く",
        })
        return out[:limit]

    # 3. 株価が古い＝取り直しが要る
    try:                               # 戻り値は "YYYY-MM-DD" 文字列
        expected = str(expected_price_date(jst_now().replace(tzinfo=None)) or "")
    except Exception:
        expected = ""
    if expected and latest != "-" and latest < expected:
        out.append({
            "level": "warn", "title": "株価が最新ではありません",
            "detail": f"保存されている最新は {latest} で、"
                      f"本来は {expected} まであるはずです。",
            "href": "/health", "action": "健康診断で調べる",
        })

    # 4. 一部の銘柄にしか株価が無い
    if stocks and price_codes and price_codes < stocks * 0.5:
        out.append({
            "level": "warn", "title": "株価が入っている銘柄が少なめです",
            "detail": f"{stocks:,} 件のうち株価があるのは {price_codes:,} 件です。"
                      "広く探したい場合は、対象を増やして取り直してください。",
            "href": "/health", "action": "抜けを調べる",
        })

    # 5. RSSで見つけたのに取れていない更新が残っている
    try:
        pending = store.pending_watch(50)
    except Exception:
        pending = []
    auto = [row for row in pending if row.get("retryable")]
    if auto:
        out.append({
            "level": "warn", "title": f"取れていない更新が {len(auto)} 件あります",
            "detail": "RSSで見つけたのに、取得が見送られたか失敗したものです。"
                      "その場で取り直せます。",
            "href": "/watch-log", "action": "RSS見張りを見る",
        })

    # 6. 取れなかったURLが残っている
    try:
        errors = len(store.fetch_errors(limit=50) or [])
    except Exception:
        errors = 0
    if errors:
        out.append({
            "level": "warn", "title": f"取れなかったURLが {errors} 件あります",
            "detail": "自動で回復できなかったものです。相手側の一時的な不調なら、"
                      "時間をおいて取り直せます。",
            "href": "/errors", "action": "エラーURLを見る",
        })

    if not out:
        out.append({
            "level": "ok", "title": "データは揃っています",
            "detail": f"{price_codes:,} 銘柄・{price_rows:,} 行の株価があり、"
                      f"最新は {latest} です。銘柄を探す準備ができています。",
            "href": "/screener", "action": "スクリーナーを開く",
        })
    return out[:limit]

"""取得設定の保存用検証。資格情報は保存対象の項目に含めない。"""
from datetime import date
import json

from .bulk import MODE_ITEMS
from .settings import MODES
from .utils import normalize_list

FORMATS = ("xlsx", "csv", "parquet")
_EXCLUDED = {"sitescan", "dow", "fibo"}


def choices():
    modes = {}
    for mode, meta in MODES.items():
        if mode in _EXCLUDED:
            continue
        batch = meta.get("batch_modes", [])
        modes[mode] = {
            "label": meta["label"], "tickers": meta["tickers"], "period": meta["period"],
            "items": ({key: MODES[key]["label"] for key in batch} if batch
                      else {item: item for item in MODE_ITEMS.get(mode, [])}),
            "item_field": "batch_include" if batch else "include",
        }
    return modes


def validate(body):
    if not isinstance(body, dict):
        raise ValueError("プリセットの入力形式が不正です")
    name = body.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 60:
        raise ValueError("プリセット名を1〜60文字で入力してください")
    mode = body.get("mode")
    selected = choices().get(mode) if isinstance(mode, str) else None
    if selected is None:
        raise ValueError("対象の取得モードを選択してください")
    tickers = body.get("tickers", [])
    if selected["tickers"]:
        if not isinstance(tickers, (str, list)) or len(tickers) > 20000:
            raise ValueError("証券コードの形式が不正です")
        if isinstance(tickers, list) and any(not isinstance(t, str) for t in tickers):
            raise ValueError("証券コードの形式が不正です")
        tickers = normalize_list(tickers)
        if not tickers or len(tickers) > 5000:
            raise ValueError("有効な証券コードを1〜5,000件入力してください")
    else:
        tickers = []
    given = body.get("options", {})
    if not isinstance(given, dict):
        raise ValueError("取得設定の形式が不正です")
    fmt = given.get("export_format", "xlsx")
    if fmt not in FORMATS:
        raise ValueError("対応する出力形式を選択してください")
    opts = {"export_format": fmt}
    for key in ("freshness_skip", "incremental"):
        value = given.get(key, True)
        if type(value) is not bool:
            raise ValueError("差分取得設定の形式が不正です")
        opts[key] = value
    if selected["period"]:
        for key in ("start_date", "end_date"):
            value = given.get(key, "")
            try:
                if not isinstance(value, str):
                    raise ValueError
                opts[key] = date.fromisoformat(value).isoformat() if value else ""
                if value and opts[key] != value:
                    raise ValueError
            except (TypeError, ValueError):
                raise ValueError("日付は YYYY-MM-DD で入力してください") from None
        if opts["end_date"] and opts["start_date"] > opts["end_date"]:
            raise ValueError("開始日は終了日以前にしてください")
    field = selected["item_field"]
    if field in given:
        items = given[field]
        if (not isinstance(items, list) or not items
                or any(not isinstance(item, str) or item not in selected["items"] for item in items)):
            raise ValueError("取得項目を1件以上選択してください")
        opts[field] = list(dict.fromkeys(items))
    return name.strip(), {"mode": mode, "tickers": tickers, "options": opts}


def public(row):
    return {**json.loads(row["configuration"]), "id": row["id"], "name": row["name"]}

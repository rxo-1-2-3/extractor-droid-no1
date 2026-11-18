# -*- coding: utf-8 -*-
"""ダウ平均ほか S&P Global (spglobal.com) 指数データの取得（BULKモード dow）。

公式API: get-performance-data-for-datawidget-redesign.dot（?indexId=...&language_id=1）。
1レスポンスに十数個の「ホルダー」（constituentHolder など）が入る。各ホルダーを
シート別 DataFrame にして返す＝既存の一括抽出パイプラインがそのまま xlsx/csv/json に出す。

理念との整合：
  - 取得は core.bulk._get と同じ 1.5秒ゲート(_throttle)・429/403停止・受信サイズ上限を使う。
  - 原本(JSON)は core.bulk._save_raw で保存（既存を上書きしない）。
  - 既存の prices/margins/indicators 等には一切書かない（この経路は出力xlsxのみ）。

Akamai(アカマイ＝ボット対策)対策：
  spglobalはAkamaiのCookieを要求し、短時間で失効＋データセンターIPを弾くことがある。
  そのため既定は「ブラウザで保存したJSONを取り込む」経路（opts: dow_json_path）を推奨。
  Cookieを渡せばライブ取得も可能（opts: dow_cookie）。どちらも無ければ案内だけ返す。

このモードが読む設定（settings.json か /api/start の options に直接書く。DEFAULT_SETTINGS非登録）:
  dow_index      : "dow"(既定) / "dow_tr" / "dow_ntr" / "sp500"   取得する指数のプリセット
  dow_json_path  : ブラウザで保存した実レスポンスJSONのパス（最優先・Cookie不要・確実）
  dow_cookie     : ライブ取得時のCookie（cURLの -b の中身。Akamai失効に注意）
"""
import json
import os

import pandas as pd

# 指数プリセット（indexId は実リクエストで確認済みの値）
INDEX_PRESETS = {
    "dow":     {"indexId": "1720081", "label": "ダウ平均 DJI (Price Return)"},
    "dow_tr":  {"indexId": "1720082", "label": "ダウ平均 DJITR (Total Return)"},
    "dow_ntr": {"indexId": "1873901", "label": "ダウ平均 DJINR (Net Total Return)"},
    "sp500":   {"indexId": "2383",    "label": "S&P 500 (Net TR)"},
}
BASE_URL = ("https://www.spglobal.com/spdji/en/util/redesign/index-data/"
            "get-performance-data-for-datawidget-redesign.dot")
REFERER = "https://www.spglobal.com/spdji/en/indices/equity/dow-jones-industrial-average/"

# ホルダー名 → 出力シート名（日本語）
HOLDER_SHEETS = {
    "indexDetailHolder": "指数基本情報",
    "constituentHolder": "構成銘柄",
    "indexLevelsHolder": "日次指数",
    "indexPerformanceHolder": "パフォーマンス",
    "indexSectorBreakdownHolder": "セクター構成",
    "idsIndexCountryBreakdownHolder": "国別構成",
    "idsIndexCurrencyHolder": "通貨",
    "idsIndexReturnTypeHolder": "リターン種別",
    "idsIndexQuickFactsHolder": "QuickFacts",
    "idsIndexAdvancedRiskMetricsHolder": "リスク指標",
}


# ── 取得 ────────────────────────────────────────────────────────────────
def fetch_live(index_id, cookie, timeout=25):
    """Cookie付きで実APIから取得して生バイトを返す。429/403はアクセス制限として停止。"""
    import urllib.error
    import urllib.request
    from .bulk import HEADERS, _GET_MAX_BYTES, _throttle   # 遅延import（循環回避）

    url = f"{BASE_URL}?indexId={index_id}&language_id=1"
    _throttle(url)                                          # ホスト別1.5秒ゲート
    hdr = {**HEADERS,
           "Accept": "application/json, text/javascript, */*; q=0.01",
           "X-Requested-With": "XMLHttpRequest",
           "Referer": REFERER,
           "Cookie": cookie}
    req = urllib.request.Request(url, headers=hdr)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            raw = res.read(_GET_MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        if e.code in (429, 403):
            raise RuntimeError(f"アクセス制限({e.code})を検知（Akamaiの可能性）。"
                               "Cookieを取り直すか、保存JSON取り込み(dow_json_path)を使ってください")
        raise
    if len(raw) > _GET_MAX_BYTES:
        raise RuntimeError("受信サイズ上限超過のため中止")
    return raw


# ── 解析 ────────────────────────────────────────────────────────────────
def _flatten(obj, prefix=""):
    """入れ子のdict/listを {ドット区切りキー: 値} に平坦化（leafのみ）。"""
    out = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.update(_flatten(v, f"{prefix}.{k}" if prefix else str(k)))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out.update(_flatten(v, f"{prefix}[{i}]"))
    else:
        out[prefix] = obj
    return out


def _first_list_of_dicts(obj):
    """ホルダー内を探索し、最初に見つかる「dictのリスト」を返す（無ければNone）。"""
    if isinstance(obj, list):
        return obj if (obj and isinstance(obj[0], dict)) else None
    if isinstance(obj, dict):
        for v in obj.values():
            got = _first_list_of_dicts(v)
            if got is not None:
                return got
    return None


def _holder_to_df(holder):
    """ホルダーを表に。dictのリストがあればそれを展開、無ければ項目/値の縦持ちにする。"""
    lst = _first_list_of_dicts(holder)
    if lst:
        return pd.json_normalize(lst)
    flat = _flatten(holder)
    return pd.DataFrame([{"項目": k, "値": v} for k, v in flat.items()])


def scan_fields(data):
    """仕様書のConsoleスクリプトのPython版。全項目を再帰展開して一覧(list[dict])にする。"""
    rows = []

    def walk(obj, path):
        t = type(obj).__name__
        if isinstance(obj, dict):
            rows.append({"path": path, "type": "object", "件数/値": len(obj)})
            for k, v in obj.items():
                walk(v, f"{path}.{k}" if path else k)
        elif isinstance(obj, list):
            rows.append({"path": path, "type": "array", "件数/値": len(obj)})
            if obj:
                walk(obj[0], f"{path}[0]")        # 代表として先頭要素だけ展開
        else:
            sample = obj
            if isinstance(sample, str) and len(sample) > 60:
                sample = sample[:60] + "…"
            rows.append({"path": path, "type": t, "件数/値": sample})

    walk(data, "")
    return rows


def _summary_df(data):
    """概要（指数名・ID・最新値・前日比など）を1枚に。
    値は indexDetailHolder.indexDetail を最優先で拾う。全体をフラット化して拾うと、
    別のリターン種別(NTR等)の子指数や別日付を誤って拾うことがあるため
    （実データで indexName/indexId/indexCode/更新日 がNTR側に化けるのを確認）。
    indexDetail→indexDetailHolder直下→全体 の順でフォールバックする。"""
    holder = data.get("indexDetailHolder") or {}
    holder = holder if isinstance(holder, dict) else {}
    detail = holder.get("indexDetail") or {}
    detail = detail if isinstance(detail, dict) else {}
    whole = _flatten(data)

    def pick(keys):
        for key in keys:
            if key in detail and detail[key] not in (None, ""):
                return detail[key]
        for key in keys:
            if key in holder and holder[key] not in (None, ""):
                return holder[key]
        for key in keys:
            hit = next((v for k, v in whole.items()
                        if k.split(".")[-1] == key and v not in (None, "")), None)
            if hit is not None:
                return hit
        return None

    want = [
        ("指数名", ["indexName"]), ("指数ID", ["indexId"]), ("指数コード", ["indexCode"]),
        ("リターン種別", ["indexReturnTypeDescription"]), ("通貨", ["currencyCode", "currency"]),
        ("公表指数値", ["publishedValue"]), ("日次変動", ["indexDailyChange"]),
        ("変動率", ["percentageChange"]), ("更新日", ["formattedDateForWidget"]),
    ]
    rows = [{"項目": jp, "値": v} for jp, keys in want if (v := pick(keys)) is not None]
    return pd.DataFrame(rows or [{"項目": "(概要項目なし)", "値": ""}])


def build_sheets(data):
    """実レスポンス(dict)を {シート名: DataFrame} にする。"""
    sheets = {"_概要": _summary_df(data)}
    for holder, sheet in HOLDER_SHEETS.items():
        if holder in data and data[holder] not in (None, {}, []):
            try:
                sheets[sheet] = _holder_to_df(data[holder])
            except Exception as e:                         # 1ホルダーの失敗で全体を落とさない
                sheets[sheet] = pd.DataFrame([{"ホルダー": holder, "解析エラー": str(e)[:300]}])
    try:
        sheets["_全項目"] = pd.DataFrame(scan_fields(data))
    except Exception as e:
        sheets["_全項目"] = pd.DataFrame([{"エラー": str(e)[:300]}])
    return sheets


# ── BULKエントリポイント ─────────────────────────────────────────────────
def fetch_dow(job):
    """BULKモード dow の本体。保存JSON優先→Cookieでライブ→どちらも無ければ案内。"""
    opts = getattr(job, "opts", {}) or {}
    preset_key = (opts.get("dow_index") or "dow").strip()
    preset = INDEX_PRESETS.get(preset_key, INDEX_PRESETS["dow"])
    json_path = (opts.get("dow_json_path") or "").strip()
    cookie = (opts.get("dow_cookie") or "").strip()

    # 1) データを用意
    if json_path:
        if not os.path.isfile(json_path):
            job.log("error", f"保存JSONが見つかりません: {json_path}")
            return {"案内": pd.DataFrame([{"必要": "dow_json_path のパスが存在しません", "指定値": json_path}])}
        job.log("info", f"保存JSONから取り込みます（{preset['label']}）: {json_path}")
        raw = open(json_path, "rb").read()
    elif cookie:
        job.log("info", f"ライブ取得します（{preset['label']} / indexId={preset['indexId']}）…")
        raw = fetch_live(preset["indexId"], cookie)
    else:
        job.log("error", "ダウ取得には dow_json_path（推奨）か dow_cookie が必要です。")
        return {"案内": pd.DataFrame([
            {"手順": "推奨：保存JSON取り込み",
             "やり方": "ブラウザでダウのページを開き、Networkで .dot のJSONを保存→その保存先を設定 dow_json_path に入れて再実行"},
            {"手順": "別法：ライブ取得",
             "やり方": "cURLの -b（Cookie）の中身を設定 dow_cookie に入れて再実行（Akamaiは短時間で失効）"},
            {"手順": "指数の切替",
             "やり方": "設定 dow_index = dow / dow_tr / dow_ntr / sp500"},
        ])}

    # 2) 解析
    try:
        data = json.loads(raw)
    except Exception as e:
        job.log("error", f"JSONの解析に失敗しました: {e}")
        return {"案内": pd.DataFrame([{"エラー": f"JSONとして読めません: {str(e)[:200]}"}])}

    # 3) 原本を保存（既存を上書きしない）
    try:
        from .bulk import _save_raw
        _save_raw("dow", preset_key, ".json", raw if isinstance(raw, bytes) else raw.encode("utf-8"), 0)
    except Exception as e:
        job.log("warn", f"原本の保存に失敗（処理は続行）: {e}")

    # 4) シート化
    sheets = build_sheets(data)
    total = 0
    for name, df in sheets.items():
        n = len(df)
        total += n
        job.log("success", f"{name} — {n} 行")
    job.rows = total
    return sheets

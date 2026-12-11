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

# 列名・項目名の日本語訳（英語は消さず隣に併記するための対応表）
FIELD_JP = {
    # 日付・時刻
    "effectiveDate": "基準日", "effectiveDateInEst": "基準日(米東部時間)",
    "formattedEffectiveDate": "基準日(整形)", "fetchedDate": "取得日時",
    "formattedFetchedDate": "取得日時(整形)", "formattedDateForWidget": "更新日",
    "formattedDateForCharsWidget": "更新日(特性)", "formattedFetchedDateForChars": "取得日時(特性)",
    "inceptionDate": "設定日", "formattedInceptionDate": "算出開始日",
    "launchDate": "算出開始日", "formattedLaunchDate": "算出開始日",
    "firstValueDate": "基準初日", "formattedFirstValueDate": "基準初日(整形)",
    "publishedTime": "公表時刻", "updateDate": "更新日", "indexUpdateTime": "指数更新時刻",
    "LastUpdatedTime": "最終更新", "updatedCharacteriscticsDate": "特性更新日",
    # 指数の基本情報
    "indexId": "指数ID", "indexName": "指数名", "indexCode": "指数コード", "indexKey": "指数キー",
    "parentIndexId": "親指数ID", "parentIndexName": "親指数名",
    "indexReturnType": "リターン種別コード", "indexReturnTypeDescription": "リターン種別",
    "indexReturnTypeDescriptionForUI": "リターン種別(表示)",
    "indexReturnTypeDescriptionJapanese": "リターン種別(日本語)",
    "currencyCode": "通貨", "compositionCurrencyCode": "構成通貨", "calcCurrency": "算出通貨",
    "indexCalculationFrequency": "算出頻度", "calcFrequency": "算出頻度",
    "rebalanceFrequency": "リバランス頻度", "weightingMethod": "ウェイト方式",
    "methodologyName": "算出方法名", "methodologyLink": "算出方法リンク",
    "linkMethodologyUrl": "算出方法URL", "reportTemplateName": "帳票テンプレート",
    "factsheetPdfName": "ファクトシートPDF", "indexAssetType": "資産タイプ",
    "indexAttribute": "指数属性", "indexDetailSource": "指数詳細の出所",
    # 指数値・変動
    "publishedValue": "公表指数値", "indexValue": "指数値",
    "indexDailyChange": "日次変動", "dailyChange": "日次変動", "dailyReturn": "日次リターン",
    "percentageChange": "変動率", "closeMarketCapital": "終値時価総額", "closeCount": "終値件数",
    # 時価総額・構成比・銘柄数
    "indexMarketCapital": "指数時価総額", "marketCapital": "時価総額", "marketCap": "時価総額",
    "marketCapPct": "構成比", "marketCapitalPercentage": "構成比", "stockCount": "銘柄数",
    "weightedAverageMaturityYrsInd": "加重平均残存年数",
    # 構成銘柄
    "instrumentName": "銘柄名", "instrumentKey": "銘柄キー", "symbol": "シンボル",
    "indexWeight": "指数ウェイト", "sectorCode": "セクターコード", "sectorDescription": "セクター",
    "sectorName": "セクター名", "gicsID": "GICS_ID", "gicsTypeID": "GICS種別ID",
    "gicsTypeName": "GICS種別", "procedureStatus": "処理状況", "constituentStatus": "構成状況",
    "assetTypeId": "資産種別ID", "indexAssetTypeId": "資産種別ID", "priority": "優先度",
    # 国・ティッカー
    "countryCode": "国コード", "countryName": "国名",
    "ISIN": "ISIN", "bloombergTicker": "Bloombergティッカー", "reutersTicker": "Reutersティッカー",
    # 10年の最高・最安
    "tenYrMaxIndexLevel": "10年最高値", "tenYrMaxIndexLevelDate": "10年最高値の日",
    "tenYrMinIndexLevel": "10年最安値", "tenYrMinIndexLevelDate": "10年最安値の日",
    # リターン種別ホルダー
    "returnTypeName": "リターン種別名", "returnTypeNameForUI": "リターン種別名(表示)",
    "returnTypeCode": "リターン種別コード", "returnTypeDisplayOrder": "表示順",
    "returnTypeNameJapanese": "リターン種別名(日本語)",
    # その他
    "status": "状態", "type": "種別", "serviceMessage": "メッセージ", "serviceMessages": "メッセージ",
}

# 期間×指標の組み合わせ（oneYearReturn=1年リターン 等）を規則で訳す
_PERIOD = {
    "oneMonth": "1か月", "threeMonth": "3か月", "sixMonth": "6か月",
    "oneYear": "1年", "threeYear": "3年", "fiveYear": "5年", "tenYear": "10年",
    "oneYr": "1年", "threeYr": "3年", "fiveYr": "5年", "tenYr": "10年", "allYear": "全期間",
    "monthToDate": "月初来", "quarterToDate": "四半期初来", "yearToDate": "年初来",
    "mtd": "月初来", "qtd": "四半期初来", "ytd": "年初来",
}
_METRIC = {
    "AnnualRiskAdjustedReturn": "年率リスク調整後リターン", "AnnualizedReturn": "年率リターン",
    "Return": "リターン", "Change": "変動", "SD": "標準偏差",
    "Flag": "表示フラグ", "flag": "表示フラグ",
}


def _period_metric(leaf):
    for p in sorted(_PERIOD, key=len, reverse=True):
        if leaf.startswith(p):
            rest = leaf[len(p):]
            for m in sorted(_METRIC, key=len, reverse=True):
                if rest == m:
                    return _PERIOD[p] + _METRIC[m]
    return ""


def _jp(name):
    """英語の項目名→日本語訳（無ければ空文字）。ドット/添字つきは末尾のleafで判定。"""
    leaf = str(name).split(".")[-1].split("[")[0]
    return FIELD_JP.get(leaf) or _period_metric(leaf)


def _translate_sheet(df):
    """英語は残したまま日本語を併記する。
    - 表形式: 列名を「英語（日本語）」に（訳がある列だけ）
    - 項目/値シート: 「項目」の隣に「項目(日本語)」列を追加
    - _全項目(path): 「説明(日本語)」列を追加"""
    cols = list(df.columns)
    if cols[:2] == ["項目", "値"]:
        jp = df["項目"].map(_jp)
        if (jp.astype(str).str.len() > 0).any():
            df = df.copy()
            df.insert(1, "項目(日本語)", jp)
        return df
    if "path" in cols:
        df = df.copy()
        df.insert(1, "説明(日本語)", df["path"].map(_jp))
        return df
    ren = {c: f"{c}（{_jp(c)}）" for c in cols if _jp(c)}
    return df.rename(columns=ren) if ren else df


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


# 保存のしかたによっては本体が1枚包まれて届く。どの形で渡されても同じ表になるよう外す。
_WRAPPER_KEYS = ("indexData", "originalResponse", "response", "result", "data", "payload")


def unwrap_response(data, depth=5):
    """{"indexData": {...}} のように包まれた本体を取り出す。
    ホルダーが見つかった時点で止めるので、本体をそのまま渡しても壊れない。"""
    for _ in range(depth):
        if not isinstance(data, dict):
            return data
        if any(holder in data for holder in HOLDER_SHEETS):
            return data
        inner = next((data[k] for k in _WRAPPER_KEYS if isinstance(data.get(k), dict)), None)
        if inner is None:
            return data
        data = inner
    return data


def build_sheets(data):
    """実レスポンス(dict)を {シート名: DataFrame} にする。"""
    data = unwrap_response(data)
    sheets = {"_概要": _summary_df(data)}
    for holder, sheet in HOLDER_SHEETS.items():
        if holder in data and data[holder] not in (None, {}, []):
            try:
                sheets[sheet] = _translate_sheet(_holder_to_df(data[holder]))
            except Exception as e:                         # 1ホルダーの失敗で全体を落とさない
                sheets[sheet] = pd.DataFrame([{"ホルダー": holder, "解析エラー": str(e)[:300]}])
    try:
        sheets["_全項目"] = _translate_sheet(pd.DataFrame(scan_fields(data)))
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
        # 条件が揃わないので取りに行かない。**失敗ではない**。
        # spglobal はボット対策で接続元を選ぶ作りなので、こちらから
        # それを押し通すことはしない（理念1）。設定が入れば取りに行く。
        from . import manifest
        job.log("info", "ダウは dow_json_path か dow_cookie の指定が要ります。"
                        "指定が無いので取りに行きません（見送り）")
        manifest.skipped("ダウ平均", source="dow",
                         reason="dow_json_path も dow_cookie も指定が無い")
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

# -*- coding: utf-8 -*-
"""アソシエーション・エンジン（規格書2.2）— 3色状態計算。

SQLの「WHERE句で非該当を切り捨てる」発想を廃し、全銘柄を常にメモリに保持したまま、
ユーザーの「選択」に対して各フィールド値を3色に分類する。

  緑 (Green / Selected)     … ユーザーが選んだ値そのもの
  白 (White / Associated)   … 選択銘柄に関連づく（＝選択に1件以上含まれる）値
  グレー(Grey / Unassociated)… 選択と一切つながらない値（＝「見えないデータ」）

銘柄コードを基盤キーに、stocks（市場・業種・規模）＋各データの有無（株価/信用/指標）を
1枚に非正規化して評価する。理念：全データの繋がりを常時保持（切り捨てない）。
"""

import sqlite3

import pandas as pd

from .settings import DB_PATH

# 評価対象フィールド（キー: 内部名, 値: 画面ラベル）
FIELDS = {
    "market": "市場区分",
    "sector33": "33業種",
    "sector17": "17業種",
    "scale": "規模区分",
    "has_price": "株価データ",
    "has_margin": "信用残データ",
    "has_indicator": "指標データ",
}


def _distinct(conn, table):
    try:
        return {r[0] for r in conn.execute(f"SELECT DISTINCT code FROM {table}") if r[0]}
    except sqlite3.Error:
        return set()


def build_frame():
    """stocks に各データの有無フラグを付けた非正規化フレームを作る。"""
    conn = sqlite3.connect(DB_PATH, timeout=30)
    try:
        df = pd.read_sql_query(
            "SELECT code, name, market, sector33, sector17, scale FROM stocks", conn)
        price = _distinct(conn, "prices")
        margin = _distinct(conn, "margins") | _distinct(conn, "margin_detail")
        indic = _distinct(conn, "indicators")
    finally:
        conn.close()
    if df.empty:
        return df
    for col in ("market", "sector33", "sector17", "scale"):
        df[col] = df[col].fillna("（未設定）").replace("", "（未設定）")
    df["has_price"] = df["code"].map(lambda c: "有" if c in price else "無")
    df["has_margin"] = df["code"].map(lambda c: "有" if c in margin else "無")
    df["has_indicator"] = df["code"].map(lambda c: "有" if c in indic else "無")
    return df


def dims():
    """各フィールドの取り得る値と件数（選択UI用）。"""
    df = build_frame()
    out = {"total": int(len(df)), "fields": []}
    for key, label in FIELDS.items():
        if key not in df.columns:
            continue
        vc = df[key].value_counts(dropna=False)
        out["fields"].append({
            "field": key, "label": label,
            "values": [{"value": str(v), "count": int(n)} for v, n in vc.items()],
        })
    return out


def evaluate(selections):
    """selections = {field: [選択値,…]}。各フィールド値を Green/White/Grey に分類して返す。
    返り値: {total, selected, fields:[{field,label,values:[{value,state,selected,total}]}], grey_stocks}
    """
    df = build_frame()
    if df.empty:
        return {"total": 0, "selected": 0, "fields": [], "grey_stocks": [],
                "note": "銘柄マスターが空です"}
    sel = {k: set(map(str, v)) for k, v in (selections or {}).items() if v}

    # 選択マスク：アクティブな各フィールドで「選択値のいずれかに一致」を全て満たす行（AND）
    mask = pd.Series(True, index=df.index)
    for field, vals in sel.items():
        if field in df.columns:
            mask &= df[field].astype(str).isin(vals)
    n_sel = int(mask.sum())
    selset = df[mask]

    fields = []
    for key, label in FIELDS.items():
        if key not in df.columns:
            continue
        chosen = sel.get(key, set())
        assoc_vals = set(selset[key].astype(str)) if n_sel else set()
        total_vc = df[key].astype(str).value_counts()
        sel_vc = selset[key].astype(str).value_counts() if n_sel else {}
        rows = []
        for v, tot in total_vc.items():
            if v in chosen:
                state = "green"
            elif v in assoc_vals:
                state = "white"
            else:
                state = "grey"
            rows.append({"value": v, "state": state,
                         "selected": int(sel_vc.get(v, 0)), "total": int(tot)})
        rows.sort(key=lambda r: ({"green": 0, "white": 1, "grey": 2}[r["state"]], -r["total"]))
        fields.append({"field": key, "label": label, "values": rows})

    # 「見えないデータ」＝選択に全くつながらない銘柄（グレー銘柄）の先頭
    grey = df[~mask]
    grey_stocks = [{"code": r["code"], "name": r.get("name") or ""}
                   for r in grey.head(200).to_dict("records")]
    return {"total": int(len(df)), "selected": n_sel,
            "fields": fields, "grey_stocks": grey_stocks,
            "grey_total": int(len(grey))}

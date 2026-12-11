# -*- coding: utf-8 -*-
"""
手持ちデータの注入。CSV / Excel を読んで prices / margins テーブルへ入れる。

目的：差分取得の起点（DBの最新日）を先に作っておき、スクレイピング量を減らす。
      理念1（相手サーバーを壊さない）と理念4（二度取りしない）の実装。

・列名は日本語・英語どちらでも自動判別（旧版の出力 Excel もそのまま入る）
・Excel は全シートを走査し、シートごとに種類を判定する
・policy="skip"      既存の (code, date) は上書きしない（既定。取得済みデータを守る）
  policy="overwrite" 手持ちデータで上書きする
"""

import io
import re

import pandas as pd

from . import bulk, store
from .utils import bare_code, jp_date_to_iso, to_num

_JP_DATE = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")


def _apply_date(filename, raw_grid):
    """個別銘柄信用残高表の「申込日」を決める。ファイル名のYYYYMMDD優先、無ければ本文の和暦日付。"""
    d = bulk._date_from_name(filename or "")
    if d:
        return d
    for i in range(min(40, len(raw_grid))):
        for v in raw_grid.iloc[i].tolist():
            s = str(v)
            if "申込" in s:
                m = _JP_DATE.search(s)
                if m:
                    return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    # 「申込」の文字が別セルの場合に備え、全体から最初の和暦日付を拾う
    for i in range(min(40, len(raw_grid))):
        for v in raw_grid.iloc[i].tolist():
            m = _JP_DATE.search(str(v))
            if m:
                return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return None

CODE_COLS = ("証券コード", "コード", "銘柄コード", "code", "Code", "ticker", "Ticker")
DATE_COLS = ("日付", "date", "Date", "年月日", "基準日")

PRICE_MAP = {
    "open": ("始値", "open", "Open"),
    "high": ("高値", "high", "High"),
    "low": ("安値", "low", "Low"),
    "close": ("終値", "close", "Close", "現在値"),
    "volume": ("出来高", "volume", "Volume", "売買高"),
    "adj_close": ("調整後終値", "adj_close", "Adj Close", "adjclose"),
}
MARGIN_MAP = {
    "sell": ("信用売残", "売残", "sell", "売り残"),
    "buy": ("信用買残", "買残", "buy", "買い残"),
    "sell_wow": ("売残前週比", "sell_wow", "売残増減"),
    "buy_wow": ("買残前週比", "buy_wow", "買残増減"),
    "ratio": ("信用倍率", "ratio", "貸借倍率"),
}
CODE_RE = re.compile(r"^(?:\d{3}[0-9A-Z]|\d{5})$")


def _find(cols, names):
    norm = {str(c).strip().replace("\n", "").replace(" ", ""): c for c in cols}
    for n in names:
        key = n.replace(" ", "")
        if key in norm:
            return norm[key]
    return None


def _detect(df):
    """列名から種類を判定。prices / margins / None"""
    cols = list(df.columns)
    if _find(cols, CODE_COLS) is None or _find(cols, DATE_COLS) is None:
        return None
    m = sum(1 for v in MARGIN_MAP.values() if _find(cols, v) is not None)
    p = sum(1 for v in PRICE_MAP.values() if _find(cols, v) is not None)
    if m >= 2 and m >= p:
        return "margins"
    if p >= 2:
        return "prices"
    return None


def _to_records(df, mapping):
    ccol, dcol = _find(df.columns, CODE_COLS), _find(df.columns, DATE_COLS)
    fields = {k: _find(df.columns, v) for k, v in mapping.items()}
    out, bad = {}, 0
    for _, r in df.iterrows():
        code = bare_code(str(r[ccol]).strip().upper())
        d = jp_date_to_iso(r[dcol]) or _date_fallback(r[dcol])
        if not CODE_RE.match(code) or not d:
            bad += 1
            continue
        rec = {"date": d}
        for k, c in fields.items():
            v = to_num(r[c]) if c is not None else None
            rec[k] = v if isinstance(v, (int, float)) else None
        out.setdefault(code, []).append(rec)
    return out, bad


def _date_fallback(v):
    """日付として読めれば ISO 文字列、読めなければ None。
    空欄は pandas で NaT になり、そのまま isoformat() すると "NaT" という
    文字列が返って日付のつもりで保存されてしまうため、必ず弾く。"""
    if v is None:
        return None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    try:
        stamp = pd.to_datetime(v)
    except Exception:
        return None
    if stamp is pd.NaT or pd.isna(stamp):
        return None
    try:
        return stamp.date().isoformat()
    except (AttributeError, ValueError):
        return None


def _frames_from_bytes(data, filename):
    name = (filename or "").lower()
    from .utils import excel_kind
    kind = excel_kind(data)                  # 名前ではなく中身で見分ける
    if kind == "xls" or (kind is None and name.endswith(".xls")):
        # pandas 3.0 は .xls を読めないので xlrd で全シートを直接開く
        import xlrd
        book = xlrd.open_workbook(file_contents=data)
        out = []
        for sh in book.sheets():
            rows = [[sh.cell_value(r, c) for c in range(sh.ncols)] for r in range(sh.nrows)]
            if not rows:
                continue
            df = pd.DataFrame(rows[1:], columns=rows[0]).astype(str)
            out.append((sh.name, df))
        return out
    if kind == "xlsx" or name.endswith((".xlsx", ".xlsm")):
        xls = pd.ExcelFile(io.BytesIO(data))
        return [(s, pd.read_excel(xls, sheet_name=s, dtype=str)) for s in xls.sheet_names]
    for enc in ("utf-8-sig", "cp932", "utf-8"):
        try:
            return [("CSV", pd.read_csv(io.StringIO(data.decode(enc)), dtype=str))]
        except UnicodeDecodeError:
            continue
    raise ValueError("文字コードを判別できません")


def import_bytes(data, filename, policy="skip", target=None):
    """戻り値: {"sheets": [...], "prices": n, "margins": n, "skipped_rows": n, "codes": n}

    target を渡すと書き込み先をそちらに差し替える。検品ページの下見（実際には
    書き込まず、何がどう変わるかだけ見る）で使う。未指定なら本物のDBに書く。"""
    sink = target if target is not None else store
    frames = _frames_from_bytes(data, filename)
    report = {"sheets": [], "prices": 0, "margins": 0, "margin_detail": 0,
              "invalid_rows": 0, "codes": set(), "range": {}}
    for sheet, df in frames:
        df = df.dropna(how="all")
        # 個別銘柄信用取引残高表（多段ヘッダー）の判定 → margin_detail へ申込日付きで蓄積
        raw_grid = pd.DataFrame([list(df.columns)] + df.values.tolist())
        md = bulk.parse_mtdaily(raw_grid)
        if md is not None and not md.empty:
            mdate = _apply_date(filename, raw_grid)
            if not mdate:
                report["sheets"].append({"sheet": sheet, "kind": "信用残内訳(申込日不明でスキップ)",
                                         "rows": len(md)})
                continue
            n = 0
            for rec in md.to_dict("records"):
                code = rec.get("証券コード")
                if not code:
                    continue
                sink.upsert_margin_detail(code, mdate, {k: v for k, v in rec.items()
                                                         if k != "証券コード"})
                report["codes"].add(code)
                n += 1
            report["margin_detail"] += n
            lo, hi = report["range"].get("margin_detail", (None, None))
            report["range"]["margin_detail"] = (min([x for x in (lo, mdate) if x]),
                                                max([x for x in (hi, mdate) if x]))
            report["sheets"].append({"sheet": sheet, "kind": "margin_detail",
                                     "rows": len(md), "written": n, "date": mdate})
            continue
        kind = _detect(df)
        if kind is None:
            report["sheets"].append({"sheet": sheet, "kind": "対象外", "rows": len(df)})
            continue
        mapping = PRICE_MAP if kind == "prices" else MARGIN_MAP
        by_code, bad = _to_records(df, mapping)
        n = 0
        for code, rows in by_code.items():
            ow = policy == "overwrite"
            if kind == "prices":
                n += sink.upsert_prices(code, rows, overwrite=ow)
            else:
                n += sink.upsert_margins(code, rows, overwrite=ow)
            report["codes"].add(code)
            ds = [r["date"] for r in rows]
            lo, hi = report["range"].get(kind, (None, None))
            report["range"][kind] = (min([x for x in (lo, min(ds)) if x]),
                                     max([x for x in (hi, max(ds)) if x]))
        report[kind] += n
        report["invalid_rows"] += bad
        report["sheets"].append({"sheet": sheet, "kind": kind, "rows": len(df),
                                 "written": n, "codes": len(by_code)})
    report["codes"] = len(report["codes"])
    report["range"] = {k: {"from": v[0], "to": v[1]} for k, v in report["range"].items()}
    return report


def import_file(path, policy="skip"):
    """CSV / Excel / 別の quantsniper.db を取り込む。"""
    import os as _os
    if not _os.path.isfile(path):
        raise FileNotFoundError(f"ファイルが見つかりません: {path}")
    if not path.lower().endswith((".db", ".csv", ".txt", ".xlsx", ".xlsm", ".xls")):
        raise ValueError("対応形式は .db / .csv / .xlsx / .xls です")
    if path.lower().endswith(".db"):
        return {"db": store.merge_database(path, overwrite=(policy == "overwrite"))}
    with open(path, "rb") as f:
        return import_bytes(f.read(), path, policy)

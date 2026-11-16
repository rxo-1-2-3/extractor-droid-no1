# -*- coding: utf-8 -*-
"""
銘柄一覧ファイルの読み取り。2つの形式を自動判別する。

  1. JPX「東証上場銘柄一覧」(data_j.xls / .xlsx)
     日付 / コード / 銘柄名 / 市場・商品区分 / 33業種コード / 33業種区分
     / 17業種コード / 17業種区分 / 規模コード / 規模区分
  2. コードと銘柄名だけの2列ファイル（見出しの有無を問わない）
"""

import io
import re

import pandas as pd

MASTER_CODE_RE = re.compile(r"^(?:\d{3}[0-9A-Z]|\d{5}|[A-Z]{1,5})$")

CODE_KEYS = ("コード", "銘柄コード", "証券コード", "code", "Code", "Local Code", "LocalCode")
NAME_KEYS = ("銘柄名", "名称", "会社名", "name", "Name")
JPX_MAP = {
    "市場・商品区分": "market", "市場区分": "market",
    "33業種区分": "sector33", "17業種区分": "sector17",
    "規模区分": "scale", "日付": "listed_on",
}


def looks_like_code(v):
    return bool(MASTER_CODE_RE.match(str(v).strip().upper()))


def _clean(v):
    s = str(v).strip()
    return None if s in ("", "-", "nan", "None", "NaN") else s


def _read_frame(data, filename=""):
    """bytes を DataFrame にする。CSVは文字コードを順に試す。"""
    name = (filename or "").lower()
    if name.endswith((".xlsx", ".xlsm", ".xls")):
        from .utils import read_excel_bytes
        return read_excel_bytes(data, filename), None
    for enc in ("utf-8-sig", "cp932", "utf-8"):
        try:
            return pd.read_csv(io.StringIO(data.decode(enc)), dtype=str), enc
        except UnicodeDecodeError:
            continue
        except pd.errors.ParserError:
            continue
    raise ValueError("文字コードを判別できません")


def parse_frame(df, data=None, filename="", enc=None):
    """DataFrame から [{code, name, ...}] と形式名を返す。"""
    cols = {str(c).strip(): c for c in df.columns}
    ccol = next((cols[k] for k in CODE_KEYS if k in cols), None)
    ncol = next((cols[k] for k in NAME_KEYS if k in cols), None)

    if ccol is None or ncol is None:
        # 見出しの無いファイル。1行目が見出しとして消えているので読み直す
        if df.shape[1] < 2:
            raise ValueError("コードと銘柄名の2列が必要です")
        if data is not None and looks_like_code(df.columns[0]):
            name = (filename or "").lower()
            if name.endswith((".xlsx", ".xlsm", ".xls")):
                from .utils import read_excel_bytes
                df = read_excel_bytes(data, filename, header=None)
            else:
                df = pd.read_csv(io.StringIO(data.decode(enc or "utf-8-sig")),
                                 header=None, dtype=str)
        ccol, ncol = df.columns[0], df.columns[1]
        extra = {}
        kind = "2列"
    else:
        extra = {cols[k]: v for k, v in JPX_MAP.items() if k in cols}
        kind = "JPX上場銘柄一覧" if "market" in extra.values() else "コード+銘柄名"

    recs = []
    for _, row in df.iterrows():
        code = row[ccol]
        if pd.isna(code) or not looks_like_code(code):
            continue
        r = {"code": str(code).strip().upper(), "name": _clean(row[ncol])}
        for src, dst in extra.items():
            r[dst] = _clean(row[src])
        recs.append(r)
    return recs, kind


def read_stock_file(path):
    with open(path, "rb") as f:
        data = f.read()
    df, enc = _read_frame(data, path)
    return parse_frame(df, data, path, enc)


def read_stock_bytes(data, filename):
    df, enc = _read_frame(data, filename)
    return parse_frame(df, data, filename, enc)

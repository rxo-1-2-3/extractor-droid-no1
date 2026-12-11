# -*- coding: utf-8 -*-
"""日証協「株券等貸借取引状況（週間）」の銘柄別明細を積んでおく場所。

なぜ表（xlsx）ではなく SQLite か
  半期アーカイブは 2011年から31本・1本に週×3種で約78ファイル。銘柄別の明細は
  1週あたり 新規 約7,700行 + 残高 約8,300行 なので、全部で約1,300万行になる。
  Excel は1シート104万行まで・1ファイル数千シートは開けないので、表には入らない。
  2026-12-12 の実行では、読めた5%ぶんだけで出力xlsxが96MBになっていた。

持ち方
  data/jsda_lending.sqlite（本番DBとは別のファイル。消しても原本zipから作り直せる）
    weekly … 1週×区分×市場×銘柄×担保 で1行。数値は12列（新規も残高も同じ並び）
    status … 状況表（j）を行ごとにそのまま（列がばらばらなので JSON の文字で持つ）
    files  … 読み込んだファイル（同じファイルを二度読まない）

12列の並び（元の表の左からの順。新規と残高で見出しの言葉だけ違う）
  貸付 / 借入（自己）/ 借入（転貸）それぞれに 数量・数量の前週比・金額・金額の前週比
  新規（s）では「新規貸付成約高」「新規借入成約高（自己）」…、残高（z）では
  「貸付残高」「借入残高（自己）」… が元の見出し。
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime

import pandas as pd

from .settings import DATA_DIR

DB_PATH = os.path.join(DATA_DIR, "jsda_lending.sqlite")
SUMMARY_SHEET = "貸借アーカイブ_取込状況"

MEASURES = ["貸付_数量", "貸付_数量_前週比", "貸付_金額", "貸付_金額_前週比",
            "借入自己_数量", "借入自己_数量_前週比", "借入自己_金額", "借入自己_金額_前週比",
            "借入転貸_数量", "借入転貸_数量_前週比", "借入転貸_金額", "借入転貸_金額_前週比"]
_SQL_COLS = [f"m{i}" for i in range(len(MEASURES))]
KIND_LABEL = {"s": "新規", "z": "残高"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS weekly (
    code TEXT NOT NULL, kind TEXT NOT NULL, market TEXT NOT NULL,
    date INTEGER NOT NULL, collateral TEXT NOT NULL DEFAULT '',
    %s,
    PRIMARY KEY (code, kind, market, date, collateral)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS names (
    code TEXT PRIMARY KEY, name TEXT, date INTEGER
);
CREATE TABLE IF NOT EXISTS status (
    date INTEGER NOT NULL, rownum INTEGER NOT NULL, cells TEXT,
    PRIMARY KEY (date, rownum)
);
CREATE TABLE IF NOT EXISTS files (
    name TEXT PRIMARY KEY, date TEXT, kind TEXT, rows INTEGER, src TEXT, loaded_at TEXT
);
""" % ",\n    ".join(f"{c} NUMERIC" for c in _SQL_COLS)


def connect(path=None):
    path = path or DB_PATH
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript(_SCHEMA)
    return con


def loaded(con, name):
    """そのファイル（zip内の名前）をもう読み込んだか。"""
    return con.execute("SELECT 1 FROM files WHERE name=?", (name,)).fetchone() is not None


def mark(con, name, date8, kind, rows, src=""):
    con.execute("INSERT OR REPLACE INTO files VALUES (?,?,?,?,?,?)",
                (name, _iso(date8), kind, int(rows), src,
                 datetime.now().isoformat(timespec="seconds")))


def _iso(date8):
    d = str(date8)
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 and d.isdigit() else d


def _d8(date8):
    """20250704 の整数（DBの中の週）。"""
    d = str(date8).replace("-", "")
    return int(d) if len(d) == 8 and d.isdigit() else 0


def _sqliso(col):
    """DBの整数の週を 2025-07-04 の形で返すSQL式。"""
    return (f"substr({col},1,4)||'-'||substr({col},5,2)||'-'||substr({col},7,2)")


def _num(v):
    if v is None:
        return None
    s = str(v).replace(",", "").strip()
    if s in ("", "nan", "None", "-", "－", "―"):
        return None
    try:
        x = float(s)
    except ValueError:
        return None
    return int(x) if x.is_integer() else x        # 整数で持つと容量が半分以下になる


def market_of(sub):
    """シート名（「残高（株券等（上場））」「取引所」「その他」）から 上場/その他。"""
    s = str(sub or "")
    return "その他" if "その他" in s else "上場"


def ingest_frame(con, date8, kind, market, df):
    """kabutaiw.tidy の表を積む。同じ週・区分・市場・銘柄・担保は上書き。返り値は行数。"""
    if df is None or df.empty or "証券コード" not in df.columns:
        return 0
    cols = list(df.columns)
    try:
        start = cols.index("担保") + 1
    except ValueError:
        start = 4                                     # 証券コード・銘柄名・コード・担保
    mcols = cols[start:start + len(MEASURES)]
    has_coll = "担保" in df.columns
    d8 = _d8(date8)
    rows, names = [], {}
    for r in df.itertuples(index=False):
        rec = dict(zip(cols, r))
        code = str(rec.get("証券コード") or "").strip()
        if not code:
            continue
        vals = [_num(rec.get(c)) for c in mcols] + [None] * (len(MEASURES) - len(mcols))
        rows.append((code, kind, market, d8,
                     str(rec.get("担保") or "") if has_coll else "", *vals))
        nm = str(rec.get("銘柄名") or "").strip()
        if nm and nm.lower() != "nan":
            names[code] = nm
    con.executemany(
        f"INSERT OR REPLACE INTO weekly VALUES ({','.join('?' * (5 + len(MEASURES)))})", rows)
    # 銘柄名は1銘柄1行（週ごとに持つと容量が膨らむ）。新しい週の名前が勝つ
    con.executemany(
        "INSERT INTO names VALUES (?,?,?) ON CONFLICT(code) DO UPDATE SET "
        "name=excluded.name, date=excluded.date WHERE excluded.date >= names.date",
        [(c, n, d8) for c, n in names.items()])
    return len(rows)


def ingest_status(con, date8, df):
    """状況表（j）。行ごとに値の並びをそのまま持つ。"""
    if df is None or df.empty:
        return 0
    rows = []
    for i, r in enumerate(df.itertuples(index=False)):
        cells = ["" if (v is None or (isinstance(v, float) and v != v)) else str(v) for v in r]
        if any(cells):
            rows.append((_d8(date8), i, json.dumps(cells, ensure_ascii=False)))
    con.executemany("INSERT OR REPLACE INTO status VALUES (?,?,?)", rows)
    return len(rows)


def summary(con):
    """取り込んだ範囲の一覧（年ごと）。"""
    q = f"""SELECT substr(date,1,4) AS 年, COUNT(DISTINCT date) AS 週数,
                  SUM(kind='s') AS 新規の行数, SUM(kind='z') AS 残高の行数,
                  COUNT(DISTINCT code) AS 銘柄数,
                  {_sqliso('MIN(date)')} AS 最初の週, {_sqliso('MAX(date)')} AS 最後の週
           FROM weekly GROUP BY 年 ORDER BY 年"""
    return pd.read_sql_query(q, con)


def span(con):
    r = con.execute("SELECT MIN(date), MAX(date), COUNT(*), COUNT(DISTINCT code) FROM weekly").fetchone()
    return {"from": _iso(r[0]) if r[0] else None, "to": _iso(r[1]) if r[1] else None,
            "rows": r[2] or 0, "codes": r[3] or 0}


def history(con, code, kind="z", market="上場"):
    """1銘柄の週次の推移（担保の区別は足し合わせる）。"""
    sel = ", ".join(f"SUM({c}) AS \"{m}\"" for c, m in zip(_SQL_COLS, MEASURES))
    q = (f"SELECT {_sqliso('w.date')} AS 週, n.name AS 銘柄名, {sel} FROM weekly w "
         "LEFT JOIN names n ON n.code = w.code "
         "WHERE w.code=? AND w.kind=? AND w.market=? GROUP BY w.date ORDER BY w.date")
    return pd.read_sql_query(q, con, params=(str(code), kind, market))

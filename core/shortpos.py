# -*- coding: utf-8 -*-
"""空売り残高（JPX 公衆縦覧・0.5%以上の報告）を積み上げて、銘柄ごとの総量を出す。

なぜ積み上げるのか
  JPX が毎日出す YYYYMMDD_Short_Positions.xls には、その日に報告があった分
  （新規・0.1%以上の増減・0.5%割れ）しか載らない。何か月も動いていない機関の
  残高はその日のファイルに出てこない。だから「今どの機関がどれだけ売っているか」は、
  毎日のファイルを積み上げて、機関ごとの最新の報告を持ち続けないと分からない。

持ち方
  data/short_positions.sqlite（本番DBとは別のファイル。消しても原本から作り直せる）
    reports … 1報告1行。同じ報告（銘柄・空売り者・委託者・信託財産・計算年月日）は1行
    files   … 読み込んだファイル（同じファイルを二度読まない）

総量の決め方
  銘柄×空売り者×委託者×信託財産ごとに、計算年月日がいちばん新しい報告を取る。
  その割合が 0.5% 未満なら「報告の義務がなくなった＝もう数えない」。
  **積み上げを始める前から動いていない残高は分からない。** 出力に「蓄積開始日」を付ける。
"""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime

import pandas as pd

from .settings import DATA_DIR

DB_PATH = os.path.join(DATA_DIR, "short_positions.sqlite")
THRESHOLD = 0.5          # %。これ未満の最新報告は「残高なし」とみなす
SUMMARY_SHEET = "空売り残高_蓄積_銘柄別"
HOLDERS_SHEET = "空売り残高_蓄積_機関別"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
    code TEXT NOT NULL, name TEXT, seller TEXT NOT NULL, seller_addr TEXT,
    trustee TEXT NOT NULL DEFAULT '', fund TEXT NOT NULL DEFAULT '',
    calc_date TEXT NOT NULL, pub_date TEXT, ratio REAL, qty INTEGER, units INTEGER,
    prev_date TEXT, prev_ratio REAL, note TEXT, src TEXT,
    PRIMARY KEY (code, seller, trustee, fund, calc_date)
);
CREATE TABLE IF NOT EXISTS files (
    name TEXT PRIMARY KEY, pub_date TEXT, rows INTEGER, loaded_at TEXT
);
"""


def connect(path=None):
    path = path or DB_PATH
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript(_SCHEMA)
    return con


def loaded(con, name):
    """そのファイルをもう読み込んだか。"""
    return con.execute("SELECT 1 FROM files WHERE name=?", (name,)).fetchone() is not None


def ingest(con, df, src_name):
    """parse_short_positions の表を積む。同じ報告は上書き（後から読んだ公表分が勝つ）。
    返り値は積んだ行数。"""
    if df is None or df.empty:
        return 0

    def s(v):
        return "" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v)

    def f(v):
        try:
            return None if v is None or pd.isna(v) else float(v)
        except (TypeError, ValueError):
            return None

    def i(v):
        x = f(v)
        return None if x is None else int(x)
    rows = [(s(r.get("銘柄コード")), s(r.get("銘柄名")), s(r.get("空売り者")), s(r.get("空売り者_住所")),
             s(r.get("委託者")), s(r.get("信託財産")), s(r.get("計算年月日")), s(r.get("公表日")),
             f(r.get("空売り残高割合(%)")), i(r.get("空売り残高数量")), i(r.get("空売り残高売買単位数")),
             s(r.get("直近計算年月日")), f(r.get("直近空売り残高割合(%)")), s(r.get("備考")), src_name)
            for r in df.to_dict("records") if s(r.get("銘柄コード")) and s(r.get("計算年月日"))]
    con.executemany("INSERT OR REPLACE INTO reports VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    pub = s(df["公表日"].iloc[0]) if "公表日" in df.columns else ""
    con.execute("INSERT OR REPLACE INTO files VALUES (?,?,?,?)",
                (src_name, pub, len(rows), datetime.now().isoformat(timespec="seconds")))
    con.commit()
    return len(rows)


def span(con):
    """(蓄積開始日, 最終公表日, ファイル数)。"""
    r = con.execute("SELECT MIN(pub_date), MAX(pub_date), COUNT(*) FROM files").fetchone()
    return (r[0] or "", r[1] or "", r[2] or 0)


def holders(con, as_of=None):
    """機関ごとの最新の報告のうち、0.5%以上のもの（＝今も残っている空売り）。"""
    q = """
    SELECT r.* FROM reports r
    JOIN (SELECT code, seller, trustee, fund, MAX(calc_date) AS d FROM reports
          {where} GROUP BY code, seller, trustee, fund) m
      ON r.code=m.code AND r.seller=m.seller AND r.trustee=m.trustee AND r.fund=m.fund
     AND r.calc_date=m.d
    """.format(where="WHERE calc_date <= ?" if as_of else "")
    df = pd.read_sql_query(q, con, params=(as_of,) if as_of else ())
    df = df[df["ratio"].fillna(0) >= THRESHOLD].copy()
    df = df.rename(columns={"code": "銘柄コード", "name": "銘柄名", "seller": "空売り者",
                            "seller_addr": "空売り者_住所", "trustee": "委託者", "fund": "信託財産",
                            "calc_date": "計算年月日", "pub_date": "公表日", "ratio": "空売り残高割合(%)",
                            "qty": "空売り残高数量", "units": "空売り残高売買単位数",
                            "prev_date": "直近計算年月日", "prev_ratio": "直近空売り残高割合(%)",
                            "note": "備考", "src": "元ファイル"})
    return df.sort_values(["銘柄コード", "空売り残高割合(%)"], ascending=[True, False]).reset_index(drop=True)


def summary(con, as_of=None):
    """銘柄ごとに1行：今も残っている空売り（0.5%以上）の機関数・割合の合計・数量の合計など。"""
    h = holders(con, as_of)
    start, last, nfiles = span(con)
    if h.empty:
        return pd.DataFrame()
    rows = []
    for code, g in h.groupby("銘柄コード", sort=False):
        top = g.iloc[0]
        rows.append({
            "銘柄コード": code, "銘柄名": g["銘柄名"].iloc[0],
            "機関数": g["空売り者"].nunique(), "報告数": len(g),
            "割合の合計(%)": round(float(g["空売り残高割合(%)"].sum()), 4),
            "数量の合計": int(g["空売り残高数量"].fillna(0).sum()),
            "割合が最大の機関": top["空売り者"], "最大の割合(%)": float(top["空売り残高割合(%)"]),
            "最新の計算年月日": g["計算年月日"].max(), "いちばん古い報告の計算年月日": g["計算年月日"].min(),
            "蓄積開始日": start, "最終公表日": last,
        })
    out = pd.DataFrame(rows)
    return out.sort_values("割合の合計(%)", ascending=False).reset_index(drop=True)


def ingest_and_summarize(df, src_name, path=None):
    """日々の取得から呼ぶ：今日の分を積んで、(銘柄別, 機関別, (開始日, 最終日, 件数)) を返す。"""
    con = connect(path)
    try:
        ingest(con, df, src_name)
        return summary(con), holders(con), span(con)
    finally:
        con.close()

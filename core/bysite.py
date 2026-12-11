# -*- coding: utf-8 -*-
"""取得先（サイト）別のDBを作る。

quantsniper.db は複数の取得元（JPX公式・Yahoo・日証金・PTS・JSDA・JAX・ODX）を
1本に統合して持っている（理念3＝取得したデータを失わないための設計。source列や
bulk_files で取得元を記録しつつ、prices/margins は値幅優先規則で1行にまとめている）。

このモジュールはその統合DBを「読むだけ」で、サイトごとに分けた“派生”のSQLiteファイル
（data/by_source/<取得先>.db）を新しく作る。本番の quantsniper.db には一切書き込まない。

分け方:
  - prices / indicators … source列（J=JPX公式／Y=Yahoo）でそのまま振り分けてコピー
  - margins / margin_detail … source列を持たないため、取得先別には分けられない
    （どのテーブルも取得元の記録がない。推測で割り振らず、その旨を _meta に明記する）
  - bulk_files に登録された一括DL原本（taisyaku・pts・jsda・jax・odx・jpxのHTML/CSV配布物）
    … source・sheet ごとに読み込み、CSV/Excelはテーブルとして取り込む。
      PDFなど表に変換していない原本はパスだけ `_raw_files` に記録する（内容は失わない）。
"""

import os
import re
import sqlite3

import pandas as pd

from . import store
from .settings import DATA_DIR

OUT_DIR = os.path.join(DATA_DIR, "by_source")                # 追記型の履歴（取得のたびに増える。消さない）
SNAPSHOT_DIR = os.path.join(OUT_DIR, "snapshot")            # build() が毎回作り直す「今の姿」

# bulk_files の source名 → 分かりやすい日本語ラベル（_meta用。無ければsourceそのまま）
SRC_LABEL = {
    "jpx": "JPX公式（配布ファイル・HTML表）", "yahoo": "Yahoo!ファイナンス",
    "taisyaku": "日証金（貸借取引）", "pts": "Japannext PTS", "jsda": "JSDA",
    "jax": "JAX（夜間PTS）", "odx": "ODX",
}

_TABLE_SAFE = re.compile(r"[^0-9A-Za-z_一-鿿぀-ゟ゠-ヿ]")


def _safe_table(name):
    name = _TABLE_SAFE.sub("_", str(name)).strip("_")
    return name or "table"


def _new_conn(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        os.remove(path)               # 毎回作り直す（派生物なので差分更新はしない）
    return sqlite3.connect(path)


def _write_meta(conn, rows):
    conn.execute("CREATE TABLE _meta(key TEXT PRIMARY KEY, value TEXT)")
    conn.executemany("INSERT INTO _meta VALUES(?,?)", rows)


def _split_price_like(table, col_source="source"):
    """prices/indicatorsをsource列でJ/Yに分け、{source_initial: DataFrame} を返す。"""
    rows = store.fetch_prices() if table == "prices" else store.fetch_indicators(latest_only=False)
    if not rows:
        return {}
    df = pd.DataFrame(rows)
    if col_source not in df.columns:
        return {"?": df}
    out = {}
    for src, g in df.groupby(df[col_source].fillna("?")):
        out[str(src) or "?"] = g.drop(columns=[]).reset_index(drop=True)
    return out


def _read_raw_file(path):
    """bulk_filesに登録された原本をDataFrameにする（CSV/Excelのみ。その他はNone）。"""
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".csv":
            for enc in ("utf-8-sig", "cp932", "utf-8"):
                try:
                    return pd.read_csv(path, encoding=enc, dtype=str)
                except UnicodeDecodeError:
                    continue
        elif ext in (".xlsx", ".xlsm", ".xls"):
            from .utils import read_excel_frames
            with open(path, "rb") as fh:
                return read_excel_frames(fh.read(), sheet_name=0, header=0, dtype=str)
    except Exception:
        return None
    return None


INIT_SRC = {"J": "jpx", "Y": "yahoo"}        # prices/indicatorsのsource列（頭文字）→ 取得先名


def _target_name(init):
    """prices/indicatorsのsource値→取得先DB名。J/Y以外（空・NULL・想定外）はunknownにまとめる
    （黙って捨てない＝理念3）。"""
    return INIT_SRC.get(init, "unknown")


def _grouped_by_target(by_init):
    """{頭文字: DataFrame} を {取得先名: DataFrame}（同じ取得先名は連結）にする。"""
    out = {}
    for k, df in by_init.items():
        name = _target_name(k)
        out[name] = pd.concat([out[name], df]) if name in out else df
    return out


def build(sources=None, out_dir=None):
    """取得先別のDBを作る。sources（例 ["jpx","yahoo","taisyaku"]）を指定すればそれだけ作る。
    戻り値: [{"source": .., "path": .., "tables": N, "rows": N, "note": ..}, ...]"""
    out_dir = out_dir or SNAPSHOT_DIR
    os.makedirs(out_dir, exist_ok=True)
    report = []

    # ① prices/indicators（source列あり）→ J=jpx, Y=yahoo。それ以外はunknownにまとめる（捨てない）
    price_by_tgt = _grouped_by_target(_split_price_like("prices"))
    ind_by_tgt = _grouped_by_target(_split_price_like("indicators"))

    # ② bulk_files（source・sheetごとの一括DL原本）を取得先ごとにまとめる
    bulk = store.all_bulk_files()
    bulk_by_src = {}
    for r in bulk:
        bulk_by_src.setdefault(r["source"], []).append(r)

    targets = sorted(sources) if sources else sorted(
        set(price_by_tgt) | set(ind_by_tgt) | set(bulk_by_src))

    for src in targets:
        path = os.path.join(out_dir, f"{src}.db")
        conn = _new_conn(path)
        n_tables, n_rows = 0, 0
        meta = [("source", src), ("label", SRC_LABEL.get(src, src)),
                ("作成元", "quantsniper.db（読み取りのみ・本番には書き込んでいません）")]
        if src == "unknown":
            meta.append(("注意", "prices/indicatorsのsource列が空／未対応の値だった行をまとめたもの"
                                 "（捨てずにここに入れています。本来JかYのはずの行です）"))

        if src in price_by_tgt:
            df = price_by_tgt[src]
            df.to_sql("prices", conn, index=False)
            n_tables += 1; n_rows += len(df)
        if src in ind_by_tgt:
            df = ind_by_tgt[src]
            df.to_sql("indicators", conn, index=False)
            n_tables += 1; n_rows += len(df)

        # bulk_files：一括DL原本（CSV/Excelはテーブルへ、その他はパスだけ記録）
        raw_meta, n_missing = [], 0
        for r in bulk_by_src.get(src, []):
            tname = _safe_table(r["sheet"] or "data")
            missing = not os.path.exists(r["path"])
            df = None if missing else _read_raw_file(r["path"])
            if df is not None and len(df):
                try:
                    df.to_sql(tname, conn, if_exists="replace", index=False)
                    n_tables += 1; n_rows += len(df)
                    continue
                except Exception:
                    pass
            if missing:
                n_missing += 1
            raw_meta.append((r["sheet"], r["path"], r["fetched_on"], r.get("rows"),
                             "ファイルが見つかりません" if missing else ""))
        if raw_meta:
            conn.execute("CREATE TABLE _raw_files"
                         "(sheet TEXT, path TEXT, fetched_on TEXT, rows INTEGER, note TEXT)")
            conn.executemany("INSERT INTO _raw_files VALUES(?,?,?,?,?)", raw_meta)
            note = f"{len(raw_meta)}件（表に変換できない形式。_raw_filesにパスを記録。中身は消していません）"
            if n_missing:
                note += f"／うち{n_missing}件はファイル自体が見つからない（削除済み・環境再作成等）"
            meta.append(("raw_files_not_tabulated", note))

        meta.append(("margins_margin_detail",
                     "取得元（source列）を記録していないテーブルのため、このDBには分けて入れていません。"
                     "必要なら quantsniper.db の margins/margin_detail をそのまま参照してください。"))
        _write_meta(conn, meta)
        conn.commit()
        conn.close()
        report.append({"source": src, "label": SRC_LABEL.get(src, src), "path": path,
                        "tables": n_tables, "rows": n_rows,
                        "raw_only": len(raw_meta)})
    return report


# ── 追記型（取得のたびに自動で呼ばれる）──────────────────────────────────────
_COLS = {
    "prices": ["code", "date", "open", "high", "low", "close", "volume", "adj_close", "updated_at", "source"],
    "indicators": ["code", "date", "name", "payload", "source", "updated_at"],
}
_BULK_COLS = ["id", "source", "sheet", "path", "rows", "fetched_on", "fetched_at", "sha256", "source_url"]


def _open_hist(path):
    """追記型DBを開く（無ければ作る）。既存の中身は絶対に消さない。"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.execute("CREATE TABLE IF NOT EXISTS prices(code TEXT, date TEXT, open REAL, high REAL, low REAL,"
                 " close REAL, volume REAL, adj_close REAL, updated_at TEXT, source TEXT, captured_at TEXT,"
                 " UNIQUE(code, date, updated_at))")
    conn.execute("CREATE TABLE IF NOT EXISTS indicators(code TEXT, date TEXT, name TEXT, payload TEXT,"
                 " source TEXT, updated_at TEXT, captured_at TEXT, UNIQUE(code, date, updated_at))")
    conn.execute("CREATE TABLE IF NOT EXISTS bulk_files_log(id INTEGER PRIMARY KEY, source TEXT, sheet TEXT,"
                 " path TEXT, rows INTEGER, fetched_on TEXT, fetched_at TEXT, sha256 TEXT, source_url TEXT,"
                 " captured_at TEXT)")
    return conn


def _mark_path(out_dir):
    return os.path.join(out_dir, "_mark.json")


def _read_marks(out_dir):
    import json
    try:
        with open(_mark_path(out_dir), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _write_marks(out_dir, marks):
    import json
    tmp = _mark_path(out_dir) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(marks, f, ensure_ascii=False)
    os.replace(tmp, _mark_path(out_dir))


def append_new(out_dir=None):
    """本番DBの「前回以降に増えた／更新された行」を、取得先別DB（追記型）に足す。
    - 古い版は消さない（同じ銘柄・日付の値が後で変わっても、変わる前の版が履歴として残る）
    - 本番DBは読み取りのみ。重複は UNIQUE(code,date,updated_at) と INSERT OR IGNORE で防ぐ
      （前回の続きは out_dir/_mark.json。壊れても全件読み直すだけで二重には入らない）
    - prices/indicators は source 列（J=jpx / Y=yahoo。空や未対応は unknown）、
      bulk_files は登録の source で振り分ける
    戻り値: {取得先: {"prices": 追加行数, "indicators": .., "bulk_files": ..}}"""
    from datetime import datetime
    out_dir = out_dir or OUT_DIR
    now = datetime.now().isoformat(timespec="seconds")
    marks = _read_marks(out_dir)
    new_marks = dict(marks)
    added, conns = {}, {}

    def conn_for(name):
        if name not in conns:
            conns[name] = _open_hist(os.path.join(out_dir, f"{name}.db"))
        return conns[name]

    def bump(name, key):
        added.setdefault(name, {"prices": 0, "indicators": 0, "bulk_files": 0})[key] += 1

    try:
        for table in ("prices", "indicators"):
            cols = _COLS[table]
            sql = (f"INSERT OR IGNORE INTO {table}({','.join(cols)},captured_at)"
                   f" VALUES({','.join('?' * len(cols))},?)")
            top = marks.get(table) or ""
            for r in store.rows_since(table, marks.get(table)):
                name = _target_name(r.get("source"))
                if conn_for(name).execute(sql, [r.get(k) for k in cols] + [now]).rowcount:
                    bump(name, table)
                top = max(top, r.get("updated_at") or "")
            if top:
                new_marks[table] = top
        top = int(marks.get("bulk_files") or 0)
        sql = (f"INSERT OR IGNORE INTO bulk_files_log({','.join(_BULK_COLS)},captured_at)"
               f" VALUES({','.join('?' * len(_BULK_COLS))},?)")
        for r in store.rows_since("bulk_files", top or None):
            name = r["source"] or "unknown"
            if conn_for(name).execute(sql, [r.get(k) for k in _BULK_COLS] + [now]).rowcount:
                bump(name, "bulk_files")
            top = max(top, int(r["id"]))
        if top:
            new_marks["bulk_files"] = top
        for c in conns.values():
            c.commit()
        if new_marks != marks:
            os.makedirs(out_dir, exist_ok=True)
            _write_marks(out_dir, new_marks)      # DBへの追記が全部成功した後にだけ進める
    finally:
        for c in conns.values():
            c.close()
    return added

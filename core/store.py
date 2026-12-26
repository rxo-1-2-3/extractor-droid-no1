# -*- coding: utf-8 -*-
"""
SQLite 永続化層。理念3(データを失わない)と理念4(二度取りしない)の実体。

  prices        株価時系列          PK(code, date)
  margins       信用残高            PK(code, date)
  indicators    最新指標(daily)     PK(code, date)
  bulk_files    一括DLの取得記録
  jobs          ジョブ履歴
  failures      失敗銘柄
"""

import json
import os
import re
import sqlite3
import threading
import unicodedata
from datetime import datetime

from .settings import DB_PATH

_LOCK = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS prices(
  code TEXT NOT NULL, date TEXT NOT NULL,
  open REAL, high REAL, low REAL, close REAL,
  volume REAL, adj_close REAL,
  updated_at TEXT, PRIMARY KEY(code, date));

CREATE TABLE IF NOT EXISTS margins(
  code TEXT NOT NULL, date TEXT NOT NULL,
  sell REAL, buy REAL, sell_wow REAL, buy_wow REAL, ratio REAL,
  updated_at TEXT, PRIMARY KEY(code, date));

CREATE TABLE IF NOT EXISTS indicators(
  code TEXT NOT NULL, date TEXT NOT NULL,
  name TEXT, payload TEXT, source TEXT,
  updated_at TEXT, PRIMARY KEY(code, date));

CREATE TABLE IF NOT EXISTS margin_detail(
  code TEXT NOT NULL, date TEXT NOT NULL,
  payload TEXT, updated_at TEXT, PRIMARY KEY(code, date));

-- TradingViewスクリーナー取得値（統合マスター連結用の専用テーブル。既存テーブルは汚さない）
CREATE TABLE IF NOT EXISTS tv_screener(
  code TEXT NOT NULL, date TEXT NOT NULL,
  payload TEXT, updated_at TEXT, PRIMARY KEY(code, date));

CREATE TABLE IF NOT EXISTS stocks(
  code TEXT PRIMARY KEY, name TEXT,
  market TEXT, sector33 TEXT, sector17 TEXT, scale TEXT,
  listed_on TEXT, updated_at TEXT);

CREATE INDEX IF NOT EXISTS ix_stocks_market ON stocks(market);
CREATE INDEX IF NOT EXISTS ix_stocks_s33    ON stocks(sector33);

CREATE TABLE IF NOT EXISTS bulk_files(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source TEXT, sheet TEXT, path TEXT, rows INTEGER,
  fetched_on TEXT, fetched_at TEXT);

CREATE TABLE IF NOT EXISTS jobs(
  id TEXT PRIMARY KEY, mode TEXT, state TEXT,
  total INTEGER, done INTEGER, rows INTEGER,
  started_at TEXT, finished_at TEXT, file TEXT, note TEXT);

CREATE TABLE IF NOT EXISTS watchlist(
  code TEXT PRIMARY KEY, note TEXT, added_at TEXT);

CREATE TABLE IF NOT EXISTS acquisition_presets(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE,
  configuration TEXT NOT NULL, updated_at TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS failures(
  job_id TEXT, code TEXT, reason TEXT, at TEXT);

CREATE TABLE IF NOT EXISTS audit(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT, email TEXT, dataset TEXT, mode TEXT, ip TEXT,
  ua TEXT, platform TEXT, lang TEXT, tz TEXT, screen TEXT, fp TEXT,
  nonce TEXT, job_id TEXT, verdict TEXT, flags TEXT);

CREATE TABLE IF NOT EXISTS watch_runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL,          -- 見に行った時刻
  feeds INTEGER,             -- 見たフィードの数
  total INTEGER,             -- 読めた更新の総数
  hits INTEGER,              -- ルールに当たった数
  new INTEGER,               -- そのうち初めて見た数
  fired TEXT,                -- 実行したモード（カンマ区切り）
  error TEXT);               -- 失敗した場合の理由

CREATE TABLE IF NOT EXISTS watch(
  key TEXT PRIMARY KEY,
  seen_at TEXT, date TEXT, category TEXT, title TEXT, url TEXT,
  rule TEXT, label TEXT, mode TEXT, fired TEXT, job_id TEXT, note TEXT);

CREATE TABLE IF NOT EXISTS fetch_errors(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id TEXT, mode TEXT, url TEXT, source TEXT, reason TEXT, at TEXT);

CREATE TABLE IF NOT EXISTS market_source(
  source_id TEXT PRIMARY KEY,
  region TEXT, url TEXT, parser TEXT, url_status TEXT, enabled INTEGER, note TEXT, updated_at TEXT);

CREATE TABLE IF NOT EXISTS market_fetch(
  fetch_id INTEGER PRIMARY KEY AUTOINCREMENT,
  source_id TEXT, region TEXT, request_url TEXT, http_status INTEGER, content_type TEXT,
  fetched_at TEXT, content_sha256 TEXT, byte_len INTEGER, parse_status TEXT, rows INTEGER, error TEXT);

CREATE TABLE IF NOT EXISTS market_raw(
  fetch_id INTEGER PRIMARY KEY, source_id TEXT, raw TEXT, recorded_at TEXT);

CREATE TABLE IF NOT EXISTS market_record(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  fetch_id INTEGER, source_id TEXT, region TEXT, session TEXT, trade_date TEXT, code TEXT,
  idx INTEGER, payload TEXT, recorded_at TEXT);

CREATE INDEX IF NOT EXISTS ix_watch_seen   ON watch(seen_at);
CREATE INDEX IF NOT EXISTS ix_audit_ts     ON audit(ts);
CREATE INDEX IF NOT EXISTS ix_prices_date  ON prices(date);
CREATE INDEX IF NOT EXISTS ix_margins_date ON margins(date);
CREATE INDEX IF NOT EXISTS ix_bulk_on      ON bulk_files(fetched_on);
CREATE INDEX IF NOT EXISTS ix_mrec_src     ON market_record(source_id);
CREATE INDEX IF NOT EXISTS ix_mrec_code    ON market_record(code);
CREATE INDEX IF NOT EXISTS ix_mfetch_sha   ON market_fetch(content_sha256);
CREATE TABLE IF NOT EXISTS job_logs(
  job_id TEXT PRIMARY KEY,
  mode TEXT, state TEXT, total INTEGER, done INTEGER, rows INTEGER,
  started_at TEXT, finished_at TEXT, logs TEXT, note TEXT);

CREATE INDEX IF NOT EXISTS ix_ferr_job     ON fetch_errors(job_id);
CREATE INDEX IF NOT EXISTS ix_ferr_at      ON fetch_errors(at);
CREATE INDEX IF NOT EXISTS ix_jlog_fin     ON job_logs(finished_at);
"""


_WAL_OK = True


def _conn():
    global _WAL_OK
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    c.row_factory = sqlite3.Row
    # WAL は共有メモリを使うため、ネットワークドライブや同期フォルダでは失敗する。
    # その場合は通常のジャーナルに落とす（速度は下がるが確実に動く）。
    if _WAL_OK:
        try:
            c.execute("PRAGMA journal_mode=WAL")
            return c
        except sqlite3.OperationalError:
            _WAL_OK = False
    c.execute("PRAGMA journal_mode=DELETE")
    return c


STOCK_EXTRA_COLS = ("market", "sector33", "sector17", "scale", "listed_on")


def init_db():
    with _LOCK, _conn() as c:
        c.executescript(SCHEMA)
        # 旧バージョンのDBに後から列を足す
        have = {r["name"] for r in c.execute("PRAGMA table_info(stocks)")}
        for col in STOCK_EXTRA_COLS:
            if col not in have:
                c.execute(f"ALTER TABLE stocks ADD COLUMN {col} TEXT")
        # indicators に source 列（取得元。Y=Yahoo / J=JPXクオート）を後付け
        ind_have = {r["name"] for r in c.execute("PRAGMA table_info(indicators)")}
        if "source" not in ind_have:
            c.execute("ALTER TABLE indicators ADD COLUMN source TEXT")
        # prices にも source 列（Y=Yahoo / J=JPX公式）。同一(code,date)は J を優先する
        pr_have = {r["name"] for r in c.execute("PRAGMA table_info(prices)")}
        if "source" not in pr_have:
            c.execute("ALTER TABLE prices ADD COLUMN source TEXT")
        # P1-01 来歴管理：原本の素性を別テーブル(bulk_files)に持たせる（既存行への影響なし）。
        bf_have = {r["name"] for r in c.execute("PRAGMA table_info(bulk_files)")}
        for col in ("sha256", "source_url"):
            if col not in bf_have:
                c.execute(f"ALTER TABLE bulk_files ADD COLUMN {col} TEXT")


def _now():
    return datetime.now().isoformat(timespec="seconds")


# ── 書き込み（1銘柄ごとに即コミット＝理念3）────────────────────────────────
def upsert_prices(code, rows, overwrite=True, source="Y"):
    """株価を保存。source は取得元（Y=Yahoo / J=JPX公式）。
    overwrite=False なら既存の日付には触れない（注入時の既存優先）。
    overwrite=True でも同一(code,date)は JPX(J) を優先：新Jは常に上書き、新Yは既存Jを上書きしない。
    戻り値は変更行数。"""
    if not rows:
        return 0
    data = [(code, r["date"], r.get("open"), r.get("high"), r.get("low"),
             r.get("close"), r.get("volume"), r.get("adj_close"), _now(), source)
            for r in rows if r.get("date")]
    if overwrite:
        tail = (" ON CONFLICT(code,date) DO UPDATE SET"
                " open=excluded.open,high=excluded.high,low=excluded.low,close=excluded.close,"
                " volume=excluded.volume,adj_close=excluded.adj_close,"
                " updated_at=excluded.updated_at,source=excluded.source"
                " WHERE excluded.source='J' OR prices.source IS NULL"
                " OR prices.source=excluded.source")     # JPX優先：既存Jは新Yで上書きしない
    else:
        tail = " ON CONFLICT(code,date) DO NOTHING"
    with _LOCK, _conn() as c:
        before = c.total_changes
        c.executemany(
            "INSERT INTO prices(code,date,open,high,low,close,volume,adj_close,updated_at,source)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)" + tail, data)
        return c.total_changes - before


def upsert_margins(code, rows, overwrite=True):
    if not rows:
        return 0
    data = [(code, r["date"], r.get("sell"), r.get("buy"), r.get("sell_wow"),
             r.get("buy_wow"), r.get("ratio"), _now())
            for r in rows if r.get("date")]
    tail = (" ON CONFLICT(code,date) DO UPDATE SET"
            " sell=excluded.sell,buy=excluded.buy,sell_wow=excluded.sell_wow,"
            " buy_wow=excluded.buy_wow,ratio=excluded.ratio,updated_at=excluded.updated_at"
            if overwrite else " ON CONFLICT(code,date) DO NOTHING")
    with _LOCK, _conn() as c:
        before = c.total_changes
        c.executemany(
            "INSERT INTO margins(code,date,sell,buy,sell_wow,buy_wow,ratio,updated_at)"
            " VALUES(?,?,?,?,?,?,?,?)" + tail, data)
        return c.total_changes - before


def upsert_indicator(code, d, name, payload, source="Y"):
    if not d:
        return 0
    with _LOCK, _conn() as c:
        c.execute(
            "INSERT INTO indicators(code,date,name,payload,source,updated_at) VALUES(?,?,?,?,?,?)"
            " ON CONFLICT(code,date) DO UPDATE SET name=excluded.name,"
            " payload=excluded.payload,source=excluded.source,updated_at=excluded.updated_at",
            (code, d, name, json.dumps(payload, ensure_ascii=False), source, _now()))
    return 1


def upsert_margin_detail(code, d, payload):
    """信用取引残高の内訳（制度/一般の売残・買残ほか）を 申込日付きで蓄積する。"""
    if not d:
        return 0
    with _LOCK, _conn() as c:
        c.execute(
            "INSERT INTO margin_detail(code,date,payload,updated_at) VALUES(?,?,?,?)"
            " ON CONFLICT(code,date) DO UPDATE SET"
            " payload=excluded.payload,updated_at=excluded.updated_at",
            (code, d, json.dumps(payload, ensure_ascii=False), _now()))
    return 1


def upsert_tv(code, d, payload):
    """TradingViewスクリーナーの1銘柄ぶんを tv_screener に蓄積（専用テーブル・既存を汚さない）。"""
    if not d:
        return 0
    with _LOCK, _conn() as c:
        c.execute(
            "INSERT INTO tv_screener(code,date,payload,updated_at) VALUES(?,?,?,?)"
            " ON CONFLICT(code,date) DO UPDATE SET"
            " payload=excluded.payload,updated_at=excluded.updated_at",
            (code, d, json.dumps(payload, ensure_ascii=False), _now()))
    return 1


def fetch_tv(codes=None, start=None, end=None):
    q, p = "SELECT * FROM tv_screener WHERE 1=1", []
    if start:
        q += " AND date>=?"; p.append(start)
    if end:
        q += " AND date<=?"; p.append(end)
    with _conn() as c:
        c.row_factory = sqlite3.Row
        return [dict(r) for r in c.execute(q, p)]


def fetch_margin_detail(codes=None, start=None, end=None):
    q, p = "SELECT * FROM margin_detail WHERE 1=1", []
    if start:
        q += " AND date>=?"; p.append(start)
    if end:
        q += " AND date<=?"; p.append(end)
    with _LOCK, _conn() as c:
        rows = c.execute(q, p).fetchall()
    out = []
    for r in rows:
        if codes and r["code"] not in codes:
            continue
        d = dict(r)
        try:
            d.update(json.loads(d.pop("payload") or "{}"))
        except json.JSONDecodeError:
            d.pop("payload", None)
        out.append(d)
    return out


def merge_database(path, overwrite=False):
    """別の quantsniper.db（旧型など）の中身を取り込む。テーブルごとの追加行数を返す。

    ATTACH は使わない。存在しないパスだと空DBを作ろうとして分かりにくいエラーになり、
    環境によっては日本語パスで開けないため、読み取り専用で別接続して行を移す。
    """
    import pathlib
    p = pathlib.Path(path).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"DBファイルが見つかりません: {p}")
    if p == pathlib.Path(DB_PATH).resolve():
        raise ValueError("取り込み元が現在の蓄積DBと同じファイルです")

    try:
        src = sqlite3.connect(f"{p.as_uri()}?mode=ro", uri=True)
    except sqlite3.OperationalError:
        src = sqlite3.connect(str(p))
    try:
        head = src.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    except sqlite3.DatabaseError:
        src.close()
        raise ValueError(f"SQLiteのDBではありません: {p.name}")

    have = {r[0] for r in head}
    plan = {
        "prices": "code,date,open,high,low,close,volume,adj_close,updated_at",
        "margins": "code,date,sell,buy,sell_wow,buy_wow,ratio,updated_at",
        "indicators": "code,date,name,payload,updated_at",
        "stocks": "code,name,market,sector33,sector17,scale,listed_on,updated_at",
    }
    verb = "INSERT OR REPLACE" if overwrite else "INSERT OR IGNORE"
    result = {}
    try:
        with _LOCK, _conn() as c:
            for table, cols in plan.items():
                if table not in have:
                    continue
                src_cols = {r[1] for r in src.execute(f"PRAGMA table_info({table})")}
                use = [x for x in cols.split(",") if x in src_cols]
                if "code" not in use:
                    continue
                rows = src.execute(f"SELECT {','.join(use)} FROM {table}").fetchall()
                before = c.total_changes
                c.executemany(f"{verb} INTO {table}({','.join(use)}) "
                              f"VALUES({','.join('?' * len(use))})", rows)
                result[table] = c.total_changes - before
    finally:
        src.close()
    return result


def date_range(table, code=None):
    if table not in ("prices", "margins"):
        return None, None
    with _LOCK, _conn() as c:
        if code:
            r = c.execute(f"SELECT MIN(date),MAX(date) FROM {table} WHERE code=?", (code,)).fetchone()
        else:
            r = c.execute(f"SELECT MIN(date),MAX(date) FROM {table}").fetchone()
    return (r[0], r[1]) if r else (None, None)


def register_bulk_file(source, sheet, path, rows, fetched_on, sha256=None, source_url=None):
    """原本1件の登録。sha256/source_url は来歴（P1-01）。既存呼び出しは引数2つ省略でそのまま動く。"""
    with _LOCK, _conn() as c:
        c.execute("INSERT INTO bulk_files(source,sheet,path,rows,fetched_on,fetched_at,sha256,source_url)"
                  " VALUES(?,?,?,?,?,?,?,?)",
                  (source, sheet, path, rows, fetched_on, _now(), sha256, source_url))


def backup_dir():
    """バックアップの置き場所（data/backups）。"""
    from .settings import DATA_DIR
    return os.path.join(DATA_DIR, "backups")


def list_backups():
    """取ってあるバックアップを新しい順に返す。"""
    d = backup_dir()
    if not os.path.isdir(d):
        return []
    out = []
    for name in os.listdir(d):
        if not name.endswith(".db"):
            continue
        path = os.path.join(d, name)
        try:
            st = os.stat(path)
        except OSError:
            continue
        out.append({"name": name, "bytes": st.st_size,
                    "at": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds")})
    # 同じ秒の控えがあっても順番がぶれないよう、名前も見て並べる
    return sorted(out, key=lambda x: (x["at"], x["name"]), reverse=True)


def prune_backups(keep=10):
    """古いバックアップを消して keep 個だけ残す。消した名前を返す。"""
    removed = []
    for old in list_backups()[keep:]:
        try:
            os.remove(os.path.join(backup_dir(), old["name"]))
            removed.append(old["name"])
        except OSError:
            pass
    return removed


def auto_backup(reason="", keep=10):
    """危ない操作の前に自動で控えを取る（理念3）。
    失敗しても本処理は止めない。戻り値はパス、取れなければ None。"""
    try:
        path, check = backup_db(backup_dir())
        if check != "ok":
            return None
        prune_backups(keep)
        return path
    except Exception:
        return None


def restore_db(name):
    """バックアップからDBを戻す。戻す前に「今のDB」も控えてから入れ替える。
    name は list_backups() が返した名前のみ受け付ける（パスは受けない）。"""
    if name not in {b["name"] for b in list_backups()}:
        raise ValueError("そのバックアップは見つかりません")
    src = os.path.join(backup_dir(), name)
    # 戻す操作自体が事故になりうるので、現状も控えておく
    auto_backup("restore前")
    with _LOCK:
        conn = sqlite3.connect(src, timeout=30)
        try:
            if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("バックアップが壊れています。戻しませんでした")
            dst = sqlite3.connect(DB_PATH, timeout=30)
            try:
                conn.backup(dst)          # 中身をまるごと置き換える
            finally:
                dst.close()
        finally:
            conn.close()
    return True


def backup_db(dest_dir):
    """SQLite backup API で整合性を保ったままバックアップし、integrity_check で検証する（P0-05）。
    既存DBは一切変更しない。戻り値 (バックアップパス, integrity_check結果)。"""
    import datetime as _dt
    os.makedirs(dest_dir, exist_ok=True)
    # 秒までの名前だと、同じ秒に2回取ったとき前の控えを上書きしてしまう。
    # （復元前の自動バックアップが復元元を潰す事故になる）ので重複しない名前にする。
    stamp = f"{_dt.datetime.now():%Y%m%d_%H%M%S}"
    dest = os.path.join(dest_dir, f"quantsniper_{stamp}.db")
    seq = 1
    while os.path.exists(dest):
        dest = os.path.join(dest_dir, f"quantsniper_{stamp}_{seq}.db")
        seq += 1
    with _LOCK:
        src = sqlite3.connect(DB_PATH, timeout=30)
        try:
            dst = sqlite3.connect(dest)
            try:
                src.backup(dst)                 # ロック整合のとれたオンラインバックアップ
                res = dst.execute("PRAGMA integrity_check").fetchone()[0]
            finally:
                dst.close()
        finally:
            src.close()
    return dest, res


def integrity_check():
    """現行DBの integrity_check 結果（'ok' なら健全）。"""
    with _LOCK, _conn() as c:
        return c.execute("PRAGMA integrity_check").fetchone()[0]


# ── 銘柄マスター ──────────────────────────────────────────────────────────
DOMESTIC_MARKETS = ("プライム（内国株式）", "スタンダード（内国株式）", "グロース（内国株式）")


def market_key(label):
    """市場区分の書き方の違いをそろえる。同じ市場なら同じ文字になる。

    data_j.xls は「プライム（内国株式）」、東証の銘柄検索（jlist）は「プライム」と書く。
    jlist を取ると銘柄マスターの市場区分が後の書き方に変わるので、そのまま比べると
    内国株がほとんど選ばれなくなる（KI-32）。外国株式・ETF などは別の市場のまま。"""
    t = unicodedata.normalize("NFKC", str(label or "")).replace(" ", "")
    return t.replace("(内国株式)", "").replace("(内国株)", "")


def upsert_stocks(records):
    """[{code,name,market,sector33,sector17,scale,listed_on}, ...] または
    [(コード, 銘柄名), ...] を登録。コードの重複は最後の1件に寄せる。"""
    seen = {}
    for r in records:
        if isinstance(r, (tuple, list)):
            r = {"code": r[0], "name": r[1] if len(r) > 1 else None}
        code = str(r.get("code") or "").strip()
        if not code:
            continue
        seen[code] = {k: (str(r[k]).strip() if r.get(k) not in (None, "") else None)
                      for k in ("name",) + STOCK_EXTRA_COLS}
    if not seen:
        return 0
    cols = ("name",) + STOCK_EXTRA_COLS
    # 既存の値は、新しい値が無いときだけ残す（部分更新で属性を消さない）
    sets = ",".join(f"{c}=COALESCE(excluded.{c},stocks.{c})" for c in cols)
    with _LOCK, _conn() as c:
        c.executemany(
            f"INSERT INTO stocks(code,{','.join(cols)},updated_at)"
            f" VALUES(?,{','.join('?' * len(cols))},?)"
            f" ON CONFLICT(code) DO UPDATE SET {sets},updated_at=excluded.updated_at",
            [(k,) + tuple(v[c] for c in cols) + (_now(),) for k, v in seen.items()])
    return len(seen)


def stock_name(code):
    with _LOCK, _conn() as c:
        r = c.execute("SELECT name FROM stocks WHERE code=?", (str(code),)).fetchone()
    return r["name"] if r else None


def stock_names(codes=None):
    """{コード: 銘柄名} を返す。codes 省略で全件。"""
    with _LOCK, _conn() as c:
        if codes:
            rows = []
            codes = list(codes)
            for i in range(0, len(codes), 500):     # SQLiteの変数上限を避ける
                chunk = codes[i:i + 500]
                rows += c.execute(
                    f"SELECT code,name FROM stocks WHERE code IN ({','.join('?' * len(chunk))})",
                    chunk).fetchall()
        else:
            rows = c.execute("SELECT code,name FROM stocks").fetchall()
    return {r["code"]: r["name"] for r in rows}


def stock_attrs(codes=None):
    """{コード: {銘柄名, 市場区分, 33業種, 17業種, 規模区分}} を返す。"""
    with _LOCK, _conn() as c:
        rows = c.execute("SELECT code,name,market,sector33,sector17,scale FROM stocks").fetchall()
    want = set(codes) if codes else None
    return {r["code"]: {"銘柄名": r["name"], "市場区分": r["market"],
                        "33業種": r["sector33"], "17業種": r["sector17"],
                        "規模区分": r["scale"]}
            for r in rows if want is None or r["code"] in want}


def filter_stocks(market=None, sector33=None, sector17=None, scale=None, domestic=False):
    """条件に合う銘柄コードを返す。domestic=True で内国株式（プライム/スタンダード/グロース）のみ。"""
    q, p = "SELECT code FROM stocks WHERE 1=1", []
    def add(col, val):
        nonlocal q, p
        vals = [v for v in (val if isinstance(val, (list, tuple)) else [val]) if v]
        if vals:
            q += f" AND {col} IN ({','.join('?' * len(vals))})"
            p.extend(vals)
    wanted = list(DOMESTIC_MARKETS) if domestic and not market else market
    if wanted:
        # 書き方の違い（「プライム（内国株式）」と「プライム」）も同じ市場として選ぶ
        wanted = [v for v in (wanted if isinstance(wanted, (list, tuple)) else [wanted]) if v]
        keys = {market_key(v) for v in wanted}
        with _LOCK, _conn() as c:
            have = [r[0] for r in c.execute("SELECT DISTINCT market FROM stocks WHERE market IS NOT NULL")]
        wanted = list(dict.fromkeys(wanted + [m for m in have if market_key(m) in keys]))
    add("market", wanted)
    add("sector33", sector33)
    add("sector17", sector17)
    add("scale", scale)
    with _LOCK, _conn() as c:
        return [r["code"] for r in c.execute(q + " ORDER BY code", p)]


def stock_facets():
    """絞り込み用の選択肢と件数。"""
    out = {}
    with _LOCK, _conn() as c:
        for key, col in (("market", "market"), ("sector33", "sector33"),
                         ("sector17", "sector17"), ("scale", "scale")):
            out[key] = [{"value": r[0], "count": r[1]} for r in c.execute(
                f"SELECT {col},COUNT(*) FROM stocks WHERE {col} IS NOT NULL AND {col}<>'-'"
                f" GROUP BY {col} ORDER BY COUNT(*) DESC")]
        r = c.execute("SELECT MAX(listed_on) FROM stocks").fetchone()
    out["listed_on"] = r[0]
    out["total"] = stock_count()
    out["domestic"] = len(filter_stocks(domestic=True))
    return out


def all_stock_codes():
    with _LOCK, _conn() as c:
        return [r["code"] for r in c.execute("SELECT code FROM stocks ORDER BY code")]


def search_stocks(q, limit=50):
    """コードの前方一致、または銘柄名の部分一致で検索。"""
    q = (q or "").strip()
    if not q:
        return []
    with _LOCK, _conn() as c:
        rows = c.execute(
            "SELECT code,name,market,sector33 FROM stocks WHERE code LIKE ? OR name LIKE ?"
            " ORDER BY CASE WHEN code LIKE ? THEN 0 ELSE 1 END, code LIMIT ?",
            (q + "%", "%" + q + "%", q + "%", limit)).fetchall()
    return [dict(r) for r in rows]


def stock_count():
    with _LOCK, _conn() as c:
        return c.execute("SELECT COUNT(*) FROM stocks").fetchone()[0]


def seed_stocks_if_empty():
    """data/stocks_seed.(xlsx|csv) があり、マスターが空なら初回だけ取り込む。"""
    if stock_count():
        return 0
    d = os.path.dirname(DB_PATH)
    for fn in ("stocks_seed.xlsx", "stocks_seed.xls", "stocks_seed.csv"):
        path = os.path.join(d, fn)
        if os.path.exists(path):
            from .stocklist import read_stock_file
            recs, _ = read_stock_file(path)
            return upsert_stocks(recs)
    return 0


# ── 読み出し ──────────────────────────────────────────────────────────────
def last_date(table, code):
    """理念4：この銘柄でDBが持っている最新日付。差分取得の起点。"""
    if table not in ("prices", "margins", "indicators"):
        return None
    with _LOCK, _conn() as c:
        r = c.execute(f"SELECT MAX(date) d FROM {table} WHERE code=?", (code,)).fetchone()
    return r["d"] if r and r["d"] else None


def coverage(table, codes=None):
    """銘柄ごとの 最古日 / 最新日 / 件数。穴の有無を見るための材料。"""
    if table not in ("prices", "margins"):
        return []
    q = f"SELECT code, MIN(date) first, MAX(date) last, COUNT(*) n FROM {table}"
    p = []
    if codes:
        q += f" WHERE code IN ({','.join('?' * len(codes))})"; p = list(codes)
    with _LOCK, _conn() as c:
        return [dict(r) for r in c.execute(q + " GROUP BY code ORDER BY code", p)]


def has_indicator_on(code, d):
    with _LOCK, _conn() as c:
        r = c.execute("SELECT 1 FROM indicators WHERE code=? AND date=?", (code, d)).fetchone()
    return bool(r)


def fetch_prices(codes=None, start=None, end=None):
    q, p = "SELECT * FROM prices WHERE 1=1", []
    if codes:
        q += f" AND code IN ({','.join('?' * len(codes))})"; p += list(codes)
    if start:
        q += " AND date>=?"; p.append(start)
    if end:
        q += " AND date<=?"; p.append(end)
    with _LOCK, _conn() as c:
        return [dict(r) for r in c.execute(q + " ORDER BY code,date", p)]


def latest_close_all():
    """銘柄ごとの最新終値を {code: (date, close)} で返す（値幅制限の銘柄別算出用）。"""
    with _LOCK, _conn() as c:
        rows = c.execute(
            "SELECT p.code, p.date, p.close FROM prices p JOIN"
            " (SELECT code, MAX(date) d FROM prices GROUP BY code) m"
            " ON p.code=m.code AND p.date=m.d").fetchall()
    return {r["code"]: (r["date"], r["close"]) for r in rows}


def fetch_margins(codes=None, start=None, end=None):
    q, p = "SELECT * FROM margins WHERE 1=1", []
    if codes:
        q += f" AND code IN ({','.join('?' * len(codes))})"; p += list(codes)
    if start:
        q += " AND date>=?"; p.append(start)
    if end:
        q += " AND date<=?"; p.append(end)
    with _LOCK, _conn() as c:
        return [dict(r) for r in c.execute(q + " ORDER BY code,date", p)]


def fetch_indicators(codes=None, latest_only=True):
    with _LOCK, _conn() as c:
        if latest_only:
            rows = c.execute(
                "SELECT i.* FROM indicators i JOIN"
                " (SELECT code,MAX(date) d FROM indicators GROUP BY code) m"
                " ON i.code=m.code AND i.date=m.d").fetchall()
        else:
            rows = c.execute("SELECT * FROM indicators").fetchall()
    out = []
    for r in rows:
        if codes and r["code"] not in codes:
            continue
        d = dict(r)
        try:
            d.update(json.loads(d.pop("payload") or "{}"))
        except json.JSONDecodeError:
            d.pop("payload", None)
        out.append(d)
    return out


def bulk_files_on(fetched_on=None):
    with _LOCK, _conn() as c:
        if fetched_on:
            rows = c.execute("SELECT * FROM bulk_files WHERE fetched_on=? ORDER BY id",
                             (fetched_on,)).fetchall()
        else:
            rows = c.execute(
                "SELECT * FROM bulk_files WHERE fetched_on=(SELECT MAX(fetched_on)"
                " FROM bulk_files) ORDER BY id").fetchall()
    return [dict(r) for r in rows]


_DATE_IN_SHEET = re.compile(r"(?:JN)?20\d{6}|20\d{2}-\d{2}-\d{2}(?:_\d{2}_\d{2}_\d{2})?")


def sheet_kind(sheet):
    """シート名から日付を抜いた「種類」。Japannext_2026-12-11_FSA四本値_昼 → Japannext__FSA四本値_昼。
    日付入りの名前のまま「一番新しいもの」を選ぶと、古い日のシートがいつまでも残るため。"""
    return _DATE_IN_SHEET.sub("", str(sheet or ""))


def bulk_files_latest(as_of=None):
    """(取得先, シートの種類) ごとに、いちばん新しい原本を1つずつ返す。

    bulk_files_on(None) は「最後に何かを取った日」の原本しか返さない。
    金曜にJPX、土曜にPTSを取ると、横結合からJPXがまるごと抜けていた。
    as_of（YYYY-MM-DD）を渡すと、その日までに取ったものの中で一番新しいもの。
    シート名に日付が入るもの（Japannext_2026-12-11_…）は日付を除いて同じ種類とみなす。
    """
    q = "SELECT * FROM bulk_files" + (" WHERE fetched_on<=?" if as_of else "") + " ORDER BY id"
    with _LOCK, _conn() as c:
        rows = [dict(r) for r in c.execute(q, (as_of,) if as_of else ()).fetchall()]
    latest = {}
    for r in rows:                                    # id 順なので後のものが勝つ
        latest[(r.get("source"), sheet_kind(r.get("sheet")))] = r
    return sorted(latest.values(), key=lambda r: r["id"])


def rows_since(table, since=None, id_col=None):
    """取得先別の追記用。table（prices/indicators/bulk_files）の「since以降に更新された行」を返す。
    prices/indicators は updated_at >= since（同秒の取りこぼしを避けるため等号込み。重複は呼び出し側で除く）。
    bulk_files は id > since。since=None なら全件。読み取りのみ。"""
    if table not in ("prices", "indicators", "bulk_files"):
        raise ValueError(table)
    col, op = ("id", ">") if table == "bulk_files" else ("updated_at", ">=")
    q, p = f"SELECT * FROM {table}", []
    if since is not None:
        q += f" WHERE {col} {op} ?"; p = [since]
    with _LOCK, _conn() as c:
        return [dict(r) for r in c.execute(q, p).fetchall()]


def completed_mode_since(mode, start):
    """start 以降に、そのモードが「中身のあるデータを取れた」か。
    月次のものを取り直すかどうかの判定に使う。
    失敗したジョブと、成功しても0件で終わったジョブは取れたと見なさない
    （取れた扱いにすると、空振りしたまま次の月まで取り直さなくなるため）。"""
    since = start.isoformat() if hasattr(start, "isoformat") else str(start)
    with _LOCK, _conn() as c:
        row = c.execute(
            "SELECT 1 FROM jobs WHERE mode=? AND state='done' AND rows>0"
            " AND finished_at IS NOT NULL AND finished_at >= ? LIMIT 1",
            (mode, since)).fetchone()
    return row is not None


def latest_price_dates():
    """銘柄ごとの株価の最新日 {code: 'YYYY-MM-DD'}（日付として読める行だけ。取り直し対象の判定用）。"""
    with _LOCK, _conn() as c:
        return {r[0]: r[1] for r in c.execute(
            "SELECT code, MAX(date) FROM prices WHERE date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'"
            " GROUP BY code")}


_EXPLORE_TABLES = ("prices", "margins", "indicators", "margin_detail")


def table_overview(table):
    """データ目録用：表の件数・日付の範囲・銘柄数・最終更新（読み取りのみ）。"""
    if table not in _EXPLORE_TABLES:
        raise ValueError(table)
    with _LOCK, _conn() as c:
        r = c.execute(f"SELECT COUNT(*) n, MIN(date) a, MAX(date) b, COUNT(DISTINCT code) k,"
                      f" COUNT(DISTINCT date) dd, MAX(updated_at) u FROM {table}").fetchone()
    return {"rows": r["n"], "first": r["a"], "last": r["b"], "codes": r["k"], "n_dates": r["dd"],
            "updated": r["u"]}


def payload_keys(table):
    """indicators / margin_detail の payload（JSON）に入っている項目名の和集合（出てきた順）。"""
    if table not in ("indicators", "margin_detail"):
        raise ValueError(table)
    keys = {}
    with _LOCK, _conn() as c:
        for r in c.execute(f"SELECT payload FROM {table}"):
            try:
                for k in json.loads(r[0] or "{}"):
                    keys.setdefault(k, None)
            except (json.JSONDecodeError, TypeError):
                continue
    return list(keys)


def explore_rows(table, codes=None, start=None, end=None):
    """データ目録・銘柄別ステータス用の読み取り（4表共通。payloadは展開して raw_payload_keys を添える）。"""
    if table not in _EXPLORE_TABLES:
        raise ValueError(table)
    q, p = f"SELECT * FROM {table} WHERE 1=1", []
    if codes:
        codes = list(codes)
        q += f" AND code IN ({','.join('?' * len(codes))})"; p += codes
    if start:
        q += " AND date>=?"; p.append(start)
    if end:
        q += " AND date<=?"; p.append(end)
    with _LOCK, _conn() as c:
        rows = [dict(r) for r in c.execute(q + " ORDER BY code,date", p)]
    if table in ("indicators", "margin_detail"):
        for d in rows:
            raw = d.pop("payload", None)
            try:
                pl = json.loads(raw or "{}")
            except (json.JSONDecodeError, TypeError):
                pl = {}
            d["_payload"] = pl if isinstance(pl, dict) else {}
    return rows


def failures_for(codes):
    """銘柄別ステータス用：その銘柄の取得失敗の記録。"""
    codes = list(codes or [])
    if not codes:
        return []
    with _LOCK, _conn() as c:
        return [dict(r) for r in c.execute(
            f"SELECT job_id, code, reason, at FROM failures WHERE code IN ({','.join('?' * len(codes))})"
            " ORDER BY at DESC LIMIT 500", codes)]


def all_bulk_files(sources=None):
    """登録済みの一括DL原本を全期間ぶん返す（取得先別DB作成など、日付をまたぐ集計用）。"""
    q, p = "SELECT * FROM bulk_files", []
    if sources:
        q += f" WHERE source IN ({','.join('?' * len(sources))})"; p = list(sources)
    with _LOCK, _conn() as c:
        rows = c.execute(q + " ORDER BY source, sheet, id", p).fetchall()
    return [dict(r) for r in rows]


# ── nikkei225jp.com（市場データ）用。既存テーブルには一切触れない追加専用 ──────────
def market_register_sources(sources):
    """ソース定義 {source_id: {region,url,parser,url_status,enabled,note}} を upsert（登録のみ）。"""
    now = _now()
    with _LOCK, _conn() as c:
        for sid, cfg in sources.items():
            c.execute("INSERT INTO market_source(source_id,region,url,parser,url_status,enabled,note,updated_at)"
                      " VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(source_id) DO UPDATE SET"
                      " region=excluded.region,url=excluded.url,parser=excluded.parser,"
                      " url_status=excluded.url_status,enabled=excluded.enabled,note=excluded.note,updated_at=excluded.updated_at",
                      (sid, cfg.get("region"), cfg.get("url"), cfg.get("parser"), cfg.get("url_status"),
                       1 if cfg.get("enabled") else 0, cfg.get("note"), now))


def market_seen(source_id, sha256):
    """同一内容（source_id×ハッシュ）を取り込み済みか（理念4：重複書込回避）。"""
    with _LOCK, _conn() as c:
        return c.execute("SELECT 1 FROM market_fetch WHERE source_id=? AND content_sha256=? AND parse_status='ok'",
                         (source_id, sha256)).fetchone() is not None


def market_log_fetch(source_id, region, url, http_status, content_type, sha256, byte_len, parse_status, rows, error):
    with _LOCK, _conn() as c:
        cur = c.execute("INSERT INTO market_fetch(source_id,region,request_url,http_status,content_type,"
                        "fetched_at,content_sha256,byte_len,parse_status,rows,error) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (source_id, region, url, http_status, content_type, _now(), sha256, byte_len,
                         parse_status, rows, error))
        return cur.lastrowid


def market_update_fetch(fetch_id, parse_status, rows, error):
    """取得ログの結果を後から実態に合わせて直す（レコード投入が失敗したとき等）。"""
    with _LOCK, _conn() as c:
        c.execute("UPDATE market_fetch SET parse_status=?, rows=?, error=? WHERE fetch_id=?",
                  (parse_status, rows, error, fetch_id))


def market_save_raw(fetch_id, source_id, raw):
    with _LOCK, _conn() as c:
        c.execute("INSERT OR REPLACE INTO market_raw(fetch_id,source_id,raw,recorded_at) VALUES(?,?,?,?)",
                  (fetch_id, source_id, raw, _now()))


def market_insert_records(fetch_id, source_id, region, session, records):
    """パース済みレコードを市場テーブルへ即コミット（理念3）。1件=1 payload(JSON)で列名を確定させない。"""
    now = _now()
    rows = []
    for r in records:
        code = r.get("code") or r.get("ticker") or r.get("S") or r.get("key")
        td = r.get("trade_date")
        rows.append((fetch_id, source_id, region, r.get("session") or session, td,
                     str(code) if code is not None else None, r.get("idx"),
                     json.dumps(r, ensure_ascii=False, default=str), now))
    with _LOCK, _conn() as c:
        c.executemany("INSERT INTO market_record(fetch_id,source_id,region,session,trade_date,code,idx,payload,recorded_at)"
                      " VALUES(?,?,?,?,?,?,?,?,?)", rows)
    return len(rows)


def market_datasets():
    """市場データの取り込み状況（ソースごとの最新fetchと件数）。"""
    with _LOCK, _conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT s.source_id, s.region, s.url_status, s.enabled, s.note,"
            " (SELECT COUNT(*) FROM market_fetch f WHERE f.source_id=s.source_id) fetches,"
            " (SELECT MAX(fetched_at) FROM market_fetch f WHERE f.source_id=s.source_id) last_fetch,"
            " (SELECT rows FROM market_fetch f WHERE f.source_id=s.source_id ORDER BY fetch_id DESC LIMIT 1) last_rows"
            " FROM market_source s ORDER BY s.region, s.source_id")]


def market_records(source_id, latest_only=True):
    """あるソースのレコードを返す（既定は最新fetchぶんだけ。payloadは辞書に戻す）。"""
    with _LOCK, _conn() as c:
        q = "SELECT * FROM market_record WHERE source_id=?"
        p = [source_id]
        if latest_only:
            q += " AND fetch_id=(SELECT MAX(fetch_id) FROM market_fetch WHERE source_id=? AND parse_status='ok')"
            p.append(source_id)
        rows = [dict(r) for r in c.execute(q + " ORDER BY id", p)]
    for d in rows:
        try:
            d["payload"] = json.loads(d["payload"]) if d.get("payload") else {}
        except (json.JSONDecodeError, TypeError):
            pass
    return rows


def market_record_sources():
    """market_record にレコードを持つソースIDの一覧（書き出し対象の特定用）。"""
    with _LOCK, _conn() as c:
        return [r[0] for r in c.execute(
            "SELECT DISTINCT source_id FROM market_record ORDER BY source_id")]


def summary():
    with _LOCK, _conn() as c:
        g = lambda q: c.execute(q).fetchone()[0]
        return {
            "stocks": g("SELECT COUNT(*) FROM stocks"),
            "prices_rows": g("SELECT COUNT(*) FROM prices"),
            "prices_codes": g("SELECT COUNT(DISTINCT code) FROM prices"),
            "prices_latest": g("SELECT IFNULL(MAX(date),'-') FROM prices"),
            "margins_rows": g("SELECT COUNT(*) FROM margins"),
            "margins_codes": g("SELECT COUNT(DISTINCT code) FROM margins"),
            "margins_latest": g("SELECT IFNULL(MAX(date),'-') FROM margins"),
            "indicator_codes": g("SELECT COUNT(DISTINCT code) FROM indicators"),
            "bulk_latest": g("SELECT IFNULL(MAX(fetched_on),'-') FROM bulk_files"),
            "db_mb": round(os.path.getsize(DB_PATH) / 1048576, 1) if os.path.exists(DB_PATH) else 0,
        }


# ── ジョブ履歴 ────────────────────────────────────────────────────────────
def record_job(job):
    with _LOCK, _conn() as c:
        c.execute(
            "INSERT INTO jobs(id,mode,state,total,done,rows,started_at,finished_at,file,note)"
            " VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET"
            " state=excluded.state,done=excluded.done,rows=excluded.rows,"
            " finished_at=excluded.finished_at,file=excluded.file,note=excluded.note",
            (job.id, job.mode, job.state, job.total, job.done, job.rows,
             datetime.fromtimestamp(job.started).isoformat(timespec="seconds"),
             datetime.fromtimestamp(job.finished).isoformat(timespec="seconds") if job.finished else None,
             job.file, job.note))


def record_fetch_error(job_id, url, source, reason, mode=None):
    """抽出中に失敗した「実URL」を残す（赤文字のところを後からクリックで調べられるように）。
    同じジョブ×同じURLは最新の理由で上書き（重複を増やさない）。URLが無い失敗は記録しない。"""
    if not url:
        return
    reason = str(reason or "")[:300]
    with _LOCK, _conn() as c:
        row = c.execute("SELECT id FROM fetch_errors WHERE job_id IS ? AND url=?", (job_id, url)).fetchone()
        if row:
            c.execute("UPDATE fetch_errors SET reason=?, source=?, mode=?, at=? WHERE id=?",
                      (reason, source, mode, _now(), row[0]))
        else:
            c.execute("INSERT INTO fetch_errors(job_id,mode,url,source,reason,at) VALUES(?,?,?,?,?,?)",
                      (job_id, mode, url, source, reason, _now()))


def fetch_errors(job_id=None, limit=500):
    """失敗した実URLの一覧（新しい順）。job_id を渡すとそのジョブ分だけ。"""
    with _LOCK, _conn() as c:
        if job_id:
            rows = c.execute("SELECT * FROM fetch_errors WHERE job_id=? ORDER BY id DESC LIMIT ?",
                             (job_id, limit)).fetchall()
        else:
            rows = c.execute("SELECT * FROM fetch_errors ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def clear_fetch_errors(job_id=None):
    with _LOCK, _conn() as c:
        if job_id:
            c.execute("DELETE FROM fetch_errors WHERE job_id=?", (job_id,))
        else:
            c.execute("DELETE FROM fetch_errors")


def record_failures(job_id, failures):
    if not failures:
        return
    with _LOCK, _conn() as c:
        c.executemany("INSERT INTO failures(job_id,code,reason,at) VALUES(?,?,?,?)",
                      [(job_id, f["code"], f["reason"], _now()) for f in failures])


def save_job_log(job):
    """ジョブ完了時にログ全体をDBに永続保存する。"""
    import json as _json
    logs_json = _json.dumps(job.logs, ensure_ascii=False)
    with _LOCK, _conn() as c:
        c.execute(
            "INSERT INTO job_logs(job_id,mode,state,total,done,rows,started_at,finished_at,logs,note)"
            " VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(job_id) DO UPDATE SET"
            " state=excluded.state,done=excluded.done,rows=excluded.rows,"
            " finished_at=excluded.finished_at,logs=excluded.logs,note=excluded.note",
            (job.id, job.mode, job.state, job.total, job.done, job.rows,
             datetime.fromtimestamp(job.started).isoformat(timespec="seconds"),
             datetime.fromtimestamp(job.finished).isoformat(timespec="seconds") if job.finished else None,
             logs_json, job.note))


def fetch_job_logs(limit=100):
    """保存されたジョブログの一覧（新しい順）。ログ本文は含まない。"""
    with _LOCK, _conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT job_id,mode,state,total,done,rows,started_at,finished_at,note"
            " FROM job_logs ORDER BY finished_at DESC LIMIT ?", (limit,))]


def fetch_job_log(job_id):
    """指定ジョブのログ詳細（ログ本文含む）。"""
    import json as _json
    with _LOCK, _conn() as c:
        row = c.execute("SELECT * FROM job_logs WHERE job_id=?", (job_id,)).fetchone()
    if not row:
        return None
    d = dict(row)
    try:
        d["logs"] = _json.loads(d["logs"]) if d["logs"] else []
    except Exception:
        d["logs"] = []
    return d


def recent_jobs(limit=20):
    with _LOCK, _conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT * FROM jobs ORDER BY started_at DESC LIMIT ?", (limit,))]


# ── 監査ログ（遠隔トリガー /api/trigger の受信記録。誰が・どの端末から・何を・結果） ──
_AUDIT_COLS = ("ts", "email", "dataset", "mode", "ip", "ua", "platform",
               "lang", "tz", "screen", "fp", "nonce", "job_id", "verdict", "flags")


def add_audit(rec):
    """1件の監査レコードを記録する。rec は _AUDIT_COLS のキーを持つ dict。"""
    row = {k: ("" if rec.get(k) is None else str(rec.get(k))) for k in _AUDIT_COLS}
    row["ts"] = row["ts"] or _now()
    with _LOCK, _conn() as c:
        c.execute(
            f"INSERT INTO audit({','.join(_AUDIT_COLS)}) "
            f"VALUES ({','.join(['?'] * len(_AUDIT_COLS))})",
            tuple(row[k] for k in _AUDIT_COLS))


def recent_audit(limit=200):
    with _LOCK, _conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT * FROM audit ORDER BY id DESC LIMIT ?", (int(limit),))]


# ── JPXの更新見張り（watch）────────────────────────────────────────────────
_WATCH_COLS = ("key", "seen_at", "date", "category", "title", "url",
               "rule", "label", "mode", "fired", "job_id", "note")


def watch_seen_keys(keys):
    """渡した鍵のうち、すでに記録済みのものを返す（同じ更新で二度実行しないため）。"""
    ks = [str(k) for k in (keys or []) if k]
    if not ks:
        return set()
    out = set()
    with _LOCK, _conn() as c:
        for i in range(0, len(ks), 400):               # SQLiteの変数上限を避けて分割
            part = ks[i:i + 400]
            q = f"SELECT key FROM watch WHERE key IN ({','.join('?' * len(part))})"
            out |= {r["key"] for r in c.execute(q, part)}
    return out


def add_watch(rec):
    """見つけた更新を1件記録する。すでに同じ鍵があれば何もしない（戻り値 False）。"""
    row = {k: ("" if rec.get(k) is None else str(rec.get(k))) for k in _WATCH_COLS}
    row["seen_at"] = row["seen_at"] or _now()
    with _LOCK, _conn() as c:
        before = c.total_changes
        c.execute(
            f"INSERT OR IGNORE INTO watch({','.join(_WATCH_COLS)}) "
            f"VALUES ({','.join(['?'] * len(_WATCH_COLS))})",
            tuple(row[k] for k in _WATCH_COLS))
        return c.total_changes > before


def set_watch_fired(key, fired, job_id=""):
    with _LOCK, _conn() as c:
        c.execute("UPDATE watch SET fired=?, job_id=? WHERE key=?",
                  (str(fired), str(job_id or ""), str(key)))


def pending_watch(limit=200):
    """RSSで見つけたのに、まだデータが取れていない更新を返す。

    「取れていない」は次の4つ。ジョブを起動した時点では成功か分からないので、
    起動したきり失敗したもの・0件で終わったものも取れていない側に入れる。
      未着手      … 自動実行が切ってあるなど、そもそも動かしていない
      見送り      … 休業日・他のジョブ実行中などで見送った
      取得失敗    … 動かしたが error / blocked で終わった
      0件         … 動いて終わったが1行も取れなかった
      手作業が要る… ルールにモードが無く、自動では取れないもの
    返り値には理由(why)と、取り直しに使うモードを付ける。"""
    with _LOCK, _conn() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT w.*, j.state AS job_state, j.rows AS job_rows, j.note AS job_note"
            " FROM watch w LEFT JOIN jobs j ON j.id = w.job_id"
            " ORDER BY w.seen_at DESC, w.rowid DESC LIMIT ?", (int(limit) * 4,))]
    out = []
    for row in rows:
        fired = str(row.get("fired") or "")
        state = row.get("job_state")
        if not row.get("mode"):
            why = "手作業が要る（自動で取る対象ではありません）"
        elif not fired:
            why = "未着手（自動実行が切ってあるか、まだ動いていません）"
        elif fired.startswith("未実行"):
            why = f"見送り{fired[3:] or ''}".strip()
        elif state in ("error", "blocked"):
            label = "アクセス制限" if state == "blocked" else "失敗"
            why = f"取得{label}（{row.get('job_note') or 'ログを確認してください'}）"
        elif state == "partial":
            why = f"一部だけ取れました（{row.get('job_note') or 'ログを確認してください'}）"
        elif state in ("running", "queued", "stopping"):
            continue                       # まだ動いている最中。失敗とは限らない
        elif state == "done" and not (row.get("job_rows") or 0):
            why = "0件（動きましたが1行も取れていません）"
        else:
            continue                       # 取れている
        out.append({**{k: row[k] for k in
                       ("key", "seen_at", "date", "title", "url", "rule", "label", "mode", "fired")},
                    "why": why, "job_id": row.get("job_id") or "",
                    "retryable": bool(row.get("mode"))})
        if len(out) >= limit:
            break
    return out


def log_watch_run(feeds=0, total=0, hits=0, new=0, fired="", error=""):
    """見張りを1回動かした記録。新着が0件でも残す。
    これが無いと「動いていない」のか「動いたが新着が無かった」のか区別できない。"""
    with _LOCK, _conn() as c:
        c.execute("INSERT INTO watch_runs(at,feeds,total,hits,new,fired,error)"
                  " VALUES(?,?,?,?,?,?,?)",
                  (_now(), int(feeds), int(total), int(hits), int(new),
                   str(fired or ""), str(error or "")[:300]))
        c.execute("DELETE FROM watch_runs WHERE id NOT IN"
                  " (SELECT id FROM watch_runs ORDER BY id DESC LIMIT 500)")


def recent_watch_runs(limit=50):
    """見張りを動かした記録（新しい順）。"""
    with _LOCK, _conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT * FROM watch_runs ORDER BY id DESC LIMIT ?", (int(limit),))]


def last_watch_run():
    """最後に見に行ったときの記録。一度も動いていなければ None。"""
    rows = recent_watch_runs(1)
    return rows[0] if rows else None


def recent_watch(limit=200):
    with _LOCK, _conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT * FROM watch ORDER BY seen_at DESC, rowid DESC LIMIT ?", (int(limit),))]


# ── ウォッチリスト（自分で選んだ銘柄） ───────────────────────────────────
def watchlist():
    """登録した銘柄を、銘柄名を付けて返す（追加した順）。"""
    with _LOCK, _conn() as c:
        rows = c.execute(
            "SELECT w.code, w.note, w.added_at, s.name, s.market, s.sector33"
            " FROM watchlist w LEFT JOIN stocks s ON s.code = w.code"
            " ORDER BY w.added_at, w.code").fetchall()
    return [dict(r) for r in rows]


def watchlist_add(code, note=""):
    """銘柄を足す。すでにあれば覚書だけ更新する。"""
    code = str(code).strip()
    if not code:
        raise ValueError("証券コードがありません")
    with _LOCK, _conn() as c:
        c.execute("INSERT INTO watchlist(code,note,added_at) VALUES(?,?,?)"
                  " ON CONFLICT(code) DO UPDATE SET note=excluded.note",
                  (code, str(note or "")[:200], _now()))
    return code


def watchlist_remove(code):
    with _LOCK, _conn() as c:
        return bool(c.execute("DELETE FROM watchlist WHERE code=?", (str(code),)).rowcount)


# ── 取得プリセット ───────────────────────────────────────────────────────
def acquisition_presets():
    with _LOCK, _conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT * FROM acquisition_presets ORDER BY updated_at DESC, id DESC")]


def acquisition_preset(preset_id):
    with _LOCK, _conn() as c:
        row = c.execute("SELECT * FROM acquisition_presets WHERE id=?", (preset_id,)).fetchone()
        return dict(row) if row else None


def save_acquisition_preset(name, configuration, preset_id=None):
    encoded = json.dumps(configuration, ensure_ascii=False)
    with _LOCK, _conn() as c:
        c.execute("BEGIN IMMEDIATE")
        if preset_id is None:
            if c.execute("SELECT COUNT(*) FROM acquisition_presets").fetchone()[0] >= 50:
                raise ValueError("取得プリセットは50件まで保存できます")
            return c.execute("INSERT INTO acquisition_presets(name,configuration,updated_at) VALUES(?,?,?)",
                             (name, encoded, _now())).lastrowid
        changed = c.execute("UPDATE acquisition_presets SET name=?,configuration=?,updated_at=? WHERE id=?",
                            (name, encoded, _now(), preset_id)).rowcount
        return preset_id if changed else None


def delete_acquisition_preset(preset_id):
    with _LOCK, _conn() as c:
        return bool(c.execute("DELETE FROM acquisition_presets WHERE id=?", (preset_id,)).rowcount)

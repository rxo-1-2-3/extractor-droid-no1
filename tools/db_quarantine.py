# -*- coding: utf-8 -*-
"""株価(prices)の不正な行を「承認 → バックアップ → 隔離 → いつでも戻せる」で片付ける保守ツール。

対象（scan で候補を出す。DBは変えない）:
  休場日   東証の休場日（土日・祝日・年末年始）の行。Yahooの埋め草（出来高0・前日と同値）が大半
  壊れた行 日付が日付として読めない（例 NaT）／終値が空の行
  欠損日   取引日なのに、ほぼ全銘柄が「出来高0・前日と同値」の日（Yahoo側のデータ欠け）。
           隔離するとその日が穴になるので、既定では承認しない前提で一覧に出すだけ

使い方（quant_sniper のフォルダで）:
  1) python tools/db_quarantine.py scan
       → output/db_quarantine/隔離候補_YYYYMMDD_HHMMSS.csv（DB変更なし）
  2) CSVの「判定」列に、隔離する行だけ「隔離」と入れて保存（休場日は日付ごと＝その日の全行）
  3) python tools/db_quarantine.py check 隔離候補_….csv      … 今のDBと照合（DB変更なし）
  4) アプリと取得処理を止めてから
     python tools/db_quarantine.py check 隔離候補_….csv --apply
       → DBのバックアップ（整合性チェック済み）を作ってから、承認分を _prices_quarantine 表へ移す
  5) 戻すとき: python tools/db_quarantine.py restore RUN_ID
  一覧:        python tools/db_quarantine.py runs

安全策: 何も削除しない（隔離表に全列をJSONで残してから prices から外す）／
        scan 後にDBが変わっていたら（件数が違えば）止まる／トランザクション内で再確認／
        バックアップの整合性チェックに失敗したら何もしない。
"""

import argparse
import csv
import datetime as dt
import json
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import jpcal                      # noqa: E402
from core.settings import DB_PATH, OUT_DIR  # noqa: E402

QTABLE = "_prices_quarantine"
COLS = ["種類", "日付", "証券コード", "理由", "対象行数", "その日の行数", "出来高0", "前日と同値", "判定"]
REPORT_DIR = os.path.join(OUT_DIR, "db_quarantine")
FILLER_RATIO = 0.9                          # 欠損日：その日の9割以上が埋め草
FILLER_MIN_ROWS = 50


def _connect(path, readonly=False):
    if not os.path.isfile(path):
        raise FileNotFoundError(f"DBが見つかりません（新しく作りません）: {path}")
    if readonly:
        c = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)
    else:
        c = sqlite3.connect(path, timeout=30, isolation_level=None)
    c.row_factory = sqlite3.Row
    return c


def _valid_date(s):
    try:
        return dt.date.fromisoformat(str(s)) and len(str(s)) == 10
    except (ValueError, TypeError):
        return False


# ── 候補を出す ──────────────────────────────────────────────────────────────
_DAY_SQL = """
SELECT date, COUNT(*) n,
       SUM(CASE WHEN COALESCE(volume,0)=0 THEN 1 ELSE 0 END) vol0,
       SUM(CASE WHEN COALESCE(volume,0)=0 AND close=prev THEN 1 ELSE 0 END) filler
FROM (SELECT date, volume, close,
             LAG(close) OVER (PARTITION BY code ORDER BY date) prev
      FROM prices WHERE date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]')
GROUP BY date"""


def scan(db):
    c = _connect(db, readonly=True)
    out = []
    print("日付ごとに集計中…（行数が多いと1〜2分かかります）", flush=True)
    for r in c.execute(_DAY_SQL):
        d = r["date"]
        if not _valid_date(d):
            continue
        why = jpcal.closed_reason(d)
        if why:
            out.append({"種類": "休場日", "日付": d, "証券コード": "", "理由": f"東証の休場日（{why}）",
                        "対象行数": r["n"], "その日の行数": r["n"], "出来高0": r["vol0"],
                        "前日と同値": r["filler"], "判定": ""})
        elif r["n"] >= FILLER_MIN_ROWS and r["filler"] / r["n"] >= FILLER_RATIO:
            out.append({"種類": "欠損日", "日付": d, "証券コード": "",
                        "理由": f"取引日だが{r['filler'] / r['n']:.0%}が出来高0・前日と同値（Yahoo側のデータ欠けの疑い。"
                                "隔離するとその日が穴になる）",
                        "対象行数": r["filler"], "その日の行数": r["n"], "出来高0": r["vol0"],
                        "前日と同値": r["filler"], "判定": ""})
    for r in c.execute("SELECT code, date, close FROM prices WHERE close IS NULL OR date IS NULL OR "
                       "date NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'"):
        out.append({"種類": "壊れた行", "日付": r["date"], "証券コード": r["code"],
                    "理由": "日付が読めない" if not _valid_date(r["date"]) else "終値が空",
                    "対象行数": 1, "その日の行数": "", "出来高0": "", "前日と同値": "", "判定": ""})
    for r in c.execute("SELECT DISTINCT date FROM prices WHERE date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'"):
        if not _valid_date(r[0]):                          # 2026-02-30 のような形だけ正しい日付
            for x in c.execute("SELECT code, date FROM prices WHERE date=?", (r[0],)):
                out.append({"種類": "壊れた行", "日付": x["date"], "証券コード": x["code"], "理由": "ありえない日付",
                            "対象行数": 1, "その日の行数": "", "出来高0": "", "前日と同値": "", "判定": ""})
    c.close()
    order = {"壊れた行": 0, "休場日": 1, "欠損日": 2}
    out.sort(key=lambda x: (order[x["種類"]], str(x["日付"]), x["証券コード"]))
    os.makedirs(REPORT_DIR, exist_ok=True)
    path = os.path.join(REPORT_DIR, f"隔離候補_{dt.datetime.now():%Y%m%d_%H%M%S}.csv")
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        w.writerows(out)
    by = {}
    for x in out:
        k = x["種類"]
        by.setdefault(k, [0, 0])
        by[k][0] += 1
        by[k][1] += int(x["対象行数"] or 0)
    print("候補（DBは変更していません）:")
    for k, (n, rows) in by.items():
        print(f"  {k}: {n}件（対象 {rows:,}行）")
    print(f"候補CSV: {path}")
    print("隔離するものだけ「判定」列に「隔離」と入れて保存し、check で照合してください。")
    return path


# ── 照合・隔離 ──────────────────────────────────────────────────────────────
def _read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        r = csv.DictReader(f)
        missing = set(COLS) - set(r.fieldnames or [])
        if missing:
            raise ValueError("候補CSVの列が足りません: " + "、".join(sorted(missing)))
        rows = list(r)
    bad = {x["判定"].strip() for x in rows} - {"", "隔離"}
    if bad:
        raise ValueError(f"「判定」は空欄か「隔離」だけにしてください: {bad}")
    return [x for x in rows if x["判定"].strip() == "隔離"], len(rows)


def _target_rowids(c, item):
    """承認された1件について、隔離する prices の rowid の一覧を今のDBから求める。"""
    kind, d, code = item["種類"], item["日付"], item["証券コード"]
    if kind == "休場日":
        if not jpcal.closed_reason(d):
            raise ValueError(f"{d} は休場日ではありません（CSVを手で書き換えていませんか）")
        return [r[0] for r in c.execute("SELECT rowid FROM prices WHERE date=?", (d,))]
    if kind == "欠損日":
        rows = c.execute(
            "SELECT p.rowid, p.volume, p.close,"
            " (SELECT q.close FROM prices q WHERE q.code=p.code AND q.date<p.date ORDER BY q.date DESC LIMIT 1) prev"
            " FROM prices p WHERE p.date=?", (d,)).fetchall()
        return [r[0] for r in rows if not (r[1] or 0) and r[3] is not None and r[2] == r[3]]
    if kind == "壊れた行":
        if d in ("", None):
            return [r[0] for r in c.execute("SELECT rowid FROM prices WHERE code=? AND date IS NULL", (code,))]
        return [r[0] for r in c.execute("SELECT rowid FROM prices WHERE code=? AND date=?", (code, d))]
    raise ValueError(f"未知の種類: {kind}")


def _plan(c, approved):
    plan, problems = [], []
    for i, it in enumerate(approved, 1):
        ids = _target_rowids(c, it)
        want = int(it["対象行数"] or 0)
        if len(ids) != want:
            problems.append(f"{it['種類']} {it['日付']} {it['証券コード']}: 候補CSVでは{want}行、今のDBでは{len(ids)}行"
                            "（scan の後にDBが変わっています。scan からやり直してください）")
        plan.append((it, ids))
    return plan, problems


def _backup(c, db):
    d = os.path.join(os.path.dirname(db), "backups_quarantine")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"quantsniper_隔離前_{dt.datetime.now():%Y%m%d_%H%M%S}.db")
    if os.path.exists(path):
        raise FileExistsError(f"同名のバックアップがあります: {path}")
    dst = sqlite3.connect(path)
    try:
        c.backup(dst)
        ok = dst.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        dst.close()
    if ok != "ok":
        raise RuntimeError(f"バックアップの整合性チェックに失敗（{ok}）。DBは変更しません: {path}")
    return path


def _ensure_table(c):
    c.execute(f"""CREATE TABLE IF NOT EXISTS {QTABLE}(
        id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, kind TEXT NOT NULL,
        code TEXT, date TEXT, reason TEXT, row_json TEXT NOT NULL,
        archived_at TEXT NOT NULL, restored_at TEXT)""")


def check(db, csv_path, apply=False):
    approved, total = _read_csv(csv_path)
    print(f"候補 {total}件 / 隔離の承認 {len(approved)}件")
    if not approved:
        print("承認が0件なので何もしません。")
        return 0
    c = _connect(db, readonly=not apply)
    plan, problems = _plan(c, approved)
    n = sum(len(ids) for _, ids in plan)
    by = {}
    for it, ids in plan:
        by[it["種類"]] = by.get(it["種類"], 0) + len(ids)
    print("隔離する行数: " + " / ".join(f"{k} {v:,}行" for k, v in by.items()) + f"（合計 {n:,}行）")
    for it, ids in plan[:15]:
        print(f"  {it['種類']} {it['日付']} {it['証券コード'] or ''} → {len(ids):,}行")
    if len(plan) > 15:
        print(f"  …ほか {len(plan) - 15}件")
    if problems:
        print("\n止めました（DBは変更していません）:")
        for p in problems[:20]:
            print("  " + p)
        return 1
    if not apply:
        print("\n【照合のみ】DBは変更していません。隔離するなら --apply を付けて再実行してください。")
        return 0
    backup = _backup(c, db)
    print(f"バックアップ作成・整合性OK: {backup}")
    run_id = dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    now = dt.datetime.now().isoformat(timespec="seconds")
    c.execute("BEGIN IMMEDIATE")
    try:
        plan2, problems2 = _plan(c, approved)            # バックアップ中に変わっていないか、ロックしてから再確認
        if problems2:
            raise RuntimeError("バックアップ中にDBが変わりました: " + problems2[0])
        _ensure_table(c)
        moved = 0
        for it, ids in plan2:
            for rid in ids:
                row = dict(c.execute("SELECT * FROM prices WHERE rowid=?", (rid,)).fetchone())
                c.execute(f"INSERT INTO {QTABLE}(run_id,kind,code,date,reason,row_json,archived_at) VALUES(?,?,?,?,?,?,?)",
                          (run_id, it["種類"], row.get("code"), row.get("date"), it["理由"],
                           json.dumps(row, ensure_ascii=False), now))
                if c.execute("DELETE FROM prices WHERE rowid=?", (rid,)).rowcount != 1:
                    raise RuntimeError(f"削除件数が1ではありません: {row.get('code')} {row.get('date')}")
                moved += 1
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    finally:
        c.close()
    print(f"隔離完了: {moved:,}行 / RUN_ID={run_id}")
    print(f"隔離した行は DB内の {QTABLE} に全列残っています。戻す: python tools/db_quarantine.py restore {run_id}")
    return 0


def restore(db, run_id):
    c = _connect(db)
    if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (QTABLE,)).fetchone():
        raise ValueError("隔離表がありません（まだ一度も隔離していません）")
    items = c.execute(f"SELECT id,row_json FROM {QTABLE} WHERE run_id=? AND restored_at IS NULL", (run_id,)).fetchall()
    if not items:
        raise ValueError("戻していない隔離データがありません。RUN_IDを runs で確認してください")
    cols = {r[1] for r in c.execute("PRAGMA table_info(prices)")}
    recs = [json.loads(r["row_json"]) for r in items]
    for rec in recs:
        if not set(rec) <= cols:
            raise ValueError("pricesの列が変わっているため自動では戻せません。バックアップから戻してください")
        if c.execute("SELECT 1 FROM prices WHERE code=? AND date IS ?", (rec.get("code"), rec.get("date"))).fetchone():
            raise ValueError(f"同じ銘柄・日付の行が既にあるため止めました: {rec.get('code')} {rec.get('date')}")
    backup = _backup(c, db)
    print(f"戻す前のバックアップ・整合性OK: {backup}")
    now = dt.datetime.now().isoformat(timespec="seconds")
    c.execute("BEGIN IMMEDIATE")
    try:
        for it, rec in zip(items, recs):
            f = list(rec)
            c.execute(f"INSERT INTO prices({','.join(chr(34) + x + chr(34) for x in f)}) VALUES({','.join('?' * len(f))})",
                      [rec[x] for x in f])
            c.execute(f"UPDATE {QTABLE} SET restored_at=? WHERE id=?", (now, it["id"]))
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    finally:
        c.close()
    print(f"戻しました: {len(recs):,}行 / RUN_ID={run_id}")
    return 0


def runs(db):
    c = _connect(db, readonly=True)
    if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (QTABLE,)).fetchone():
        print("まだ一度も隔離していません。")
        return 0
    for r in c.execute(f"SELECT run_id, kind, COUNT(*) n, SUM(restored_at IS NOT NULL) back, MIN(archived_at) at "
                       f"FROM {QTABLE} GROUP BY run_id, kind ORDER BY run_id"):
        print(f"{r['run_id']}  {r['kind']}  {r['n']:,}行  （戻し済み {r['back']:,}行）  {r['at']}")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description="pricesの不正な行を承認制で隔離・復元する")
    p.add_argument("--db", default=DB_PATH, help="DBのパス（省略時は設定のDB）")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("scan", help="候補CSVを作る（DB変更なし）")
    ck = sub.add_parser("check", help="承認した候補CSVを今のDBと照合（--applyで隔離）")
    ck.add_argument("csv")
    ck.add_argument("--apply", action="store_true")
    rs = sub.add_parser("restore", help="隔離した行を戻す")
    rs.add_argument("run_id")
    sub.add_parser("runs", help="隔離の履歴")
    a = p.parse_args(argv)
    db = os.path.abspath(a.db)
    if a.cmd == "scan":
        scan(db)
        return 0
    if a.cmd == "check":
        return check(db, a.csv, a.apply)
    if a.cmd == "restore":
        return restore(db, a.run_id)
    return runs(db)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as e:
        print(f"エラー: {e}", file=sys.stderr)
        sys.exit(1)

# -*- coding: utf-8 -*-
"""抽出先台帳の読み込み。

`tools/audit_sources.py` が作った `docs/抽出先台帳_<日付>.csv` を読んで、
画面に出せる形（列・行・集計）にして返すだけ。取得はしない。

「予想台帳」（core/ledger.py）とは別物。あちらは日々の予想の記録で、
こちらは「どこから何を取っているか」の台帳。
"""
from __future__ import annotations

import csv
import glob
import io
import os
import re

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(HERE, "docs")
NAME_RE = re.compile(r"抽出先台帳_(\d{4}-\d{2}-\d{2})\.csv$")

# 一覧で見せる列。15項目を横に並べると1列が狭くて読めなかったので、
# 一覧は「探すのに要るもの」だけにして、行を押すと全項目が開くようにした。
LIST_COLS = ("取得内容", "サイト名", "取得時のファイル形式", "行数",
             "見出しの状態", "確認済み", "概要")

# 行を開いたときに出す項目。依頼された15項目をこの順で全部出す。
DETAIL_COLS = (
    "取得内容", "サイト名", "URL", "正規のファイル名", "取得時のファイル形式",
    "解析方法", "スクレイピング手法", "取得API", "取得ページのURL",
    "ヘッダー項目すべて", "分析方法", "概要", "確認済み",
    "UI側で使えるのか", "抽出ロイド君で使えるページ名",
    # ここから先は補足（依頼には無いが、原因と直し方が分かると早い）
    "原因（確認済み）", "直し方", "行数", "列数", "コード列", "グループ", "モード",
)
MAIN_COLS = LIST_COLS          # 後方互換


def latest_path():
    """いちばん新しい台帳CSVのパス。無ければ空文字。"""
    hits = []
    for p in glob.glob(os.path.join(DOCS, "抽出先台帳_*.csv")):
        m = NAME_RE.search(p)
        if m:
            hits.append((m.group(1), p))
    if not hits:
        return ""
    return max(hits)[1]


def _read(path):
    """CSVを読む。utf-8-sig（Excel向けBOM付き）で書いてあるのでそれを先に試す。"""
    for enc in ("utf-8-sig", "utf-8", "cp932"):
        try:
            with open(path, encoding=enc, newline="") as f:
                return list(csv.DictReader(f))
        except UnicodeDecodeError:
            continue
    with open(path, encoding="utf-8", errors="replace", newline="") as f:
        return list(csv.DictReader(f))


def _num(v):
    try:
        return int(str(v).strip() or 0)
    except ValueError:
        return 0


def _header_state(row):
    """見出しの状態を1語で。台帳に書いてある列名と概要から決める。

    ここで数え方を変えると画面の内訳も変わる。audit_sources.py の
    check_notation と同じ考え方にしてある（あちらが元）。
    """
    cols = [c.strip() for c in (row.get("ヘッダー項目すべて") or "").split(" / ") if c.strip()]
    note = row.get("概要") or ""
    if not cols:
        return "列が無い"
    if all(re.fullmatch(r"\d+", c) for c in cols):
        return "丸ごと番号"
    if "覚え書き" in note:
        return "覚え書き行を見出しに採っている"
    if any(c.startswith("Unnamed:") or re.fullmatch(r"\d+", c) or c == "nan" for c in cols):
        return "一部が番号・nan"
    if any("\n" in c for c in cols):
        return "列名に改行"
    if "全角" in note or "半角カタカナ" in note:
        return "全角半角の混在"
    if "同名の列" in note:
        return "同名の列"
    return "きれい"


# 1セルがこれより長ければ切る。画面に埋め込むので長いままだと重くなる
# （切らないと1.6MBになった）。全文はCSVで落とせば見られる。
CELL_MAX = 600


def _clip(v):
    t = str(v or "")
    if len(t) <= CELL_MAX:
        return t
    return t[:CELL_MAX] + f" …（全{len(t):,}文字。CSVで落とすと全文）"


def load(clip=True):
    """台帳を読んで {ok, date, path, columns, main_columns, rows, summary} を返す。

    rows には画面用に 行数n・列数n・見出しの状態 を足す。
    clip=True だと長いセルを切る（画面用）。CSVで落とすときは False。
    """
    path = latest_path()
    if not path or not os.path.exists(path):
        return {"ok": False, "date": "", "path": "", "columns": [],
                "main_columns": list(LIST_COLS),
                "detail_columns": list(DETAIL_COLS), "rows": [], "summary": {},
                "error": "台帳のCSVがまだありません。"
                         "`python3 tools/audit_sources.py --group all` のあと "
                         "`--report` を実行してください。"}
    rows = _read(path)
    cols = list(rows[0].keys()) if rows else []
    states = {}
    ok_n = 0
    row_total = 0
    for r in rows:
        r["行数n"] = _num(r.get("行数"))
        if clip:
            for k in list(r):
                if isinstance(r[k], str):
                    r[k] = _clip(r[k])
        r["列数n"] = _num(r.get("列数"))
        st = _header_state(r)
        r["見出しの状態"] = st
        states[st] = states.get(st, 0) + 1
        row_total += r["行数n"]
        if (r.get("確認済み") or "") == "はい":
            ok_n += 1
    groups = {}
    for r in rows:
        g = r.get("グループ") or ""
        d = groups.setdefault(g, {"シート": 0, "取得できた": 0, "行": 0})
        d["シート"] += 1
        d["行"] += r["行数n"]
        if (r.get("確認済み") or "") == "はい":
            d["取得できた"] += 1
    m = NAME_RE.search(path)
    return {
        "ok": True,
        "date": m.group(1) if m else "",
        "path": os.path.relpath(path, HERE),
        "columns": cols,
        "main_columns": [c for c in LIST_COLS if c in cols or c == "見出しの状態"],
        "detail_columns": [c for c in DETAIL_COLS if c in cols],
        "rows": rows,
        "summary": {
            "シート": len(rows),
            "行合計": row_total,
            "取得できた": ok_n,
            "取れなかった": len(rows) - ok_n,
            "見出しの内訳": states,
            "グループ": groups,
        },
    }


def embed(obj):
    """画面に埋め込む用のJSON文字列。

    Flaskの tojson は日本語を \\uXXXX に直すので4倍に膨らむ（282KB→1.3MB）。
    ここでは UTF-8 のまま出す。`</script>` で早閉じされないよう `<` だけ逃がす。
    """
    import json
    return (json.dumps(obj, ensure_ascii=False)
            .replace("<", "\\u003c").replace("\u2028", "\\u2028")
            .replace("\u2029", "\\u2029"))


def to_csv(rows, columns):
    """絞り込んだ結果をCSVにする（画面の「この条件で落とす」用）。"""
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow(r)
    return buf.getvalue()

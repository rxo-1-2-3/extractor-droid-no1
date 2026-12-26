# -*- coding: utf-8 -*-
"""そのファイルが「何日の相場か」を決めて、フォルダごとの一覧に書く（通信しない）。

なぜ要るか
  原本のフォルダ名（output/raw/<日付>/）は**取った日**で、中身の日とは違う。夜に取った日報が
  前の営業日の分だったり、pts_FSA四本値_夜.csv のように名前に日付が無かったりして、
  フォルダや名前からは何日の相場か分からなかった（2026-12-26 仲良し君からの指摘）。
  ファイル名・シート名・列名は、仲良し君が読んでいるので**変えない**。代わりに
    ・取得記録（output/manifest/）の各ファイルに market_date と market_date_from を足す
    ・ファイルと同じフォルダに「相場日一覧.csv」を置く（フォルダごと渡しても日付が付いてくる）

決め方（上から順に。推測はしない）
  1. 取るときに分かっている日付（日付入りのURLを指定して取った など）
  2. 中身の日付（「日付」「取引日」「申込日」などの列のいちばん新しい日・JPX株価の JSON の日付）
  3. シート名・ファイル名の日付
  4. 取得元URLのファイル名の日付（月ごとのファイルは YYYY-MM）
  どれも無ければ空（一覧では「不明」）。取った日で埋めることはしない。
"""

import csv
import io
import os
import re
from datetime import date

INDEX_NAME = "相場日一覧.csv"
UNKNOWN = "不明"
COLUMNS = ("ファイル名", "シート名", "何日の相場か", "日付の出どころ", "取得した日時", "行数", "モード")
MAX_BYTES = 8 * 1024 * 1024              # これより大きいCSVは、中身の日付を見ない

_DATE_COL = re.compile(r"^(date|日付|取引日|basedate|trade.?date|申込日|貸借申込日|約定日|売買日|対象日|計算年月日)$", re.I)
_YMD = re.compile(r"(?<!\d)(20\d{2})[-/.年]?(\d{1,2})[-/.月]?(\d{1,2})(?!\d)")
_YMD8 = re.compile(r"(?<!\d)(20\d{2})(\d{2})(\d{2})(?!\d)")
_YMD_SEP = re.compile(r"(?<!\d)(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})(?!\d)")
_YM6 = re.compile(r"(?<!\d)(20\d{2})(0[1-9]|1[0-2])(?!\d)")
_QUOTE_DAY = re.compile(rb'"ZXD"\s*:\s*"(20\d{2})/(\d{1,2})/(\d{1,2})"')
_STAMP = re.compile(r"__\d{6}_[0-9a-f]{8}(?=\.|$)")      # 同じ日の別の版に付く印


def _iso(y, m, d):
    try:
        return date(int(y), int(m), int(d)).isoformat()
    except ValueError:
        return ""


def from_text(text):
    """文字列の中の日付（最初の1つ）。月だけなら YYYY-MM。無ければ空。"""
    text = _STAMP.sub("", str(text or ""))
    for rx in (_YMD_SEP, _YMD8):
        for m in rx.finditer(text):
            got = _iso(*m.groups())
            if got:
                return got
    m = _YM6.search(text)
    return f"{m.group(1)}-{m.group(2)}" if m else ""


def _latest(values, today):
    """日付として読める値のうち、いちばん新しい日。先の日付（予定日）は数えない。"""
    best = ""
    for v in values:
        m = _YMD.match(str(v or "").strip())
        got = _iso(*m.groups()) if m else ""
        if got and best < got <= today:
            best = got
    return best


def _from_csv(raw, today):
    if len(raw) > MAX_BYTES:
        return "", ""
    for enc in ("utf-8-sig", "cp932"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        return "", ""
    rows = list(csv.reader(io.StringIO(text)))
    for i, row in enumerate(rows[:12]):                  # 見出しは先頭とは限らない（前に題や単位の行がある）
        for k, cell in enumerate(row):
            name = cell.strip().split(".")[-1]
            if _DATE_COL.match(name):
                got = _latest((r[k] for r in rows[i + 1:] if len(r) > k), today)
                if got:
                    return got, f"中身の「{cell.strip()}」"
    return "", ""


def find(sheet="", name="", url="", raw=None, ext="", today=None):
    """(何日の相場か, どこで分かったか)。分からなければ ("", "")。"""
    today = today or date.today().isoformat()
    ext = str(ext or os.path.splitext(str(name))[1]).lower()
    if raw:
        if ext == ".json":
            m = _QUOTE_DAY.search(raw)
            if m and _iso(*m.groups()):
                return _iso(*m.groups()), "中身の「日付」"
        elif ext == ".csv":
            try:
                got, how = _from_csv(raw, today)
            except csv.Error:
                got, how = "", ""
            if got:
                return got, how
    for text, how in ((sheet, "シート名"), (name, "ファイル名")):
        got = from_text(text)
        if got:
            return got, how
    got = from_text(str(url or "").split("?")[0].rsplit("/", 1)[-1])
    return (got, "取得元のファイル名") if got else ("", "")


# ── 一覧 ────────────────────────────────────────────────────────────────
def _read_index(path):
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            return {(r.get("ファイル名"), r.get("シート名")): r for r in csv.DictReader(f)}
    except (OSError, UnicodeDecodeError, csv.Error):
        return {}


def write_index(folder, rows):
    """folder の「相場日一覧.csv」に rows（COLUMNS の辞書）を足す。同じファイルの行は新しい方で置き換える。"""
    path = os.path.join(folder, INDEX_NAME)
    have = _read_index(path)
    for r in rows:
        have[(r["ファイル名"], r["シート名"])] = r
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
        w.writeheader()
        w.writerows(have[k] for k in sorted(have, key=lambda k: (str(k[0]), str(k[1]))))
    os.replace(tmp, path)
    return path


def _sheet_days(files):
    """(モード, シート名) → 日付。表（Excel）のシートが何日の分かを、同じ取得の原本から引く。"""
    from .freshness import canon
    out, quotes = {}, {}
    for f in files:
        day = f.get("market_date")
        if f.get("kind") == "export" or not day:
            continue
        out[(f.get("mode"), canon(f.get("sheet")))] = day
        if f.get("source") == "JPX株価":                   # 1銘柄1本。いちばん多い日を表の日にする
            quotes[day] = quotes.get(day, 0) + 1
    if quotes:
        out["JPX株価"] = max(quotes, key=lambda d: (quotes[d], d))
    return out


def rows_for(files):
    """取得記録の files から、一覧の行を {フォルダの中の相対パス: [行]} の形で作る。"""
    from .freshness import canon
    days, out = _sheet_days(files), {}
    for f in files:
        path = str(f.get("path") or "")
        folder, name = os.path.split(path.replace("\\", "/"))
        base = {"ファイル名": name, "取得した日時": f.get("saved_at") or "", "モード": f.get("mode") or "",
                "行数": "" if f.get("rows") is None else f.get("rows")}
        if f.get("kind") != "export":
            out.setdefault(folder, []).append({
                **base, "シート名": f.get("sheet") or "", "何日の相場か": f.get("market_date") or UNKNOWN,
                "日付の出どころ": f.get("market_date_from") or "名前にも中身にも日付がありません"})
            continue
        for sheet in [s.strip() for s in str(f.get("sheet") or "").split(",") if s.strip()]:
            day, how = from_text(sheet), "シート名"
            if not day:
                key = canon(sheet)
                day, how = days.get((f.get("mode"), key), ""), "同じ取得の原本"
                if not day and key.startswith("JPX株価_"):
                    day = days.get("JPX株価", "")
            out.setdefault(folder, []).append({
                **base, "シート名": sheet, "行数": "", "何日の相場か": day or UNKNOWN,
                "日付の出どころ": how if day else "名前にも中身にも日付がありません"})
    return out


def write_all(base, files):
    """取得記録1件ぶんの一覧を、ファイルのあるフォルダごとに書く。書けなかったフォルダの理由を返す。"""
    errors = []
    for folder, rows in rows_for(files).items():
        d = folder if os.path.isabs(folder) else os.path.join(base, folder.replace("/", os.sep))
        try:
            if os.path.isdir(d):
                write_index(d, rows)
        except OSError as e:                             # Excel で開いている など。取得は止めない
            errors.append(f"{INDEX_NAME} を書けませんでした（{d}）: {e}")
    return errors


# ── 要る日の分か ────────────────────────────────────────────────────────────
# ストップ予想の一括（batch_stop・batch_stop_pre）で、日付を必ず確かめるもの（毎営業日かならず出る）。
# Japannext の FSA四本値は、出るまで待つ仕組み（bulk._jpts_wait_prev）が見ている。
CHECKED = {"jpx": ("日報_株式相場表",), "jpxquote": ("JPX株価",)}


def check(job):
    """要る日（opts["want_day"]）より古い項目を「失敗」に残し、job.stale に入れる。"""
    want, names = (job.opts or {}).get("want_day"), CHECKED.get(job.mode)
    days = getattr(job, "market_days", None)
    if not want or not names or not days:
        return
    from . import manifest
    late = []
    for sheet in names:
        got = days.get(sheet)
        if got and got < want:
            why = f"{want} の分がまだ出ていません。取れたのは {got} の分です"
            job.log("warn", f"{sheet}: {why}")
            manifest.failed(sheet, reason=why, source=job.mode)
            late.append(sheet)
    job.stale = late


def note(job, sheet, day):
    """この取得で取れた項目の日付を覚える（いちばん新しい日）。"""
    if job is not None and day:
        days = job.__dict__.setdefault("market_days", {})
        days[sheet] = max(day, days.get(sheet, ""))

"""DBに記録された原本・失敗の来歴と、日次運用レポート。"""
from collections import Counter
from contextlib import closing
from datetime import datetime, time, timedelta
import io
import os
import re
from urllib.parse import urlsplit, urlunsplit

from .operations import _time_in_jst, dashboard, read_connection
from .utils import JST, jst_now

SOURCE_HISTORY_LIMIT = 20
BULK_HISTORY_LIMIT = 1000
_URL = re.compile(r'https?://[^\s<>"\']+', re.IGNORECASE)


def public_url(value):
    """照合に必要なホストとパスだけを表示する。"""
    try:
        u = urlsplit(value or "")
        if u.scheme not in ("http", "https") or not u.hostname:
            return None
        return urlunsplit((u.scheme, u.netloc.rsplit("@", 1)[-1], u.path, "", ""))
    except ValueError:
        return None


def public_note(value):
    return _URL.sub(lambda match: public_url(match[0]) or "（URL省略）", value or "")


def _boundary(day):
    return datetime.combine(day, time.min, JST).astimezone().replace(tzinfo=None).isoformat()


def market_history(source, day):
    with closing(read_connection()) as conn:
        results = [dict(r) for r in conn.execute("""
            SELECT f.fetch_id, f.request_url, f.http_status, f.content_type, f.fetched_at,
                   f.content_sha256, f.byte_len, f.parse_status, f.rows, f.error,
                   EXISTS (SELECT 1 FROM market_saved_fetches WHERE fetch_id=f.fetch_id) AS saved,
                   r.fetch_id IS NOT NULL AS has_raw, r.recorded_at,
                   (SELECT MAX(trade_date) FROM market_record WHERE fetch_id=f.fetch_id) AS data_date
            FROM market_fetch f LEFT JOIN market_raw r USING (fetch_id)
            WHERE f.source_id=? AND f.fetched_at<? ORDER BY f.fetch_id DESC LIMIT ?
        """, (source, _boundary(day + timedelta(days=1)), SOURCE_HISTORY_LIMIT))]
    for row in results:
        if not row.pop("saved") and row["parse_status"] == "ok" and row["http_status"] in (None, 200):
            row.update(parse_status="store_error", rows=None, error="原本または整形結果の保存が不完全です")
        row["request_url"] = public_url(row["request_url"])
        row["error"] = public_note(row["error"])
        row["fetched_at"] = _time_in_jst(row["fetched_at"])
        row["recorded_at"] = _time_in_jst(row["recorded_at"])
    return results


def market_original(source, fetch_id):
    with closing(read_connection()) as conn:
        row = conn.execute("SELECT raw FROM market_raw WHERE source_id=? AND fetch_id=?",
                           (source, fetch_id)).fetchone()
    if row is None or row["raw"] is None:
        return None
    return row["raw"] if isinstance(row["raw"], bytes) else row["raw"].encode("utf-8", "replace")


def bulk_history(day):
    """確認日の一括取得原本。既存履歴にジョブIDがないので原本とジョブは独立表示する。"""
    with closing(read_connection()) as conn:
        rows = [dict(r) for r in conn.execute("""
            SELECT source, sheet, path, rows, fetched_on, fetched_at, sha256, source_url
            FROM bulk_files WHERE fetched_at>=? AND fetched_at<? ORDER BY fetched_at DESC, id DESC LIMIT ?
        """, (_boundary(day), _boundary(day + timedelta(days=1)), BULK_HISTORY_LIMIT + 1))]
    for row in rows:
        row["file"] = os.path.basename(row.pop("path") or "") or None
        row["source_url"] = public_url(row["source_url"])
        row["fetched_at"] = _time_in_jst(row["fetched_at"])
    return {"rows": rows[:BULK_HISTORY_LIMIT], "truncated": len(rows) > BULK_HISTORY_LIMIT}


def job_history(job_id, day):
    end = _boundary(day + timedelta(days=1))
    with closing(read_connection()) as conn:
        job = conn.execute("SELECT id, mode, started_at, finished_at, file FROM jobs WHERE id=? AND started_at<?",
                           (job_id, end)).fetchone()
        if job is None:
            return None
        failure_rows = [dict(r) for r in conn.execute("""
            SELECT code, reason, at FROM failures WHERE job_id=? AND at<? ORDER BY rowid LIMIT 251
        """, (job_id, end))]
        error_rows = [dict(r) for r in conn.execute("""
            SELECT source, url, reason, at FROM fetch_errors WHERE job_id=? AND at<? ORDER BY id DESC LIMIT 251
        """, (job_id, end))]
    for row in failure_rows + error_rows:
        row["reason"] = public_note(row["reason"])
        row["at"] = _time_in_jst(row["at"])
    for row in error_rows:
        row["url"] = public_url(row["url"])
    file = os.path.basename(job["file"] or "") if job["finished_at"] and job["finished_at"] < end else ""
    return {"file": file, "failures": failure_rows[:250], "errors": error_rows[:250],
            "truncated": max(len(failure_rows), len(error_rows)) > 250}


def daily_workbook(day):
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    state = dashboard(day, report=True)
    bulk = bulk_history(day)
    market_totals = Counter(source["status"] for source in state["sources"])
    market_status = {"ok": "取得済み", "empty": "0件", "duplicate": "同一内容", "failed": "失敗",
                     "pending": "未実行", "earlier": "過去の取得のみ", "unavailable": "直接取得対象外"}
    jobs_status = {"done": "完了", "error": "失敗", "blocked": "アクセス制限", "running": "実行中",
                   "stopping": "停止処理中", "queued": "待機中", "unknown": "当日時点の結果不明"}
    wb = Workbook()
    wb.remove(wb.active)

    def sheet(title, columns, rows):
        ws = wb.create_sheet(title)
        ws.append(columns)
        for cell in ws[1]:
            cell.fill = PatternFill("solid", fgColor="20374A")
            cell.font = Font(color="FFFFFF", bold=True)
        for values in rows:
            for index, value in enumerate(values, 1):
                if index == 1:
                    row_number = ws.max_row + 1
                if isinstance(value, str):
                    cell = ws.cell(row_number, index, ILLEGAL_CHARACTERS_RE.sub("", value))
                    cell.data_type = "s"
                else:
                    ws.cell(row_number, index, value)
        for col in ws.columns:
            width = max(len(str(cell.value or "")) for cell in col)
            ws.column_dimensions[get_column_letter(col[0].column)].width = max(15, min(52, width + 5))
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions

    sheet("概要", ("項目", "内容"), [
        ("確認日（JST）", day.isoformat()), ("作成（JST）", jst_now().isoformat(timespec="seconds")),
        ("東証", "営業日" if state["jpx_open"] else "休業日"),
        ("市場データ225", "確認日末までのソース別最新状態"),
        ("抽出ジョブ", "確認日に開始または終了。最大1,000件" + ("（上限超過）" if state["jobs_truncated"] else "")),
        ("一括取得原本", "確認日に取得。最大1,000件" + ("（上限超過）" if bulk["truncated"] else "")),
        *[(label, market_totals[key]) for key, label in market_status.items()],
    ])
    sheet("市場データ225", ("ソース", "地域", "状態", "最終取得・取込（JST）", "基準日", "件数", "備考"),
          ((s["name"], s["region"], market_status[s["status"]], s["at"], s["data_date"], s["rows"],
            public_note(s["note"])) for s in state["sources"]))
    sheet("抽出ジョブ", ("ジョブID", "モード", "状態", "開始（JST）", "終了（JST）", "出力", "失敗", "備考"),
          ((j["id"], j["label"], "一部失敗" if j["state"] == "done" and j["failed"]
            else jobs_status.get(j["state"], j["state"]), j["started_at"], j["finished_at"],
            j["rows"], j["failed"], public_note(j["note"])) for j in state["jobs"]))
    sheet("一括取得原本", ("ソース", "項目", "ファイル", "対象日", "取得（JST）", "件数", "取得元", "SHA-256"),
          ((b["source"], b["sheet"], b["file"], b["fetched_on"], b["fetched_at"],
            b["rows"], b["source_url"], b["sha256"]) for b in bulk["rows"]))
    stream = io.BytesIO()
    wb.save(stream)
    stream.seek(0)
    return stream
